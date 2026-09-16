"""Unit tests for the digital twin. Run: python -m pytest tests/ -q

These tests are written against the PROPERTIES that make a twin trustworthy
rather than against its current numbers, because the numbers are supposed to
move as the model improves and the properties are not:

  * a fit recovers the physics it was given
  * evidence moves the estimate toward the truth and shrinks the interval
  * one clean episode does NOT buy certainty
  * uncertainty grows on its own while nothing is measured
  * simulated data can never become field evidence
  * a bad episode is rejected, recorded, and changes nothing
  * calibration survives a restart, and a re-run never resets it
  * a degrading appliance is reported as degrading
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from coldproof_sa.lib.digital_twin import (  # noqa: E402
    _trim_leading_plateau,
    EPISODE_VARIABILITY_LOG_VARIANCE,
    MIN_FIT_R_SQUARED,
    AssetTwin,
    ParameterEstimate,
    TwinRegistry,
    detect_warming_episodes,
    fit_decay_constant,
)

ASSET = {
    "asset_id": "TEST-FRIDGE-01",
    "facility_id": "CLIN-KZN-01",
    "kind": "domestic_refrigerator",
    "product": "hexavalent_dtp_hepb_hib_ipv",
    "k_per_hour": 0.80,
    "latent_reserve_hours": 0.0,
    "latent_reference_ambient_c": 43.0,
    "setpoint_c": 5.0,
    "doses": 300,
}


def warming_curve(k: float, start_c: float = 5.0, ambient_c: float = 28.0,
                  samples: int = 40, interval_hours: float = 1 / 12) -> list[float]:
    """Newton's law, exactly. What a perfect logger would have recorded."""
    return [ambient_c - (ambient_c - start_c) * math.exp(-k * i * interval_hours)
            for i in range(samples)]


def make_twin(**overrides) -> AssetTwin:
    return AssetTwin.from_asset_record({**ASSET, **overrides})


# --- the fitter ------------------------------------------------------------
def test_fit_recovers_the_constant_it_was_given():
    """If this fails, everything downstream is calibrating on a lie."""
    for k_true in (0.25, 0.8, 1.6):
        k, r2, n = fit_decay_constant(warming_curve(k_true), 1 / 12, 28.0)
        assert k == pytest.approx(k_true, rel=0.02)
        assert r2 > 0.999
        assert n >= 30


def test_fit_returns_none_rather_than_raising_on_nonsense():
    """A mis-detected episode is an ordinary event in a live stream."""
    assert fit_decay_constant([5.0, 5.1], 1 / 12, 28.0) is None          # too short
    assert fit_decay_constant([5.0] * 20, 0.0, 28.0) is None             # no interval
    assert fit_decay_constant([5.0] * 20, 1 / 12, 4.0) is None           # ambient below start
    assert fit_decay_constant([30.0] * 20, 1 / 12, 28.0) is None         # already above ambient


# --- the Kalman update -----------------------------------------------------
def test_evidence_moves_the_estimate_and_shrinks_the_interval():
    est = ParameterEstimate.from_prior(0.80)
    before_sd = est.log_sd
    after = est.update(0.40, 0.01)
    assert 0.40 < after.value < 0.80, "must move toward the measurement, not jump to it"
    assert after.log_sd < before_sd
    assert after.observations == est.observations + 1


def test_repeated_consistent_evidence_converges_on_the_truth():
    """Twelve episodes of an appliance whose real k is 0.35, prior says 0.80."""
    twin = make_twin(k_per_hour=0.80)
    assert twin.k.value == pytest.approx(0.80)
    for day in range(1, 13):
        twin.calibrate_from_episode(
            warming_curve(0.35), 1 / 12, 28.0, source="field",
            timestamp=f"2026-01-{day:02d}T08:00:00+00:00")
    assert twin.k.value == pytest.approx(0.35, rel=0.08)
    lo, hi = twin.k.interval()
    assert lo < 0.35 < hi, "the truth must lie inside the reported interval"


