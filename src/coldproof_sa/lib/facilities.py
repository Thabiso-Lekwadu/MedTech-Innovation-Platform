"""National health-facility registry — every possible drop point in the country.

Replaces the seven hard-coded Northern Cape towns (`network.towns` in
parameters.yml) with the real national facility list.

Source: **HDX `hotosm_zaf_health_facilities`** — the Humanitarian OpenStreetMap
Team's South Africa health facilities export. Public, free, no API key for read
access. It carries every clinic, hospital and pharmacy tagged in OpenStreetMap
nationally, with coordinates.

Refresh cadence: **monthly, as a scheduled pipeline node — not per request.** The
dataset updates through OSM contributions, not in real time, so fetching it live
would add latency and a network dependency to every routing call for data that
changes on a scale of weeks.

Three-tier resolution, because the dataset is good but not complete:

  1. **HDX registry** — the bulk of facilities.
  2. **Nominatim geocoding** (via geopy, or a direct call) — for depot addresses,
     newly built clinics, and typed place names the export has not caught up with.
     Rate-limited to 1 req/s per Nominatim's usage policy; results are cached.
  3. **Bundled seed set** — a small list of real, verifiable provincial depots and
     major hospitals so the system is demonstrable with no network at all.

A note on data quality, in the spirit of the original DATA_DICTIONARY: OSM health
tagging in South Africa is uneven. Urban facilities are well covered; rural
clinics — exactly the ones this system exists for — are the most likely to be
missing or to carry only a node with no name. Facilities resolved by each tier are
tagged with `source`, so a coverage gap is visible rather than silent.
"""
from __future__ import annotations

import json
import logging
import math
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Iterable, Sequence

from .sa_boundary import (
    SA_PROVINCES,
    boundary_info,
    filter_points_in_south_africa,
    point_in_south_africa,
)

logger = logging.getLogger("coldproof_sa.lib.facilities")

HDX_DATASET_NAME = "hotosm_zaf_health_facilities"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_USER_AGENT = "ColdProofSA/0.1 (vaccine cold-chain research prototype)"
NOMINATIM_MIN_INTERVAL_S = 1.0

FACILITY_KINDS = ("depot", "hospital", "clinic", "pharmacy", "health_post", "unknown")


# ---------------------------------------------------------------------------
@dataclass
class Facility:
    facility_id: str
    name: str
    lon: float
    lat: float
    kind: str = "clinic"
    province: str | None = None
    source: str = "unknown"       # hdx | nominatim | seed | manual
    osm_id: str | None = None
    tags: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)

    @property
    def coords(self) -> tuple[float, float]:
        return (self.lon, self.lat)


