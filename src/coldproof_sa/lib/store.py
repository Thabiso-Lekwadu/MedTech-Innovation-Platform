"""Durable storage for everything that flows: readings, positions, calibrations
and — the part that makes validation possible — forecasts and their outcomes.

## Why this exists

Before this module the system kept its flowing data in two places, and both
were wrong in a way that mattered.

**In process memory.** `AssetState.history` and the vehicle `TRACKS` dictionary
lived only in the running server. A restart — a deploy, a laptop lid, a crash
mid-demo — silently discarded every reading and every GPS fix the system had
ever received. For a product whose central claim is a defensible custody record,
"we had the evidence until the process exited" is not a custody record.

**In JSON files.** `telemetry_readings.json` was rewritten in full on every
flush: read the whole file, merge, serialise, write. That is O(total history)
per flush, it corrupts on a power cut halfway through the write, and two writers
silently overwrite each other. It also cannot answer a question — "what did this
appliance do between 02:00 and 06:00 on the 14th" means loading every reading
for every appliance and filtering in Python.

## The choice, and why

**SQLite, one file per instance, in WAL mode — with the same schema deployable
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
   — about five million a year, which SQLite handles without noticing. (For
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

* **Mean absolute error** — how far out the point prediction is, in degrees.
* **Bias** — whether the model runs systematically warm or cold. A biased
  predictor is more dangerous than a noisy one, because the errors do not
  cancel and the direction tells you which way you will be wrong.
* **Interval coverage** — the share of outcomes that landed inside the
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

SCHEMA_VERSION = 1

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
# strings, unambiguous across time zones, and readable in a dump — which matters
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
        updated_at            TEXT NOT NULL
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
                doses_are_estimated, created_at, updated_at)
            VALUES (:asset_id, :facility_id, :kind, :product_key, :k_per_hour,
                :latent_reserve_hours, :setpoint_c, :alarm_min_c, :alarm_max_c,
                :appliance_model, :sensor_key, :doses, :vials,
                :doses_are_estimated, :created_at, :updated_at)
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
                vials = COALESCE(excluded.vials, appliance.vials),
                doses_are_estimated = excluded.doses_are_estimated,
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
                "created_at": now, "updated_at": now,
            })

    def appliances(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM appliance ORDER BY facility_id, asset_id")]

    # -- readings ------------------------------------------------------
    def record_reading(self, asset_id: str, measured_at: str, temp_c: float,
                       probe_origin: str, humidity_pct: float | None = None,
                       sensor: str | None = None,
                       received_at: str | None = None) -> bool:
        """Append one reading. Returns False if it was a duplicate replay."""
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO reading (asset_id, measured_at, received_at,"
            " temp_c, humidity_pct, probe_origin, sensor)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (asset_id, measured_at, received_at or _now_iso(), float(temp_c),
             humidity_pct, probe_origin or "unknown", sensor))
        return cursor.rowcount > 0

    def record_readings(self, rows: Iterable[dict]) -> int:
        """Bulk append in one transaction. Used to rehydrate and to import."""
        payload = [(r["asset_id"], r["measured_at"],
                    r.get("received_at") or _now_iso(), float(r["temp_c"]),
                    r.get("humidity_pct"), r.get("probe_origin") or "unknown",
                    r.get("sensor")) for r in rows]
        if not payload:
            return 0
        conn = self.conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            cursor = conn.executemany(
                "INSERT OR IGNORE INTO reading (asset_id, measured_at,"
                " received_at, temp_c, humidity_pct, probe_origin, sensor)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)", payload)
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
    def record_event(self, kind: str, detail: Any = None,
                     asset_id: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO event (asset_id, occurred_at, kind, detail)"
            " VALUES (?, ?, ?, ?)",
            (asset_id, _now_iso(), kind,
             detail if isinstance(detail, str) or detail is None
             else json.dumps(detail, default=str)))

    # -- forecasts, and scoring them -----------------------------------
    def record_forecast(self, asset_id: str, horizon_hours: float,
                        predicted_c: float, lower_c: float | None = None,
                        upper_c: float | None = None,
                        start_c: float | None = None,
                        ambient_c: float | None = None,
                        k_used: float | None = None,
                        field_calibrated: bool = False,
                        made_at: str | None = None) -> str:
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
            " k_used, field_calibrated)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (asset_id, made.isoformat(), float(horizon_hours),
             target.isoformat(), float(predicted_c), lower_c, upper_c,
             start_c, ambient_c, k_used, int(bool(field_calibrated))))
        return target.isoformat()

    def score_due_forecasts(
        self, asset_id: str | None = None,
        tolerance_minutes: float = DEFAULT_MATCH_TOLERANCE_MINUTES,
        now: str | None = None,
    ) -> list[dict]:
        """Match unscored forecasts whose target time has passed to real readings.

        A forecast is scored against the reading CLOSEST IN TIME to its target,
        within `tolerance_minutes`. A forecast whose horizon has passed with no
        reading near the target stays unscored rather than being matched to
        whatever reading happens to be nearest — scoring a six-hour prediction
        against a reading ninety minutes late measures the wrong thing, and
        quietly widens the apparent accuracy.
        """
        cutoff = (_parse_iso(now) or datetime.now(timezone.utc)).isoformat()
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
                         regime: str | None = None) -> dict:
        """Accuracy of the predictions this system has actually made.

        Three filters, each of which exists to stop a figure being quoted in a
        way that flatters the model.

        `hardware_only` restricts scoring to observations from a physical probe.
        The alternative — reporting accuracy against simulated observations —
        measures the simulator's agreement with the model, which is evidence
        about nothing. The flag travels in the result so the figure cannot be
        repeated without it.

        `regime` splits steady-state forecasts from excursion forecasts, and
        this one matters more than it looks. A powered fridge sits at its
        setpoint, so "it will still be about 5 degC in thirty minutes" is
        correct essentially always. Pool those in and the headline accuracy
        becomes a statement about how often fridges are working, not about how
        well the model predicts warming — and warming is the only thing anyone
        needs predicted. `"excursion"` keeps only forecasts where the model
        committed to a temperature materially different from the starting one;
        that is the number to quote.

        `horizon_hours` separates a thirty-minute claim from a six-hour one,
        which are not equally hard.
        """
        clauses = ["scored_at IS NOT NULL"]
        params: list[Any] = []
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
                "horizon_hours": horizon_hours, "regime": regime or "all"}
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
                         limit: int = 200) -> list[dict]:
        clause = " AND asset_id = ?" if asset_id else ""
        params: list[Any] = [] if not asset_id else [asset_id]
        params.append(limit)
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM forecast WHERE scored_at IS NOT NULL" + clause
            + " ORDER BY target_at DESC LIMIT ?", params)]

    def pending_forecasts(self, asset_id: str | None = None) -> int:
        clause = " AND asset_id = ?" if asset_id else ""
        params = [] if not asset_id else [asset_id]
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM forecast WHERE scored_at IS NULL"
            + clause, params).fetchone()
        return int(row["n"]) if row else 0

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
                      "forecast", "event"):
            row = self.conn.execute(
                "SELECT COUNT(*) AS n FROM %s" % table).fetchone()
            counts[table] = int(row["n"]) if row else 0
        size = None
        if not self._memory and self.path.exists():
            # In WAL mode the most recent commits live in the -wal sidecar
            # until a checkpoint folds them in, so the main file alone
            # understates the footprint — sometimes by all of it.
            size = self.path.stat().st_size
            for suffix in ("-wal", "-shm"):
                sidecar = self.path.with_name(self.path.name + suffix)
                if sidecar.exists():
                    size += sidecar.stat().st_size
        return {
            "path": str(self.path), "schema_version": SCHEMA_VERSION,
            "rows": counts, "bytes_on_disk": size,
            "reading_origins": self.origin_counts(),
            "forecasts_pending": self.pending_forecasts(),
            "journal_mode": "wal" if not self._memory else "memory",
        }


def _coverage_note(coverage: float | None, bias: float | None, n: int,
                   regime: str | None = None) -> str:
    """Say what the numbers mean, since a coverage figure is easy to misread."""
    parts = ["Scored over %d matched forecast%s." % (n, "" if n == 1 else "s")]
    if regime == "excursion":
        parts.append("Excursion forecasts only — the cases where the model "
                     "committed to a temperature materially different from the "
                     "starting one. This is the honest headline.")
    elif regime == "steady":
        parts.append("Steady-state forecasts only. A powered fridge stays at "
                     "its setpoint, so these are correct almost by default and "
                     "are NOT evidence that the warming model works.")
    elif regime in (None, "all"):
        parts.append("All regimes pooled, including steady-state forecasts of a "
                     "working fridge — which are easy. Ask for the `excursion` "
                     "regime for the number that means something.")
    if n < 30:
        parts.append("Too few to be conclusive — treat as indicative until "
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
        parts.append("Predictions run %.2f degC %s than reality on average — a "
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
