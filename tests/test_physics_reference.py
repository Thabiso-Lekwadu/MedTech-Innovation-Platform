"""Physics and mathematics, checked against independent reference calculations.

The validation suite (lib/validation.py) checks that the engine agrees with
itself. This file checks it against the textbook: each expected value below is
computed here from the published formula, written out again rather than
imported, or from a brute-force numerical integration that shares no code with
the closed forms under test. If the engine and the reference disagree, one of
them is wrong and the test says which quantity.

References:
  * Mean kinetic temperature: ICH Q1A(R2), USP <1079>, dH/R = 10,000 K.
  * Arrhenius rate ratio: k2/k1 = exp(Ea/R (1/T1 - 1/T2)).
  * VVM end points: WHO/PQS/E006/IN05.4 Table 1a.
  * Newton's law of cooling: dT/dt = -k (T - T_ambient).
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.potency import (  # noqa: E402
    DEFAULT_ACTIVATION_ENERGY_J_PER_MOL,
    EPI_PRODUCTS,
    R_GAS,
    ExposureState,
    ProductProfile,
    mean_kinetic_temperature_c,
    vvm_activation_energy_j_per_mol,
)
from coldproof_sa.lib.stock import budget_burn_per_hour  # noqa: E402
from coldproof_sa.lib.storage_risk import (  # noqa: E402
    LATENT_RESERVE_MAX_MULTIPLE,
    FridgeThermalProfile,
    scaled_reserve_hours,
)

K0 = 273.15


# --- reference implementations, written out independently -----------------------
def ref_mkt(temps_c, weights=None, dh_over_r=10_000.0):
    weights = weights or [1.0] * len(temps_c)
    s = sum(w * math.exp(-dh_over_r / (t + K0)) for t, w in zip(temps_c, weights))
    return dh_over_r / -math.log(s / sum(weights)) - K0


def ref_rate_ratio(t_c, ref_c, ea):
    return math.exp(ea / R_GAS * (1.0 / (ref_c + K0) - 1.0 / (t_c + K0)))


def euler_newton(start_c, ambient_c, k, hours, steps=200_000):
    """Brute-force forward integration of dT/dt = -k (T - Ta)."""
    dt = hours / steps
    t = start_c
    for _ in range(steps):
        t += -k * (t - ambient_c) * dt
    return t


# --- mean kinetic temperature ------------------------------------------------------
def test_ich_convention_is_exactly_10000_kelvin():
    assert DEFAULT_ACTIVATION_ENERGY_J_PER_MOL / R_GAS == pytest.approx(10_000.0, abs=1e-9)


def test_mkt_two_temperature_hand_calculation():
    # Half the time at 5 degC, half at 25 degC. Worked by hand:
    # MKT = 10000 / -ln((e^(-10000/278.15) + e^(-10000/298.15)) / 2) - 273.15
    expected = ref_mkt([5.0, 25.0])
    assert expected == pytest.approx(19.70, abs=0.01)   # well above the 15 degC mean
    assert mean_kinetic_temperature_c([5.0, 25.0]) == pytest.approx(expected, abs=1e-9)


def test_mkt_dwell_weights_equal_repeated_samples():
    weighted = mean_kinetic_temperature_c([4.0, 12.0], weights_hours=[3.0, 1.0])
    repeated = mean_kinetic_temperature_c([4.0, 4.0, 4.0, 12.0])
    assert weighted == pytest.approx(repeated, abs=1e-9)
    assert weighted == pytest.approx(ref_mkt([4.0, 12.0], [3.0, 1.0]), abs=1e-9)


def test_mkt_lies_between_mean_and_maximum_for_any_trace():
    """Jensen's inequality: exp(-a/T) is convex in T over this range, so MKT is
    at least the arithmetic mean and never above the hottest reading."""
    rng = random.Random(11)
    for _ in range(200):
        trace = [rng.uniform(-5.0, 40.0) for _ in range(rng.randint(2, 60))]
        mkt = mean_kinetic_temperature_c(trace)
        assert sum(trace) / len(trace) - 1e-9 <= mkt <= max(trace) + 1e-9
        assert mkt == pytest.approx(ref_mkt(trace), abs=1e-9)


def test_incremental_mkt_matches_batch_mkt():
    trace = [5.0, 5.5, 9.0, 14.0, 6.0, 4.0]
    st = ExposureState(product=EPI_PRODUCTS["hepatitis_b"])
    st.observe_series(trace, interval_hours=0.25)
    assert st.mkt_c == pytest.approx(ref_mkt(trace), abs=1e-9)


# --- Arrhenius kinetics and the VVM budget -----------------------------------------
@pytest.mark.parametrize("vvm,t2,days2", [(30.0, 25.0, 193.0), (14.0, 25.0, 90.0),
                                          (7.0, 25.0, 45.0), (2.0, 5.0, 225.0)])
def test_activation_energy_from_the_who_two_point_specification(vvm, t2, days2):
    # Rate is inversely proportional to time-to-end-point, so
    # Ea = R ln(days_t2 / days_37) / (1/T2 - 1/T37)
    expected = R_GAS * math.log(days2 / vvm) / (1 / (t2 + K0) - 1 / (37.0 + K0))
    assert vvm_activation_energy_j_per_mol(vvm) == pytest.approx(expected, rel=1e-12)


def test_rate_ratio_matches_the_arrhenius_formula():
    p = EPI_PRODUCTS["hepatitis_b"]
    ea = p.budget_activation_energy_j_per_mol
    for t in (8.5, 15.0, 25.0, 37.0, 45.0):
        assert p.heat_rate_vs(t, 37.0) == pytest.approx(ref_rate_ratio(t, 37.0, ea), rel=1e-12)


def test_q10_is_the_ten_degree_rate_ratio():
    p = EPI_PRODUCTS["hepatitis_b"]
    ea = p.budget_activation_energy_j_per_mol
    assert p.q10_at(25.0) == pytest.approx(ref_rate_ratio(35.0, 25.0, ea), rel=1e-12)
    # About 4.6 for a VVM30 product at room temperature: plausible for a protein
    # vaccine, and higher than the ICH-convention 3.0, which is expected.
    assert 4.0 < p.q10_at(25.0) < 5.2


@pytest.mark.parametrize("temp_c", [10.0, 25.0, 37.0, 42.0])
def test_budget_endpoint_at_any_temperature(temp_c):
    """Time to use the whole VVM30 budget at T must be 30 days scaled by the
    Arrhenius ratio. At 25 degC that is the WHO figure of 193 days."""
    p = EPI_PRODUCTS["hepatitis_b"]
    days = 30.0 / ref_rate_ratio(temp_c, 37.0, p.budget_activation_energy_j_per_mol)
    st = ExposureState(product=p)
    st.observe(temp_c, days * 24.0)
    assert st.vvm_budget_used_fraction == pytest.approx(1.0, rel=1e-9)
    if temp_c == 25.0:
        assert days == pytest.approx(193.0, rel=1e-9)


def test_heat_dose_is_additive_over_time():
    p = EPI_PRODUCTS["measles_rubella"]
    whole = ExposureState(product=p)
    whole.observe(30.0, 10.0)
    split = ExposureState(product=p)
    for _ in range(40):
        split.observe(30.0, 0.25)
    assert split.heat_dose_equiv_hours_37c == pytest.approx(whole.heat_dose_equiv_hours_37c, rel=1e-12)


def test_burn_rate_times_hours_equals_the_budget_used():
    p = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    st = ExposureState(product=p)
    st.observe(20.0, 7.0)
    assert budget_burn_per_hour(20.0, p) * 7.0 == pytest.approx(st.vvm_budget_used_fraction, rel=1e-12)


def test_no_heat_budget_is_spent_inside_the_label_window():
    """The system's stated convention: time at or below the upper label limit
    spends no VVM budget. The vial monitor itself does react slowly below 8 degC;
    the budget deliberately ignores that as within-label storage."""
    st = ExposureState(product=EPI_PRODUCTS["hepatitis_b"])
    st.observe(8.0, 24.0 * 365)
    assert st.vvm_budget_used_fraction == 0.0


# --- freezing -------------------------------------------------------------------------
def test_freeze_needs_fifteen_unbroken_minutes():
    p = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    short = ExposureState(product=p)
    short.observe(-1.0, 14.0 / 60)
    assert not short.freeze_event
    full = ExposureState(product=p)
    full.observe(-1.0, 15.0 / 60)
    assert full.freeze_event and full.verdict()["status"] == "discard"
    broken = ExposureState(product=p)
    broken.observe(-1.0, 10.0 / 60)
    broken.observe(3.0, 1.0 / 60)
    broken.observe(-1.0, 10.0 / 60)
    assert not broken.freeze_event
    assert broken.minutes_below_freeze_point == pytest.approx(20.0)


def test_freeze_point_is_a_threshold_not_zero():
    p = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    st = ExposureState(product=p)
    st.observe(p.freeze_point_c + 0.01, 5.0)
    assert not st.freeze_event


# --- Newton's law of cooling, with and without a latent-heat reserve ------------------
@pytest.mark.parametrize("k,start,ambient,hours", [(0.8, 5.0, 27.0, 1.5), (1.35, 4.0, 32.0, 0.7),
                                                    (0.3, 6.0, 18.0, 5.0), (0.8, 5.0, -3.0, 2.0)])
def test_closed_form_matches_brute_force_integration(k, start, ambient, hours):
    f = FridgeThermalProfile("x", k_per_hour=k)
    assert f.temp_after(start, ambient, hours) == pytest.approx(
        euler_newton(start, ambient, k, hours), abs=1e-3)


def test_half_life_of_the_temperature_gap_is_ln2_over_k():
    f = FridgeThermalProfile("x", k_per_hour=0.9)
    gap0 = 27.0 - 5.0
    after = f.temp_after(5.0, 27.0, math.log(2) / 0.9)
    assert 27.0 - after == pytest.approx(gap0 / 2, rel=1e-12)


def test_time_to_threshold_is_the_inverse_of_temp_after():
    rng = random.Random(3)
    for _ in range(300):
        k = rng.uniform(0.05, 3.0)
        reserve = rng.choice([0.0, rng.uniform(0.0, 20.0)])
        start = rng.uniform(2.0, 7.9)
        ambient = rng.uniform(9.0, 45.0)
        f = FridgeThermalProfile("x", k_per_hour=k, latent_reserve_hours=reserve)
        h = f.time_to_threshold_hours(start, ambient, 8.0)
        assert f.temp_after(start, ambient, h) == pytest.approx(8.0, abs=1e-9)


def test_a_room_cooler_than_the_limit_never_breaches_it():
    f = FridgeThermalProfile("x", k_per_hour=0.8)
    assert f.time_to_threshold_hours(5.0, 7.5, 8.0) is None
    assert f.temp_after(5.0, 7.5, 1_000.0) < 8.0


def test_latent_reserve_scales_inversely_with_the_driving_gradient():
    # Rated 10 h at 43 degC with the load at 5 degC: gradient 38 K.
    assert scaled_reserve_hours(10.0, 43.0, 5.0, 43.0) == pytest.approx(10.0)
    assert scaled_reserve_hours(10.0, 43.0, 5.0, 24.0) == pytest.approx(10.0 * 38 / 19)
    # Capped in a cool room, so a mild day does not promise days of holdover.
    assert scaled_reserve_hours(10.0, 43.0, 5.0, 6.0) == pytest.approx(10.0 * LATENT_RESERVE_MAX_MULTIPLE)


def test_decay_constant_is_recovered_exactly_from_a_clean_trace():
    true_k, ambient, dt = 1.1, 30.0, 1.0 / 12
    trace = [ambient + (5.0 - ambient) * math.exp(-true_k * i * dt) for i in range(36)]
    prof = FridgeThermalProfile.fit_decay_constant("REF", trace, dt, ambient)
    assert prof.k_per_hour == pytest.approx(true_k, rel=1e-6)
    assert prof.fit_r_squared == pytest.approx(1.0, abs=1e-9)


# --- units and bounds -----------------------------------------------------------------
def test_kelvin_offset_is_used_not_zero_celsius():
    """A classic error is to put degC into exp(-Ea/RT). Check the engine would
    give a very different (and wrong) answer if it had."""
    good = mean_kinetic_temperature_c([5.0, 25.0])
    assert good == pytest.approx(ref_mkt([5.0, 25.0]), abs=1e-9)
    assert abs(good - 19.70) < 0.01


def test_products_have_coherent_label_windows():
    for key, p in EPI_PRODUCTS.items():
        assert p.target_min_c < p.target_max_c, key
        if p.freeze_sensitive:
            assert p.freeze_point_c < p.target_min_c, key
        if p.vvm_days_at_37c:
            assert p.budget_activation_energy_j_per_mol > 0, key


def test_generic_profile_defaults_are_the_2_to_8_window():
    p = ProductProfile()
    assert (p.target_min_c, p.target_max_c) == (2.0, 8.0)
