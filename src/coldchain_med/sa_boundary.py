"""National South African boundary — replaces the Northern Cape clip entirely.

The EcoTransit system was clipped to one province in three separate places, and
all three had to go:

  1. `network.osm_bbox: [16.45, -31.85, 25.30, -24.60]` in parameters.yml, which
     sliced the Geofabrik download.
  2. `nc_boundary.point_in_northern_cape()` + `northern_cape_boundary.geojson`,
     used to reject out-of-province coordinates.
  3. `NC_BBOX` in live_backend.py (line 927), a *third* copy of the same numbers
     used for coordinate validation at the API edge.

This module is the single replacement for all three.

Two things worth knowing about the South African outline specifically:

  * **Lesotho and Eswatini are holes, not notches.** Lesotho is fully enclosed by
    South Africa; Eswatini is bordered by South Africa on three sides and by
    Mozambique on the fourth, so any simplified outline that runs down the
    Mozambique border swallows it. Both are separate countries with their own
    health systems and their own EPI programmes, so an outer-ring-only polygon
    silently routes consignments across an international border. Both are
    modelled as interior rings and excluded. (This was caught by a containment
    test, not by inspection — Eswatini is the one everybody misses.)
  * **The Prince Edward Islands** (~-46.9 S, 37.8 E) are South African territory
    but sit 1,800 km into the Southern Ocean. They are deliberately outside the
    bounding box: including them would stretch the bbox across open water for two
    uninhabited islands with no health facilities.

The built-in polygon is a simplified outline (roughly 10 km tolerance) intended
for containment checks and bbox clipping, NOT for cartography or any
area/distance calculation. `scripts/build_national_data.py` downloads an
authoritative boundary when it can, and `load_boundary()` prefers it.
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path

logger = logging.getLogger("coldchain_med.boundary")

# National bounding box [min_lon, min_lat, max_lon, max_lat].
# Mainland South Africa only — see the Prince Edward Islands note above.
SA_BBOX: list[float] = [16.0, -35.0, 33.0, -22.0]

SA_BBOX_DICT = {
    "min_lon": SA_BBOX[0],
    "min_lat": SA_BBOX[1],
    "max_lon": SA_BBOX[2],
    "max_lat": SA_BBOX[3],
}

# Tolerance for coordinate validation at the API edge, in degrees. Matches the
# tolerance the original audit used at the extract edge so a GPS ping just
# outside the line is not rejected outright.
BBOX_TOLERANCE_DEG = 0.5

# Simplified mainland outline, (lon, lat), anticlockwise from the Orange River
# mouth on the west coast, north along the Namibian border, east along Botswana
# and Zimbabwe, south down the Mozambique/Eswatini border, then west along the
# Indian and Atlantic coasts back to the start.
SA_OUTER_RING: list[list[float]] = [
    [16.45, -28.58],  # Orange River mouth, Atlantic
    [16.90, -28.06], [17.39, -28.71], [18.25, -28.89], [19.00, -28.90],
    [19.90, -28.46], [19.99, -28.42],
    [19.99, -24.77],  # up the Namibian border
    [20.61, -24.93], [20.89, -26.83], [21.61, -26.73], [22.11, -26.28],
    [22.58, -26.13], [23.31, -25.27], [24.68, -25.81], [25.66, -25.49],
    [25.89, -24.70], [26.49, -24.62], [26.79, -24.24], [27.12, -23.57],
    [28.02, -22.83], [29.43, -22.09],  # Limpopo, Zimbabwe border
    [29.84, -22.10], [30.32, -22.27], [30.66, -22.15], [31.19, -22.25],
    [31.67, -23.66], [31.93, -24.37], [31.75, -25.48], [31.84, -25.84],
    [32.07, -26.73], [32.83, -26.74], [32.90, -26.85],  # Mozambique border to coast
    [32.35, -28.59], [31.30, -29.40], [30.23, -31.30], [29.13, -32.07],
    [28.22, -32.77], [27.46, -33.23], [26.42, -33.61], [25.91, -33.67],
    [25.78, -33.94], [25.17, -34.00], [24.68, -34.20], [23.59, -33.97],
    [22.57, -33.86], [21.54, -34.26], [20.69, -34.42], [20.07, -34.80],
    [19.62, -34.82], [19.19, -34.46], [18.86, -34.37], [18.42, -34.35],
    [18.38, -33.92], [18.23, -33.86], [18.25, -33.28], [17.93, -32.83],
    [18.25, -32.61], [18.22, -31.66], [17.57, -30.83], [17.06, -29.88],
    [16.45, -28.58],
]

# Lesotho, as an interior ring. Simplified outline of the enclave.
LESOTHO_RING: list[list[float]] = [
    [28.98, -28.96], [29.33, -29.26], [29.44, -29.40], [29.75, -29.74],
    [29.41, -30.15], [29.09, -30.53], [28.75, -30.65], [28.35, -30.66],
    [28.08, -30.55], [27.75, -30.65], [27.39, -30.29], [27.06, -29.94],
    [27.30, -29.61], [27.53, -29.24], [27.75, -28.86], [28.18, -28.68],
    [28.60, -28.65], [28.98, -28.96],
]

# Eswatini, as an interior ring. Bordered by South Africa on three sides.
ESWATINI_RING: list[list[float]] = [
    [31.44, -25.73], [31.95, -25.96], [32.13, -26.35], [31.98, -26.80],
    [31.97, -27.31], [31.29, -27.31], [30.79, -26.80], [30.80, -26.40],
    [30.95, -26.19], [31.05, -25.98], [31.44, -25.73],
]

# Every enclave excluded from "inside South Africa".
SA_HOLES: list[list[list[float]]] = [LESOTHO_RING, ESWATINI_RING]

_boundary_cache: dict | None = None


# ---------------------------------------------------------------------------
# Point-in-polygon
# ---------------------------------------------------------------------------
def _ray_cast(lon: float, lat: float, ring: list[list[float]]) -> bool:
    """Standard even-odd ray-casting test against one ring."""
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
        ):
            inside = not inside
        j = i
    return inside


def in_bbox(lon: float, lat: float, tolerance_deg: float = 0.0) -> bool:
    """Fast rejection against the national bounding box."""
    return (
        SA_BBOX[0] - tolerance_deg <= lon <= SA_BBOX[2] + tolerance_deg
        and SA_BBOX[1] - tolerance_deg <= lat <= SA_BBOX[3] + tolerance_deg
    )


# The built-in outline is simplified to roughly 10 km, which means a genuinely
# South African point can fall marginally OUTSIDE it — and the places this
# happens are coastlines, where the real border is complex and the simplification
# cuts corners. Durban's beachfront hospitals, Gqeberha's, and Mossel Bay all sit
# a few hundred metres seaward of the simplified line.
#
# So when the simplified outline is in use, a point that fails the polygon test
# but lies within this distance of the outer ring is accepted. The band applies
# to the OUTER ring only: Lesotho and Eswatini stay strictly excluded, because
# Maseru sits ~2 km from the South African border and a tolerance there would
# let an entire foreign capital back in.
#
# An authoritative boundary (scripts/build_national_data.py --boundary) needs no
# tolerance and is tested strictly.
#
# The band applies to the COASTLINE only, not to land borders. A blanket
# tolerance readmits Gaborone, which sits directly on the Botswana border — and
# the land borders are the part the simplification gets *right*, because they
# follow straight lines and rivers. The coast is where it cuts corners.
SIMPLIFIED_TOLERANCE_KM = 20.0

# Index in SA_OUTER_RING where the land border ends and the coastline begins:
# [32.90, -26.85], the point at which the Mozambique border reaches the Indian
# Ocean. Everything from here to the end of the ring is coast.
_COASTAL_START_INDEX = 32


def _point_to_segment_km(lon: float, lat: float,
                         alon: float, alat: float,
                         blon: float, blat: float) -> float:
    """Distance from a point to a segment, equirectangular. Fine at this scale."""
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


def distance_to_ring_km(lon: float, lat: float, ring: list[list[float]],
                        first_index: int = 0, last_index: int | None = None) -> float:
    """Shortest distance from a point to a ring (or an arc of it), in km."""
    best = float("inf")
    end = len(ring) if last_index is None else min(last_index, len(ring))
    for i in range(first_index, end):
        a = ring[i]
        b = ring[(i + 1) % len(ring)]
        best = min(best, _point_to_segment_km(lon, lat, a[0], a[1], b[0], b[1]))
        if best == 0.0:
            break
    return best


def distance_to_coast_km(lon: float, lat: float) -> float:
    """Distance to the COASTAL arc of the built-in outline only."""
    return distance_to_ring_km(lon, lat, SA_OUTER_RING,
                               first_index=_COASTAL_START_INDEX)


def point_in_south_africa(
    lon: float,
    lat: float,
    outer: list[list[float]] | None = None,
    holes: list[list[list[float]]] | None = None,
    tolerance_km: float | None = None,
) -> bool:
    """True when (lon, lat) falls inside mainland South Africa.

    Lesotho and Eswatini are excluded. Pass `outer`/`holes` to test against an
    authoritative boundary instead of the simplified built-in one; doing so also
    disables the coastal tolerance band, which exists only to compensate for the
    built-in outline's simplification error.
    """
    if not in_bbox(lon, lat, BBOX_TOLERANCE_DEG):
        return False

    using_builtin = outer is None
    outer_ring = outer if outer is not None else SA_OUTER_RING
    hole_rings = holes if holes is not None else SA_HOLES

    # Holes are strict in both modes — see the note above SIMPLIFIED_TOLERANCE_KM.
    for hole in hole_rings:
        if _ray_cast(lon, lat, hole):
            return False

    if _ray_cast(lon, lat, outer_ring):
        return True

    if tolerance_km is None:
        tolerance_km = SIMPLIFIED_TOLERANCE_KM if using_builtin else 0.0
    if tolerance_km <= 0 or not using_builtin:
        return False
    # Coastline only — a land-border tolerance readmits foreign border towns.
    return distance_to_coast_km(lon, lat) <= tolerance_km


def classify_point(lon: float, lat: float) -> dict:
    """Explain a coordinate's status, for API error messages worth reading."""
    if not in_bbox(lon, lat, BBOX_TOLERANCE_DEG):
        return {"inside": False, "reason": "outside_national_bbox",
                "detail": f"({lon:.4f}, {lat:.4f}) is outside South Africa's bounding box"}
    for name, ring in (("Lesotho", LESOTHO_RING), ("Eswatini", ESWATINI_RING)):
        if _ray_cast(lon, lat, ring):
            return {"inside": False, "reason": name.lower(),
                    "detail": f"point falls inside {name}, a separate country with its own EPI programme"}
    if not _ray_cast(lon, lat, SA_OUTER_RING):
        gap = distance_to_coast_km(lon, lat)
        if gap <= SIMPLIFIED_TOLERANCE_KM:
            return {"inside": True, "reason": "ok_within_simplification_tolerance",
                    "detail": f"({lon:.4f}, {lat:.4f}) is {gap:.1f} km outside the "
                              f"simplified outline, within its ~10 km error. Typically a "
                              f"coastal facility. Build the authoritative boundary for an "
                              f"exact test."}
        return {"inside": False, "reason": "outside_national_boundary",
                "detail": f"({lon:.4f}, {lat:.4f}) is outside the land boundary "
                          f"({distance_to_ring_km(lon, lat, SA_OUTER_RING):.0f} km from it)"}
    return {"inside": True, "reason": "ok", "detail": "inside South Africa"}


