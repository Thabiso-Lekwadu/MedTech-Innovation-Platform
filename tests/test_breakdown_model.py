"""The breakdown model: cleaning, features, target, model, metrics, drift, registry.

Example tests pin specific behaviour; property tests (seeded, thousands of
generated cases, in the style of tests/test_road_quality.py) pin the rules that
must hold for every input.
"""
from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd
import pytest

from coldproof_sa.lib.breakdown import drift as D
from coldproof_sa.lib.breakdown import pipeline as P
from coldproof_sa.lib.breakdown.config import BreakdownConfig
from coldproof_sa.lib.breakdown.dataset import (
    build_landmarks,
    expand_to_bins,
    observation_end,
    temporal_split,
)
from coldproof_sa.lib.breakdown.evaluation import (
    brier_ipcw,
    concordance_index,
    distinct_breakdowns,
    evaluate,
    kaplan_meier,
    time_dependent_auc,
)
from coldproof_sa.lib.breakdown.features import FEATURES, build_features
from coldproof_sa.lib.breakdown.model import BreakdownSurvivalModel, LifeTableBaseline
from coldproof_sa.lib.breakdown.preprocess import clean_readings
from coldproof_sa.lib.breakdown.registry import ModelRegistry, RegistryError
from coldproof_sa.lib.breakdown.simulate import simulate_fleet

NOW = pd.Timestamp("2026-10-18T12:00:00Z")
CFG = BreakdownConfig(sim_appliances=30, sim_days=400, max_iter=150, min_train_events=12)


# ===========================================================================
# Shared fixtures: one simulated fleet, prepared once.
# ===========================================================================
@pytest.fixture(scope="module")
def fleet():
    return simulate_fleet(config=CFG)


@pytest.fixture(scope="module")
def prepared(fleet):
    return P.prepare(fleet.readings, fleet.appliances, fleet.breakdowns, CFG, now=NOW)


@pytest.fixture(scope="module")
def trained(prepared, fleet):
    feats, obs_end = prepared["features"], prepared["obs_end"]
    cut = temporal_split(feats, CFG)
    train = build_landmarks(feats, fleet.breakdowns, obs_end, CFG, cutoff=cut)
    val = build_landmarks(feats[feats["landmark_at"] >= cut], fleet.breakdowns, obs_end, CFG,
                          stride=1)
    pp = expand_to_bins(train, CFG)
    return {"model": BreakdownSurvivalModel(CFG).fit(pp),
            "baseline": LifeTableBaseline(CFG).fit(pp),
            "train": train, "val": val, "cut": cut, "pp": pp}


def _series(asset="A", n=48 * 10, start="2026-08-01T00:00:00Z", step_min=30, base=5.0,
            seed=0, **extra):
    rng = np.random.default_rng(seed)
    t = pd.date_range(start, periods=n, freq=f"{step_min}min", tz="UTC")
    temps = base + 0.6 * np.sin(np.arange(n) / 3.0) + rng.normal(0, 0.1, n)
    return pd.DataFrame({"asset_id": asset, "measured_at": t, "temp_c": temps,
                         "probe_origin": "field", **extra})


# ===========================================================================
# 1. Preprocessing: every raw-data problem is caught, and nothing is silent
# ===========================================================================
@pytest.mark.parametrize("row, reason", [
    ({"measured_at": "not a time", "temp_c": 5.0}, "unparseable_time"),
    ({"measured_at": "2030-01-01T00:00:00Z", "temp_c": 5.0}, "future_dated"),
    ({"measured_at": "1970-01-02T00:00:00Z", "temp_c": 5.0}, "clock_reset"),
    ({"measured_at": "2026-10-01T00:00:00Z", "temp_c": None}, "missing_temperature"),
    ({"measured_at": "2026-10-01T00:00:00Z", "temp_c": "n/a"}, "missing_temperature"),
    ({"measured_at": "2026-10-01T00:00:00Z", "temp_c": 85.0}, "out_of_range"),
    ({"measured_at": "2026-10-01T00:00:00Z", "temp_c": -127.0}, "out_of_range"),
    ({"asset_id": "  ", "measured_at": "2026-10-01T00:00:00Z", "temp_c": 5.0},
     "missing_asset_id"),
])
def test_bad_readings_are_quarantined_with_their_reason(row, reason):
    r = clean_readings([{"asset_id": "A", **row}], CFG, now=NOW)
    assert r.report["quarantined"] == {reason: 1}
    assert r.grid.empty and r.report["kept"] == 0


