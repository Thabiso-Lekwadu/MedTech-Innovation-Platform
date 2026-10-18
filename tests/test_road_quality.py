"""Road quality estimate (from map data): examples and properties.

Properties, over thousands of seeded random routes:
  * the Overall Road Condition is always within [0, 100] and confidence and
    unknown_share within [0, 1];
  * the score never improves when any segment gets worse;
  * a route with more unknown segments never gets a higher confidence;
  * missing tags are never scored as good;
  * the journey effect never shrinks as the road gets worse.
"""
from __future__ import annotations

import random

import networkx as nx

from coldproof_sa.lib import road_quality as rq

CLASSES = list(rq.CLASS_PRIOR) + [c + "_link" for c in ("motorway", "trunk", "primary")] + [None, "weird"]
SURFACES = list(rq.SURFACE_SEVERITY) + [None, None, None, "unheard-of"]
SMOOTH = list(rq.SMOOTHNESS_SEVERITY) + [None, None]
TRACK = list(rq.TRACKTYPE_SEVERITY) + [None, None, None]
N = 3000


def _seg(rng, **over):
    base = dict(length_km=rng.uniform(0.05, 40.0), highway=rng.choice(CLASSES),
                maxspeed_kmh=rng.choice([None, None, 60.0, 100.0, 120.0]),
                surface=rng.choice(SURFACES), smoothness=rng.choice(SMOOTH),
                tracktype=rng.choice(TRACK))
    base.update(over)
    return rq.RoadSegment(**base)


def _route(rng):
    return [_seg(rng) for _ in range(rng.randint(1, 25))]


# --- examples ---------------------------------------------------------------
def test_label_and_disclaimer_never_claim_live_conditions():
    out = rq.score_route([rq.RoadSegment(10, "primary")])
    assert out["label"] == "Road quality estimate (from map data)"
    text = (out["label"] + out["disclaimer"] + out["note"]).lower()
    assert "live" not in text and "real-time" not in text
    assert "closures" in out["disclaimer"] and "traffic" in out["disclaimer"]


def test_unknown_surface_is_never_good():
    known_good = rq.score_route([rq.RoadSegment(10, "motorway", surface="asphalt")])
    unknown = rq.score_route([rq.RoadSegment(10, "motorway")])
    assert unknown["score"] < known_good["score"]
    assert unknown["unknown_share"] == 1.0 and known_good["unknown_share"] == 0.0
    assert unknown["confidence"] < known_good["confidence"]


def test_this_projects_map_data_scores_on_class_alone_with_low_confidence():
    """The Geofabrik extract carries fclass and maxspeed only (no surface,
    smoothness or tracktype), which is what the graph's edges hold."""
    out = rq.score_route([rq.RoadSegment(50, "trunk", maxspeed_kmh=120.0),
                          rq.RoadSegment(20, "unclassified")])
    assert out["unknown_share"] == 1.0
    assert out["confidence"] <= 0.35
    assert "surface, smoothness, tracktype" in out["note"]


def test_straight_line_leg_has_no_map_data():
    out = rq.score_route([], estimated_length_km=120)
    assert out["map_data"] is False and out["confidence"] == 0.0
    assert out["unknown_share"] == 1.0 and 0 <= out["score"] <= 100


def test_segments_come_from_the_graphs_own_edge_tags():
    g = nx.Graph()
    g.add_edge(1, 2, length_km=3.0, fclass="primary", maxspeed=100.0, speed_source="observed")
    g.add_edge(2, 3, length_km=2.0, fclass="tertiary", maxspeed=65.0, speed_source="default_by_class")
    segs = rq.segments_from_path(g, [1, 2, 3])
    assert [s.highway for s in segs] == ["primary", "tertiary"]
    assert segs[0].maxspeed_kmh == 100.0 and segs[1].maxspeed_kmh is None   # default != mapped
    assert all(s.surface is None for s in segs)


