"""Library-level regressions from the pre-deployment audit (18 September 2026).

Each test names the defect it pins. The endpoint-level ones are in
`test_api_contract.py`.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.custody_record import CustodyChain           # noqa: E402
from coldproof_sa.lib.potency import EPI_PRODUCTS, ExposureState   # noqa: E402
from coldproof_sa.lib.routing import AmbientField                  # noqa: E402
from coldproof_sa.lib.store import ColdProofStore                  # noqa: E402

BLOOD = EPI_PRODUCTS["whole_blood_red_cells"]


# --- blood had no heat rule at all ------------------------------------------
def test_blood_held_warm_for_a_day_is_not_usable():
    """No VVM meant no budget, so 24 h at 20 degC came back `usable`. (At
    20 degC the 10 degC ceiling now fires first; 9 degC tests the time rule.)"""
    st = ExposureState(product=BLOOD)
    st.observe(9.0, 24.0)
    assert st.verdict()["status"] == "discard"
    assert st.verdict()["reason"] == "time_above_window_exceeded"


def test_blood_briefly_above_its_window_goes_to_review():
    st = ExposureState(product=BLOOD)
    st.observe(4.0, 2.0)
    st.observe(7.0, 0.25)
    v = st.verdict()
    assert v["status"] == "review" and v["reason"] == "time_above_window"


def test_blood_inside_its_window_is_usable():
    st = ExposureState(product=BLOOD)
    st.observe(4.0, 48.0)
    assert st.verdict()["status"] == "usable"


def test_the_time_rule_does_not_touch_vvm_products():
    st = ExposureState(product=EPI_PRODUCTS["bcg"])
    st.observe(9.0, 1.0)
    assert st.verdict()["status"] == "usable"
    assert st.as_dict()["hours_above_threshold"] == 1.0


def test_freezing_still_outranks_the_time_rule_for_blood():
    st = ExposureState(product=BLOOD)
    st.observe(-2.0, 1.0)
    st.observe(20.0, 5.0)
    assert st.verdict()["reason"] == "freeze_excursion"


# --- a constant field was reported as a field -------------------------------
def test_five_identical_samples_are_a_constant():
    field = AmbientField([(30.0, -29.0, 25.0), (31.0, -28.0, 25.0),
                          (32.0, -27.0, 25.0)], source="fallback")
    d = field.as_dict()
    assert d["is_constant"] is True
    assert "constant" in d["note"]


def test_varying_samples_are_a_field():
    field = AmbientField([(30.0, -29.0, 22.0), (32.0, -27.0, 31.0)])
    assert field.as_dict()["is_constant"] is False


# --- the seal vouched for edited entries -------------------------------------
def _cert():
    chain = CustodyChain(consignment_id="C-1", product="opv")
    chain.append("dispatch", {"to_facility": "CLIN-KZN-01", "doses": 600})
    chain.append("leg_summary", {"peak_temp_c": 7.9})
    return chain.seal(b"k", facility_id="CLIN-KZN-01")


def test_an_intact_certificate_verifies():
    cert = _cert()
    assert CustodyChain.embedded_entries_valid(cert) is True
    assert CustodyChain.verify_seal(cert, b"k") is True


def test_an_edited_entry_breaks_the_seal_even_with_the_head_untouched():
    cert = _cert()
    cert["entries"][1] = {**cert["entries"][1],
                          "payload": {"peak_temp_c": 4.0}}
    assert CustodyChain.embedded_entries_valid(cert) is False
    assert CustodyChain.verify_seal(cert, b"k") is False


def test_a_dropped_entry_breaks_the_seal():
    cert = _cert()
    cert["entries"] = cert["entries"][:1]
    assert CustodyChain.verify_seal(cert, b"k") is False


def test_a_compact_certificate_without_entries_still_verifies():
    cert = _cert()
    cert.pop("entries")
    assert CustodyChain.embedded_entries_valid(cert) is None
    assert CustodyChain.verify_seal(cert, b"k") is True


# --- configuration changes never reached the running service ----------------
def test_an_operator_edit_is_never_demoted_to_configuration(tmp_path):
    db = ColdProofStore(tmp_path / "s.sqlite3")
    db.upsert_appliance({"asset_id": "A", "facility_id": "F", "product": "bcg",
                         "registered_by": "config"})
    assert db.appliance("A")["registered_by"] == "config"
    db.upsert_appliance({"asset_id": "A", "facility_id": "F", "doses": 5,
                         "registered_by": "operator"})
    db.upsert_appliance({"asset_id": "A", "facility_id": "F",
                         "registered_by": "config"})
    assert db.appliance("A")["registered_by"] == "operator"
