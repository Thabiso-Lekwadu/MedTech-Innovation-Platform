"""The air around each appliance, mains power, and the learned latent reserve.

1. The twin uses the MEASURED room temperature (a room sensor, else a probe
   outside the appliance), and the outdoor weather only as a labelled fallback.
2. Power cuts are timed from the mains-power signal.
3. The latent reserve is learned: exactly, from power-off to the onset of
   warming; as a lower bound, from cuts that ended first. Verified by
   simulation with the truth known, including that ignoring the lower bounds
   would bias the estimate low, which is why they are used.
4. Margins stay conservative: the lower reserve bound, and a reserve learned
   only from simulated data may shorten a margin but never lengthen one.
"""
from __future__ import annotations

import importlib
import math
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from coldproof_sa.lib.digital_twin import (
    RESERVE_EPISODE_VARIABILITY_LOG_VARIANCE as RES_VAR,
    AssetTwin,
    ParameterEstimate,
    ReserveEstimate,
    TwinRegistry,
)
from coldproof_sa.lib.storage_risk import scaled_reserve_hours
from coldproof_sa.lib.surroundings import ambient_over, current_ambient, cut_before, power_cuts

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 3, 1, 8, 0, tzinfo=timezone.utc)


def _iso(dt):
    return dt.isoformat()


# --- 1. which air temperature -------------------------------------------------
def test_a_fresh_room_sensor_wins_then_the_appliance_probe_then_the_weather():
    now = T0
    rows = [{"measured_at": _iso(now - timedelta(minutes=5)), "ambient_c": 23.0,
             "mains_power": None, "via": "appliance_node"},
            {"measured_at": _iso(now - timedelta(minutes=20)), "ambient_c": 21.0,
             "mains_power": None, "via": "room_sensor"}]
    got = current_ambient(rows, now=now, fallback_c=33.0)
    assert (got["ambient_c"], got["source"]) == (21.0, "room_sensor")
    got = current_ambient(rows[:1], now=now, fallback_c=33.0)
    assert (got["ambient_c"], got["source"]) == (23.0, "appliance_node")
    stale = [{**rows[1], "measured_at": _iso(now - timedelta(hours=3))}]
    got = current_ambient(stale, now=now, fallback_c=33.0)
    assert (got["ambient_c"], got["source"]) == (33.0, "outdoor_weather")
    assert "outdoor weather" in got["label"]


def test_an_episode_is_fitted_against_the_air_during_it_not_now():
    rows = [{"measured_at": _iso(T0 + timedelta(minutes=10 * i)), "ambient_c": 20.0 + 0.1 * i,
             "mains_power": None, "via": "room_sensor"} for i in range(19)]
    got = ambient_over(rows, T0 + timedelta(hours=1), T0 + timedelta(hours=2), fallback_c=35.0)
    assert got["source"] == "room_sensor" and got["ambient_c"] == pytest.approx(20.9, abs=0.01)
    # Too little coverage of the window: not called measured.
    got = ambient_over(rows[:3], T0 + timedelta(hours=1), T0 + timedelta(hours=4), fallback_c=35.0)
    assert got["source"] == "outdoor_weather" and got["ambient_c"] == 35.0


# --- 2. timing power cuts --------------------------------------------------------
def _power(states, step_min=5, via="room_sensor"):
    return [{"measured_at": _iso(T0 + timedelta(minutes=step_min * i)), "ambient_c": None,
             "mains_power": on, "via": via} for i, on in enumerate(states)]


def test_power_cuts_are_timed_from_the_mains_signal():
    rows = _power([True] * 4 + [False] * 6 + [True] * 3)
    (cut,) = power_cuts(rows)
    assert cut.off_at == T0 + timedelta(minutes=17.5)           # midpoint of 15 and 20
    assert cut.off_resolution_hours == pytest.approx(2.5 / 60)
    assert cut.on_at == T0 + timedelta(minutes=47.5)
    # A cut that ended before warming began did not cause it.
    assert cut_before(rows, T0 + timedelta(hours=2)) is None
    assert cut_before(rows, T0 + timedelta(minutes=40)) == cut
    # Data that starts with the power already off cannot time the cut.
    assert power_cuts(_power([False] * 3 + [True])) == []


