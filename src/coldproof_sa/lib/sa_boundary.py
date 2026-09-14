"""South African national boundary — the real one, bundled.

Replaces the Northern Cape clip that lived in three separate places in the
predecessor (`network.osm_bbox`, `nc_boundary.point_in_northern_cape`, and a
third copy of the same numbers as `NC_BBOX` in `live_backend.py`).

## Where the boundary comes from

`data/sa_boundary.json`, shipped with the package, is the **OpenStreetMap
relation for South Africa** (fetched via Nominatim), Douglas-Peucker simplified
from 63,021 vertices to 4,746 at a 0.001-degree (~111 m) tolerance.

It was validated against the full-resolution polygon on 20,000 random probes
across the region: **zero disagreements.** So this is not an approximation that
needs a fudge factor — it is the real border, at 111 m, in 97 KB.

That matters, because the previous hand-typed 60-point outline cut roughly 10 km
of coastal corners and silently classified **Addington Hospital on Durban's
beachfront, Gqeberha's beachfront, Mossel Bay and East London as outside South
Africa**. A coastline-only tolerance band patched it. The band is now gone: the
correct fix for a bad polygon is a good polygon.

## What is in and what is out

* **Lesotho** is a true enclave, and is the single interior ring. Excluded.
* **Eswatini** is NOT an enclave — Mozambique borders it to the east — so the
  real outer ring simply goes around it. Excluded correctly, with no special
  case. (A hand-drawn outline running down the Mozambique border swallows it,
  which is why the earlier version needed one.)
* **The Prince Edward Islands** (Marion and Prince Edward, ~1,800 km south-east
  in the Southern Ocean) **are South African sovereign territory and are
  included** as a second polygon. `point_in_south_africa` returns True there.

## Two different bounding boxes, on purpose

`SA_TERRITORY_BBOX` spans everything South Africa governs, islands included, and
is what coordinate validation uses. `SA_ROUTING_BBOX` is mainland only and is
what clips the OSM road download — stretching that across 1,800 km of open ocean
for two uninhabited islands with no roads and no health facilities would be
absurd. A point on the islands is therefore *in South Africa* but *outside the
routable network*, and `classify_point` says exactly that rather than conflating
the two.
"""
from __future__ import annotations

import json
import logging
import math
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger("coldproof_sa.boundary")

_BUNDLED = Path(__file__).resolve().parent / "data" / "sa_boundary.json"

# Mainland only. Clips the OSM road extract. [min_lon, min_lat, max_lon, max_lat]
SA_ROUTING_BBOX: list[float] = [16.0, -35.1, 33.2, -22.0]

# Everything South Africa governs, Prince Edward Islands included. Used for
# coordinate validation, never for clipping road data.
SA_TERRITORY_BBOX: list[float] = [16.0, -47.3, 38.4, -22.0]

# Backwards-compatible alias. Callers clipping road data want the routing box.
SA_BBOX: list[float] = SA_ROUTING_BBOX

SA_BBOX_DICT = {
    "min_lon": SA_ROUTING_BBOX[0], "min_lat": SA_ROUTING_BBOX[1],
    "max_lon": SA_ROUTING_BBOX[2], "max_lat": SA_ROUTING_BBOX[3],
}

# Slack at the API edge, in degrees, so a GPS ping a few hundred metres offshore
# from a coastal clinic is not rejected outright.
BBOX_TOLERANCE_DEG = 0.5

# Index of the Prince Edward Islands polygon within the bundled boundary.
_PEI_BBOX = [37.0, -47.3, 38.4, -46.3]

EARTH_R_KM = 6371.0088


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------
def _ring_bbox(ring: list) -> tuple[float, float, float, float]:
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return (min(xs), min(ys), max(xs), max(ys))


@lru_cache(maxsize=4)
def _load(path: str | None = None) -> dict:
    """Load a boundary and precompute per-ring bounding boxes.

    The bbox prefilter is what makes containment cheap: a point anywhere in the
    country rejects the Lesotho hole and the island polygon in two comparisons
    instead of 1,521 and 69 ray-cast segments.
    """
    source = Path(path) if path else _BUNDLED
    if not source.exists():
        raise FileNotFoundError(
            f"No boundary at {source}. The bundled boundary should ship with the "
            "package at coldproof_sa/lib/data/sa_boundary.json.")

    raw = json.loads(source.read_text(encoding="utf-8"))
    polygons = _extract_polygons(raw)
    if not polygons:
        raise ValueError(f"{source} contains no polygon geometry.")

    prepared = []
    for rings in polygons:
        prepared.append({
            "outer": rings[0],
            "outer_bbox": _ring_bbox(rings[0]),
            "holes": [(hole, _ring_bbox(hole)) for hole in rings[1:]],
        })

    vertices = sum(len(r) for poly in polygons for r in poly)
    meta = {
        "source": str(source),
        "origin": raw.get("source", "unknown") if isinstance(raw, dict) else "geojson",
        "tolerance_m": raw.get("simplified_tolerance_m_approx") if isinstance(raw, dict) else None,
        "polygons": len(prepared),
        "vertices": vertices,
        "holes": sum(len(p["holes"]) for p in prepared),
    }
    logger.info("[BOUNDARY] Loaded %s: %d polygon(s), %d hole(s), %d vertices, ~%sm tolerance.",
                source.name, meta["polygons"], meta["holes"], vertices,
                meta["tolerance_m"] or "?")
    return {"polygons": prepared, "meta": meta}


