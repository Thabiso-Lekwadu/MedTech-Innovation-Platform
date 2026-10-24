"""Regressions from the second audit (20 September 2026).

Each test names the defect it pins. Science first, then the service.
"""
from __future__ import annotations

import importlib
import math
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.digital_twin import AssetTwin                      # noqa: E402
from coldproof_sa.lib.potency import (                                    # noqa: E402
    EPI_PRODUCTS,
    ExposureState,
    vvm_activation_energy_j_per_mol,
)
from coldproof_sa.lib.stock import StockBatch, project_outage              # noqa: E402
from coldproof_sa.lib.storage_risk import (                               # noqa: E402
    LATENT_RESERVE_MAX_MULTIPLE,
    FridgeThermalProfile,
    InterruptionWindow,
    simulate_storage_interruption,
)

HEPB = EPI_PRODUCTS["hepatitis_b"]       # VVM30
OPV = EPI_PRODUCTS["opv"]                # VVM2
BLOOD = EPI_PRODUCTS["whole_blood_red_cells"]
T0 = 1_800_000_000.0


# --- the heat budget integrates the vial monitor's own kinetics ------------------
@pytest.mark.parametrize("key,days_at_25", [("hepatitis_b", 193), ("measles_rubella", 90),
                                            ("hexavalent_dtp_hepb_hib_ipv", 45)])
def test_the_budget_reaches_its_end_point_on_the_who_schedule(key, days_at_25):
    """The MKT convention (83 kJ/mol) put VVM30 at its end point after 110 days
    at 25 degC; WHO PQS E006/IN05.4 says 193."""
    st = ExposureState(product=EPI_PRODUCTS[key])
    st.observe(25.0, days_at_25 * 24.0)
    assert st.vvm_budget_used_fraction == pytest.approx(1.0, rel=1e-3)


def test_vvm2_uses_its_own_two_points():
    st = ExposureState(product=OPV)
    st.observe(37.0, 48.0)
    assert st.vvm_budget_used_fraction == pytest.approx(1.0, rel=1e-6)
    assert vvm_activation_energy_j_per_mol(2.0) == pytest.approx(105_900, rel=0.01)


def test_mkt_still_uses_the_ich_convention():
    assert HEPB.activation_energy_j_per_mol == pytest.approx(83_144.63, rel=1e-6)
    assert HEPB.budget_activation_energy_j_per_mol == pytest.approx(119_300, rel=0.01)


# --- freezing is a sustained run, not a lifetime total ---------------------------
def test_scattered_noise_samples_do_not_add_up_to_a_freeze():
    st = ExposureState(product=HEPB)
    for _ in range(3):
        st.observe(-0.6, 5 / 60)
        st.observe(5.0, 30 * 24.0)
    assert st.minutes_below_freeze_point == pytest.approx(15.0)
    assert not st.freeze_event


def test_one_sustained_excursion_is_a_freeze():
    st = ExposureState(product=HEPB)
    for _ in range(3):
        st.observe(-0.6, 5 / 60)
    assert st.freeze_event


# --- the vial curve --------------------------------------------------------------------
def test_a_zero_length_reading_does_not_wipe_the_vial_lag():
    b = StockBatch("B", "F", "opv", added_epoch=T0, packaging="shipping_box",
                   initial_temp_c=25.0)
    b.observe(5.0, 0.0, T0)
    assert b.vial_temp_c == 25.0


def test_time_above_window_is_integrated_along_the_curve():
    """One midpoint for a whole hour booked 60 minutes above 6 degC for blood
    cooling from 10 degC; the exact figure is about 12.7."""
    b = StockBatch("B", "F", "whole_blood_red_cells", added_epoch=T0,
                   packaging="loose_vials", initial_temp_c=10.0)
    b.observe(3.0, 1.0, T0 + 3600)
    exact = 0.25 * math.log((10.0 - 3.0) / (6.0 - 3.0)) * 60.0
    assert b.in_vial.hours_above_threshold * 60.0 == pytest.approx(exact, abs=2.0)


def test_horizon_values_really_are_at_the_horizon():
    fridge = FridgeThermalProfile("F", k_per_hour=1.5)
    b = StockBatch("B", "F", "opv", added_epoch=T0, prior={"vvm_budget_used_fraction": 0.9})
    out = project_outage(fridge, [b], 5.0, 37.0, hours=24.0)["batches"][0]
    assert out["minutes_to_discard"] is not None
    assert out["budget_used_at_horizon"] > 1.2      # kept integrating after discard


