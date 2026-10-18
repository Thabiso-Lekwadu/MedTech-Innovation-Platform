"""Road quality estimate (from map data).

## What this is, and what it is not

OpenStreetMap is static map data. It records what a road IS (its class, and,
where somebody mapped it, its surface, smoothness and track grade). It records
nothing about what a road is like TODAY: no closures, no potholes, no
accidents, no traffic, no washed-out drift. Nothing in this module, and
nothing that shows its output, may claim or imply live road conditions. Its
label is fixed: **"Road quality estimate (from map data)"**.

## Which tags exist in this project

The road graph is built from the Geofabrik `south-africa-latest-free` shapefile
extract (`lib/road_network.py`). That extract carries `fclass` (the highway
class) and `maxspeed`, and **does not carry `surface`, `smoothness` or
`tracktype`**. Every graph edge keeps `fclass`, `maxspeed` and `speed_source`
("observed" when the maxspeed tag was mapped, "default_by_class" when not).
This module reads those, and reads `surface`, `smoothness` and `tracktype` if
an edge ever carries them. Today none does, so every segment's condition is
"unknown", the score leans on the highway class plus an unknown-condition
penalty, and the confidence says so.

## The formula (bounded, monotone, explainable)

For each route segment i with length L_i (km):

    class prior   p_i  from the highway class (table CLASS_PRIOR), or 0.5 if
                       the class itself is unknown
    condition     c_i  = max of the surface, smoothness and tracktype
                       severities that are KNOWN (tables below), or None

    severity  s_i = max(p_i, c_i)                     if c_i is known
              s_i = min(1, p_i + UNKNOWN_PENALTY)     if it is not

    Overall Road Condition  S = 100 * (1 - sum(L_i * s_i) / sum(L_i))

Every severity is in [0, 1], so S is in [0, 100]. S cannot rise when any
segment's severity rises, because it is a length-weighted mean of (1 - s_i).
An unknown condition always costs UNKNOWN_PENALTY: missing tags are never
read as good.

Confidence, in [0, 1], is the length-weighted evidence per segment:

    k_i = 0.25 * [class known] + 0.10 * [maxspeed mapped]
          + 0.65 * (1.0 if surface known, else 0.6 if smoothness or
                    tracktype known, else 0)
    C   = sum(L_i * k_i) / sum(L_i)

A segment with no condition tag has k_i <= 0.35, and one with any condition
tag has k_i >= 0.39, so a route with more unknown segments can never report a
higher confidence. `unknown_share` is the length share of segments whose
condition is unknown.

A route with no segments (a flagged straight-line estimate) has no map data at
all: S is computed as if every kilometre were an unknown unclassified road,
confidence is 0 and unknown_share is 1.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

LABEL = "Road quality estimate (from map data)"
DISCLAIMER = ("Estimated from OpenStreetMap map data, which is static. It does "
              "not include road closures, potholes, accidents, roadworks or "
              "traffic.")

# Highway class -> prior severity. Higher-order roads are almost always sealed
# and maintained; an unclassified rural road frequently is not.
CLASS_PRIOR: dict[str, float] = {
    "motorway": 0.00, "trunk": 0.05, "primary": 0.10, "secondary": 0.20,
    "tertiary": 0.35, "unclassified": 0.55, "residential": 0.45,
    "living_street": 0.45, "service": 0.50, "track": 0.80,
}
UNKNOWN_CLASS_PRIOR = 0.50
UNKNOWN_PENALTY = 0.15

SURFACE_SEVERITY: dict[str, float] = {
    "paved": 0.0, "asphalt": 0.0, "concrete": 0.0, "concrete:plates": 0.05,
    "concrete:lanes": 0.1, "chipseal": 0.1, "paving_stones": 0.25, "sett": 0.25,
    "cobblestone": 0.3, "unhewn_cobblestone": 0.4, "metal": 0.2, "wood": 0.3,
    "compacted": 0.45, "fine_gravel": 0.45, "gravel": 0.65, "pebblestone": 0.65,
    "unpaved": 0.65, "dirt": 0.85, "earth": 0.85, "ground": 0.85, "grass": 0.9,
    "sand": 0.9, "mud": 0.95,
}
SMOOTHNESS_SEVERITY: dict[str, float] = {
    "excellent": 0.0, "good": 0.1, "intermediate": 0.3, "bad": 0.55,
    "very_bad": 0.75, "horrible": 0.9, "very_horrible": 1.0, "impassable": 1.0,
}
TRACKTYPE_SEVERITY: dict[str, float] = {
    "grade1": 0.3, "grade2": 0.5, "grade3": 0.7, "grade4": 0.85, "grade5": 0.95,
}

BANDS: tuple[tuple[float, str], ...] = (
    (80.0, "good"), (60.0, "fair"), (40.0, "poor"), (0.0, "very poor"))

# What the score does to a journey (used by the simulator). A worse road is a
# slower road with more stopping, and stopped time is when a load warms
# fastest (routing.VAN_K_IDLE_PER_HOUR). So the effect is extra stopped time,
# never a direct potency penalty: the project's own physics holds that road
# roughness has no causal path to vaccine potency (road_network.py).
MAX_SLOWDOWN_FRACTION = 0.25          # at S = 0: +25% of drive time, stopped
LOW_CONFIDENCE_MARGIN = 20.0          # S is lowered by up to this much as C -> 0


def _base(fclass: str | None) -> str:
    text = str(fclass or "").strip().lower()
    return text[:-5] if text.endswith("_link") else text


def _lookup(table: dict, value) -> float | None:
    if value is None:
        return None
    key = str(value).strip().lower()
    return table.get(key)


@dataclass(frozen=True)
class RoadSegment:
    length_km: float
    highway: str | None = None
    maxspeed_kmh: float | None = None       # only when the tag was mapped
    surface: str | None = None
    smoothness: str | None = None
    tracktype: str | None = None


def segment_assessment(seg: RoadSegment) -> dict:
    prior = CLASS_PRIOR.get(_base(seg.highway))
    class_known = prior is not None
    prior = prior if class_known else UNKNOWN_CLASS_PRIOR
    surface = _lookup(SURFACE_SEVERITY, seg.surface)
    smooth = _lookup(SMOOTHNESS_SEVERITY, seg.smoothness)
    track = _lookup(TRACKTYPE_SEVERITY, seg.tracktype)
    known_conditions = [v for v in (surface, smooth, track) if v is not None]
    if known_conditions:
        severity = max([prior] + known_conditions)
        condition_known = True
    else:
        severity = min(1.0, prior + UNKNOWN_PENALTY)
        condition_known = False
    maxspeed_known = seg.maxspeed_kmh is not None and seg.maxspeed_kmh > 0
    if surface is not None:
        evidence = 1.0
    elif smooth is not None or track is not None:
        evidence = 0.6
    else:
        evidence = 0.0
    k = 0.25 * class_known + 0.10 * maxspeed_known + 0.65 * evidence
    return {"severity": round(min(1.0, max(0.0, severity)), 6),
            "condition_known": condition_known, "class_known": class_known,
            "evidence": round(min(1.0, max(0.0, k)), 6)}


def band(score: float | None) -> str | None:
    if score is None:
        return None
    for floor, name in BANDS:
        if score >= floor:
            return name
    return BANDS[-1][1]


def score_route(segments: Iterable[RoadSegment], *,
                estimated_length_km: float | None = None) -> dict:
    """The Overall Road Condition for a route, with confidence and coverage."""
    segs = [s for s in segments if s.length_km and s.length_km > 0]
    if not segs:
        length = float(estimated_length_km or 0.0)
        severity = min(1.0, CLASS_PRIOR["unclassified"] + UNKNOWN_PENALTY)
        score = round(100.0 * (1.0 - severity), 1)
        return {
            "label": LABEL, "disclaimer": DISCLAIMER,
            "score": score, "band": band(score), "confidence": 0.0,
            "unknown_share": 1.0, "length_km": round(length, 2),
            "segments": 0, "map_data": False,
            "tags_seen": {"highway": 0.0, "maxspeed": 0.0, "surface": 0.0,
                          "smoothness": 0.0, "tracktype": 0.0},
            "note": ("No road geometry for this leg (straight-line estimate), "
                     "so it is scored as unknown road throughout."),
            "formula": _FORMULA,
        }
    total = sum(s.length_km for s in segs)
    weighted_sev = weighted_k = unknown_len = 0.0
    seen = {"highway": 0.0, "maxspeed": 0.0, "surface": 0.0,
            "smoothness": 0.0, "tracktype": 0.0}
    by_class: dict[str, float] = {}
    for s in segs:
        a = segment_assessment(s)
        weighted_sev += s.length_km * a["severity"]
        weighted_k += s.length_km * a["evidence"]
        if not a["condition_known"]:
            unknown_len += s.length_km
        if a["class_known"]:
            seen["highway"] += s.length_km
        if s.maxspeed_kmh:
            seen["maxspeed"] += s.length_km
        for tag in ("surface", "smoothness", "tracktype"):
            if getattr(s, tag):
                seen[tag] += s.length_km
        key = _base(s.highway) or "unknown"
        by_class[key] = by_class.get(key, 0.0) + s.length_km
    score = round(100.0 * (1.0 - weighted_sev / total), 1)
    score = max(0.0, min(100.0, score))
    confidence = round(max(0.0, min(1.0, weighted_k / total)), 3)
    unknown_share = round(unknown_len / total, 3)
    missing = [t for t in ("surface", "smoothness", "tracktype") if not seen[t]]
    return {
        "label": LABEL, "disclaimer": DISCLAIMER,
        "score": score, "band": band(score), "confidence": confidence,
        "unknown_share": unknown_share, "length_km": round(total, 2),
        "segments": len(segs), "map_data": True,
        "tags_seen": {k: round(v / total, 3) for k, v in seen.items()},
        "road_class_km": {k: round(v, 2) for k, v in
                          sorted(by_class.items(), key=lambda kv: -kv[1])},
        "note": ("Surface condition is unknown on %.0f%% of this route; "
                 "unknown is scored as worse than the road class alone, "
                 "never as good.%s" % (
                     unknown_share * 100,
                     (" The map data in this installation carries no %s tags."
                      % ", ".join(missing)) if missing else "")),
        "formula": _FORMULA,
    }


_FORMULA = ("S = 100 x (1 - sum(length x severity) / sum(length)); severity = "
            "max(class prior, known surface/smoothness/tracktype severity), or "
            "class prior + %.2f when the condition is unknown. Confidence = "
            "length-weighted evidence (class 0.25, maxspeed 0.10, condition "
            "0.65)." % UNKNOWN_PENALTY)


def segments_from_path(graph, path: Sequence) -> list[RoadSegment]:
    """The road segments a routed path uses, from the graph's own edge tags."""
    out: list[RoadSegment] = []
    if graph is None or not path or len(path) < 2:
        return out
    for u, v in zip(path[:-1], path[1:]):
        data = graph.get_edge_data(u, v)
        if not data:
            continue
        speed = data.get("maxspeed")
        mapped = data.get("speed_source") == "observed"
        out.append(RoadSegment(
            length_km=float(data.get("length_km") or 0.0),
            highway=data.get("fclass") or data.get("highway"),
            maxspeed_kmh=float(speed) if (mapped and speed) else None,
            surface=data.get("surface"), smoothness=data.get("smoothness"),
            tracktype=data.get("tracktype")))
    return out


