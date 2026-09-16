"""Road-name lookup for routes.

The index answers "which road is this point on", and the failure that matters is
not missing a name — it is producing the WRONG one confidently. A map that
labels a route with a road it does not use is worse than one that says "unnamed
road", because the first kind of error is the one a driver acts on. Most of what
follows is about that.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.road_names import (  # noqa: E402
    MAX_MATCH_KM,
    RoadNameIndex,
    reset_index,
)

# A stand-in network: the N2 up the KwaZulu-Natal coast, the R22 heading north
# to Kosi Bay, and a quiet unnamed farm track between them.
N2 = [(30.41 + 0.004 * i, -29.65 + 0.006 * i) for i in range(400)]
R22 = [(32.05, -27.90 + 0.004 * i) for i in range(200)]
FARM = [(31.20 + 0.001 * i, -28.60) for i in range(60)]


def _index(include_distractors: int = 0) -> RoadNameIndex:
    lons, lats, ids = [], [], []
    names, refs, classes = [], [], []

    def add(name, ref, fclass, points):
        slot = len(names)
        names.append(name)
        refs.append(ref)
        classes.append(fclass)
        for lon, lat in points:
            lons.append(lon)
            lats.append(lat)
            ids.append(slot)

    add("National Route 2", "N2", "trunk", N2)
    add("Kosi Bay Road", "R22", "primary", R22)
    add("Farm access", "", "unclassified", FARM)

    if include_distractors:
        rng = np.random.default_rng(11)
        for n in range(include_distractors):
            add("Minor %d" % n, "", "residential",
                [(float(rng.uniform(17, 32)), float(rng.uniform(-34, -23)))
                 for _ in range(100)])

    return RoadNameIndex(np.array(lons, dtype=np.float32),
                         np.array(lats, dtype=np.float32),
                         np.array(ids, dtype=np.int32),
                         names, refs, classes, {"segments": len(lons)})


# --- lookup ----------------------------------------------------------------
def test_a_point_on_a_road_gets_that_road():
    match = _index().nearest(*N2[120])
    assert match.ref == "N2"
    assert match.name == "National Route 2"
    assert match.distance_km < 0.01


def test_a_point_a_few_hundred_metres_off_still_matches():
    """A facility sits off the network and a drawn route is decimated, so an
    exact hit is not the normal case."""
    lon, lat = N2[120]
    match = _index().nearest(lon + 0.003, lat)
    assert match.ref == "N2"
    assert 0.05 < match.distance_km < 0.5


def test_a_point_far_from_any_indexed_road_is_unnamed_not_guessed():
    """The central honesty rule. A nearest-neighbour match is an inference, and
    beyond the threshold it is a bad one — so it is withheld rather than shown
    with a confident label."""
    match = _index().nearest(25.0, -28.0)
    assert match.name is None
    assert match.ref is None
    assert match.distance_km is None
    assert match.label == "unnamed road"


def test_the_match_radius_is_enforced():
    lon, lat = N2[200]
    far = _index().nearest(lon + 0.05, lat, max_km=0.5)   # ~5 km away
    assert far.name is None
    near = _index().nearest(lon + 0.05, lat, max_km=20.0)
    assert near.ref == "N2"
    assert near.distance_km > 0.5


def test_distractors_do_not_win():
    """The grid must not let a random nearby residential stub outrank the trunk
    road the route is actually on."""
    with_noise = _index(include_distractors=200)
    for i in (10, 100, 250, 399):
        assert with_noise.nearest(*N2[i]).ref == "N2", i


def test_the_label_prefers_the_reference_number():
    """"N2" is what the sign says. "National Route 2" is not."""
    index = _index()
    assert index.nearest(*N2[10]).label.startswith("N2")
    # A road with a name and no reference falls back to the name.
    assert index.nearest(*FARM[30]).label == "Farm access"


def test_every_match_carries_its_distance():
    """So a caller can decide how much to trust it, rather than being handed a
    bare string."""
    match = _index().nearest(*N2[50])
    payload = match.as_dict()
    assert set(payload) >= {"name", "ref", "fclass", "distance_km", "label"}
    assert payload["distance_km"] is not None


# --- itinerary -------------------------------------------------------------
def test_a_route_becomes_an_ordered_list_of_roads():
    route = N2[::8] + R22[::8]
    legs = _index().itinerary(route)
    labels = [leg["label"] for leg in legs]
    assert labels[0].startswith("N2")
    assert any(label.startswith("R22") for label in labels)
    assert all(leg["distance_km"] > 0 for leg in legs)


def test_consecutive_points_on_one_road_collapse_into_one_leg():
    """400 per-point matches have to become "N2 for 210 km" or the panel is
    unreadable."""
    legs = _index().itinerary(N2)
    assert len(legs) == 1
    assert legs[0]["label"].startswith("N2")
    assert legs[0]["points"] == len(N2)


def test_a_momentary_side_road_is_folded_away():
    """A single mis-matched vertex at a junction is a nearest-neighbour
    artefact, not a turn anybody makes.

    Constructed the way it actually happens: a contiguous run of N2 vertices
    with a side street indexed a few dozen metres from ONE of them, so that
    vertex matches the side street while its neighbours match the N2. (An
    earlier version of this test spliced a point from a road 100 km away, which
    is not an artefact — it is a teleport, and the leg was correctly NOT folded
    because it genuinely covered 100 km.)
    """
    lons, lats, ids = [], [], []
    names, refs, classes = [], [], []

    def add(name, ref, fclass, points):
        slot = len(names)
        names.append(name)
        refs.append(ref)
        classes.append(fclass)
        for lon, lat in points:
            lons.append(lon)
            lats.append(lat)
            ids.append(slot)

    add("National Route 2", "N2", "trunk", N2)

    # The ROUTE is offset from the index by ~40 m, which is the realistic case:
    # route vertices come from the graph's clustered coordinates and do not
    # coincide with the name index's segment midpoints. (Without the offset a
    # route vertex sits exactly on its own index point at distance zero, and
    # nothing can out-compete that — which is why the first attempt at this
    # test could not construct the artefact at all.)
    route = [(lon + 0.0004, lat) for lon, lat in N2[:60]]

    # Mill Street indexed ~10 m from route[25]: closer than the N2's own
    # midpoint, so that one vertex mis-matches while its neighbours do not.
    junction_lon, junction_lat = route[25]
    add("Mill Street", "", "residential",
        [(junction_lon + 0.0001 * i, junction_lat + 0.0001) for i in range(3)])

    index = RoadNameIndex(np.array(lons, dtype=np.float32),
                          np.array(lats, dtype=np.float32),
                          np.array(ids, dtype=np.int32),
                          names, refs, classes)

    # The artefact is real: that one vertex does match the side street.
    assert index.nearest(*route[25]).name == "Mill Street"
    assert index.nearest(*route[24]).ref == "N2"
    assert index.nearest(*route[26]).ref == "N2"
    unfolded = index.itinerary(route, min_km=0.0)
    assert len(unfolded) == 3, [leg["label"] for leg in unfolded]

    folded = index.itinerary(route, min_km=5.0)
    assert len(folded) == 1, [leg["label"] for leg in folded]
    assert folded[0]["label"].startswith("N2")
    assert folded[0]["points"] == len(route)


def test_distance_is_measured_along_the_route_not_counted_in_points():
    """Vertices are dense in towns and sparse on a national route, so counting
    them would put the distance in the wrong place."""
    legs = _index().itinerary(N2[::10])
    assert legs[0]["distance_km"] > 100
    # Sanity: the coast run here is a few hundred km, not a few thousand.
    assert legs[0]["distance_km"] < 1000


def test_annotate_returns_one_entry_per_point():
    route = N2[::20]
    matched = _index().annotate(route)
    assert len(matched) == len(route)
    assert all("label" in m for m in matched)


# --- persistence and absence ----------------------------------------------
def test_the_index_round_trips_through_disk(tmp_path):
    original = _index(include_distractors=20)
    target = original.save(tmp_path / "road_names.npz")
    assert target.exists()

    restored = RoadNameIndex.load(target)
    assert restored is not None
    assert restored.size == original.size
    assert restored.nearest(*N2[77]).ref == "N2"
    assert restored.meta.get("segments") == original.meta.get("segments")


def test_a_missing_index_is_a_normal_state_not_an_error(tmp_path):
    """The system routes perfectly well without road names. A cosmetic layer
    being absent must never stop a route being drawn."""
    assert RoadNameIndex.load(tmp_path / "never_built.npz") is None


def test_an_unreadable_index_degrades_rather_than_raising(tmp_path):
    corrupt = tmp_path / "road_names.npz"
    corrupt.write_bytes(b"this is not an npz file")
    assert RoadNameIndex.load(corrupt) is None


def test_an_empty_index_answers_unnamed_rather_than_crashing():
    empty = RoadNameIndex(np.array([], dtype=np.float32),
                          np.array([], dtype=np.float32),
                          np.array([], dtype=np.int32), [], [], [])
    assert empty.size == 0
    assert empty.nearest(30.0, -29.0).name is None
    assert empty.itinerary([(30.0, -29.0), (30.1, -29.1)])


def test_the_process_wide_index_reports_absence_once(tmp_path):
    reset_index()
    try:
        from coldproof_sa.lib import road_names

        assert road_names.index(tmp_path / "absent.npz") is None
        # Second call must not retry the read; absence is cached.
        assert road_names.index(tmp_path / "absent.npz") is None
    finally:
        reset_index()


# --- performance -----------------------------------------------------------
def test_lookup_is_fast_enough_to_run_per_request():
    """A national route is a few thousand vertices and this runs inside a web
    request, so a linear scan over 1.6 million segments is not an option. The
    grid is the reason this test can exist."""
    import time

    index = _index(include_distractors=400)      # ~40,700 segments
    route = N2[::4] + R22[::4]
    start = time.perf_counter()
    for _ in range(5):
        index.annotate(route)
    per_point = (time.perf_counter() - start) / (5 * len(route))
    assert per_point < 0.002, "%.4f ms per point" % (per_point * 1000)