# --- one reserve rule everywhere -----------------------------------------------------------
def test_the_reserve_is_capped_the_same_way_in_every_engine():
    fridge = FridgeThermalProfile("F", latent_reserve_hours=3.0, latent_reference_ambient_c=43.0)
    twin = AssetTwin.from_asset_record({"asset_id": "F", "k_per_hour": 0.5,
                                        "latent_reserve_hours": 3.0})
    cap = 3.0 * LATENT_RESERVE_MAX_MULTIPLE
    assert fridge._effective_reserve_hours(5.0, 6.0) == pytest.approx(cap)
    assert twin.effective_reserve_hours(5.0, 6.0) == pytest.approx(cap)


# --- the Monte Carlo ------------------------------------------------------------------------
def _window(hours):
    return InterruptionWindow(start_iso="2026-09-20T00:00:00+00:00",
                              expected_hours=hours, source="scheduled", scheduled=True)


def test_a_cold_start_is_not_counted_as_a_breach():
    fridge = FridgeThermalProfile("F", k_per_hour=0.8, setpoint_c=3.5,
                                  powered_swing_c=0.8, alarm_min_c=3.0)
    # A cool room, so the load cannot reach the upper limit within the hour:
    # any breach counted would be the starts sampled below 3 degC.
    r = simulate_storage_interruption(fridge, _window(1.0), HEPB, ambient_mean_c=10.0,
                                      ambient_std_c=0.3, trials=400, seed=42)
    # Before the fix a start below 3 degC counted as a breach three minutes in.
    # Now every breach is a real crossing of the upper limit, which from 3.5 degC
    # in a 10 degC room takes over an hour.
    assert r["p05_minutes_to_breach"] is None or r["p05_minutes_to_breach"] > 60


def test_a_short_window_is_simulated_for_its_real_length():
    fridge = FridgeThermalProfile("F", k_per_hour=2.0, powered_swing_c=0.0)
    r = simulate_storage_interruption(fridge, _window(0.099), HEPB, ambient_mean_c=30.0,
                                      ambient_std_c=0.0, trials=50, seed=42)
    exact = fridge.temp_after(5.0, 30.0, float(r["window"]["duration_hours_mean"]))
    assert r["mean_peak_temp_c"] == pytest.approx(exact, abs=0.3)


# --- the twin ----------------------------------------------------------------------------------
def test_identical_fits_do_not_read_as_drift():
    twin = AssetTwin.from_asset_record({"asset_id": "F", "k_per_hour": 0.8})
    from coldproof_sa.lib.digital_twin import CalibrationEvent
    for k in (0.80, 0.80, 0.81, 0.81):
        twin.calibration_history.append(CalibrationEvent(
            timestamp="2026-09-01T00:00:00+00:00", source="field", samples=12,
            ambient_c=30.0, k_measured=k, r_squared=0.99, k_before=0.8,
            k_after=0.8, accepted=True, reason="ok"))
    assert twin.drift_report()["status"] == "stable"


def test_a_naive_timestamp_does_not_crash_calibration():
    twin = AssetTwin.from_asset_record({"asset_id": "F", "k_per_hour": 0.8})
    temps = [30.0 + (5.0 - 30.0) * math.exp(-0.8 * i * 0.1) for i in range(20)]
    event = twin.calibrate_from_episode(temps, 0.1, 30.0, source="field",
                                        timestamp="2026-01-01T00:00:00")
    assert event is not None


def test_bounds_are_labelled_by_value_when_the_room_is_colder():
    twin = AssetTwin.from_asset_record({"asset_id": "F", "k_per_hour": 0.8})
    out = twin.predict_with_uncertainty(8.0, 2.0, 1.0)
    assert out["warm_bound_c"] >= out["cool_bound_c"]


# --- the service ----------------------------------------------------------------------------------
pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

DEST = "CLIN-KZN-01"


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    data = tmp_path_factory.mktemp("audit2_data")
    mp = pytest.MonkeyPatch()
    mp.setenv("COLDPROOF_DATA_DIR", str(data))
    mp.setenv("COLDPROOF_DB", str(data / "coldproof.sqlite3"))
    mp.setenv("COLDPROOF_AUTOCAL", "0")
    mp.setenv("COLDPROOF_FORECAST", "0")
    mp.delenv("COLDPROOF_AUTOREGISTER", raising=False)
    mp.delenv("COLDPROOF_SIGNING_KEY", raising=False)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    store_module = importlib.import_module("coldproof_sa.lib.store")
    store_module.reset_store()
    sys.modules.pop("app.backend", None)
    backend = importlib.import_module("app.backend")
    with TestClient(backend.app) as client:
        client.backend = backend
        yield client
    store_module.reset_store()
    sys.modules.pop("app.backend", None)
    mp.undo()


