"""The breakdown model through the service: API, continuous training, MLOps.

End to end against the real FastAPI app and a real store: sensor readings go
in through /v1/telemetry/incoming, the continuous-training worker is driven
one tick at a time, and predictions, the breakdown log, the registry and drift
come back out through /v1/ml/* and /v1/maintenance/*.
"""
from __future__ import annotations

import importlib
import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]

# Small and fast: about seven seconds a training run.
ML_CONFIG = {"sim_appliances": 30, "sim_days": 400, "max_iter": 150, "min_train_events": 12,
             "retrain_after_new_readings": 200, "min_hours_between_trainings": 0.0,
             "worker_poll_seconds": 0.2}
HERE, ELSEWHERE = "CLIN-KZN-01", "CLIN-KZN-02"
DAY = 86400.0


def _boot(tmp, mp, config=ML_CONFIG):
    mp.setenv("COLDPROOF_DATA_DIR", str(tmp))
    mp.setenv("COLDPROOF_DB", str(tmp / "coldproof.sqlite3"))
    mp.setenv("COLDPROOF_ML_REGISTRY", str(tmp / "registry"))
    mp.setenv("COLDPROOF_ML_CONFIG", json.dumps(config))
    mp.setenv("COLDPROOF_ML_AUTO", "0")
    mp.setenv("COLDPROOF_AUTOCAL", "0")
    mp.setenv("COLDPROOF_FORECAST", "0")
    mp.delenv("COLDPROOF_SERVICE_TOKEN", raising=False)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    importlib.import_module("coldproof_sa.lib.store").reset_store()
    sys.modules.pop("app.backend", None)
    return importlib.import_module("app.backend")


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("ml_api")
    mp = pytest.MonkeyPatch()
    backend = _boot(tmp, mp)
    with TestClient(backend.app) as client:
        client.backend = backend
        client.tmp = tmp
        client.mp = mp
        yield client
    importlib.import_module("coldproof_sa.lib.store").reset_store()
    sys.modules.pop("app.backend", None)
    mp.undo()


def _register(api, asset_id, kind="domestic_refrigerator", facility=HERE):
    r = api.post("/v1/assets", json={"asset_id": asset_id, "facility_id": facility,
                                     "kind": kind, "product": "opv", "doses": 10})
    assert r.status_code == 200, r.text


def _feed(api, asset_id, days, start=None, warm=0.0):
    start = time.time() - days * DAY if start is None else start
    n = int(days * 48)
    for i in range(n):
        temp = 5.0 + 0.6 * ((i % 4) - 1.5) + warm * i / n
        r = api.post("/v1/telemetry/incoming", json={
            "asset_id": asset_id, "temperature": round(temp, 3),
            "timestamp": start + i * 1800.0, "probe_origin": "field"})
        assert r.status_code in (200, 202), r.text
    return n


# ---------------------------------------------------------------------------
def test_the_transformer_is_gone_and_the_briefing_remains(api):
    assert api.get("/v1/ai/status").status_code == 404
    assert api.post("/v1/ai/advisory", json={"asset_id": "X"}).status_code in (404, 405)
    assert "ai" not in api.get("/health").json()
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "transformers" not in pyproject and "torch" not in pyproject


def test_before_any_training_the_api_says_so(api):
    status = api.get("/v1/ml/status").json()
    assert status["production_version"] is None and status["next_training_reason"] == "bootstrap"
    for path in ("/v1/ml/model", "/v1/ml/predictions"):
        r = api.get(path)
        assert r.status_code == 503 and "No breakdown model" in r.json()["detail"], path


def test_sensor_data_flows_in_and_the_first_model_is_trained_validated_and_promoted(api):
    _register(api, "OTHER-1", facility=ELSEWHERE)            # another hospital's fridge
    _feed(api, "OTHER-1", 9)
    r = api.post("/v1/deployment/reference", json={"facility_id": HERE})
    assert r.status_code == 200, r.text
    _register(api, "F-1")
    _register(api, "F-2", kind="ice_lined_refrigerator")
    _register(api, "BOX-1", kind="cooler_box")
    _feed(api, "F-1", 12)
    _feed(api, "F-2", 12, warm=4.0)
    svc = api.backend.ml_service()
    done = svc.tick()                                        # what the worker does
    run = done["train"]
    assert run["trigger"] == "bootstrap" and run["status"] == "promoted", run
    assert run["provenance"] == "simulated"
    card = api.get("/v1/ml/model").json()
    assert card["gate"]["passed"] and card["version"] == run["version"]
    assert card["metrics"]["candidate"]["c_index"] > card["metrics"]["baseline"]["c_index"]
    assert card["data"]["validation_cutoff"] < card["data"]["window"]["end"]
    runs = api.get("/v1/ml/runs").json()["runs"]
    assert runs[0]["status"] == "promoted" and runs[0]["trigger"] == "bootstrap"


