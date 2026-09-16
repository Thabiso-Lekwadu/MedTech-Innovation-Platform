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

    print(f"\nActive weather provider: {status['active_provider']}")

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
    args = parser.parse_args(argv)

    if args.check_keys:
        return check_keys()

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