def test_one_clean_episode_does_not_buy_certainty():
    """The bug this guards: a perfect fit claimed +/-1% after a single episode.

    No single episode can measure how much an appliance varies BETWEEN
    episodes, so a floor on measurement variance is not conservatism, it is the
    correct model. A margin quoted to +/-1% off one curve would be acted on.
    """
    twin = make_twin()
    twin.calibrate_from_episode(warming_curve(0.35), 1 / 12, 28.0, source="field")
    assert twin.k.relative_sd > 0.05, f"suspiciously tight: {twin.k.relative_sd:.3%}"
    assert EPISODE_VARIABILITY_LOG_VARIANCE > 0


def test_uncertainty_grows_while_nothing_is_measured():
    """A fridge not heard from in a year is not as well known as it was."""
    est = ParameterEstimate.from_prior(0.80).update(0.35, 0.01)
    aged = est.predict_forward(days=365.0, process_noise_per_day=0.0008)
    assert aged.log_sd > est.log_sd
    assert aged.value == pytest.approx(est.value), "drift is in variance, not in the mean"


# --- provenance ------------------------------------------------------------
def test_simulated_telemetry_never_becomes_field_evidence():
    """The single most important property in this module.

    A system that informs a discard decision must never let demonstration data
    masquerade as a measurement of a physical appliance.
    """
    twin = make_twin()
    for day in range(1, 9):
        twin.calibrate_from_episode(
            warming_curve(0.35), 1 / 12, 28.0, source="local_sim",
            timestamp=f"2026-02-{day:02d}T08:00:00+00:00")
    assert len(twin.accepted_calibrations) == 8
    assert twin.is_field_calibrated is False
    assert twin.calibration_status == "synthetic_only"
    assert "SIMULATED" in twin.confidence_note()


def test_one_real_episode_promotes_the_twin():
    twin = make_twin()
    twin.calibrate_from_episode(warming_curve(0.35), 1 / 12, 28.0, source="local_sim",
                                timestamp="2026-02-01T08:00:00+00:00")
    assert twin.calibration_status == "synthetic_only"
    twin.calibrate_from_episode(warming_curve(0.35), 1 / 12, 28.0, source="hardware",
                                timestamp="2026-02-02T08:00:00+00:00")
    assert twin.is_field_calibrated is True
    assert twin.calibration_status in {"field_provisional", "field_calibrated"}


def test_an_uncalibrated_twin_says_so():
    twin = make_twin()
    assert twin.calibration_status == "uncalibrated"
    assert twin.is_field_calibrated is False
    assert twin.k.observations == 0
    assert "order-of-magnitude" in twin.confidence_note()


# --- rejection -------------------------------------------------------------
def test_a_ragged_episode_is_rejected_and_changes_nothing():
    twin = make_twin()
    k_before = twin.k.value
    noisy = [5.0, 9.0, 6.0, 14.0, 8.0, 19.0, 11.0, 22.0, 13.0, 24.0]
    event = twin.calibrate_from_episode(noisy, 1 / 12, 28.0, source="field")
    assert event.accepted is False
    assert twin.k.value == pytest.approx(k_before), "a rejected fit must not move k"
    assert twin.accepted_calibrations == []


def test_rejections_are_recorded_with_a_reason():
    """'Why has this fridge not calibrated in six weeks' must be answerable."""
    twin = make_twin()
    twin.calibrate_from_episode([5.0, 5.05, 5.1], 1 / 12, 28.0, source="field")
    assert len(twin.calibration_history) == 1
    event = twin.calibration_history[0]
    assert event.accepted is False
    assert event.reason and event.reason != "accepted (field)"


def test_a_replayed_buffer_cannot_teach_the_twin_anything():
    """Regression guard for a bug found in the live path, not in theory.

    An MQTT bridge reconnecting and flushing its buffer delivered forty
    readings within milliseconds of each other, stamped with arrival times. The
    inferred sampling interval was microseconds, the fit was excellent
    (R^2 = 0.999) and the answer was k = 82/h — an appliance that loses its cold
    in seconds. Every margin computed from it afterwards was nonsense, and
    nothing in the fit itself could have caught it.
    """
    twin = make_twin()
    k_before = twin.k.value
    event = twin.calibrate_from_episode(
        warming_curve(0.35), interval_hours=1e-6, ambient_c=28.0, source="hardware")
    assert event.accepted is False
    assert "interval" in event.reason
    assert twin.k.value == pytest.approx(k_before)