def _register(api, asset_id, product="hepatitis_b", doses=100):
    r = api.post("/v1/assets", json={"asset_id": asset_id, "facility_id": DEST,
                                     "product": product, "doses": doses,
                                     "sensor": "tmp117"})
    assert r.status_code == 200, r.text


def _post(api, asset_id, temps, start, step=600.0):
    epoch = start
    for t in temps:
        r = api.post("/v1/telemetry/incoming", json={
            "asset_id": asset_id, "temperature": t, "timestamp": epoch,
            "probe_origin": "local_sim", "sensor": "tmp117"})
        assert r.status_code == 200, r.text
        epoch += step
    return epoch


def _rebuild(api, asset_id):
    backend = api.backend
    st = backend.STATE[asset_id]
    fresh = backend.AssetState(st.asset_id, st.facility_id, st.kind, st.product_key, st.profile)
    fresh.sensor_key = st.sensor_key
    fresh.doses = st.pooled_doses
    backend._replay_stored_readings(fresh)
    return st, fresh


def test_a_restart_rebuilds_the_same_pooled_record(api):
    """Only the last 2,000 readings used to be replayed."""
    _register(api, "AUD-1")
    _post(api, "AUD-1", [20.0] * 2500, time.time() - 2500 * 60, step=60.0)
    live, rebuilt = _rebuild(api, "AUD-1")
    assert rebuilt.exposure.heat_dose_equiv_hours_37c == pytest.approx(
        live.exposure.heat_dose_equiv_hours_37c, rel=1e-6)


def test_late_readings_are_not_counted_twice(api):
    _register(api, "AUD-2")
    t = time.time() - 4 * 3600
    for offset in (0, 50, 10, 60):
        api.post("/v1/telemetry/incoming", json={
            "asset_id": "AUD-2", "temperature": 20.0, "timestamp": t + offset * 60,
            "probe_origin": "local_sim", "sensor": "tmp117"})
    live, rebuilt = _rebuild(api, "AUD-2")
    assert live.exposure.total_hours == pytest.approx(1.0, abs=1e-6)
    assert rebuilt.exposure.total_hours == pytest.approx(1.0, abs=1e-6)


def test_a_product_change_survives_a_restart(api):
    _register(api, "AUD-3")
    _post(api, "AUD-3", [20.0] * 30, time.time() - 6 * 3600)
    _register(api, "AUD-3", product="bcg")
    live, rebuilt = _rebuild(api, "AUD-3")
    assert live.exposure.total_hours == 0.0
    assert rebuilt.exposure.total_hours == 0.0