def test_repairs_are_applied_and_counted():
    rows = [
        {"asset_id": "A", "measured_at": "2026-10-01T10:00:00+02:00", "temp_c": "4,5"},
        {"asset_id": "A", "measured_at": "2026-10-01T10:00:00+02:00", "temp_c": "4,5"},
        {"asset_id": "A", "measured_at": 1759312800 + 1800, "temp_c": 278.15},       # epoch s, K
        {"asset_id": "A", "measured_at": (1759312800 + 3600) * 1000, "temp_c": 6.0},  # epoch ms
        {"asset_id": "A", "measured_at": "2026-10-01T10:00:00+02:00", "temp_c": 5.5,
         "humidity_pct": 140},
    ]
    r = clean_readings(rows, CFG, now=NOW)
    assert r.report["repaired"]["kelvin_converted"] == 1
    assert r.report["repaired"]["exact_duplicates_dropped"] == 1
    assert r.report["repaired"]["conflicting_duplicates_merged"] == 2
    assert r.report["blanked"]["impossible_humidity"] == 1
    first = r.grid[r.grid["slot"] == pd.Timestamp("2026-10-01T08:00:00Z")]  # 10:00 SAST
    assert first["temp_c"].iloc[0] == pytest.approx(5.0)     # median of 4.5 and 5.5


def test_a_timestamp_without_an_offset_is_read_as_south_african_time():
    r = clean_readings([{"asset_id": "A", "measured_at": "2026-10-01 10:00:00",
                         "temp_c": 5.0}], CFG, now=NOW)
    assert r.grid["slot"].iloc[0] == pd.Timestamp("2026-10-01T08:00:00Z")


def test_a_single_spike_is_removed_but_a_real_excursion_is_kept():
    df = _series(n=48)
    spike = df.copy()
    spike.loc[20, "temp_c"] = 15.0
    r = clean_readings(spike, CFG, now=NOW)
    assert r.report["blanked"].get("spikes") == 1 and r.grid["temp_c"].max() < 7.0
    excursion = df.copy()
    excursion.loc[20:25, "temp_c"] = 15.0
    r = clean_readings(excursion, CFG, now=NOW)
    assert "spikes" not in r.report["blanked"] and r.grid["temp_c"].max() == 15.0


def test_a_stuck_probe_is_blanked_and_a_short_repeat_is_not():
    df = _series(n=48 * 2)
    stuck = df.copy()
    stuck.loc[10:30, "temp_c"] = 4.25         # 10 hours of one value
    r = clean_readings(stuck, CFG, now=NOW)
    assert r.report["blanked"]["stuck_sensor"] == 21
    short = df.copy()
    short.loc[10:13, "temp_c"] = 4.25         # 2 hours
    assert "stuck_sensor" not in clean_readings(short, CFG, now=NOW).report["blanked"]


def test_possible_fahrenheit_is_flagged_never_converted():
    df = _series(base=41.0)
    r = clean_readings(df, CFG, now=NOW)
    assert r.report["flags"]["possible_fahrenheit"] == ["A"]
    assert r.grid["temp_c"].mean() > 39.0


def test_out_of_order_and_irregular_readings_land_on_the_grid():
    df = _series(n=200, step_min=7).sample(frac=1.0, random_state=1)
    r = clean_readings(df, CFG, now=NOW)
    slots = r.grid["slot"]
    assert slots.is_monotonic_increasing
    assert (slots.dt.minute % CFG.grid_minutes == 0).all() and (slots.dt.second == 0).all()


