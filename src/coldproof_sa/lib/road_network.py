"""National road graph from the OpenStreetMap / Geofabrik extract.

The EcoTransit pipeline already downloaded the **full South Africa** Geofabrik
extract and then threw most of it away with a Northern Cape bounding-box clip
(`data_extraction/nodes.py`). Going national is therefore mostly a matter of not
discarding data — but three things do have to change, and one of them is a trap:

  1. The bbox becomes national (`sa_boundary.SA_BBOX`).
  2. **The output path must change too.** `extract_osm_roads` is idempotent: it
     reuses the target file if it exists. Point it at the old
     `northern_cape_roads.gpkg` with a national bbox and it will silently hand
     back the province-scoped extract and every downstream number will be wrong
     with no error anywhere. This module refuses to reuse a cache whose recorded
     bbox does not match the requested one.
  3. Road-class filtering becomes mandatory rather than optional. The NC extract
     kept 43,424 segments of which **59.8% were `track`** (ungraded farm tracks).
     At national scale, keeping tracks produces a graph in the millions of edges
     that is both unroutable in reasonable time and wrong — a refrigerated van
     carrying vaccines does not use a farm track.

Scale expectation: the province graph was 63,346 nodes / 68,974 edges. Filtered to
motorway/trunk/primary/secondary/tertiary nationally, expect roughly 300k–600k
edges. That is large but tractable for Dijkstra with a good heap; it is the graph
*construction* (endpoint clustering) that dominates, not the queries.

**Disconnected components are the real risk.** OSM road tagging in South Africa is
sparse in exactly the rural districts where the target clinics are, so a national
graph will have islands. The build reports them, keeps the largest component for
routing, and `routing.py` degrades to a clearly flagged straight-line estimate
rather than failing silently when an endpoint is unreachable.
"""
from __future__ import annotations

import json
import logging
import math
import pickle
from dataclasses import dataclass
from pathlib import Path

import networkx as nx

from .sa_boundary import SA_BBOX, point_in_south_africa

logger = logging.getLogger("coldproof_sa.lib.roads")

GEOFABRIK_SA_URL = "https://download.geofabrik.de/africa/south-africa-latest-free.shp.zip"

# Freight-relevant classes only. A vaccine van uses these; it does not use
# `track`, `path`, `footway`, `service` or `residential` for inter-facility runs.
FREIGHT_FCLASSES: frozenset[str] = frozenset({
    "motorway", "motorway_link",
    "trunk", "trunk_link",
    "primary", "primary_link",
    "secondary", "secondary_link",
    "tertiary", "tertiary_link",
    "unclassified",   # kept: often the only mapped access to a rural clinic
})

# Default free-flow speeds by class, km/h. Used when OSM has no maxspeed tag —
# which, in the Northern Cape extract, was 97.0% of segments.
DEFAULT_SPEED_KMH: dict[str, float] = {
    "motorway": 120.0, "motorway_link": 80.0,
    "trunk": 100.0, "trunk_link": 70.0,
    "primary": 90.0, "primary_link": 60.0,
    "secondary": 80.0, "secondary_link": 55.0,
    "tertiary": 65.0, "tertiary_link": 45.0,
    "unclassified": 45.0,
}

# Relative surface-roughness multiplier per class. A documented modelling
# assumption, NOT a fitted value — carried over from the original project's
# DATA_DICTIONARY, which states this explicitly and is right to.
#
# DEPRECATED FOR ROUTE CHOICE. This was the heart of the edge cost the router
# minimised, and for a seafood cold chain that is defensible: a rough road
# bruises a carcass. A vaccine does not bruise. Potency is lost to an Arrhenius
# reaction in temperature and time, and road surface has no causal link to it,
# so weighting routes by this quantity biased every national route — away from
# the unclassified roads that are frequently the only mapped access to a rural
# clinic — in service of a mechanism that does not exist for this cargo.
#
# `routing.thermal_edge_cost` replaced it. Both the value and the
# `spoilage_cost_edge` attribute below are still written, for two reasons: an
# existing 668 MB national graph must keep loading without a 40-minute rebuild,
# and `routing.compare_weightings` scores the new cost against the old one on
# real pairs so the change is measured rather than asserted. Nothing chooses a
# route on it by default any more.
ROUGHNESS_BY_FCLASS: dict[str, float] = {
    "motorway": 1.0, "motorway_link": 1.0,
    "trunk": 1.05, "trunk_link": 1.1,
    "primary": 1.15, "primary_link": 1.2,
    "secondary": 1.3, "secondary_link": 1.35,
    "tertiary": 1.6, "tertiary_link": 1.65,
    "unclassified": 2.1,
}

