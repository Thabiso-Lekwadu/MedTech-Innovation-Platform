"""Stock batches: fresh stock must not inherit old stock's history.

The defect: an appliance had one pooled exposure. Removing damaged vials and
putting fresh ones in left the fresh ones carrying the old heat dose, and a
restart rebuilt that pooled history from the stored readings, so a manual reset
did not survive either.

Library tests pin the fridge-to-vial link (thermal lag, Arrhenius acceleration,
the worse-of rule, time windows). API tests drive the service end to end,
including a rebuild of every batch from the store as a restart would do it.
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

from coldproof_sa.lib.potency import EPI_PRODUCTS                        # noqa: E402
from coldproof_sa.lib.stock import (                                      # noqa: E402
    StockBatch,
    ageing_now,
    arrhenius_factor,
    budget_burn_per_hour,
    exposure_from_dict,
    project_outage,
    stock_summary,
)
from coldproof_sa.lib.storage_risk import FridgeThermalProfile           # noqa: E402

T0 = 1_800_000_000.0
OPV = EPI_PRODUCTS["opv"]


def _feed(batches, temps, step_s=300.0, start=T0):
    epoch = start
    for temp in temps:
        epoch += step_s
        for b in batches:
            b.observe(temp, step_s / 3600.0, epoch)
    return epoch


# --- the Arrhenius link ------------------------------------------------------
def test_ageing_factor_is_one_at_storage_temperature_and_rises_with_heat():
    assert arrhenius_factor(5.0, 5.0, OPV) == pytest.approx(1.0)
    assert arrhenius_factor(15.0, 5.0, OPV) > 2.5
    assert arrhenius_factor(25.0, 5.0, OPV) > arrhenius_factor(15.0, 5.0, OPV)


def test_no_budget_is_spent_at_or_below_the_label_limit():
    assert budget_burn_per_hour(8.0, OPV) == 0.0
    assert budget_burn_per_hour(37.0, OPV) == pytest.approx(1.0 / 48.0)
    assert budget_burn_per_hour(20.0, EPI_PRODUCTS["whole_blood_red_cells"]) is None


def test_ageing_now_gives_time_left_at_the_current_temperature():
    out = ageing_now(37.0, OPV, used_fraction=0.25)
    assert out["hours_to_review_at_this_temp"] == pytest.approx(12.0, rel=1e-3)
    assert out["hours_to_discard_at_this_temp"] == pytest.approx(36.0, rel=1e-3)


# --- air to vial --------------------------------------------------------------
def test_vials_in_a_carton_lag_the_air():
    b = StockBatch("B", "F", "opv", added_epoch=T0, packaging="carton")
    b.observe(5.0, 0.0, T0)
    b.observe(15.0, 0.75, T0 + 0.75 * 3600)
    expected = 15.0 + (5.0 - 15.0) * math.exp(-1.0)
    assert b.vial_temp_c == pytest.approx(expected, abs=1e-6)


def test_the_verdict_is_never_better_than_the_probe():
    lagged = StockBatch("L", "F", "opv", added_epoch=T0, packaging="shipping_box")
    plain = StockBatch("P", "F", "opv", added_epoch=T0, packaging="as_probe")
    _feed([lagged, plain], [5.0] + [37.0] * 12 * 26)   # 26 h at 37 degC
    assert plain.verdict()["status"] == "review"
    assert lagged.verdict()["status"] == "review"
    assert lagged.verdict()["basis"] == "probe"


def test_a_freeze_the_probe_saw_is_not_argued_away_by_packaging():
    b = StockBatch("B", "F", "hepatitis_b", added_epoch=T0, packaging="shipping_box")
    _feed([b], [5.0] + [-3.0] * 4)                     # 20 min at -3 degC
    assert not b.in_vial.freeze_event                  # the box buffered it
    assert b.verdict()["status"] == "discard"
    assert b.verdict()["reason"] == "freeze_excursion"
    assert b.as_dict()["freeze_event"] is True


# --- time windows ---------------------------------------------------------------
def test_a_batch_only_counts_readings_while_it_was_in_the_fridge():
    old = StockBatch("OLD", "F", "opv", added_epoch=T0)
    new = StockBatch("NEW", "F", "opv", added_epoch=T0 + 24 * 3600)
    end = _feed([old, new], [37.0] * 12 * 24)          # a hot first day
    _feed([old, new], [5.0] * 12 * 24, start=end)
    assert old.at_probe.vvm_budget_used_fraction == pytest.approx(0.5, rel=0.02)
    assert new.at_probe.vvm_budget_used_fraction == 0.0
    assert new.verdict()["status"] == "usable"


def test_a_removed_batch_stops_counting():
    b = StockBatch("B", "F", "opv", added_epoch=T0)
    b.remove(T0 + 3600, "used")
    _feed([b], [37.0] * 24)
    assert b.at_probe.total_hours == pytest.approx(1.0)


def test_carried_in_history_is_restored_exactly():
    src = StockBatch("S", "F", "opv", added_epoch=T0)
    _feed([src], [5.0, 20.0, 30.0, 9.0] * 10)
    data = src.at_probe.as_dict()
    copy = exposure_from_dict(OPV, data)
    assert copy.heat_dose_equiv_hours_37c == pytest.approx(src.at_probe.heat_dose_equiv_hours_37c)
    assert copy.mkt_c == pytest.approx(src.at_probe.mkt_c, abs=1e-3)   # as_dict rounds MKT


# --- fridge forecast to batch forecast ----------------------------------------------
def test_the_same_outage_costs_a_half_spent_batch_more_than_a_fresh_one():
    fridge = FridgeThermalProfile("F", k_per_hour=0.8)
    fresh = StockBatch("FRESH", "F", "opv", added_epoch=T0, doses=100)
    tired = StockBatch("TIRED", "F", "opv", added_epoch=T0, doses=100,
                       prior={"vvm_budget_used_fraction": 0.45})
    out = project_outage(fridge, [fresh, tired], 5.0, 30.0, hours=24.0)
    by_id = {b["batch_id"]: b for b in out["batches"]}
    assert out["fridge_minutes_to_limit"] is not None
    assert by_id["TIRED"]["minutes_to_review"] is not None
    assert (by_id["FRESH"]["minutes_to_review"] is None
            or by_id["FRESH"]["minutes_to_review"] > by_id["TIRED"]["minutes_to_review"])
    # A batch can outlast the air breach: heat damage is a budget.
    assert by_id["TIRED"]["minutes_to_review"] > out["fridge_minutes_to_limit"]
    assert out["batches"][0]["batch_id"] == "TIRED"


def test_an_ice_lined_fridge_delays_every_batch():
    plain = FridgeThermalProfile("P", k_per_hour=0.8)
    ilr = FridgeThermalProfile("I", k_per_hour=0.3, latent_reserve_hours=18.0)
    batch = StockBatch("T", "F", "opv", added_epoch=T0,
                       prior={"vvm_budget_used_fraction": 0.45})
    a = project_outage(plain, [batch], 5.0, 30.0, hours=24.0)["batches"][0]
    b = project_outage(ilr, [batch], 5.0, 30.0, hours=24.0)["batches"][0]
    assert b["minutes_to_review"] is None or b["minutes_to_review"] > a["minutes_to_review"]


def test_summary_follows_the_worst_active_batch():
    good = StockBatch("G", "F", "opv", added_epoch=T0, doses=50)
    bad = StockBatch("X", "F", "opv", added_epoch=T0, doses=20,
                     prior={"vvm_budget_used_fraction": 1.2})
    assert stock_summary([good, bad])["disposition"] == "discard"
    bad.remove(T0 + 1, "discarded")
    summary = stock_summary([good, bad])
    assert summary["disposition"] == "usable" and summary["doses"] == 50


def test_unknown_packaging_and_product_are_refused():
    with pytest.raises(ValueError):
        StockBatch("B", "F", "opv", added_epoch=T0, packaging="bubble_wrap")
    with pytest.raises(ValueError):
        StockBatch("B", "F", "not_a_vaccine", added_epoch=T0)


# --- the service -------------------------------------------------------------------
pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

DEST = "CLIN-KZN-01"


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    data = tmp_path_factory.mktemp("stock_data")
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


def _post_readings(api, asset_id, temps, start_epoch, step_s=600.0):
    epoch = start_epoch
    for temp in temps:
        r = api.post("/v1/telemetry/incoming", json={
            "asset_id": asset_id, "temperature": temp, "timestamp": epoch,
            "probe_origin": "local_sim", "sensor": "tmp117"})
        assert r.status_code == 200, r.text
        epoch += step_s
    return epoch


@pytest.fixture(scope="module")
def stocked(api):
    """An appliance whose stock sat through 26 h at 37 degC, then cooled."""
    r = api.post("/v1/assets", json={"asset_id": "STK-1", "facility_id": DEST,
                                     "product": "opv", "doses": 100,
                                     "sensor": "tmp117"})
    assert r.status_code == 200, r.text
    start = time.time() - 30 * 3600
    epoch = _post_readings(api, "STK-1", [37.0] * (26 * 6), start)
    _post_readings(api, "STK-1", [5.0] * 12, epoch)
    return start


def test_pooled_until_a_batch_is_recorded(api, stocked):
    snap = api.get("/v1/assets/STK-1").json()
    assert snap["stock_tracking"] == "pooled"
    assert snap["disposition"] == "review"
    body = api.get("/v1/assets/STK-1/stock").json()
    assert body["pooled_stock"]["doses"] == 100


def test_fresh_stock_does_not_inherit_the_old_heat_dose(api, stocked):
    r = api.post("/v1/assets/STK-1/stock", json={
        "batch_id": "FRESH-1", "vials": 10, "packaging": "carton", "lot": "L42"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["adopted_existing"]["batch_id"] == "STK-1-EXISTING"
    assert body["adopted_existing"]["disposition"] == "review"
    assert body["added"]["vvm_budget_used_fraction"] == 0.0
    assert body["added"]["disposition"] == "usable"
    snap = api.get("/v1/assets/STK-1").json()
    assert snap["stock_tracking"] == "batches"
    assert snap["disposition"] == "review"          # the worst batch governs
    assert snap["doses"] == 100 + 10 * EPI_PRODUCTS["opv"].doses_per_vial


def test_readings_after_delivery_age_both_batches_identically(api, stocked):
    before = {b["batch_id"]: b for b in api.get("/v1/assets/STK-1/stock").json()["batches"]}
    _post_readings(api, "STK-1", [5.0] * 6, time.time() - 400, step_s=60.0)
    after = {b["batch_id"]: b for b in api.get("/v1/assets/STK-1/stock").json()["batches"]}
    assert after["FRESH-1"]["vvm_budget_used_fraction"] == 0.0
    assert (after["STK-1-EXISTING"]["vvm_budget_used_fraction"]
            == pytest.approx(before["STK-1-EXISTING"]["vvm_budget_used_fraction"]))


def test_removing_the_damaged_stock_clears_the_appliance(api, stocked):
    r = api.post("/v1/assets/STK-1/stock/STK-1-EXISTING/remove",
                 json={"reason": "discarded", "note": "heat excursion"})
    assert r.status_code == 200, r.text
    assert r.json()["exposure_at_removal"]["disposition"] == "review"
    snap = api.get("/v1/assets/STK-1").json()
    assert snap["disposition"] == "usable"
    assert snap["doses"] == 10 * EPI_PRODUCTS["opv"].doses_per_vial
    again = api.post("/v1/assets/STK-1/stock/STK-1-EXISTING/remove",
                     json={"reason": "discarded"})
    assert again.status_code == 409


def test_every_batch_survives_a_rebuild_from_the_store(api, stocked):
    backend = api.backend
    st = backend.STATE["STK-1"]
    before = {k: b.as_dict() for k, b in st.batches.items()}
    st.batches = {}
    backend._attach_batches(st)
    after = {k: b.as_dict() for k, b in st.batches.items()}
    assert set(after) == set(before)
    for key in before:
        assert after[key]["active"] == before[key]["active"]
        assert after[key]["vvm_budget_used_fraction"] == pytest.approx(
            before[key]["vvm_budget_used_fraction"], abs=1e-6)
    assert after["FRESH-1"]["vvm_budget_used_fraction"] == 0.0


def test_a_back_dated_delivery_replays_what_it_went_through(api, stocked):
    added = time.gmtime(stocked + 2 * 3600)
    iso = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", added)
    r = api.post("/v1/assets/STK-1/stock", json={
        "batch_id": "BACK-1", "doses": 40, "added_at": iso})
    assert r.status_code == 200, r.text
    used = r.json()["added"]["vvm_budget_used_fraction"]
    assert used == pytest.approx(24.0 / 48.0, rel=0.05)     # 24 of the 26 hot hours


def test_partial_removal_reduces_the_count(api, stocked):
    r = api.post("/v1/assets/STK-1/stock/BACK-1/remove",
                 json={"reason": "used", "doses": 15})
    assert r.status_code == 200, r.text
    assert r.json()["partial"] is True
    assert r.json()["batch"]["doses"] == 25 and r.json()["batch"]["active"]


def test_the_outlook_ranks_batches_by_how_soon_an_outage_hurts_them(api, stocked):
    r = api.post("/v1/assets/STK-1/stock", json={
        "batch_id": "TIRED-1", "doses": 20, "prior_budget_used_fraction": 0.45})
    assert r.status_code == 200, r.text
    body = api.get("/v1/assets/STK-1/stock", params={"ambient_c": 32.0}).json()
    outlook = body["outage_outlook"]
    assert outlook["air_curve"][0]["air_c"] <= 8.0
    ranked = [b["batch_id"] for b in outlook["batches"]]
    assert ranked.index("TIRED-1") < ranked.index("FRESH-1")
    snap = api.get("/v1/assets/STK-1").json()
    assert "stock_outlook" in snap


def test_sealing_a_named_batch_carries_that_batch_only(api, stocked):
    r = api.post("/v1/consignments", json={
        "consignment_id": "STK-CON-1", "origin_id": "DEP-KZN-01",
        "destination_id": DEST, "doses": 20, "product": "opv", "handler_ref": "S1"})
    assert r.status_code == 200, r.text
    r = api.post("/v1/consignments/STK-CON-1/seal", params={
        "facility_id": DEST, "asset_id": "STK-1", "batch_id": "TIRED-1"})
    assert r.status_code == 200, r.text
    event = r.json()["epi_stock_event"]
    assert event["vvm_budget_used_fraction"] == pytest.approx(0.45, abs=0.01)


def test_stock_received_from_a_consignment_carries_its_history(api, stocked):
    r = api.post("/v1/assets", json={"asset_id": "STK-2", "facility_id": DEST,
                                     "product": "opv", "doses": 0})
    assert r.status_code == 200, r.text
    r = api.post("/v1/assets/STK-2/stock", json={
        "batch_id": "IN-1", "doses": 20, "consignment_id": "STK-CON-1"})
    assert r.status_code == 200, r.text
    added = r.json()["added"]
    assert added["carried_in"] is True
    assert added["vvm_budget_used_fraction"] == pytest.approx(0.45, abs=0.01)
    assert r.json()["adopted_existing"] is None


def test_bad_requests_are_refused(api, stocked):
    assert api.post("/v1/assets/NOPE/stock", json={"doses": 1}).status_code == 404
    assert api.post("/v1/assets/STK-1/stock", json={}).status_code == 422
    assert api.post("/v1/assets/STK-1/stock", json={
        "doses": 1, "packaging": "bubble_wrap"}).status_code == 422
    assert api.post("/v1/assets/STK-1/stock", json={
        "batch_id": "FRESH-1", "doses": 1}).status_code == 409
    assert api.post("/v1/assets/STK-1/stock/FRESH-1/remove",
                    json={"reason": "lost"}).status_code == 422
    assert api.get("/v1/stock/ageing", params={"product": "opv",
                                               "temp_c": 12}).status_code == 200
    assert api.get("/v1/stock/options").json()["default_packaging"] == "as_probe"