def test_property_cleaning_never_raises_and_its_output_is_always_valid():
    """2,000 generated batches of hostile input."""
    rng = np.random.default_rng(42)
    junk_t = ["", "garbage", None, "2026-13-45", 0, -5, 1e20, "2026-10-01T00:00:00Z",
              "2026-10-01 07:30", 1759312800, 1759312800000, "1999-01-01T00:00:00Z"]
    junk_v = [None, "", "x", "5,5", "nan", np.inf, -np.inf, 85.0, -127.0, 278.0, 4.2, 1e9]
    for case in range(2000):
        n = int(rng.integers(0, 40))
        rows = [{"asset_id": rng.choice(["A", "B", " ", None]),
                 "measured_at": junk_t[int(rng.integers(len(junk_t)))]
                 if rng.random() < 0.5 else 1759312800 + int(rng.integers(0, 86400 * 3)),
                 "temp_c": junk_v[int(rng.integers(len(junk_v)))]
                 if rng.random() < 0.5 else float(rng.normal(5, 3)),
                 "humidity_pct": float(rng.normal(50, 60))} for _ in range(n)]
        r = clean_readings(rows, CFG, now=NOW)
        g = r.grid
        assert r.report["received"] == n
        assert r.report["kept"] + r.report["quarantined_total"] <= n, case
        if len(g):
            assert g["temp_c"].between(CFG.min_valid_c, CFG.max_valid_c).all(), case
            assert not g.duplicated(["asset_id", "slot"]).any(), case
            h = g["humidity_pct"].dropna()
            assert h.between(0, 100).all(), case
            assert (g["slot"] <= NOW + pd.Timedelta(minutes=CFG.max_future_skew_minutes)).all()


# ===========================================================================
# 2. Features: no leakage, downtime excluded, sampling rate does not matter
# ===========================================================================
def test_property_features_never_see_the_future(fleet):
    """A day's features are identical whether or not later data exists (300 cuts)."""
    one = fleet.readings[fleet.readings["asset_id"].isin(["SIM-000", "SIM-001"])]
    apps = fleet.appliances
    full_grid = clean_readings(one, CFG, now=NOW).grid
    full = build_features(full_grid, apps, fleet.breakdowns, CFG, now=NOW)
    rng = np.random.default_rng(3)
    days = sorted(full["day"].unique())
    for _ in range(300):
        cut_day = days[int(rng.integers(40, len(days) - 1))]
        end = (pd.Timestamp(cut_day) + pd.Timedelta(days=1)).tz_localize(
            CFG.naive_timezone).tz_convert("UTC")
        part = build_features(full_grid[full_grid["slot"] < end], apps,
                              fleet.breakdowns[fleet.breakdowns["occurred_at"] < end], CFG,
                              now=NOW)
        a = full[full["day"] == cut_day].set_index("asset_id")[FEATURES].sort_index()
        b = part[part["day"] == cut_day].set_index("asset_id")[FEATURES].sort_index()
        pd.testing.assert_frame_equal(a, b, check_exact=False, rtol=1e-9, atol=1e-9)


def test_readings_while_broken_are_excluded_and_windows_restart_after_repair():
    df = _series(n=48 * 30)
    occurred = pd.Timestamp("2026-08-15T00:00:00Z")
    restored = pd.Timestamp("2026-08-18T00:00:00Z")
    broken = (df["measured_at"] >= occurred) & (df["measured_at"] < restored)
    df.loc[broken, "temp_c"] = 25.0                   # the failure itself
    bd = pd.DataFrame([{"asset_id": "A", "occurred_at": occurred, "restored_at": restored}])
    grid = clean_readings(df, CFG, now=NOW).grid
    f = build_features(grid, [{"asset_id": "A"}], bd, CFG, now=NOW)
    assert f["temp_mean_30d"].max() < 7.0             # the 25 degC trace never reaches a feature
    after = f[f["landmark_at"] > restored]
    assert (after["spell"] == 1).all() and (after["prior_breakdowns"] == 1).all()
    assert len(after) and after["days_in_spell"].min() == 1   # the window restarted
    assert after["days_since_repair"].min() < 1.0


def test_a_5_minute_probe_and_a_30_minute_logger_give_the_same_features():
    fine = _series(n=12 * 24 * 14, step_min=5)
    coarse = fine.iloc[::6]
    f1 = build_features(clean_readings(fine, CFG, now=NOW).grid, [{"asset_id": "A"}], None,
                        CFG, now=NOW).iloc[-1]
    f2 = build_features(clean_readings(coarse, CFG, now=NOW).grid, [{"asset_id": "A"}], None,
                        CFG, now=NOW).iloc[-1]
    for name in ("temp_mean_7d", "temp_std_7d", "frac_above_7d", "coverage_7d"):
        assert f1[name] == pytest.approx(f2[name], abs=0.15), name