def _extract_polygons(raw) -> list[list[list]]:
    """Accept the bundled format, or any GeoJSON Feature/Geometry/Collection."""
    if isinstance(raw, dict) and "polygons" in raw:
        return [[[(float(x), float(y)) for x, y in ring] for ring in poly]
                for poly in raw["polygons"]]

    def geometries(obj):
        kind = obj.get("type")
        if kind == "FeatureCollection":
            for feature in obj.get("features", []):
                yield from geometries(feature.get("geometry") or {})
        elif kind == "Feature":
            yield from geometries(obj.get("geometry") or {})
        elif kind == "Polygon":
            yield obj.get("coordinates") or []
        elif kind == "MultiPolygon":
            yield from (obj.get("coordinates") or [])

    out = []
    for poly in geometries(raw if isinstance(raw, dict) else {}):
        rings = [[(float(c[0]), float(c[1])) for c in ring] for ring in poly if ring]
        if rings:
            out.append(rings)
    return out


def boundary_info(path: str | None = None) -> dict:
    """Provenance of the boundary in use — for the system status report."""
    return dict(_load(path)["meta"])


def use_boundary(path: str | Path) -> dict:
    """Switch to a different boundary file (e.g. the full-resolution download)."""
    _load.cache_clear()
    return boundary_info(str(path))


# ---------------------------------------------------------------------------
# Containment
# ---------------------------------------------------------------------------
def _ray_cast(lon: float, lat: float, ring: list) -> bool:
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
        ):
            inside = not inside
        j = i
    return inside


def _in_bbox(lon: float, lat: float, bbox, pad: float = 0.0) -> bool:
    return (bbox[0] - pad <= lon <= bbox[2] + pad
            and bbox[1] - pad <= lat <= bbox[3] + pad)


def in_bbox(lon: float, lat: float, tolerance_deg: float = 0.0) -> bool:
    """Fast rejection against South Africa's full territorial bounding box."""
    return _in_bbox(lon, lat, SA_TERRITORY_BBOX, tolerance_deg)


def in_routing_bbox(lon: float, lat: float, tolerance_deg: float = 0.0) -> bool:
    """Fast rejection against the mainland box the road network covers."""
    return _in_bbox(lon, lat, SA_ROUTING_BBOX, tolerance_deg)


def point_in_south_africa(lon: float, lat: float, path: str | None = None) -> bool:
    """True when (lon, lat) is inside South Africa.

    Uses the real OSM boundary at ~111 m. Lesotho is excluded; Eswatini is
    outside the outer ring and so needs no special case; the Prince Edward
    Islands are included, because they are South Africa.
    """
    if not in_bbox(lon, lat):
        return False
    for poly in _load(path)["polygons"]:
        if not _in_bbox(lon, lat, poly["outer_bbox"]):
            continue
        if not _ray_cast(lon, lat, poly["outer"]):
            continue
        if any(_in_bbox(lon, lat, hb) and _ray_cast(lon, lat, hole)
               for hole, hb in poly["holes"]):
            return False
        return True
    return False


def in_routable_area(lon: float, lat: float, path: str | None = None) -> bool:
    """Inside South Africa AND on the mainland the road graph covers.

    The distinction the Prince Edward Islands force: sovereign territory is not
    the same question as "can a refrigerated van drive there".
    """
    return point_in_south_africa(lon, lat, path) and in_routing_bbox(lon, lat)