def test_a_physically_impossible_decay_constant_is_refused():
    """A fridge does not reach room temperature in ninety seconds."""
    twin = make_twin()
    k_before = twin.k.value
    # A plausible logging interval, but a curve that warms absurdly fast.
    event = twin.calibrate_from_episode(
        warming_curve(40.0, interval_hours=1 / 60), 1 / 60, 28.0, source="hardware")
    assert event.accepted is False
    assert "plausible" in event.reason
    assert twin.k.value == pytest.approx(k_before)


def test_the_plausibility_window_still_admits_real_appliances():
    """The guard must not reject the appliances it exists to model: an ILR at
    the slow end and a failing domestic fridge at the fast end."""
    for k_true in (0.05, 0.25, 1.35, 3.0):
        twin = make_twin()
        event = twin.calibrate_from_episode(
            warming_curve(k_true), 1 / 12, 28.0, source="hardware")
        assert event.accepted is True, f"k={k_true} should be accepted"


def test_an_implausible_interval_is_reported_not_papered_over():
    """The inferred interval is returned as measured, never replaced by a
    plausible-looking default — a silent substitution turns a data fault into a
    confident wrong answer."""
    from coldproof_sa.lib.digital_twin import _infer_interval

    readings = [{"ts": f"2026-01-01T00:00:00.{i:06d}+00:00", "temp_c": 5.0 + i}
                for i in range(10)]
    assert _infer_interval(readings, 0, 9) < 1e-3


def test_the_fit_quality_gate_is_actually_enforced():
    assert 0.5 < MIN_FIT_R_SQUARED < 1.0
    twin = make_twin()
    curve = warming_curve(0.35)
    curve[5] += 6.0          # one badly corrupted sample
    curve[9] -= 4.0
    event = twin.calibrate_from_episode(curve, 1 / 12, 28.0, source="field")
    if event.accepted:
        assert event.r_squared >= MIN_FIT_R_SQUARED


# --- prediction and margin -------------------------------------------------
def test_the_conservative_margin_is_never_longer_than_the_expected_one():
    """A deliberate safety asymmetry: being told you have LESS time costs a
    cooler box; being told you have MORE costs a batch of vaccine."""
    twin = make_twin()
    twin.calibrate_from_episode(warming_curve(0.35), 1 / 12, 28.0, source="field")
    cautious = twin.minutes_to_threshold(5.0, 32.0, 8.0, conservative=True)
    expected = twin.minutes_to_threshold(5.0, 32.0, 8.0, conservative=False)
    assert cautious is not None and expected is not None
    assert cautious <= expected


def test_margin_is_none_when_ambient_can_never_breach_the_threshold():
    """A 7 degC storeroom cannot push a fridge past 8 degC. Not a number: None."""
    twin = make_twin()
    assert twin.minutes_to_threshold(5.0, 7.0, 8.0) is None


def test_prediction_band_brackets_the_expectation_the_right_way_round():
    twin = make_twin()
    twin.calibrate_from_episode(warming_curve(0.35), 1 / 12, 28.0, source="field")
    band = twin.predict_with_uncertainty(5.0, 32.0, hours=6.0)
    assert band["cool_bound_c"] <= band["expected_c"] <= band["warm_bound_c"]
    assert band["k_ci95"][0] < band["k_used"] < band["k_ci95"][1]


def test_latent_reserve_delays_warming_for_an_ice_lined_refrigerator():
    """The WHO PQS holdover property — an ILR must beat a domestic fridge."""
    ilr = make_twin(asset_id="ILR", latent_reserve_hours=20.0)
    domestic = make_twin(asset_id="DOM", latent_reserve_hours=0.0)
    assert (ilr.predict_temperature(5.0, 35.0, hours=6.0)
            < domestic.predict_temperature(5.0, 35.0, hours=6.0))