# Endpoint-merge distance when stitching segments into a routable graph.
SNAP_TOLERANCE_M = 150.0

# Bumped when a change to the builder alters the numbers a stored bundle
# returns, so a graph pickled by an older build can be recognised rather than
# trusted. See `builder_version` in the bundle meta for what changed at 2.
GRAPH_BUILDER_VERSION = 2

EARTH_R_KM = 6371.0088


def haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_R_KM * math.asin(min(1.0, math.sqrt(a)))


# ---------------------------------------------------------------------------
@dataclass
class GraphBundle:
    """Same shape as the EcoTransit bundle, so downstream code is unchanged.

    {G_main, cluster_coord, main_nodes} plus national build metadata.
    """
    G_main: nx.Graph
    cluster_coord: dict
    main_nodes: set
    meta: dict

    @property
    def node_count(self) -> int:
        return self.G_main.number_of_nodes()

    @property
    def edge_count(self) -> int:
        return self.G_main.number_of_edges()

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as fh:
            pickle.dump({"G_main": self.G_main, "cluster_coord": self.cluster_coord,
                         "main_nodes": self.main_nodes, "meta": self.meta}, fh)
        (path.with_suffix(".meta.json")).write_text(json.dumps(self.meta, indent=2))
        return path

    @classmethod
    def load(cls, path: str | Path) -> "GraphBundle":
        with Path(path).open("rb") as fh:
            d = pickle.load(fh)
        return cls(d["G_main"], d["cluster_coord"], d["main_nodes"], d.get("meta", {}))


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------
def describe_signature_mismatch(cached: dict, requested: dict) -> str:
    """Name the fields that differ between a cached extract and this request.

    The signature guard is correct and must stay, but "the signatures differ" is
    not an actionable message. A one-line diff of bbox / classes / url is the
    difference between "re-filter with the right bbox" and "re-download a
    gigabyte for no reason".
    """
    # A sidecar carrying none of the expected fields is a schema problem, not a
    # data problem. Fall through and it reports "bbox cached=None", which reads
    # as "your extract covers the wrong area" — a confident wrong answer.
    if not any(key in cached for key in ("bbox", "fclasses", "url")):
        return ("the sidecar signature has an unrecognised shape "
                f"(cached keys={sorted(cached)}, expected keys={sorted(requested)})")

    parts: list[str] = []

    cached_bbox, requested_bbox = cached.get("bbox"), requested.get("bbox")
    if cached_bbox != requested_bbox:
        parts.append(f"bbox cached={cached_bbox} requested={requested_bbox}")

    cached_classes = set(cached.get("fclasses") or [])
    requested_classes = set(requested.get("fclasses") or [])
    if cached_classes != requested_classes:
        only_cached = sorted(cached_classes - requested_classes)
        only_requested = sorted(requested_classes - cached_classes)
        detail = []
        if only_requested:
            detail.append(f"requested but not in the extract: {only_requested}")
        if only_cached:
            detail.append(f"in the extract but not requested: {only_cached}")
        parts.append("road classes differ (" + "; ".join(detail) + ")")

    if cached.get("url") != requested.get("url"):
        parts.append(f"source url cached={cached.get('url')} "
                     f"requested={requested.get('url')}")

    if not parts:
        # Signatures compared unequal but no known field differs — a schema
        # change in the sidecar. Say so rather than implying a data problem.
        return ("the sidecar signature has an unrecognised shape "
                f"(cached keys={sorted(cached)}, expected keys={sorted(requested)})")
    return "; ".join(parts)