def test_predictions_rank_this_facility_only_and_explain_what_they_cannot_score(api):
    body = api.get("/v1/ml/predictions").json()
    assert "SIMULATED" in body["provenance_note"]
    by = {p["asset_id"]: p for p in body["predictions"]}
    assert "OTHER-1" not in by                               # out of scope, not even listed
    assert by["F-1"]["status"] == "ok" and 0 <= by["F-1"]["p_30d"] <= 1
    assert by["F-1"]["p_7d"] <= by["F-1"]["p_30d"] <= by["F-1"]["p_90d"]
    assert by["BOX-1"]["status"] == "not_applicable"
    risks = [p["p_30d"] for p in body["predictions"] if p["p_30d"] is not None]
    assert risks == sorted(risks, reverse=True)
    assert api.get("/v1/ml/predictions/OTHER-1").status_code == 404
    one = api.get("/v1/ml/predictions/F-1").json()
    assert [pt["day"] for pt in one["survival_curve"]] == [0, 7, 14, 30, 60, 90]
    assert set(one["features"]) == set(api.get("/v1/ml/model").json()["features"])
    ex = one["explanation"]
    assert ex["sum_of_contributions"] == pytest.approx(ex["difference"], abs=1e-6)
    assert ex["summary"].startswith("The model puts this appliance")
    assert by["F-1"]["why"] and isinstance(by["F-1"]["top_factors"], list)
    hist = api.get("/v1/ml/predictions/F-1/history").json()["history"]
    assert hist and hist[0]["model_version"] and "top_factors" in hist[0]
    assert api.get("/v1/ml/predictions/OTHER-1/history").status_code == 404
    card = api.get("/v1/ml/model").json()
    assert card["explainability"]["inputs_personal_information"] is False
    assert api.get("/v1/ml/predictions", params={"tier": "nonsense"}).status_code == 422


def test_the_twin_gains_a_breakdown_forecast_and_its_thermal_model_is_unchanged(api):
    twin = api.backend.twins().get("F-1")
    r = api.get("/v1/twins/F-1").json()
    assert r["breakdown_forecast"]["status"] == "ok"
    for key, value in twin.summary().items():
        assert r[key] == json.loads(json.dumps(value, default=str)), key


def test_new_readings_trigger_retraining_automatically(api):
    svc = api.backend.ml_service()
    assert svc.retrain_reason() is None
    _feed(api, "F-1", 5, start=time.time() - 5 * DAY + 900)  # 240 new readings
    assert svc.retrain_reason() == "new_readings"
    result = svc.tick()["train"]
    assert result["trigger"] == "new_readings"
    assert result["status"] in ("promoted", "rejected")
    versions = api.get("/v1/ml/models").json()["versions"]
    assert len(versions) == 2
    assert [v["stage"] for v in versions].count("production") == 1


