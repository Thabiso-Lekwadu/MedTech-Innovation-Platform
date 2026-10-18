"""SAWS severe-weather warnings: what each one means, where, and when.

`saws.py` fetches warnings and turns the AfriGIS payload into plain records.
This module decides what a record MEANS for this system, and is pure Python so
it can be tested without a network, a key or a server:

  * **What kind of warning is it?** SAWS issues impact-based warnings whose
    event names vary ("Disruptive Rain", "Heat Wave", "Damaging Winds",
    "Fire Danger"). Each is classified by what it changes here: the THERMAL
    problem (appliances warm faster, cooler boxes hold for less time), the
    ROAD (whether and when the van arrives), or neither (marine, general
    advisories). An event this build cannot classify is kept, shown and
    flagged, never dropped and never guessed at.
  * **How severe?** The `alertType` carries an impact level ("Warning Level 2").
    SAWS publishes levels 1 to 10 in three colour bands (yellow 1 to 4,
    orange 5 to 8, red 9 to 10). The level is parsed, never invented: a
    warning with no readable level reports `level: None`.
  * **Is it current?** The feed repeats a warning each time it is updated.
    Records are reduced to the latest message per warning id, a `Cancel`
    removes the warning, and anything past its `expires` is inactive.
  * **Does it apply HERE?** A warning names municipalities and a province,
    not coordinates. A facility matches at one of three levels, and the level
    travels with the match so nobody mistakes a province-wide guess for a
    named area:

      `area`      the warning names this facility's configured municipality,
                  or a place that appears in the facility's own name or town;
      `road`      (routes only) the warning text names a road the route uses,
                  such as "N3";
      `province`  only the province matches. Reported, and applied only when
                  the caller asks for province-level matching, because a
                  warning for one KwaZulu-Natal municipality says nothing
                  about a clinic 300 km away in the same province.

  * **Does it overlap the trip?** A warning is active from `startTime` to
    `expires`. It affects a departure slot only when that window overlaps the
    hours the load is actually on the road or waiting on the bay.

What a warning does to a plan is kept deliberately modest. A warning carries a
category and a level, not a temperature anomaly, so the thermal effect uses
this system's own named stress cases (+10 degC for a heat wave, +5 for high
discomfort or fire danger, -8 for extreme cold), applied ONLY to the hours the
warning covers, and every affected slot says which warning did it. A road
warning adds a delay, and at an orange or red level, or for flooding or snow,
marks the slot "not advised" so the planner prefers a clean slot whenever one
exists.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Sequence

# ---------------------------------------------------------------------------
# Provinces. SAWS / AfriGIS send abbreviations ("FS" in the published
# example). Every common spelling is accepted; an unknown code is kept as
# written and simply matches nothing.
# ---------------------------------------------------------------------------
PROVINCE_CODES: dict[str, str] = {
    "EC": "Eastern Cape",
    "FS": "Free State", "OFS": "Free State",
    "GP": "Gauteng", "GT": "Gauteng", "GA": "Gauteng",
    "KZN": "KwaZulu-Natal", "KN": "KwaZulu-Natal", "NL": "KwaZulu-Natal",
    "LP": "Limpopo", "LIM": "Limpopo", "NP": "Limpopo",
    "MP": "Mpumalanga", "MPU": "Mpumalanga",
    "NC": "Northern Cape",
    "NW": "North West",
    "WC": "Western Cape",
}
_FULL_NAMES = {name.lower(): name for name in set(PROVINCE_CODES.values())}


def province_name(code: str | None) -> str | None:
    """"FS" -> "Free State". Full names pass through. Unknown -> as written."""
    if not code:
        return None
    text = str(code).strip()
    if text.upper() in PROVINCE_CODES:
        return PROVINCE_CODES[text.upper()]
    return _FULL_NAMES.get(text.lower().replace("kwazulu natal", "kwazulu-natal"),
                           text)


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------
# Ordered: the first rule whose keyword appears in the lower-cased event name
# wins. "dust storm" must be tested before "storm", "heat" before anything
# that could contain it.
_RULES: tuple = (
    ("cyclon", "road", "Tropical or adverse cyclonic conditions"),
    ("dust", "road", "Sand or dust storm"),
    ("snow", "road", "Snow"),
    ("flood", "road", "Flooding"),
    ("rain", "road", "Heavy or disruptive rain"),
    ("thunder", "road", "Severe thunderstorms"),
    ("storm", "road", "Severe storms"),
    ("wind", "road", "Damaging winds"),
    ("heat", "hot", "Heat"),
    ("discomfort", "warm", "High discomfort"),
    ("fire", "warm", "Fire danger"),
    ("cold", "cold", "Extreme cold"),
    ("frost", "cold", "Frost"),
    ("sea", "marine", "High seas"),
    ("wave", "marine", "Damaging waves"),
    ("advisory", "advisory", "Weather advisory"),
)

# What each class does to the cold chain.
THERMAL_OFFSETS_C: dict[str, float] = {"hot": 10.0, "warm": 5.0, "cold": -8.0}
# The stress case each class corresponds to in trip_planner.CONDITIONS, so a
# warning selects one of this system's own named cases and never a number
# invented from a category.
SCENARIO_FOR_CLASS: dict[str, str] = {
    "hot": "heatwave", "warm": "hot_day", "cold": "cold_snap",
    "road": "delayed_departure",
}
# A road warning costs the load time on the bay or at the roadside.
ROAD_DELAY_HOURS = 3.0
# At or above this level a road warning makes a slot "not advised".
NOT_ADVISED_LEVEL = 5
# Flooding and snow close roads outright, whatever the level.
ALWAYS_NOT_ADVISED = ("flood", "snow")


def classify_event(event: str | None) -> dict:
    """What an event name means here. Never raises; unknown is `unrecognised`."""
    text = str(event or "").strip().lower()
    for keyword, klass, label in _RULES:
        if keyword in text:
            return {
                "class": klass,
                "class_label": label,
                "recognised": True,
                "affects_cold_chain": klass in THERMAL_OFFSETS_C,
                "affects_transit": klass == "road",
                "scenario": SCENARIO_FOR_CLASS.get(klass),
            }
    return {"class": "unrecognised", "class_label": "Not classified",
            "recognised": False, "affects_cold_chain": False,
            "affects_transit": False, "scenario": None}


_LEVEL_RE = re.compile(r"level\s*(\d{1,2})", re.IGNORECASE)


def parse_level(alert_type: str | None) -> int | None:
    """"Warning Level 2" -> 2. Anything without a readable level -> None."""
    match = _LEVEL_RE.search(str(alert_type or ""))
    if not match:
        return None
    level = int(match.group(1))
    return level if 1 <= level <= 10 else None


def colour_band(level: int | None) -> str | None:
    """SAWS impact-based colour bands: yellow 1-4, orange 5-8, red 9-10."""
    if level is None:
        return None
    if level >= 9:
        return "red"
    if level >= 5:
        return "orange"
    return "yellow"


def alert_kind(alert_type: str | None) -> str:
    text = str(alert_type or "").lower()
    if "watch" in text:
        return "watch"
    if "advisory" in text:
        return "advisory"
    if "warning" in text:
        return "warning"
    return "unknown"


# ---------------------------------------------------------------------------
# Time
# ---------------------------------------------------------------------------
def parse_time(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def window_of(warning: dict) -> tuple[datetime | None, datetime | None]:
    return parse_time(warning.get("start_time")), parse_time(warning.get("expires"))


def overlaps(warning: dict, start: datetime, end: datetime) -> bool:
    """Does the warning's active window overlap [start, end]?

    A warning with no readable start is treated as already in force; one with
    no readable expiry as open-ended. Both are the cautious reading.
    """
    w_start, w_end = window_of(warning)
    if w_start is not None and w_start > end:
        return False
    if w_end is not None and w_end < start:
        return False
    return True


def overlap_hours(warning: dict, start: datetime, end: datetime) -> float:
    w_start, w_end = window_of(warning)
    lo = max(start, w_start) if w_start else start
    hi = min(end, w_end) if w_end else end
    return max(0.0, (hi - lo).total_seconds() / 3600.0)


# ---------------------------------------------------------------------------
# Warnings for one calendar day (the forecast selector)
# ---------------------------------------------------------------------------
# SAWS does not publish a separate "forecast warnings" product. A warning for a
# future day is an issued warning whose active window (startTime..expires)
# reaches into that day. Beyond the latest window SAWS has issued, the honest
# answer is "nothing issued yet", which is NOT the same as "no warnings".
try:                                                              # Python 3.9+
    from zoneinfo import ZoneInfo
    LOCAL_TZ = ZoneInfo("Africa/Johannesburg")
except Exception:                                                 # pragma: no cover
    LOCAL_TZ = timezone(timedelta(hours=2), "SAST")


def parse_day(value) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value or "").strip()[:10])
    except ValueError:
        return None


def day_window(day: date, tz=LOCAL_TZ) -> tuple[datetime, datetime]:
    """[00:00, 24:00) of a local calendar day, as UTC instants."""
    start = datetime(day.year, day.month, day.day, tzinfo=tz)
    end = start + timedelta(days=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def active_on_day(warning: dict, day: date, tz=LOCAL_TZ) -> bool:
    """True when the warning's active window reaches into that local day.

    Strict about the edges: a warning that expires exactly at midnight does
    not apply to the next day, and one that starts exactly at midnight does
    not apply to the day before. A warning with no readable window at all is
    kept (the cautious reading, as in `overlaps`).
    """
    start, end = day_window(day, tz)
    w_start, w_end = window_of(warning)
    if w_start is not None and w_start >= end:
        return False
    if w_end is not None and w_end <= start:
        return False
    return True


def warnings_for_day(rows: Iterable[dict], day: date, tz=LOCAL_TZ) -> list[dict]:
    return [r for r in rows or [] if active_on_day(r, day, tz)]


def issued_horizon(rows: Iterable[dict]) -> datetime | None:
    """The latest moment any held warning reaches. None if none can be read."""
    ends = [window_of(r)[1] for r in rows or []]
    ends = [e for e in ends if e is not None]
    return max(ends) if ends else None


def day_status(all_rows: Iterable[dict], day_rows: Sequence[dict], day: date,
               now: datetime | None = None, tz=LOCAL_TZ) -> dict:
    """What a list of warnings for `day` means, in words a planner can act on."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(tz).date()
    horizon = issued_horizon(all_rows)
    start, _end = day_window(day, tz)
    if day_rows:
        state = "issued"
        note = "%d warning(s) issued by SAWS apply on %s." % (len(day_rows), day.isoformat())
    elif day < today:
        state = "none_recorded"
        note = "No SAWS warning was recorded for %s." % day.isoformat()
    elif day == today or (horizon is not None and start < horizon):
        state = "none_in_force"
        note = "No SAWS warning applies on %s." % day.isoformat()
    else:
        state = "none_issued_yet"
        note = ("SAWS has not issued warnings that far ahead yet. That is not "
                "the same as no warnings for %s: check again closer to the "
                "day." % day.isoformat())
    return {"date": day.isoformat(), "state": state, "note": note,
            "issued_until": horizon.isoformat() if horizon else None}


