"""What surrounds an appliance: the air temperature around it, and mains power.

Why this module exists
----------------------
The digital twin's physics is Newton's law: an unpowered appliance warms at a
rate proportional to the gap between its load and the air AROUND it. Every
margin, every fitted decay constant and every latent-reserve figure depends on
that air temperature. Until October 2026 the system had no measurement of it
and used the outdoor temperature from the weather service at the clinic's
coordinates. Indoors differs from outdoors by thick walls, air-conditioning, a
sun-facing store room and the heat the fridges themselves reject: commonly
5-10 degC. The twin verification found that error to be the largest source of
structural error in the twin.

Two sources of a real measurement are supported, and the weather stays only as
a labelled fallback:

1. a **room sensor**: a probe node in the room the appliances stand in,
   registered once and linked to the appliances in that room;
2. a **second probe on the appliance's own node**, outside the cabinet, sent
   with each reading (`ambient_temperature`).

The same nodes can report **mains power** (a mains-sense input). That is the
only way to know when cooling stopped. An ice-lined refrigerator's temperature
stays flat while its lining melts, exactly as it does while it runs normally,
so from temperature alone the latent reserve is invisible. With the power-off
time known, the reserve is measured directly: the time from power-off to the
moment the load starts to warm.

Everything here is a pure function of a list of surroundings rows (as returned
by `ColdProofStore.surroundings`), so it is testable without a service.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Sequence

#: A room reading older than this does not describe the room now.
MAX_AMBIENT_AGE_HOURS = 1.0
#: Precedence when both are fresh: a probe in the room describes the room; a
#: probe strapped to the outside of one cabinet sits in that cabinet's own
#: exhaust heat and is second best.
SOURCE_RANK = {"room_sensor": 0, "appliance_node": 1}
#: Labels used by every caller, so the screens and the API say the same thing.
SOURCE_LABELS = {
    "room_sensor": "room sensor",
    "appliance_node": "probe outside the appliance",
    "outdoor_weather": "outdoor weather (no room sensor reading)",
    "supplied": "supplied by the caller",
}
#: Fewer than this share of an episode covered by room readings and the
#: episode's ambient is not called measured.
MIN_WINDOW_COVERAGE = 0.5
#: How far back to look for the moment power went off before warming began.
#: An ice-lined fridge rated at 20 h at 43 degC can hold far longer in a cool
#: room, up to the 4x scaling bound.
MAX_POWER_LOOKBACK_HOURS = 96.0


def _ts(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def current_ambient(rows: Sequence[dict], now=None, fallback_c: float | None = None,
                    max_age_hours: float = MAX_AMBIENT_AGE_HOURS) -> dict:
    """The air temperature around the appliance now, and where it came from.

    Returns {"ambient_c", "source", "label", "measured_at", "age_minutes"}.
    `source` is `room_sensor`, `appliance_node` or, when no fresh measurement
    exists, `outdoor_weather` with `fallback_c`.
    """
    now_dt = _ts(now) or datetime.now(timezone.utc)
    best = None
    for r in rows:
        if r.get("ambient_c") is None:
            continue
        at = _ts(r.get("measured_at"))
        if at is None or at > now_dt + timedelta(minutes=10):
            continue
        age_h = (now_dt - at).total_seconds() / 3600.0
        if age_h > max_age_hours:
            continue
        key = (SOURCE_RANK.get(r.get("via"), 9), age_h)
        if best is None or key < best[0]:
            best = (key, r, age_h)
    if best is None:
        return {"ambient_c": fallback_c, "source": "outdoor_weather",
                "label": SOURCE_LABELS["outdoor_weather"], "measured_at": None,
                "age_minutes": None}
    _, r, age_h = best
    return {"ambient_c": float(r["ambient_c"]), "source": r["via"],
            "label": SOURCE_LABELS[r["via"]], "measured_at": r["measured_at"],
            "age_minutes": round(age_h * 60.0, 1)}


def ambient_over(rows: Sequence[dict], start, end, fallback_c: float | None = None) -> dict:
    """Mean air temperature over [start, end], for fitting an episode.

    A warming episode must be fitted against the room temperature DURING the
    episode, not whatever the room is when the fit happens to run. Uses the
    best-ranked source that covers at least half the window; otherwise falls
    back, labelled.
    """
    a, b = _ts(start), _ts(end)
    if a is None or b is None or b <= a:
        return {"ambient_c": fallback_c, "source": "outdoor_weather",
                "label": SOURCE_LABELS["outdoor_weather"], "n": 0, "coverage": 0.0}
    span = (b - a).total_seconds()
    for via in sorted(SOURCE_RANK, key=SOURCE_RANK.get):
        pts = [(t, float(r["ambient_c"])) for r in rows
               if r.get("via") == via and r.get("ambient_c") is not None
               and (t := _ts(r.get("measured_at"))) is not None
               and a - timedelta(minutes=30) <= t <= b + timedelta(minutes=30)]
        if len(pts) < 2:
            continue
        pts.sort()
        covered_from = max(a, pts[0][0])
        covered_to = min(b, pts[-1][0])
        coverage = max(0.0, (covered_to - covered_from).total_seconds()) / span
        if coverage < MIN_WINDOW_COVERAGE:
            continue
        inside = [v for t, v in pts if a <= t <= b] or [v for _, v in pts]
        return {"ambient_c": round(sum(inside) / len(inside), 3), "source": via,
                "label": SOURCE_LABELS[via], "n": len(inside),
                "coverage": round(min(1.0, coverage), 3)}
    return {"ambient_c": fallback_c, "source": "outdoor_weather",
            "label": SOURCE_LABELS["outdoor_weather"], "n": 0, "coverage": 0.0}


def _power_series(rows: Sequence[dict]) -> list[tuple[datetime, bool]]:
    out = []
    for r in rows:
        if r.get("mains_power") is None:
            continue
        t = _ts(r.get("measured_at"))
        if t is not None:
            out.append((t, bool(r["mains_power"])))
    out.sort()
    return out


@dataclass(frozen=True)
class PowerCut:
    """One interruption of mains power, as the power signal saw it.

    `off_at` is the midpoint between the last reading with power and the first
    without; `off_resolution_hours` is half that gap, the timing uncertainty.
    `on_at` is likewise the midpoint of the restoration, or None if power is
    still off at the end of the data.
    """

    off_at: datetime
    off_resolution_hours: float
    on_at: datetime | None
    on_resolution_hours: float | None

    @property
    def key(self) -> str:
        return self.off_at.replace(microsecond=0).isoformat()

    def duration_hours(self) -> float | None:
        if self.on_at is None:
            return None
        return (self.on_at - self.off_at).total_seconds() / 3600.0


def power_cuts(rows: Sequence[dict]) -> list[PowerCut]:
    """Every observed power-on to power-off transition, with its restoration.

    A cut needs a reading WITH power before it: if the data starts with the
    power already off, the moment it went off is unknown and nothing can be
    measured from it.
    """
    series = _power_series(rows)
    cuts: list[PowerCut] = []
    last_on: datetime | None = None
    i = 0
    while i < len(series):
        t, on = series[i]
        if on:
            last_on = t
            i += 1
            continue
        if last_on is None:
            i += 1
            continue
        off_at = last_on + (t - last_on) / 2
        off_res = (t - last_on).total_seconds() / 7200.0
        last_off = t
        j = i + 1
        while j < len(series) and not series[j][1]:
            last_off = series[j][0]
            j += 1
        if j < len(series):
            back = series[j][0]
            cuts.append(PowerCut(off_at, off_res, last_off + (back - last_off) / 2,
                                 (back - last_off).total_seconds() / 7200.0))
            last_on = back
        else:
            cuts.append(PowerCut(off_at, off_res, None, None))
            last_on = None
        i = j
    return cuts


def cut_before(rows: Sequence[dict], onset, lookback_hours: float = MAX_POWER_LOOKBACK_HOURS
               ) -> PowerCut | None:
    """The power cut that explains a warming episode starting at `onset`.

    The cut must begin before the onset, within the lookback, and power must
    still have been off at the onset (a cut that ended before the warming began
    did not cause it).
    """
    t = _ts(onset)
    if t is None:
        return None
    best = None
    for cut in power_cuts(rows):
        if cut.off_at > t + timedelta(minutes=1):
            continue
        if (t - cut.off_at).total_seconds() / 3600.0 > lookback_hours:
            continue
        if cut.on_at is not None and cut.on_at < t:
            continue
        if best is None or cut.off_at > best.off_at:
            best = cut
    return best
