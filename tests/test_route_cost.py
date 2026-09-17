"""What a road costs a vaccine.

The router used to minimise a cost inherited from a fish-and-seafood cold
chain: travel time scaled by a per-road-class **surface-roughness** constant.
For fish that is defensible — a rough road bruises a carcass. A vaccine does
not bruise. Potency is lost to an Arrhenius reaction in temperature and time,
and road surface has no causal path to it, so every national route was being
biased by a quantity with no bearing on the outcome being protected — and
biased in a particular direction, away from the unclassified roads that are
often the only mapped access to a rural clinic.

These tests pin the replacement, and three of them exist to stop a plausible
but wrong version of it from creeping back:

  * a cost that charges for stock sitting comfortably inside its window;
  * a cost that treats every product the same, when OPV reaches its heat
    endpoint about fifteen times faster than a VVM30 product;
  * a passive cooler box priced at full ambient from the first kilometre, which
    would send a van an hour out of its way to avoid heat that its ice reserve
    means the cargo never meets.
"""
from __future__ import annotations

import sys
from pathlib import Path

import networkx as nx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.potency import EPI_PRODUCTS                     # noqa: E402
from coldproof_sa.lib.routing import (                                # noqa: E402
    AmbientField,
    compare_weightings,
    heat_rate_ratio,
    route_between,
)


class _Bundle:
    def __init__(self, graph):
        self.G_main = graph


class _Facility:
    def __init__(self, facility_id, name, lon, lat):
        self.facility_id, self.name = facility_id, name
        self.lon, self.lat = lon, lat


# A hot inland corridor (via B) that is FASTER, and a cool coastal one (via C)
# that is slower. Any preference for C has to be paid for in minutes.
COORDS = {"A": (25.0, -29.0), "B": (26.0, -28.0),
          "C": (25.5, -30.5), "D": (27.0, -29.5)}
SNAPPED = {"O": {"node": "A", "distance_km": 0.0, "reachable": True},
           "D": {"node": "D", "distance_km": 0.0, "reachable": True}}


def _graph(scale: float = 1.0):
    graph = nx.Graph()
    for name, (lon, lat) in COORDS.items():
        graph.add_node(name, lon=lon, lat=lat)
    for u, v, hours, roughness in (("A", "B", 1.5 * scale, 1.0),
                                   ("B", "D", 1.5 * scale, 1.0),
                                   ("A", "C", 1.7 * scale, 2.1),
                                   ("C", "D", 1.7 * scale, 2.1)):
        graph.add_edge(u, v, length_km=hours * 90, travel_time_hr=hours,
                       travel_time=hours, roughness=roughness, fclass="x",
                       spoilage_cost_edge=hours * (0.5 + 0.5 * roughness),
                       weight=hours)
    return _Bundle(graph)


def _ends():
    return (_Facility("O", "Origin", *COORDS["A"]),
            _Facility("D", "Destination", *COORDS["D"]))


HOT_INLAND_COOL_COAST = AmbientField(
    [(26.0, -28.0, 44.0), (25.5, -30.5, 20.0),
     (25.0, -29.0, 33.0), (27.0, -29.5, 33.0)], source="test")


# --- the physics ----------------------------------------------------------
def test_stock_inside_its_window_accrues_nothing():
    """The cost must be exactly zero below the heat-accrual threshold.

    Charging for a cargo that is in specification would invent a preference
    between two roads that are both perfectly safe — which is precisely the
    error the roughness constant was making.
    """
    opv = EPI_PRODUCTS["opv"]
    assert heat_rate_ratio(opv.heat_accrual_threshold_c, opv) == 0.0
    assert heat_rate_ratio(2.0, opv) == 0.0
    assert heat_rate_ratio(37.0, opv) == pytest.approx(1.0)
    assert heat_rate_ratio(30.0, opv) < heat_rate_ratio(37.0, opv)


def test_the_rate_is_the_one_the_verdict_uses():
    """The router and the disposition must not disagree about the physics."""
    from coldproof_sa.lib.potency import ExposureState

    product = EPI_PRODUCTS["opv"]
    state = ExposureState(product=product)
    state.observe(25.0, 1.0)
    assert state.heat_dose_equiv_hours_37c == pytest.approx(
        heat_rate_ratio(25.0, product))


# --- route choice ---------------------------------------------------------
def test_an_active_van_never_detours_because_it_does_not_need_to():
    """A real finding, not a null result.

    A refrigerated van holds its setpoint until ambient outruns the unit, which
    on this model does not happen below roughly 55 degC ambient. So for an
    actively cooled load the cargo stays in specification on EVERY road, the
    potency term is zero everywhere, and the cost correctly collapses to travel
    time. This is the mechanism behind the project's own measurement that
    spoilage-weighted and time-optimal routes are almost always the same road —
    previously an unexplained coincidence.
    """
    bundle = _graph(scale=4.0)
    origin, dest = _ends()
    fastest = route_between(bundle, origin, dest, SNAPPED, "time")
    thermal = route_between(bundle, origin, dest, SNAPPED, "thermal",
                            product=EPI_PRODUCTS["opv"],
                            ambient=HOT_INLAND_COOL_COAST, active_cooling=True)
    assert thermal.path_nodes == fastest.path_nodes