# --- 3. learning the reserve, verified with the truth known ------------------
def _simulate_reserve(rng, n_twins=300, n_cuts=8, use_lower_bounds=True):
    """Ice-lined / domestic fridges with a known rated reserve (1-30 h at
    43 degC), a configured figure wrong by up to a factor of two, and power
    cuts of realistic, long-tailed length at room temperatures of 18-34 degC.
    Returns per-cut coverage of the 95% band, how often its LOWER end (what
    the conservative margin uses) is at or below the truth, and the final
    log errors with the true reserves."""
    cover = np.zeros(n_cuts)
    low_safe = np.zeros(n_cuts)
    mae = np.zeros(n_cuts)
    final, truths = [], []
    for _ in range(n_twins):
        true_rated = float(np.exp(rng.uniform(math.log(1.0), math.log(30.0))))
        configured = true_rated * float(np.exp(rng.normal(0, 0.35)))
        twin = AssetTwin(asset_id="T", latent_reserve_hours=configured)
        for i in range(n_cuts):
            ambient = float(rng.uniform(18.0, 34.0))
            rated_now = true_rated * math.exp(rng.normal(0, math.sqrt(RES_VAR)))
            plateau = scaled_reserve_hours(rated_now, 43.0, 5.0, ambient)
            cut = float(np.exp(rng.normal(math.log(4.0), 0.9)))
            ts = (T0 + timedelta(days=7 * i)).isoformat()
            if cut > plateau:
                timing = float(rng.uniform(-1, 1)) * (5 / 60)
                twin.learn_reserve(max(0.0, plateau + timing), 5.0, ambient, 5 / 60, "field",
                                   power_off_at=ts, timestamp=ts)
            elif use_lower_bounds:
                twin.learn_reserve(cut, 5.0, ambient, 5 / 60, "field", power_off_at=ts,
                                   censored=True, timestamp=ts)
            lo, hi = twin.reserve.interval()
            cover[i] += lo <= true_rated <= hi
            low_safe[i] += lo <= true_rated
            mae[i] += abs(math.log((twin.latent_reserve_hours + 0.5) / (true_rated + 0.5)))
        final.append(math.log(twin.latent_reserve_hours / true_rated))
        truths.append(true_rated)
    return cover / n_twins, low_safe / n_twins, mae / n_twins, np.array(final), np.array(truths)


def test_the_reserve_is_recovered_with_honest_bands():
    cover, low_safe, mae, final, _ = _simulate_reserve(np.random.default_rng(21))
    assert (cover >= 0.9).all(), cover             # nominal 95%, never badly overconfident
    # The safety property: the short end of the band, which the conservative
    # margin uses, is at or below the true reserve at least 97.5% of the time.
    assert (low_safe >= 0.97).all(), low_safe
    assert mae[-1] < 0.8 * mae[0], mae              # learns from evidence
    assert abs(final.mean()) < 0.1


def test_cuts_that_ended_first_make_the_reserve_more_accurate():
    """Learning only from cuts that outlasted the reserve learns only from the
    times it held SHORT, so it reads low; it also never learns anything about a
    long-holding unit. The lower bounds fix both. What they cannot do is pull an
    estimate DOWN: a configured figure that is too long is corrected only by a
    cut that outlasts it (documented in DIGITAL_TWIN_AND_SIMULATION_VERIFICATION.md)."""
    _, _, mae_b, final_b, truth = _simulate_reserve(np.random.default_rng(22))
    _, _, mae_e, final_e, _ = _simulate_reserve(np.random.default_rng(22), use_lower_bounds=False)
    assert mae_b[-1] < mae_e[-1]
    mid = (truth >= 3) & (truth < 10)
    assert final_e[mid].mean() < -0.01               # exact cuts alone read low
    assert abs(final_b[mid].mean()) < 0.12


