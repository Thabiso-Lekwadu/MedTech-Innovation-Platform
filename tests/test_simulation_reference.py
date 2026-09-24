"""The Interruption Simulator checked against statistics worked out by hand.

tests/test_physics_reference.py checks each formula on its own. This file
checks the Monte Carlo engine that combines them
(`storage_risk.simulate_storage_interruption`), in the three ways a Monte Carlo
result can be wrong:

1. the random inputs have the wrong distribution;
2. the estimate is biased, so more trials converge on the wrong answer;
3. the integration step changes the answer.

Where the inputs are made deterministic (no ambient spread, no duty-cycle
swing, no door openings) the breach probability has a closed form, P(duration
> time to breach), and the simulation must agree with it within its own
sampling error. That is the strongest check available without real outage data.
"""

from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np
import pytest

from coldproof_sa.lib.potency import EPI_PRODUCTS
from coldproof_sa.lib.storage_risk import (
    INTERRUPTION_CAUSES,
    FridgeThermalProfile,
    InterruptionWindow,
    effective_limits,
    planning_horizon_minutes,
    sample_durations,
    simulate_storage_interruption,
    triage_assets,
)

PHI = NormalDist()
HEXA = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]


def _still(k=0.8, reserve=0.0, setpoint=5.0):
    """An appliance with no duty-cycle swing, so every trial starts at setpoint."""
    return FridgeThermalProfile("ref", k_per_hour=k, setpoint_c=setpoint,
                                powered_swing_c=0.0, latent_reserve_hours=reserve)


def _run(fridge, hours, cause, ambient, trials=4000, seed=7, **kw):
    window = InterruptionWindow("2026-09-24T12:00:00+02:00", expected_hours=hours,
                                source=cause)
    return simulate_storage_interruption(fridge=fridge, window=window, product=HEXA,
                                         ambient_mean_c=ambient, ambient_std_c=0.0,
                                         trials=trials, seed=seed, **kw)


# ---------------------------------------------------------------------------
# 1. The input distributions
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("key", [k for k, c in INTERRUPTION_CAUSES.items()
                                 if c.duration_shape == "lognormal"])
def test_lognormal_durations_have_the_stated_median_spread_mean_and_p95(key):
    cause = INTERRUPTION_CAUSES[key]
    m, s = 3.0, cause.dispersion
    d = sample_durations(m, cause, 200_000, np.random.default_rng(1))
    logs = np.log(d)
    assert abs(np.median(d) / m - 1) < 0.01
    assert abs(logs.std() - s) < 0.01
    assert abs(d.mean() / (m * math.exp(s * s / 2)) - 1) < 0.02        # E[X] = m e^(s^2/2)
    assert abs(np.percentile(d, 95) / (m * math.exp(PHI.inv_cdf(0.95) * s)) - 1) < 0.02
    assert d.min() > 0


def test_published_window_durations_are_normal_and_never_negative():
    cause = INTERRUPTION_CAUSES["load_reduction"]
    d = sample_durations(4.0, cause, 200_000, np.random.default_rng(2))
    assert abs(d.mean() - 4.0) < 0.01 and abs(d.std() - cause.dispersion) < 0.01
    short = sample_durations(0.1, cause, 50_000, np.random.default_rng(3))
    assert short.min() == 0.0                    # clipped, not negative


def test_the_ambient_and_start_temperature_draws_are_used_as_documented():
    """Uniform duty-cycle swing: with a room far colder than the fridge and no
    outage length to speak of, the mean peak is the mean start (setpoint) and
    the spread is uniform over +/- swing."""
    f = FridgeThermalProfile("u", k_per_hour=0.8, setpoint_c=5.0, powered_swing_c=1.0)
    r = simulate_storage_interruption(
        f, InterruptionWindow("x", 1e-4, "load_reduction", duration_std_hours=0.0),
        HEXA, ambient_mean_c=5.0, ambient_std_c=0.0, trials=20_000, seed=4)
    assert abs(r["mean_peak_temp_c"] - 5.0) < 0.03
    assert abs(r["p95_peak_temp_c"] - (4.0 + 0.95 * 2.0)) < 0.05       # uniform p95


