"""The durable store, and the self-validation loop built on it.

Two things are being guarded here.

The first is ordinary persistence: readings, positions and calibrations survive
the process, replays do not double-count, and a partial update does not erase
the fields it did not mention.

The second is more important and less obvious. `forecast_metrics` is the number
this project will put in front of judges, so every way of making it look better
than it is gets a test: scoring against simulated observations, pooling easy
steady-state predictions in with the hard ones, matching a forecast to a reading
that is nowhere near its target time, and reporting 100% interval coverage as
though wide bands were accurate ones.
"""
from __future__ import annotations

import math
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.store import (  # noqa: E402
    STEADY_STATE_BAND_C,
    ColdProofStore,
    reset_store,
    store,
)

BASE = datetime(2026, 9, 16, 8, 0, tzinfo=timezone.utc)


@pytest.fixture
def db(tmp_path):
    instance = ColdProofStore(tmp_path / "test.sqlite3")
    yield instance
    instance.close()


def _at(minutes: float) -> str:
    return (BASE + timedelta(minutes=minutes)).isoformat()


# --- persistence -----------------------------------------------------------
def test_a_new_store_is_empty_and_in_wal_mode():
    """WAL is not a detail. The moment this database is most likely to be
    interrupted mid-write is a power cut, and a power cut is exactly the event
    whose readings matter most."""
    with tempfile.TemporaryDirectory() as folder:
        instance = ColdProofStore(Path(folder) / "t.sqlite3")
        summary = instance.summary()
        assert summary["journal_mode"] == "wal"
        assert summary["rows"]["reading"] == 0
        assert summary["schema_version"] >= 1
        instance.close()


def test_readings_survive_and_are_returned_in_measurement_order(db):
    for i in (3, 1, 2, 0):                       # deliberately out of order
        db.record_reading("A1", _at(5 * i), 5.0 + i, "hardware")
    rows = db.readings_for("A1")
    assert [r["temp_c"] for r in rows] == [5.0, 6.0, 7.0, 8.0], (
        "readings must come back on the time axis they were MEASURED on, not "
        "the order they happened to arrive in — a buffered phone delivers a "
        "whole outage out of order")


def test_a_replayed_buffer_does_not_double_count(db):
    rows = [{"asset_id": "A1", "measured_at": _at(5 * i), "temp_c": 5.0 + 0.1 * i,
             "probe_origin": "hardware"} for i in range(20)]
    assert db.record_readings(rows) == 20
    assert db.record_readings(rows) == 0
    assert db.record_readings(rows) == 0
    assert db.reading_counts()["A1"] == 20


def test_positions_persist_and_deduplicate(db):
    assert db.record_position("V1", _at(0), 24.76, -28.75, speed_kmh=62.0) is True
    assert db.record_position("V1", _at(0), 24.76, -28.75) is False
    db.record_position("V1", _at(5), 24.80, -28.70)
    assert len(db.positions_for("V1")) == 2
    assert db.tracked_assets() == ["V1"]


def test_a_partial_appliance_update_does_not_erase_its_thresholds(db):
    """A measured defect in this module's first version. Correcting a dose count
    nulled every field the caller did not mention — including the alarm
    thresholds that decide when the appliance is at risk."""
    db.upsert_appliance({"asset_id": "A1", "facility_id": "C1",
                         "product_key": "pcv13", "k_per_hour": 0.55,
                         "alarm_min_c": 3.0, "alarm_max_c": 7.0, "doses": 400})
    db.upsert_appliance({"asset_id": "A1", "doses": 450})
    record = db.appliances()[0]
    assert record["doses"] == 450
    assert record["alarm_min_c"] == 3.0
    assert record["alarm_max_c"] == 7.0
    assert record["product_key"] == "pcv13"
    assert record["k_per_hour"] == 0.55


def test_provenance_is_one_query(db):
    """The honest answer to "is any of this real" should not require reading
    every row."""
    for i in range(10):
        db.record_reading("A1", _at(i), 5.0, "hardware")
    for i in range(30):
        db.record_reading("A2", _at(i), 5.0, "local_sim")
    assert db.origin_counts() == {"local_sim": 30, "hardware": 10}