def test_a_lower_bound_below_the_estimate_moves_nothing_and_one_above_lifts_it():
    est = ReserveEstimate.from_prior(10.0)
    low = est.update_lower_bound(2.0, RES_VAR)
    assert low.value == pytest.approx(est.value, rel=0.01)
    high = est.update_lower_bound(25.0, RES_VAR)
    assert high.value > est.value and high.log_variance < est.log_variance


def test_each_power_cut_counts_once():
    twin = AssetTwin(asset_id="T", latent_reserve_hours=5.0)
    assert twin.learn_reserve(9.0, 5.0, 25.0, 0.05, "field", power_off_at="x") is not None
    assert twin.learn_reserve(9.0, 5.0, 25.0, 0.05, "field", power_off_at="x") is None
    assert twin.reserve.observations == 1


# --- 4. conservative margins ------------------------------------------------------
def test_the_conservative_margin_uses_the_short_end_of_the_reserve():
    twin = AssetTwin(asset_id="ILR", k=ParameterEstimate.from_prior(0.35, 0.05),
                     latent_reserve_hours=20.0)
    conservative = twin.minutes_to_threshold(5.0, 30.0, 8.0, conservative=True)
    expected = twin.minutes_to_threshold(5.0, 30.0, 8.0, conservative=False)
    lo_rated = twin.reserve.interval()[0]
    assert lo_rated < 20.0
    assert conservative < expected
    # Measuring the reserve narrows the band and lengthens the conservative margin.
    for i in range(5):
        twin.learn_reserve(scaled_reserve_hours(20.0, 43.0, 5.0, 30.0), 5.0, 30.0, 0.05,
                           "field", power_off_at=str(i))
    assert twin.minutes_to_threshold(5.0, 30.0, 8.0) > conservative


def test_the_episode_check_tests_the_reserve_when_power_off_is_known():
    """With the power-off time, the twin predicts from power-off, so a reserve
    guessed far too long predicts the warming late: a cold bias, exposed."""
    k, amb, dt = 0.8, 28.0, 5 / 60
    t = np.arange(0, 3 + 1e-9, dt)
    temps = list(amb + (5.0 - amb) * np.exp(-k * t))
    right = AssetTwin(asset_id="A", k=ParameterEstimate.from_prior(k), latent_reserve_hours=2.0)
    plateau = right.effective_reserve_hours(5.0, amb)
    wrong = AssetTwin(asset_id="B", k=ParameterEstimate.from_prior(k), latent_reserve_hours=10.0)
    assert abs(right.holdout_check(temps, dt, amb, plateau_hours=plateau)["bias_c"]) < 0.05
    assert wrong.holdout_check(temps, dt, amb, plateau_hours=plateau)["bias_c"] > 2.0
    # Without a power-off time the check starts at the onset, reserve spent.
    assert abs(wrong.holdout_check(temps, dt, amb)["bias_c"]) < 0.05


def test_the_learned_reserve_survives_a_restart(tmp_path):
    reg = TwinRegistry()
    twin = reg.upsert_from_asset_record({"asset_id": "F", "latent_reserve_hours": 6.0})
    twin.learn_reserve(4.0, 5.0, 25.0, 0.05, "field", power_off_at="a")
    twin.learn_reserve(6.0, 5.0, 25.0, 0.05, "field", power_off_at="b", censored=True)
    reg.save(tmp_path / "t.json")
    again = TwinRegistry.load(tmp_path / "t.json").get("F")
    assert again.reserve == twin.reserve and again.latent_reserve_hours == twin.latent_reserve_hours
    assert len(again.reserve_history) == 2
    # Configuration no longer overrides a measured reserve.
    reg2 = TwinRegistry.load(tmp_path / "t.json")
    reg2.upsert_from_asset_record({"asset_id": "F", "latent_reserve_hours": 40.0})
    assert reg2.get("F").latent_reserve_hours == pytest.approx(twin.latent_reserve_hours)


