"""`coldproof-build` — fetch the national data layer.

The network-touching stages, kept OUT of `kedro run` so a pipeline run is
reproducible and offline by default. Run this once; `kedro run` then reads what
it produced.

    uv run coldproof-build --all
    uv run coldproof-build --facilities        # HDX health facilities
    uv run coldproof-build --boundary          # authoritative SA outline
    uv run coldproof-build --roads --graph     # ~300 MB, the long pole

Each stage is independent and failure-isolated: losing a 300 MB road download
because the facility export changed shape is a bad afternoon, so one stage
failing never aborts the others.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import click

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s | %(message)s")
logger = logging.getLogger("coldproof_sa.build")

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"

BOUNDARY_PATH = DATA / "01_raw" / "map" / "south_africa_boundary.geojson"
FACILITIES_DIR = DATA / "01_raw" / "facilities"
ROADS_EXTRACT = DATA / "01_raw" / "map" / "south_africa_roads.gpkg"
GRAPH_PATH = DATA / "08_graph" / "road_graph_bundle.pkl"
ROAD_NAMES_PATH = DATA / "08_graph" / "road_names.npz"

HDX_DATASET = "hotosm_zaf_health_facilities"

CORE_CLASSES = frozenset({
    "motorway", "motorway_link", "trunk", "trunk_link",
    "primary", "primary_link", "secondary", "secondary_link",
})


# --------------------------------------------------------------------------
# Kedro's reserved hook into this module. DO NOT REMOVE.
#
# `kedro` imports `<package>.cli` on every invocation and requires an object
# named exactly `cli` in it. Without one, every kedro command — `run`
# included — dies with "Cannot load commands from coldproof_sa.cli" before it
# reads the pipeline registry, because the failure is in building the command
# list, not in the pipeline.
#
# This module holds the argparse-based `coldproof-build` entry point
# (`[project.scripts]` -> `coldproof_sa.cli:main`), which predates that
# collision. The group below is deliberately empty: it satisfies Kedro and
# registers no project commands. Renaming this module is NOT an alternative
# unless the old file is actually deleted — a stale `cli.py` without a `cli`
# in it breaks `kedro run` exactly the same way.
# --------------------------------------------------------------------------
CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}


@click.group(context_settings=CONTEXT_SETTINGS, name="coldproof-sa")
def cli() -> None:
    """Project-specific kedro commands for ColdProof SA (none registered)."""


def _load_params() -> dict:
    """Read conf/base/parameters.yml so the CLI and the pipeline agree.

    Two copies of the bbox is how the predecessor ended up clipping to one
    province in three different places.
    """
    import yaml

    path = ROOT / "conf" / "base" / "parameters.yml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def build_boundary(params: dict) -> bool:
    from coldproof_sa.lib.data_sources import download_boundary

    return download_boundary(BOUNDARY_PATH,
                             params["boundary"]["nominatim_url"]) is not None


def build_facilities(params: dict) -> bool:
    from coldproof_sa.lib.data_sources import download_facility_export
    from coldproof_sa.lib.facilities import FacilityRegistry

    FACILITIES_DIR.mkdir(parents=True, exist_ok=True)
    export = download_facility_export(params["facilities"]["hdx_dataset"],
                                      FACILITIES_DIR)
    if export is None:
        logger.warning("No HDX export retrieved; `kedro run` will use the seed set.")
        return False

    # Normalise the filename so the pipeline's configured export_path finds it,
    # whatever HDX named the resource. The reader sniffs content, so the
    # extension is only a label.
    target = Path(params["facilities"]["export_path"])
    target.parent.mkdir(parents=True, exist_ok=True)
    if Path(export).resolve() != target.resolve():
        target.write_bytes(Path(export).read_bytes())
        logger.info("Normalised export -> %s", target)

    registry = FacilityRegistry.from_hdx_export(target, include_seed=True)
    logger.info("Facility registry would load %d entries (%s).",
                len(registry), registry.source_counts())
    return len(registry) > 0


def build_roads(params: dict, road_classes: str) -> bool:
    from coldproof_sa.lib.road_network import FREIGHT_FCLASSES, extract_national_roads

    classes = CORE_CLASSES if road_classes == "core" else FREIGHT_FCLASSES
    result = extract_national_roads(
        target_path=ROADS_EXTRACT,
        bbox=list(params["roads"]["bbox"]),
        download_url=params["roads"]["download_url"],
        fclasses=frozenset(classes),
        allow_download=True,
    )
    logger.info("Road extract: %s segments kept.", result.get("segments_kept"))
    return True


def build_graph(params: dict) -> bool:
    from coldproof_sa.lib.road_network import build_graph as build

    if not ROADS_EXTRACT.exists():
        logger.error("No road extract at %s — run --roads first.", ROADS_EXTRACT)
        return False

    bundle = build(
        ROADS_EXTRACT,
        snap_tolerance_m=float(params["roads"]["snap_tolerance_m"]),
        thermal_weight=float(params["graph"]["thermal_weight"]),
        mech_weight=float(params["graph"]["mech_weight"]),
        roughness_exponent=float(params["graph"]["roughness_exponent"]),
    )
    GRAPH_PATH.parent.mkdir(parents=True, exist_ok=True)
    bundle.save(GRAPH_PATH)
    logger.info("Graph -> %s (%d nodes / %d edges)", GRAPH_PATH,
                bundle.node_count, bundle.edge_count)
    if bundle.edge_count < 200_000:
        logger.warning("Only %d edges — fewer than a national freight network should "
                       "have. Check the bbox, and that a stale province-scoped "
                       "extract was not reused.", bundle.edge_count)
    return True


def build_road_names(params: dict) -> bool:
    """Index the road NAMES from the extract, for route descriptions and map
    tooltips.

    Separate from --graph on purpose, and this is the whole point of the stage:
    the graph pickle keeps only the fields the routing cost function needs, so
    adding names to it would mean rebuilding a 1.6-million-node national
    network (about 25 minutes) to get a label on a map. This reads the same
    extract, writes an 11 MB sidecar in well under a minute, and does not touch
    the graph at all.
    """
    from coldproof_sa.lib.road_names import build_index

    if not ROADS_EXTRACT.exists():
        logger.error("No road extract at %s — run --roads first.", ROADS_EXTRACT)
        return False

    index = build_index(ROADS_EXTRACT)
    if index.size == 0:
        logger.error("The extract yielded no NAMED segments. Either the extract "
                     "is empty or its `name`/`ref` columns are absent — check "
                     "that it came from Geofabrik rather than a geometry-only "
                     "export.")
        return False
    target = index.save(ROAD_NAMES_PATH)
    size_mb = target.stat().st_size / (1024 * 1024)
    logger.info("Road names -> %s (%.1f MB, %d segments, %d distinct roads)",
                target, size_mb, index.size, len(index.names))
    return True


def check_keys() -> int:
    """`coldproof-build --check-keys` — the answer to "are my keys in right?"

    It makes one real call per provider rather than reporting that a string is
    present. A key that is present and rejected is the failure mode worth
    catching, and "configured: true" would hide it.
    """
    import os

    from coldproof_sa.lib import weather_engine

    status = weather_engine.credential_status(probe=True)
    print("\n" + "=" * 70)
    print("CREDENTIAL CHECK")
    print("=" * 70)

    owm = status["openweathermap"]
    print("\nOpenWeatherMap  (OPTIONAL — Open-Meteo works without it)")
    if owm["configured"]:
        print(f"  key       : {owm['fingerprint']}")
        print(f"  found in  : {owm['source']}")
        live = owm.get("live_check", {})
        mark = "OK  " if live.get("ok") else "FAIL"
        print(f"  [{mark}]    {live.get('detail', '')}")
    else:
        print("  not configured. Put it in conf/local/credentials.yml or set")
        print("  OPENWEATHERMAP_API_KEY. The system runs without it.")

    meteo = status["open_meteo"].get("live_check", {})
    print("\nOpen-Meteo  (keyless fallback)")
    print(f"  [{'OK  ' if meteo.get('ok') else 'FAIL'}]    {meteo.get('detail', '')}")

    saws = status.get("saws") or {}
    print("\nSAWS / AfriGIS  (OPTIONAL — the national weather service)")
    if saws.get("configured"):
        print(f"  api key   : {saws.get('fingerprint')}")
        print(f"  found in  : {saws.get('source')}")
        print(f"  products  : {', '.join(saws.get('products') or [])}")
        live = saws.get("live_check")
        if live:
            mark = "OK  " if live.get("ok") else "FAIL"
            print(f"  [{mark}]    {live.get('detail', '')}")
            if live.get("unclassified"):
                print("  [WARN]    Event names this build does not classify: "
                      + ", ".join(live["unclassified"]))
        if saws.get("fixture"):
            print(f"  fixture   : {saws.get('fixture')} (SIMULATED warnings)")
        if not saws.get("forecast_enabled"):
            print("  [INFO]    Warnings only. Ambient forecasts stay on")
            print("            OpenWeatherMap and Open-Meteo.")
        elif not saws.get("adapters_verified"):
            print("  [WARN]    Configured, but the response adapters have NOT been")
            print("            checked against a real payload. Anything this build")
            print("            cannot read is discarded and the next provider is")
            print("            used — nothing is guessed. Verify them and set")
            print("            saws.ADAPTERS_VERIFIED = True.")
    elif saws.get("fixture"):
        print(f"  not configured; SIMULATED warnings from {saws.get('fixture')}")
    else:
        print("  not configured. The chain falls through to OpenWeatherMap and")
        print("  Open-Meteo. Severe-weather WARNINGS are unavailable without it,")
        print("  and are not simulated — a fabricated warning would be acted on.")

    chain = status.get("forecast_chain") or {}
    print(f"\nActive weather provider : {status['active_provider']}")
    print("Forecast horizons       : SAWS %s d · OpenWeatherMap %s d · "
          "Open-Meteo %s d"
          % (chain.get("saws_days", "?"), chain.get("openweathermap_days", "?"),
             chain.get("open_meteo_days", "?")))
    print("                          A request beyond a provider's horizon "
          "falls through\n                          rather than being "
          "truncated.")

    print("\nMQTT broker  (only for the bridge)")
    host = os.environ.get("COLDPROOF_MQTT_HOST")
    print(f"  host      : {host or 'not set — the bridge needs --host'}")
    print(f"  user      : {'set' if os.environ.get('COLDPROOF_MQTT_USER') else 'not set'}")

    print("\nTraccar  (only for the POLLING mode; a phone posting straight to")
    print("          /v1/telematics/incoming needs nothing here)")
    print(f"  server    : {os.environ.get('TRACCAR_URL') or 'not set'}")
    print(f"  auth      : {'set' if (os.environ.get('TRACCAR_USER') or os.environ.get('TRACCAR_TOKEN')) else 'not set'}")

    signing = os.environ.get("COLDPROOF_SIGNING_KEY")
    print("\nCustody-record signing key  (REQUIRED before anyone relies on a record)")
    if signing:
        print(f"  [OK  ]    set ({len(signing)} chars)")
    else:
        print("  [WARN]    NOT SET. Records are sealed with the demo key that ships")
        print("            in the source, so anyone reading this repository can forge")
        print("            a seal. Set COLDPROOF_SIGNING_KEY, one per facility, held")
        print("            by the provincial depot rather than the reporting clinic.")

    print("\n" + "=" * 70)
    failures = [owm.get("live_check", {}).get("ok") is False,
                meteo.get("ok") is False]
    if any(failures):
        print("At least one provider FAILED its live check — see above.")
        return 1
    print("Every configured credential answered. Nothing above is a secret.")
    return 0


def keygen(facility_id: str | None = None) -> int:
    """`coldproof-build --keygen` — make a real custody-record signing key.

    ## What this key is, and what it is not

    It is the HMAC-SHA256 secret that signs the head of a consignment's custody
    chain. The hash chain on its own proves that a record has not been
    ALTERED; the signature is what makes it ATTRIBUTABLE — it says *this
    facility* closed *this* chain, and nobody else could have produced that
    signature without the key.

    Which is why the key must be held by the **provincial depot, not by the
    reporting clinic**. If the clinic that writes the record also holds the key
    that signs it, the clinic can rewrite history and re-sign it, and the
    signature proves nothing about anyone. The whole trust model is that the
    signer and the record-writer are different parties.

    Until one is set, the system seals with a demo key published in this
    project's source. Anyone with the repository can forge that signature, so
    every certificate issued without a real key says so on its face.

    32 bytes from `secrets.token_urlsafe` — cryptographically random, safe in
    an environment variable, and longer than HMAC-SHA256's block requires.
    """
    import secrets

    key = secrets.token_urlsafe(32)
    label = facility_id or "your facility"
    print("\n" + "=" * 70)
    print("CUSTODY-RECORD SIGNING KEY")
    print("=" * 70)
    print("\nGenerated for: %s\n" % label)
    print("  COLDPROOF_SIGNING_KEY=%s\n" % key)
    print("What to do with it")
    print("-" * 70)
    print("  1. Put that line in your .env file (git-ignored), or export it")
    print("     before starting the backend:")
    print("")
    print("       PowerShell : $env:COLDPROOF_SIGNING_KEY=\"<the value above>\"")
    print("       bash       : export COLDPROOF_SIGNING_KEY='<the value above>'")
    print("")
    print("  2. Restart the backend. `--check-keys` will then report the key as")
    print("     set, and every certificate sealed afterwards drops the")
    print("     'demonstration' warning and is signed for real.")
    print("")
    print("  3. Hold it at the PROVINCIAL DEPOT, one key per facility — never")
    print("     on the clinic machine that writes the records. A clinic that")
    print("     holds its own signing key can rewrite history and re-sign it,")
    print("     and the signature then proves nothing about anybody.")
    print("")
    print("  4. Certificates already sealed under the old key stay verifiable")
    print("     ONLY under the old key. Rotating invalidates nothing that was")
    print("     signed before it — it just means you need the key that signed a")
    print("     record in order to check that record. Keep retired keys.")
    print("")
    print("This value is printed once and stored nowhere. Copy it now.")
    print("=" * 70)
    return 0


def inspect_db(limit: int = 10, table: str | None = None) -> int:
    """`coldproof-build --db` — look inside the durable record.

    The database is one SQLite file (`data/coldproof.sqlite3` by default, or
    wherever `COLDPROOF_DB` points). Everything that flows is in it: readings,
    GPS fixes, calibrations, every forecast and what actually happened, the
    appliance register, and the custody chains with their certificates.

    This prints the shape and a sample rather than dumping it, because the
    reading table runs to five figures within a day of a live feed. For
    arbitrary queries, open the file with any SQLite client — it is plain SQL
    with no extensions, deliberately, so the same schema runs on PostgreSQL for
    a provincial instance.
    """
    import os

    from coldproof_sa.lib.store import store

    db = store()
    summary = db.summary()
    print("\n" + "=" * 70)
    print("DURABLE RECORD")
    print("=" * 70)
    print("\nFile        : %s" % summary["path"])
    print("Schema      : v%d" % summary["schema_version"])
    print("Journal     : %s" % summary["journal_mode"])
    size = summary.get("bytes_on_disk")
    if size:
        print("On disk     : %.1f MB  (includes the -wal sidecar)"
              % (size / 1e6))
    print("\nRows")
    print("-" * 70)
    for name, count in summary["rows"].items():
        print("  %-16s %s" % (name, format(count, ",")))
    retired = summary.get("appliances_decommissioned", 0)
    if retired:
        print("  %-16s %d of the appliances above have left service"
              % ("(retired)", retired))
    if summary.get("data_integrity_warning"):
        print("\n" + "!" * 70)
        print("DATA INTEGRITY")
        print("!" * 70)
        print("\n" + summary["data_integrity_warning"] + "\n")

    origins = summary.get("reading_origins") or {}
    if origins:
        print("\nReading provenance  (a simulated feed can never be mistaken")
        print("                     for hardware — this is how you check)")
        for origin, count in sorted(origins.items(), key=lambda kv: -kv[1]):
            print("  %-16s %s" % (origin, format(count, ",")))
    pending = summary.get("forecasts_pending")
    if pending is not None:
        print("\nForecasts awaiting their outcome: %s" % format(pending, ","))

    tables = ([table] if table else
              ["appliance", "consignment", "custody_entry", "certificate"])
    for name in tables:
        try:
            rows = list(db.conn.execute(
                "SELECT * FROM %s LIMIT ?" % name, (int(limit),)))
        except Exception as exc:
            print("\n%s: %s" % (name, exc))
            continue
        print("\n" + "-" * 70)
        print("%s  (first %d)" % (name.upper(), limit))
        print("-" * 70)
        if not rows:
            print("  empty")
            continue
        for row in rows:
            record = dict(row)
            # Long opaque values are truncated: a certificate's `document`
            # column is the whole signed JSON and would bury the rest.
            parts = []
            for key, value in record.items():
                text = "—" if value is None else str(value)
                if len(text) > 44:
                    text = text[:41] + "..."
                parts.append("%s=%s" % (key, text))
            print("  " + "  ".join(parts[:8]))

    print("\n" + "=" * 70)
    print("Query it directly with any SQLite client:")
    print("")
    print("  sqlite3 %s" % summary["path"])
    print("  .tables")
    print("  .schema reading")
    print("  SELECT asset_id, COUNT(*), MIN(measured_at), MAX(measured_at)")
    print("    FROM reading GROUP BY asset_id;")
    print("")
    print("Or from the running service, which needs no client at all:")
    print("  GET /v1/store                       the same summary as above")
    print("  GET /v1/assets/{id}/history         one appliance's readings")
    print("  GET /v1/consignments                the custody chains")
    print("  GET /v1/validation/forecasts        predictions vs what happened")
    print("=" * 70)
    return 0


# The questions people actually ask the database, as named reports.
#
# "Do I need to write SQL to look at my own data?" is a fair question and the
# answer should be no. These cover what an operator or an evaluator actually
# wants to know; the raw tables and a SQLite client remain available for
# anything else, and `--db --table X` samples any table by name.
DB_REPORTS = {
    "appliances": "The estate: every appliance, where it is, and how much it has recorded.",
    "readings": "Reading counts per appliance, with the first and last timestamp.",
    "provenance": "How many readings came from hardware and how many from simulation.",
    "excursions": "Readings outside 2 to 8 degC, per appliance.",
    "consignments": "Custody chains: entries, whether sealed, and by whom.",
    "certificates": "Issued certificates with their signatures.",
    "accuracy": "Forecasts scored against what actually happened.",
    "retired": "Appliances that have left service, and what is still held on them.",
    "events": "The audit log: registrations, retirements, purges.",
}

_REPORT_SQL = {
    "appliances": """
        SELECT a.asset_id, a.facility_id, a.product_key AS product,
               a.doses,
               (SELECT COUNT(*) FROM reading r WHERE r.asset_id = a.asset_id)
                   AS readings,
               CASE WHEN a.decommissioned_at IS NULL THEN 'in service'
                    ELSE 'retired' END AS status
        FROM appliance a ORDER BY a.facility_id, a.asset_id
    """,
    "readings": """
        SELECT asset_id, COUNT(*) AS readings,
               MIN(measured_at) AS first_reading,
               MAX(measured_at) AS last_reading,
               ROUND(MIN(temp_c), 2) AS min_c,
               ROUND(MAX(temp_c), 2) AS max_c,
               ROUND(AVG(temp_c), 2) AS mean_c
        FROM reading GROUP BY asset_id ORDER BY readings DESC
    """,
    "provenance": """
        SELECT probe_origin, COUNT(*) AS readings,
               COUNT(DISTINCT asset_id) AS appliances,
               MIN(measured_at) AS first_reading,
               MAX(measured_at) AS last_reading
        FROM reading GROUP BY probe_origin ORDER BY readings DESC
    """,
    "excursions": """
        SELECT asset_id,
               SUM(CASE WHEN temp_c > 8.0 THEN 1 ELSE 0 END) AS above_8c,
               SUM(CASE WHEN temp_c < 2.0 THEN 1 ELSE 0 END) AS below_2c,
               COUNT(*) AS total_readings,
               ROUND(MAX(temp_c), 2) AS peak_c,
               ROUND(MIN(temp_c), 2) AS lowest_c
        FROM reading GROUP BY asset_id
        HAVING above_8c > 0 OR below_2c > 0
        ORDER BY above_8c + below_2c DESC
    """,
    "consignments": """
        SELECT c.consignment_id, c.product_key AS product, c.origin_id,
               c.destination_id, c.doses,
               (SELECT COUNT(*) FROM custody_entry e
                 WHERE e.consignment_id = c.consignment_id) AS entries,
               COALESCE((SELECT 'sealed' FROM certificate t
                          WHERE t.consignment_id = c.consignment_id),
                        'open') AS state
        FROM consignment c ORDER BY c.created_at DESC
    """,
    "certificates": """
        SELECT consignment_id, facility_id, sealed_at, entry_count,
               algorithm, SUBSTR(signature, 1, 24) || '...' AS signature
        FROM certificate ORDER BY sealed_at DESC
    """,
    "accuracy": """
        SELECT asset_id, COUNT(*) AS scored,
               ROUND(AVG(ABS(error_c)), 3) AS mean_abs_error_c,
               ROUND(AVG(error_c), 3) AS bias_c,
               ROUND(100.0 * AVG(inside_interval), 1) AS interval_coverage_pct
        FROM forecast WHERE scored_at IS NOT NULL
        GROUP BY asset_id ORDER BY scored DESC
    """,
    "retired": """
        SELECT asset_id, facility_id, decommissioned_at,
               decommission_reason AS reason,
               (SELECT COUNT(*) FROM reading r WHERE r.asset_id = appliance.asset_id)
                   AS readings_kept
        FROM appliance WHERE decommissioned_at IS NOT NULL
        ORDER BY decommissioned_at DESC
    """,
    "events": """
        SELECT occurred_at, kind, asset_id,
               SUBSTR(COALESCE(detail, ''), 1, 60) AS detail
        FROM event ORDER BY id DESC
    """,
}

_REPORT_NOTES = {
    "provenance": ("This is the table that matters most for an evaluator. A "
                   "simulated feed can never be mistaken for hardware, and this "
                   "is where you check: `local_sim` and `simulated` are "
                   "synthetic, `hardware` and `field` are real."),
    "accuracy": ("Interval coverage is the number to read sceptically. A "
                 "well-calibrated 95% interval contains the truth about 95% of "
                 "the time. 60% means the bands are dishonest; 100% means they "
                 "are uselessly wide."),
    "excursions": ("Counts of readings outside the generic 2 to 8 degC window. "
                   "The appliance's own commissioned alarm band may be tighter, "
                   "and the verdict engine uses the tighter of the two."),
    "certificates": ("A signature here is only worth something if "
                     "COLDPROOF_SIGNING_KEY was set when it was sealed. "
                     "Otherwise it was signed with the demo key in the source "
                     "and anyone can forge it."),
}


def _print_table(rows: list, title: str, note: str = "") -> None:
    print("\n" + "=" * 78)
    print(title.upper())
    print("=" * 78)
    if note:
        print("\n" + note + "\n")
    if not rows:
        print("  (nothing recorded yet)")
        return
    columns = list(rows[0].keys())
    widths = {c: max(len(c), max(len(_cell(r[c])) for r in rows))
              for c in columns}
    widths = {c: min(w, 34) for c, w in widths.items()}
    header = "  ".join(c.replace("_", " ")[:widths[c]].ljust(widths[c])
                       for c in columns)
    print(header)
    print("-" * len(header))
    for row in rows:
        print("  ".join(_cell(row[c])[:widths[c]].ljust(widths[c])
                        for c in columns))
    print("\n%d row(s)." % len(rows))


def _cell(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return "%g" % value
    return str(value)


def purge_future_readings() -> int:
    """`coldproof-build --purge-future-readings` — remove time-travelled rows.

    A measurement cannot have happened in the future. Rows that claim otherwise
    come from a device with a wrong clock, or from the compressed demonstration
    feed left running until its simulated clock outran real time.

    They are not inert. Forecast scoring matches a prediction to the reading
    nearest its target time, so a reading stamped at a moment it did not happen
    satisfies that match and scores the prediction against a temperature the
    appliance never had. The accuracy figures that result are meaningless, and
    nothing downstream can tell.
    """
    from coldproof_sa.lib.store import store

    db = store()
    found = db.future_dated_readings()
    print("\n" + "=" * 74)
    print("FUTURE-DATED READINGS")
    print("=" * 74)
    if not found["count"]:
        print("\nNone. Nothing to do.")
        return 0

    tainted = db.scores_from_future_dated_readings()
    print("\n  readings dated ahead of now : %s" % format(found["count"], ","))
    print("  across appliances           : %s" % found.get("appliances"))
    print("  earliest / furthest         : %s\n                                %s"
          % (found.get("earliest"), found.get("furthest")))
    print("  forecast scores built on them: %s" % format(tainted, ","))
    print("\nThese are being removed, and any forecast scored against one is")
    print("reset to unscored so it stops contributing to the accuracy figures.")
    print("The prediction itself is kept: if a real reading ever lands near its")
    print("target it will be scored properly.\n")

    removed = db.purge_future_readings()
    print("  removed %s reading(s), reset %s score(s)."
          % (format(removed["readings"], ","), format(removed["scores_reset"], ",")))
    print("\nRe-check with: uv run coldproof-build --report provenance")
    print("=" * 74)
    return 0


def db_report(name: str, limit: int = 50) -> int:
    """`coldproof-build --report <name>` — a plain answer, no SQL."""
    from coldproof_sa.lib.store import store

    if name not in _REPORT_SQL:
        print("Unknown report %r. Available:\n" % name)
        for key, description in DB_REPORTS.items():
            print("  %-14s %s" % (key, description))
        return 2

    db = store()
    sql = _REPORT_SQL[name].strip() + " LIMIT %d" % int(limit)
    try:
        rows = [dict(r) for r in db.conn.execute(sql)]
    except Exception as exc:
        print("Could not run the %s report: %s" % (name, exc))
        return 1
    _print_table(rows, DB_REPORTS[name], _REPORT_NOTES.get(name, ""))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="coldproof-build",
        description="Fetch ColdProof SA's national data layer.")
    parser.add_argument("--all", action="store_true", help="Run every stage.")
    parser.add_argument("--boundary", action="store_true")
    parser.add_argument("--facilities", action="store_true")
    parser.add_argument("--roads", action="store_true")
    parser.add_argument("--graph", action="store_true")
    parser.add_argument("--road-names", action="store_true",
                        help="Index road names from the extract so routes can "
                             "be described by road and hovered on the map. "
                             "Needs --roads first; does NOT rebuild the graph.")
    parser.add_argument("--road-classes", choices=["freight", "core"], default="freight",
                        help="'core' drops tertiary/unclassified for a smaller graph.")
    parser.add_argument("--check-keys", action="store_true",
                        help="Report every credential this system can use: whether "
                             "it is configured, where it was found, and whether it "
                             "actually works. No secret is printed.")
    parser.add_argument("--keygen", action="store_true",
                        help="Generate a real custody-record signing key and "
                             "explain where to put it. Until one is set, "
                             "certificates are sealed with the demo key that "
                             "ships in this source and anyone can forge them.")
    parser.add_argument("--facility", default=None,
                        help="With --keygen, label the key for this facility.")
    parser.add_argument("--db", action="store_true",
                        help="Show what is in the durable record: table counts, "
                             "reading provenance, and a sample of the appliance "
                             "register and custody chains.")
    parser.add_argument("--table", default=None,
                        help="With --db, sample this table instead of the "
                             "default set.")
    parser.add_argument("--limit", type=int, default=10,
                        help="With --db or --report, rows returned.")
    parser.add_argument("--purge-future-readings", action="store_true",
                        help="Delete readings dated after now, and reset any "
                             "forecast score built on one. A measurement cannot "
                             "have happened in the future, and these corrupt "
                             "the accuracy figures silently.")
    parser.add_argument("--report", default=None,
                        help="Answer a question about the data without writing "
                             "SQL. One of: " + ", ".join(DB_REPORTS) +
                             ". Use --report list to see what each one shows.")
    args = parser.parse_args(argv)

    if args.purge_future_readings:
        return purge_future_readings()

    if args.report:
        if args.report in ("list", "help"):
            print("\nReports (uv run coldproof-build --report <name>)\n")
            for key, description in DB_REPORTS.items():
                print("  %-14s %s" % (key, description))
            print("\nAnything else: --db --table <table>, or open "
                  "data/coldproof.sqlite3 in any SQLite client.\n")
            return 0
        return db_report(args.report,
                         limit=max(args.limit, 50) if args.limit == 10
                         else args.limit)

    if args.check_keys:
        return check_keys()
    if args.keygen:
        return keygen(args.facility)
    if args.db:
        return inspect_db(limit=args.limit, table=args.table)

    if not any((args.all, args.boundary, args.facilities, args.roads,
                args.graph, args.road_names)):
        parser.print_help()
        return 2

    params = _load_params()
    stages = []
    if args.all or args.boundary:
        stages.append(("boundary", lambda: build_boundary(params)))
    if args.all or args.facilities:
        stages.append(("facilities", lambda: build_facilities(params)))
    if args.all or args.roads:
        stages.append(("roads", lambda: build_roads(params, args.road_classes)))
    if args.all or args.graph:
        stages.append(("graph", lambda: build_graph(params)))
    if args.all or args.road_names:
        stages.append(("road-names", lambda: build_road_names(params)))

    results: dict[str, str] = {}
    for name, run in stages:
        try:
            results[name] = "ok" if run() else "failed"
        except ImportError as exc:
            results[name] = f"missing dependency: {exc.name or exc}"
            logger.error("Stage '%s' needs the geo extra: uv sync --extra geo", name)
        except Exception as exc:
            logger.exception("Stage '%s' failed.", name)
            results[name] = f"{exc.__class__.__name__}: {exc}"

    print("\n" + "=" * 68)
    print("BUILD SUMMARY")
    print("=" * 68)
    for name, status in results.items():
        print(f"  [{'OK  ' if status == 'ok' else 'FAIL'}] {name:12s}"
              f"{'' if status == 'ok' else status}")
    print("=" * 68)
    print("\nNext:  uv run kedro run")
    return 0 if all(v == "ok" for v in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