# --- drift -----------------------------------------------------------------
def test_a_steady_appliance_reports_stable():
    twin = make_twin()
    for day in range(1, 11):
        twin.calibrate_from_episode(
            warming_curve(0.35 + (0.002 if day % 2 else -0.002)), 1 / 12, 28.0,
            source="field", timestamp=f"2026-03-{day:02d}T08:00:00+00:00")
    assert twin.drift_report()["status"] == "stable"


def test_a_perishing_door_seal_is_reported_as_degrading():
    """k rising over months is the signature this exists to catch."""
    twin = make_twin()
    for day, k_true in enumerate([0.35, 0.35, 0.36, 0.36, 0.52, 0.55, 0.58, 0.60], 1):
        twin.calibrate_from_episode(
            warming_curve(k_true), 1 / 12, 28.0, source="field",
            timestamp=f"2026-04-{day:02d}T08:00:00+00:00")
    report = twin.drift_report()
    assert report["status"] == "degrading"
    assert report["change_pct"] > 0
    assert "seal" in report["detail"]


def test_drift_declines_to_guess_from_two_points():
    twin = make_twin()
    twin.calibrate_from_episode(warming_curve(0.35), 1 / 12, 28.0, source="field")
    assert twin.drift_report()["status"] == "insufficient_data"


# --- episode detection -----------------------------------------------------
def test_episodes_are_found_in_an_ordinary_telemetry_stream():
    """The point of the module: the calibration data is already in the stream."""
    readings = []
    for _ in range(3):
        readings += [{"temp_c": t} for t in warming_curve(0.5, samples=30)]
        readings += [{"temp_c": t} for t in (5.0 + 10 * math.exp(-0.9 * i)
                                             for i in range(12))]   # recovery
    episodes = detect_warming_episodes(readings, ambient_c=28.0, interval_hours=1 / 12)
    assert len(episodes) >= 3
    assert all(e["rise_c"] >= 2.0 for e in episodes)
    assert all(e["samples"] >= 6 for e in episodes)


def test_quiet_running_before_an_outage_does_not_ruin_the_fit():
    """Regression guard, found end-to-end rather than in theory.

    A clean 5-minute logger recorded two hours at setpoint and then a textbook
    three-hour outage. The flat prefix was swallowed into the episode and the
    fit came out at R^2 = 0.74 — below the acceptance gate — so a perfect piece
    of evidence taught the twin nothing. Noisy loggers happened to escape this
    because their noise broke the episode up.
    """
    quiet = [{"temp_c": 5.0} for _ in range(24)]
    outage = [{"temp_c": t} for t in warming_curve(0.62, samples=36)]
    episodes = detect_warming_episodes(quiet + outage, ambient_c=28.0,
                                       interval_hours=1 / 12)
    assert len(episodes) == 1
    assert episodes[0]["trimmed_leading_samples"] >= 20
    k, r2, _ = fit_decay_constant(episodes[0]["temps_c"],
                                  episodes[0]["interval_hours"], 28.0)
    assert r2 > MIN_FIT_R_SQUARED
    assert k == pytest.approx(0.62, rel=0.10)


def test_trimming_keeps_the_last_pre_excursion_reading():
    """That reading IS the appliance's starting temperature; the fit needs it."""
    from coldproof_sa.lib.digital_twin import _trim_leading_plateau

    segment = [5.0] * 10 + [5.5, 7.0, 9.0, 11.0]
    offset = _trim_leading_plateau(segment, threshold=0.2)
    assert segment[offset] == pytest.approx(5.0)
    assert segment[offset + 1] > 5.0


def test_a_flat_stream_yields_no_episodes():
    """A fridge that held 5 degC all week taught us nothing, and says nothing."""
    readings = [{"temp_c": 5.0 + 0.05 * math.sin(i)} for i in range(400)]
    assert detect_warming_episodes(readings, ambient_c=28.0, interval_hours=1 / 12) == []