def match_any(warning: dict, places: Sequence[Place]) -> dict | None:
    """The strongest match of a warning against any of several places."""
    best = None
    for place in places:
        found = match_place(warning, place)
        if found and found["basis"] == "area":
            return {**found, "place": place.label}
        if found and best is None:
            best = {**found, "place": place.label}
    return best


# ---------------------------------------------------------------------------
# Reducing a feed to what is in force
# ---------------------------------------------------------------------------
def current_set(records: Iterable[dict], now: datetime | None = None,
                include_expired: bool = False) -> list[dict]:
    """Latest message per warning id; cancelled and expired ones removed.

    The feed carries every Alert and Update since midnight UTC yesterday, so
    the same warning can appear several times. The most recently SENT message
    is the one in force. A record with no id is kept as it is, because merging
    it with anything would be a guess.
    """
    now = now or datetime.now(timezone.utc)
    latest: dict = {}
    loose: list = []
    for record in records or []:
        wid = record.get("id")
        if wid is None:
            loose.append(record)
            continue
        held = latest.get(wid)
        if held is None or (parse_time(record.get("sent")) or datetime.min.replace(
                tzinfo=timezone.utc)) >= (parse_time(held.get("sent")) or datetime.min.replace(
                tzinfo=timezone.utc)):
            latest[wid] = record
    out = []
    for record in list(latest.values()) + loose:
        if str(record.get("message_type") or "").lower() == "cancel":
            continue
        _, expires = window_of(record)
        if not include_expired and expires is not None and expires < now:
            continue
        out.append(record)
    out.sort(key=lambda r: (parse_time(r.get("start_time")) or now))
    return out