def journey_effect(quality: dict | None, drive_hours: float) -> dict:
    """What the road estimate does to the journey the simulator runs.

    Extra stopped (or crawling) time, from the score lowered by the missing
    confidence: S_low = S - (1 - C) x 20, clipped to [0, 100], and
    extra = drive_hours x 0.25 x (1 - S_low / 100).
    """
    if not quality or quality.get("score") is None or drive_hours <= 0:
        return {"extra_stop_hours": 0.0, "effective_score": None, "reason": None}
    s = float(quality["score"])
    c = float(quality.get("confidence") or 0.0)
    s_low = max(0.0, min(100.0, s - (1.0 - c) * LOW_CONFIDENCE_MARGIN))
    ceiling = drive_hours * MAX_SLOWDOWN_FRACTION
    extra = min(ceiling, round(ceiling * (1.0 - s_low / 100.0), 3))
    reason = ("%s: %.0f/100 (%s), confidence %.2f, %.0f%% of the route of "
              "unknown surface. Planned as %.2f h of extra stopped or slow "
              "time, from a cautious %.0f/100."
              % (LABEL, s, quality.get("band"), c,
                 100 * float(quality.get("unknown_share") or 0), extra, s_low))
    return {"extra_stop_hours": extra, "effective_score": round(s_low, 1),
            "reason": reason}