# --- persistence and the accumulation loop ---------------------------------
def test_calibration_survives_a_round_trip_through_disk():
    registry = TwinRegistry()
    registry.upsert_from_asset_record(ASSET)
    registry.ingest(ASSET["asset_id"],
                    [{"temp_c": t} for t in warming_curve(0.35)],
                    ambient_c=28.0, source="field", interval_hours=1 / 12)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "twins.json"
        registry.save(path)
        restored = TwinRegistry.load(path)
    a = registry.get(ASSET["asset_id"])
    b = restored.get(ASSET["asset_id"])
    assert b.k.value == pytest.approx(a.k.value)
    assert b.k.log_variance == pytest.approx(a.k.log_variance)
    assert b.k.observations == a.k.observations
    assert len(b.calibration_history) == len(a.calibration_history)
    assert b.calibration_status == a.calibration_status


def test_re_running_the_pipeline_never_resets_a_calibrated_twin():
    """The bug this guards cost a whole run's calibration in testing.

    Configuration carries the PRIOR. Once an appliance has taught the system
    something, configuration must not be able to overwrite it.
    """
    registry = TwinRegistry()
    registry.upsert_from_asset_record(ASSET)
    registry.ingest(ASSET["asset_id"],
                    [{"temp_c": t} for t in warming_curve(0.35)],
                    ambient_c=28.0, source="field", interval_hours=1 / 12)
    learned = registry.get(ASSET["asset_id"]).k.value

    # Someone edits parameters.yml and the pipeline runs again.
    registry.upsert_from_asset_record({**ASSET, "k_per_hour": 1.9, "doses": 999})
    twin = registry.get(ASSET["asset_id"])
    assert twin.k.value == pytest.approx(learned), "learned k must survive a re-run"
    assert twin.doses == 999, "but metadata must follow configuration"


def test_configuration_may_still_change_the_prior_of_an_untaught_twin():
    registry = TwinRegistry()
    registry.upsert_from_asset_record(ASSET)
    registry.upsert_from_asset_record({**ASSET, "k_per_hour": 1.9})
    assert registry.get(ASSET["asset_id"]).k.value == pytest.approx(1.9)


def test_ingest_accumulates_across_calls():
    """Two batches of telemetry must leave twice the evidence, not the same."""
    registry = TwinRegistry()
    registry.upsert_from_asset_record(ASSET)
    stream = [{"temp_c": t} for t in warming_curve(0.35)]
    registry.ingest(ASSET["asset_id"], stream, 28.0, "field", 1 / 12)
    first = registry.get(ASSET["asset_id"]).k.observations
    registry.ingest(ASSET["asset_id"], stream, 28.0, "field", 1 / 12)
    assert registry.get(ASSET["asset_id"]).k.observations == 2 * first


def test_a_corrupt_registry_file_does_not_crash_the_loader():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "twins.json"
        path.write_bytes(b"\xa6\xa6 not json")
        assert len(TwinRegistry.load(path)) == 0


def test_readings_for_an_unknown_asset_are_ignored_not_invented():
    registry = TwinRegistry()
    assert registry.ingest("NO-SUCH-ASSET", [{"temp_c": 5.0}] * 20,
                           28.0, "field", 1 / 12) == []
    assert len(registry) == 0


# --- mixed provenance in one stream ----------------------------------------
# The pipeline used to label an entire telemetry FILE with a single source. A
# clinic running a simulated feed while its hardware probe is repaired would
# then have had its simulated episodes counted as field evidence.
def _timed_curve(k: float, source: str, start_hours: float,
                 samples: int = 40) -> list[dict]:
    from datetime import datetime, timedelta, timezone

    base = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=start_hours)
    return [{"ts": (base + timedelta(hours=i / 12)).isoformat(),
             "temp_c": 28.0 - 23.0 * math.exp(-k * i / 12),
             "source": source}
            for i in range(samples)]


def _fresh_registry() -> TwinRegistry:
    registry = TwinRegistry()
    registry.upsert_from_asset_record({**ASSET, "asset_id": "MIX-01",
                                       "latent_reserve_hours": 0.0})
    return registry