def extract_national_roads(
    target_path: str | Path,
    bbox: list[float] | None = None,
    download_url: str = GEOFABRIK_SA_URL,
    fclasses: frozenset[str] = FREIGHT_FCLASSES,
    allow_download: bool = True,
) -> dict:
    """Download the SA extract and filter it to freight-relevant classes.

    Idempotent, but **safely** so: a cached extract is reused only when its
    sidecar records the same bbox and class filter. A mismatch forces a rebuild
    instead of silently serving province-scoped data under a national request.
    """
    target = Path(target_path)
    bbox = bbox or SA_BBOX
    sidecar = target.with_suffix(target.suffix + ".build.json")
    signature = {"bbox": bbox, "fclasses": sorted(fclasses), "url": download_url}

    mismatch: str | None = None
    if target.exists():
        cached = {}
        try:
            cached = json.loads(sidecar.read_text(encoding="utf-8"))
        except Exception:
            pass
        if cached.get("signature") == signature:
            logger.info("[ROADS] Reusing extract at %s (signature matches).", target)
            return {"path": str(target), "reused": True, **cached}
        mismatch = describe_signature_mismatch(cached.get("signature", {}), signature)
        logger.warning(
            "[ROADS] %s exists but was built with a DIFFERENT signature, so it "
            "cannot be reused: %s. Rebuilding rather than reusing — this is the "
            "trap that silently serves a province-scoped graph under a national "
            "request.", target, mismatch)

    if not allow_download:
        # Say WHICH state this is. "No valid extract" for a 137 MB file that is
        # sitting right there reads as "the file is missing or corrupt" and sends
        # people off to re-download a 1.16 GB archive, when the real answer is a
        # cheap re-filter of an archive already on disk.
        if mismatch is not None:
            raise FileNotFoundError(
                f"The road extract at {target} exists but was built with a "
                f"different signature, so reusing it would serve the wrong area "
                f"under a national request: {mismatch}. allow_download=False, so "
                f"it cannot be rebuilt in this run either.\n"
                f"  Fix:  uv run coldproof-build --roads --graph\n"
                f"  The downloaded OSM archive under "
                f"{target.parent / '_osm_download'} is reused if present, so that "
                f"re-filters what is already on disk rather than fetching again."
            )
        raise FileNotFoundError(
            f"No road extract at {target} and allow_download=False.\n"
            f"  Build it with:  uv run coldproof-build --roads --graph"
        )

    import geopandas as gpd  # heavy; imported only on the build path
    import requests
    import zipfile
    import os

    work = target.parent / "_osm_download"
    work.mkdir(parents=True, exist_ok=True)
    local_zip = work / "south-africa-latest-free.shp.zip"
    extract_dir = work / "unzipped"
    extract_dir.mkdir(exist_ok=True)

    if not local_zip.exists():
        logger.info("[ROADS] Downloading the national OSM extract from %s "
                    "(this is ~200-300 MB and takes a while) ...", download_url)
        headers = {"User-Agent": "Mozilla/5.0 (ColdProofSA build script)"}
        with requests.get(download_url, headers=headers, stream=True, timeout=1800) as resp:
            resp.raise_for_status()
            with local_zip.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=1 << 16):
                    if chunk:
                        fh.write(chunk)
        logger.info("[ROADS] Download complete (%.1f MB).", local_zip.stat().st_size / 1e6)

    wanted = ("gis_osm_roads_free_1.shp", "gis_osm_roads_free_1.shx",
              "gis_osm_roads_free_1.dbf", "gis_osm_roads_free_1.prj")
    with zipfile.ZipFile(local_zip) as zf:
        for member in zf.namelist():
            if any(member.endswith(w) for w in wanted):
                zf.extract(member, extract_dir)

    shp = None
    for root, _dirs, files in os.walk(extract_dir):
        for name in files:
            if name.endswith("gis_osm_roads_free_1.shp"):
                shp = os.path.join(root, name)
    if shp is None:
        raise FileNotFoundError("gis_osm_roads_free_1.shp not found in the archive.")

    logger.info("[ROADS] Reading the national shapefile ...")
    roads = gpd.read_file(shp, engine="pyogrio")
    total = len(roads)

    min_lon, min_lat, max_lon, max_lat = bbox
    roads = roads.cx[min_lon:max_lon, min_lat:max_lat]
    after_bbox = len(roads)

    if "fclass" in roads.columns:
        roads = roads[roads["fclass"].isin(fclasses)]
    after_class = len(roads)

    logger.info("[ROADS] %d total -> %d in national bbox -> %d freight-relevant "
                "(%.1f%% discarded as non-freight classes).",
                total, after_bbox, after_class,
                100.0 * (1 - after_class / max(1, after_bbox)))

    target.parent.mkdir(parents=True, exist_ok=True)
    suffix = target.suffix.lower()
    if suffix == ".gpkg":
        roads.to_file(target, driver="GPKG", layer="edges", engine="pyogrio")
    elif suffix == ".parquet":
        roads.to_parquet(target)
    else:
        roads.to_file(target, driver="GeoJSON")

    record = {
        "signature": signature,
        "segments_total": int(total),
        "segments_in_bbox": int(after_bbox),
        "segments_kept": int(after_class),
        "path": str(target),
    }
    sidecar.write_text(json.dumps(record, indent=2), encoding="utf-8")
    logger.info("[ROADS] Wrote %s (%d segments).", target, after_class)
    return {**record, "reused": False}