def test_pruning_keeps_the_newest(db):
    for i in range(50):
        db.record_reading("A1", _at(i), 5.0 + i * 0.01, "hardware")
    db.prune_readings(keep_per_asset=20)
    rows = db.readings_for("A1", limit=100)
    assert len(rows) == 20
    assert rows[0]["measured_at"] == _at(30)


def test_the_json_export_is_a_derived_artefact(db, tmp_path):
    for i in range(12):
        db.record_reading("A1", _at(5 * i), 5.0, "hardware", sensor="dht22")
    target = db.export_telemetry_json(tmp_path / "telemetry_readings.json")
    assert target.exists()
    fresh = ColdProofStore(tmp_path / "second.sqlite3")
    assert fresh.import_telemetry_json(target) == 12
    assert fresh.reading_counts()["A1"] == 12
    fresh.close()


# --- the self-validation loop ---------------------------------------------
def _warming_case(db, asset_id="A1", n=30, k=0.55, ambient=27.0, start=5.0,
                  error_c=0.25, band_c=1.2, horizon_h=0.5, origin="hardware",
                  offset_minutes=0.0):
    """Record n forecasts of a warming curve, plus the readings that resolve them."""
    for i in range(n):
        made = BASE + timedelta(hours=1, minutes=5 * i + offset_minutes)
        elapsed_h = i * 5 / 60.0
        now_c = ambient + (start - ambient) * math.exp(-k * elapsed_h)
        truth = ambient + (start - ambient) * math.exp(
            -k * (elapsed_h + horizon_h))
        db.record_reading(asset_id,
                          (made + timedelta(hours=horizon_h)).isoformat(),
                          truth + error_c, origin)
        db.record_forecast(asset_id, horizon_h, truth,
                           lower_c=truth - band_c, upper_c=truth + band_c,
                           start_c=now_c, ambient_c=ambient, k_used=k,
                           field_calibrated=True, made_at=made.isoformat())


def test_a_forecast_is_scored_against_the_reading_nearest_its_target(db):
    _warming_case(db)
    scored = db.score_due_forecasts(now=(BASE + timedelta(days=1)).isoformat())
    assert len(scored) == 30
    metrics = db.forecast_metrics(hardware_only=True, regime="excursion")
    assert metrics["n"] == 30
    # The injected error is a constant +0.25 degC, so this is checking the
    # arithmetic end to end rather than a tolerance.
    assert metrics["mae_c"] == pytest.approx(0.25, abs=0.01)
    assert metrics["bias_c"] == pytest.approx(0.25, abs=0.01)


def test_a_forecast_is_never_scored_twice(db):
    _warming_case(db, n=10)
    first = db.score_due_forecasts(now=(BASE + timedelta(days=1)).isoformat())
    second = db.score_due_forecasts(now=(BASE + timedelta(days=1)).isoformat())
    assert len(first) == 10
    assert second == []


def test_a_forecast_with_no_reading_near_its_target_stays_unscored(db):
    """Matching a six-hour prediction to a reading ninety minutes late measures
    the wrong thing and quietly improves the apparent accuracy."""
    db.record_reading("A1", _at(0), 5.0, "hardware")
    db.record_forecast("A1", 6.0, 12.0, lower_c=10.0, upper_c=14.0,
                       start_c=5.0, made_at=_at(0))
    pending_before = db.pending_forecasts()
    scored = db.score_due_forecasts(now=(BASE + timedelta(days=2)).isoformat())
    assert scored == []
    assert db.pending_forecasts() == pending_before
    assert db.forecast_metrics()["n"] == 0