# --- end to end through the service -------------------------------------------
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
    # The OUTDOOR weather is hot; the room is not. A twin fitted against the
    # weather would learn the wrong k.
    monkeypatch.setattr(backend, "_ambient_cached", lambda facility_id: 35.0)
    from fastapi.testclient import TestClient
    with TestClient(backend.app) as client:
        client.backend = backend
        yield client
    importlib.import_module("coldproof_sa.lib.store").reset_store()
    sys.modules.pop("app.backend", None)


ROOM_C = 22.0


def _feed(api, asset_id, room_id, k, rated_reserve, cut_hours, start_hours_ago,
          node_fields=False, step_h=5 / 60, rng=None):
    """Steady running, a power cut, the reserve, warming (if the cut outlasts
    it), power back. Room sensor (or the appliance's own node) reports the air
    and mains power on the same clock."""
    rng = rng or np.random.default_rng(3)
    t0 = time.time() - start_hours_ago * 3600
    pre, post = 2.0, 1.0
    plateau = scaled_reserve_hours(rated_reserve, 43.0, 5.0, ROOM_C)
    total = pre + cut_hours + post
    n = int(total / step_h)
    temp = 5.0
    for i in range(n + 1):
        h = i * step_h
        powered = not (pre <= h < pre + cut_hours)
        if powered and h >= pre + cut_hours:
            temp = max(5.0, temp - 2.0)
        elif not powered:
            off = h - pre
            temp = 5.0 if off <= plateau else ROOM_C + (5.0 - ROOM_C) * math.exp(-k * (off - plateau))
        stamp = t0 + h * 3600
        reading = {"asset_id": asset_id, "temperature": round(float(temp + rng.normal(0, 0.03)), 3),
                   "timestamp": stamp, "probe_origin": "hardware", "sensor": "tmp117"}
        if node_fields:
            reading.update(ambient_temperature=ROOM_C, mains_power=powered)
        else:
            r = api.post("/v1/telemetry/room", json={
                "room_id": room_id, "temperature": ROOM_C + float(rng.normal(0, 0.1)),
                "mains_power": powered, "timestamp": stamp, "probe_origin": "hardware"})
            assert r.status_code == 200, r.text
        r = api.post("/v1/telemetry/incoming", json=reading)
        assert r.status_code in (200, 202), r.text
    return plateau


def _register(api, asset_id, room_id=None, reserve=1.5, k=0.8):
    body = {"asset_id": asset_id, "facility_id": "CLIN-KZN-01", "kind": "domestic_refrigerator",
            "product": "opv", "doses": 10, "k_per_hour": k, "latent_reserve_hours": reserve}
    if room_id:
        body["room_id"] = room_id
    r = api.post("/v1/assets", json=body)
    assert r.status_code == 200, r.text