def test_a_recorded_breakdown_is_validated_logged_and_triggers_retraining(api):
    bad = [({"asset_id": "NOPE", "occurred_at": "2026-10-01T08:00:00+02:00"}, 404),
           ({"asset_id": "OTHER-1", "occurred_at": "2026-10-01T08:00:00+02:00"}, 404),
           ({"asset_id": "F-1", "occurred_at": "2026-10-01 08:00"}, 422),
           ({"asset_id": "F-1", "occurred_at": "2099-01-01T00:00:00+00:00"}, 422),
           ({"asset_id": "F-1", "occurred_at": "2026-10-01T08:00:00+02:00",
             "failure_mode": "gremlins"}, 422),
           ({"asset_id": "F-1", "occurred_at": "2026-10-02T08:00:00+02:00",
             "restored_at": "2026-10-01T08:00:00+02:00"}, 422)]
    for body, code in bad:
        assert api.post("/v1/maintenance/breakdowns", json=body).status_code == code, body
    occurred = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 3600))
    r = api.post("/v1/maintenance/breakdowns", json={
        "asset_id": "F-1", "occurred_at": occurred, "failure_mode": "compressor",
        "reported_by": "tech 12", "note": "compressor not starting"})
    assert r.status_code == 200 and r.json()["source"] == "field"
    again = api.post("/v1/maintenance/breakdowns", json={
        "asset_id": "F-1", "occurred_at": occurred, "failure_mode": "compressor"})
    assert again.json()["created"] is False                  # idempotent
    assert api.get("/v1/ml/predictions/F-1").json()["status"] == "under_repair"
    svc = api.backend.ml_service()
    assert svc.due_reason() == "new_breakdowns"
    listed = api.get("/v1/maintenance/breakdowns").json()
    assert listed["count"] == 1 and "compressor" in listed["failure_modes"]
    bid = r.json()["id"]
    assert api.post(f"/v1/maintenance/breakdowns/{bid}/restore",
                    json={"restored_at": "2020-01-01T00:00:00+00:00"}).status_code == 422
    restored = api.post(f"/v1/maintenance/breakdowns/{bid}/restore", json={
        "restored_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())})
    assert restored.status_code == 200 and restored.json()["restored_at"]
    assert api.post("/v1/maintenance/breakdowns/999/restore",
                    json={"restored_at": occurred}).status_code == 404
    assert svc.tick()["train"]["trigger"] == "new_breakdowns"


def test_predict_from_supplied_readings(api):
    now = time.time()
    readings = [{"measured_at": now - (10 * DAY) + i * 1800, "temp_c": 5.0 + 0.4 * (i % 3)}
                for i in range(480)]
    readings += [{"measured_at": "garbage", "temp_c": 5}, {"measured_at": now, "temp_c": 85.0}]
    r = api.post("/v1/ml/predict", json={"kind": "domestic_refrigerator", "readings": readings})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "ok" and 0 <= out["p_30d"] <= 1 and out["survival_curve"]
    assert out["explanation"]["summary"]
    assert out["data_quality"]["quarantined"] == {"unparseable_time": 1, "out_of_range": 1}
    short = api.post("/v1/ml/predict", json={"readings": readings[:48]}).json()
    assert short["status"] == "insufficient_history"
    assert api.post("/v1/ml/predict", json={"kind": "cooler_box",
                                            "readings": readings}).status_code == 422
    assert api.post("/v1/ml/predict", json={"readings": []}).status_code == 422


def test_drift_is_checked_after_scoring_and_can_be_requested(api):
    report = api.get("/v1/ml/drift").json()
    for key in ("data_drift", "prediction_drift", "performance_drift", "retrain", "reasons"):
        assert key in report
    assert report["performance_drift"]["status"] == "not_assessable"
    fresh = api.post("/v1/ml/drift/check").json()
    assert fresh["model_version"] == api.get("/v1/ml/status").json()["production_version"]


def test_a_version_can_be_rolled_back_by_hand(api):
    versions = api.get("/v1/ml/models").json()
    first = versions["versions"][0]["version"]
    assert api.post(f"/v1/ml/models/{first}/promote", json={}).status_code == 422
    r = api.post(f"/v1/ml/models/{first}/promote", json={"reason": "roll back after review"})
    assert r.status_code == 200 and r.json()["production"] == first
    assert api.get("/v1/ml/model").json()["version"] == first
    assert api.post("/v1/ml/models/v9999/promote",
                    json={"reason": "nothing"}).status_code == 404
    entry = api.get(f"/v1/ml/models/{first}").json()["entry"]
    assert entry["history"][-1]["reason"].startswith("manual:")


def test_a_restart_picks_up_where_it_left_off_and_does_not_retrain(api, tmp_path):
    from coldproof_sa.lib.breakdown.registry import ModelRegistry
    from coldproof_sa.lib.breakdown.service import BreakdownService, store_data_source
    from coldproof_sa.lib.store import ColdProofStore

    store = ColdProofStore(api.tmp / "coldproof.sqlite3")
    svc = BreakdownService(ModelRegistry(api.tmp / "registry"), store_data_source(store),
                           api.backend.ML_CONFIG)
    assert svc.due_reason() in ("new_breakdowns", "new_readings")   # knows nothing yet
    svc.restore()
    assert svc.due_reason() is None
    store.close()


def test_retrain_endpoint_and_the_background_worker(api):
    r = api.post("/v1/ml/retrain")
    assert r.status_code in (202, 409)
    svc = api.backend.ml_service()
    deadline = time.time() + 120
    while svc.state.running and time.time() < deadline:
        time.sleep(0.2)
    svc.start()
    assert svc.worker_alive
    svc.stop()
    assert not svc.worker_alive


def test_the_cli_drives_the_same_pipeline(api, capsys):
    from coldproof_sa import ml_cli

    args = ["--store", str(api.tmp / "coldproof.sqlite3"), "--registry",
            str(api.tmp / "registry")]
    assert ml_cli.main(args + ["status"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["production_version"]
    assert ml_cli.main(args + ["models"]) == 0
    assert json.loads(capsys.readouterr().out)["versions"]


def test_ml_routes_need_the_service_token(api):
    api.mp.setenv("COLDPROOF_SERVICE_TOKEN", "t" * 40)
    try:
        for path in ("/v1/ml/status", "/v1/ml/predictions", "/v1/ml/models",
                     "/v1/maintenance/breakdowns"):
            assert api.get(path).status_code == 401, path
        assert api.post("/v1/ml/retrain").status_code == 401
        ok = api.get("/v1/ml/status", headers={"Authorization": "Bearer " + "t" * 40})
        assert ok.status_code == 200
    finally:
        api.mp.delenv("COLDPROOF_SERVICE_TOKEN")
