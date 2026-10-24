"""Verification of the digital twin against what a digital twin must do.

The literature (Grieves and Vickers, 2017; Kritzinger et al., 2018; the US
National Academies' "Foundational Research Gaps and Future Directions for
Digital Twins", 2023) asks of a digital twin that it:

1. represents ONE physical asset, persistently, over its life;
2. is updated automatically from that asset's own data;
3. estimates the asset's state and parameters WITH honest uncertainty
   (verification, validation and uncertainty quantification: VVUQ);
4. predicts, and is validated by confronting its predictions with reality;
5. detects when the asset changes;
6. informs decisions about the asset.

These tests check each one by simulation, with the truth known, using seeded
generators so a failure is reproducible.
"""
from __future__ import annotations

import importlib
import json
import math
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from coldproof_sa.lib.digital_twin import (
    EPISODE_VARIABILITY_LOG_VARIANCE as EPISODE_VAR,
    AssetTwin,
    ParameterEstimate,
    TwinRegistry,
)

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _episode(rng, k, start=5.0, ambient=28.0, hours=3.0, dt=5 / 60, noise=0.1):
    t = np.arange(0, hours + 1e-9, dt)
    return list(ambient + (start - ambient) * np.exp(-k * t) + rng.normal(0, noise, t.size)), dt


def _run(rng, n_twins, n_eps, drift_at=None, drift_factor=1.0, ambient_told=28.0):
    """Many simulated appliances with a known true k, fed weekly warming episodes."""
    cover = np.zeros(n_eps)
    rel_err = np.zeros(n_eps)
    flagged = 0
    twins = []
    for _ in range(n_twins):
        k_true = float(np.exp(rng.uniform(math.log(0.3), math.log(1.8))))
        prior = k_true * float(np.exp(rng.normal(0, 0.35)))      # a datasheet guess
        twin = AssetTwin(asset_id="T", k=ParameterEstimate.from_prior(prior))
        for i in range(n_eps):
            kt = k_true * (drift_factor if drift_at is not None and i >= drift_at else 1.0)
            k_episode = kt * math.exp(rng.normal(0, math.sqrt(EPISODE_VAR)))
            temps, dt = _episode(rng, k_episode)
            twin.calibrate_from_episode(temps, dt, ambient_told, source="field",
                                        timestamp=(T0 + timedelta(days=7 * i)).isoformat())
            lo, hi = twin.k.interval()
            cover[i] += lo <= kt <= hi
            rel_err[i] += abs(twin.k.value / kt - 1)
        flagged += twin.drift_report()["status"] != "stable"
        twins.append(twin)
    return cover / n_twins, rel_err / n_twins, flagged / n_twins, twins


# --- 3. Parameter estimation with honest uncertainty --------------------------
def test_the_twin_recovers_the_true_decay_constant_with_honest_95pct_bands():
    cover, err, _, _ = _run(np.random.default_rng(11), n_twins=200, n_eps=8)
    assert cover[0] >= 0.92                    # one episode: nominal 95%
    assert (cover[1:] >= 0.94).all()           # never overconfident afterwards
    assert err[0] < 0.10 and err[-1] < 0.06    # within ~6% after a few episodes
    assert err[-1] <= err[0]                   # learns from evidence


def test_uncertainty_grows_without_evidence_and_shrinks_with_it():
    twin = AssetTwin(asset_id="T")
    sd0 = twin.k.log_sd
    rng = np.random.default_rng(3)
    temps, dt = _episode(rng, 0.8)
    twin.calibrate_from_episode(temps, dt, 28.0, source="field", timestamp=T0.isoformat())
    assert twin.k.log_sd < sd0
    later = twin.k.predict_forward(365)
    assert later.log_sd > twin.k.log_sd        # a year unmeasured: less sure


# --- 5. Detecting change ------------------------------------------------------
def test_drift_alarms_are_rare_on_a_stable_appliance_and_reliable_on_a_changing_one():
    rng = np.random.default_rng(12)
    _, _, false_alarms, _ = _run(rng, n_twins=200, n_eps=10)
    assert false_alarms <= 0.06                # at most ~5% at |z| >= 2
    _, _, detected, _ = _run(rng, n_twins=100, n_eps=10, drift_at=5, drift_factor=1.5)
    assert detected >= 0.95                    # a 50% faster-warming appliance is caught


# --- 4. Validation against reality (prequential) ------------------------------
def test_each_episode_is_predicted_before_the_twin_learns_from_it():
    rng = np.random.default_rng(5)
    twin = AssetTwin(asset_id="T", k=ParameterEstimate.from_prior(0.8))
    temps, dt = _episode(rng, 0.8)
    event = twin.calibrate_from_episode(temps, dt, 28.0, source="field",
                                        timestamp=T0.isoformat())
    h = event.holdout
    assert h["k_used"] == pytest.approx(event.k_before, rel=1e-6)   # the BEFORE model
    assert h["mae_c"] < 0.5 and h["coverage"] >= 0.9
    assert [p["horizon_hours"] for p in h["points"]] == [0.5, 1.0, 2.0]