def test_a_stream_is_split_by_provenance_not_labelled_wholesale():
    from coldproof_sa.pipelines.digital_twin.nodes import calibrate_twins

    stream = (_timed_curve(0.35, "local_sim", 0)
              + _timed_curve(0.42, "hardware", 12))
    telemetry = {"available": True, "source": "field",
                 "streams": {"MIX-01": stream}}
    twins_out, log = calibrate_twins(_fresh_registry().as_dict(), telemetry,
                                     {"calibration_ambient_c": 28.0}, {})
    assert set(log["by_asset"]["MIX-01"]["sources"]) == {"local_sim", "hardware"}
    twin = TwinRegistry.from_dict(twins_out).get("MIX-01")
    sources = {e.source for e in twin.accepted_calibrations}
    assert sources == {"local_sim", "hardware"}, "each episode keeps its own source"


def test_a_simulated_only_file_can_never_promote_a_twin():
    """Even when the file-level default says 'field'."""
    from coldproof_sa.pipelines.digital_twin.nodes import calibrate_twins

    telemetry = {"available": True, "source": "field",
                 "streams": {"MIX-01": _timed_curve(0.35, "local_sim", 0)}}
    twins_out, _ = calibrate_twins(_fresh_registry().as_dict(), telemetry,
                                   {"calibration_ambient_c": 28.0}, {})
    twin = TwinRegistry.from_dict(twins_out).get("MIX-01")
    assert twin.accepted_calibrations, "it should still learn from the data"
    assert twin.is_field_calibrated is False
    assert twin.calibration_status == "synthetic_only"


def test_the_api_telemetry_format_is_actually_readable_by_the_pipeline():
    """The API writes `by_asset`; this pipeline writes `streams`. One file has
    to be readable by both halves or the loop is only notionally closed."""
    from coldproof_sa.pipelines.digital_twin.nodes import load_telemetry

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "telemetry_readings.json"
        path.write_text(json.dumps({
            "generated_at": "2026-01-01T00:00:00+00:00",
            "written_by": "coldproof_sa.backend",
            "by_asset": {"MIX-01": _timed_curve(0.35, "hardware", 0)},
        }))
        out = load_telemetry({"telemetry_path": str(path)}, [])
    assert out["available"] is True
    assert list(out["streams"]) == ["MIX-01"]
    assert len(out["streams"]["MIX-01"]) == 40


def test_metadata_keys_are_not_mistaken_for_readings():
    """Regression guard: `payload.get('streams', payload)` counted the
    characters of a `generated_at` string as though they were readings."""
    from coldproof_sa.pipelines.digital_twin.nodes import load_telemetry

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "telemetry_readings.json"
        path.write_text(json.dumps({"generated_at": "2026-01-01T00:00:00+00:00",
                                    "written_by": "someone"}))
        out = load_telemetry({"telemetry_path": str(path),
                              "synthesise_telemetry": False}, [])
    assert out["available"] is False


# --- handover to the risk engine -------------------------------------------
def test_the_risk_engine_receives_the_calibrated_constant():
    """Where the loop closes: what the twin learned is what gets simulated."""
    twin = make_twin(k_per_hour=0.80)
    for day in range(1, 7):
        twin.calibrate_from_episode(
            warming_curve(0.35), 1 / 12, 28.0, source="field",
            timestamp=f"2026-05-{day:02d}T08:00:00+00:00")
    profile = twin.to_profile()
    assert profile.k_per_hour == pytest.approx(twin.k.value)
    assert profile.k_per_hour < 0.6, "the configured 0.80 must not survive"
    assert profile.asset_id == twin.asset_id
    assert profile.fit_r_squared is not None


def test_summary_is_serialisable_and_carries_the_provenance():
    twin = make_twin()
    twin.calibrate_from_episode(warming_curve(0.35), 1 / 12, 28.0, source="local_sim")
    payload = json.loads(json.dumps(twin.summary()))
    assert payload["calibration_status"] == "synthetic_only"
    assert payload["is_field_calibrated"] is False
    assert payload["calibrations_accepted"] == 1