# ---------------------------------------------------------------------------
# Graph construction
# ---------------------------------------------------------------------------
# Bumped to 2 with the builder, so a bundle pickled before the edge-length fix
# no longer matches the key a current build computes and is rebuilt instead of
# reused. Reusing it would have served understated distances from a cache with
# a key that said it was current.
GRAPH_CACHE_SCHEMA = 2


def cell_centre(node, snap_tolerance_m: float = SNAP_TOLERANCE_M):
    """The centre of the grid cell a node id names, as (lon, lat).

    A graph node id IS its cell index, so the centre can be recovered from the
    id alone. That matters for a bundle built before the builder started
    storing centres: those bundles carry, per cell, the first OSM vertex that
    happened to reach it, which can sit most of a cell diagonal from the road.
    Drawing a route through those points makes a line that wanders, and a
    wandering line measures longer than the road it is drawing.

    Returns None for an id that is not a cell, so a caller can fall back to
    whatever coordinate the bundle holds.
    """
    if not (isinstance(node, tuple) and len(node) == 2):
        return None
    try:
        i, j = int(node[0]), int(node[1])
    except (TypeError, ValueError):
        return None
    deg = float(snap_tolerance_m) / 111_320.0
    return (round(i * deg, 6), round(j * deg, 6))


def graph_cache_key(
    extract_path: str | Path,
    snap_tolerance_m: float = SNAP_TOLERANCE_M,
    thermal_weight: float = 0.5,
    mech_weight: float = 0.5,
    roughness_exponent: float = 1.0,
) -> dict:
    """Everything that changes the graph, in one comparable record.

    Building the national graph takes ~40 minutes, and the pipeline rebuilt it on
    every `kedro run`. Reusing it is only safe if we can say precisely what it
    was built from — the same discipline as the extract's own `.build.json`
    sidecar, and for the same reason: a silently stale national graph is worse
    than a slow one.

    Included, because each of them changes the result:
      * the extract's signature (bbox, road classes, source url) — read from its
        sidecar, so a re-extract invalidates the graph automatically;
      * the snap tolerance, which decides which OSM ways become one junction;
      * the three cost weights baked into `spoilage_cost_edge`;
      * the boundary's fingerprint — it decides which vertices are dropped as
        outside South Africa, so a boundary change must invalidate the graph.
        The file PATH is deliberately excluded: it differs between a developer
        machine and a container without changing the answer.
    """
    from .sa_boundary import boundary_info

    path = Path(extract_path)
    sidecar = path.with_suffix(path.suffix + ".build.json")
    signature = None
    try:
        signature = json.loads(sidecar.read_text(encoding="utf-8")).get("signature")
    except Exception:
        # No sidecar means we cannot prove what the extract is, so the key is
        # deliberately unusable for reuse rather than optimistically equal.
        signature = None

    info = boundary_info()
    return {
        "schema": GRAPH_CACHE_SCHEMA,
        "extract_signature": signature,
        "snap_tolerance_m": float(snap_tolerance_m),
        "thermal_weight": float(thermal_weight),
        "mech_weight": float(mech_weight),
        "roughness_exponent": float(roughness_exponent),
        "boundary": {
            "origin": info.get("origin"),
            "tolerance_m": info.get("tolerance_m"),
            "polygons": info.get("polygons"),
            "holes": info.get("holes"),
            "vertices": info.get("vertices"),
        },
    }


def graph_cache_key_is_reusable(key: dict | None) -> bool:
    """A key with no extract signature can never authorise reuse."""
    return bool(key) and key.get("extract_signature") is not None