def test_a_back_dated_removal_stops_counting_at_the_removal(api):
    _register(api, "AUD-4", product="opv", doses=0)
    start = time.time() - 12 * 3600
    r = api.post("/v1/assets/AUD-4/stock", json={
        "batch_id": "A4", "doses": 50,
        "added_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(start))})
    assert r.status_code == 200, r.text
    _post(api, "AUD-4", [30.0] * 60, start + 60)            # 10 hot hours
    removed_at = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(start + 3600))
    r = api.post("/v1/assets/AUD-4/stock/A4/remove",
                 json={"reason": "used", "removed_at": removed_at})
    assert r.status_code == 200, r.text
    live_used = r.json()["batch"]["vvm_budget_used_fraction"]
    _, rebuilt = _rebuild(api, "AUD-4")
    assert rebuilt.batches["A4"].as_dict()["vvm_budget_used_fraction"] == pytest.approx(
        live_used, abs=1e-6)
    assert live_used < 0.05                                  # about one hour, not ten


def test_quantities_are_checked(api):
    _register(api, "AUD-5", product="opv", doses=0)
    assert api.post("/v1/assets/AUD-5/stock", json={"doses": 0}).status_code == 422
    assert api.post("/v1/assets/AUD-5/stock", json={"batch_id": "Q", "doses": 10}).status_code == 200
    r = api.post("/v1/assets/AUD-5/stock/Q/remove", json={"reason": "used", "doses": 500})
    assert r.status_code == 422


def test_a_mixed_fridge_is_judged_against_its_tightest_product(api):
    _register(api, "AUD-6", product="hexavalent_dtp_hepb_hib_ipv", doses=0)
    r = api.post("/v1/assets/AUD-6/stock", json={"batch_id": "RBC", "doses": 4,
                                                 "product": "whole_blood_red_cells"})
    assert r.status_code == 200, r.text
    snap = api.get("/v1/assets/AUD-6").json()
    assert snap["limits"]["upper_c"] == 6.0
    assert "whole_blood_red_cells" in snap["limits"]["governing_products"]
    lines = {c["asset_id"]: c for c in api.get(
        "/v1/dispatch/candidates", params={"max_tier": 3}).json()["candidates"]}
    assert lines["AUD-6"]["consignment"] == [{"product": "whole_blood_red_cells", "doses": 4}]


def test_an_empty_appliance_asks_for_nothing(api):
    _register(api, "AUD-7", product="opv", doses=0)
    api.post("/v1/assets/AUD-7/stock", json={"batch_id": "E", "doses": 10})
    api.post("/v1/assets/AUD-7/stock/E/remove", json={"reason": "used"})
    snap = api.get("/v1/assets/AUD-7").json()
    assert snap["disposition"] == "empty"
    assert snap["priority"]["tier"] >= 2 and snap["priority"]["doses_at_risk"] == 0
    ids = [c["asset_id"] for c in api.get(
        "/v1/dispatch/candidates", params={"max_tier": 3}).json()["candidates"]]
    assert "AUD-7" not in ids
    memo = api.post("/v1/briefing", json={"asset_id": "AUD-7"}).json()
    assert "holds no recorded stock" in str(memo)
    sim = api.post("/v1/storage/simulate", json={"asset_ids": ["AUD-7"],
                                                 "expected_hours": 6, "trials": 100}).json()
    assert sim["triage"][0]["recommended_action"] == "no_stock"


def test_a_dose_edit_on_a_batch_tracked_appliance_is_refused_politely(api):
    _register(api, "AUD-8", product="opv", doses=0)
    api.post("/v1/assets/AUD-8/stock", json={"batch_id": "D", "doses": 10})
    r = api.post("/v1/assets", json={"asset_id": "AUD-8", "facility_id": DEST,
                                     "product": "opv", "doses": 999})
    assert "dose_note" in r.json()
    assert api.get("/v1/assets/AUD-8").json()["doses"] == 10


def _chain(api, cid, product="opv"):
    r = api.post("/v1/consignments", json={
        "consignment_id": cid, "origin_id": "DEP-KZN-01", "destination_id": DEST,
        "doses": 20, "product": product, "handler_ref": "S1"})
    assert r.status_code == 200, r.text


def test_a_consignment_is_received_once_and_keeps_a_freeze_from_any_entry(api):
    _chain(api, "AUD-C1", product="hepatitis_b")
    api.post("/v1/consignments/AUD-C1/event", params={"event_type": "excursion"},
             json={"freeze_event": True, "minutes_below_freeze_point": 30.0})
    api.post("/v1/consignments/AUD-C1/event", params={"event_type": "leg_summary"},
             json={"heat_dose_equiv_hours_37c": 12.0})
    _register(api, "AUD-9", product="hepatitis_b", doses=0)
    r = api.post("/v1/assets/AUD-9/stock", json={"batch_id": "IN", "doses": 20,
                                                 "consignment_id": "AUD-C1"})
    assert r.status_code == 200, r.text
    assert r.json()["added"]["freeze_event"] is True
    again = api.post("/v1/assets/AUD-9/stock", json={"batch_id": "IN2", "doses": 20,
                                                     "consignment_id": "AUD-C1"})
    assert again.status_code == 409


def test_the_seal_checks_what_it_is_given(api):
    _chain(api, "AUD-C2")
    assert api.post("/v1/consignments/AUD-C2/seal", params={
        "facility_id": DEST, "batch_id": "X"}).status_code == 422
    assert api.post("/v1/consignments/AUD-C2/seal", params={
        "facility_id": DEST, "asset_id": "NOPE"}).status_code == 404
    assert api.post("/v1/consignments/AUD-C2/seal", params={
        "facility_id": DEST, "asset_id": "AUD-7"}).status_code == 409   # empty


def test_an_unsealed_consignment_is_never_called_usable(api):
    _chain(api, "AUD-C3")
    memo = api.post("/v1/briefing", json={"consignment_id": "AUD-C3"}).json()
    assert "not been assessed" in str(memo)