# ---------------------------------------------------------------------------
# Place matching
# ---------------------------------------------------------------------------
_STOP = {"local", "municipality", "district", "metro", "metropolitan", "city",
         "town", "area", "areas", "and", "the", "of", "north", "south", "east",
         "west", "central", "upper", "lower", "greater", "clinic", "hospital",
         "health", "centre", "center", "community", "district", "provincial",
         "depot", "medical", "supply", "pharmacy", "village", "mount",
         "port", "fort", "saint", "river", "road", "main", "cape", "hill",
         "hills", "bay", "king", "great", "park", "valley", "beach"}


def place_tokens(text: str | None) -> set[str]:
    """Distinctive place-name tokens: lower-cased, 4+ letters, stopwords out.

    "Ventersdorp/Tlokwe - Potch / Potchefstroom" ->
    {"ventersdorp", "tlokwe", "potch", "potchefstroom"}. The "u"/"um" prefix
    variants of isiZulu names (uMhlabuyalingana, Umhlabuyalingana) normalise
    to the same token because matching is case-insensitive.
    """
    words = re.findall(r"[a-zA-Z]+", str(text or ""))
    return {w.lower() for w in words if len(w) >= 4 and w.lower() not in _STOP}


_ROAD_RE = re.compile(r"\b([NR])\s?(\d{1,3})\b")