def build_graph(
    extract_path: str | Path,
    snap_tolerance_m: float = SNAP_TOLERANCE_M,
    thermal_weight: float = 0.5,
    mech_weight: float = 0.5,
    roughness_exponent: float = 1.0,
) -> GraphBundle:
    """Build the routable national graph from a filtered extract.

    Nodes are segment endpoints clustered on a grid at `snap_tolerance_m`, which
    is how separate OSM ways that meet at a junction become one node. Edge
    attributes match the EcoTransit bundle so downstream code is unchanged:
    `length_km`, `travel_time_hr`, `roughness`, `spoilage_cost_edge`, `fclass`.
    """
    import geopandas as gpd

    path = Path(extract_path)
    logger.info("[ROADS] Building the national graph from %s ...", path)
    gdf = gpd.read_file(path, engine="pyogrio") if path.suffix != ".parquet" \
        else gpd.read_parquet(path)

    # Grid cell size in degrees, from the snap tolerance at mid-latitude.
    deg = snap_tolerance_m / 111_320.0

    def cell(lon: float, lat: float) -> tuple[int, int]:
        return (int(round(lon / deg)), int(round(lat / deg)))

    G = nx.Graph()
    cluster_coord: dict[tuple[int, int], tuple[float, float]] = {}
    skipped_outside = 0
    added = 0

    for row in gdf.itertuples():
        geom = getattr(row, "geometry", None)
        if geom is None or geom.is_empty:
            continue
        fclass = str(getattr(row, "fclass", "unclassified"))
        raw_speed = getattr(row, "maxspeed", None)
        try:
            speed = float(raw_speed)
        except (TypeError, ValueError):
            speed = 0.0
        # OSM uses maxspeed=0 as "unknown", not "zero". Treating it literally is
        # what makes every travel time infinite.
        if speed <= 0:
            speed = DEFAULT_SPEED_KMH.get(fclass, 60.0)
            speed_source = "default_by_class"
        else:
            speed_source = "observed"

        roughness = ROUGHNESS_BY_FCLASS.get(fclass, 1.8)
        coords = list(geom.coords) if geom.geom_type == "LineString" else []
        if not coords and geom.geom_type == "MultiLineString":
            coords = [c for part in geom.geoms for c in part.coords]
        if len(coords) < 2:
            continue

        prev_cell = None
        prev_pt = None
        # Road travelled since the last edge was emitted. Vertices that land in
        # the same cell produce no edge, and the ground they cover has to be
        # carried forward or it is simply lost. Measuring only the hop from the
        # last vertex of one cell to the first vertex of the next charges a
        # 150 m cell crossing at the width of the gap between two adjacent OSM
        # vertices, which on a densely-drawn road is a few metres. The error is
        # one-sided and worst on exactly the winding rural roads a clinic sits
        # on, so it understated their length and their drive time, and the
        # router then preferred them for a reason that was not real.
        run_km = 0.0
        for lon, lat, *_ in coords:
            if not point_in_south_africa(lon, lat):
                skipped_outside += 1
                prev_cell, prev_pt, run_km = None, None, 0.0
                continue
            c = cell(lon, lat)
            if c not in cluster_coord:
                # The CENTRE of the cell, not the first vertex that happened to
                # land in it. A representative chosen by whichever way reached
                # the cell first is an arbitrary point up to a cell diagonal
                # away from the road, so a polyline through those
                # representatives zigzags and measures longer than the road it
                # describes.
                centre = (round(c[0] * deg, 6), round(c[1] * deg, 6))
                cluster_coord[c] = centre
                G.add_node(c, lon=centre[0], lat=centre[1])
            if prev_pt is not None:
                run_km += haversine_km(prev_pt[0], prev_pt[1], lon, lat)
            if prev_cell is not None and prev_cell != c:
                length_km = run_km
                run_km = 0.0
                if length_km > 0:
                    tt = length_km / speed
                    spoil = tt * (thermal_weight + mech_weight * (roughness ** roughness_exponent))
                    existing = G.get_edge_data(prev_cell, c)
                    # Parallel ways between the same pair of vertices are
                    # resolved by TRAVEL TIME now, not by the roughness cost.
                    # Keeping the old tie-break would have let a quantity with
                    # no bearing on vaccine potency decide which of two roads
                    # even entered the graph — a bias the router downstream
                    # could then never see or undo.
                    if existing is None or tt < existing.get("travel_time_hr", float("inf")):
                        G.add_edge(prev_cell, c, length_km=length_km, travel_time_hr=tt,
                                   travel_time=tt, roughness=roughness, maxspeed=speed,
                                   speed_source=speed_source, fclass=fclass,
                                   # `weight` is the graph's DEFAULT edge cost,
                                   # and networkx uses it whenever a caller
                                   # does not name one. It is travel time now:
                                   # an unnamed default must be the neutral
                                   # choice, not a silent opinion about road
                                   # surface. The roughness cost stays under
                                   # its own key for `compare_weightings`.
                                   spoilage_cost_edge=spoil, weight=tt)
                        added += 1
            prev_cell, prev_pt = c, (lon, lat)

    components = list(nx.connected_components(G))
    components.sort(key=len, reverse=True)
    main_nodes = set(components[0]) if components else set()
    G_main = G.subgraph(main_nodes).copy() if main_nodes else G

    stranded = G.number_of_nodes() - len(main_nodes)
    meta = {
        "extract_path": str(path),
        "nodes_total": G.number_of_nodes(),
        "edges_total": G.number_of_edges(),
        "nodes_main": G_main.number_of_nodes(),
        "edges_main": G_main.number_of_edges(),
        "component_count": len(components),
        "stranded_nodes": stranded,
        "stranded_fraction": round(stranded / max(1, G.number_of_nodes()), 5),
        "snap_tolerance_m": snap_tolerance_m,
        "points_outside_sa_dropped": skipped_outside,
        # Which builder produced this bundle. Bundle 1 measured an edge as the
        # hop between the last vertex of one cell and the first vertex of the
        # next, which discarded the road covered inside a cell, and it placed a
        # node on the first vertex that reached the cell instead of on the
        # cell's centre. A bundle at version 1 understates road distance and
        # draws a route longer than the road it represents, so the service
        # reports both facts on screen instead of quietly serving the numbers.
        "builder_version": GRAPH_BUILDER_VERSION,
        "total_length_km": round(
            sum(d.get("length_km", 0.0) for _, _, d in G_main.edges(data=True)), 1),
        # Provenance, so this bundle can be reused instead of rebuilt. Stamped
        # here rather than by the caller so BOTH entry points — `coldproof-build
        # --graph` (via GraphBundle.save, which writes meta.json) and the Kedro
        # node — record it identically. A bundle without this key is simply
        # never reused.
        "cache_key": graph_cache_key(extract_path, snap_tolerance_m,
                                     thermal_weight, mech_weight,
                                     roughness_exponent),
    }

    logger.info("[ROADS] Graph: %d nodes / %d edges in the largest of %d components. "
                "%d nodes (%.2f%%) stranded on islands.",
                meta["nodes_main"], meta["edges_main"], meta["component_count"],
                stranded, 100 * meta["stranded_fraction"])
    if len(components) > 1:
        logger.warning(
            "[ROADS] %d disconnected components. This is expected at national scale — "
            "OSM road tagging is sparse in exactly the rural districts the target "
            "clinics sit in. Routing to a stranded facility falls back to a "
            "straight-line estimate, flagged as 'estimated'.", len(components))

    return GraphBundle(G_main=G_main, cluster_coord=cluster_coord,
                       main_nodes=main_nodes, meta=meta)