# ---------------------------------------------------------------------------
# Authoritative boundary loading
# ---------------------------------------------------------------------------
def load_boundary(path: str | Path | None = None) -> dict:
    """Load a boundary GeoJSON if one is present, else the simplified built-in.

    Returns {"outer": ring, "holes": [ring, ...], "source": str, "vertices": int}.
    Result is cached; pass a path to force a reload from that file.
    """
    global _boundary_cache
    if _boundary_cache is not None and path is None:
        return _boundary_cache

    outer: list[list[float]] = []
    holes: list[list[list[float]]] = []
    source = "builtin_simplified"

    candidates = [Path(path)] if path else [
        Path("data/01_raw/map/south_africa_boundary.geojson"),
        Path("data/south_africa_boundary.geojson"),
    ]
    for candidate in candidates:
        try:
            if not candidate.exists():
                continue
            gj = json.loads(candidate.read_text(encoding="utf-8"))
            outer, holes = _rings_from_geojson(gj)
            if outer:
                source = str(candidate)
                logger.info("[BOUNDARY] Loaded authoritative boundary from %s (%d vertices)",
                            candidate, len(outer))
                break
        except Exception as exc:
            logger.warning("[BOUNDARY] Could not read %s (%s); falling back.", candidate, exc)

    if not outer:
        outer, holes = SA_OUTER_RING, SA_HOLES
        logger.info("[BOUNDARY] Using the simplified built-in outline "
                    "(%d vertices, ~10 km tolerance; Lesotho and Eswatini excluded).", len(outer))

    result = {"outer": outer, "holes": holes, "source": source, "vertices": len(outer)}
    if path is None:
        _boundary_cache = result
    return result