def classify_point(lon: float, lat: float, path: str | None = None) -> dict:
    """Explain a coordinate's status, for error messages worth reading."""
    if not in_bbox(lon, lat, BBOX_TOLERANCE_DEG):
        return {"inside": False, "routable": False, "reason": "outside_territory",
                "detail": f"({lon:.4f}, {lat:.4f}) is outside South Africa's "
                          f"territorial bounding box."}

    if point_in_south_africa(lon, lat, path):
        if _in_bbox(lon, lat, _PEI_BBOX):
            return {"inside": True, "routable": False,
                    "reason": "prince_edward_islands",
                    "detail": "Inside South Africa — the Prince Edward Islands are "
                              "sovereign territory — but outside the mainland road "
                              "network, so no route can be computed to it."}
        if not in_routing_bbox(lon, lat):
            return {"inside": True, "routable": False, "reason": "outside_routing_area",
                    "detail": "Inside South Africa but outside the mainland area the "
                              "road graph covers."}
        return {"inside": True, "routable": True, "reason": "ok",
                "detail": "Inside mainland South Africa."}

    for name, bbox in (("Lesotho", (27.0, -30.7, 29.5, -28.5)),
                       ("Eswatini", (30.7, -27.4, 32.2, -25.7))):
        if _in_bbox(lon, lat, bbox):
            return {"inside": False, "routable": False, "reason": name.lower(),
                    "detail": f"({lon:.4f}, {lat:.4f}) falls in {name}, a separate "
                              f"country with its own EPI programme."}

    gap = distance_to_boundary_km(lon, lat, path)
    return {"inside": False, "routable": False, "reason": "outside_national_boundary",
            "detail": f"({lon:.4f}, {lat:.4f}) is outside South Africa "
                      f"({gap:.1f} km from the nearest border)."}


# ---------------------------------------------------------------------------
# Distance
# ---------------------------------------------------------------------------
def _point_to_segment_km(lon, lat, alon, alat, blon, blat) -> float:
    kx = 111.320 * math.cos(math.radians(lat))
    ky = 110.574
    px, py = lon * kx, lat * ky
    ax, ay = alon * kx, alat * ky
    bx, by = blon * kx, blat * ky
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def distance_to_boundary_km(lon: float, lat: float, path: str | None = None) -> float:
    """Shortest distance to any national border, in km."""
    best = float("inf")
    for poly in _load(path)["polygons"]:
        for ring in [poly["outer"], *[h for h, _ in poly["holes"]]]:
            for i in range(len(ring) - 1):
                a, b = ring[i], ring[i + 1]
                best = min(best, _point_to_segment_km(lon, lat, a[0], a[1], b[0], b[1]))
                if best == 0.0:
                    return 0.0
    return best


def filter_points_in_south_africa(points, path: str | None = None):
    """Bulk containment. Vectorised with numpy when available.

    A national facility export is tens of thousands of rows against a
    4,746-vertex boundary; doing that one ray-cast at a time in pure Python is
    the difference between two seconds and two minutes.
    """
    points = list(points)
    try:
        import numpy as np
    except ImportError:
        return [point_in_south_africa(lon, lat, path) for lon, lat in points]

    if not points:
        return []

    pts = np.asarray(points, dtype=float)
    result = np.zeros(len(pts), dtype=bool)

    def ring_mask(ring, candidates):
        arr = np.asarray(ring, dtype=float)
        px = pts[candidates, 0]
        py = pts[candidates, 1]
        crossings = np.zeros(len(px), dtype=np.int64)
        # Chunk over edges so memory stays bounded on a large ring.
        for start in range(0, len(arr) - 1, 512):
            edge = arr[start:start + 513]
            x1, y1 = edge[:-1, 0], edge[:-1, 1]
            x2, y2 = edge[1:, 0], edge[1:, 1]
            straddles = (y1 > py[:, None]) != (y2 > py[:, None])
            dy = np.where((y2 - y1) == 0, 1e-12, y2 - y1)
            x_int = (x2 - x1) * (py[:, None] - y1) / dy + x1
            crossings += (straddles & (px[:, None] < x_int)).sum(axis=1)
        return crossings % 2 == 1

    for poly in _load(path)["polygons"]:
        bx0, by0, bx1, by1 = poly["outer_bbox"]
        candidates = np.where((pts[:, 0] >= bx0) & (pts[:, 0] <= bx1)
                              & (pts[:, 1] >= by0) & (pts[:, 1] <= by1))[0]
        if candidates.size == 0:
            continue
        inside = ring_mask(poly["outer"], candidates)
        for hole, _hb in poly["holes"]:
            still = candidates[inside]
            if still.size:
                inside[inside] &= ~ring_mask(hole, still)
        result[candidates[inside]] = True

    return result.tolist()


# ---------------------------------------------------------------------------
# Provinces
# ---------------------------------------------------------------------------
# Approximate centroids, for map framing and as a LAST-RESORT province guess.
# Never use these for containment — they are wrong near borders (Kimberley is
# Northern Cape but sits nearer the Free State centroid). Use a spatial join
# against admin polygons instead: `facilities.assign_provinces_exact`.
SA_PROVINCES: dict[str, tuple[float, float]] = {
    "Eastern Cape":   (26.80, -32.30),
    "Free State":     (26.80, -28.50),
    "Gauteng":        (28.20, -26.10),
    "KwaZulu-Natal":  (30.60, -28.70),
    "Limpopo":        (29.50, -23.60),
    "Mpumalanga":     (30.30, -25.60),
    "Northern Cape":  (21.50, -29.30),
    "North West":     (25.60, -26.30),
    "Western Cape":   (20.20, -33.30),
}

SA_CENTRE: tuple[float, float] = (25.0, -29.0)