def test_a_reading_just_inside_the_tolerance_does_resolve_a_forecast(db):
    """The complement of the test above: the matching window has to be usable,
    or a five-minute logger would score almost nothing."""
    db.record_forecast("A1", 1.0, 9.0, lower_c=8.0, upper_c=10.0, start_c=5.0,
                       made_at=_at(0))
    db.record_reading("A1", _at(60 + 5), 9.2, "hardware")     # 5 min late
    scored = db.score_due_forecasts(now=(BASE + timedelta(days=1)).isoformat())
    assert len(scored) == 1
    assert scored[0]["error_c"] == pytest.approx(0.2, abs=1e-6)


def test_simulated_observations_are_excluded_from_a_hardware_figure(db):
    """Scoring a forecast against a simulated reading measures the simulator's
    agreement with the model. That is not evidence about anything, so it must
    not be able to reach a quoted accuracy figure."""
    _warming_case(db, asset_id="REAL", origin="hardware", n=10)
    _warming_case(db, asset_id="SIM", origin="local_sim", n=10, error_c=0.0)
    db.score_due_forecasts(now=(BASE + timedelta(days=1)).isoformat())

    pooled = db.forecast_metrics(regime="excursion")
    hardware = db.forecast_metrics(hardware_only=True, regime="excursion")
    assert pooled["n"] == 20
    assert hardware["n"] == 10
    assert "local_sim" not in (hardware["origins"] or [])
    # The simulated half is error-free, so pooling it in flatters the figure.
    assert hardware["mae_c"] > pooled["mae_c"]


def test_steady_state_forecasts_do_not_inflate_the_headline(db):
    """A powered fridge sits at its setpoint, so predicting it will still be
    there in thirty minutes is right essentially always. Pooled in, those
    dominate the average and the headline stops being about warming — which is
    the only thing anyone needs predicted."""
    for i in range(60):                                    # steady, exact
        made = BASE + timedelta(minutes=5 * i)
        db.record_reading("A1", (made + timedelta(minutes=30)).isoformat(),
                          5.0, "hardware")
        db.record_forecast("A1", 0.5, 5.0, lower_c=4.2, upper_c=5.8,
                           start_c=5.0, made_at=made.isoformat())
    # Offset well clear of the steady block above. `forecast` is unique on
    # (asset_id, made_at, horizon_hours), so an overlapping made_at would be
    # silently IGNOREd as a duplicate — correct in production, and the reason
    # the first version of this test measured nothing.
    _warming_case(db, n=20, error_c=0.6, offset_minutes=600)
    db.score_due_forecasts(now=(BASE + timedelta(days=1)).isoformat())

    pooled = db.forecast_metrics(hardware_only=True)
    steady = db.forecast_metrics(hardware_only=True, regime="steady")
    excursion = db.forecast_metrics(hardware_only=True, regime="excursion")

    assert steady["n"] + excursion["n"] == pooled["n"], (
        "the two regimes must partition the scored set exactly")
    assert steady["mae_c"] == pytest.approx(0.0, abs=1e-6)
    assert excursion["mae_c"] == pytest.approx(0.6, abs=0.02)
    assert pooled["mae_c"] < excursion["mae_c"], (
        "pooling must be the flattering figure — that is why the honest one is "
        "the default")
    assert "NOT evidence" in steady["note"]
    assert "honest headline" in excursion["note"]


def test_the_regime_split_uses_the_documented_band(db):
    """Just below the band is steady; just above it is an excursion."""
    for label, delta in (("under", STEADY_STATE_BAND_C * 0.5),
                         ("over", STEADY_STATE_BAND_C * 2.0)):
        made = BASE + timedelta(hours=1 if label == "under" else 5)
        db.record_forecast("A%s" % label, 0.5, 5.0 + delta, lower_c=0.0,
                           upper_c=20.0, start_c=5.0, made_at=made.isoformat())
        db.record_reading("A%s" % label,
                          (made + timedelta(minutes=30)).isoformat(),
                          5.0 + delta, "hardware")
    db.score_due_forecasts(now=(BASE + timedelta(days=1)).isoformat())
    assert db.forecast_metrics(regime="steady")["n"] == 1
    assert db.forecast_metrics(regime="excursion")["n"] == 1