# ===========================================================================
# 3. The survival target: censoring and the cut-off are respected
# ===========================================================================
def test_landmarks_carry_time_to_the_next_breakdown_or_are_censored():
    df = _series(n=48 * 40)
    occurred = pd.Timestamp("2026-08-30T00:00:00Z")
    bd = pd.DataFrame([{"asset_id": "A", "occurred_at": occurred,
                        "restored_at": occurred + pd.Timedelta(days=2)}])
    grid = clean_readings(df, CFG, now=NOW).grid
    f = build_features(grid, [{"asset_id": "A"}], bd, CFG, now=NOW)
    lm = build_landmarks(f, bd, observation_end(grid, CFG), CFG, stride=1)
    before = lm[lm["landmark_at"] < occurred]
    assert before["event"].all()
    expect = (occurred - before["landmark_at"]).dt.total_seconds() / 86400
    assert np.allclose(before["time_days"], expect)
    after = lm[lm["landmark_at"] > occurred]
    assert not after["event"].any()                  # censored at the end of the data


def test_property_a_cutoff_hides_every_later_outcome(prepared, fleet):
    rng = np.random.default_rng(5)
    feats, obs_end = prepared["features"], prepared["obs_end"]
    times = feats["landmark_at"].sort_values().to_numpy()
    for _ in range(25):
        cut = pd.Timestamp(times[int(rng.integers(len(times) // 4, len(times) - 1))])
        lm = build_landmarks(feats, fleet.breakdowns, obs_end, CFG, cutoff=cut)
        reach = lm["landmark_at"] + pd.to_timedelta(lm["time_days"], unit="D")
        assert (reach <= cut + pd.Timedelta(seconds=1)).all()


def test_property_bin_rows_follow_the_risk_set():
    """1,500 generated landmarks: each is at risk only until its time, one event at most."""
    rng = np.random.default_rng(11)
    n = 1500
    lm = pd.DataFrame({"time_days": rng.uniform(0.01, 150, n),
                       "event": rng.integers(0, 2, n), "asset_id": "A", "lm": np.arange(n)})
    pp = expand_to_bins(lm, CFG)
    per = pp.groupby("lm")
    assert (per["y"].sum() <= 1).all()
    for lm_id, rows in per:
        t = lm.loc[lm_id, "time_days"]
        assert (rows["bin_start"] < t).all()
        if lm.loc[lm_id, "event"] and t <= CFG.max_horizon_days:
            assert rows["y"].sum() == 1
            assert rows.loc[rows["y"] == 1, "bin_start"].iloc[0] < t <= (
                rows.loc[rows["y"] == 1, "bin_start"] + rows.loc[rows["y"] == 1, "bin_width"]
            ).iloc[0]
        else:
            assert rows["y"].sum() == 0


# ===========================================================================
# 4. The model: valid curves, and it learns the signal
# ===========================================================================
def test_property_curves_are_valid_for_any_input(trained):
    """3,000 generated feature rows with missing values everywhere."""
    model = trained["model"]
    rng = np.random.default_rng(13)
    n = 3000
    X = pd.DataFrame({f: rng.normal(0, 10, n) for f in FEATURES})
    X["kind_code"] = rng.integers(0, 3, n).astype(float)
    X = X.mask(rng.random(X.shape) < 0.2)
    S = model.survival(X)
    assert np.all((S >= 0) & (S <= 1))
    assert np.all(np.diff(S, axis=1) <= 1e-12)
    p = model.predict_frame(X)
    assert (p["p_7d"] <= p["p_30d"] + 1e-12).all() and (p["p_30d"] <= p["p_90d"] + 1e-12).all()
    assert (p["rmst_days"] >= 0).all() and (p["rmst_days"] <= CFG.max_horizon_days + 1e-9).all()
    med = p["median_days"].dropna()
    assert ((med > 0) & (med <= CFG.max_horizon_days)).all()
    assert (p.loc[p["median_days"].isna(), "p_90d"] < 0.5 + 1e-9).all()


def test_the_model_beats_the_life_table_on_later_data(trained):
    edges, hz = CFG.bin_edges_days, CFG.horizons_days
    m = evaluate(trained["val"], trained["model"].survival(trained["val"]), edges, hz)
    b = evaluate(trained["val"], trained["baseline"].survival(trained["val"]), edges, hz)
    assert b["c_index"] == pytest.approx(0.5)
    assert m["c_index"] > 0.7
    assert m["integrated_brier"] < b["integrated_brier"]
    assert m["breakdowns"] >= CFG.min_validation_events
    assert m["calibration"]["ece"] < 0.15


def test_validation_is_strictly_later_than_training(trained):
    assert trained["train"]["landmark_at"].max() < trained["cut"]
    assert trained["val"]["landmark_at"].min() >= trained["cut"]


# ===========================================================================
# 5. Metrics against hand-computed values
# ===========================================================================
def test_kaplan_meier_matches_a_hand_calculation():
    t, s = kaplan_meier([1, 2, 2, 3, 4], [1, 1, 0, 1, 0])
    # at 1: 4/5; at 2: one death of 4 at risk -> 0.8*0.75=0.6; at 3: 0.6*(1-1/2)=0.3
    assert list(t) == [1, 2, 3, 4]
    assert s == pytest.approx([0.8, 0.6, 0.3, 0.3])


def test_concordance_extremes():
    t = np.array([1.0, 2, 3, 4, 5])
    e = np.ones(5, bool)
    assert concordance_index(t, e, -t) == 1.0
    assert concordance_index(t, e, t) == 0.0
    assert concordance_index(t, e, np.zeros(5)) == 0.5


def test_brier_is_zero_for_perfect_predictions_and_matches_plain_brier_without_censoring():
    t = np.array([1.0, 2, 3, 10, 12])
    e = np.ones(5, bool)
    s_true = (t > 5).astype(float)
    assert brier_ipcw(t, e, s_true, 5.0) == 0.0
    s = np.array([0.3, 0.2, 0.6, 0.9, 0.7])
    plain = np.mean(((t > 5).astype(float) - s) ** 2)
    assert brier_ipcw(t, e, s, 5.0) == pytest.approx(plain)


def test_auc_and_distinct_breakdowns():
    assert time_dependent_auc([1, 2, 10, 12], [1, 1, 0, 0], [0.9, 0.8, 0.1, 0.2], 5) == 1.0
    lm = pd.DataFrame({"asset_id": ["A", "A", "B"],
                       "landmark_at": pd.to_datetime(["2026-01-01", "2026-01-03", "2026-01-01"],
                                                     utc=True),
                       "time_days": [10.0, 8.0, 4.0], "event": [1, 1, 1]})
    assert distinct_breakdowns(lm) == 2               # A's two landmarks are one breakdown


# ===========================================================================
# 6. Drift
# ===========================================================================
def test_psi_is_near_zero_for_the_same_distribution_and_large_for_a_shift():
    rng = np.random.default_rng(1)
    ref = D.reference_profile(pd.Series(rng.normal(5, 1, 5000)))
    same = D.compare(ref, pd.Series(rng.normal(5, 1, 2000)), CFG)
    moved = D.compare(ref, pd.Series(rng.normal(7, 1, 2000)), CFG)
    assert same["status"] == "stable" and same["psi"] < 0.05
    assert moved["status"] == "significant" and moved["ks_p"] < 1e-6


def test_data_drift_names_the_features_that_moved(prepared):
    feats = prepared["features"]
    ref = {"features": {f: D.reference_profile(feats[f]) for f in FEATURES}}
    current = feats.sample(500, random_state=0).copy()
    assert D.data_drift(ref, current, CFG)["status"] in ("stable", "moderate")
    for f in FEATURES[:8]:
        current[f] = current[f] + 10 * (current[f].std() or 1.0)
    out = D.data_drift(ref, current, CFG)
    assert out["status"] == "significant"
    assert set(FEATURES[:8]) <= set(out["significant_features"])
    assert D.data_drift(ref, current.head(5), CFG)["status"] == "insufficient_data"


def test_performance_drift_waits_for_real_outcomes():
    out = D.performance_drift({"metrics": {"candidate": {"c_index": 0.8}}},
                              pd.DataFrame(columns=["event", "time_days"]), np.array([]), CFG)
    assert out["status"] == "not_assessable"
    assert D.overall({"status": "significant"}, {"status": "stable"},
                     out) == {"retrain": True, "reasons": ["data_drift"]}


# ===========================================================================
# 7. Registry and the promotion gate
# ===========================================================================
def test_registry_stages_one_production_and_rollback(tmp_path, trained):
    reg = ModelRegistry(tmp_path)
    card = {"provenance": {"label": "simulated"}, "metrics": {"candidate": {"c_index": 0.8}}}
    v1 = reg.register(trained["model"], card, {})
    reg.promote(v1)
    v2 = reg.register(trained["model"], card, {})
    reg.promote(v2)
    stages = {v["version"]: v["stage"] for v in reg.versions()}
    assert stages == {v1: "archived", v2: "production"}
    v3 = reg.register(trained["model"], card, {})
    reg.reject(v3, ["beats_life_table_baseline"])
    assert reg.production_version() == v2
    reg.promote(v1, reason="manual: roll back")              # rollback
    assert reg.production_version() == v1
    assert [v["stage"] for v in reg.versions()].count("production") == 1
    assert reg.card(v1)["version"] == v1


def test_a_tampered_model_file_is_refused(tmp_path, trained):
    reg = ModelRegistry(tmp_path)
    v = reg.register(trained["model"], {}, {})
    with open(tmp_path / v / "model.joblib", "ab") as fh:
        fh.write(b"tampered")
    with pytest.raises(RegistryError, match="SHA-256"):
        reg.load(v)
    with pytest.raises(RegistryError):
        reg.promote(v)


def test_the_gate_rejects_a_model_no_better_than_the_baseline():
    base = {"integrated_brier": 0.10, "c_index": 0.5, "breakdowns": 20}
    good = {"integrated_brier": 0.07, "c_index": 0.8, "breakdowns": 20}
    assert P.gate(good, base, None, 50, CFG)["passed"]
    weak = dict(good, integrated_brier=0.099)
    assert P.gate(weak, base, None, 50, CFG)["failed"] == ["beats_life_table_baseline"]
    assert "ranks_better_than_chance" in P.gate(dict(good, c_index=0.55), base, None, 50,
                                                CFG)["failed"]
    assert "enough_training_breakdowns" in P.gate(good, base, None, 3, CFG)["failed"]
    worse = {"comparable": True, "c_index_candidate": 0.70, "c_index_champion": 0.80,
             "ibs_candidate": 0.07, "ibs_champion": 0.07}
    assert P.gate(good, base, worse, 50, CFG)["failed"] == ["not_worse_than_production_ranking"]


def test_training_registers_and_promotes_and_a_retrain_is_compared_with_production(
        tmp_path, prepared, fleet):
    reg = ModelRegistry(tmp_path)
    prov = {"label": "simulated"}
    first = P.train_and_register(prepared, fleet.breakdowns, prov, reg, CFG, now=NOW)
    assert first["status"] == "promoted" and reg.production_version() == first["version"]
    card = reg.card(first["version"])
    for key in ("intended_use", "limitations", "provenance", "metrics", "gate", "data",
                "final_fit", "software", "features"):
        assert key in card
    json.dumps(card)                                          # serialisable as stored
    second = P.train_and_register(prepared, fleet.breakdowns, prov, reg, CFG, now=NOW)
    champion = reg.card(second["version"])["metrics"]["champion"]
    # Same data: the production model has seen every validation landmark, so no
    # unfair head-to-head is run.
    assert champion["comparable"] is False


def test_provenance_rules_decide_the_training_data():
    empty = pd.DataFrame(columns=["asset_id", "measured_at", "temp_c"])
    small = BreakdownConfig(sim_appliances=2, sim_days=10)
    apps = [{"asset_id": "F", "kind": "domestic_refrigerator"}]

    def bds(n):
        return [{"asset_id": "F", "occurred_at": f"2026-0{1 + i // 28}-{1 + i % 28:02d}T00:00:00Z",
                 "source": "field"} for i in range(n)]
    assert P.assemble_training_data(empty, apps, bds(0), small)["provenance"]["label"] == \
        "simulated"
    assert P.assemble_training_data(empty, apps, bds(5), small)["provenance"]["label"] == "mixed"
    assert P.assemble_training_data(empty, apps, bds(30), small)["provenance"]["label"] == \
        "field"
    sim_only = [{"asset_id": "F", "occurred_at": "2026-01-01T00:00:00Z", "source": "simulated"}]
    assert P.count_field_breakdowns(sim_only) == 0


def test_config_from_parameters_rejects_unknown_keys_and_bad_bins():
    assert BreakdownConfig.from_params({"grid_minutes": 15}).grid_minutes == 15
    with pytest.raises(ValueError, match="Unknown"):
        BreakdownConfig.from_params({"learnig_rate": 0.1})
    with pytest.raises(ValueError):
        BreakdownConfig.from_params({"bin_edges_days": [0, 7, 7, 30]})
    with pytest.raises(ValueError):
        BreakdownConfig.from_params({"horizons_days": [45]})


def test_scoring_explains_every_appliance_it_cannot_score(trained, prepared, fleet):
    apps = pd.concat([fleet.appliances, pd.DataFrame([
        {"asset_id": "BOX", "kind": "cooler_box"},
        {"asset_id": "EMPTY", "kind": "domestic_refrigerator"}])], ignore_index=True)
    out = P.score_latest(trained["model"], {}, prepared["features"], apps, CFG, now=NOW)
    by = out.set_index("asset_id")
    assert by.loc["BOX", "status"] == "not_applicable"
    assert by.loc["EMPTY", "status"] == "no_data"
    scored = out[out["status"].isin(["ok", "stale"])]
    assert len(scored) and scored["p_30d"].is_monotonic_decreasing
    assert set(scored["tier"]) <= {"high", "elevated", "low"}
    assert not any(math.isnan(v) for v in scored["p_30d"])


# ===========================================================================
# 8. Explanations
# ===========================================================================
def _reference(prepared):
    return P.build_reference(prepared["features"][~prepared["features"]["down"]],
                             np.zeros(50), CFG)


def test_property_explanations_add_up_exactly(trained, prepared):
    """Completeness on 200 real appliance-days: contributions sum to the whole difference."""
    from coldproof_sa.lib.breakdown.explain import explain_prediction

    ref = _reference(prepared)
    rows = trained["val"].sample(200, random_state=4)
    for _, row in rows.iterrows():
        ex = explain_prediction(trained["model"], row.to_dict(), ref, CFG,
                                asset_id=row["asset_id"], version="v1")
        assert ex["sum_of_contributions"] == pytest.approx(ex["difference"], abs=1e-9)
        p30 = trained["model"].predict_frame(pd.DataFrame([row]))["p_30d"].iloc[0]
        assert ex["risk"] == pytest.approx(p30, abs=1e-9)
        assert len(ex["all"]) == len(FEATURES)
        assert all(d["text"] and d["label"] for d in ex["all"])


def test_explanations_are_reproducible_and_a_feature_at_its_typical_value_gets_nothing(
        trained, prepared):
    from coldproof_sa.lib.breakdown.explain import baseline_from_reference, explain_prediction

    ref = _reference(prepared)
    row = trained["val"].iloc[10].to_dict()
    a = explain_prediction(trained["model"], row, ref, CFG, asset_id="A", version="v1")
    b = explain_prediction(trained["model"], row, ref, CFG, asset_id="A", version="v1")
    assert a == b                                            # an audit can reproduce it
    typical = baseline_from_reference(ref)
    row2 = dict(row, temp_mean_7d=typical["temp_mean_7d"])
    c = explain_prediction(trained["model"], row2, ref, CFG, asset_id="A", version="v1")
    got = next(d for d in c["all"] if d["feature"] == "temp_mean_7d")
    assert got["contribution"] == 0.0                       # null player


def test_global_importance_is_in_the_card_and_scores_carry_their_reasons(
        tmp_path, prepared, fleet):
    reg = ModelRegistry(tmp_path)
    P.train_and_register(prepared, fleet.breakdowns, {"label": "simulated"}, reg, CFG, now=NOW)
    model, card, ref = reg.production()
    ex = card["explainability"]
    assert ex["inputs_personal_information"] is False
    assert len(ex["global_importance"]) == len(FEATURES)
    assert ex["global_importance"][0]["importance"] >= ex["global_importance"][-1]["importance"]
    out = P.score_latest(model, card, prepared["features"], fleet.appliances, CFG, now=NOW,
                         reference=ref)
    scored = out[out["status"].isin(["ok", "stale"])]
    assert scored["why"].str.startswith("The model puts this appliance").all()
    assert all(isinstance(f, list) for f in scored["top_factors"])
