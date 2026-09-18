"""Live vehicle positions, and what they mean against the planned route.

The predecessor ingested Traccar Client pings and drew a dot on a map. A dot is
not an answer. What a depot dispatcher needs from a live feed is:

  * **How far along the plan is it?** Not "where is it" but "it is 214 km into a
    380 km leg, so it should arrive at 14:40."
  * **Is it still on the plan?** A van 400 m off the route is at a filling
    station; a van 40 km off it is on a different road, and every temperature
    projection made from the planned leg is now wrong.
  * **Is the cargo tracking the projection?** The plan predicted 6.1 degC at this
    point. The probe says 9.4 degC. That gap is the useful number, and it is
    available hours before arrival.

So a position is projected onto the planned polyline, and the result carries
progress, deviation, an ETA recomputed from observed speed, and — when a cargo
trace exists — the difference between predicted and observed temperature at the
point actually reached.

Positions are ordinary observations with provenance, like temperature readings:
`source` travels with them, and a simulated position can never be reported as a
GPS fix.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from urllib.parse import parse_qsl

EARTH_RADIUS_KM = 6371.0088

# Beyond this a vehicle is not "off the route", it is on a different route, and
# the leg's projections should not be trusted. 2 km clears filling stations,
# service roads and GPS error in a town without clearing a genuine diversion.
ON_ROUTE_TOLERANCE_KM = 2.0

# Beyond THIS the vehicle is not making this journey at all, and calling it
# "diverted" is the wrong word for what the reader is looking at. Nothing binds
# a phone to a consignment yet, so a phone near Bloemfontein compared against a
# Mbombela to Mthatha route is not a van that has gone astray: it is a phone
# that was never on that trip. Saying "471 km off route, DIVERTED" beside "893
# km along the route" presents two meaningless numbers as measurements. A
# province is about 1000 km across, so 25 km is comfortably past any real
# detour and comfortably short of a different journey.
DIFFERENT_JOURNEY_KM = 25.0

# A fix older than this is history, not a live position.
POSITION_STALE_SECONDS = 300.0

# Sources that are a real receiver reporting a real fix.
GPS_SOURCES = frozenset({"traccar", "traccar_client", "gps", "device"})


def haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def _project_onto_segment(lon, lat, alon, alat, blon, blat):
    """Closest point on segment A→B, in a local equirectangular frame.

    Over a segment of a road polyline (hundreds of metres) the distortion is far
    below GPS error, and it avoids a geodesic solve per segment per fix.
    """
    coslat = math.cos(math.radians((alat + blat) / 2.0)) or 1e-9
    ax, ay = alon * coslat, alat
    bx, by = blon * coslat, blat
    px, py = lon * coslat, lat
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    t = 0.0 if denom <= 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return (ax + t * dx) / coslat, ay + t * dy, t


@dataclass
class Position:
    """One fix."""

    asset_id: str
    lon: float
    lat: float
    speed_kmh: float | None = None
    bearing_deg: float | None = None
    # Device clock, unix seconds. Falls back to arrival time, and says which.
    measured_epoch: float | None = None
    received_epoch: float = field(default_factory=time.time)
    source: str = "unknown"
    device_id: str | None = None
    accuracy_m: float | None = None
    battery_pct: float | None = None

    @property
    def is_gps(self) -> bool:
        return self.source.lower() in GPS_SOURCES

    @property
    def age_seconds(self) -> float:
        return max(0.0, time.time() - (self.measured_epoch or self.received_epoch))

    @property
    def is_fresh(self) -> bool:
        return self.age_seconds <= POSITION_STALE_SECONDS

    def as_dict(self) -> dict:
        return {
            "asset_id": self.asset_id, "lon": round(self.lon, 6),
            "lat": round(self.lat, 6),
            "speed_kmh": self.speed_kmh, "bearing_deg": self.bearing_deg,
            "measured_epoch": self.measured_epoch,
            "received_epoch": self.received_epoch,
            "age_seconds": round(self.age_seconds, 1),
            "fresh": self.is_fresh, "source": self.source,
            "is_gps_fix": self.is_gps, "device_id": self.device_id,
            "accuracy_m": self.accuracy_m, "battery_pct": self.battery_pct,
        }


class PositionTrack:
    """Recent fixes for one vehicle, plus what they add up to."""

    def __init__(self, asset_id: str, max_points: int = 2000):
        self.asset_id = asset_id
        self.max_points = max_points
        self.fixes: list[Position] = []

    def add(self, position: Position) -> None:
        # Out-of-order delivery happens whenever a phone buffers through a dead
        # spot. Insert by measurement time rather than arrival, or the track
        # zig-zags and every speed derived from it is wrong.
        self.fixes.append(position)
        self.fixes.sort(key=lambda p: p.measured_epoch or p.received_epoch)
        if len(self.fixes) > self.max_points:
            del self.fixes[: len(self.fixes) - self.max_points]

    @property
    def latest(self) -> Position | None:
        return self.fixes[-1] if self.fixes else None

    def distance_travelled_km(self) -> float:
        return sum(haversine_km(a.lon, a.lat, b.lon, b.lat)
                   for a, b in zip(self.fixes[:-1], self.fixes[1:]))

    def observed_speed_kmh(self, window: int = 6) -> float | None:
        """Speed from the track itself, which is what a reported speed of 0 from
        a parked-but-pinging phone cannot give you."""
        recent = self.fixes[-window:]
        if len(recent) < 2:
            return None
        km = sum(haversine_km(a.lon, a.lat, b.lon, b.lat)
                 for a, b in zip(recent[:-1], recent[1:]))
        t0 = recent[0].measured_epoch or recent[0].received_epoch
        t1 = recent[-1].measured_epoch or recent[-1].received_epoch
        hours = (t1 - t0) / 3600.0
        if hours <= 0:
            return None
        return round(km / hours, 1)

    def as_dict(self, limit: int = 500) -> dict:
        return {"asset_id": self.asset_id, "fix_count": len(self.fixes),
                "distance_travelled_km": round(self.distance_travelled_km(), 2),
                "observed_speed_kmh": self.observed_speed_kmh(),
                "latest": self.latest.as_dict() if self.latest else None,
                "fixes": [p.as_dict() for p in self.fixes[-limit:]]}


# A fix older than this is history, not a live position. Long enough to ride
# out a phone buffering through a dead spot, short enough that a van whose
# tracker died is noticed within the same delivery.
LIVE_FIX_MAX_AGE_S = 15 * 60


def _humanise_age(seconds: float) -> str:
    if seconds < 90:
        return "%.0f seconds" % seconds
    if seconds < 5400:
        return "%.0f minutes" % (seconds / 60.0)
    if seconds < 172800:
        return "%.1f hours" % (seconds / 3600.0)
    return "%.1f days" % (seconds / 86400.0)


def locate_on_route(lon: float, lat: float, route: list) -> dict | None:
    """Where this fix sits on a planned polyline.

    `route` is [[lon, lat], …] as the geometry endpoints return it. Returns the
    nearest point, the distance off-route, and the fraction of route length
    covered — the last being the number an ETA is built from.
    """
    if not route or len(route) < 2:
        return None

    cum = [0.0]
    for a, b in zip(route[:-1], route[1:]):
        cum.append(cum[-1] + haversine_km(a[0], a[1], b[0], b[1]))
    total = cum[-1]
    if total <= 0:
        return None

    best = None
    for i, (a, b) in enumerate(zip(route[:-1], route[1:])):
        px, py, t = _project_onto_segment(lon, lat, a[0], a[1], b[0], b[1])
        off = haversine_km(lon, lat, px, py)
        if best is None or off < best["off_route_km"]:
            along = cum[i] + t * (cum[i + 1] - cum[i])
            best = {"off_route_km": off, "along_km": along,
                    "nearest_lon": px, "nearest_lat": py, "segment": i}

    best["route_length_km"] = round(total, 2)
    best["fraction"] = round(min(1.0, max(0.0, best["along_km"] / total)), 5)
    best["remaining_km"] = round(max(0.0, total - best["along_km"]), 2)
    best["along_km"] = round(best["along_km"], 2)
    best["off_route_km"] = round(best["off_route_km"], 3)
    best["on_route"] = best["off_route_km"] <= ON_ROUTE_TOLERANCE_KM
    best["nearest_lon"] = round(best["nearest_lon"], 6)
    best["nearest_lat"] = round(best["nearest_lat"], 6)
    return best


def progress_report(track: PositionTrack, route: list, trace: list | None = None,
                    planned_hours: float | None = None,
                    observed_temp_c: float | None = None) -> dict:
    """The dispatcher's answer: where, how far along, on plan or not, and how the
    cargo is doing against what was predicted for this point."""
    latest = track.latest
    if latest is None:
        return {"available": False,
                "reason": "No position fix has been received for this vehicle."}

    located = locate_on_route(latest.lon, latest.lat, route)
    if located is None:
        return {"available": False,
                "reason": "No planned route to measure progress against."}

    speed = track.observed_speed_kmh() or latest.speed_kmh

    # How old is this fix, and is it a live position at all?
    #
    # The panel used to report a nineteen-hour-old fix beside a label reading
    # "live". A stale position is not a lesser version of a live one: a van's
    # location nineteen hours ago tells a dispatcher nothing about where it is
    # now, and presenting it as current invites exactly the wrong conclusion.
    age_seconds = None
    stamp = latest.measured_epoch or latest.received_epoch
    if stamp:
        age_seconds = max(0.0, time.time() - float(stamp))
    fresh = age_seconds is not None and age_seconds <= LIVE_FIX_MAX_AGE_S

    eta_hours = None
    eta_basis = None
    if not located["on_route"]:
        # No ETA for a diverted vehicle, and this is the important one.
        #
        # The old code fell back to `planned_hours * (1 - fraction)`, so a van
        # 428 km from the route, stationary, with no observed speed, was
        # reported as arriving in 2.1 hours — the plan's own remaining time,
        # for a plan the same response was simultaneously declaring void. An
        # ETA is a claim about arrival. Deriving one from a route the vehicle
        # is demonstrably not on is not a degraded estimate, it is a number
        # with no referent.
        eta_basis = "none: the vehicle is not on this route"
    elif speed and speed > 1.0:
        eta_hours = round(located["remaining_km"] / speed, 2)
        eta_basis = "observed speed from the track"
    elif not fresh:
        eta_basis = ("none: the last fix is too old to say where the vehicle is "
                     "now")
    elif planned_hours:
        eta_hours = round(planned_hours * (1.0 - located["fraction"]), 2)
        eta_basis = ("the plan's remaining drive time; the vehicle has not "
                     "moved far enough to observe a speed")

    report = {
        "available": True,
        "asset_id": track.asset_id,
        "position": latest.as_dict(),
        **located,
        "observed_speed_kmh": speed,
        "eta_hours": eta_hours,
        "eta_basis": eta_basis,
        "fix_age_seconds": None if age_seconds is None else round(age_seconds, 1),
        "fix_is_live": fresh,
        "fix_count": len(track.fixes),
        "track_distance_km": round(track.distance_travelled_km(), 2),
    }

    # A short line carries the fact, and the reasoning sits beside it under its
    # own key for a caller that wants to offer it. A paragraph in a banner
    # crowds out the numbers it is about, and a reader who skips it learns
    # nothing at all.
    if not fresh and age_seconds is not None:
        report["staleness_alert"] = (
            "Last fix %s old. This is where the vehicle was, not where it is."
            % _humanise_age(age_seconds))
        report["staleness_detail"] = (
            "A phone that has lost signal, run out of battery or been closed "
            "stops reporting without saying so, so an old fix looks exactly "
            "like a stationary vehicle. The age is stated for that reason, and "
            "no arrival time is derived from a fix this old.")

    # How this vehicle stands to the route it is being compared against. Three
    # states, because they mean three different things to whoever is reading.
    off_km = located["off_route_km"]
    if located["on_route"]:
        report["route_relationship"] = "on_route"
    elif off_km >= DIFFERENT_JOURNEY_KM:
        report["route_relationship"] = "different_journey"
        report["alert"] = (
            "This vehicle is %.0f km from the selected route, so it is not "
            "making this journey." % off_km)
        report["alert_detail"] = (
            "Nothing links a phone to a consignment yet, so progress is "
            "measured against whichever origin and destination are selected. "
            "A vehicle this far away is not a diversion to re-plan, it is a "
            "different trip, and the progress figures for the selected route "
            "do not describe it.")
    else:
        report["route_relationship"] = "diverted"
        report["alert"] = (
            f"{off_km:.1f} km off the planned route. "
            f"Re-plan from the current position.")
        report["alert_detail"] = (
            f"Beyond {ON_ROUTE_TOLERANCE_KM:.0f} km this is a different road, "
            f"so the leg's distance, drive time and temperature projection "
            f"describe a journey the vehicle is not making.")

    if trace and observed_temp_c is not None:
        predicted = _predicted_at(trace, located["fraction"])
        if predicted is not None:
            gap = observed_temp_c - predicted
            report["predicted_temp_c"] = round(predicted, 2)
            report["observed_temp_c"] = round(observed_temp_c, 2)
            report["temp_gap_c"] = round(gap, 2)
            report["cargo_note"] = _cargo_note(gap)
    return report


def _predicted_at(trace: list, fraction: float) -> float | None:
    """Cargo temperature the plan predicted at this point on the route."""
    best = None
    for sample in trace:
        if sample.get("fraction_of_drive", 0.0) <= fraction:
            best = sample
        else:
            break
    if best is None:
        best = trace[0] if trace else None
    return float(best["temp_c"]) if best else None


def _cargo_note(gap_c: float) -> str:
    if gap_c > 3.0:
        return (f"Cargo is {gap_c:.1f} degC WARMER than planned at this point. "
                "The cooling is underperforming or the box has been opened — "
                "check before the consignment is signed for, not after.")
    if gap_c > 1.5:
        return (f"Cargo is running {gap_c:.1f} degC warm against plan. Worth "
                "watching; not yet a deviation.")
    if gap_c < -1.5:
        return (f"Cargo is {abs(gap_c):.1f} degC COLDER than planned. On a "
                "freeze-sensitive product this direction is the dangerous one.")
    return "Cargo is tracking the projection."


# ---------------------------------------------------------------------------
# Traccar / OsmAnd protocol
# ---------------------------------------------------------------------------
def fields_from_body(body: bytes | str, content_type: str = "") -> tuple[dict, str]:
    """The OsmAnd fields out of a POST body, in whatever shape a client sent it.

    Returns the fields and a short word for how they were read, which goes in
    the log and in the error when nothing could be read. "The body could not be
    parsed" with no shape and no length is the line that sends somebody to look
    at their firewall.

    This is stdlib only, and that is the point. Starlette's `request.form()`
    refuses to run unless `python-multipart` is installed, including for a plain
    urlencoded body that needs nothing of the kind, so a machine without that
    package answered every Traccar ping with a 422 and logged a warning about a
    multipart library. Vehicle tracking cannot depend on an optional install,
    and a urlencoded body is three lines of `urllib`.

    Genuine `multipart/form-data` is the one shape not handled here. No OsmAnd
    client sends it, and it is reported as needing a parser instead of being
    guessed at.
    """
    if isinstance(body, (bytes, bytearray)):
        text = bytes(body).decode("utf-8", "replace").strip()
    else:
        text = str(body).strip()
    kind = (content_type or "").split(";")[0].strip().lower()

    if not text:
        return {}, "empty"
    if kind == "multipart/form-data":
        return {}, "multipart/form-data, which needs a parser this does not use"
    if kind == "application/json" or text.startswith("{"):
        try:
            parsed = json.loads(text)
        except ValueError:
            return {}, "a body that looked like JSON and did not parse"
        if isinstance(parsed, dict):
            return dict(parsed), "json"
        return {}, "JSON that was not an object"
    if "=" in text:
        pairs = parse_qsl(text, keep_blank_values=True)
        if pairs:
            return dict(pairs), "urlencoded"
    return {}, "an unrecognised body"


def parse_osmand(params: dict) -> dict:
    """Normalise one OsmAnd-protocol ping into our field names.

    Traccar Client (Android/iOS) posts `id`, `lat`, `lon`, `timestamp`, `speed`,
    `bearing`, `altitude`, `accuracy`, `batt`. Speed is in KNOTS — a detail worth
    getting right, since treating knots as km/h overstates every speed by 85% and
    every ETA built on it is then wrong.
    """
    def num(*names):
        for name in names:
            value = params.get(name)
            if value not in (None, ""):
                try:
                    return float(value)
                except (TypeError, ValueError):
                    return None
        return None

    lat, lon = num("lat", "latitude"), num("lon", "lng", "longitude")
    timestamp = num("timestamp", "ts", "time", "fixTime")
    if timestamp and timestamp > 1e11:        # milliseconds
        timestamp /= 1000.0

    speed_knots = num("speed")
    speed_kmh = round(speed_knots * 1.852, 2) if speed_knots is not None else None

    return {
        "device_id": params.get("id") or params.get("deviceId") or params.get("device_id"),
        "lat": lat, "lon": lon,
        "speed_kmh": speed_kmh,
        "bearing_deg": num("bearing", "heading", "course"),
        "altitude_m": num("altitude", "alt"),
        "accuracy_m": num("accuracy", "hdop"),
        "battery_pct": num("batt", "battery", "batteryLevel"),
        "measured_epoch": timestamp,
        "temperature_c": num("temperature", "temp", "cargo_temp"),
        "humidity_pct": num("humidity", "hum"),
    }