# ---------------------------------------------------------------------------
# Tier 3: bundled seed set — real, verifiable, works offline
# ---------------------------------------------------------------------------
# Provincial pharmaceutical depots and major referral hospitals. Coordinates are
# approximate to the facility campus and should be refined against the HDX export
# on first national build. These exist so the system is never dead without a
# network, and so the demo has recognisable origins and destinations.
SEED_FACILITIES: list[Facility] = [
    # --- Provincial pharmaceutical depots (dispatch origins) ---
    Facility("DEP-GP-01", "Gauteng Provincial Medical Supply Depot (Auckland Park)",
             27.9985, -26.1836, "depot", "Gauteng", "seed"),
    Facility("DEP-KZN-01", "KwaZulu-Natal Provincial Pharmaceutical Supply Depot (Mkondeni)",
             30.4130, -29.6580, "depot", "KwaZulu-Natal", "seed"),
    Facility("DEP-WC-01", "Western Cape Medical Depot (Cape Medical Depot, Milnerton)",
             18.5140, -33.8690, "depot", "Western Cape", "seed"),
    Facility("DEP-EC-01", "Eastern Cape Provincial Depot (Mthatha)",
             28.7894, -31.5889, "depot", "Eastern Cape", "seed"),
    Facility("DEP-LP-01", "Limpopo Provincial Depot (Polokwane)",
             29.4689, -23.9045, "depot", "Limpopo", "seed"),
    Facility("DEP-MP-01", "Mpumalanga Provincial Depot (Mbombela)",
             30.9694, -25.4753, "depot", "Mpumalanga", "seed"),
    Facility("DEP-NC-01", "Northern Cape Provincial Depot (Kimberley)",
             24.7623, -28.7420, "depot", "Northern Cape", "seed"),
    Facility("DEP-FS-01", "Free State Provincial Depot (Bloemfontein)",
             26.1596, -29.0852, "depot", "Free State", "seed"),
    Facility("DEP-NW-01", "North West Provincial Depot (Mahikeng)",
             25.6403, -25.8560, "depot", "North West", "seed"),

    # --- Major referral hospitals ---
    Facility("HOSP-GP-01", "Chris Hani Baragwanath Academic Hospital",
             27.9386, -26.2610, "hospital", "Gauteng", "seed"),
    Facility("HOSP-GP-02", "Charlotte Maxeke Johannesburg Academic Hospital",
             28.0450, -26.1780, "hospital", "Gauteng", "seed"),
    Facility("HOSP-GP-03", "Dr George Mukhari Academic Hospital (Ga-Rankuwa)",
             28.0010, -25.6150, "hospital", "Gauteng", "seed"),
    Facility("HOSP-WC-01", "Groote Schuur Hospital", 18.4650, -33.9410, "hospital",
             "Western Cape", "seed"),
    Facility("HOSP-WC-02", "Tygerberg Hospital", 18.6080, -33.9160, "hospital",
             "Western Cape", "seed"),
    Facility("HOSP-KZN-01", "Inkosi Albert Luthuli Central Hospital",
             30.9550, -29.8360, "hospital", "KwaZulu-Natal", "seed"),
    Facility("HOSP-KZN-02", "Greys Hospital (Pietermaritzburg)",
             30.3700, -29.5980, "hospital", "KwaZulu-Natal", "seed"),
    Facility("HOSP-EC-01", "Livingstone Tertiary Hospital (Gqeberha)",
             25.5960, -33.9260, "hospital", "Eastern Cape", "seed"),
    Facility("HOSP-EC-02", "Nelson Mandela Academic Hospital (Mthatha)",
             28.7770, -31.5820, "hospital", "Eastern Cape", "seed"),
    Facility("HOSP-FS-01", "Universitas Academic Hospital (Bloemfontein)",
             26.1870, -29.1120, "hospital", "Free State", "seed"),
    Facility("HOSP-LP-01", "Pietersburg Provincial Hospital (Polokwane)",
             29.4530, -23.8990, "hospital", "Limpopo", "seed"),
    Facility("HOSP-MP-01", "Rob Ferreira Hospital (Mbombela)",
             30.9560, -25.4640, "hospital", "Mpumalanga", "seed"),
    Facility("HOSP-NC-01", "Robert Mangaliso Sobukwe Hospital (Kimberley)",
             24.7440, -28.7480, "hospital", "Northern Cape", "seed"),
    Facility("HOSP-NW-01", "Job Shimankana Tabane Hospital (Rustenburg)",
             27.2410, -25.6700, "hospital", "North West", "seed"),

    # --- Rural / remote clinics: the hard last mile this system exists for ---
    Facility("CLIN-KZN-01", "Jozini Clinic (uMkhanyakude)", 32.0560, -27.4300,
             "clinic", "KwaZulu-Natal", "seed"),
    Facility("CLIN-KZN-02", "Manguzi Hospital Clinic (uMhlabuyalingana)",
             32.7470, -26.9880, "clinic", "KwaZulu-Natal", "seed"),
    Facility("CLIN-LP-01", "Giyani Health Centre", 30.7190, -23.3030, "clinic",
             "Limpopo", "seed"),
    Facility("CLIN-LP-02", "Thohoyandou Health Centre", 30.4850, -22.9490,
             "clinic", "Limpopo", "seed"),
    Facility("CLIN-EC-01", "Lusikisiki Village Clinic", 29.5720, -31.3690,
             "clinic", "Eastern Cape", "seed"),
    Facility("CLIN-EC-02", "Mount Frere Clinic", 28.9870, -30.9040, "clinic",
             "Eastern Cape", "seed"),
    Facility("CLIN-NC-01", "Springbok Clinic (Namakwa)", 17.8853, -29.6643,
             "clinic", "Northern Cape", "seed"),
    Facility("CLIN-NC-02", "Upington Clinic (ZF Mgcawu)", 21.2561, -28.4478,
             "clinic", "Northern Cape", "seed"),
    Facility("CLIN-WC-01", "Beaufort West Clinic (Central Karoo)",
             22.5830, -32.3570, "clinic", "Western Cape", "seed"),
    Facility("CLIN-MP-01", "Bushbuckridge Clinic (Ehlanzeni)", 31.0510, -24.8340,
             "clinic", "Mpumalanga", "seed"),
    Facility("CLIN-NW-01", "Vryburg Clinic (Naledi)", 24.7280, -26.9560,
             "clinic", "North West", "seed"),
    Facility("CLIN-FS-01", "Qwaqwa Clinic (Phuthaditjhaba)", 28.8150, -28.5240,
             "clinic", "Free State", "seed"),
]


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
class FacilityRegistry:
    """Every drop point in the country, with provenance on each entry."""

    def __init__(self, facilities: Sequence[Facility] | None = None) -> None:
        self._by_id: dict[str, Facility] = {}
        for f in facilities if facilities is not None else SEED_FACILITIES:
            self.add(f)
        self._geocode_cache: dict[str, Facility | None] = {}
        self._last_geocode_at = 0.0

    # --- population ---------------------------------------------------
    def add(self, facility: Facility) -> None:
        self._by_id[facility.facility_id] = facility

    def __len__(self) -> int:
        return len(self._by_id)

    def __iter__(self):
        return iter(self._by_id.values())

    @property
    def facilities(self) -> list[Facility]:
        return list(self._by_id.values())

    def get(self, facility_id: str) -> Facility | None:
        return self._by_id.get(facility_id)

    def source_counts(self) -> dict[str, int]:
        """How many facilities came from each tier — makes coverage gaps visible."""
        counts: dict[str, int] = {}
        for f in self:
            counts[f.source] = counts.get(f.source, 0) + 1
        return counts

    # --- tier 1: HDX --------------------------------------------------
    @classmethod
    def from_hdx_export(cls, path: str | Path, include_seed: bool = True) -> "FacilityRegistry":
        """Load facilities from a downloaded HDX export.

        Accepts GeoJSON, or CSV/Parquet with lon/lat columns. Points only —
        polygon-tagged facilities are reduced to their centroid.
        `uv run coldproof-build --facilities` performs the download.
        """
        path = Path(path)
        registry = cls(SEED_FACILITIES if include_seed else [])
        if not path.exists():
            logger.warning("[FACILITIES] HDX export not found at %s — seed set only "
                           "(%d facilities). Run "
                           "`uv run coldproof-build --facilities`.",
                           path, len(registry))
            return registry

        rows = _read_facility_rows(path)

        # Bulk containment against the real OSM boundary (~111 m). Vectorised,
        # because a national export is tens of thousands of rows against a
        # 4,746-vertex polygon and doing that one ray-cast at a time is the
        # difference between two seconds and two minutes.
        info = boundary_info()
        logger.info("[FACILITIES] Filtering against the OSM national boundary "
                    "(%d vertices, ~%sm tolerance, %d enclave hole(s)).",
                    info["vertices"], info["tolerance_m"] or "?", info["holes"])

        located = [(i, row) for i, row in enumerate(rows)
                   if row.get("lon") is not None and row.get("lat") is not None]
        inside_flags = filter_points_in_south_africa(
            [(float(row["lon"]), float(row["lat"])) for _i, row in located])

        added = skipped_outside = skipped_nameless = 0
        for (_index, row), is_inside in zip(located, inside_flags):
            lon, lat = float(row["lon"]), float(row["lat"])
            if not is_inside:
                skipped_outside += 1
                continue
            name = (row.get("name") or "").strip()
            if not name:
                skipped_nameless += 1
                name = f"Unnamed {row.get('kind', 'facility')} ({lat:.4f}, {lon:.4f})"
            osm_id = str(row.get("osm_id") or "")
            registry.add(Facility(
                facility_id=f"HDX-{osm_id or added}",
                name=name, lon=float(lon), lat=float(lat),
                kind=_normalise_kind(row.get("kind")),
                province=None, source="hdx", osm_id=osm_id or None,
                tags=row.get("tags") or {},
            ))
            added += 1

        logger.info("[FACILITIES] HDX: %d loaded, %d outside SA dropped, %d unnamed "
                    "(kept with a generated label). Registry now %d.",
                    added, skipped_outside, skipped_nameless, len(registry))
        return registry

    # --- tier 2: Nominatim -------------------------------------------
    def geocode(self, query: str, session=None) -> Facility | None:
        """Resolve a place name or address Nominatim-side. Cached, rate-limited.

        Used for depot addresses and new clinics the HDX export has not caught up
        with. Returns None rather than raising — a geocoding miss must never take
        down routing.
        """
        key = query.strip().lower()
        if key in self._geocode_cache:
            return self._geocode_cache[key]

        result: Facility | None = None
        try:
            import requests

            elapsed = time.monotonic() - self._last_geocode_at
            if elapsed < NOMINATIM_MIN_INTERVAL_S:
                time.sleep(NOMINATIM_MIN_INTERVAL_S - elapsed)

            getter = session.get if session is not None else requests.get
            resp = getter(
                NOMINATIM_URL,
                params={"q": query, "format": "json", "limit": 1,
                        "countrycodes": "za", "addressdetails": 1},
                headers={"User-Agent": NOMINATIM_USER_AGENT},
                timeout=8.0,
            )
            self._last_geocode_at = time.monotonic()
            resp.raise_for_status()
            payload = resp.json()
            if payload:
                hit = payload[0]
                lon, lat = float(hit["lon"]), float(hit["lat"])
                if point_in_south_africa(lon, lat):
                    result = Facility(
                        facility_id=f"GEO-{abs(hash(key)) % 10**8:08d}",
                        name=hit.get("display_name", query)[:120],
                        lon=lon, lat=lat,
                        kind=_normalise_kind(hit.get("type")),
                        province=(hit.get("address") or {}).get("state"),
                        source="nominatim",
                    )
                else:
                    logger.info("[FACILITIES] Geocoded '%s' outside South Africa — rejected.", query)
        except Exception as exc:
            logger.warning("[FACILITIES] Geocoding '%s' failed (%s) — continuing without it.",
                           query, exc)

        self._geocode_cache[key] = result
        if result is not None:
            self.add(result)
        return result

    # --- lookup -------------------------------------------------------
    def search(self, text: str, limit: int = 20) -> list[Facility]:
        """Case-insensitive substring search over facility names."""
        needle = text.strip().lower()
        if not needle:
            return []
        hits = [f for f in self if needle in f.name.lower()]
        hits.sort(key=lambda f: (len(f.name), f.name))
        return hits[:limit]

    def resolve(self, text: str) -> Facility | None:
        """Best-effort: exact id, then name search, then geocoding."""
        if text in self._by_id:
            return self._by_id[text]
        hits = self.search(text, limit=1)
        if hits:
            return hits[0]
        return self.geocode(text)

    def nearest(self, lon: float, lat: float, kind: str | None = None,
                limit: int = 5) -> list[tuple[Facility, float]]:
        """Nearest facilities by great-circle distance, with the distance in km.

        Straight-line, not road distance — this is a candidate shortlist for the
        router, not a routing answer. `routing.route_between` gives road distance.
        """
        pool: Iterable[Facility] = self
        if kind:
            pool = (f for f in self if f.kind == kind)
        scored = [(f, haversine_km(lon, lat, f.lon, f.lat)) for f in pool]
        scored.sort(key=lambda t: t[1])
        return scored[:limit]

    def by_province(self, province: str) -> list[Facility]:
        """Facilities in a named province.

        Uses the `province` field where the source supplied one. HDX rows arrive
        without it, so they are assigned by nearest-centroid — an approximation,
        flagged as such. For an exact answer, spatial-join the facility list
        against Nominatim's administrative-boundary polygons with GeoPandas; see
        `assign_provinces_exact`.
        """
        target = province.strip().lower()
        out = []
        for f in self:
            prov = f.province or nearest_province(f.lon, f.lat)
            if prov.strip().lower() == target:
                out.append(f)
        return out

    def to_geojson(self) -> dict:
        return {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature",
                 "geometry": {"type": "Point", "coordinates": [f.lon, f.lat]},
                 "properties": {k: v for k, v in f.as_dict().items()
                                if k not in ("lon", "lat")}}
                for f in self
            ],
        }

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps([f.as_dict() for f in self], indent=1), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: str | Path) -> "FacilityRegistry":
        """Load a saved registry.

        Tolerant of extra columns by design: the Kedro pipeline enriches each
        row with `province_is_exact` and other reporting fields, and a strict
        `Facility(**row)` would reject the very file the pipeline produces.
        """
        path = Path(path)
        if not path.exists():
            return cls()
        rows = json.loads(path.read_text(encoding="utf-8"))
        fields = set(Facility.__dataclass_fields__)
        return cls([Facility(**{k: v for k, v in row.items() if k in fields})
                    for row in rows])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def nearest_province(lon: float, lat: float) -> str:
    """Nearest provincial centroid. An approximation — see `by_province`.

    It is wrong near provincial borders, and demonstrably so: Kimberley is in the
    Northern Cape but sits closer to the Free State's centroid. Use it only as a
    fallback for rows whose source supplied no province, and surface the result as
    approximate (`province_of`).
    """
    return min(SA_PROVINCES.items(),
               key=lambda kv: haversine_km(lon, lat, kv[1][0], kv[1][1]))[0]


