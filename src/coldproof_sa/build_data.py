"""SUPERSEDED — do not edit. See `coldproof_sa/cli.py`.

This module is an earlier copy of the build stages. The console script
`coldproof-build` is wired to `coldproof_sa.cli:main` (see pyproject.toml
[project.scripts]), so NOTHING here runs: `cli.py` carries its own copies of
`build_boundary`, `build_facilities`, `build_roads` and `build_graph`, and they
are the ones that execute.

Two copies of the same build logic is how a fix lands in the file that is not
running. This one is kept only so an import of it does not break; the
`--road-names` stage was added to `cli.py` alone, which is why the two now
differ. Delete this file once nothing imports it.

Original module docstring follows.

`coldproof-build` — fetch the national data layer.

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

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s | %(message)s")
logger = logging.getLogger("coldproof_sa.build")

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"

BOUNDARY_PATH = DATA / "01_raw" / "map" / "south_africa_boundary.geojson"
FACILITIES_DIR = DATA / "01_raw" / "facilities"
ROADS_EXTRACT = DATA / "01_raw" / "map" / "south_africa_roads.gpkg"
GRAPH_PATH = DATA / "08_graph" / "road_graph_bundle.pkl"

HDX_DATASET = "hotosm_zaf_health_facilities"

CORE_CLASSES = frozenset({
    "motorway", "motorway_link", "trunk", "trunk_link",
    "primary", "primary_link", "secondary", "secondary_link",
})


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="coldproof-build",
        description="Fetch ColdProof SA's national data layer.")
    parser.add_argument("--all", action="store_true", help="Run every stage.")
    parser.add_argument("--boundary", action="store_true")
    parser.add_argument("--facilities", action="store_true")
    parser.add_argument("--roads", action="store_true")
    parser.add_argument("--graph", action="store_true")
    parser.add_argument("--road-classes", choices=["freight", "core"], default="freight",
                        help="'core' drops tertiary/unclassified for a smaller graph.")
    args = parser.parse_args(argv)

    if not any((args.all, args.boundary, args.facilities, args.roads, args.graph)):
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
