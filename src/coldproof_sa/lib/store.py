"""Durable storage for everything that flows: readings, positions, calibrations
and, the part that makes validation possible, forecasts and their outcomes.

## Why this exists

Before this module the system kept its flowing data in two places, and both
were wrong in a way that mattered.

**In process memory.** `AssetState.history` and the vehicle `TRACKS` dictionary
lived only in the running server. A restart, a deploy, a laptop lid, a crash
mid-demo, silently discarded every reading and every GPS fix the system had
ever received. For a product whose central claim is a defensible custody record,
"we had the evidence until the process exited" is not a custody record.

**In JSON files.** `telemetry_readings.json` was rewritten in full on every
flush: read the whole file, merge, serialise, write. That is O(total history)
per flush, it corrupts on a power cut halfway through the write, and two writers
silently overwrite each other. It also cannot answer a question, "what did this
appliance do between 02:00 and 06:00 on the 14th" means loading every reading
for every appliance and filtering in Python.

## The choice, and why

**SQLite, one file per instance, in WAL mode, with the same schema deployable
on PostgreSQL for a central instance.**

The reasoning, in the order it actually matters:

1. **The deployment is offline-first.** A clinic in uMkhanyakude is exactly the
   place where the network is least reliable and the fridge is most at risk. The
   node has to keep working, and keep recording, with no connectivity at all,
   and sync when it can. A database that requires a server to be reachable is
   the wrong shape for that; a single file is the right one.

2. **It is zero-operations.** `sqlite3` is in the Python standard library, so
   this adds NO dependency, nothing to install, no service to run, no port to
   open, no credentials to rotate, no container to orchestrate. "Seamless
   hosting" for a prototype that has to survive being handed to a judge on a
   laptop means the database is a file that appears when the app starts.

3. **The write rate is not close to a limit.** One appliance logging every five
   minutes is 288 readings a day. A 50-appliance district pilot is 14,400 a day
  , about five million a year, which SQLite handles without noticing. (For
   scale: national coverage at two appliances per facility would be roughly
   385 million rows a year, around 23 GB. That is the point at which the central
   instance wants PostgreSQL with monthly partitions, or TimescaleDB. It is not
   the point at which the CLINIC wants anything other than a file.)

4. **WAL mode survives the power cut.** Which is worth saying plainly given
   what this system is for: the moment the database is most likely to be
   interrupted mid-write is a power interruption, and a power interruption is
   precisely the event whose readings we most need to keep. WAL gives atomic
   commits and lets a reader run while a writer commits.

5. **It is boring and portable.** The schema is ordinary SQL with no SQLite
   extensions, so the same DDL runs on PostgreSQL for a provincial or national
   instance. One data model, two deployment targets, no second codebase. A
   time-series database was considered and rejected for now: it buys compression
   and downsampling the project does not yet need, and costs an operational
   dependency it cannot yet justify.

The JSON artefacts are still written, but their role changes: they become
**exports for the Kedro pipeline**, produced from the database, rather than
being the record itself.

## The forecast table is not an afterthought

`forecast` is what turns "our model is principled" into "our model is
measurably accurate". Every prediction the system makes is written down with
its horizon, its uncertainty band, and what it was founded on. Later, when the
appliance has actually lived through that horizon, the real reading is matched
to it and the error recorded.

That yields three numbers no amount of physics gets you on its own:

* **Mean absolute error**, how far out the point prediction is, in degrees.
* **Bias**, whether the model runs systematically warm or cold. A biased
  predictor is more dangerous than a noisy one, because the errors do not
  cancel and the direction tells you which way you will be wrong.
* **Interval coverage**, the share of outcomes that landed inside the
  95% band. This is the one that validates the *uncertainty* rather than the
  estimate, and it is the number that distinguishes a model that knows what it
  does not know from one that merely produces confident-looking bands. A
  well-calibrated 95% interval contains the truth about 95% of the time; 60%
  means the bands are dishonest, and 100% means they are uselessly wide.

Nothing here scores a forecast against a simulated reading and calls it
validation: the provenance of the observation travels with the score, and the
metrics can be computed over hardware-only observations.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

logger = logging.getLogger("coldproof.store")

SCHEMA_VERSION = 8

# How close a real reading has to be to a forecast's target time to count as the
# observation of that forecast. A five-minute logger will rarely land exactly on
# the target, and matching only exact hits would score almost nothing.
DEFAULT_MATCH_TOLERANCE_MINUTES = 7.5

SIMULATED_ORIGINS = frozenset({"local_sim", "simulator", "wokwi",
                               "wokwi_hardware", "simulated"})

# A forecast that predicts the appliance will be within this much of where it
# already is, is a steady-state forecast: true almost by default, and therefore
# not evidence that the warming model works. See `forecast_metrics(regime=...)`.
STEADY_STATE_BAND_C = 0.5


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


# ---------------------------------------------------------------------------
# Schema
#
# Plain SQL, no SQLite-specific types, so the same DDL runs on PostgreSQL for a
# central instance. `TEXT` timestamps are ISO-8601 with an offset: sortable as
# strings, unambiguous across time zones, and readable in a dump, which matters
# for an evidential record that a person may have to inspect by hand.
# ---------------------------------------------------------------------------
_DDL = [
    """
    CREATE TABLE IF NOT EXISTS schema_version (
        version     INTEGER NOT NULL,
        applied_at  TEXT    NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS appliance (
        asset_id              TEXT PRIMARY KEY,
        facility_id           TEXT NOT NULL,
        kind                  TEXT,
        product_key           TEXT,
        k_per_hour            REAL,
        latent_reserve_hours  REAL,
        setpoint_c            REAL,
        alarm_min_c           REAL,
        alarm_max_c           REAL,
        appliance_model       TEXT,
        sensor_key            TEXT,
        doses                 INTEGER,
        vials                 INTEGER,
        doses_are_estimated   INTEGER NOT NULL DEFAULT 0,
        created_at            TEXT NOT NULL,
        updated_at            TEXT NOT NULL,
        -- Retirement, schema v2. An appliance that leaves service does not
        -- leave the record: `decommissioned_at` takes it out of the live
        -- estate, the ranking and the dispatch panel while every reading,
        -- calibration and forecast it ever produced stays exactly where it is.
        -- Destroying that evidence is a separate, explicit act (`purge`).
        decommissioned_at     TEXT,
        decommission_reason   TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS reading (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id      TEXT NOT NULL,
        measured_at   TEXT NOT NULL,
        received_at   TEXT NOT NULL,
        temp_c        REAL NOT NULL,
        humidity_pct  REAL,
        probe_origin  TEXT NOT NULL,
        sensor        TEXT,
        -- Idempotent replay. A bridge flushing a buffer after a reconnect
        -- re-delivers readings it already sent, and a custody record that
        -- double-counts an exposure is as wrong as one that misses it.
        UNIQUE (asset_id, measured_at, temp_c)
    )
    """,
    "CREATE INDEX IF NOT EXISTS reading_asset_time ON reading (asset_id, measured_at)",
    """
    CREATE TABLE IF NOT EXISTS position (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id     TEXT NOT NULL,
        measured_at  TEXT NOT NULL,
        lon          REAL NOT NULL,
        lat          REAL NOT NULL,
        speed_kmh    REAL,
        bearing_deg  REAL,
        accuracy_m   REAL,
        battery_pct  REAL,
        source       TEXT,
        device_id    TEXT,
        UNIQUE (asset_id, measured_at, lon, lat)
    )
    """,
    "CREATE INDEX IF NOT EXISTS position_asset_time ON position (asset_id, measured_at)",
    """
    CREATE TABLE IF NOT EXISTS calibration (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id     TEXT NOT NULL,
        occurred_at  TEXT NOT NULL,
        trigger      TEXT NOT NULL,
        source       TEXT NOT NULL,
        samples      INTEGER,
        ambient_c    REAL,
        k_measured   REAL,
        r_squared    REAL,
        k_before     REAL,
        k_after      REAL,
        accepted     INTEGER NOT NULL,
        reason       TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS calibration_asset_time ON calibration (asset_id, occurred_at)",
    """
    CREATE TABLE IF NOT EXISTS forecast (
        id                INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id          TEXT NOT NULL,
        made_at           TEXT NOT NULL,
        horizon_hours     REAL NOT NULL,
        target_at         TEXT NOT NULL,
        predicted_c       REAL NOT NULL,
        lower_c           REAL,
        upper_c           REAL,
        start_c           REAL,
        ambient_c         REAL,
        k_used            REAL,
        field_calibrated  INTEGER NOT NULL DEFAULT 0,
        -- Filled in when the appliance has actually lived through the horizon.
        observed_c        REAL,
        observed_at       TEXT,
        observed_origin   TEXT,
        error_c           REAL,
        inside_interval   INTEGER,
        scored_at         TEXT,
        UNIQUE (asset_id, made_at, horizon_hours)
    )
    """,
    "CREATE INDEX IF NOT EXISTS forecast_target ON forecast (target_at)",
    "CREATE INDEX IF NOT EXISTS forecast_asset ON forecast (asset_id, made_at)",
    """
    CREATE TABLE IF NOT EXISTS event (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id    TEXT,
        occurred_at TEXT NOT NULL,
        kind        TEXT NOT NULL,
        detail      TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS event_time ON event (occurred_at)",
    # --- custody record, schema v3 -------------------------------------
    #
    # This is the part of the system that is supposed to be evidence, and it
    # was the only part that lived nowhere. Chains and certificates were held
    # in two module-level dictionaries in the API process, so a restart, a
    # deploy, a laptop lid, a crash between sealing a consignment and showing
    # the certificate to an auditor, silently destroyed every custody record
    # the service had ever produced. "Tamper-evident" is not a meaningful
    # property of a record that does not survive the afternoon.
    #
    # The entries are stored as rows rather than as one JSON blob per chain
    # because the chain's whole claim is per-entry: `verify()` walks the
    # entries recomputing each digest, and it has to walk what was actually
    # stored. A blob would be verified by rehydrating exactly what was written
    # and proving nothing about it.
    """
    CREATE TABLE IF NOT EXISTS consignment (
        consignment_id  TEXT PRIMARY KEY,
        product_key     TEXT NOT NULL,
        schema_version  TEXT NOT NULL,
        origin_id       TEXT,
        destination_id  TEXT,
        doses           INTEGER,
        created_at      TEXT NOT NULL,
        updated_at      TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS custody_entry (
        consignment_id  TEXT NOT NULL,
        seq             INTEGER NOT NULL,
        timestamp_iso   TEXT NOT NULL,
        event_type      TEXT NOT NULL,
        payload         TEXT NOT NULL,
        prev_hash       TEXT NOT NULL,
        entry_hash      TEXT NOT NULL,
        -- The chain is append-only, so a replayed append must not be able to
        -- write a second row at a sequence that already exists.
        PRIMARY KEY (consignment_id, seq)
    )
    """,
    "CREATE INDEX IF NOT EXISTS custody_entry_chain ON custody_entry (consignment_id, seq)",
    """
    CREATE TABLE IF NOT EXISTS certificate (
        consignment_id  TEXT PRIMARY KEY,
        facility_id     TEXT NOT NULL,
        sealed_at       TEXT NOT NULL,
        head_hash       TEXT NOT NULL,
        entry_count     INTEGER NOT NULL,
        algorithm       TEXT NOT NULL,
        signature       TEXT NOT NULL,
        -- The certificate as issued, byte for byte. The signature covers a
        -- canonical serialisation of specific fields, so re-deriving the
        -- document from the columns above and verifying THAT would be
        -- verifying a reconstruction. What was handed over is what is checked.
        document        TEXT NOT NULL
    )
    """,
]

# SAWS weather warnings, kept as received. The feed only reaches back to
# midnight UTC yesterday and the history endpoint 31 days at a time, so a
# warning that shaped a dispatch decision would otherwise be unrecoverable a
# month later. One row per (warning id, sent): every Update is its own row.
_DDL.append("""
    CREATE TABLE IF NOT EXISTS weather_warning (
        warning_id    TEXT NOT NULL,
        sent          TEXT NOT NULL,
        message_type  TEXT,
        event         TEXT NOT NULL,
        class         TEXT,
        alert_type    TEXT,
        level         INTEGER,
        start_time    TEXT,
        expires       TEXT,
        provinces     TEXT,
        area          TEXT,
        simulated     INTEGER NOT NULL DEFAULT 0,
        received_at   TEXT NOT NULL,
        document      TEXT NOT NULL,
        PRIMARY KEY (warning_id, sent, simulated)
    )
""")
_DDL.append("CREATE INDEX IF NOT EXISTS weather_warning_window "
            "ON weather_warning (start_time, expires)")

# Stock batches (schema v4). One row per delivery of one product into one
# appliance. The exposure is NOT stored: it is rebuilt from the readings taken
# while the batch was in the fridge, starting from `prior` (what the batch had
# already been through when it arrived). Storing it as well would give two
# records that could disagree.
_DDL.append("""
    CREATE TABLE IF NOT EXISTS stock_batch (
        batch_id        TEXT PRIMARY KEY,
        asset_id        TEXT NOT NULL,
        product_key     TEXT NOT NULL,
        doses           INTEGER NOT NULL DEFAULT 0,
        vials           INTEGER,
        doses_are_estimated INTEGER NOT NULL DEFAULT 0,
        lot             TEXT,
        expiry          TEXT,
        packaging       TEXT NOT NULL,
        tau_hours       REAL,
        source          TEXT NOT NULL,
        consignment_id  TEXT,
        note            TEXT,
        prior           TEXT,
        initial_temp_c  REAL,
        added_at        TEXT NOT NULL,
        removed_at      TEXT,
        removal_reason  TEXT,
        created_at      TEXT NOT NULL,
        updated_at      TEXT NOT NULL
    )
""")
_DDL.append("CREATE INDEX IF NOT EXISTS stock_batch_asset "
            "ON stock_batch (asset_id, removed_at)")

# The deployment's reference place, as set by the System Administrator. Kept
# as an append-only history: the latest row is the one in force, and every
# earlier choice stays on record so "what was this installation scoped to on
# that day?" has an answer. See lib/deployment.py.
_DDL.append("""
    CREATE TABLE IF NOT EXISTS deployment_reference (
        version         INTEGER PRIMARY KEY,
        facility_id     TEXT NOT NULL,
        radius_km       REAL NOT NULL,
        city_label      TEXT NOT NULL,
        saws_areas      TEXT NOT NULL,
        set_by          TEXT,
        set_at          TEXT NOT NULL
    )
""")

# Appliance breakdowns (schema v7): the labels the breakdown model learns
# from. One row per breakdown: when cooling was lost, when the appliance was
# back in service (NULL while it is still down), the failure mode a technician
# reported, and whether the record is from the field or a simulation. A
# breakdown that is not recorded here teaches the model that a failing
# appliance was healthy, so this is evidence, kept like the rest.
_DDL.append("""
    CREATE TABLE IF NOT EXISTS breakdown (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id      TEXT NOT NULL,
        occurred_at   TEXT NOT NULL,
        restored_at   TEXT,
        failure_mode  TEXT NOT NULL,
        source        TEXT NOT NULL,
        reported_by   TEXT,
        note          TEXT,
        recorded_at   TEXT NOT NULL,
        UNIQUE (asset_id, occurred_at)
    )
""")
_DDL.append("CREATE INDEX IF NOT EXISTS breakdown_asset ON breakdown (asset_id, occurred_at)")

# Machine-learning pipeline runs and drift checks (schema v7). The model
# artefacts themselves live in the file registry (lib/breakdown/registry.py);
# what happened, when, why and with what result is recorded here.
_DDL.append("""
    CREATE TABLE IF NOT EXISTS ml_run (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at    TEXT NOT NULL,
        finished_at   TEXT,
        trigger       TEXT NOT NULL,
        status        TEXT NOT NULL,
        model_version TEXT,
        summary       TEXT
    )
""")
# Every prediction the breakdown model made, with the inputs that moved it
# most, so "what did the model say about this appliance on that day, and
# why?" has an answer later (accountability: the explanation shown is the one
# that was recorded, not one recomputed from a newer model).
_DDL.append("""
    CREATE TABLE IF NOT EXISTS ml_prediction (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        scored_at     TEXT NOT NULL,
        model_version TEXT,
        asset_id      TEXT NOT NULL,
        status        TEXT NOT NULL,
        p_7d          REAL,
        p_30d         REAL,
        p_90d         REAL,
        median_days   REAL,
        tier          TEXT,
        why           TEXT,
        top_factors   TEXT
    )
""")
_DDL.append("CREATE INDEX IF NOT EXISTS ml_prediction_asset ON ml_prediction (asset_id, scored_at)")
_DDL.append("""
    CREATE TABLE IF NOT EXISTS ml_drift (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        checked_at    TEXT NOT NULL,
        model_version TEXT,
        retrain       INTEGER NOT NULL,
        reasons       TEXT,
        report        TEXT NOT NULL
    )
""")

# Schema v8: what surrounds each appliance.
#
# The digital twin's physics is driven by the gap between the load and the air
# AROUND the appliance. Until v8 that air temperature was the outdoor weather
# at the clinic's coordinates, which can be 5-10 degC from the room a fridge
# actually stands in. A room sensor measures it; its node can also report
# whether mains power is present, which is the only way to know when cooling
# stopped, and so the only way to measure an ice-lined fridge's latent reserve
# (its temperature is flat while the ice melts, exactly as when it is running).
_DDL += [
    """
    CREATE TABLE IF NOT EXISTS room_sensor (
        room_id      TEXT PRIMARY KEY,
        facility_id  TEXT NOT NULL,
        name         TEXT,
        sensor       TEXT,
        created_at   TEXT NOT NULL,
        updated_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS room_reading (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        room_id       TEXT NOT NULL,
        measured_at   TEXT NOT NULL,
        received_at   TEXT NOT NULL,
        ambient_c     REAL,
        mains_power   INTEGER,
        probe_origin  TEXT NOT NULL,
        sensor        TEXT,
        UNIQUE (room_id, measured_at)
    )
    """,
    "CREATE INDEX IF NOT EXISTS room_reading_time ON room_reading (room_id, measured_at)",
]

# Additive migrations for databases created under an earlier schema version.
# Each is applied on every open and ignored when the column is already there,
# so upgrading is a matter of starting the service against the existing file.
_COLUMN_MIGRATIONS = [
    "ALTER TABLE appliance ADD COLUMN decommissioned_at TEXT",
    "ALTER TABLE appliance ADD COLUMN decommission_reason TEXT",
    # Who last defined this appliance: 'config' (the asset register mirrored
    # in at start-up) or 'operator' (registered or corrected through the API).
    # It decides which one wins at the next start: configuration for a
    # configured unit nobody has edited, the operator for anything they have.
    # NULL, on a row written before this column existed, reads as 'config'.
    "ALTER TABLE appliance ADD COLUMN registered_by TEXT",
    # Every product this unit is commissioned to hold, as a JSON list. A clinic
    # fridge holds several at once, and the tightest window among what is
    # actually inside it is what governs it. NULL, on a row written before this
    # column existed, reads as "the primary product alone".
    "ALTER TABLE appliance ADD COLUMN products_allowed TEXT",
    # The tracker (vehicle asset id) carrying a consignment, so tracker fixes
    # can be read as "this consignment, en route". NULL until assigned.
    "ALTER TABLE consignment ADD COLUMN vehicle_id TEXT",
    # What a forecast row is. 'episode_holdout': the twin predicted a real
    # warming episode before learning from it, scored at once; this is the
    # accuracy evidence. 'what_if' (and NULL, on rows written before this
    # column existed): "if cooling stopped now", a counterfactual that is not
    # accuracy evidence when cooling did not stop.
    "ALTER TABLE forecast ADD COLUMN kind TEXT",
    # v8. The room sensor this appliance stands beside (NULL: the facility's
    # only room sensor if it has exactly one, otherwise none).
    "ALTER TABLE appliance ADD COLUMN room_id TEXT",
    # v8. A probe node with a second, external probe reports the air around
    # the appliance with each reading, and a node with a mains-sense input
    # reports whether power is present (1/0). NULL: not measured.
    "ALTER TABLE reading ADD COLUMN ambient_c REAL",
    "ALTER TABLE reading ADD COLUMN mains_power INTEGER",
]


class ColdProofStore:
    """The durable record. One SQLite file, opened per thread.

    Threading: FastAPI serves from a thread pool, and a `sqlite3.Connection` is
    not safe to share across threads. Rather than pass `check_same_thread=False`
    and hope, each thread gets its own connection out of thread-local storage.
    SQLite itself serialises writes, and WAL lets readers proceed while a write
    commits, which is the right trade for a workload that is almost all small
    appends and occasional range reads.
    """

    def __init__(self, path: str | os.PathLike | None = None) -> None:
        raw = path or os.environ.get("COLDPROOF_DB",
                                     "data/coldproof.sqlite3")
        self.path = Path(raw)
        self._memory = str(self.path) == ":memory:"
        self._local = threading.local()
        self._shared: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        if not self._memory:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._migrate()

    # -- connections ---------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            ":memory:" if self._memory else str(self.path),
            timeout=30.0,
            isolation_level=None,          # autocommit; we manage transactions
            check_same_thread=False if self._memory else True,
        )
        conn.row_factory = sqlite3.Row
        if not self._memory:
            # Write-ahead logging: atomic commits that survive a power cut, and
            # readers that do not block behind a writer. The single most
            # important setting here, given what interrupts this system.
            conn.execute("PRAGMA journal_mode=WAL")
        # NORMAL rather than FULL: one fsync per checkpoint instead of one per
        # commit. With WAL this risks losing only the last few commits on an OS
        # crash (not on an application crash), which is the right trade against
        # fsyncing on every five-minute reading.
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    @property
    def conn(self) -> sqlite3.Connection:
        # An in-memory database exists only inside its connection, so a
        # thread-local one would give every thread an empty database. Tests use
        # in-memory; production never does.
        if self._memory:
            with self._lock:
                if self._shared is None:
                    self._shared = self._connect()
                return self._shared
        existing = getattr(self._local, "conn", None)
        if existing is None:
            existing = self._connect()
            self._local.conn = existing
        return existing

    def close(self) -> None:
        for conn in (getattr(self._local, "conn", None), self._shared):
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        self._local = threading.local()
        self._shared = None

    def _migrate(self) -> None:
        conn = self.conn
        with self._lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for statement in _DDL:
                    conn.execute(statement)
                # Columns added after v1. `CREATE TABLE IF NOT EXISTS` is a
                # no-op on a database that already has the table, so a new
                # column has to be added explicitly or an existing file keeps
                # the old shape and every query against the new column fails.
                for statement in _COLUMN_MIGRATIONS:
                    try:
                        conn.execute(statement)
                    except sqlite3.OperationalError as exc:
                        if "duplicate column" not in str(exc).lower():
                            raise
                row = conn.execute(
                    "SELECT MAX(version) AS v FROM schema_version").fetchone()
                current = (row["v"] if row and row["v"] is not None else 0)
                if current < SCHEMA_VERSION:
                    conn.execute(
                        "INSERT INTO schema_version (version, applied_at) "
                        "VALUES (?, ?)", (SCHEMA_VERSION, _now_iso()))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        if not self._memory:
            logger.info("[STORE] %s ready (schema v%d).", self.path,
                        SCHEMA_VERSION)

    # -- appliances ----------------------------------------------------
    def upsert_appliance(self, record: dict) -> None:
        """Record an appliance's registration. Never loses `created_at`."""
        now = _now_iso()
        self.conn.execute(
            """
            INSERT INTO appliance (asset_id, facility_id, kind, product_key,
                k_per_hour, latent_reserve_hours, setpoint_c, alarm_min_c,
                alarm_max_c, appliance_model, sensor_key, doses, vials,
                doses_are_estimated, registered_by, products_allowed, room_id,
                created_at, updated_at)
            VALUES (:asset_id, :facility_id, :kind, :product_key, :k_per_hour,
                :latent_reserve_hours, :setpoint_c, :alarm_min_c, :alarm_max_c,
                :appliance_model, :sensor_key, :doses, :vials,
                :doses_are_estimated, :registered_by, :products_allowed, :room_id,
                :created_at, :updated_at)
            ON CONFLICT (asset_id) DO UPDATE SET
                -- COALESCE, not plain assignment. A caller that passes a
                -- PARTIAL record -- "just correct the dose count" -- would
                -- otherwise null every field it did not mention, which is how
                -- an appliance silently loses the alarm thresholds that decide
                -- when it is at risk. Caught by a test that updated only the
                -- dose count and watched alarm_max_c become NULL. To clear a
                -- field deliberately, pass the whole record with that field
                -- explicitly set; there is no way to do it by omission, and
                -- that asymmetry is the point.
                facility_id = COALESCE(excluded.facility_id, appliance.facility_id),
                kind = COALESCE(excluded.kind, appliance.kind),
                product_key = COALESCE(excluded.product_key, appliance.product_key),
                k_per_hour = COALESCE(excluded.k_per_hour, appliance.k_per_hour),
                latent_reserve_hours = COALESCE(excluded.latent_reserve_hours,
                                                appliance.latent_reserve_hours),
                setpoint_c = COALESCE(excluded.setpoint_c, appliance.setpoint_c),
                alarm_min_c = COALESCE(excluded.alarm_min_c, appliance.alarm_min_c),
                alarm_max_c = COALESCE(excluded.alarm_max_c, appliance.alarm_max_c),
                appliance_model = COALESCE(excluded.appliance_model,
                                           appliance.appliance_model),
                sensor_key = COALESCE(excluded.sensor_key, appliance.sensor_key),
                doses = COALESCE(excluded.doses, appliance.doses),
                products_allowed = COALESCE(excluded.products_allowed,
                                            appliance.products_allowed),
                vials = COALESCE(excluded.vials, appliance.vials),
                room_id = COALESCE(excluded.room_id, appliance.room_id),
                doses_are_estimated = excluded.doses_are_estimated,
                -- An operator's edit is never demoted back to configuration by
                -- the start-up mirror.
                registered_by = CASE
                    WHEN appliance.registered_by = 'operator' THEN 'operator'
                    ELSE COALESCE(excluded.registered_by, appliance.registered_by)
                END,
                updated_at = excluded.updated_at
            """,
            {
                "asset_id": record["asset_id"],
                "facility_id": record.get("facility_id", "UNASSIGNED"),
                "kind": record.get("kind"),
                "product_key": record.get("product_key") or record.get("product"),
                "k_per_hour": record.get("k_per_hour"),
                "latent_reserve_hours": record.get("latent_reserve_hours"),
                "setpoint_c": record.get("setpoint_c"),
                "alarm_min_c": record.get("alarm_min_c"),
                "alarm_max_c": record.get("alarm_max_c"),
                "appliance_model": record.get("appliance_model"),
                "sensor_key": record.get("sensor_key") or record.get("sensor"),
                "doses": record.get("doses"),
                "vials": record.get("vials"),
                "doses_are_estimated": int(bool(record.get("doses_are_estimated"))),
                "registered_by": record.get("registered_by"),
                "products_allowed": (json.dumps(record["products_allowed"])
                                     if record.get("products_allowed") else None),
                "room_id": record.get("room_id") or None,
                "created_at": now, "updated_at": now,
            })

    def appliances(self, include_decommissioned: bool = False) -> list[dict]:
        """The registered estate. Retired units are excluded by default.

        `include_decommissioned=True` is for the audit view and for anything
        that has to explain a historical reading, the appliance a 2024 freeze
        excursion belongs to still has to be nameable in 2027, long after the
        unit itself went to the scrapyard.
        """
        where = "" if include_decommissioned else " WHERE decommissioned_at IS NULL"
        return [self._appliance_row(r) for r in self.conn.execute(
            "SELECT * FROM appliance%s ORDER BY facility_id, asset_id" % where)]

    @staticmethod
    def _appliance_row(row) -> dict:
        """One appliance row with its product list decoded."""
        record = dict(row)
        raw = record.get("products_allowed")
        try:
            record["products_allowed"] = json.loads(raw) if raw else []
        except (TypeError, ValueError):
            record["products_allowed"] = []
        return record

    def appliance(self, asset_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM appliance WHERE asset_id = ?", (asset_id,)).fetchone()
        return self._appliance_row(row) if row else None

    # -- retirement ----------------------------------------------------
    #
    # Two verbs, and the difference between them is the whole argument.
    #
    # `decommission` is what almost every real removal is: the unit was sold,
    # scrapped, moved to a facility this instance does not cover, or registered
    # by mistake after it had already recorded readings. It leaves the live
    # estate at once, no card, no ranking, no dispatch candidacy, and every
    # row it ever wrote stays. The custody record of a batch that sat in that
    # fridge is still answerable, which is the entire claim this system makes.
    #
    # `purge` destroys the evidence. It exists because a typo registration with
    # three simulated readings should not haunt the estate forever, and because
    # a system with no way to remove anything grows a graveyard that nobody
    # trusts. It is irreversible, it is never the default, and it reports what
    # it destroyed so the act itself is legible.

    def decommission_appliance(self, asset_id: str,
                               reason: str | None = None) -> bool:
        """Retire an appliance, keeping every row attached to it.

        Returns False when there is no such appliance. Re-decommissioning an
        already-retired unit refreshes the reason and keeps the original date:
        the moment it left service is a fact, not something a second click
        should move.
        """
        now = _now_iso()
        cursor = self.conn.execute(
            "UPDATE appliance SET decommissioned_at = COALESCE(decommissioned_at, ?), "
            "decommission_reason = ?, updated_at = ? WHERE asset_id = ?",
            (now, reason, now, asset_id))
        if cursor.rowcount:
            self.record_event("appliance_decommissioned",
                              {"reason": reason}, asset_id=asset_id)
        return bool(cursor.rowcount)

    def restore_appliance(self, asset_id: str) -> bool:
        """Undo a decommission. Possible precisely because nothing was destroyed."""
        now = _now_iso()
        cursor = self.conn.execute(
            "UPDATE appliance SET decommissioned_at = NULL, "
            "decommission_reason = NULL, updated_at = ? "
            "WHERE asset_id = ? AND decommissioned_at IS NOT NULL",
            (now, asset_id))
        if cursor.rowcount:
            self.record_event("appliance_restored", None, asset_id=asset_id)
        return bool(cursor.rowcount)

    def purge_appliance(self, asset_id: str) -> dict:
        """Destroy an appliance and everything recorded about it.

        Irreversible. Returns the row counts removed per table, so the caller
        can tell the operator exactly what was destroyed rather than reporting
        a bare success, "deleted 4,312 readings and 118 scored forecasts" is
        the sentence that makes someone check they meant it.
        """
        removed: dict[str, int] = {}
        # Resolved BEFORE the lock is taken: the `conn` property locks too, and
        # `threading.Lock` is not reentrant, so touching it from inside the
        # block deadlocks the calling thread outright.
        conn = self.conn
        with self._lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for table in ("reading", "position", "calibration", "forecast",
                              "stock_batch"):
                    cursor = conn.execute(
                        "DELETE FROM %s WHERE asset_id = ?" % table, (asset_id,))
                    removed[table] = cursor.rowcount or 0
                cursor = conn.execute(
                    "DELETE FROM appliance WHERE asset_id = ?", (asset_id,))
                removed["appliance"] = cursor.rowcount or 0
                # An archived twin carries this appliance's learned decay
                # constant and its whole calibration history. That is part of
                # the record the operator asked to destroy, so it goes with it.
                cursor = conn.execute(
                    "DELETE FROM event WHERE asset_id = ? AND kind = ?",
                    (asset_id, "twin_archived"))
                removed["archived_twin"] = cursor.rowcount or 0
                # Stock movements name lots and dose counts: part of the record
                # being destroyed, like the batches themselves.
                cursor = conn.execute(
                    "DELETE FROM event WHERE asset_id = ? AND kind IN "
                    "('stock_added', 'stock_removed', 'exposure_reset')", (asset_id,))
                removed["stock_events"] = cursor.rowcount or 0
                # The event row deliberately OUTLIVES the purge. Something has
                # to say that a purge happened, or a destroyed record and one
                # that never existed look identical from the outside.
                conn.execute(
                    "INSERT INTO event (asset_id, occurred_at, kind, detail) "
                    "VALUES (?, ?, ?, ?)",
                    (asset_id, _now_iso(), "appliance_purged",
                     json.dumps(removed)))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return removed

    # -- readings ------------------------------------------------------
    # -- stock batches --------------------------------------------------
    def upsert_batch(self, record: dict) -> None:
        """Insert or update one stock batch. `created_at` is never lost."""
        now = _now_iso()
        self.conn.execute(
            """
            INSERT INTO stock_batch (batch_id, asset_id, product_key, doses,
                vials, doses_are_estimated, lot, expiry, packaging, tau_hours,
                source, consignment_id, note, prior, initial_temp_c, added_at,
                removed_at, removal_reason, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(batch_id) DO UPDATE SET
                doses = excluded.doses, vials = excluded.vials,
                doses_are_estimated = excluded.doses_are_estimated,
                lot = excluded.lot, expiry = excluded.expiry,
                packaging = excluded.packaging, tau_hours = excluded.tau_hours,
                note = excluded.note, removed_at = excluded.removed_at,
                removal_reason = excluded.removal_reason,
                updated_at = excluded.updated_at
            """,
            (record["batch_id"], record["asset_id"], record["product_key"],
             int(record.get("doses") or 0), record.get("vials"),
             1 if record.get("doses_are_estimated") else 0,
             record.get("lot") or "", record.get("expiry") or "",
             record["packaging"], record.get("tau_hours"),
             record.get("source") or "manual", record.get("consignment_id"),
             record.get("note") or "",
             json.dumps(record.get("prior") or {}, sort_keys=True),
             record.get("initial_temp_c"), record["added_at"],
             record.get("removed_at"), record.get("removal_reason"), now, now))

    def batches_for(self, asset_id: str | None = None,
                    include_removed: bool = True) -> list[dict]:
        """Batches in the order they went in. Oldest first."""
        sql = "SELECT * FROM stock_batch"
        clauses, args = [], []
        if asset_id is not None:
            clauses.append("asset_id = ?")
            args.append(asset_id)
        if not include_removed:
            clauses.append("removed_at IS NULL")
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY added_at ASC, batch_id ASC"
        out = []
        for row in self.conn.execute(sql, args).fetchall():
            d = dict(row)
            try:
                d["prior"] = json.loads(d.get("prior") or "{}")
            except (TypeError, ValueError):
                d["prior"] = {}
            d["doses_are_estimated"] = bool(d.get("doses_are_estimated"))
            out.append(d)
        return out

    def batch(self, batch_id: str) -> dict | None:
        rows = [b for b in self.batches_for() if b["batch_id"] == batch_id]
        return rows[0] if rows else None

    def record_reading(self, asset_id: str, measured_at: str, temp_c: float,
                       probe_origin: str, humidity_pct: float | None = None,
                       sensor: str | None = None,
                       received_at: str | None = None,
                       ambient_c: float | None = None,
                       mains_power: bool | None = None) -> bool:
        """Append one reading. Returns False if it was a duplicate replay."""
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO reading (asset_id, measured_at, received_at,"
            " temp_c, humidity_pct, probe_origin, sensor, ambient_c, mains_power)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (asset_id, measured_at, received_at or _now_iso(), float(temp_c),
             humidity_pct, probe_origin or "unknown", sensor,
             None if ambient_c is None else float(ambient_c),
             None if mains_power is None else int(bool(mains_power))))
        return cursor.rowcount > 0

    def record_readings(self, rows: Iterable[dict]) -> int:
        """Bulk append in one transaction. Used to rehydrate and to import."""
        payload = [(r["asset_id"], r["measured_at"],
                    r.get("received_at") or _now_iso(), float(r["temp_c"]),
                    r.get("humidity_pct"), r.get("probe_origin") or "unknown",
                    r.get("sensor"), r.get("ambient_c"),
                    None if r.get("mains_power") is None else int(bool(r["mains_power"])))
                   for r in rows]
        if not payload:
            return 0
        conn = self.conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            cursor = conn.executemany(
                "INSERT OR IGNORE INTO reading (asset_id, measured_at,"
                " received_at, temp_c, humidity_pct, probe_origin, sensor,"
                " ambient_c, mains_power)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", payload)
            inserted = cursor.rowcount
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return max(0, inserted)

    def readings_for(self, asset_id: str, limit: int = 500,
                     since: str | None = None) -> list[dict]:
        """Most recent `limit` readings, oldest first.

        Ordered by MEASUREMENT time, not insertion order, so a replayed buffer
        sits in its proper place on the time axis rather than at the end.
        """
        if since:
            rows = self.conn.execute(
                "SELECT * FROM reading WHERE asset_id = ? AND measured_at >= ?"
                " ORDER BY measured_at ASC LIMIT ?",
                (asset_id, since, limit)).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM (SELECT * FROM reading WHERE asset_id = ?"
                " ORDER BY measured_at DESC LIMIT ?) ORDER BY measured_at ASC",
                (asset_id, limit)).fetchall()
        return [dict(r) for r in rows]

    def reading_before(self, asset_id: str, before_iso: str) -> dict | None:
        """The last reading measured strictly before `before_iso`, if any."""
        row = self.conn.execute(
            "SELECT * FROM reading WHERE asset_id = ? AND measured_at < ?"
            " ORDER BY measured_at DESC LIMIT 1", (asset_id, before_iso)).fetchone()
        return dict(row) if row else None

    # -- rooms: the air around the appliances, and mains power ---------
    def upsert_room(self, room_id: str, facility_id: str, name: str = "",
                    sensor: str | None = None) -> None:
        now = _now_iso()
        self.conn.execute(
            "INSERT INTO room_sensor (room_id, facility_id, name, sensor, created_at,"
            " updated_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (room_id) DO UPDATE SET"
            " facility_id = excluded.facility_id, name = COALESCE(NULLIF(excluded.name, ''),"
            " room_sensor.name), sensor = COALESCE(excluded.sensor, room_sensor.sensor),"
            " updated_at = excluded.updated_at",
            (room_id, facility_id, name or "", sensor, now, now))

    def rooms(self, facility_id: str | None = None) -> list[dict]:
        if facility_id:
            rows = self.conn.execute("SELECT * FROM room_sensor WHERE facility_id = ?"
                                     " ORDER BY room_id", (facility_id,))
        else:
            rows = self.conn.execute("SELECT * FROM room_sensor ORDER BY facility_id, room_id")
        return [dict(r) for r in rows]

    def room(self, room_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM room_sensor WHERE room_id = ?",
                                (room_id,)).fetchone()
        return dict(row) if row else None

    def record_room_reading(self, room_id: str, measured_at: str,
                            ambient_c: float | None, mains_power: bool | None,
                            probe_origin: str, sensor: str | None = None) -> bool:
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO room_reading (room_id, measured_at, received_at,"
            " ambient_c, mains_power, probe_origin, sensor) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (room_id, measured_at, _now_iso(),
             None if ambient_c is None else float(ambient_c),
             None if mains_power is None else int(bool(mains_power)),
             probe_origin or "unknown", sensor))
        return cursor.rowcount > 0

    def room_readings(self, room_id: str, since: str | None = None,
                      until: str | None = None, limit: int = 20000) -> list[dict]:
        """Oldest first, by measurement time."""
        clause, params = "", [room_id]
        if since:
            clause += " AND measured_at >= ?"
            params.append(since)
        if until:
            clause += " AND measured_at <= ?"
            params.append(until)
        params.append(limit)
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM (SELECT * FROM room_reading WHERE room_id = ?" + clause +
            " ORDER BY measured_at DESC LIMIT ?) ORDER BY measured_at ASC", params)]

    def surroundings(self, asset_id: str, room_id: str | None,
                     since: str | None = None, until: str | None = None,
                     limit: int = 20000) -> list[dict]:
        """Everything measured about an appliance's surroundings, oldest first:
        `measured_at`, `ambient_c` (or None), `mains_power` (True/False/None),
        `probe_origin` and `via` ('appliance_node' or 'room_sensor')."""
        out = []
        clause, params = "", [asset_id]
        if since:
            clause += " AND measured_at >= ?"
            params.append(since)
        if until:
            clause += " AND measured_at <= ?"
            params.append(until)
        params.append(limit)
        for r in self.conn.execute(
                "SELECT measured_at, ambient_c, mains_power, probe_origin FROM reading"
                " WHERE asset_id = ? AND (ambient_c IS NOT NULL OR mains_power IS NOT NULL)"
                + clause + " ORDER BY measured_at DESC LIMIT ?", params):
            out.append({**dict(r), "via": "appliance_node"})
        if room_id:
            for r in self.room_readings(room_id, since, until, limit):
                out.append({"measured_at": r["measured_at"], "ambient_c": r["ambient_c"],
                            "mains_power": r["mains_power"], "probe_origin": r["probe_origin"],
                            "via": "room_sensor"})
        for r in out:
            if r["mains_power"] is not None:
                r["mains_power"] = bool(r["mains_power"])
        out.sort(key=lambda r: (_parse_iso(r["measured_at"]) or datetime.min.replace(
            tzinfo=timezone.utc)))
        return out

    def reading_counts(self) -> dict[str, int]:
        return {r["asset_id"]: r["n"] for r in self.conn.execute(
            "SELECT asset_id, COUNT(*) AS n FROM reading GROUP BY asset_id")}

    def origin_counts(self) -> dict[str, int]:
        """How many readings came from each kind of source.

        The honest headline for "is any of this real": a store whose readings
        are all `local_sim` says so in one query.
        """
        return {r["probe_origin"]: r["n"] for r in self.conn.execute(
            "SELECT probe_origin, COUNT(*) AS n FROM reading"
            " GROUP BY probe_origin ORDER BY n DESC")}

    def prune_readings(self, keep_per_asset: int = 50000) -> int:
        """Bound the table. Deletes the OLDEST readings beyond the cap."""
        removed = 0
        for asset_id in [r["asset_id"] for r in self.conn.execute(
                "SELECT DISTINCT asset_id FROM reading")]:
            cursor = self.conn.execute(
                "DELETE FROM reading WHERE asset_id = ? AND id NOT IN ("
                " SELECT id FROM reading WHERE asset_id = ?"
                " ORDER BY measured_at DESC LIMIT ?)",
                (asset_id, asset_id, keep_per_asset))
            removed += cursor.rowcount or 0
        return removed

    # -- positions -----------------------------------------------------
    def record_position(self, asset_id: str, measured_at: str, lon: float,
                        lat: float, speed_kmh: float | None = None,
                        bearing_deg: float | None = None,
                        accuracy_m: float | None = None,
                        battery_pct: float | None = None,
                        source: str | None = None,
                        device_id: str | None = None) -> bool:
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO position (asset_id, measured_at, lon, lat,"
            " speed_kmh, bearing_deg, accuracy_m, battery_pct, source, device_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (asset_id, measured_at, float(lon), float(lat), speed_kmh,
             bearing_deg, accuracy_m, battery_pct, source, device_id))
        return cursor.rowcount > 0

    def positions_for(self, asset_id: str, limit: int = 500) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM (SELECT * FROM position WHERE asset_id = ?"
            " ORDER BY measured_at DESC LIMIT ?) ORDER BY measured_at ASC",
            (asset_id, limit)).fetchall()
        return [dict(r) for r in rows]

    def tracked_assets(self) -> list[str]:
        return [r["asset_id"] for r in self.conn.execute(
            "SELECT DISTINCT asset_id FROM position ORDER BY asset_id")]

    # -- calibrations --------------------------------------------------
    def record_calibration(self, record: dict) -> None:
        self.conn.execute(
            "INSERT INTO calibration (asset_id, occurred_at, trigger, source,"
            " samples, ambient_c, k_measured, r_squared, k_before, k_after,"
            " accepted, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (record["asset_id"], record.get("occurred_at") or _now_iso(),
             record.get("trigger", "manual"), record.get("source", "unknown"),
             record.get("samples"), record.get("ambient_c"),
             record.get("k_measured"), record.get("r_squared"),
             record.get("k_before"), record.get("k_after"),
             int(bool(record.get("accepted"))), record.get("reason")))

    def calibrations_for(self, asset_id: str, limit: int = 100) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM calibration WHERE asset_id = ?"
            " ORDER BY occurred_at DESC LIMIT ?", (asset_id, limit))]

    # -- events --------------------------------------------------------
    def events(self, kind: str | None = None, asset_id: str | None = None,
               limit: int = 100) -> list[dict]:
        """Recorded events, newest first.

        The event log started as a write-only audit trail. It is now also read
        back: a decommissioned appliance's twin is archived here, so restoring
        it has to be able to find what that appliance had learned rather than
        rebuilding it from the configured prior and calling the result
        recovered.
        """
        clauses, params = [], []
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        if asset_id is not None:
            clauses.append("asset_id = ?")
            params.append(asset_id)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(int(limit))
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM event%s ORDER BY id DESC LIMIT ?" % where, params)]

    def record_event(self, kind: str, detail: Any = None,
                     asset_id: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO event (asset_id, occurred_at, kind, detail)"
            " VALUES (?, ?, ?, ?)",
            (asset_id, _now_iso(), kind,
             detail if isinstance(detail, str) or detail is None
             else json.dumps(detail, default=str)))

    # -- breakdowns (labels for the breakdown model) ------------------------
    def record_breakdown(self, asset_id: str, occurred_at: str, failure_mode: str,
                         source: str = "field", restored_at: str | None = None,
                         reported_by: str | None = None, note: str | None = None) -> dict:
        """Record one breakdown. Idempotent on (asset_id, occurred_at)."""
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO breakdown (asset_id, occurred_at, restored_at,"
            " failure_mode, source, reported_by, note, recorded_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (asset_id, occurred_at, restored_at, failure_mode, source, reported_by,
             note, _now_iso()))
        row = self.conn.execute(
            "SELECT * FROM breakdown WHERE asset_id = ? AND occurred_at = ?",
            (asset_id, occurred_at)).fetchone()
        return dict(row) | {"created": cursor.rowcount > 0}

    def mark_restored(self, breakdown_id: int, restored_at: str) -> dict | None:
        self.conn.execute("UPDATE breakdown SET restored_at = ? WHERE id = ?",
                          (restored_at, int(breakdown_id)))
        return self.breakdown(breakdown_id)

    def breakdown(self, breakdown_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM breakdown WHERE id = ?",
                                (int(breakdown_id),)).fetchone()
        return dict(row) if row else None

    def breakdowns(self, asset_id: str | None = None, limit: int = 10000) -> list[dict]:
        if asset_id:
            rows = self.conn.execute(
                "SELECT * FROM breakdown WHERE asset_id = ? ORDER BY occurred_at", (asset_id,))
        else:
            rows = self.conn.execute(
                "SELECT * FROM breakdown ORDER BY occurred_at LIMIT ?", (int(limit),))
        return [dict(r) for r in rows]

    def open_breakdown(self, asset_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM breakdown WHERE asset_id = ? AND restored_at IS NULL"
            " ORDER BY occurred_at DESC LIMIT 1", (asset_id,)).fetchone()
        return dict(row) if row else None

    def all_readings(self, asset_ids: Iterable[str] | None = None,
                     since: str | None = None) -> list[dict]:
        """Every reading (optionally for some appliances, since a moment)."""
        clauses, params = [], []
        if asset_ids is not None:
            ids = list(asset_ids)
            if not ids:
                return []
            clauses.append("asset_id IN (%s)" % ",".join("?" * len(ids)))
            params += ids
        if since:
            clauses.append("measured_at >= ?")
            params.append(since)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self.conn.execute(
            "SELECT asset_id, measured_at, temp_c, humidity_pct, probe_origin FROM reading"
            + where + " ORDER BY asset_id, measured_at", params)
        return [dict(r) for r in rows]

    def reading_total(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) AS n FROM reading").fetchone()
        return int(row["n"]) if row else 0

    # -- machine-learning runs and drift ------------------------------------
    def start_ml_run(self, trigger: str) -> int:
        cursor = self.conn.execute(
            "INSERT INTO ml_run (started_at, trigger, status) VALUES (?, ?, 'running')",
            (_now_iso(), trigger))
        return int(cursor.lastrowid)

    def finish_ml_run(self, run_id: int, status: str, model_version: str | None,
                      summary: Any) -> None:
        self.conn.execute(
            "UPDATE ml_run SET finished_at = ?, status = ?, model_version = ?, summary = ?"
            " WHERE id = ?", (_now_iso(), status, model_version,
                              json.dumps(summary, default=str), int(run_id)))

    def ml_runs(self, limit: int = 50) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM ml_run ORDER BY id DESC LIMIT ?", (int(limit),))
        out = []
        for r in rows:
            d = dict(r)
            d["summary"] = json.loads(d["summary"]) if d.get("summary") else None
            out.append(d)
        return out

    def record_predictions(self, rows: Iterable[dict], model_version: str | None) -> int:
        now = _now_iso()
        payload = []
        for r in rows:
            def f(k):
                v = r.get(k)
                try:
                    return None if v is None or v != v else float(v)
                except (TypeError, ValueError):
                    return None
            payload.append((now, model_version, r["asset_id"], r.get("status") or "",
                            f("p_7d"), f("p_30d"), f("p_90d"), f("median_days"), r.get("tier"),
                            r.get("why"), json.dumps(r.get("top_factors"), default=str)
                            if r.get("top_factors") else None))
        if not payload:
            return 0
        self.conn.executemany(
            "INSERT INTO ml_prediction (scored_at, model_version, asset_id, status, p_7d, p_30d,"
            " p_90d, median_days, tier, why, top_factors) VALUES (?,?,?,?,?,?,?,?,?,?,?)", payload)
        return len(payload)

    def prediction_history(self, asset_id: str, limit: int = 200) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM ml_prediction WHERE asset_id = ? ORDER BY id DESC LIMIT ?",
            (asset_id, int(limit)))
        out = []
        for r in rows:
            d = dict(r)
            d["top_factors"] = json.loads(d["top_factors"]) if d.get("top_factors") else []
            out.append(d)
        return out

    def record_drift(self, report: dict) -> int:
        cursor = self.conn.execute(
            "INSERT INTO ml_drift (checked_at, model_version, retrain, reasons, report)"
            " VALUES (?, ?, ?, ?, ?)",
            (report.get("checked_at") or _now_iso(), report.get("model_version"),
             1 if report.get("retrain") else 0, json.dumps(report.get("reasons") or []),
             json.dumps(report, default=str)))
        return int(cursor.lastrowid)

    def drift_reports(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM ml_drift ORDER BY id DESC LIMIT ?",
                                 (int(limit),))
        return [json.loads(r["report"]) | {"id": r["id"]} for r in rows]

    # -- custody record -------------------------------------------------
    # -- weather warnings --------------------------------------------------
    def record_warnings(self, rows: Iterable[dict]) -> int:
        """Keep every warning message received. Idempotent on (id, sent)."""
        now = _now_iso()
        written = 0
        with self._lock:
            for row in rows or []:
                if row.get("id") is None or not row.get("sent"):
                    continue
                cursor = self.conn.execute(
                    """INSERT OR IGNORE INTO weather_warning (warning_id, sent,
                       message_type, event, class, alert_type, level,
                       start_time, expires, provinces, area, simulated,
                       received_at, document)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (str(row["id"]), row["sent"], row.get("message_type"),
                     row.get("event") or "", row.get("class"),
                     row.get("alert_type"), row.get("level"),
                     row.get("start_time"), row.get("expires"),
                     ",".join(row.get("provinces") or []), row.get("area"),
                     int(bool(row.get("simulated"))), now,
                     json.dumps(row, sort_keys=True, default=str)))
                written += cursor.rowcount
            self.conn.commit()
        return written

    def warnings_between(self, start_iso: str, end_iso: str,
                         include_simulated: bool = False) -> list[dict]:
        """Stored warning messages whose active window overlaps [start, end]."""
        sql = ("SELECT document FROM weather_warning WHERE "
               "(start_time IS NULL OR start_time <= ?) AND "
               "(expires IS NULL OR expires >= ?)")
        if not include_simulated:
            sql += " AND simulated = 0"
        return [json.loads(r["document"]) for r in self.conn.execute(
            sql + " ORDER BY start_time", (end_iso, start_iso))]

    def upsert_consignment(self, consignment_id: str, product_key: str,
                           schema_version: str = "1.0",
                           origin_id: str | None = None,
                           destination_id: str | None = None,
                           doses: int | None = None) -> None:
        now = _now_iso()
        self.conn.execute(
            """
            INSERT INTO consignment (consignment_id, product_key,
                schema_version, origin_id, destination_id, doses,
                created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (consignment_id) DO UPDATE SET
                origin_id = COALESCE(excluded.origin_id, consignment.origin_id),
                destination_id = COALESCE(excluded.destination_id,
                                          consignment.destination_id),
                doses = COALESCE(excluded.doses, consignment.doses),
                updated_at = excluded.updated_at
            """,
            (consignment_id, product_key, schema_version, origin_id,
             destination_id, doses, now, now))

    def append_custody_entry(self, consignment_id: str, entry: dict) -> None:
        """Persist one chain entry.

        `INSERT OR IGNORE` on (consignment_id, seq): the chain is append-only,
        so a retried append must not be able to write a second row at a
        sequence that already exists. Silently ignoring a duplicate is right
        here and would be wrong almost anywhere else, the hash chain itself is
        what detects a genuine conflict, because a different entry at the same
        sequence produces a different digest and `verify()` reports the break.
        """
        self.conn.execute(
            "INSERT OR IGNORE INTO custody_entry (consignment_id, seq, "
            "timestamp_iso, event_type, payload, prev_hash, entry_hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (consignment_id, int(entry["seq"]), entry["timestamp_iso"],
             entry["event_type"], json.dumps(entry["payload"], default=str),
             entry["prev_hash"], entry["entry_hash"]))

    def custody_entries(self, consignment_id: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM custody_entry WHERE consignment_id = ? ORDER BY seq",
            (consignment_id,))
        out = []
        for row in rows:
            record = dict(row)
            try:
                record["payload"] = json.loads(record["payload"])
            except (TypeError, ValueError):
                record["payload"] = {}
            out.append(record)
        return out

    def record_certificate(self, certificate: dict) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO certificate (consignment_id, facility_id, "
            "sealed_at, head_hash, entry_count, algorithm, signature, document)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (certificate["consignment_id"], certificate["facility_id"],
             certificate["sealed_at"], certificate["head_hash"],
             int(certificate["entry_count"]), certificate["algorithm"],
             certificate["signature"],
             json.dumps(certificate, default=str, sort_keys=True)))

    def certificate(self, consignment_id: str) -> dict | None:
        """The certificate exactly as issued.

        Returned from the stored `document`, not rebuilt from the columns: the
        signature covers a canonical serialisation of specific fields, so a
        reconstruction that verified would only prove the reconstruction was
        self-consistent. The columns exist for querying; the document is the
        evidence.
        """
        row = self.conn.execute(
            "SELECT document FROM certificate WHERE consignment_id = ?",
            (consignment_id,)).fetchone()
        if row is None:
            return None
        try:
            return json.loads(row["document"])
        except (TypeError, ValueError):                          # pragma: no cover
            return None

    def set_consignment_vehicle(self, consignment_id: str,
                                vehicle_id: str | None) -> bool:
        cur = self.conn.execute(
            "UPDATE consignment SET vehicle_id = ?, updated_at = ? "
            "WHERE consignment_id = ?", (vehicle_id, _now_iso(), consignment_id))
        return cur.rowcount > 0

    # -- deployment reference place ------------------------------------
    def record_reference(self, facility_id: str, radius_km: float,
                         city_label: str, saws_areas: list[str],
                         set_by: str | None = None) -> dict:
        row = self.conn.execute(
            "SELECT MAX(version) AS v FROM deployment_reference").fetchone()
        version = int((row["v"] if row and row["v"] is not None else 0)) + 1
        record = {"version": version, "facility_id": facility_id,
                  "radius_km": float(radius_km), "city_label": city_label,
                  "saws_areas": list(saws_areas), "set_by": set_by,
                  "set_at": _now_iso()}
        self.conn.execute(
            "INSERT INTO deployment_reference (version, facility_id, radius_km,"
            " city_label, saws_areas, set_by, set_at) VALUES (?,?,?,?,?,?,?)",
            (version, facility_id, float(radius_km), city_label,
             json.dumps(list(saws_areas)), set_by, record["set_at"]))
        return record

    def reference(self) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM deployment_reference ORDER BY version DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        record = dict(row)
        try:
            record["saws_areas"] = json.loads(record["saws_areas"] or "[]")
        except (TypeError, ValueError):
            record["saws_areas"] = []
        return record

    def reference_history(self, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM deployment_reference ORDER BY version DESC LIMIT ?",
            (limit,))
        out = []
        for r in rows:
            d = dict(r)
            d["saws_areas"] = json.loads(d.get("saws_areas") or "[]")
            out.append(d)
        return out

    def consignments(self, limit: int = 500) -> list[dict]:
        rows = self.conn.execute(
            "SELECT c.*, "
            "  (SELECT COUNT(*) FROM custody_entry e "
            "    WHERE e.consignment_id = c.consignment_id) AS entry_count, "
            "  (SELECT cert.sealed_at FROM certificate cert "
            "    WHERE cert.consignment_id = c.consignment_id) AS sealed_at "
            "FROM consignment c ORDER BY c.created_at DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    # -- forecasts, and scoring them -----------------------------------
    def record_forecast(self, asset_id: str, horizon_hours: float,
                        predicted_c: float, lower_c: float | None = None,
                        upper_c: float | None = None,
                        start_c: float | None = None,
                        ambient_c: float | None = None,
                        k_used: float | None = None,
                        field_calibrated: bool = False,
                        made_at: str | None = None, kind: str = "what_if") -> str:
        """Write a prediction down BEFORE its outcome is known.

        Returns the target timestamp. Predictions recorded after the fact are
        not predictions, so this is deliberately the only way a forecast enters
        the table, and `made_at` defaults to now.
        """
        made = _parse_iso(made_at) or datetime.now(timezone.utc)
        target = made + timedelta(hours=float(horizon_hours))
        self.conn.execute(
            "INSERT OR IGNORE INTO forecast (asset_id, made_at, horizon_hours,"
            " target_at, predicted_c, lower_c, upper_c, start_c, ambient_c,"
            " k_used, field_calibrated, kind)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (asset_id, made.isoformat(), float(horizon_hours),
             target.isoformat(), float(predicted_c), lower_c, upper_c,
             start_c, ambient_c, k_used, int(bool(field_calibrated)), kind))
        return target.isoformat()

    def record_holdout(self, asset_id: str, made_at: str, horizon_hours: float,
                       predicted_c: float, lower_c: float, upper_c: float,
                       observed_c: float, observed_origin: str, start_c: float,
                       ambient_c: float, k_used: float, field_calibrated: bool) -> bool:
        """One point of an out-of-sample episode check, already scored.

        The prediction was made by the twin before it learned from the episode
        (see `AssetTwin.holdout_check`), so it is a genuine forecast even
        though it is written down alongside its outcome.
        """
        made = _parse_iso(made_at)
        if made is None:
            return False
        target = made + timedelta(hours=float(horizon_hours))
        error = float(observed_c) - float(predicted_c)
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO forecast (asset_id, made_at, horizon_hours, target_at,"
            " predicted_c, lower_c, upper_c, start_c, ambient_c, k_used, field_calibrated,"
            " observed_c, observed_at, observed_origin, error_c, inside_interval, scored_at,"
            " kind) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (asset_id, made.isoformat(), float(horizon_hours), target.isoformat(),
             float(predicted_c), lower_c, upper_c, start_c, ambient_c, k_used,
             int(bool(field_calibrated)), float(observed_c), target.isoformat(),
             observed_origin, error,
             int(lower_c - 0.3 <= float(observed_c) <= upper_c + 0.3), _now_iso(),
             "episode_holdout"))
        return cursor.rowcount > 0

    def score_due_forecasts(
        self, asset_id: str | None = None,
        tolerance_minutes: float = DEFAULT_MATCH_TOLERANCE_MINUTES,
        now: str | None = None,
        settle_minutes: float = 120.0,
    ) -> list[dict]:
        """Match unscored forecasts whose target time has passed to real readings.

        A forecast is scored against the reading CLOSEST IN TIME to its target,
        within `tolerance_minutes`. A forecast whose horizon has passed with no
        reading near the target stays unscored rather than being matched to
        whatever reading happens to be nearest, scoring a six-hour prediction
        against a reading ninety minutes late measures the wrong thing, and
        quietly widens the apparent accuracy.
        """
        now_dt = _parse_iso(now) or datetime.now(timezone.utc)
        cutoff = now_dt.isoformat()
        params: list[Any] = [cutoff]
        clause = ""
        if asset_id:
            clause = " AND asset_id = ?"
            params.append(asset_id)
        due = self.conn.execute(
            "SELECT * FROM forecast WHERE scored_at IS NULL AND target_at <= ?"
            + clause + " ORDER BY target_at ASC LIMIT 500", params).fetchall()

        tolerance = timedelta(minutes=float(tolerance_minutes))
        scored: list[dict] = []
        for row in due:
            target = _parse_iso(row["target_at"])
            if target is None:
                continue
            low = (target - tolerance).isoformat()
            high = (target + tolerance).isoformat()
            candidates = self.conn.execute(
                "SELECT temp_c, measured_at, probe_origin FROM reading"
                " WHERE asset_id = ? AND measured_at BETWEEN ? AND ?",
                (row["asset_id"], low, high)).fetchall()
            if not candidates:
                continue
            # Wait for the match window to close. A buffered upload replays
            # readings whose targets are already in the past; scoring on the
            # first reading inside the window would take one up to the full
            # tolerance EARLY, before the closer reading has been uploaded.
            # The window is closed once a reading at or after the target is
            # stored, or once the clock is past the window's far edge.
            # The wall clock alone is not enough: during a backlog upload it is
            # already past every target. So the window closes when this
            # appliance's own readings have reached the target, or, for a probe
            # that went silent, once the settling period has passed as well.
            reached = self.conn.execute(
                "SELECT 1 FROM reading WHERE asset_id = ? AND measured_at >= ? LIMIT 1",
                (row["asset_id"], row["target_at"])).fetchone() is not None
            settled = now_dt >= target + tolerance + timedelta(minutes=float(settle_minutes))
            if not (reached or settled):
                continue
            best = min(candidates,
                       key=lambda c: abs(((_parse_iso(c["measured_at"])
                                           or target) - target).total_seconds()))
            observed = float(best["temp_c"])
            error = observed - float(row["predicted_c"])
            inside = None
            if row["lower_c"] is not None and row["upper_c"] is not None:
                inside = int(row["lower_c"] <= observed <= row["upper_c"])
            self.conn.execute(
                "UPDATE forecast SET observed_c = ?, observed_at = ?,"
                " observed_origin = ?, error_c = ?, inside_interval = ?,"
                " scored_at = ? WHERE id = ?",
                (observed, best["measured_at"], best["probe_origin"], error,
                 inside, _now_iso(), row["id"]))
            scored.append({"asset_id": row["asset_id"],
                           "horizon_hours": row["horizon_hours"],
                           "predicted_c": row["predicted_c"],
                           "observed_c": observed, "error_c": error,
                           "inside_interval": inside,
                           "observed_origin": best["probe_origin"]})
        return scored

    def forecast_metrics(self, asset_id: str | None = None,
                         hardware_only: bool = False,
                         horizon_hours: float | None = None,
                         regime: str | None = None, kind: str | None = None) -> dict:
        """Accuracy of the predictions this system has actually made.

        Three filters, each of which exists to stop a figure being quoted in a
        way that flatters the model.

        `hardware_only` restricts scoring to observations from a physical probe.
        The alternative, reporting accuracy against simulated observations , 
        measures the simulator's agreement with the model, which is evidence
        about nothing. The flag travels in the result so the figure cannot be
        repeated without it.

        `regime` splits steady-state forecasts from excursion forecasts, and
        this one matters more than it looks. A powered fridge sits at its
        setpoint, so "it will still be about 5 degC in thirty minutes" is
        correct essentially always. Pool those in and the headline accuracy
        becomes a statement about how often fridges are working, not about how
        well the model predicts warming, and warming is the only thing anyone
        needs predicted. `"excursion"` keeps only forecasts where the model
        committed to a temperature materially different from the starting one;
        that is the number to quote.

        `horizon_hours` separates a thirty-minute claim from a six-hour one,
        which are not equally hard.
        """
        clauses = ["scored_at IS NOT NULL"]
        params: list[Any] = []
        if kind == "episode_holdout":
            clauses.append("kind = 'episode_holdout'")
        elif kind == "what_if":
            clauses.append("(kind IS NULL OR kind = 'what_if')")
        if asset_id:
            clauses.append("asset_id = ?")
            params.append(asset_id)
        if horizon_hours is not None:
            clauses.append("horizon_hours = ?")
            params.append(float(horizon_hours))
        if hardware_only:
            placeholders = ",".join("?" for _ in SIMULATED_ORIGINS)
            clauses.append("observed_origin NOT IN (%s)" % placeholders)
            params.extend(sorted(SIMULATED_ORIGINS))
        if regime == "excursion":
            clauses.append("start_c IS NOT NULL AND "
                           "ABS(predicted_c - start_c) >= ?")
            params.append(STEADY_STATE_BAND_C)
        elif regime == "steady":
            clauses.append("start_c IS NOT NULL AND "
                           "ABS(predicted_c - start_c) < ?")
            params.append(STEADY_STATE_BAND_C)

        rows = self.conn.execute(
            "SELECT error_c, inside_interval, horizon_hours, field_calibrated,"
            " observed_origin FROM forecast WHERE " + " AND ".join(clauses),
            params).fetchall()

        n = len(rows)
        base = {"n": n, "asset_id": asset_id, "hardware_only": hardware_only,
                "horizon_hours": horizon_hours, "regime": regime or "all",
                "kind": kind or "all"}
        if n == 0:
            base.update({
                "mae_c": None, "rmse_c": None, "bias_c": None,
                "interval_coverage": None, "n_with_interval": 0,
                "note": ("No forecast has been scored yet"
                         + (" from a physical probe." if hardware_only else ".")
                         + " Accuracy is unmeasured, which is different from "
                           "being good or bad.")})
            return base

        errors = [float(r["error_c"]) for r in rows if r["error_c"] is not None]
        with_interval = [r for r in rows if r["inside_interval"] is not None]
        mae = sum(abs(e) for e in errors) / len(errors) if errors else None
        rmse = ((sum(e * e for e in errors) / len(errors)) ** 0.5
                if errors else None)
        bias = sum(errors) / len(errors) if errors else None
        coverage = (sum(int(r["inside_interval"]) for r in with_interval)
                    / len(with_interval)) if with_interval else None

        base.update({
            "mae_c": None if mae is None else round(mae, 3),
            "rmse_c": None if rmse is None else round(rmse, 3),
            "bias_c": None if bias is None else round(bias, 3),
            "interval_coverage": None if coverage is None else round(coverage, 4),
            "n_with_interval": len(with_interval),
            "origins": sorted({r["observed_origin"] for r in rows
                               if r["observed_origin"]}),
            "note": _coverage_note(coverage, bias, n, regime),
        })
        return base

    def scored_forecasts(self, asset_id: str | None = None,
                         limit: int = 200, kind: str | None = None) -> list[dict]:
        clause = " AND asset_id = ?" if asset_id else ""
        if kind == "episode_holdout":
            clause += " AND kind = 'episode_holdout'"
        params: list[Any] = [] if not asset_id else [asset_id]
        params.append(limit)
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM forecast WHERE scored_at IS NOT NULL" + clause
            + " ORDER BY target_at DESC LIMIT ?", params)]

    def future_dated_readings(self) -> dict:
        """Readings stamped after the moment they were stored.

        A measurement cannot have happened in the future, so every row this
        finds is a clock problem: a device with a wrong time, or the compressed
        demonstration feed left running until its simulated clock outran real
        time.

        It is worth counting rather than ignoring, because these rows do not
        merely sit there. A forecast is scored against the reading nearest its
        target time, so a reading stamped at a target it has nothing to do with
        satisfies the match and scores a prediction against a temperature the
        appliance never had at that moment. The accuracy figures that come out
        are not noisy, they are meaningless, and no downstream consumer can
        tell the difference.
        """
        now = datetime.now(timezone.utc).isoformat()
        row = self.conn.execute(
            "SELECT COUNT(*) AS n, MIN(measured_at) AS earliest,"
            " MAX(measured_at) AS furthest,"
            " COUNT(DISTINCT asset_id) AS appliances"
            " FROM reading WHERE measured_at > ?", (now,)).fetchone()
        out = dict(row) if row else {"n": 0}
        out["count"] = int(out.pop("n", 0) or 0)
        if out["count"]:
            out["note"] = (
                "%d reading(s) are dated in the future, the furthest at %s. "
                "These corrupt forecast scoring: a prediction is matched to the "
                "reading nearest its target time, and a reading stamped at a "
                "moment it did not happen will satisfy that match. Any accuracy "
                "figure computed while these are present is unreliable. Remove "
                "them with `coldproof-build --purge-future-readings`."
                % (out["count"], out.get("furthest")))
        else:
            out["note"] = "No reading is dated in the future."
        return out

    def scores_from_future_dated_readings(self) -> int:
        """Forecasts already scored against a reading that had not happened yet."""
        now = datetime.now(timezone.utc).isoformat()
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM forecast"
            " WHERE scored_at IS NOT NULL AND observed_at > ?", (now,)).fetchone()
        return int(row["n"]) if row else 0

    def purge_future_readings(self, unscore_affected: bool = True) -> dict:
        """Delete future-dated readings and undo the scores built on them.

        Deleting the readings alone would leave the damage behind: a forecast
        already scored against one keeps its error, its coverage flag and its
        `scored_at`, and would go on contributing to the published accuracy
        figures with its evidence gone. So the affected scores are reset to
        unscored, which puts those predictions back in the queue to be matched
        against a real reading if one ever arrives, and removes them from the
        metrics until then.
        """
        conn = self.conn
        now = datetime.now(timezone.utc).isoformat()
        removed = {"readings": 0, "scores_reset": 0}
        with self._lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if unscore_affected:
                    cursor = conn.execute(
                        "UPDATE forecast SET observed_c = NULL, observed_at = NULL,"
                        " observed_origin = NULL, error_c = NULL,"
                        " inside_interval = NULL, scored_at = NULL"
                        " WHERE scored_at IS NOT NULL AND observed_at > ?", (now,))
                    removed["scores_reset"] = cursor.rowcount or 0
                cursor = conn.execute(
                    "DELETE FROM reading WHERE measured_at > ?", (now,))
                removed["readings"] = cursor.rowcount or 0
                conn.execute(
                    "INSERT INTO event (asset_id, occurred_at, kind, detail)"
                    " VALUES (NULL, ?, ?, ?)",
                    (_now_iso(), "future_readings_purged", json.dumps(removed)))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return removed

    def pending_forecasts(self, asset_id: str | None = None) -> int:
        """Forecasts still waiting for their horizon to arrive.

        Deliberately NOT every unscored forecast. This counted `scored_at IS
        NULL`, which lumps two different things together and reports both as
        "awaiting their horizon": predictions whose moment has not yet come,
        and predictions whose moment came and went with no reading near it.

        The second group is a finding, not a queue. A forecast expires unscored
        when the appliance stopped reporting around its target time, which is
        exactly the circumstance somebody should know about, and describing it
        as pending buries it in a number that only ever goes up.
        """
        clause = " AND asset_id = ?" if asset_id else ""
        params: list = [datetime.now(timezone.utc).isoformat()]
        if asset_id:
            params.append(asset_id)
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM forecast WHERE scored_at IS NULL"
            " AND target_at > ?" + clause, params).fetchone()
        return int(row["n"]) if row else 0

    def expired_forecasts(self, asset_id: str | None = None,
                          tolerance_minutes: float =
                          DEFAULT_MATCH_TOLERANCE_MINUTES) -> dict:
        """Predictions whose horizon passed with no reading close enough to score.

        A forecast is matched to the reading nearest its target time, within a
        tolerance. When nothing lands inside that window the forecast stays
        unscored for good, and the reason is almost always that the appliance
        was not reporting: a probe that lost power, a node that lost its
        network, a feed somebody stopped.

        That makes this count a coverage measure rather than an error. A system
        that quietly discards the predictions it could not check would report
        accuracy over the subset of occasions when everything was working,
        which flatters it precisely when the estate is least healthy.

        A grace period is allowed past the target, because a reading can arrive
        late and still be scored on the next pass.
        """
        cutoff = (datetime.now(timezone.utc)
                  - timedelta(minutes=float(tolerance_minutes) * 2)).isoformat()
        clause = " AND asset_id = ?" if asset_id else ""
        params: list = [cutoff]
        if asset_id:
            params.append(asset_id)
        rows = self.conn.execute(
            "SELECT asset_id, horizon_hours, COUNT(*) AS n,"
            " MIN(target_at) AS oldest, MAX(target_at) AS newest"
            " FROM forecast WHERE scored_at IS NULL AND target_at <= ?"
            + clause + " GROUP BY asset_id, horizon_hours"
            " ORDER BY n DESC", params)
        by_asset = [dict(r) for r in rows]
        total = sum(r["n"] for r in by_asset)
        return {
            "count": total,
            "by_asset": by_asset,
            "note": ("%d prediction(s) reached their target time with no "
                     "reading within %.1f minutes of it, so they can never be "
                     "scored. This is a gap in the RECORD, not an error in the "
                     "model: it means the appliance was not reporting when the "
                     "prediction came due. Scoring only the occasions when "
                     "everything was working would flatter the accuracy figures "
                     "exactly when the estate was least healthy."
                     % (total, tolerance_minutes)) if total else
                    "Every prediction whose horizon has passed was matched to a "
                    "reading and scored.",
        }

    # -- exports -------------------------------------------------------
    def export_telemetry_json(self, path: str | os.PathLike,
                              max_per_asset: int = 12000) -> Path:
        """Write the pipeline's `telemetry_readings.json` FROM the database.

        The JSON file stops being the record and becomes a derived export. It is
        written whole, which is fine for something produced on demand rather
        than on every reading.
        """
        by_asset: dict[str, list[dict]] = {}
        for asset_id in self.reading_counts():
            by_asset[asset_id] = [
                {"ts": r["measured_at"], "temp_c": r["temp_c"],
                 "source": r["probe_origin"], "sensor": r["sensor"] or "unknown"}
                for r in self.readings_for(asset_id, limit=max_per_asset)]
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Write to a sibling then replace, so an interrupted export cannot
        # leave a half-written file where the pipeline expects a valid one.
        temp = target.with_suffix(target.suffix + ".tmp")
        temp.write_text(json.dumps({
            "generated_at": _now_iso(),
            "written_by": "coldproof_sa.lib.store",
            "by_asset": by_asset,
        }, indent=1), encoding="utf-8")
        temp.replace(target)
        return target

    def import_telemetry_json(self, path: str | os.PathLike) -> int:
        """One-off migration of an existing JSON stream into the database."""
        source = Path(path)
        if not source.exists():
            return 0
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("[STORE] Could not read %s (%s).", source, exc)
            return 0
        by_asset = payload.get("by_asset") or payload.get("streams") or {}
        rows = []
        for asset_id, readings in by_asset.items():
            for reading in readings or []:
                if reading.get("ts") is None or reading.get("temp_c") is None:
                    continue
                rows.append({"asset_id": asset_id,
                             "measured_at": reading["ts"],
                             "temp_c": reading["temp_c"],
                             "probe_origin": reading.get("source")
                             or reading.get("probe_origin") or "unknown",
                             "sensor": reading.get("sensor")})
        inserted = self.record_readings(rows)
        if inserted:
            logger.info("[STORE] Imported %d reading(s) from %s (%d already "
                        "present).", inserted, source, len(rows) - inserted)
        return inserted

    # -- diagnostics ---------------------------------------------------
    def summary(self) -> dict:
        counts = {}
        for table in ("appliance", "reading", "position", "calibration",
                      "forecast", "event", "consignment", "custody_entry",
                      "certificate", "stock_batch", "breakdown", "ml_run",
                      "ml_drift", "ml_prediction"):
            row = self.conn.execute(
                "SELECT COUNT(*) AS n FROM %s" % table).fetchone()
            counts[table] = int(row["n"]) if row else 0
        size = None
        if not self._memory and self.path.exists():
            # In WAL mode the most recent commits live in the -wal sidecar
            # until a checkpoint folds them in, so the main file alone
            # understates the footprint, sometimes by all of it.
            size = self.path.stat().st_size
            for suffix in ("-wal", "-shm"):
                sidecar = self.path.with_name(self.path.name + suffix)
                if sidecar.exists():
                    size += sidecar.stat().st_size
        retired = self.conn.execute(
            "SELECT COUNT(*) AS n FROM appliance "
            "WHERE decommissioned_at IS NOT NULL").fetchone()
        future = self.future_dated_readings()
        return {
            "path": str(self.path), "schema_version": SCHEMA_VERSION,
            "rows": counts, "bytes_on_disk": size,
            "future_dated_readings": future["count"],
            "data_integrity_warning": (future["note"] if future["count"] else None),
            # Reported separately from the appliance count, because "12
            # appliances" meaning nine in service and three scrapped is the
            # kind of quiet ambiguity that makes an estate figure useless.
            "appliances_decommissioned": int(retired["n"]) if retired else 0,
            "reading_origins": self.origin_counts(),
            "forecasts_pending": self.pending_forecasts(),
            "journal_mode": "wal" if not self._memory else "memory",
        }


def _coverage_note(coverage: float | None, bias: float | None, n: int,
                   regime: str | None = None) -> str:
    """Say what the numbers mean, since a coverage figure is easy to misread."""
    parts = ["Scored over %d matched forecast%s." % (n, "" if n == 1 else "s")]
    if regime == "excursion":
        parts.append("Excursion forecasts only, the cases where the model "
                     "committed to a temperature materially different from the "
                     "starting one. This is the honest headline.")
    elif regime == "steady":
        parts.append("Steady-state forecasts only. A powered fridge stays at "
                     "its setpoint, so these are correct almost by default and "
                     "are NOT evidence that the warming model works.")
    elif regime in (None, "all"):
        parts.append("All regimes pooled, including steady-state forecasts of a "
                     "working fridge, which are easy. Ask for the `excursion` "
                     "regime for the number that means something.")
    if n < 30:
        parts.append("Too few to be conclusive, treat as indicative until "
                     "there are a few hundred.")
    if coverage is not None:
        # Over-coverage is a finding, not a pass. A 95% interval that contains
        # the outcome every single time is not accurate, it is too WIDE: it has
        # bought its coverage by refusing to commit, and an interval of "between
        # 20 minutes and 9 hours" is not a number anyone can act on. Reporting
        # 100% as "close to well-calibrated" was the harness's own first
        # finding against this function.
        if coverage >= 0.995:
            parts.append("The 95%% interval contained the outcome %.1f%% of the "
                         "time. That is not accuracy, it is width: a 95%% "
                         "interval should MISS about one time in twenty, and one "
                         "that never misses is too wide to act on. Tighten it, "
                         "or report a narrower quantile."
                         % (coverage * 100))
        elif coverage >= 0.90:
            parts.append("The 95%% interval contained the outcome %.1f%% of the "
                         "time, which is close to what a well-calibrated 95%% "
                         "interval should do." % (coverage * 100))
        elif coverage >= 0.75:
            parts.append("The 95%% interval contained the outcome only %.1f%% of "
                         "the time, so the bands are narrower than the model's "
                         "real uncertainty." % (coverage * 100))
        else:
            parts.append("The 95%% interval contained the outcome just %.1f%% of "
                         "the time. The uncertainty is understated and the "
                         "bands should not be relied on." % (coverage * 100))
    if bias is not None and abs(bias) > 0.5:
        direction = "warmer" if bias > 0 else "colder"
        parts.append("Predictions run %.2f degC %s than reality on average, a "
                     "systematic bias, which is more dangerous than noise "
                     "because the errors do not cancel." % (abs(bias), direction))
    return " ".join(parts)


_STORE: ColdProofStore | None = None
_STORE_LOCK = threading.Lock()


def store(path: str | os.PathLike | None = None) -> ColdProofStore:
    """The process-wide store. Created on first use."""
    global _STORE
    if _STORE is None:
        with _STORE_LOCK:
            if _STORE is None:
                _STORE = ColdProofStore(path)
    return _STORE


def reset_store() -> None:
    """Drop the cached store. For tests, and for a deliberate reopen."""
    global _STORE
    with _STORE_LOCK:
        if _STORE is not None:
            _STORE.close()
        _STORE = None