def province_of(facility: "Facility") -> tuple[str, bool]:
    """Return (province, is_exact). Exact when the source declared it."""
    if facility.province:
        return facility.province, True
    return nearest_province(facility.lon, facility.lat), False


def _normalise_kind(raw) -> str:
    text = str(raw or "").strip().lower()
    if not text:
        return "unknown"
    if "depot" in text or "warehouse" in text:
        return "depot"
    if "hospital" in text:
        return "hospital"
    if "pharmac" in text or "chemist" in text:
        return "pharmacy"
    if "clinic" in text or "doctor" in text or "health_centre" in text:
        return "clinic"
    if "health_post" in text or "dispensary" in text:
        return "health_post"
    return "unknown"


# Magic bytes. HDX declares the HOTOSM health-facilities resource's format as
# "geojson" while actually serving a ZIP archive, and the download lands with a
# name like `..._points_geojson.zip.geojson`. Trusting the extension therefore
# fails with a UnicodeDecodeError on the zip's first non-UTF-8 byte. Sniff the
# content instead: the file's first four bytes never lie about this.
_ZIP_MAGIC = b"PK\x03\x04"
_GZIP_MAGIC = b"\x1f\x8b"


def _sniff(path: Path) -> str:
    """Return 'zip', 'gzip' or 'text' from the file's leading bytes."""
    try:
        with path.open("rb") as fh:
            head = fh.read(4)
    except OSError:
        return "text"
    if head.startswith(_ZIP_MAGIC):
        return "zip"
    if head.startswith(_GZIP_MAGIC):
        return "gzip"
    return "text"


