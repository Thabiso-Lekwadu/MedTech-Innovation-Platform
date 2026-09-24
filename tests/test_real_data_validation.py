"""The validation suite, fed the way real hardware feeds it.

Every other validation test proves the model agrees with itself. This file
checks the plumbing that turns REAL probe readings into accuracy figures:

  1. readings tagged as hardware arrive with the probe's own timestamps,
  2. the service writes forecasts down before the outcome is known,
  3. later readings score them,
  4. /v1/validation/forecasts and /v1/validation/run report numbers, not
     "unmeasured", and a simulated feed never counts as validation.

The readings are generated from Newton's law with a known decay constant and a
fixed ambient, so the expected forecast error is known in advance: close to
zero. A large error here would mean the pipeline, not the physics, is wrong.
"""
from __future__ import annotations

import importlib
import math
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FACILITY = "CLIN-KZN-01"
AMBIENT = 25.0
K = 0.8


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    data = tmp_path_factory.mktemp("realdata")
    mp = pytest.MonkeyPatch()
    mp.setenv("COLDPROOF_DATA_DIR", str(data))
    mp.setenv("COLDPROOF_DB", str(data / "coldproof.sqlite3"))
    mp.setenv("COLDPROOF_AUTOCAL", "0")
    mp.setenv("COLDPROOF_FORECAST", "1")
    mp.setenv("COLDPROOF_FORECAST_EVERY", "6")
    mp.setenv("COLDPROOF_FORECAST_HORIZONS", "0.5,2.0")
    mp.delenv("COLDPROOF_AUTOREGISTER", raising=False)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    store_module = importlib.import_module("coldproof_sa.lib.store")
    store_module.reset_store()
    sys.modules.pop("app.backend", None)
    backend = importlib.import_module("app.backend")
    # A fixed room temperature: the weather provider is not what is under test.
    mp.setattr(backend, "_ambient_cached", lambda facility_id: AMBIENT)
    with TestClient(backend.app) as client:
        client.backend = backend
        yield client
    store_module.reset_store()
    sys.modules.pop("app.backend", None)
    mp.undo()


def _register(api, asset_id):
    r = api.post("/v1/assets", json={
        "asset_id": asset_id, "facility_id": FACILITY, "product": "hepatitis_b",
        "doses": 100, "sensor": "tmp117", "k_per_hour": K})
    assert r.status_code == 200, r.text


def _outage(api, asset_id, origin, minutes=100, start_c=5.0):
    """One reading a minute: 10 minutes steady, then cooling fails."""
    t0 = time.time() - minutes * 60.0
    for i in range(minutes):
        hours_off = max(0.0, (i - 10) / 60.0)
        temp = AMBIENT + (start_c - AMBIENT) * math.exp(-K * hours_off)
        r = api.post("/v1/telemetry/incoming", json={
            "asset_id": asset_id, "temperature": round(temp, 3),
            "timestamp": t0 + i * 60.0, "probe_origin": origin, "sensor": "tmp117"})
        assert r.status_code == 200, r.text


def test_hardware_readings_produce_scored_forecasts(api):
    _register(api, "REAL-01")
    _outage(api, "REAL-01", "hardware")
    body = api.get("/v1/validation/forecasts", params={"regime": "all"}).json()
    m = body["metrics"]
    assert m["n"] > 0, body
    assert m["hardware_only"] is True
    assert m["origins"] == ["hardware"]
    for key in ("mae_c", "rmse_c", "bias_c"):
        assert isinstance(m[key], float), (key, m)
    # The data follows the twin's own model. Every forecast made DURING the
    # outage must therefore be exact to the reading's rounding; a timing or
    # matching bug shows up here as an error of a degree or more.
    rows = body["recent"]
    during = [r for r in rows if r["start_c"] > 5.0]
    assert during
    assert max(abs(r["error_c"]) for r in during) < 0.01, during
    # A forecast made before cooling failed assumes it fails at that moment, so
    # it runs ahead of the truth by the head start. It is allowed to be wrong,
    # in the safe direction (predicting warmer than observed).
    before = [r for r in rows if r["start_c"] <= 5.0]
    assert all(r["error_c"] <= 0 for r in before)
    # The pooled figures are the means of those errors, computed by the store.
    errors = [r["error_c"] for r in rows]
    assert m["mae_c"] == pytest.approx(sum(abs(e) for e in errors) / len(errors), abs=1e-3)
    assert m["bias_c"] == pytest.approx(sum(errors) / len(errors), abs=1e-3)
    assert m["rmse_c"] >= m["mae_c"]
    assert 0.0 <= m["interval_coverage"] <= 1.0
    # Warming makes the forecasts excursion forecasts, the ones worth quoting.
    assert body["by_regime"]["excursion"]["n"] > 0


def test_forecasts_are_anchored_on_measurement_time(api):
    """A buffered upload must not be forecast from arrival time."""
    rows = api.get("/v1/validation/forecasts",
                   params={"regime": "all", "asset_id": "REAL-01"}).json()["recent"]
    assert rows
    for row in rows:
        gap_min = abs((_ts(row["observed_at"]) - _ts(row["target_at"]))) / 60.0
        assert gap_min <= 1.01, row      # matched to the reading at the target


def test_simulated_readings_never_count_as_validation(api):
    _register(api, "SIM-01")
    _outage(api, "SIM-01", "local_sim")
    hw = api.get("/v1/validation/forecasts",
                 params={"regime": "all", "asset_id": "SIM-01"}).json()["metrics"]
    everything = api.get("/v1/validation/forecasts",
                         params={"regime": "all", "asset_id": "SIM-01",
                                 "hardware_only": "false"}).json()["metrics"]
    assert hw["n"] == 0 and hw["mae_c"] is None
    assert everything["n"] > 0


def test_the_suite_reports_a_measurement_not_a_skip(api):
    report = api.get("/v1/validation/run").json()
    checks = report.get("checks") or report.get("results") or []
    accuracy = [c for c in checks if c["suite"] == "Predictive accuracy"]
    assert accuracy, report.keys()
    assert accuracy[0]["status"] != "SKIP", accuracy[0]
    # Fewer than 30 scored excursion forecasts can never PASS.
    assert accuracy[0]["status"] in ("WARN", "PASS", "FAIL")


def _ts(iso):
    from datetime import datetime
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def test_a_cold_room_gives_a_margin_to_the_lower_limit(api, monkeypatch):
    """An unpowered fridge in a room below 2 degC drifts DOWN. The margin must
    count down to the lower limit, not report that it never breaches."""
    backend = api.backend
    _register(api, "COLD-01")
    r = api.post("/v1/telemetry/incoming", json={
        "asset_id": "COLD-01", "temperature": 5.0, "timestamp": time.time() - 30,
        "probe_origin": "hardware", "sensor": "tmp117"})
    assert r.status_code == 200, r.text
    monkeypatch.setattr(backend, "_ambient_cached", lambda facility_id: -3.0)
    snap = next(a for a in api.get("/v1/assets").json()["assets"] if a["asset_id"] == "COLD-01")
    expected_min = -math.log((2.0 - -3.0) / (5.0 - -3.0)) / K * 60.0
    assert snap["minutes_to_limit_side"] == "cold"
    assert snap["minutes_to_limit"] == pytest.approx(expected_min, abs=0.1)
    # And a warm room still counts to the upper limit.
    monkeypatch.setattr(backend, "_ambient_cached", lambda facility_id: 25.0)
    snap = next(a for a in api.get("/v1/assets").json()["assets"] if a["asset_id"] == "COLD-01")
    assert snap["minutes_to_limit_side"] == "warm"
