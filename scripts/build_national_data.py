"""One-shot national data build: SA roads, health facilities, boundary, graph.

This is the step that turns the province-scoped prototype into a national one.
Run it once; everything downstream reads its output.

    python scripts/build_national_data.py --all

Stages (each can be run alone):

  --boundary    Download an authoritative South Africa boundary polygon.
  --facilities  Pull HDX `hotosm_zaf_health_facilities` — every clinic, hospital
                and pharmacy tagged in OSM nationally. Free, no API key.
  --roads       Download the Geofabrik South Africa extract and filter it to
                freight-relevant road classes.
  --graph       Build the routable national graph and snap facilities onto it.

Scale and time expectations, so nothing looks broken when it is merely slow:

  * The Geofabrik extract is ~250-350 MB. On a slow link this is the long pole.
  * The national road graph will be far larger than the 63,346-node province
    graph — expect several hundred thousand edges and a few minutes of build.
  * Peak memory during graph construction is the constraint, not disk. If it is
    killed, re-run with `--road-classes core` to drop `tertiary` and
    `unclassified`.

On refresh cadence: the facility export updates through OSM contributions, not in
real time. **Monthly is right.** Do not fetch it per request.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from coldchain_med.facilities import FacilityRegistry, SEED_FACILITIES  # noqa: E402
from coldchain_med.sa_boundary import SA_BBOX  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s | %(message)s")
logger = logging.getLogger("build")

DATA = ROOT / "data"
MAP_DIR = DATA / "01_raw" / "map"
FAC_DIR = DATA / "01_raw" / "facilities"
GRAPH_DIR = DATA / "08_graph"

ROADS_EXTRACT = MAP_DIR / "south_africa_roads.gpkg"
BOUNDARY_PATH = MAP_DIR / "south_africa_boundary.geojson"
FACILITIES_PATH = FAC_DIR / "facilities.json"
GRAPH_PATH = GRAPH_DIR / "national_road_graph.pkl"

HDX_DATASET = "hotosm_zaf_health_facilities"

# Boundary sources, tried in order. Both are public and keyless.
BOUNDARY_SOURCES = [
    ("Nominatim (OSM relation)",
     "https://nominatim.openstreetmap.org/search"
     "?q=South+Africa&format=json&polygon_geojson=1&limit=1&countrycodes=za"),
]

CORE_CLASSES = frozenset({
    "motorway", "motorway_link", "trunk", "trunk_link",
    "primary", "primary_link", "secondary", "secondary_link",
})


# ---------------------------------------------------------------------------
def build_boundary() -> bool:
    """Fetch an authoritative national boundary. Falls back to the built-in."""
    import requests

    MAP_DIR.mkdir(parents=True, exist_ok=True)
    if BOUNDARY_PATH.exists():
        logger.info("Boundary already present at %s — skipping.", BOUNDARY_PATH)
        return True

    for label, url in BOUNDARY_SOURCES:
        try:
            logger.info("Fetching the national boundary from %s ...", label)
            resp = requests.get(
                url, headers={"User-Agent": "ColdProofSA/0.1 (build script)"}, timeout=60)
            resp.raise_for_status()
            payload = resp.json()
            if not payload:
                continue
            geom = payload[0].get("geojson")
            if not geom:
                continue
            BOUNDARY_PATH.write_text(json.dumps(
                {"type": "Feature", "properties": {"name": "South Africa", "source": label},
                 "geometry": geom}), encoding="utf-8")
            logger.info("Wrote %s", BOUNDARY_PATH)
            return True
        except Exception as exc:
            logger.warning("%s failed (%s).", label, exc)

    logger.warning("Could not fetch an authoritative boundary. The built-in "
                   "simplified outline will be used — it is adequate for "
                   "containment checks and already excludes Lesotho and Eswatini.")
    return False


# ---------------------------------------------------------------------------
def build_facilities() -> bool:
    """Pull the HDX health-facility export and build the national registry."""
    FAC_DIR.mkdir(parents=True, exist_ok=True)
    export_path = _download_hdx_facilities()

    if export_path is None:
        logger.warning("No HDX export available. Writing the %d-facility seed set so "
                       "the system is usable offline.", len(SEED_FACILITIES))
        registry = FacilityRegistry()
    else:
        registry = FacilityRegistry.from_hdx_export(export_path, include_seed=True)

    registry.save(FACILITIES_PATH)
    logger.info("Facility registry: %d entries -> %s", len(registry), FACILITIES_PATH)
    logger.info("Sources: %s", registry.source_counts())
    return True


def _download_hdx_facilities() -> Path | None:
    """Download via hdx-python-api, falling back to a direct CKAN API call."""
    # Preferred: the official client.
    try:
        from hdx.api.configuration import Configuration
        from hdx.data.dataset import Dataset

        try:
            Configuration.create(hdx_site="prod", user_agent="ColdProofSA",
                                 hdx_read_only=True)
        except Exception:
            pass  # already configured in this process

        logger.info("Reading %s from HDX ...", HDX_DATASET)
        dataset = Dataset.read_from_hdx(HDX_DATASET)
        if dataset is None:
            logger.warning("HDX returned no dataset named %s.", HDX_DATASET)
        else:
            for resource in dataset.get_resources():
                fmt = (resource.get("format") or "").lower()
                if fmt in ("geojson", "csv"):
                    logger.info("Downloading resource: %s (%s)",
                                resource.get("name"), fmt)
                    _url, local = resource.download(folder=str(FAC_DIR))
                    logger.info("Downloaded -> %s", local)
                    return Path(local)
            logger.warning("No GeoJSON or CSV resource on the dataset.")
    except ImportError:
        logger.info("hdx-python-api not installed; trying the CKAN API directly. "
                    "(`pip install hdx-python-api` for the supported path.)")
    except Exception as exc:
        logger.warning("HDX client failed (%s); trying the CKAN API directly.", exc)

    # Fallback: CKAN, which is what the client talks to anyway.
    try:
        import requests

        meta = requests.get(
            "https://data.humdata.org/api/3/action/package_show",
            params={"id": HDX_DATASET},
            headers={"User-Agent": "ColdProofSA/0.1"}, timeout=90)
        meta.raise_for_status()
        resources = meta.json()["result"]["resources"]
        for resource in resources:
            fmt = (resource.get("format") or "").lower()
            if fmt in ("geojson", "csv"):
                url = resource["url"]
                suffix = ".geojson" if fmt == "geojson" else ".csv"
                local = FAC_DIR / f"{HDX_DATASET}{suffix}"
                logger.info("Downloading %s ...", url)
                with requests.get(url, stream=True, timeout=600,
                                  headers={"User-Agent": "ColdProofSA/0.1"}) as r:
                    r.raise_for_status()
                    with local.open("wb") as fh:
                        for chunk in r.iter_content(1 << 16):
                            if chunk:
                                fh.write(chunk)
                logger.info("Downloaded -> %s", local)
                return local
        logger.warning("No downloadable GeoJSON/CSV resource found.")
    except Exception as exc:
        logger.warning("Direct CKAN download failed (%s).", exc)

    return None


# ---------------------------------------------------------------------------
def build_roads(road_classes: str) -> bool:
    from coldchain_med.road_network import FREIGHT_FCLASSES, extract_national_roads

    classes = CORE_CLASSES if road_classes == "core" else FREIGHT_FCLASSES
    MAP_DIR.mkdir(parents=True, exist_ok=True)
    logger.info("Building the national road extract (bbox=%s, %d classes) ...",
                SA_BBOX, len(classes))
    result = extract_national_roads(ROADS_EXTRACT, bbox=SA_BBOX, fclasses=classes)
    logger.info("Road extract: %s", json.dumps(
        {k: v for k, v in result.items() if k != "signature"}, indent=2))
    return True


def build_graph() -> bool:
    from coldchain_med.road_network import build_graph as build, snap_facilities

    if not ROADS_EXTRACT.exists():
        logger.error("No road extract at %s — run with --roads first.", ROADS_EXTRACT)
        return False

    GRAPH_DIR.mkdir(parents=True, exist_ok=True)
    bundle = build(ROADS_EXTRACT)
    bundle.save(GRAPH_PATH)
    logger.info("Graph saved -> %s", GRAPH_PATH)

    registry = (FacilityRegistry.load(FACILITIES_PATH)
                if FACILITIES_PATH.exists() else FacilityRegistry())
    snapped = snap_facilities(bundle, registry)
    (GRAPH_DIR / "facility_snap.json").write_text(
        json.dumps({k: {**v, "node": list(v["node"])} for k, v in snapped.items()},
                   indent=1), encoding="utf-8")

    unreachable = [k for k, v in snapped.items() if not v["reachable"]]
    logger.info("Snapped %d facilities; %d are further than 25 km from any mapped "
                "road (likely OSM coverage gaps).", len(snapped), len(unreachable))
    if unreachable:
        logger.info("Unreachable: %s", ", ".join(unreachable[:12])
                    + (" ..." if len(unreachable) > 12 else ""))

    print("\n" + "=" * 70)
    print("NATIONAL GRAPH BUILD COMPLETE")
    print("=" * 70)
    for key in ("nodes_main", "edges_main", "component_count", "stranded_fraction",
                "total_length_km"):
        print(f"  {key:22s} {bundle.meta.get(key)}")
    if bundle.meta.get("edges_main", 0) < 200_000:
        print("\n  ⚠  Fewer edges than a national freight network should have.")
        print("     Check that the bbox is national and that a stale province-scoped")
        print("     extract was not reused (see road_network.extract_national_roads).")
    print("=" * 70 + "\n")
    return True


# ---------------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build ColdProof SA's national data layer.")
    ap.add_argument("--all", action="store_true", help="Run every stage in order.")
    ap.add_argument("--boundary", action="store_true")
    ap.add_argument("--facilities", action="store_true")
    ap.add_argument("--roads", action="store_true")
    ap.add_argument("--graph", action="store_true")
    ap.add_argument("--road-classes", choices=["freight", "core"], default="freight",
                    help="'core' drops tertiary/unclassified for a smaller graph.")
    args = ap.parse_args(argv)

    if not any((args.all, args.boundary, args.facilities, args.roads, args.graph)):
        ap.print_help()
        return 2

    stages = []
    if args.all or args.boundary:
        stages.append(("boundary", build_boundary))
    if args.all or args.facilities:
        stages.append(("facilities", build_facilities))
    if args.all or args.roads:
        stages.append(("roads", lambda: build_roads(args.road_classes)))
    if args.all or args.graph:
        stages.append(("graph", build_graph))

    # One stage failing must not abort the rest: the road download is the long
    # pole, and losing a 300 MB fetch because the facility export changed shape
    # is a bad afternoon.
    results: dict[str, str] = {}
    for name, fn in stages:
        try:
            results[name] = "ok" if fn() else "failed"
        except Exception as exc:
            logger.exception("Stage '%s' failed: %s", name, exc)
            results[name] = f"error: {exc.__class__.__name__}"

    print("\n" + "=" * 70)
    print("BUILD SUMMARY")
    print("=" * 70)
    for name, status in results.items():
        mark = "OK  " if status == "ok" else "FAIL"
        print(f"  [{mark}] {name:12s} {status if status != 'ok' else ''}")
    print("=" * 70)
    print("\nNext:")
    print("  uvicorn app.backend:app --port 8000")
    print("  streamlit run app/dashboard.py")
    return 0 if all(v == "ok" for v in results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