# Preference order when an archive holds several candidate members.
_MEMBER_PRIORITY = (".geojson", ".json", ".shp", ".csv", ".parquet", ".gpkg")


def _best_member(names: list[str]) -> str | None:
    """Pick the most useful file from an archive listing."""
    usable = [n for n in names
              if not n.startswith("__MACOSX/")
              and Path(n).suffix.lower() in _MEMBER_PRIORITY]
    if not usable:
        return None
    # Prefer points over polygons: a facility is a point, and a polygon export
    # needs a centroid we would only be approximating anyway.
    usable.sort(key=lambda n: (
        _MEMBER_PRIORITY.index(Path(n).suffix.lower()),
        0 if "point" in n.lower() else 1,
        len(n),
    ))
    return usable[0]


def _read_zip(path: Path) -> list[dict]:
    """Extract an archive next to itself and read the best member inside."""
    import zipfile

    target = path.parent / (path.name.split(".")[0] + "_extracted")
    target.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            member = _best_member(names)
            if member is None:
                logger.error("[FACILITIES] %s holds no readable member (%s)",
                             path.name, names[:8])
                return []
            suffix = Path(member).suffix.lower()
            if suffix == ".shp":
                # A shapefile needs its whole sidecar set, not just the .shp.
                stem = member[: -len(".shp")]
                for name in names:
                    if name.startswith(stem):
                        zf.extract(name, target)
            else:
                zf.extract(member, target)
            extracted = target / member
        logger.info("[FACILITIES] %s is a ZIP archive (HDX labels it '%s'); "
                    "reading %s from inside it.", path.name,
                    path.suffix.lstrip("."), member)
        return _read_facility_rows(extracted)
    except zipfile.BadZipFile as exc:
        logger.error("[FACILITIES] %s looks like a ZIP but could not be opened (%s)",
                     path, exc)
        return []