# ---------------------------------------------------------------------------
# Leading-plateau trim, and automatic calibration from a live stream
#
# Both of these guard measured defects, not hypothetical ones. See the
# docstrings on `_trim_leading_plateau` and `app.backend._episode_key`.
# ---------------------------------------------------------------------------
def _outage_trace(k_true, ambient_c=27.0, setpoint_c=5.0, cycle_c=0.6,
                  idle_samples=24, outage_samples=36, interval_h=5 / 60.0,
                  noise_c=0.0, seed=7):
    """Idling with a compressor duty cycle, then an unpowered warming curve."""
    import math
    import random

    rng = random.Random(seed)
    idle = [setpoint_c + cycle_c * math.sin(i * 1.9) + rng.gauss(0.0, noise_c)
            for i in range(idle_samples)]
    warming = [ambient_c + (setpoint_c - ambient_c) * math.exp(-k_true * i * interval_h)
               + rng.gauss(0.0, noise_c) for i in range(outage_samples)]
    return idle + warming, interval_h


def test_the_plateau_trim_survives_compressor_cycling():
    """The measured defect. A fridge idling with a normal duty cycle used to
    have its excursion declared hours early, which dragged the fitted slope
    toward zero and reported `k` around HALF its true value -- i.e. the
    appliance holding twice as long as it does."""
    from coldproof_sa.lib.digital_twin import fit_decay_constant

    for k_true in (0.15, 0.55, 1.35, 2.5):
        temps, interval = _outage_trace(k_true, cycle_c=0.8)
        offset = _trim_leading_plateau(temps, threshold=0.2)
        k_fitted, r_squared, _ = fit_decay_constant(temps[offset:], interval, 27.0)
        assert abs(k_fitted / k_true - 1.0) < 0.15, (
            "k=%.4f fitted against a true %.2f (%.0f%% out) after trimming %d "
            "leading samples" % (k_fitted, k_true, 100 * (k_fitted / k_true - 1),
                                 offset))
        assert r_squared > 0.85, (k_true, r_squared)


def test_the_plateau_trim_is_not_biased_low():
    """Direction matters more than magnitude here. Under-estimating `k` tells an
    operator an appliance holds longer than it does, so a rule that errs must
    not err consistently downward."""
    from coldproof_sa.lib.digital_twin import fit_decay_constant

    errors = []
    for k_true in (0.15, 0.35, 0.55, 1.35, 2.5):
        for noise in (0.1, 0.3):
            temps, interval = _outage_trace(k_true, noise_c=noise, cycle_c=0.8)
            offset = _trim_leading_plateau(temps, threshold=0.2)
            k_fitted, _, _ = fit_decay_constant(temps[offset:], interval, 27.0)
            errors.append(k_fitted / k_true - 1.0)
    assert all(abs(e) < 0.30 for e in errors), errors
    # Not one-sided: the old rule was negative on every single case.
    assert not all(e < 0 for e in errors), (
        "every estimate came in low, which is the failure mode this guards: %r"
        % errors)


def test_a_quiet_appliance_is_still_trimmed_correctly():
    """The easy case must not regress while the hard one is fixed."""
    from coldproof_sa.lib.digital_twin import fit_decay_constant

    temps, interval = _outage_trace(0.55, cycle_c=0.0, noise_c=0.0)
    offset = _trim_leading_plateau(temps, threshold=0.2)
    k_fitted, r_squared, _ = fit_decay_constant(temps[offset:], interval, 27.0)
    assert abs(k_fitted - 0.55) < 0.02, k_fitted
    assert r_squared > 0.99