def test_room_sensor_drives_the_twin_and_a_power_cut_measures_the_reserve(api):
    assert api.post("/v1/telemetry/room", json={"room_id": "NOPE", "temperature": 20}).status_code == 404
    r = api.post("/v1/rooms", json={"room_id": "VACC-ROOM", "facility_id": "CLIN-KZN-01",
                                    "name": "Vaccine store room", "sensor": "tmp117"})
    assert r.status_code == 200, r.text
    assert api.post("/v1/assets", json={"asset_id": "X", "facility_id": "CLIN-KZN-02",
                                        "room_id": "VACC-ROOM"}).status_code in (404, 422)
    _register(api, "F-1", reserve=1.5)          # the facility's only room: used without a link
    k_true, rated_true = 1.3, 3.0          # registered guess: 0.8
    plateau = _feed(api, "F-1", "VACC-ROOM", k_true, rated_true, cut_hours=10.0,
                    start_hours_ago=13.2)
    twin = api.get("/v1/twins/F-1").json()
    assert twin["calibrations_accepted"] >= 1
    # k was fitted against the ROOM (22 degC), not the outdoor 35 degC.
    assert twin["k"]["value"] == pytest.approx(k_true, rel=0.15)
    res = twin["latent_reserve"]
    assert res["status"] == "measured" and res["field_measured"]
    event = res["history"][-1]
    assert event["kind"] == "measured" and event["ambient_source"] == "room_sensor"
    assert event["plateau_hours"] == pytest.approx(plateau, abs=0.2)
    assert event["rated_hours_measured"] == pytest.approx(rated_true, rel=0.1)
    assert res["value_hours"] > 1.5                       # moved from the configured 1.5 h toward 3 h
    rooms = api.get("/v1/rooms").json()["rooms"]
    assert rooms[0]["appliances"] == ["F-1"]
    snap = next(a for a in api.get("/v1/assets").json()["assets"] if a["asset_id"] == "F-1")
    assert snap["ambient_source"] == "room_sensor" and snap["ambient_c"] == pytest.approx(ROOM_C, abs=0.5)
    sim = api.post("/v1/storage/simulate", json={"asset_ids": ["F-1"], "expected_hours": 2,
                                                 "trials": 100}).json()
    assert sim["results"][0]["ambient_source"] == "room_sensor"


def test_a_cut_that_ends_before_warming_proves_a_lower_bound(api):
    api.post("/v1/rooms", json={"room_id": "R", "facility_id": "CLIN-KZN-01"})
    _register(api, "ILR-1", room_id="R", reserve=5.0, k=0.35)
    _feed(api, "ILR-1", "R", 0.35, rated_reserve=20.0, cut_hours=4.0, start_hours_ago=7.5)
    res = api.get("/v1/twins/ILR-1").json()["latent_reserve"]
    assert res["lower_bounds"] == 1 and res["observations"] == 0
    assert res["status"] == "lower_bound_only"
    # Four hours flat at 22 degC is about 1.8 h at 43 degC: below the configured
    # 5 h, so it moves little; it is recorded as evidence all the same.
    assert res["history"][-1]["kind"] == "lower_bound"


def test_the_appliance_node_can_report_the_air_and_mains_power_itself(api):
    _register(api, "F-2", reserve=1.5)            # no room sensor at all
    _feed(api, "F-2", None, 1.3, 3.0, cut_hours=10.0, start_hours_ago=13.2, node_fields=True)
    twin = api.get("/v1/twins/F-2").json()
    assert twin["calibrations_accepted"] >= 1
    assert twin["k"]["value"] == pytest.approx(1.3, rel=0.15)
    assert twin["latent_reserve"]["history"][-1]["ambient_source"] == "appliance_node"


def test_without_any_measurement_the_weather_is_used_and_labelled(api):
    _register(api, "F-3")
    api.post("/v1/telemetry/incoming", json={"asset_id": "F-3", "temperature": 5.0,
                                             "timestamp": time.time() - 60,
                                             "probe_origin": "hardware"})
    snap = next(a for a in api.get("/v1/assets").json()["assets"] if a["asset_id"] == "F-3")
    assert snap["ambient_source"] == "outdoor_weather" and snap["ambient_c"] == 35.0
    assert "outdoor weather" in snap["ambient_label"]


def test_a_reserve_learned_from_simulated_cuts_never_lengthens_a_margin(api):
    backend = api.backend
    _register(api, "F-4", reserve=2.0)
    twin = backend.twins().get("F-4")
    twin.learn_reserve(30.0, 5.0, 25.0, 0.05, "local_sim", power_off_at="s1")
    assert twin.latent_reserve_hours > 2.0
    assert backend._profile_for(backend.STATE["F-4"]).latent_reserve_hours == 2.0
    twin.learn_reserve(0.2, 5.0, 25.0, 0.05, "local_sim", power_off_at="s2")
    twin.learn_reserve(0.2, 5.0, 25.0, 0.05, "local_sim", power_off_at="s3")
    assert backend._profile_for(backend.STATE["F-4"]).latent_reserve_hours <= 2.0