# --- properties ---------------------------------------------------------------
def test_property_bounds():
    rng = random.Random(1)
    for _ in range(N):
        out = rq.score_route(_route(rng))
        assert 0.0 <= out["score"] <= 100.0
        assert 0.0 <= out["confidence"] <= 1.0
        assert 0.0 <= out["unknown_share"] <= 1.0
        assert out["band"] in ("good", "fair", "poor", "very poor")


def _worse(rng, seg):
    """The same segment with one tag made strictly no better."""
    choice = rng.randrange(4)
    if choice == 0 and seg.surface in rq.SURFACE_SEVERITY:
        cur = rq.SURFACE_SEVERITY[seg.surface]
        opts = [k for k, v in rq.SURFACE_SEVERITY.items() if v >= cur]
        return rq.RoadSegment(seg.length_km, seg.highway, seg.maxspeed_kmh, rng.choice(opts),
                              seg.smoothness, seg.tracktype)
    if choice == 1 and seg.smoothness in rq.SMOOTHNESS_SEVERITY:
        cur = rq.SMOOTHNESS_SEVERITY[seg.smoothness]
        opts = [k for k, v in rq.SMOOTHNESS_SEVERITY.items() if v >= cur]
        return rq.RoadSegment(seg.length_km, seg.highway, seg.maxspeed_kmh, seg.surface,
                              rng.choice(opts), seg.tracktype)
    if choice == 2 and seg.highway in rq.CLASS_PRIOR:
        cur = rq.CLASS_PRIOR[seg.highway]
        opts = [k for k, v in rq.CLASS_PRIOR.items() if v >= cur]
        return rq.RoadSegment(seg.length_km, rng.choice(opts), seg.maxspeed_kmh, seg.surface,
                              seg.smoothness, seg.tracktype)
    # add a bad condition tag where there was none
    return rq.RoadSegment(seg.length_km, seg.highway, seg.maxspeed_kmh,
                          seg.surface or "mud", seg.smoothness, seg.tracktype) \
        if seg.surface is None and any((seg.smoothness, seg.tracktype)) is False else seg


def test_property_score_never_improves_when_a_segment_gets_worse():
    rng = random.Random(2)
    for _ in range(N):
        route = _route(rng)
        before = rq.score_route(route)["score"]
        i = rng.randrange(len(route))
        worse = list(route)
        worse[i] = _worse(rng, route[i])
        assert rq.segment_assessment(worse[i])["severity"] >= rq.segment_assessment(route[i])["severity"] - 1e-12
        assert rq.score_route(worse)["score"] <= before + 1e-9


def test_property_more_unknown_segments_never_more_confidence():
    rng = random.Random(3)
    for _ in range(N):
        route = _route(rng)
        before = rq.score_route(route)
        i = rng.randrange(len(route))
        s = route[i]
        stripped = list(route)
        stripped[i] = rq.RoadSegment(s.length_km, s.highway, s.maxspeed_kmh)   # condition unknown
        after = rq.score_route(stripped)
        assert after["unknown_share"] >= before["unknown_share"] - 1e-9
        if after["unknown_share"] > before["unknown_share"] + 1e-9:
            assert after["confidence"] < before["confidence"] + 1e-9
        assert after["confidence"] <= before["confidence"] + 1e-9


def test_property_journey_effect_never_shrinks_as_road_gets_worse():
    rng = random.Random(4)
    for _ in range(N):
        drive = rng.uniform(0.1, 12)
        c = rng.uniform(0, 1)
        s1 = rng.uniform(0, 100)
        s2 = rng.uniform(0, s1)
        e1 = rq.journey_effect({"score": s1, "confidence": c, "unknown_share": 0.5, "band": "x"}, drive)
        e2 = rq.journey_effect({"score": s2, "confidence": c, "unknown_share": 0.5, "band": "x"}, drive)
        assert 0.0 <= e1["extra_stop_hours"] <= drive * rq.MAX_SLOWDOWN_FRACTION + 1e-9
        assert e2["extra_stop_hours"] >= e1["extra_stop_hours"] - 1e-9
