"""Making the route fast without changing which route it is.

Evaluating a national trip was timing out at twenty seconds. The cause was the
cost function: pricing an edge by the heat the cargo takes on there means a
Python callable runs on every edge relaxation, and on a 1.6 million node graph
that is tens of seconds of function calls.

Two changes fixed it, and the whole point of this file is that neither of them
is allowed to change the answer.

  * **The heat term is usually zero, and we can know that in advance.**
    Interpolation cannot produce a temperature outside the sampled range, so
    the hottest the cargo gets anywhere on the route is the hottest sample. A
    refrigerated van holds under 7 degC at 45 degC outside, which is below the
    8 degC accrual threshold, so the rate is exactly zero on every edge and the
    cost reduces to travel time. Detecting that lets the search use the plain
    travel-time weight, which is about three times faster and provably the same
    path. A passive cooler box in real heat is not flat, and must still pay for
    the full cost function.

  * **The same trip twice is the same route.** A demonstration is a handful of
    pairs pressed repeatedly.

A* is not here on purpose. It was built, measured against Dijkstra on a road
shaped graph, and came out slower; `_shortest_path` carries the numbers.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import networkx as nx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.potency import EPI_PRODUCTS                      # noqa: E402
from coldproof_sa.lib.routing import (                                 # noqa: E402
    AmbientField,
    _ROUTE_CACHE,
    clear_route_cache,
    route_between,
    thermal_cost_is_flat,
    thermal_edge_cost,
)

HEXA = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
OPV = EPI_PRODUCTS["opv"]

MILD = AmbientField([(25.0, -29.0, 26.0), (25.3, -28.7, 31.0)], source="test")
FIERCE = AmbientField([(25.0, -29.0, 44.0), (25.3, -28.7, 47.0)], source="test")


class _Bundle:
    def __init__(self, graph):
        self.G_main = graph
        self.meta = {"snap_tolerance_m": 150.0}


# One bundle for the whole file, because the cache is keyed per graph and a
# fresh bundle per call would be a different graph as far as the cache is
# concerned, which is exactly the behaviour these tests are checking.
BUNDLE = None


class _Facility:
    def __init__(self, facility_id, name, lon, lat):
        self.facility_id, self.name = facility_id, name
        self.lon, self.lat = lon, lat


def _mesh(side: int = 60):
    """A small road-shaped graph. Big enough that a cache hit is visibly
    different from a search, small enough to run in a test suite."""
    import random
    rng = random.Random(4)
    graph = nx.Graph()
    for i in range(side):
        for j in range(side):
            graph.add_node((i, j), lon=25.0 + i * 0.004, lat=-29.0 + j * 0.004)
    for i in range(side):
        for j in range(side):
            for di, dj in ((1, 0), (0, 1)):
                other = (i + di, j + dj)
                if other in graph:
                    hours = 0.004 + rng.random() * 0.003
                    graph.add_edge((i, j), other, travel_time_hr=hours,
                                   length_km=hours * 90, weight=hours,
                                   maxspeed=90.0, fclass="trunk",
                                   spoilage_cost_edge=hours)
    return graph


SIDE = 60
GRAPH = _mesh(SIDE)
ORIGIN = _Facility("O", "Origin", 25.0, -29.0)
DEST = _Facility("D", "Destination",
                 25.0 + (SIDE - 1) * 0.004, -29.0 + (SIDE - 1) * 0.004)
SNAPPED = {"O": {"node": (0, 0), "distance_km": 0.0, "reachable": True},
           "D": {"node": (SIDE - 1, SIDE - 1), "distance_km": 0.0,
                 "reachable": True}}


@pytest.fixture(autouse=True)
def _fresh_cache():
    clear_route_cache()
    yield
    clear_route_cache()


def _route(product=HEXA, ambient=MILD, active_cooling=True):
    global BUNDLE
    if BUNDLE is None:
        BUNDLE = _Bundle(GRAPH)
    return route_between(BUNDLE, ORIGIN, DEST, SNAPPED, "thermal",
                         product=product, ambient=ambient,
                         active_cooling=active_cooling)


# --- knowing the cost is flat ---------------------------------------------
def test_a_refrigerated_van_is_flat_at_any_realistic_ambient():
    """The reason this optimisation is worth having: it is the normal case."""
    for hottest in (20.0, 30.0, 40.0, 45.0):
        field = AmbientField([(25.0, -29.0, hottest - 4), (25.3, -28.7, hottest)],
                             source="test")
        assert thermal_cost_is_flat(HEXA, field, active_cooling=True)
        assert thermal_cost_is_flat(OPV, field, active_cooling=True)


def test_a_passive_box_in_real_heat_is_not_flat():
    """And must therefore still pay for the full cost function. If this ever
    returns True the optimisation has eaten the feature."""
    assert not thermal_cost_is_flat(OPV, FIERCE, active_cooling=False)
    assert not thermal_cost_is_flat(HEXA, FIERCE, active_cooling=False)


def test_flatness_is_judged_on_the_hottest_sample_not_the_average():
    """A route that is cool at both ends and fierce in the middle is not flat.
    Averaging would say it is, and the van would be routed as though the middle
    did not exist."""
    spiky = AmbientField([(25.0, -29.0, 10.0), (25.15, -28.85, 48.0),
                          (25.3, -28.7, 10.0)], source="test")
    assert not thermal_cost_is_flat(OPV, spiky, active_cooling=False)


def test_a_bare_number_is_accepted_as_well_as_a_field():
    assert thermal_cost_is_flat(HEXA, 25.0, active_cooling=True)
    assert not thermal_cost_is_flat(OPV, 48.0, active_cooling=False)


def test_anything_it_cannot_read_is_treated_as_not_flat():
    """Conservative by construction: the doubt costs time, never accuracy."""
    assert not thermal_cost_is_flat(HEXA, object(), active_cooling=True)


# --- the answer does not change -------------------------------------------
def test_the_fast_path_returns_the_route_the_cost_function_would_have():
    """The only thing that makes the shortcut legitimate."""
    leg = _route()
    reference = nx.shortest_path(
        GRAPH, (0, 0), (SIDE - 1, SIDE - 1),
        weight=thermal_edge_cost(BUNDLE, HEXA, MILD,
                                 active_cooling=True, journey_hours=3.0))
    assert leg.path_nodes == reference


def test_a_passive_box_still_gets_the_heat_priced_route():
    """The expensive path is still there, and still runs when it is needed."""
    leg = _route(product=OPV, ambient=FIERCE, active_cooling=False)
    assert leg.path_nodes
    assert leg.method == "road"
    # It did not take the flat shortcut, so the cost model is the thermal one.
    assert leg.weighting == "thermal"


# --- the cache -------------------------------------------------------------
def test_the_same_trip_twice_is_not_searched_twice():
    clear_route_cache()
    first = _route()
    assert len(_ROUTE_CACHE) == 1
    started = time.perf_counter()
    second = _route()
    elapsed = time.perf_counter() - started
    assert second.path_nodes == first.path_nodes
    assert len(_ROUTE_CACHE) == 1
    assert elapsed < 0.05, "a cache hit should not be searching the graph"


def test_a_different_ambient_is_a_different_route_question():
    """Two fields that price edges differently must not share an answer."""
    clear_route_cache()
    _route(product=OPV, ambient=MILD, active_cooling=False)
    _route(product=OPV, ambient=FIERCE, active_cooling=False)
    assert len(_ROUTE_CACHE) == 2


def test_a_different_product_is_a_different_route_question():
    clear_route_cache()
    _route(product=OPV, ambient=FIERCE, active_cooling=False)
    _route(product=HEXA, ambient=FIERCE, active_cooling=False)
    assert len(_ROUTE_CACHE) == 2


def test_cooling_is_part_of_the_question():
    clear_route_cache()
    _route(product=OPV, ambient=FIERCE, active_cooling=False)
    _route(product=OPV, ambient=FIERCE, active_cooling=True)
    assert len(_ROUTE_CACHE) == 2


def test_the_cache_is_bounded():
    """It is a cache, not a store. A national path is a long list of node ids
    and an unbounded dict of them is a memory leak with a demo attached."""
    clear_route_cache()
    from coldproof_sa.lib.routing import _ROUTE_CACHE_LIMIT
    for degree in range(_ROUTE_CACHE_LIMIT + 20):
        field = AmbientField([(25.0, -29.0, 20.0 + degree * 0.01),
                              (25.3, -28.7, 24.0)], source="test")
        _route(ambient=field)
    assert len(_ROUTE_CACHE) <= _ROUTE_CACHE_LIMIT


def test_clearing_the_cache_empties_it():
    """Called when the graph reloads. A path cached against a graph that is no
    longer loaded is plausible and wrong, which is the worst kind of stale."""
    clear_route_cache()
    _route()
    assert _ROUTE_CACHE
    clear_route_cache()
    assert not _ROUTE_CACHE