# ---------------------------------------------------------------------------
# 2. The estimate against its closed form
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("key,target,k,ambient", [
    ("distribution_fault", 0.30, 0.8, 30.0),
    ("equipment_failure", 0.50, 0.5, 26.0),
    ("municipal_planned", 0.70, 1.2, 32.0),
    ("unknown", 0.15, 0.4, 28.0),
])
def test_breach_probability_matches_the_closed_form_within_sampling_error(key, target, k, ambient):
    """The stated duration is chosen so the true breach probability is
    `target`, well away from 0 and 1 where agreement would prove nothing."""
    fridge = _still(k=k)
    upper = effective_limits(fridge, HEXA)["upper_c"]
    t_breach = fridge.time_to_threshold_hours(fridge.setpoint_c, ambient, upper)
    cause = INTERRUPTION_CAUSES.get(key)
    s = cause.dispersion if cause else 0.50
    hours = t_breach / math.exp(PHI.inv_cdf(1 - target) * s)
    expected = 1 - PHI.cdf(math.log(t_breach / hours) / s)     # P(D > t_breach)
    assert abs(expected - target) < 1e-9
    n = 6000
    dt = 0.002
    r = _run(fridge, hours, key, ambient, trials=n, dt_hours=dt)
    se = math.sqrt(expected * (1 - expected) / n)
    # A breach is seen at the end of the step it happens in: one step of slack
    # in the crossing time, plus four standard errors.
    slack = abs((1 - PHI.cdf(math.log((t_breach + dt) / hours) / s)) - expected)
    assert abs(r["prob_breach"] - expected) <= 4 * se + slack, (r["prob_breach"], expected)


def test_time_to_breach_equals_the_analytic_crossing_time():
    """A window long enough that every trial breaches: each breach happens at
    the closed-form crossing time, to within one integration step."""
    fridge = _still(k=0.9)
    upper = effective_limits(fridge, HEXA)["upper_c"]
    t = fridge.time_to_threshold_hours(5.0, 30.0, upper) * 60
    r = _run(fridge, 12.0, "load_reduction", 30.0, trials=300)
    assert r["prob_breach"] == 1.0
    assert abs(r["median_minutes_to_breach"] - t) <= 3.0 + 1e-6
    assert abs(r["safe_margin_minutes"] - round(t, 1)) < 0.11


def test_the_ice_reserve_delays_the_breach_by_exactly_the_reserve():
    plain, lined = _still(k=0.9), _still(k=0.9, reserve=2.0)
    a = _run(plain, 12.0, "load_reduction", 30.0, trials=200)
    b = _run(lined, 12.0, "load_reduction", 30.0, trials=200)
    reserve_min = lined._effective_reserve_hours(5.0, 30.0) * 60
    assert abs((b["median_minutes_to_breach"] - a["median_minutes_to_breach"]) - reserve_min) <= 3.0


def test_the_estimate_converges_and_its_spread_is_binomial():
    fridge = _still(k=0.8)
    estimates = [_run(fridge, 1.5, "distribution_fault", 30.0, trials=500, seed=s)["prob_breach"]
                 for s in range(40)]
    p = float(np.mean(estimates))
    observed_sd = float(np.std(estimates, ddof=1))
    binomial_sd = math.sqrt(p * (1 - p) / 500)
    assert 0.6 * binomial_sd < observed_sd < 1.5 * binomial_sd


def test_halving_the_integration_step_does_not_change_the_answer():
    fridge = FridgeThermalProfile("dt", k_per_hour=0.8)
    w = InterruptionWindow("x", 2.0, "distribution_fault")
    coarse = simulate_storage_interruption(fridge, w, HEXA, 28.0, trials=3000, seed=11, dt_hours=0.05)
    fine = simulate_storage_interruption(fridge, w, HEXA, 28.0, trials=3000, seed=11, dt_hours=0.01)
    assert abs(coarse["prob_breach"] - fine["prob_breach"]) < 0.02
    assert abs(coarse["p95_peak_temp_c"] - fine["p95_peak_temp_c"]) < 0.1


# ---------------------------------------------------------------------------
# 3. Physical sense
# ---------------------------------------------------------------------------
def test_the_load_never_gets_hotter_than_the_room_without_door_openings():
    r = _run(_still(k=2.0), 24.0, "equipment_failure", 30.0, trials=500)
    assert r["p99_peak_temp_c"] <= 30.0 + 1e-9