def roads_named(text: str | None) -> set[str]:
    """"...main roads such as the N3, N1 and N12..." -> {"N3", "N1", "N12"}."""
    return {"%s%s" % (m.group(1).upper(), m.group(2))
            for m in _ROAD_RE.finditer(str(text or ""))}


@dataclass(frozen=True)
class Place:
    """Anything a warning can be matched against."""

    label: str
    province: str | None = None
    province_is_exact: bool = True
    # Explicitly configured municipality or area names. The strongest match.
    areas: tuple = ()
    # Free-text names that may contain a town: the facility name, addr:city.
    names: tuple = ()


def place_for_facility(facility, configured_areas: Sequence[str] | None = None) -> Place:
    tags = getattr(facility, "tags", None) or {}
    names = [getattr(facility, "name", "") or ""]
    for key in ("addr:city", "addr:town", "is_in", "addr:district"):
        if tags.get(key):
            names.append(str(tags[key]))
    province = getattr(facility, "province", None)
    # The HDX export carries no province, so those rows are assigned one by
    # nearest centroid, which is wrong near borders. Only the verified seed set
    # (and manual entries) have a province somebody checked.
    exact = getattr(facility, "province_is_exact", None)
    if exact is None:
        exact = getattr(facility, "source", "seed") in ("seed", "manual")
    return Place(label=getattr(facility, "facility_id", "") or names[0],
                 province=province, province_is_exact=exact,
                 areas=tuple(configured_areas or ()), names=tuple(names))


