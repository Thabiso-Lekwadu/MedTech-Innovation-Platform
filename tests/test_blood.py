"""Red cells: the rules the engine applies to blood, checked one by one.

Blood has no vial monitor and no Arrhenius heat budget. What decides whether a
unit of red cells may still be issued is a set of plain time-and-temperature
rules, and these tests pin each one:

* storage window 2 to 6 degC (UK Guidelines for the Blood Transfusion
  Services; SANBS practice);
* never above 10 degC, in storage or in transit (AABB Standards: 1 to 10 degC
  in transport; UK Red Book the same ceiling). One reading above it discards;
* any time above 6 degC sends the unit to review, and more than the configured
  allowance (30 minutes by default, the common "30-minute rule") discards it;
* frozen red cells haemolyse: 15 unbroken minutes at or below -0.5 degC
  discards, whatever happens afterwards.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.potency import EPI_PRODUCTS, ExposureState   # noqa: E402
from coldproof_sa.lib.storage_risk import (                         # noqa: E402
    FridgeThermalProfile, effective_limits)

BLOOD = EPI_PRODUCTS["whole_blood_red_cells"]
MIN = 1 / 60


def _state(*steps):
    st = ExposureState(product=BLOOD)
    for temp, hours in steps:
        st.observe(temp, hours)
    return st


def test_the_red_cell_profile_states_its_rules():
    assert (BLOOD.target_min_c, BLOOD.target_max_c) == (2.0, 6.0)
    assert BLOOD.absolute_max_c == 10.0
    assert BLOOD.max_hours_above_window == 0.5
    assert BLOOD.heat_accrual_threshold_c == 6.0
    assert BLOOD.freeze_sensitive and BLOOD.freeze_point_c == -0.5
    assert BLOOD.vvm_days_at_37c is None and BLOOD.vvm_class == "none"
    d = BLOOD.as_dict()
    assert d["absolute_max_c"] == 10.0 and d["max_hours_above_window"] == 0.5


def test_weeks_inside_the_window_are_usable_and_spend_nothing():
    st = _state((4.0, 24 * 35), (2.1, 1.0), (5.9, 1.0))
    assert st.verdict()["status"] == "usable"
    assert st.time_allowance_used_fraction == 0.0


@pytest.mark.parametrize("minutes,status,used", [
    (1, "review", 1 / 30), (15, "review", 0.5), (30, "review", 1.0), (31, "discard", 31 / 30)])
def test_time_above_six_is_an_allowance(minutes, status, used):
    st = _state((4.0, 2.0), (8.0, minutes * MIN))
    assert st.verdict()["status"] == status
    assert st.time_allowance_used_fraction == pytest.approx(used, rel=1e-4)


def test_the_allowance_is_cumulative_across_separate_excursions():
    st = _state((7.0, 20 * MIN), (4.0, 10.0), (7.0, 20 * MIN))
    v = st.verdict()
    assert v["status"] == "discard" and v["reason"] == "time_above_window_exceeded"
    assert "40 min" in v["detail"]


def test_one_reading_above_ten_discards_at_once():
    st = _state((4.0, 5.0), (10.5, 1 * MIN), (4.0, 5.0))
    v = st.verdict()
    assert v["status"] == "discard" and v["reason"] == "above_absolute_maximum"
    assert "10" in v["detail"]
    assert _state((10.0, 5 * MIN)).verdict()["status"] == "review"     # 10.0 itself is allowed


def test_freezing_haemolyses_and_outranks_everything():
    short = _state((-1.0, 14 * MIN), (4.0, 1.0))
    assert short.verdict()["status"] == "usable"                       # 14 min: not a freeze
    frozen = _state((-1.0, 15 * MIN), (4.0, 48.0))
    v = frozen.verdict()
    assert v["status"] == "discard" and v["reason"] == "freeze_excursion"
    assert v["potency_recoverable"] is False


def test_the_ceiling_does_not_apply_to_vaccines():
    st = ExposureState(product=EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"])
    st.observe(12.0, 1 * MIN)
    assert st.verdict()["reason"] != "above_absolute_maximum"
    assert st.time_allowance_used_fraction is None
    assert st.as_dict()["time_allowance_used_fraction"] is None


def test_a_blood_fridge_is_judged_and_simulated_against_six_degrees():
    fridge = FridgeThermalProfile("MAN-BLOOD-01", k_per_hour=0.45, setpoint_c=4.0,
                                  alarm_min_c=2.0, alarm_max_c=6.0)
    lim = effective_limits(fridge, BLOOD)
    assert (lim["lower_c"], lim["upper_c"]) == (2.0, 6.0)
    # Margin if cooling stops, 4 -> 6 degC in a 25 degC room, closed form.
    import math
    t = fridge.time_to_threshold_hours(4.0, 25.0, 6.0)
    assert t == pytest.approx(math.log((25 - 4) / (25 - 6)) / 0.45, rel=1e-9)


def test_the_demonstration_estate_has_a_blood_fridge():
    src = (ROOT / "app" / "backend.py").read_text(encoding="utf-8")
    assert '"asset_id": "MAN-BLOOD-01"' in src and '"whole_blood_red_cells"]' in src