def test_a_correct_twin_validates_and_a_wrong_one_is_exposed():
    rng = np.random.default_rng(6)
    *_, twins = _run(rng, n_twins=60, n_eps=6)
    first = [t.accepted_calibrations[0].holdout for t in twins]
    later = [e.holdout for t in twins for e in t.accepted_calibrations[1:]]
    # The first episode is predicted from the datasheet prior; after that the
    # twin has learned, and across appliances it is unbiased with honest bands.
    assert abs(np.mean([h["bias_c"] for h in later])) < 0.15
    assert np.mean([h["coverage"] for h in later]) >= 0.85
    assert np.mean([h["mae_c"] for h in later]) < np.mean([h["mae_c"] for h in first])
    assert all(t.validation_summary()["field"]["episodes"] == 6 for t in twins)
    assert sum(t.residuals.biased for t in twins) <= 3          # rare false alarms
    # A structural error the parameter cannot absorb: the ambient the twin is
    # told is 8 degC cooler than the room really is. The twin must not learn a
    # wrong k from it, and must SAY that its model does not fit.
    rng = np.random.default_rng(7)
    twin = AssetTwin(asset_id="T", k=ParameterEstimate.from_prior(0.8))
    for i in range(6):
        temps, dt = _episode(rng, 0.8, ambient=36.0)
        twin.calibrate_from_episode(temps, dt, 28.0, source="field",
                                    timestamp=(T0 + timedelta(days=7 * i)).isoformat())
    report = twin.structure_report()
    assert report["status"] in ("poor_fit", "biased")
    assert "placement" in report["detail"] or "systematically" in report["detail"]
    assert sum(t.structure_report()["status"] != "ok" for t in twins) <= 3   # <= 5% false alarms


def test_simulated_episodes_never_count_as_field_validation():
    rng = np.random.default_rng(8)
    twin = AssetTwin(asset_id="T")
    temps, dt = _episode(rng, 0.8)
    twin.calibrate_from_episode(temps, dt, 28.0, source="local_sim", timestamp=T0.isoformat())
    v = twin.validation_summary()
    assert v["field"]["episodes"] == 0 and v["simulated"]["episodes"] == 1
    assert "Not yet validated against a real warming episode" in v["note"]


# --- 1. Persistence ---------------------------------------------------------------
def test_the_twin_and_its_validation_survive_a_restart(tmp_path):
    rng = np.random.default_rng(9)
    reg = TwinRegistry()
    twin = reg.upsert_from_asset_record({"asset_id": "F", "k_per_hour": 0.8})
    temps, dt = _episode(rng, 0.8)
    twin.calibrate_from_episode(temps, dt, 28.0, source="field", timestamp=T0.isoformat())
    reg.save(tmp_path / "twins.json")
    again = TwinRegistry.load(tmp_path / "twins.json").get("F")
    assert again.k.value == pytest.approx(twin.k.value)
    assert again.validation_summary() == twin.validation_summary()


# --- 2, 4 and 6 end to end: data in automatically, validated, informing decisions
@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("COLDPROOF_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("COLDPROOF_DB", str(tmp_path / "coldproof.sqlite3"))
    monkeypatch.setenv("COLDPROOF_AUTOCAL", "1")
    monkeypatch.setenv("COLDPROOF_AUTOCAL_EVERY", "1")
    monkeypatch.setenv("COLDPROOF_AUTOCAL_MIN_INTERVAL_S", "0")
    monkeypatch.setenv("COLDPROOF_FORECAST", "0")
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    importlib.import_module("coldproof_sa.lib.store").reset_store()
    sys.modules.pop("app.backend", None)
    backend = importlib.import_module("app.backend")
    from fastapi.testclient import TestClient
    with TestClient(backend.app) as client:
        client.backend = backend
        yield client
    importlib.import_module("coldproof_sa.lib.store").reset_store()
    sys.modules.pop("app.backend", None)


def test_a_real_outage_in_the_stream_calibrates_and_validates_the_twin(api):
    r = api.post("/v1/assets", json={"asset_id": "F-1", "facility_id": "CLIN-KZN-01",
                                     "kind": "domestic_refrigerator", "product": "opv",
                                     "doses": 10, "k_per_hour": 0.8})
    assert r.status_code == 200, r.text
    ambient = api.backend._ambient_cached("CLIN-KZN-01")
    k_true, dt_h = 1.1, 5 / 60
    rng = np.random.default_rng(10)
    start = time.time() - 8 * 3600
    temps = [5.0 + rng.normal(0, 0.05) for _ in range(24)]                 # 2 h at setpoint
    temps += [ambient + (5.0 - ambient) * math.exp(-k_true * i * dt_h)
              + rng.normal(0, 0.05) for i in range(1, 37)]                   # 3 h, no cooling
    temps += [6.0, 5.2, 5.0, 5.0, 5.0, 5.0]                                  # power back
    for i, t in enumerate(temps):
        r = api.post("/v1/telemetry/incoming", json={
            "asset_id": "F-1", "temperature": round(float(t), 3),
            "timestamp": start + i * dt_h * 3600, "probe_origin": "field"})
        assert r.status_code in (200, 202), r.text
    twin = api.get("/v1/twins/F-1").json()
    assert twin["calibrations_accepted"] >= 1
    assert twin["k"]["value"] == pytest.approx(k_true, rel=0.15)              # learned it
    assert twin["validation"]["field"]["episodes"] >= 1                       # validated it
    fc = api.get("/v1/validation/forecasts", params={"hardware_only": True}).json()
    assert fc["metrics"]["kind"] == "episode_holdout" and fc["metrics"]["n"] >= 1
    # It informs the decision: the risk engine now uses the twin's learned k.
    sim = api.post("/v1/storage/simulate", json={"asset_ids": ["F-1"], "expected_hours": 2,
                                                 "trials": 200}).json()
    assert sim["results"][0]["k_per_hour"] == pytest.approx(twin["k"]["value"], rel=0.02)
    # And a working fridge's ordinary readings are no longer scored against a
    # no-cooling prediction (that measured nothing).
    assert twin["residuals"]["count"] == twin["validation"]["field"]["episodes"] - 1