@pytest.mark.parametrize("change", ["hotter_room", "faster_fridge", "longer_outage", "more_doors"])
def test_risk_moves_the_right_way(change):
    base = dict(k=0.8, hours=1.5, ambient=28.0, doors=0.0)
    worse = dict(base)
    worse.update({"hotter_room": {"ambient": 34.0}, "faster_fridge": {"k": 1.6},
                  "longer_outage": {"hours": 3.0}, "more_doors": {"doors": 4.0}}[change])

    def p(c):
        return _run(_still(k=c["k"]), c["hours"], "distribution_fault", c["ambient"],
                    trials=3000, door_openings_lambda=c["doors"])["prob_breach"]
    assert p(worse) > p(base)


def test_a_room_colder_than_the_limit_never_breaches_the_upper_limit():
    r = _run(_still(k=0.8), 12.0, "equipment_failure", 7.0, trials=500)
    assert r["prob_breach"] == 0.0 and r["safe_margin_minutes"] is None


def test_a_freezing_room_is_a_freeze_event_only_after_fifteen_minutes_below_the_point():
    fridge = _still(k=1.0)
    # From 5 C in a -10 C room, the load reaches -0.5 C at t = ln(15/9.5)/k h.
    reach = math.log(15 / 9.5)
    just_short = reach + 0.20          # 12 minutes below: not a freeze
    long_enough = reach + 0.40         # 24 minutes below: a freeze
    a = simulate_storage_interruption(
        fridge, InterruptionWindow("x", just_short, "load_reduction", duration_std_hours=0.0),
        HEXA, -10.0, ambient_std_c=0.0, trials=50, seed=1, dt_hours=0.01)
    b = simulate_storage_interruption(
        fridge, InterruptionWindow("x", long_enough, "load_reduction", duration_std_hours=0.0),
        HEXA, -10.0, ambient_std_c=0.0, trials=50, seed=1, dt_hours=0.01)
    assert a["prob_freeze"] == 0.0 and b["prob_freeze"] == 1.0
    assert a["prob_breach"] == 1.0          # the lower limit is crossed either way


def test_no_heat_budget_is_spent_when_the_load_stays_inside_the_label():
    r = _run(_still(k=0.3), 0.5, "load_reduction", 8.0, trials=300)
    assert r["mean_vvm_budget_consumed"] == 0.0 and r["prob_breach"] == 0.0


# ---------------------------------------------------------------------------
# 4. Triage thresholds, at their edges
# ---------------------------------------------------------------------------
def _result(margin, prob=0.5, p95_hours=10.0, stock_empty=False):
    return {"asset_id": f"m{margin}", "safe_margin_minutes": margin, "prob_breach": prob,
            "p05_minutes_to_breach": margin, "stock_empty": stock_empty,
            "window": {"duration_hours_p95": p95_hours, "cause": {}}}


@pytest.mark.parametrize("margin,action", [
    (0.0, "evacuate_stock_now"), (30.0, "evacuate_stock_now"),
    (30.1, "stage_backup_cooling"), (90.0, "stage_backup_cooling"),
    (90.1, "prepare_contingency"), (599.9, "prepare_contingency"),
    (600.0, "monitor"),                                 # margin reaches the p95 horizon
])
def test_triage_thresholds(margin, action):
    assert triage_assets([_result(margin)])[0]["recommended_action"] == action


def test_triage_ignores_unlikely_breaches_and_empty_appliances():
    assert triage_assets([_result(10.0, prob=0.10)])[0]["recommended_action"] == "monitor"
    assert triage_assets([_result(10.0, prob=0.0)])[0]["recommended_action"] == "no_action"
    assert triage_assets([_result(10.0, stock_empty=True)])[0]["recommended_action"] == "no_stock"


def test_triage_orders_by_margin_then_puts_empty_appliances_last():
    ranked = triage_assets([_result(200.0), _result(20.0), _result(5.0, stock_empty=True),
                            _result(60.0)])
    assert [r["asset_id"] for r in ranked] == ["m20.0", "m60.0", "m200.0", "m5.0"]
    assert planning_horizon_minutes(_result(1.0)) == 600.0
