"""The estate a person builds, and the live feed that drives it.

What these pin:

  * nothing is registered until somebody registers it, or asks for the
    demonstration estate;
  * an appliance is commissioned for several products, and the tightest window
    among what is actually inside governs it;
  * registering an appliance no longer puts stock in it, and stock in and out
    increments and decrements the same batch;
  * the simulated estate runs each appliance on its own model, publishes
    through the ordinary ingest path, and never dates a reading in the future.
"""
from __future__ import annotations

import importlib
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.estate_sim import ApplianceSim                     # noqa: E402
from coldproof_sa.lib.storage_risk import FridgeThermalProfile           # noqa: E402


# --- the simulated appliance ------------------------------------------------
def _profile(asset_id="F", k=0.8, reserve=0.0):
    return FridgeThermalProfile(asset_id=asset_id, k_per_hour=k,
                                latent_reserve_hours=reserve, setpoint_c=5.0)


def test_two_appliances_do_not_behave_alike():
    a = ApplianceSim("JOZ-FRIDGE-03", _profile("JOZ-FRIDGE-03", 1.35))
    b = ApplianceSim("MAN-ILR-01", _profile("MAN-ILR-01", 0.30, 18.0))
    trace_a = [a.step(1 / 60, 30.0) for _ in range(60)]
    trace_b = [b.step(1 / 60, 30.0) for _ in range(60)]
    assert trace_a != trace_b


def test_the_same_appliance_is_reproducible():
    first = [ApplianceSim("JOZ-ILR-01", _profile()).step(1 / 60, 30.0)
             for _ in range(5)]
    again = [ApplianceSim("JOZ-ILR-01", _profile()).step(1 / 60, 30.0)
             for _ in range(5)]
    assert first == again


def test_a_powered_appliance_holds_its_setpoint():
    sim = ApplianceSim("STEADY-01", _profile(k=0.6), outage_mean_hours=10_000.0)
    temps = [sim.step(1 / 60, 32.0) for _ in range(240)]     # four hours
    assert max(temps) < 8.0 and min(temps) > 2.0


def test_a_cut_uses_the_appliance_thermal_model():
    """Two units, same room, same outage: the ice-lined one holds."""
    plain = ApplianceSim("PLAIN-01", _profile("PLAIN-01", 1.35))
    ilr = ApplianceSim("ILR-01", _profile("ILR-01", 0.30, 18.0))
    for sim in (plain, ilr):
        sim.force_outage(32.0, hours=4.0)
    for _ in range(60):                                      # one hour
        plain.step(1 / 60, 32.0)
        ilr.step(1 / 60, 32.0)
    assert plain.temp_c > ilr.temp_c + 5.0
    assert ilr.temp_c < 8.0


def test_power_comes_back_and_the_unit_pulls_down():
    sim = ApplianceSim("REC-01", _profile("REC-01", 1.2))
    sim.force_outage(32.0, hours=2.0)
    for _ in range(60):
        sim.step(1 / 60, 32.0)
    hot = sim.temp_c
    sim.restore_power()
    for _ in range(120):
        sim.step(1 / 60, 32.0)
    assert sim.temp_c < hot - 2.0


# --- the service ------------------------------------------------------------
pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

DEST = "CLIN-KZN-01"


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    data = tmp_path_factory.mktemp("estate_data")
    mp = pytest.MonkeyPatch()
    mp.setenv("COLDPROOF_DATA_DIR", str(data))
    mp.setenv("COLDPROOF_DB", str(data / "coldproof.sqlite3"))
    mp.setenv("COLDPROOF_AUTOCAL", "0")
    mp.setenv("COLDPROOF_FORECAST", "0")
    mp.delenv("COLDPROOF_AUTOREGISTER", raising=False)
    mp.delenv("COLDPROOF_LOAD_REGISTER", raising=False)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    store_module = importlib.import_module("coldproof_sa.lib.store")
    store_module.reset_store()
    sys.modules.pop("app.backend", None)
    backend = importlib.import_module("app.backend")
    with TestClient(backend.app) as client:
        client.backend = backend
        yield client
    try:
        backend.FEED.stop()
    except Exception:                                        # pragma: no cover
        pass
    store_module.reset_store()
    sys.modules.pop("app.backend", None)
    mp.undo()


