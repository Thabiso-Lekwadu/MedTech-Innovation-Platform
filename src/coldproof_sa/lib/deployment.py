"""The deployment's reference place: the hospital this installation monitors.

ColdProof SA is installed per hospital (or clinic, or depot). When the System
Administrator sets an installation up, they pick the ONE registered facility
it monitors. From then on the installation shows, and accepts, only that
facility's appliances, stock, twins and simulations, and only consignments
that leave from it or arrive at it. Hospital A's installation never shows
hospital B's stock.

What is NOT limited: the facility registry. Stock can be sent to any facility
in the country, so every facility stays available as a destination, for trip
planning and for weather warnings along a route.

`radius_km` is kept on the record for history (earlier versions used a radius
around the reference place as a "city"); it no longer limits anything.

Pure functions and a frozen dataclass, no I/O. The service (`app/backend.py`)
holds the current place, persists it through the store, and enforces it.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Iterable, Sequence

DEFAULT_RADIUS_KM = 30.0
MIN_RADIUS_KM = 1.0
MAX_RADIUS_KM = 150.0

# The reference place is a clinic or hospital (the brief), or a depot, which
# is where a city's stock usually starts from. Pharmacies and rows of unknown
# kind are in scope when they fall inside the city, but cannot anchor it.
ELIGIBLE_REFERENCE_KINDS: tuple[str, ...] = ("clinic", "hospital", "depot")

EARTH_R_KM = 6371.0088


def haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_R_KM * math.asin(min(1.0, math.sqrt(a)))


class ReferenceError_(ValueError):
    """A reference place that cannot be accepted, with a reason a person can act on."""


@dataclass(frozen=True)
class ReferencePlace:
    facility_id: str
    name: str
    lon: float
    lat: float
    radius_km: float
    city_label: str
    saws_areas: tuple[str, ...] = field(default_factory=tuple)
    version: int = 0
    set_by: str | None = None
    set_at: str | None = None

    def distance_km(self, lon: float, lat: float) -> float:
        return haversine_km(self.lon, self.lat, float(lon), float(lat))

    def contains(self, lon: float | None, lat: float | None) -> bool:
        """Inside the city. Missing or non-finite coordinates are outside."""
        try:
            lon_f, lat_f = float(lon), float(lat)
        except (TypeError, ValueError):
            return False
        if not (math.isfinite(lon_f) and math.isfinite(lat_f)):
            return False
        return self.distance_km(lon_f, lat_f) <= self.radius_km

    def monitors(self, facility_id: str | None) -> bool:
        """True for the one facility this installation monitors."""
        return bool(facility_id) and str(facility_id) == self.facility_id

    def contains_facility(self, facility) -> bool:
        if facility is None:
            return False
        return self.contains(getattr(facility, "lon", None),
                             getattr(facility, "lat", None))

    def as_dict(self) -> dict:
        d = asdict(self)
        d["saws_areas"] = list(self.saws_areas)
        return d


def validate_radius(radius_km) -> float:
    try:
        value = float(radius_km)
    except (TypeError, ValueError):
        raise ReferenceError_("The radius must be a number of kilometres.")
    if not math.isfinite(value) or not (MIN_RADIUS_KM <= value <= MAX_RADIUS_KM):
        raise ReferenceError_(
            f"The radius must be between {MIN_RADIUS_KM:g} and "
            f"{MAX_RADIUS_KM:g} km; {radius_km} was given.")
    return value


def _clean_areas(values: Iterable) -> tuple[str, ...]:
    seen: dict[str, str] = {}
    for v in values or ():
        text = " ".join(str(v or "").split())
        if text and text.lower() not in seen:
            seen[text.lower()] = text
    return tuple(seen.values())


def build_reference(facility, radius_km=DEFAULT_RADIUS_KM, *,
                    city_label: str | None = None,
                    saws_areas: Sequence[str] = (),
                    configured_areas: Sequence[str] = (),
                    version: int = 0, set_by: str | None = None,
                    set_at: str | None = None) -> ReferencePlace:
    """Turn a registered facility into the deployment's reference place.

    `saws_areas` are the municipality and town names SAWS warnings are matched
    on for this city: whatever the administrator typed, plus the facility's
    configured areas (`parameters.yml: weather_warnings.facility_areas`), plus
    its OSM `addr:city`. Nothing is invented: a facility with none of these
    gets an empty list, and warnings then match on facility names only.
    """
    if facility is None:
        raise ReferenceError_("That facility is not in the registry.")
    kind = str(getattr(facility, "kind", "") or "")
    if kind not in ELIGIBLE_REFERENCE_KINDS:
        raise ReferenceError_(
            f"{facility.facility_id} is a {kind or 'facility of unknown kind'}. "
            "The reference place must be a clinic, hospital or depot.")
    radius = validate_radius(radius_km)
    tags = getattr(facility, "tags", None) or {}
    addr_city = str(tags.get("addr:city") or "").strip()
    label = " ".join(str(city_label or "").split()) or addr_city or (
        configured_areas[-1] if configured_areas else "") or facility.name
    areas = _clean_areas(list(saws_areas) + list(configured_areas)
                         + ([addr_city] if addr_city else []))
    return ReferencePlace(
        facility_id=facility.facility_id, name=facility.name,
        lon=float(facility.lon), lat=float(facility.lat), radius_km=radius,
        city_label=label, saws_areas=areas, version=int(version),
        set_by=set_by, set_at=set_at)
