"""The Interruption Simulator's random numbers: fresh, reproducible on request,
and distributed as the model says.

Generator: NumPy's PCG64 (O'Neill, 2014), which passes the TestU01 BigCrush
and PractRand batteries; these tests do not re-test the generator itself. They
test what this project does with it:

* every run gets NEW random numbers (a fresh seed from the operating system's
  secure source), and reports the seed;
* the same seed repeats a run exactly;
* each sampled input has the distribution the model claims (goodness of fit),
  the inputs are independent of each other and of the trial order, and the
  Monte Carlo error reported with a result is the error actually seen between
  runs.

Goodness-of-fit tests use fixed seeds and large samples, so they are
deterministic; a significance level of 0.001 keeps a correct implementation
from failing by chance, and each test also shows it would reject a wrong
distribution, so it is not passing because it cannot fail.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy import stats

from coldproof_sa.lib.potency import EPI_PRODUCTS
from coldproof_sa.lib.storage_risk import (
    INTERRUPTION_CAUSES,
    FridgeThermalProfile,
    InterruptionWindow,
    fresh_seed,
    sample_durations,
    sample_trial_inputs,
    simulate_storage_interruption,
)

ROOT = Path(__file__).resolve().parents[1]
ALPHA = 1e-3
N = 20000


def _sim(**kw):
    args = dict(fridge=FridgeThermalProfile("A", k_per_hour=1.0),
                window=InterruptionWindow("2026-01-01T00:00:00+02:00", expected_hours=3.0,
                                          source="distribution_fault"),
                product=EPI_PRODUCTS["opv"], ambient_mean_c=30.0, trials=400,
                door_openings_lambda=1.0)
    args.update(kw)
    return simulate_storage_interruption(**args)


# --- fresh and reproducible -------------------------------------------------
def test_every_run_draws_new_random_numbers():
    seeds = {fresh_seed() for _ in range(2000)}
    assert len(seeds) == 2000                      # 63-bit seeds never repeat in practice
    a, b = _sim(), _sim()
    assert a["seed"] != b["seed"]
    assert a["rng"] == "NumPy PCG64"
    assert (a["mean_peak_temp_c"], a["p95_peak_temp_c"]) != (b["mean_peak_temp_c"],
                                                             b["p95_peak_temp_c"])


def test_a_seed_repeats_a_run_exactly():
    first = _sim()
    again = _sim(seed=first["seed"])
    assert again == first


def test_the_generator_is_pcg64():
    assert type(np.random.default_rng(1).bit_generator).__name__ == "PCG64"


# --- the distributions are the ones the model claims ------------------------
def test_published_load_reduction_window_is_normal_about_its_length():
    cause = INTERRUPTION_CAUSES["load_reduction"]
    d = sample_durations(2.0, cause, N, np.random.default_rng(1))
    assert stats.kstest(d, "norm", args=(2.0, cause.dispersion)).pvalue > ALPHA
    assert stats.kstest(d, "norm", args=(2.0, 0.6)).pvalue < ALPHA       # would catch wrong sd


@pytest.mark.parametrize("key", ["municipal_planned", "distribution_fault", "equipment_failure"])
def test_unplanned_durations_are_lognormal_with_the_stated_median(key):
    cause = INTERRUPTION_CAUSES[key]
    d = sample_durations(4.0, cause, N, np.random.default_rng(2))
    z = np.log(d / 4.0)
    assert stats.kstest(z, "norm", args=(0.0, cause.dispersion)).pvalue > ALPHA
    assert np.median(d) == pytest.approx(4.0, rel=0.03)
    assert d.mean() == pytest.approx(4.0 * np.exp(cause.dispersion ** 2 / 2), rel=0.05)
    assert stats.kstest(d, "norm", args=(d.mean(), d.std())).pvalue < ALPHA   # not normal


def test_ambient_start_and_door_openings_have_their_stated_distributions():
    rng = np.random.default_rng(3)
    durations = np.full(N, 3.0)
    x = sample_trial_inputs(rng, N, 30.0, 2.5, 5.0, 0.8, 1.5, durations)
    assert stats.kstest(x["ambient_c"], "norm", args=(30.0, 2.5)).pvalue > ALPHA
    assert stats.kstest(x["start_c"], "uniform", args=(4.2, 1.6)).pvalue > ALPHA
    counts = x["door_counts"]
    assert counts.mean() == pytest.approx(1.5, rel=0.03)
    assert counts.var() / counts.mean() == pytest.approx(1.0, abs=0.05)   # Poisson: var = mean
    ks = np.arange(0, 7)
    observed = np.array([(counts == k).sum() for k in ks[:-1]] + [(counts >= 6).sum()])
    expected = np.append(stats.poisson.pmf(ks[:-1], 1.5), stats.poisson.sf(5, 1.5)) * N
    assert stats.chisquare(observed, expected).pvalue > ALPHA
    times = np.concatenate([np.asarray(t) for t in x["door_times_h"] if len(t)]) / 3.0
    assert stats.kstest(times, "uniform").pvalue > ALPHA                  # a Poisson process


def test_inputs_are_independent_of_each_other_and_of_trial_order():
    rng = np.random.default_rng(4)
    durations = sample_durations(3.0, INTERRUPTION_CAUSES["distribution_fault"], N, rng)
    x = sample_trial_inputs(rng, N, 30.0, 2.5, 5.0, 0.8, 1.5, durations)
    cols = {"duration": durations, "ambient": x["ambient_c"], "start": x["start_c"],
            "doors": x["door_counts"].astype(float)}
    bound = 4.0 / np.sqrt(N)                    # |r| beyond 4 standard errors
    names = list(cols)
    for i, a in enumerate(names):
        series = cols[a]
        assert abs(np.corrcoef(series[:-1], series[1:])[0, 1]) < bound, a   # no serial correlation
        above = series > np.median(series)
        runs = 1 + np.count_nonzero(above[1:] != above[:-1])
        n1, n2 = above.sum(), (~above).sum()
        mu = 2 * n1 * n2 / (n1 + n2) + 1
        sd = np.sqrt((mu - 1) * (mu - 2) / (n1 + n2 - 1))
        assert abs(runs - mu) / sd < 4.0, a                                  # runs test
        for b in names[i + 1:]:
            assert abs(np.corrcoef(series, cols[b])[0, 1]) < bound, (a, b)


def test_the_reported_monte_carlo_error_matches_the_spread_between_runs():
    # Conditions where a breach is close to a coin toss, so there is spread to measure.
    runs = [_sim(trials=300, ambient_mean_c=25.0, door_openings_lambda=0.0,
                 fridge=FridgeThermalProfile("A", k_per_hour=0.5),
                 window=InterruptionWindow("2026-01-01T00:00:00+02:00", expected_hours=0.3,
                                           source="distribution_fault"))
            for _ in range(60)]
    p = np.array([r["prob_breach"] for r in runs])
    se = np.mean([r["prob_breach_se"] for r in runs])
    assert 0 < p.mean() < 1
    assert 0.6 < p.std(ddof=1) / se < 1.5


# --- the service and the page ---------------------------------------------------
@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("COLDPROOF_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("COLDPROOF_DB", str(tmp_path / "coldproof.sqlite3"))
    monkeypatch.setenv("COLDPROOF_AUTOCAL", "0")
    monkeypatch.setenv("COLDPROOF_FORECAST", "0")
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    importlib.import_module("coldproof_sa.lib.store").reset_store()
    sys.modules.pop("app.backend", None)
    backend = importlib.import_module("app.backend")
    from fastapi.testclient import TestClient
    with TestClient(backend.app) as client:
        yield client
    importlib.import_module("coldproof_sa.lib.store").reset_store()
    sys.modules.pop("app.backend", None)


def test_each_simulator_run_is_new_and_any_run_can_be_repeated(api):
    api.post("/v1/assets", json={"asset_id": "F-1", "facility_id": "CLIN-KZN-01",
                                 "kind": "domestic_refrigerator", "product": "opv"})
    api.post("/v1/assets", json={"asset_id": "F-2", "facility_id": "CLIN-KZN-01",
                                 "kind": "ice_lined_refrigerator", "product": "opv"})
    body = {"expected_hours": 3, "source": "distribution_fault", "ambient_c": 30,
            "trials": 300}
    a = api.post("/v1/storage/simulate", json=body).json()
    b = api.post("/v1/storage/simulate", json=body).json()
    assert a["window"]["seed_source"] == b["window"]["seed_source"] == "fresh"
    assert a["window"]["seed"] != b["window"]["seed"]
    assert a["window"]["duration_hours_p95"] != b["window"]["duration_hours_p95"]
    # One seed per run, shared by its appliances: the same outage hits both.
    assert {r["seed"] for r in a["results"]} == {a["window"]["seed"]}
    again = api.post("/v1/storage/simulate", json=dict(body, seed=a["window"]["seed"])).json()
    assert again["window"]["seed_source"] == "supplied"
    assert [r["prob_breach"] for r in again["results"]] == [r["prob_breach"] for r in a["results"]]
    assert api.post("/v1/storage/simulate", json=dict(body, seed=-1)).status_code == 422