def _read_gzip(path: Path) -> list[dict]:
    import gzip
    import shutil

    extracted = path.parent / (path.stem + ".geojson")
    with gzip.open(path, "rb") as src, extracted.open("wb") as dst:
        shutil.copyfileobj(src, dst)
    logger.info("[FACILITIES] %s is gzip-compressed; reading the decompressed file.",
                path.name)
    return _read_facility_rows(extracted)


def _read_shapefile(path: Path) -> list[dict]:
    """Read a shapefile via geopandas, reprojecting to WGS84 if needed."""
    try:
        import geopandas as gpd
    except ImportError:
        logger.error("[FACILITIES] %s is a shapefile but geopandas is not installed. "
                     "Install it, or use the GeoJSON resource instead.", path.name)
        return []

    gdf = gpd.read_file(path)
    if gdf.crs is not None and gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs(4326)

    rows: list[dict] = []
    cols = {c.lower(): c for c in gdf.columns}
    name_col = next((cols[c] for c in ("name", "name_en", "facility_name") if c in cols), None)
    kind_col = next((cols[c] for c in ("amenity", "healthcare", "type") if c in cols), None)
    osm_col = next((cols[c] for c in ("osm_id", "osmid", "id") if c in cols), None)

    for rec in gdf.itertuples():
        geom = getattr(rec, "geometry", None)
        if geom is None or geom.is_empty:
            continue
        pt = geom if geom.geom_type == "Point" else geom.centroid
        rows.append({
            "lon": float(pt.x), "lat": float(pt.y),
            "name": getattr(rec, name_col, None) if name_col else None,
            "kind": getattr(rec, kind_col, None) if kind_col else None,
            "osm_id": getattr(rec, osm_col, None) if osm_col else None,
            "tags": {},
        })
    return rows