def snap_facilities(bundle: GraphBundle, facilities) -> dict[str, dict]:
    """Map each facility onto its nearest graph node.

    Returns {facility_id: {"node": key, "distance_km": float, "reachable": bool}}.
    A facility more than ~25 km from any mapped road is almost certainly a gap in
    OSM coverage rather than a real location, and is flagged.
    """
    if not bundle.cluster_coord:
        return {}

    try:
        import numpy as np

        keys = list(bundle.G_main.nodes())
        pts = np.array([[bundle.cluster_coord[k][0], bundle.cluster_coord[k][1]] for k in keys])
        use_numpy = True
    except Exception:
        keys, pts, use_numpy = list(bundle.G_main.nodes()), None, False

    out: dict[str, dict] = {}
    for f in facilities:
        if use_numpy:
            import numpy as np

            # Equirectangular approximation is fine for nearest-node selection.
            dlon = (pts[:, 0] - f.lon) * math.cos(math.radians(f.lat))
            dlat = pts[:, 1] - f.lat
            idx = int(np.argmin(dlon * dlon + dlat * dlat))
            node = keys[idx]
        else:
            node = min(keys, key=lambda k: haversine_km(
                f.lon, f.lat, bundle.cluster_coord[k][0], bundle.cluster_coord[k][1]))
        nl, na = bundle.cluster_coord[node]
        dist = haversine_km(f.lon, f.lat, nl, na)
        out[f.facility_id] = {
            "node": node,
            "distance_km": round(dist, 3),
            "reachable": dist <= 25.0,
        }
        if dist > 25.0:
            logger.warning("[ROADS] %s is %.1f km from the nearest mapped road — "
                           "likely an OSM coverage gap.", f.name, dist)
    return out