def match_place(warning: dict, place: Place) -> dict | None:
    """How a warning relates to a place, or None when it does not.

    Returns `{"basis": "area" | "province", "detail": str}`.
    """
    for area in warning.get("affected_areas") or []:
        area_text = area.get("area") or ""
        area_tokens = place_tokens(area_text)
        area_phrase = " %s " % " ".join(re.findall(r"[a-z]+", area_text.lower()))
        for configured in place.areas:
            phrase = " ".join(re.findall(r"[a-z]+", str(configured).lower()))
            if (phrase and " %s " % phrase in area_phrase) or (
                    place_tokens(configured) & area_tokens):
                return {"basis": "area",
                        "detail": "the warning names %s, the configured area "
                                  "for %s" % (area_text, place.label)}
        for name in place.names:
            common = place_tokens(name) & area_tokens
            if common:
                return {"basis": "area",
                        "detail": "the warning area %s shares the place name "
                                  "'%s' with %s"
                                  % (area_text, sorted(common)[0], place.label)}
    provinces = {province_name(p) for p in warning.get("provinces") or []}
    if place.province and place.province in provinces:
        return {"basis": "province",
                "detail": "same province (%s)%s, municipality not named"
                          % (place.province,
                             "" if place.province_is_exact
                             else ", and this facility's province is itself "
                                  "approximate")}
    return None


def match_route(warning: dict, places: Sequence[Place],
                route_roads: Iterable[str] = (),
                route_provinces: Iterable[str] = ()) -> dict | None:
    """The strongest way a warning touches a route, or None.

    Order of strength: a named area at a stop on the route, a named road the
    route uses (road warnings only), then the province of any point on it.
    """
    best = None
    for place in places:
        found = match_place(warning, place)
        if found and found["basis"] == "area":
            return {**found, "place": place.label}
        if found and best is None:
            best = {**found, "place": place.label}
    klass = warning.get("class") or classify_event(warning.get("event"))["class"]
    if klass == "road":
        text = " ".join(str(warning.get(k) or "")
                        for k in ("description", "instruction"))
        shared = roads_named(text) & {str(r).upper().replace(" ", "")
                                      for r in route_roads}
        if shared:
            return {"basis": "road",
                    "detail": "the warning names %s, which this route uses"
                              % ", ".join(sorted(shared)),
                    "place": "route"}
    if best is None:
        provinces = {province_name(p) for p in warning.get("provinces") or []}
        on_route = provinces & {province_name(p) for p in route_provinces}
        if on_route:
            best = {"basis": "province",
                    "detail": "the route passes through %s"
                              % ", ".join(sorted(on_route)),
                    "place": "route"}
    return best


def applies(match: dict | None, include_province: bool) -> bool:
    if not match:
        return False
    return match["basis"] in ("area", "road") or (
        include_province and match["basis"] == "province")


# ---------------------------------------------------------------------------
# What warnings do to a departure slot
# ---------------------------------------------------------------------------
def thermal_offset_at(moment: datetime, warnings: Sequence[dict]) -> tuple[float, list]:
    """The ambient offset in force at `moment`, and which warnings set it.

    Hot and cold do not cancel: the largest warming offset and the largest
    cooling offset in force are each considered, and the one with the larger
    magnitude is applied. A heat wave and a cold snap at the same hour would
    be a contradiction in the feed, and the cautious reading keeps the bigger
    departure from the forecast.
    """
    hot, cold, drivers = 0.0, 0.0, []
    for warning in warnings:
        offset = THERMAL_OFFSETS_C.get(warning.get("class", ""))
        if offset is None:
            continue
        start, end = window_of(warning)
        if (start is None or start <= moment) and (end is None or moment <= end):
            drivers.append(warning)
            if offset > 0:
                hot = max(hot, offset)
            else:
                cold = min(cold, offset)
    return (hot if hot >= abs(cold) else cold), drivers


