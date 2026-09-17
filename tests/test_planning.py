"""Priority ranking, mixed-load consignments, and planning a future trip.

Three features that share one property: each replaces a place where the system
used to answer a simpler question than the one being asked.

* The monitor listed appliances in register order — fine with three, useless
  with thirty.
* A consignment was evaluated as one product, when a van carries four with
  wildly different tolerances.
* Transport was always evaluated for "now", when the decision being made is
  "which day next week".
"""
from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.facilities import Facility           # noqa: E402
from coldproof_sa.lib.potency import EPI_PRODUCTS          # noqa: E402
from coldproof_sa.lib.priority import (                    # noqa: E402
    assess_appliance,
    fleet_summary,
    rank_appliances,
)
from coldproof_sa.lib.routing import (                     # noqa: E402
    COOLER_BOX_LATENT_HOURS,
    cooler_box_reserve_hours,
    evaluate_route,
    route_between,
)
from coldproof_sa.lib.trip_planner import (                # noqa: E402
    CONDITIONS,
    condition,
    evaluate_consignment,
    normalise_lines,
    plan_departures,
    plan_summary,
)
from coldproof_sa.lib.weather_engine import (              # noqa: E402
    _climatology_hourly,
    ambient_lookup_from_forecast,
    forecast_summary,
)

ORIGIN = Facility("DEP-KZN-01", "KZN Depot", 30.413, -29.658, "depot",
                  "KwaZulu-Natal", "seed")
DEST = Facility("CLIN-KZN-01", "Jozini Clinic", 32.056, -27.430, "clinic",
                "KwaZulu-Natal", "seed")


def _leg():
    return route_between(None, ORIGIN, DEST, None, "spoilage")