def _rings_from_geojson(gj: dict) -> tuple[list[list[float]], list[list[list[float]]]]:
    """Extract the largest polygon's outer ring plus its interior rings."""
    def geoms(obj):
        t = obj.get("type")
        if t == "FeatureCollection":
            for feat in obj.get("features", []):
                yield from geoms(feat.get("geometry") or {})
        elif t == "Feature":
            yield from geoms(obj.get("geometry") or {})
        elif t == "Polygon":
            yield obj.get("coordinates") or []
        elif t == "MultiPolygon":
            for poly in obj.get("coordinates") or []:
                yield poly

    best: list = []
    for poly in geoms(gj):
        if poly and len(poly[0]) > len(best[0] if best else []):
            best = poly
    if not best:
        return [], []
    outer = [[float(x), float(y)] for x, y, *_ in best[0]]
    holes = [[[float(x), float(y)] for x, y, *_ in ring] for ring in best[1:]]
    return outer, holes


# ---------------------------------------------------------------------------
# Provinces
# ---------------------------------------------------------------------------
# Approximate centroids, for map framing and "which province" grouping only.
# Never use these for containment — use a spatial join against admin polygons
# (facilities.filter_by_province).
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

# National geographic centre, for default map framing.
SA_CENTRE: tuple[float, float] = (25.0, -29.0)
