"""Which roads a route actually uses, by name.

## The problem this solves

A route the system produces is a list of graph nodes and a polyline. That is
enough to draw a line on a map and enough to integrate a thermal model along it,
and it is not enough for the person who has to drive it. "312 km, 4.1 hours" is
not a route; "N2 to Hluhluwe, then R22 north" is.

## Why the names are not simply in the graph

The graph is built from a Geofabrik roads extract, which does carry `name` and
`ref` per segment — but the builder keeps only the fields the routing cost
function needs (`length_km`, `travel_time_hr`, `roughness`,
`spoilage_cost_edge`, `fclass`). Adding two string fields to 1.66 million edges
would grow an already 350 MB pickle substantially and, worse, would require a
full graph rebuild (about 25 minutes) to take effect.

So the names live in a **separate, much smaller index**, built from the same
extract in a stage of its own. Building it does not touch the graph, so nobody
has to rebuild a national road network to get road names on a map.

## How the index works

For every named road segment in the extract, store one point — the segment
midpoint — as `float32` longitude and latitude, plus an integer into a table of
unique names. 1.66 million segments is then about 13 MB of coordinates and 6.6 MB
of indices, against roughly 50,000 distinct names.

Lookup is nearest-named-segment to a query point, over a **uniform grid**: bucket
every midpoint into a 0.05-degree cell once at load, then search the query
point's cell and its neighbours, widening the ring only if nothing is found.
That is a few hundred distance computations per query instead of 1.66 million,
it needs nothing beyond numpy, and it is exact within the widening radius. A
k-d tree would be marginally faster to query and would add scipy to the runtime;
this does not.

## The honesty rule

A nearest-neighbour match is an inference, not a fact. A route point 800 m from
the nearest named road has not been shown to be on that road, so every match
carries its distance and anything beyond `MAX_MATCH_KM` is returned as
**unnamed** rather than attributed to whatever happened to be closest. A map
that confidently labels the wrong road is worse than one that admits it does not
know: the first kind of error is the one a driver acts on.
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

logger = logging.getLogger("coldproof.road_names")

INDEX_VERSION = 1
# Grid cell size in degrees. At South African latitudes 0.05 deg is roughly
# 5.5 km north-south and 4.4-5.1 km east-west: small enough that a cell holds a
# few hundred segments in dense areas, large enough that a single cell almost
# always contains a candidate on a routed road.
CELL_DEGREES = 0.05
# Beyond this, a match is not a match. A route vertex this far from any named
# road is either on an unnamed road or off the indexed network, and attributing
# it to the nearest name would be a confident guess presented as a finding.
MAX_MATCH_KM = 1.2
# Road classes worth naming. Service roads and tracks have names that add noise
# to a long-distance route description rather than information.
NAMEABLE_FCLASSES = frozenset({
    "motorway", "motorway_link", "trunk", "trunk_link",
    "primary", "primary_link", "secondary", "secondary_link",
    "tertiary", "tertiary_link", "unclassified", "residential",
})

EARTH_RADIUS_KM = 6371.0088


def _haversine_km(lon1, lat1, lon2, lat2):
    """Vectorised great-circle distance. Accepts scalars or arrays."""
    lon1, lat1, lon2, lat2 = (np.radians(np.asarray(v, dtype=np.float64))
                              for v in (lon1, lat1, lon2, lat2))
    dlon = lon2 - lon1
    dlat = lat2 - lat1
    a = (np.sin(dlat / 2.0) ** 2
         + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2.0) ** 2)
    return 2.0 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


@dataclass
class RoadNameMatch:
    """One route point, and the road it is nearest to."""

    name: str | None
    ref: str | None
    fclass: str | None
    distance_km: float | None

    @property
    def label(self) -> str:
        """What to show a driver. The reference number if there is one, because
        "N2" is what the sign says and "National Route 2" is not."""
        if self.ref and self.name and self.ref not in self.name:
            return "%s (%s)" % (self.ref, self.name)
        return self.ref or self.name or "unnamed road"

    def as_dict(self) -> dict:
        return {"name": self.name, "ref": self.ref, "fclass": self.fclass,
                "distance_km": self.distance_km, "label": self.label}


UNMATCHED = RoadNameMatch(name=None, ref=None, fclass=None, distance_km=None)


class RoadNameIndex:
    """Nearest-named-road lookup over a grid of segment midpoints."""

    def __init__(self, lons: np.ndarray, lats: np.ndarray,
                 name_ids: np.ndarray, names: Sequence[str],
                 refs: Sequence[str], fclasses: Sequence[str],
                 meta: dict | None = None) -> None:
        self.lons = np.asarray(lons, dtype=np.float32)
        self.lats = np.asarray(lats, dtype=np.float32)
        self.name_ids = np.asarray(name_ids, dtype=np.int32)
        self.names = list(names)
        self.refs = list(refs)
        self.fclasses = list(fclasses)
        self.meta = meta or {}
        self._cells: dict[tuple[int, int], np.ndarray] = {}
        self._build_grid()

    # -- construction --------------------------------------------------
    def _build_grid(self) -> None:
        if self.lons.size == 0:
            return
        keys_x = np.floor(self.lons / CELL_DEGREES).astype(np.int32)
        keys_y = np.floor(self.lats / CELL_DEGREES).astype(np.int32)
        # Sort once, then slice: builds the whole bucket map in one pass rather
        # than appending to a million Python lists.
        order = np.lexsort((keys_y, keys_x))
        sx, sy = keys_x[order], keys_y[order]
        boundaries = np.flatnonzero(
            np.concatenate(([True], (sx[1:] != sx[:-1]) | (sy[1:] != sy[:-1]))))
        edges = np.concatenate((boundaries, [sx.size]))
        for start, stop in zip(edges[:-1], edges[1:]):
            self._cells[(int(sx[start]), int(sy[start]))] = order[start:stop]

    @property
    def size(self) -> int:
        return int(self.lons.size)

    # -- lookup --------------------------------------------------------
    def nearest(self, lon: float, lat: float,
                max_km: float = MAX_MATCH_KM) -> RoadNameMatch:
        if self.size == 0:
            return UNMATCHED
        cx = int(math.floor(lon / CELL_DEGREES))
        cy = int(math.floor(lat / CELL_DEGREES))

        # Widen the ring until something is found or the ring is already larger
        # than the distance we would accept. Two rings is normally enough.
        for ring in range(0, 4):
            candidates = []
            for dx in range(-ring, ring + 1):
                for dy in range(-ring, ring + 1):
                    if ring and max(abs(dx), abs(dy)) != ring:
                        continue                       # only the new perimeter
                    bucket = self._cells.get((cx + dx, cy + dy))
                    if bucket is not None:
                        candidates.append(bucket)
            if not candidates:
                continue
            idx = np.concatenate(candidates) if len(candidates) > 1 else candidates[0]
            distances = _haversine_km(lon, lat, self.lons[idx], self.lats[idx])
            best = int(np.argmin(distances))
            distance = float(distances[best])
            if distance <= max_km:
                position = int(idx[best])
                name_id = int(self.name_ids[position])
                return RoadNameMatch(
                    name=self.names[name_id] or None,
                    ref=self.refs[name_id] or None,
                    fclass=self.fclasses[name_id] or None,
                    distance_km=round(distance, 4))
            # Found something, but too far. A wider ring cannot bring it closer
            # than the ring we already searched, so stop rather than spiral.
            if ring >= 1:
                break
        return UNMATCHED

    def annotate(self, coordinates: Sequence[Sequence[float]],
                 max_km: float = MAX_MATCH_KM) -> list[dict]:
        """A match for every point on a polyline."""
        return [self.nearest(float(point[0]), float(point[1]),
                             max_km).as_dict()
                for point in coordinates]

    def itinerary(self, coordinates: Sequence[Sequence[float]],
                  max_km: float = MAX_MATCH_KM,
                  min_km: float = 1.0) -> list[dict]:
        """The route as an ordered list of roads, with distance on each.

        Consecutive points on the same road collapse into one leg, which is what
        turns 400 per-point matches into "N2 for 210 km, then R22 for 102 km".
        Legs shorter than `min_km` are folded into their neighbour: a 300-metre
        appearance of a side road is a nearest-neighbour artefact at a junction,
        not a turn anybody makes.
        """
        matched = self.annotate(coordinates, max_km)
        legs: list[dict] = []
        for i, match in enumerate(matched):
            step_km = 0.0
            if i + 1 < len(coordinates):
                step_km = float(_haversine_km(
                    coordinates[i][0], coordinates[i][1],
                    coordinates[i + 1][0], coordinates[i + 1][1]))
            label = match["label"]
            if legs and legs[-1]["label"] == label:
                legs[-1]["distance_km"] += step_km
                legs[-1]["points"] += 1
            else:
                legs.append({"label": label, "name": match["name"],
                             "ref": match["ref"], "fclass": match["fclass"],
                             "distance_km": step_km, "points": 1})

        # Fold the specks. Done after the first pass so a road that appears
        # twice with a speck between it merges into one leg.
        merged: list[dict] = []
        for leg in legs:
            if (merged and leg["distance_km"] < min_km
                    and leg["label"] != merged[-1]["label"]):
                merged[-1]["distance_km"] += leg["distance_km"]
                merged[-1]["points"] += leg["points"]
                continue
            if merged and leg["label"] == merged[-1]["label"]:
                merged[-1]["distance_km"] += leg["distance_km"]
                merged[-1]["points"] += leg["points"]
                continue
            merged.append(leg)
        for leg in merged:
            leg["distance_km"] = round(leg["distance_km"], 2)
        return merged

    # -- persistence ---------------------------------------------------
    def save(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            target,
            lons=self.lons, lats=self.lats, name_ids=self.name_ids,
            names=np.asarray(self.names, dtype=object),
            refs=np.asarray(self.refs, dtype=object),
            fclasses=np.asarray(self.fclasses, dtype=object),
            meta=np.asarray([json.dumps(self.meta)], dtype=object))
        return target

    @classmethod
    def load(cls, path: str | Path) -> "RoadNameIndex | None":
        source = Path(path)
        if not source.exists():
            return None
        try:
            with np.load(source, allow_pickle=True) as payload:
                meta = json.loads(str(payload["meta"][0]))
                index = cls(
                    lons=payload["lons"], lats=payload["lats"],
                    name_ids=payload["name_ids"],
                    names=[str(x) for x in payload["names"]],
                    refs=[str(x) for x in payload["refs"]],
                    fclasses=[str(x) for x in payload["fclasses"]],
                    meta=meta)
        except Exception as exc:
            logger.warning("[ROAD NAMES] Could not read %s (%s). Routes will be "
                           "drawn without road names.", source, exc)
            return None
        logger.info("[ROAD NAMES] Loaded %d segment(s) across %d distinct road "
                    "name(s) from %s.", index.size, len(index.names), source)
        return index


# ---------------------------------------------------------------------------
# Building the index. Needs geopandas; the runtime lookup above does not.
# ---------------------------------------------------------------------------
def build_index(extract_path: str | Path,
                fclasses: Iterable[str] = NAMEABLE_FCLASSES) -> RoadNameIndex:
    """Read the roads extract and produce the index.

    Deliberately reads only the three columns it needs. The extract is hundreds
    of megabytes and the geometry column dominates it; naming does not need the
    full geometry, only a representative point per segment.
    """
    import geopandas as gpd

    source = Path(extract_path)
    if not source.exists():
        raise FileNotFoundError(
            "No road extract at %s. Build it first:\n"
            "  uv run coldproof-build --roads" % source)

    columns = ["name", "ref", "fclass", "geometry"]
    logger.info("[ROAD NAMES] Reading %s …", source)
    roads = gpd.read_file(source, columns=columns)

    wanted = set(fclasses)
    if "fclass" in roads.columns:
        roads = roads[roads["fclass"].isin(wanted)]
    # A segment with neither a name nor a reference cannot be named, and keeping
    # it would only let it win a nearest-neighbour contest against a road that
    # can be.
    has_name = roads["name"].notna() if "name" in roads.columns else False
    has_ref = roads["ref"].notna() if "ref" in roads.columns else False
    roads = roads[has_name | has_ref]
    logger.info("[ROAD NAMES] %d named segment(s) after filtering.", len(roads))

    # Interning: one entry per distinct (name, ref, fclass) triple, and an int32
    # per segment. Road names repeat heavily — a national route is thousands of
    # segments — so this is where the size saving comes from.
    keys: dict[tuple[str, str, str], int] = {}
    names: list[str] = []
    refs: list[str] = []
    classes: list[str] = []
    name_ids = np.empty(len(roads), dtype=np.int32)
    lons = np.empty(len(roads), dtype=np.float32)
    lats = np.empty(len(roads), dtype=np.float32)

    # `representative_point` is guaranteed to lie ON the geometry, unlike a
    # centroid, which for a curved or L-shaped road can sit off it entirely —
    # and an index point that is not on its own road is exactly the kind of
    # error that produces a confidently wrong label.
    points = roads.geometry.representative_point()

    for position, (row, point) in enumerate(zip(roads.itertuples(index=False),
                                                points)):
        name = (getattr(row, "name", None) or "")
        ref = (getattr(row, "ref", None) or "")
        fclass = (getattr(row, "fclass", None) or "")
        name = "" if name != name else name          # NaN guard
        ref = "" if ref != ref else ref
        fclass = "" if fclass != fclass else fclass
        key = (str(name), str(ref), str(fclass))
        index = keys.get(key)
        if index is None:
            index = len(names)
            keys[key] = index
            names.append(key[0])
            refs.append(key[1])
            classes.append(key[2])
        name_ids[position] = index
        lons[position] = point.x
        lats[position] = point.y

    meta = {
        "version": INDEX_VERSION,
        "extract": str(source),
        "segments": int(len(roads)),
        "distinct_roads": len(names),
        "fclasses": sorted(wanted),
        "cell_degrees": CELL_DEGREES,
        "max_match_km": MAX_MATCH_KM,
    }
    logger.info("[ROAD NAMES] %d segment(s), %d distinct road name(s).",
                meta["segments"], meta["distinct_roads"])
    return RoadNameIndex(lons, lats, name_ids, names, refs, classes, meta)


_INDEX: RoadNameIndex | None = None
_INDEX_TRIED = False


def index(path: str | Path | None = None) -> RoadNameIndex | None:
    """The process-wide index, loaded once. None when it has not been built.

    Absence is a normal state, not an error: the system routes perfectly well
    without road names and says so on the map, rather than refusing to draw a
    route because a cosmetic layer is missing.
    """
    global _INDEX, _INDEX_TRIED
    if _INDEX is None and not _INDEX_TRIED:
        _INDEX_TRIED = True
        _INDEX = RoadNameIndex.load(
            path or "data/08_graph/road_names.npz")
    return _INDEX


def reset_index() -> None:
    global _INDEX, _INDEX_TRIED
    _INDEX, _INDEX_TRIED = None, False