def _asset(asset_id, **overrides):
    base = {
        "asset_id": asset_id, "facility_id": "C1", "last_temp_c": 5.0,
        "doses": 100, "disposition": "usable", "sensor_fresh": True,
        "minutes_to_limit": 900.0, "limits": {"lower_c": 2.0, "upper_c": 8.0},
        "exposure": {}, "calibration": {"field_calibrated": True},
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Priority
# ---------------------------------------------------------------------------
def test_a_large_comfortable_load_does_not_outrank_a_small_urgent_one():
    """The reason this is tiers and not a weighted score.

    A weighted sum lets consequence outrank danger: six thousand doses sitting
    at 5 °C float above a small load twelve minutes from a limit. Lexicographic
    ordering cannot do that.
    """
    ranked = rank_appliances([
        _asset("BIG-AND-FINE", doses=6000, minutes_to_limit=2100),
        _asset("SMALL-AND-DOOMED", doses=120, minutes_to_limit=12),
    ])
    assert [entry["asset_id"] for entry in ranked] == [
        "SMALL-AND-DOOMED", "BIG-AND-FINE"]


def test_already_damaged_stock_ranks_above_stock_about_to_be():
    ranked = rank_appliances([
        _asset("WARMING", minutes_to_limit=8),
        _asset("FROZEN", disposition="discard", last_temp_c=-3.0,
               minutes_to_limit=0.0,
               exposure={"freeze_event": True,
                         "minutes_below_freeze_point": 140}),
    ])
    assert ranked[0]["asset_id"] == "FROZEN"
    assert ranked[0]["tier_key"] == "act_now"


def test_an_unmonitored_appliance_is_a_finding_not_a_clean_bill():
    """"We cannot see this one" must surface, not sit at the bottom of a green
    list looking like everything is fine."""
    entry = assess_appliance(_asset("NO-PROBE", last_temp_c=None,
                                    sensor_fresh=False,
                                    minutes_to_limit=None))
    assert entry["tier_key"] == "watch"
    assert entry["reporting"] is False
    assert any("No probe" in reason for reason in entry["reasons"])


def test_a_device_alarm_is_distinguished_from_a_product_risk():
    """A reading inside the product's window but outside the appliance's own
    band is a finding about the UNIT. Conflating the two is how a failing
    thermostat hides behind a wide label."""
    entry = assess_appliance(_asset(
        "THERMOSTAT", last_temp_c=7.4, minutes_to_limit=300,
        device_alarm="above this appliance's own 7 degC alarm threshold"))
    assert entry["tier_key"] == "at_risk"
    assert any("appliance" in reason for reason in entry["reasons"])


def test_every_ranking_carries_its_reasons():
    """A ranking a person cannot interrogate is one they stop trusting the
    first time it surprises them."""
    for entry in rank_appliances([_asset("A"), _asset("B", minutes_to_limit=10)]):
        assert entry["reasons"], entry
        assert entry["headline"] == entry["reasons"][0]
        assert entry["rank"] >= 1


def test_ranking_is_stable_and_total():
    ranked = rank_appliances([_asset("X"), _asset("Y"), _asset("Z")])
    assert [entry["rank"] for entry in ranked] == [1, 2, 3]
    assert len({entry["asset_id"] for entry in ranked}) == 3


def test_doses_at_risk_counts_only_appliances_in_trouble():
    summary = fleet_summary(rank_appliances([
        _asset("FINE", doses=6000),
        _asset("URGENT", doses=150, minutes_to_limit=10),
    ]))
    assert summary["doses_at_risk"] == 150
    assert summary["act_now"] == 1
    assert "150 doses exposed" in summary["headline"]


def test_a_quiet_fleet_says_nothing_needs_attention():
    summary = fleet_summary(rank_appliances([_asset("A"), _asset("B")]))
    assert summary["act_now"] == 0 and summary["at_risk"] == 0
    assert "Nothing needs attention" in summary["headline"]


def test_an_empty_or_partial_payload_does_not_raise():
    assert rank_appliances([]) == []
    entry = assess_appliance({"asset_id": "BARE"})
    assert entry["tier_key"] in {"watch", "nominal"}


# ---------------------------------------------------------------------------
# The passive cooler box
# ---------------------------------------------------------------------------
def test_cooler_box_holdover_shortens_as_the_ambient_rises():
    """A measured defect. The transport model gave a flat six-hour hold at any
    ambient, so a van whose refrigeration failed on the hottest afternoon of
    the year was reported as no worse off than one that failed at dawn."""
    hot = cooler_box_reserve_hours(43.0, 5.0)
    warm = cooler_box_reserve_hours(30.0, 5.0)
    cool = cooler_box_reserve_hours(15.0, 5.0)
    assert hot < warm < cool
    # The rating is quoted at the reference ambient, so it holds exactly there.
    assert hot == pytest.approx(COOLER_BOX_LATENT_HOURS, abs=0.01)


def test_cooler_box_holdover_is_bounded_in_a_cold_room():
    """Extrapolating the gradient ratio without a bound claims a week of
    holdover from a box rated for six hours."""
    assert cooler_box_reserve_hours(6.0, 5.0) <= COOLER_BOX_LATENT_HOURS * 4.0 + 1e-9


def test_a_failed_reefer_costs_more_heat_on_a_hot_day():
    """The consequence of the fix, end to end."""
    leg = _leg()
    product = EPI_PRODUCTS["opv"]                     # VVM2, the most heat-labile
    budgets = []
    for ambient in (15.0, 35.0, 45.0):
        result = evaluate_route(leg, product, ambient_c=ambient, idle_hours=3.0,
                                active_cooling=False)
        budgets.append(result["exposure"].get("vvm_budget_used_fraction") or 0.0)
    assert budgets[0] < budgets[1] < budgets[2], budgets
    assert budgets[2] > 10 * max(budgets[0], 1e-9)


# ---------------------------------------------------------------------------
# Mixed loads
# ---------------------------------------------------------------------------
def test_a_mixed_load_is_judged_by_its_worst_product():
    """A van carries four products at one temperature with four tolerances.
    Evaluating one and calling it the load's verdict is not a simplification,
    it is the wrong answer."""
    lines = normalise_lines([
        {"product": "hexavalent_dtp_hepb_hib_ipv", "doses": 400},
        {"product": "opv", "vials": 30},
        {"product": "bcg", "vials": 15},
    ])
    outcome = evaluate_consignment(_leg(), lines, ambient_c=42.0,
                                   idle_hours=4.0, active_cooling=False)
    assert len(outcome["lines"]) == 3
    assert outcome["limiting_product"] in {line["product"]
                                           for line in outcome["lines"]}
    severity = {"usable": 0, "review": 1, "discard": 2}
    assert severity[outcome["disposition"]] == max(
        severity[line["disposition"]] for line in outcome["lines"])


def test_the_limiting_product_is_named():
    """"This load is limited by the OPV" is actionable. "The load is at risk"
    is not."""
    lines = normalise_lines([{"product": "opv", "doses": 600},
                             {"product": "hepatitis_b", "doses": 400}])
    outcome = evaluate_consignment(_leg(), lines, ambient_c=42.0,
                                   idle_hours=4.0, active_cooling=False)
    assert outcome["limiting_product_label"]
    assert outcome["limiting_product_label"] in outcome["summary"]


def test_opv_is_the_binding_line_in_a_hot_mixed_load():
    """VVM2 against VVM30 is a fifteen-fold difference in heat budget, so on a
    hot journey the polio vaccine is what limits the load. If this ever stops
    being true the potency model has drifted."""
    lines = normalise_lines([{"product": "opv", "doses": 600},
                             {"product": "hepatitis_b", "doses": 600}])
    outcome = evaluate_consignment(_leg(), lines, ambient_c=45.0,
                                   idle_hours=5.0, active_cooling=False)
    budgets = {line["product"]: line["vvm_budget_used_pct"]
               for line in outcome["lines"]}
    assert budgets["opv"] > budgets["hepatitis_b"]


def test_every_line_rides_at_the_same_temperature():
    """They are in the same box. Differing peaks would mean the model had
    quietly evaluated them as separate journeys."""
    lines = normalise_lines([{"product": "opv", "doses": 10},
                             {"product": "bcg", "doses": 10},
                             {"product": "pcv13", "doses": 10}])
    outcome = evaluate_consignment(_leg(), lines, ambient_c=38.0,
                                   idle_hours=2.0, active_cooling=False)
    peaks = {round(line["peak_temp_c"], 3) for line in outcome["lines"]}
    assert len(peaks) == 1, peaks


def test_a_single_product_payload_still_works():
    """Older callers pass `product` and `doses`, not a list."""
    lines = normalise_lines(None, fallback_product="pcv13", fallback_doses=250)
    outcome = evaluate_consignment(_leg(), lines, ambient_c=27.0)
    assert len(outcome["lines"]) == 1
    assert outcome["doses"] == 250
    assert "Single-product load" in outcome["summary"]


def test_vials_convert_to_doses_in_a_consignment():
    lines = normalise_lines([{"product": "opv", "vials": 30}])
    assert lines[0].resolved_doses() == 600           # 20-dose vials


def test_an_unknown_product_in_a_line_is_dropped_not_guessed():
    lines = normalise_lines([{"product": "not-a-vaccine", "doses": 100},
                             {"product": "bcg", "doses": 50}])
    assert [line.product_key for line in lines] == ["bcg"]


# ---------------------------------------------------------------------------
# Planning future departures
# ---------------------------------------------------------------------------
def _lookup(days=5):
    return ambient_lookup_from_forecast(
        _climatology_hourly(ORIGIN.lat, ORIGIN.lon, days=days))


def test_departure_slots_are_ranked_and_span_the_horizon():
    lines = normalise_lines([{"product": "opv", "doses": 600}])
    slots = plan_departures(_leg(), lines, _lookup(), days=3, slot_hours=3.0)
    assert slots
    assert [slot["rank"] for slot in slots] == list(range(1, len(slots) + 1))
    assert slots[0]["recommended"] is True
    assert max(slot["days_ahead"] for slot in slots) > 1.5


def test_the_working_window_is_respected():
    """A 02:00 slot may be thermally ideal and operationally impossible."""
    lines = normalise_lines([{"product": "opv", "doses": 600}])
    slots = plan_departures(_leg(), lines, _lookup(), days=3, slot_hours=1.0,
                            earliest_hour=6, latest_hour=16)
    assert slots
    assert all(6 <= slot["depart_hour"] <= 16 for slot in slots)


def _diurnal(low_c=15.0, high_c=45.0):
    """A strong summer day: cold before dawn, brutal mid-afternoon."""
    mid = (low_c + high_c) / 2.0
    swing = (high_c - low_c) / 2.0

    def lookup(when):
        hour = when.hour + when.minute / 60.0
        return mid + swing * math.cos((hour - 14.0) / 24.0 * 2.0 * math.pi)

    return lookup


def test_timing_alone_changes_the_peak_cargo_temperature():
    """The claim the whole transport argument rests on.

    Demonstrated on a day hot enough for it to bite: a 15–45 °C diurnal swing,
    which is an ordinary Northern Cape summer. On a mild day it does NOT bite —
    see the test below, which is the honest complement to this one.
    """
    lines = normalise_lines([{"product": "opv", "doses": 600}])
    slots = plan_departures(_leg(), lines, _diurnal(), days=2, slot_hours=2.0,
                            idle_hours=2.0, active_cooling=False)
    summary = plan_summary(slots)
    assert summary["peak_spread_c"] > 3.0, summary["headline"]
    # And the recommendation is a cool departure, not an arbitrary one.
    assert summary["best"]["mean_ambient_c"] < summary["worst"]["mean_ambient_c"]


def test_on_a_mild_day_with_working_refrigeration_timing_barely_matters():
    """The finding that stops this feature being oversold.

    A refrigerated van only starts losing ground above its derate onset, and a
    passive box's ice outlasts a six-hour trip when the gradient is small. On a
    mild day the spread across every departure slot is essentially zero — which
    means the honest recommendation is "it does not matter, send it when it
    suits you", not a spuriously precise optimum. A planner that always claims
    a best hour is one nobody should believe.
    """
    lines = normalise_lines([{"product": "opv", "doses": 600}])
    slots = plan_departures(_leg(), lines, _diurnal(low_c=14.0, high_c=22.0),
                            days=2, slot_hours=3.0, active_cooling=True)
    summary = plan_summary(slots)
    assert summary["peak_spread_c"] < 1.0, summary["headline"]
    assert summary["unsafe_slots"] == 0


def test_a_harsher_condition_never_produces_a_better_outcome():
    """Monotonicity. If the worst case ever looked safer than the baseline, a
    scenario override would be pointing the wrong way."""
    lines = normalise_lines([{"product": "opv", "doses": 600}])
    baseline = plan_departures(_leg(), lines, _lookup(), days=2,
                               slot_hours=3.0,
                               scenario=condition("as_forecast"))
    harsh = plan_departures(_leg(), lines, _lookup(), days=2, slot_hours=3.0,
                            scenario=condition("worst_case"))
    assert harsh[0]["peak_cargo_temp_c"] >= baseline[0]["peak_cargo_temp_c"]
    assert harsh[0]["vvm_budget_used_pct"] >= baseline[0]["vvm_budget_used_pct"]


def test_every_slot_records_the_condition_it_was_computed_under():
    """So two scenarios can never be compared by accident."""
    lines = normalise_lines([{"product": "bcg", "doses": 300}])
    for key in ("as_forecast", "heatwave", "cooling_failure"):
        slots = plan_departures(_leg(), lines, _lookup(), days=1,
                                slot_hours=6.0, scenario=condition(key))
        assert all(slot["scenario"] == key for slot in slots)


def test_an_unknown_condition_falls_back_to_the_baseline_by_name():
    fallback = condition("something-nobody-implemented")
    assert fallback.key == "as_forecast"
    assert fallback.ambient_offset_c == 0.0


def test_the_cold_snap_scenario_exists_and_points_downward():
    """The direction people forget. A cooler box in a cold vehicle can FREEZE a
    freeze-sensitive load, which is irreversible and invisible to a VVM."""
    assert CONDITIONS["cold_snap"].ambient_offset_c < 0


def test_a_climatology_fallback_is_never_labelled_a_forecast():
    rows = _climatology_hourly(ORIGIN.lat, ORIGIN.lon, days=3)
    meta = forecast_summary(rows)
    assert meta["is_forecast"] is False
    assert meta["source"] == "climatology"
    assert "NOT A FORECAST" in meta["note"]


def test_the_ambient_lookup_interpolates_inside_and_clamps_outside():
    rows = _climatology_hourly(ORIGIN.lat, ORIGIN.lon, days=2)
    lookup = ambient_lookup_from_forecast(rows)
    first = datetime.fromisoformat(rows[0]["ts"])
    midpoint = lookup(first + timedelta(minutes=30))
    low, high = sorted((rows[0]["temp_c"], rows[1]["temp_c"]))
    assert low <= midpoint <= high
    # A forecast knows nothing about the day after it stops. Extrapolating with
    # a trend line is how a planner confidently recommends a departure it has
    # no information about.
    assert lookup(first - timedelta(days=5)) == rows[0]["temp_c"]
    assert lookup(first + timedelta(days=50)) == rows[-1]["temp_c"]


def test_an_empty_forecast_does_not_raise():
    lookup = ambient_lookup_from_forecast([])
    assert isinstance(lookup(datetime.now(timezone.utc)), float)


def test_plan_summary_says_so_when_no_slot_is_safe():
    """If even the best departure loses doses, the answer is not "depart at
    04:00" — it is "change the packaging, the vehicle or the load"."""
    lines = normalise_lines([{"product": "opv", "doses": 600}])
    slots = plan_departures(_leg(), lines, lambda _when: 46.0, days=1,
                            slot_hours=6.0, idle_hours=8.0,
                            scenario=condition("worst_case"))
    summary = plan_summary(slots)
    if summary["best"]["doses_at_discard"]:
        assert "No slot in this horizon is safe" in summary["headline"]
    else:
        assert "Depart" in summary["headline"]