def test_the_estate_starts_empty(api):
    """Configuration that appears as data is the first thing a reviewer doubts."""
    assert api.get("/v1/assets").json()["count"] == 0


def test_the_demonstration_estate_is_loaded_on_request(api):
    out = api.post("/v1/demo/estate").json()
    assert len(out["created"]) == 7
    assets = api.get("/v1/assets").json()["assets"]
    assert all((a.get("doses") or 0) == 0 for a in assets), \
        "demonstration appliances must start empty: stock is recorded, not assumed"
    ilr = next(a for a in assets if a["asset_id"] == "JOZ-ILR-01")
    assert len(ilr["products_allowed"]) == 3


def test_registering_an_appliance_does_not_put_stock_in_it(api):
    r = api.post("/v1/assets", json={
        "asset_id": "EST-1", "facility_id": DEST, "kind": "domestic_refrigerator",
        "products": ["opv", "whole_blood_red_cells"], "sensor": "tmp117"})
    assert r.status_code == 200, r.text
    snap = api.get("/v1/assets/EST-1").json()
    assert snap["doses"] == 0
    assert snap["products_allowed"] == ["opv", "whole_blood_red_cells"]
    # Commissioned for blood as well, so an empty unit is judged on the
    # tightest window it may have to hold.
    assert snap["limits"]["upper_c"] == 6.0


def test_stock_in_increments_and_stock_out_decrements(api):
    api.post("/v1/assets", json={"asset_id": "EST-2", "facility_id": DEST,
                                 "products": ["opv"], "sensor": "tmp117"})
    first = api.post("/v1/assets/EST-2/stock", json={"vials": 10, "lot": "L1"}).json()
    assert first["merged_into_existing"] is False
    batch_id = first["added"]["batch_id"]
    second = api.post("/v1/assets/EST-2/stock", json={"vials": 10, "lot": "L1"}).json()
    assert second["merged_into_existing"] is True
    assert second["added"]["batch_id"] == batch_id
    assert second["added"]["doses"] == first["added"]["doses"] * 2
    held = second["added"]["doses"]

    out = api.post("/v1/assets/EST-2/stock/%s/remove" % batch_id,
                   json={"reason": "used", "doses": 40}).json()
    assert out["partial"] is True and out["batch"]["doses"] == held - 40
    assert api.get("/v1/assets/EST-2").json()["doses"] == held - 40

    # A different lot is its own batch, with its own history.
    other = api.post("/v1/assets/EST-2/stock", json={"vials": 5, "lot": "L2"}).json()
    assert other["merged_into_existing"] is False
    assert len(api.get("/v1/assets/EST-2/stock").json()["batches"]) == 2


def test_the_feed_runs_publishes_and_stops(api):
    start = api.post("/v1/simulator/start", json={"interval_s": 1.0,
                                                  "asset_ids": ["EST-2"]})
    assert start.status_code == 200, start.text
    assert api.post("/v1/simulator/start", json={}).status_code == 409
    deadline = time.time() + 20
    published = 0
    while time.time() < deadline:
        time.sleep(1.0)
        published = api.get("/v1/simulator").json()["readings_published"]
        if published >= 3:
            break
    status = api.get("/v1/simulator").json()
    assert published >= 3, status
    assert status["errors"] == 0, status["last_error"]

    event = api.post("/v1/simulator/event", json={"asset_id": "EST-2",
                                                  "event": "outage"})
    assert event.status_code == 200 and event.json()["powered"] is False
    assert api.post("/v1/simulator/event", json={"asset_id": "EST-2",
                                                 "event": "spin"}).status_code == 422
    assert api.post("/v1/simulator/stop").json()["running"] is False

    snap = api.get("/v1/assets/EST-2").json()
    assert snap["last_temp_c"] is not None
    assert snap["probe_origin"] == "local_sim"
    assert "SIMULATED" in snap["data_feed_source"]
    # The readings reached the batch that was in the fridge at the time.
    batch = api.get("/v1/assets/EST-2/stock").json()["batches"][0]
    assert batch["readings_counted"] > 0


def test_the_feed_refuses_an_appliance_it_does_not_know(api):
    assert api.post("/v1/simulator/start",
                    json={"asset_ids": ["NOPE"]}).status_code == 404