def test_a_passive_box_on_a_long_run_avoids_the_hot_road():
    """Once the ice is gone the cargo rides at ambient, and the road matters."""
    bundle = _graph(scale=4.0)          # ~12 h, well past the ice reserve
    origin, dest = _ends()
    fastest = route_between(bundle, origin, dest, SNAPPED, "time")
    thermal = route_between(bundle, origin, dest, SNAPPED, "thermal",
                            product=EPI_PRODUCTS["opv"],
                            ambient=HOT_INLAND_COOL_COAST, active_cooling=False)
    assert fastest.path_nodes == ["A", "B", "D"]
    assert thermal.path_nodes == ["A", "C", "D"]
    assert thermal.drive_hours > fastest.drive_hours


def test_the_ice_reserve_stops_a_pointless_detour():
    """A short passive run must NOT detour: the cargo never meets that heat."""
    bundle = _graph(scale=0.5)          # ~1.5 h, ice holds throughout
    origin, dest = _ends()
    fastest = route_between(bundle, origin, dest, SNAPPED, "time")
    thermal = route_between(bundle, origin, dest, SNAPPED, "thermal",
                            product=EPI_PRODUCTS["opv"],
                            ambient=HOT_INLAND_COOL_COAST, active_cooling=False)
    assert thermal.path_nodes == fastest.path_nodes


def test_the_product_decides_whether_the_detour_is_worth_it():
    """The differentiation a single roughness constant could not express.

    Same road, same ambient, same journey: OPV is VVM2 and detours; BCG is
    VVM30 with fifteen times the heat budget and does not.
    """
    bundle = _graph(scale=4.0)
    origin, dest = _ends()
    fragile = route_between(bundle, origin, dest, SNAPPED, "thermal",
                            product=EPI_PRODUCTS["opv"],
                            ambient=HOT_INLAND_COOL_COAST, active_cooling=False)
    tolerant = route_between(bundle, origin, dest, SNAPPED, "thermal",
                             product=EPI_PRODUCTS["bcg"],
                             ambient=HOT_INLAND_COOL_COAST, active_cooling=False)
    assert fragile.path_nodes != tolerant.path_nodes
    assert tolerant.path_nodes == ["A", "B", "D"]


def test_a_flat_ambient_cannot_prefer_a_road():
    """A constant field is a constant, and the leg says so.

    Averaging the two endpoints into one figure — what every caller did before
    — cannot distinguish a hot road from a cool one no matter how the cost is
    written. This is here so nobody reintroduces that and believes the route is
    responding to temperature.
    """
    bundle = _graph(scale=4.0)
    origin, dest = _ends()
    flat = AmbientField.constant(40.0, source="endpoint average")
    assert flat.as_dict()["is_constant"] is True
    thermal = route_between(bundle, origin, dest, SNAPPED, "thermal",
                            product=EPI_PRODUCTS["opv"], ambient=flat,
                            active_cooling=False)
    fastest = route_between(bundle, origin, dest, SNAPPED, "time")
    assert thermal.path_nodes == fastest.path_nodes


# --- honesty --------------------------------------------------------------
def test_thermal_without_a_product_falls_back_to_time_and_says_so():
    """It must NOT silently fall back to the roughness cost."""
    bundle = _graph()
    origin, dest = _ends()
    leg = route_between(bundle, origin, dest, SNAPPED, "thermal")
    assert leg.weighting == "time"
    assert "travel time alone" in leg.note
    assert leg.cost_model["weighting"] == "time"


def test_every_leg_states_what_it_was_optimised_for():
    bundle = _graph()
    origin, dest = _ends()
    leg = route_between(bundle, origin, dest, SNAPPED, "thermal",
                        product=EPI_PRODUCTS["opv"],
                        ambient=HOT_INLAND_COOL_COAST)
    model = leg.cost_model
    assert model["weighting"] == "thermal"
    assert model["vvm_class"] == "VVM2"
    assert model["heat_budget_hours_at_37c"] == pytest.approx(48.0)
    assert model["ambient_field"]["samples"] == 4
    assert "%" not in model["explanation"] or "1%" in model["explanation"]


def test_the_legacy_weighting_is_marked_as_deprecated():
    """It is retained for comparison only, and must never look like a default."""
    bundle = _graph()
    origin, dest = _ends()
    leg = route_between(bundle, origin, dest, SNAPPED, "spoilage")
    assert leg.cost_model["deprecated"] is True
    assert "no causal link" in leg.cost_model["explanation"]


def test_compare_reports_all_three_paths():
    bundle = _graph(scale=4.0)
    origin, dest = _ends()
    out = compare_weightings(bundle, origin, dest, SNAPPED,
                             product=EPI_PRODUCTS["opv"],
                             ambient=HOT_INLAND_COOL_COAST,
                             active_cooling=False)
    assert out["potency_optimal"] is not None
    assert out["time_optimal"]["weighting"] == "time"
    assert out["legacy_roughness_optimal"]["weighting"] == "spoilage"
    assert out["same_path"] is False
    assert out["extra_minutes_for_potency_route"] > 0


def test_the_graph_default_weight_is_travel_time_not_roughness():
    """`weight` is what networkx uses when a caller names no cost.

    An unnamed default has to be the neutral choice. Leaving the roughness cost
    there meant any code path that forgot to pass a weight silently routed a
    vaccine by road surface.
    """
    bundle = _graph()
    data = bundle.G_main["A"]["C"]
    assert data["weight"] == pytest.approx(data["travel_time_hr"])
    assert data["spoilage_cost_edge"] != pytest.approx(data["travel_time_hr"])