def test_one_outage_calibrates_a_twin_exactly_once():
    """The other measured defect, in the ingest scan rather than the fit.

    A live stream is rescanned as readings arrive, and the warming run still in
    progress is re-detected each time with a later end and more samples. Keyed
    on its extent, one physical outage presented as four separate episodes and
    would have been folded in four times -- four Kalman updates from one event,
    halving the reported uncertainty on `k` and inventing confidence nothing had
    earned. The identity of an episode is its START, and only COMPLETED curves
    are folded.

    This reimplements the two rules from `app.backend` rather than importing
    them, because importing the backend needs FastAPI. Keep them in step.
    """
    from datetime import datetime, timedelta, timezone
    from coldproof_sa.lib.digital_twin import AssetTwin, detect_warming_episodes

    def episode_key(episode):
        start = episode.get("start_ts")
        if start:
            return "ts:%s" % start
        return "head:%s" % ",".join("%.3f" % t for t in episode.get("temps_c", [])[:3])

    def episode_is_closed(episode, readings):
        return int(episode.get("end_index", 0)) < len(readings) - 1

    temps, _ = _outage_trace(0.55, cycle_c=0.6)
    recovery = [temps[-1] - (temps[-1] - 5.0) * (i / 12.0) for i in range(1, 13)]
    stream = temps + recovery

    base = datetime(2026, 9, 16, 8, 0, tzinfo=timezone.utc)
    readings = [{"ts": (base + timedelta(minutes=5 * i)).isoformat(),
                 "temp_c": round(t, 3), "probe_origin": "hardware"}
                for i, t in enumerate(stream)]

    twin = AssetTwin.from_asset_record(
        {"asset_id": "GROW-01", "k_per_hour": 0.80, "setpoint_c": 5.0})
    folded, accepted = set(), 0
    for n in range(30, len(readings) + 1, 12):          # the live scan cadence
        tail = readings[:n]
        for episode in detect_warming_episodes(tail, 27.0):
            key = episode_key(episode)
            if key in folded or not episode_is_closed(episode, tail):
                continue
            folded.add(key)
            event = twin.calibrate_from_episode(
                episode["temps_c"], episode["interval_hours"], 27.0,
                source="hardware", timestamp=episode.get("end_ts"))
            accepted += 1 if event.accepted else 0

    assert len(folded) == 1, (
        "one outage folded %d times — the episode key is tracking extent "
        "again" % len(folded))
    assert accepted == 1
    assert abs(twin.k.value - 0.55) < 0.12, twin.k.value
    assert twin.is_field_calibrated


def test_a_simulated_stream_never_becomes_field_evidence_via_autocalibration():
    """Automatic calibration must not be a back door around provenance. A twin
    taught only by `local_probe_feed` stays synthetic however many episodes it
    accumulates."""
    from datetime import datetime, timedelta, timezone
    from coldproof_sa.lib.digital_twin import AssetTwin, detect_warming_episodes
    from coldproof_sa.lib.sensors import SIMULATED_ORIGINS

    def episode_source(readings, episode):
        window = readings[episode.get("start_index", 0):episode.get("end_index", 0) + 1]
        origins = {str(r.get("probe_origin") or "unknown") for r in window}
        simulated = origins & set(SIMULATED_ORIGINS)
        if simulated:
            return sorted(simulated)[0]
        return origins.pop() if len(origins) == 1 else "mixed"

    temps, _ = _outage_trace(0.55)
    base = datetime(2026, 9, 16, 8, 0, tzinfo=timezone.utc)

    # All simulated.
    readings = [{"ts": (base + timedelta(minutes=5 * i)).isoformat(),
                 "temp_c": round(t, 3), "probe_origin": "local_sim"}
                for i, t in enumerate(temps)]
    episode = detect_warming_episodes(readings, 27.0)[0]
    assert episode_source(readings, episode) == "local_sim"

    twin = AssetTwin.from_asset_record({"asset_id": "SIM-01", "k_per_hour": 0.80})
    twin.calibrate_from_episode(episode["temps_c"], episode["interval_hours"],
                                27.0, source=episode_source(readings, episode))
    assert twin.is_field_calibrated is False

    # A simulated reading inside an otherwise real curve taints the episode: a
    # curve that is part arithmetic is not part measurement.
    #
    # The taint is injected INSIDE the fitted window, which is found first
    # rather than assumed. The detector trims the appliance's idling from the
    # front of the curve, so readings near the start of the stream are not part
    # of the episode at all — and a reading the fit never saw correctly has no
    # bearing on that fit's provenance.
    mixed = [dict(r, probe_origin="hardware") for r in readings]
    window = detect_warming_episodes(mixed, 27.0)[0]
    assert episode_source(mixed, window) == "hardware"
    first, last = window["start_index"], window["end_index"]
    assert last > first + 4, (first, last)
    for reading in mixed[first + 2:first + 5]:
        reading["probe_origin"] = "local_sim"
    episode = detect_warming_episodes(mixed, 27.0)[0]
    assert episode_source(mixed, episode) == "local_sim"

