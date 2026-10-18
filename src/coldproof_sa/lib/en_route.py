"""Where a consignment has travelled, as a list of places, for weather matching.

A tracker reports coordinates. A SAWS warning names municipalities and towns,
never coordinates. So the track is turned into the sequence of PLACES it
passed: each fix is resolved to the nearest registered facility within
`max_km` (a facility's name and configured areas are what warnings match on),
and consecutive fixes at the same place are merged into one stretch.

Pure: no I/O, no clock. The service supplies the fixes, the place resolver and
the scope test.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Iterable

NO_TRACKER_DATA = "no_tracker_data"
NO_VEHICLE = "no_vehicle_assigned"
TRACKED = "tracked"


@dataclass(frozen=True)
class Fix:
    lon: float
    lat: float
    epoch: float


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


def segment_track(fixes: Iterable[Fix],
                  resolve: Callable[[float, float], tuple[str, object] | None],
                  in_scope: Callable[[float, float], bool],
                  max_points: int = 400) -> dict:
    """Stretches of the track by place.

    `resolve(lon, lat)` returns `(label, place)` or None (nowhere named nearby).
    `in_scope(lon, lat)` says whether a fix may be shown at all; fixes outside
    the deployment's city are counted, never returned.
    """
    pts = sorted(fixes, key=lambda f: f.epoch)
    if len(pts) > max_points:
        stride = len(pts) / float(max_points)
        pts = [pts[int(i * stride)] for i in range(max_points - 1)] + [pts[-1]]
    stretches: list[dict] = []
    hidden = 0
    for f in pts:
        if not in_scope(f.lon, f.lat):
            hidden += 1
            continue
        hit = resolve(f.lon, f.lat)
        label = hit[0] if hit else "Between named places"
        place = hit[1] if hit else None
        if stretches and stretches[-1]["label"] == label:
            s = stretches[-1]
            s["to"] = _iso(f.epoch)
            s["fixes"] += 1
            s["last"] = [round(f.lon, 5), round(f.lat, 5)]
        else:
            stretches.append({"label": label, "place": place,
                              "from": _iso(f.epoch), "to": _iso(f.epoch),
                              "fixes": 1, "first": [round(f.lon, 5), round(f.lat, 5)],
                              "last": [round(f.lon, 5), round(f.lat, 5)]})
    return {"stretches": stretches, "fixes_used": sum(s["fixes"] for s in stretches),
            "fixes_outside_scope": hidden}