def test_interval_coverage_is_measured_not_asserted(db):
    """The number that validates the UNCERTAINTY rather than the estimate."""
    # Bands of +-0.2 against a constant +-0.5 error: roughly nothing lands
    # inside, and the metric has to say so rather than round it away.
    for i in range(20):
        made = BASE + timedelta(hours=1, minutes=5 * i)
        db.record_reading("A1", (made + timedelta(minutes=30)).isoformat(),
                          12.0 + 0.5, "hardware")
        db.record_forecast("A1", 0.5, 12.0, lower_c=11.8, upper_c=12.2,
                           start_c=5.0, made_at=made.isoformat())
    db.score_due_forecasts(now=(BASE + timedelta(days=1)).isoformat())
    metrics = db.forecast_metrics(hardware_only=True, regime="excursion")
    assert metrics["interval_coverage"] == 0.0
    assert "understated" in metrics["note"]


def test_full_coverage_is_reported_as_width_not_accuracy(db):
    """A 95% interval that never misses is not accurate, it is too wide. It
    bought its coverage by refusing to commit, and "between 20 minutes and nine
    hours" is not a number anyone can act on."""
    _warming_case(db, n=25, error_c=0.1, band_c=6.0)
    db.score_due_forecasts(now=(BASE + timedelta(days=1)).isoformat())
    metrics = db.forecast_metrics(hardware_only=True, regime="excursion")
    assert metrics["interval_coverage"] == 1.0
    assert "too wide" in metrics["note"]
    assert "not accuracy" in metrics["note"]


def test_bias_is_called_out_separately_from_noise(db):
    """A biased predictor is more dangerous than a noisy one: the errors do not
    cancel, and the direction tells you which way you will be wrong."""
    _warming_case(db, n=25, error_c=-1.4, band_c=4.0)
    db.score_due_forecasts(now=(BASE + timedelta(days=1)).isoformat())
    metrics = db.forecast_metrics(hardware_only=True, regime="excursion")
    assert metrics["bias_c"] == pytest.approx(-1.4, abs=0.02)
    assert "colder" in metrics["note"]
    assert "systematic" in metrics["note"]


def test_no_scored_forecast_reports_unmeasured_rather_than_zero(db):
    """"We have not measured this" and "this is perfect" must never look alike."""
    metrics = db.forecast_metrics(hardware_only=True)
    assert metrics["n"] == 0
    assert metrics["mae_c"] is None
    assert metrics["interval_coverage"] is None
    assert "unmeasured" in metrics["note"]


def test_a_small_sample_says_so(db):
    _warming_case(db, n=5)
    db.score_due_forecasts(now=(BASE + timedelta(days=1)).isoformat())
    metrics = db.forecast_metrics(hardware_only=True, regime="excursion")
    assert metrics["n"] == 5
    assert "Too few to be conclusive" in metrics["note"]


def test_calibrations_are_recorded_with_their_provenance(db):
    db.record_calibration({"asset_id": "A1", "trigger": "automatic",
                           "source": "hardware", "samples": 41,
                           "ambient_c": 27.0, "k_measured": 0.55,
                           "r_squared": 0.98, "k_before": 0.80,
                           "k_after": 0.57, "accepted": True,
                           "reason": "accepted (hardware)"})
    db.record_calibration({"asset_id": "A1", "trigger": "automatic",
                           "source": "local_sim", "accepted": False,
                           "reason": "R^2 below the floor"})
    rows = db.calibrations_for("A1")
    assert len(rows) == 2
    assert {r["source"] for r in rows} == {"hardware", "local_sim"}
    assert any(r["accepted"] == 0 for r in rows), (
        "rejected calibrations must be kept — 'why has this fridge not "
        "calibrated in six weeks' has to be answerable")


def test_the_process_wide_store_is_a_singleton(tmp_path):
    reset_store()
    try:
        first = store(tmp_path / "singleton.sqlite3")
        second = store(tmp_path / "ignored.sqlite3")
        assert first is second
    finally:
        reset_store()