def _read_facility_rows(path: Path) -> list[dict]:
    """Read an HDX export into plain dicts.

    Handles GeoJSON, CSV, Parquet, shapefiles, and archives containing any of
    them. Content is sniffed from magic bytes first, because HDX resource
    formats are declarative metadata and do not always match the payload.
    """
    rows: list[dict] = []

    container = _sniff(path)
    if container == "zip":
        return _read_zip(path)
    if container == "gzip":
        return _read_gzip(path)

    suffix = path.suffix.lower()
    if suffix == ".shp":
        return _read_shapefile(path)

    if suffix in (".geojson", ".json") or suffix not in (".csv", ".parquet", ".gpkg"):
        try:
            gj = json.loads(path.read_text(encoding="utf-8", errors="strict"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.error("[FACILITIES] %s is not readable as JSON (%s). "
                         "If this came from HDX, the resource's declared format "
                         "may not match its payload.", path.name, exc)
            return rows
        if not isinstance(gj, dict) or "features" not in gj:
            logger.error("[FACILITIES] %s parsed as JSON but is not a "
                         "FeatureCollection.", path.name)
            return rows
        for feat in gj.get("features", []):
            geom = feat.get("geometry") or {}
            props = feat.get("properties") or {}
            lon = lat = None
            if geom.get("type") == "Point":
                lon, lat = geom.get("coordinates", [None, None])[:2]
            elif geom.get("type") in ("Polygon", "MultiPolygon"):
                lon, lat = _centroid(geom)
            if lon is None:
                continue
            rows.append({
                "lon": float(lon), "lat": float(lat),
                "name": props.get("name") or props.get("name:en"),
                "kind": props.get("amenity") or props.get("healthcare") or props.get("building"),
                "osm_id": props.get("osm_id") or props.get("id"),
                "tags": props,
            })
        return rows

    # CSV / Parquet / GPKG
    try:
        import pandas as pd

        if suffix == ".parquet":
            df = pd.read_parquet(path)
        elif suffix == ".gpkg":
            import geopandas as gpd

            df = gpd.read_file(path).to_crs(4326)
            df["lon"] = df.geometry.x
            df["lat"] = df.geometry.y
        else:
            df = pd.read_csv(path)
    except Exception as exc:
        logger.error("[FACILITIES] Could not read %s (%s)", path, exc)
        return rows

    cols = {c.lower(): c for c in df.columns}
    lon_col = next((cols[c] for c in ("lon", "longitude", "x", "long") if c in cols), None)
    lat_col = next((cols[c] for c in ("lat", "latitude", "y") if c in cols), None)
    if not lon_col or not lat_col:
        logger.error("[FACILITIES] %s has no lon/lat columns (found: %s)", path, list(df.columns))
        return rows

    name_col = next((cols[c] for c in ("name", "facility_name", "name:en") if c in cols), None)
    kind_col = next((cols[c] for c in ("amenity", "healthcare", "kind", "type") if c in cols), None)
    osm_col = next((cols[c] for c in ("osm_id", "id", "osmid") if c in cols), None)

    for rec in df.to_dict("records"):
        rows.append({
            "lon": rec.get(lon_col), "lat": rec.get(lat_col),
            "name": rec.get(name_col) if name_col else None,
            "kind": rec.get(kind_col) if kind_col else None,
            "osm_id": rec.get(osm_col) if osm_col else None,
            "tags": {},
        })
    return rows


def _centroid(geom: dict) -> tuple[float | None, float | None]:
    """Crude centroid of a polygon ring — adequate for a facility footprint."""
    coords = geom.get("coordinates") or []
    ring = coords[0] if geom.get("type") == "Polygon" else (coords[0][0] if coords else [])
    pts = [(float(p[0]), float(p[1])) for p in ring if len(p) >= 2]
    if not pts:
        return None, None
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def assign_provinces_exact(registry: FacilityRegistry, boundaries_path: str | Path) -> int:
    """Assign provinces by spatial join against admin-boundary polygons.

    Exact, unlike `nearest_province`. Needs GeoPandas and a provincial boundary
    GeoJSON (Nominatim admin level 4, or the HDX SA admin boundaries dataset).
    Returns the number of facilities assigned; 0 if the dependency or file is
    missing, in which case the nearest-centroid approximation stands.
    """
    try:
        import geopandas as gpd
        from shapely.geometry import Point
    except ImportError:
        logger.info("[FACILITIES] GeoPandas not installed — provinces stay approximate.")
        return 0

    path = Path(boundaries_path)
    if not path.exists():
        logger.info("[FACILITIES] No provincial boundaries at %s — provinces stay approximate.", path)
        return 0

    provinces = gpd.read_file(path)
    name_col = next((c for c in ("name", "NAME", "shapeName", "province") if c in provinces.columns), None)
    if name_col is None:
        logger.warning("[FACILITIES] %s has no recognisable name column.", path)
        return 0

    assigned = 0
    for f in registry:
        pt = Point(f.lon, f.lat)
        match = provinces[provinces.geometry.contains(pt)]
        if len(match):
            f.province = str(match.iloc[0][name_col])
            assigned += 1
    logger.info("[FACILITIES] Exact province assignment for %d/%d facilities.",
                assigned, len(registry))
    return assigned