def slot_effect(warnings: Sequence[dict], depart: datetime,
                on_road_hours: float) -> dict:
    """What the applicable warnings do to one departure slot.

    `warnings` must already be matched to the route. Returns the road delay to
    add, whether the slot is advised, and the warnings that touched it.
    """
    end = depart + timedelta(hours=max(0.1, on_road_hours))
    # Only warnings that change the thermal problem or the road touch a slot.
    # A marine warning or a general advisory is shown with the route, and has
    # nothing to say about when a van should leave.
    touching = [w for w in warnings if overlaps(w, depart, end)
                and (w.get("class") == "road"
                     or w.get("class") in THERMAL_OFFSETS_C)]
    road = [w for w in touching if w.get("class") == "road"]
    thermal = [w for w in touching if w.get("class") in THERMAL_OFFSETS_C]
    not_advised = [
        w for w in road
        if (w.get("level") or 0) >= NOT_ADVISED_LEVEL
        or any(k in str(w.get("event", "")).lower() for k in ALWAYS_NOT_ADVISED)]
    road_severity = max([w.get("level") or 1 for w in road], default=0)
    return {
        "warnings": [brief(w) for w in touching],
        "thermal_warnings": len(thermal),
        "road_warnings": len(road),
        "extra_delay_hours": ROAD_DELAY_HOURS if road else 0.0,
        "not_advised": bool(not_advised),
        "road_severity": road_severity,
        "reason": _slot_reason(thermal, road, not_advised),
    }


def _slot_reason(thermal, road, not_advised) -> str:
    parts = []
    if thermal:
        parts.append("%s in force for part of the drive; ambient raised or "
                     "lowered for those hours only"
                     % ", ".join(sorted({w.get("event", "?") for w in thermal})))
    if road:
        parts.append("%s on the route; %.0f h of delay added"
                     % (", ".join(sorted({w.get("event", "?") for w in road})),
                        ROAD_DELAY_HOURS))
    if not_advised:
        parts.append("NOT ADVISED: an orange or red road warning, flooding or "
                     "snow overlaps this departure")
    return "; ".join(parts)


def brief(warning: dict) -> dict:
    """The fields a slot, a table or a certificate needs, and nothing else."""
    return {k: warning.get(k) for k in (
        "id", "event", "class", "level", "colour", "alert_type", "start_time",
        "expires", "area", "provinces", "match_basis", "match_detail",
        "simulated", "source")}


# ---------------------------------------------------------------------------
# What warnings do to a storage interruption
# ---------------------------------------------------------------------------
def storage_effect(warnings: Sequence[dict], start: datetime,
                   hours: float) -> dict:
    """Ambient offset and suggested cause for an interruption at a facility.

    Thermal warnings overlapping the interruption raise (or lower) the room
    ambient by the same named stress offsets the planner uses, weighted by the
    share of the interruption they cover. Road-class warnings (storms, wind,
    heavy rain, flooding, snow) are the classic trigger for unplanned
    distribution faults, so they SUGGEST the distribution-fault cause. They do
    not change it: the operator chose the cause, and the response says what
    the warnings imply beside it.
    """
    end = start + timedelta(hours=max(0.1, hours))
    touching = [w for w in warnings if overlaps(w, start, end)]
    weighted, drivers = 0.0, []
    for warning in touching:
        offset = THERMAL_OFFSETS_C.get(warning.get("class", ""))
        if offset is None:
            continue
        share = overlap_hours(warning, start, end) / max(0.1, hours)
        if abs(offset * share) > abs(weighted):
            weighted = offset * share
        drivers.append(brief(warning))
    storm = [brief(w) for w in touching if w.get("class") == "road"]
    return {
        "ambient_offset_c": round(weighted, 2),
        "thermal_warnings": drivers,
        "road_warnings": storm,
        "suggested_cause": "distribution_fault" if storm else None,
        "note": (
            "No warning applies to this facility during the interruption."
            if not touching else
            "Ambient adjusted by %+.1f degC from %s. %s"
            % (weighted, ", ".join(sorted({d["event"] for d in drivers})) or
               "no thermal warning",
               "Storm-type warnings in force suggest the unplanned "
               "distribution-fault cause; the cause you chose is kept."
               if storm else "")),
    }
