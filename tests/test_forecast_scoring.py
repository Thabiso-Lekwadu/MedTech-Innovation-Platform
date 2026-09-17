"""The accuracy figures, and the three ways they can lie.

This file exists because of a screenshot: the validation tab showed 0 forecasts
scored and 1,338 "awaiting their horizon", and the reasonable question was
whether the computation worked at all.

It did. What the investigation found instead was worse and quieter:

  * 11,549 readings in a live database were dated in the FUTURE, up to five
    weeks ahead, left behind by a compressed demonstration feed whose simulated
    clock outran real time. Scoring matches a prediction to the reading nearest
    its target, so those rows were satisfying matches they had nothing to do
    with. The resulting interval coverage was 0.3%, which reads as a
    catastrophically broken model and was in fact a clock problem.
  * 126 predictions had passed their horizon with no reading near them. They can
    never be scored, and they were being counted as "awaiting their horizon",
    which is a queue that only ever grows and hides a reporting outage.
  * The zero itself was correct: every reading was simulated and the panel was
    filtered to real probes.

The first group of tests proves the arithmetic. The rest prove the guards.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.store import ColdProofStore                      # noqa: E402

BASE = datetime(2026, 9, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def db():
    store = ColdProofStore(":memory:")
    yield store
    store.close()


def _forecast(db, asset="A", made=None, horizon=0.5, predicted=5.0,
              lower=3.0, upper=7.0, start=5.0):
    return db.record_forecast(asset_id=asset, horizon_hours=horizon,
                              predicted_c=predicted, lower_c=lower,
                              upper_c=upper, start_c=start,
                              made_at=(made or BASE).isoformat())


# --- the arithmetic -------------------------------------------------------
#
# Errors chosen so every figure can be checked by hand:
#   mean |e| = 1.3    mean e = 0.0    8 of 10 inside a +/-2 band
ERRORS = [1.0, -1.0, 2.0, -2.0, 0.5, -0.5, 3.0, -3.0, 0.0, 0.0]


def _score_known_errors(db, origin="hardware"):
    for i, err in enumerate(ERRORS):
        target = _forecast(db, made=BASE + timedelta(minutes=i))
        db.record_reading("A", target, 5.0 + err, origin)
    return db.score_due_forecasts(now=(BASE + timedelta(hours=2)).isoformat())


def test_mean_absolute_error_is_the_mean_absolute_error(db):
    _score_known_errors(db)
    expected = sum(abs(e) for e in ERRORS) / len(ERRORS)
    assert db.forecast_metrics(asset_id="A")["mae_c"] == pytest.approx(expected)


def test_bias_is_signed_and_cancels(db):
    """Bias is more dangerous than noise: the errors do not cancel in reality,
    and the sign says which way you will be wrong. Here they are symmetric, so
    it must come out at zero while MAE does not."""
    _score_known_errors(db)
    metrics = db.forecast_metrics(asset_id="A")
    assert metrics["bias_c"] == pytest.approx(0.0)
    assert metrics["mae_c"] > 1.0


def test_interval_coverage_counts_outcomes_inside_the_band(db):
    """The figure that validates the uncertainty rather than the estimate."""
    _score_known_errors(db)
    expected = sum(1 for e in ERRORS if -2.0 <= e <= 2.0) / len(ERRORS)
    assert db.forecast_metrics(asset_id="A")["interval_coverage"] == pytest.approx(expected)


def test_a_one_hundred_percent_coverage_is_called_out_as_width(db):
    """100% is not a good score. A 95% interval that never misses is too wide
    to act on, and the note has to say so rather than let it read as accuracy."""
    for i in range(6):
        target = _forecast(db, made=BASE + timedelta(minutes=i),
                           lower=-50.0, upper=50.0)
        db.record_reading("A", target, 5.2, "hardware")
    db.score_due_forecasts(now=(BASE + timedelta(hours=2)).isoformat())
    metrics = db.forecast_metrics(asset_id="A")
    assert metrics["interval_coverage"] == pytest.approx(1.0)
    assert "too wide" in metrics["note"]


def test_the_steady_and_excursion_regimes_are_scored_apart(db):
    """Pooling hides the hard cases behind the easy ones.

    A forecast that predicts the appliance will stay where it already is is
    true almost by default. Averaged in with the predictions that commit to a
    change, it measures how often fridges work rather than how well warming is
    predicted.
    """
    for i in range(6):                                    # steady, easy
        target = _forecast(db, made=BASE + timedelta(minutes=i),
                           predicted=5.1, start=5.0, lower=4.0, upper=6.0)
        db.record_reading("A", target, 5.05, "hardware")
    for i in range(6, 12):                                # excursion, hard
        target = _forecast(db, made=BASE + timedelta(minutes=i),
                           predicted=18.0, start=5.0, lower=14.0, upper=22.0)
        db.record_reading("A", target, 21.0, "hardware")
    db.score_due_forecasts(now=(BASE + timedelta(hours=3)).isoformat())

    steady = db.forecast_metrics(asset_id="A", regime="steady")
    excursion = db.forecast_metrics(asset_id="A", regime="excursion")
    assert steady["n"] == 6 and excursion["n"] == 6
    assert steady["mae_c"] < 0.5
    assert excursion["mae_c"] > 2.0


# --- the screenshot's zero ------------------------------------------------
def test_a_simulated_observation_is_not_validation(db):
    """This is exactly why the panel showed zero, and it is correct.

    Scoring a prediction against a simulated reading measures the simulator's
    agreement with the model, which is evidence about nothing.
    """
    _score_known_errors(db, origin="local_sim")
    assert db.forecast_metrics(asset_id="A", hardware_only=True)["n"] == 0
    assert db.forecast_metrics(asset_id="A", hardware_only=False)["n"] == len(ERRORS)


# --- matching discipline --------------------------------------------------
def test_a_reading_outside_the_tolerance_does_not_score_a_forecast(db):
    """Scoring a thirty-minute prediction against a reading ninety minutes late
    measures the wrong thing and quietly widens the apparent accuracy."""
    target = _forecast(db)
    late = datetime.fromisoformat(target) + timedelta(minutes=45)
    db.record_reading("A", late.isoformat(), 5.2, "hardware")
    assert db.score_due_forecasts(now=(BASE + timedelta(hours=3)).isoformat()) == []
    assert db.forecast_metrics(asset_id="A")["n"] == 0


def test_the_nearest_reading_wins(db):
    target = _forecast(db)
    when = datetime.fromisoformat(target)
    db.record_reading("A", (when - timedelta(minutes=6)).isoformat(), 9.0, "hardware")
    db.record_reading("A", (when + timedelta(minutes=1)).isoformat(), 5.5, "hardware")
    db.score_due_forecasts(now=(BASE + timedelta(hours=2)).isoformat())
    assert db.forecast_metrics(asset_id="A")["mae_c"] == pytest.approx(0.5)


# --- pending versus expired -----------------------------------------------
def test_a_forecast_whose_horizon_has_not_arrived_is_pending(db):
    now = datetime.now(timezone.utc)
    _forecast(db, made=now, horizon=2.0)
    assert db.pending_forecasts() == 1
    assert db.expired_forecasts()["count"] == 0


def test_a_forecast_that_expired_unmatched_is_not_pending(db):
    """The defect from the screenshot: 126 of these were being reported as
    'awaiting their horizon', a queue that only ever grows."""
    now = datetime.now(timezone.utc)
    _forecast(db, made=now - timedelta(hours=6), horizon=0.5)
    assert db.pending_forecasts() == 0
    expired = db.expired_forecasts()
    assert expired["count"] == 1
    assert "not reporting" in expired["note"]


def test_expired_forecasts_name_the_appliance(db):
    """Because an appliance appearing here repeatedly is a probe fault, and
    that is a different problem from a bad model."""
    now = datetime.now(timezone.utc)
    for i in range(3):
        _forecast(db, asset="QUIET-01", made=now - timedelta(hours=6, minutes=i))
    rows = db.expired_forecasts()["by_asset"]
    assert rows[0]["asset_id"] == "QUIET-01"
    assert rows[0]["n"] == 3


# --- future-dated readings ------------------------------------------------
def test_a_future_dated_reading_is_detected(db):
    now = datetime.now(timezone.utc)
    db.record_reading("A", (now + timedelta(days=30)).isoformat(), 27.0, "local_sim")
    found = db.future_dated_readings()
    assert found["count"] == 1
    assert "corrupt forecast scoring" in found["note"]
    assert db.summary()["future_dated_readings"] == 1
    assert db.summary()["data_integrity_warning"]


def test_a_clean_database_reports_no_integrity_warning(db):
    db.record_reading("A", BASE.isoformat(), 5.0, "hardware")
    assert db.future_dated_readings()["count"] == 0
    assert db.summary()["data_integrity_warning"] is None


def test_purging_also_undoes_the_scores_built_on_them(db):
    """Deleting the readings alone would leave the damage behind.

    A forecast already scored against a time-travelled reading keeps its error,
    its coverage flag and its scored_at, and would go on contributing to the
    published figures with its evidence deleted.
    """
    now = datetime.now(timezone.utc)
    # Target 30 minutes out, so the reading matching it is dated AHEAD of real
    # now: exactly what a runaway simulated clock produces. Scoring is then run
    # with a clock wound forward, which is how the real instance reached this
    # state, one tick at a time.
    target = _forecast(db, made=now)
    assert datetime.fromisoformat(target) > now
    db.record_reading("A", target, 27.0, "local_sim")
    db.score_due_forecasts(now=(now + timedelta(hours=2)).isoformat())
    assert db.forecast_metrics(asset_id="A")["n"] == 1
    assert db.scores_from_future_dated_readings() == 1

    removed = db.purge_future_readings()
    assert removed["readings"] == 1
    assert removed["scores_reset"] == 1
    assert db.forecast_metrics(asset_id="A")["n"] == 0
    # The prediction itself survives, and goes back in the queue.
    assert db.pending_forecasts() == 1


def test_the_purge_leaves_a_trace(db):
    now = datetime.now(timezone.utc)
    db.record_reading("A", (now + timedelta(days=1)).isoformat(), 9.0, "local_sim")
    db.purge_future_readings()
    assert "future_readings_purged" in [r["kind"] for r in db.events()]
