"""The breakdown model's pipeline steps, shared by Kedro and the service.

    assemble ─► clean ─► features ─► split ─► train ─► validate ─► gate ─► register
                                                                     │
                       score ◄── production model ◄── promote ◄──────┘
                         │
                         └─► drift (data, predictions, performance) ─► retrain?

Every step is a plain function. `pipelines/breakdown_model` wires them as a
Kedro pipeline for reproducible batch runs and `kedro viz`; `service.py` calls
the same functions from the API process when new data arrives. There is one
implementation, so a model trained by either path is the same model.

Validation is temporal: the model is fitted on landmarks before a cut-off
(with every follow-up censored at the cut-off, so no outcome after it leaks
in) and judged on landmarks after it. A candidate is promoted only if it
passes the gate in `gate()`. The model that is registered is then refitted on
all the data with the same settings, the usual practice once a configuration
has been validated, so the newest data is not left out of production; the
card records both the validation result and what the final fit used.
"""
from __future__ import annotations

import logging
import platform
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import drift as drift_mod
from . import explain as explain_mod
from .config import DEFAULT_CONFIG, BreakdownConfig
from .dataset import build_landmarks, expand_to_bins, observation_end, temporal_split
from .evaluation import distinct_breakdowns, evaluate
from .features import (
    FEATURES,
    build_features,
    eligible,
    normalise_appliances,
    normalise_breakdowns,
)
from .model import BreakdownSurvivalModel, LifeTableBaseline
from .preprocess import clean_readings
from .registry import ModelRegistry
from .simulate import SIM_SOURCE, simulate_fleet

logger = logging.getLogger("coldproof_sa.breakdown")

MODEL_FAMILY = "coldproof-breakdown"
INTENDED_USE = (
    "Ranks this installation's powered cold-chain appliances by probability of a "
    "breakdown in the next 7, 30 and 90 days, with an estimated time to breakdown, "
    "to plan maintenance and replacement. It does not decide whether stock is "
    "usable: that is the deterministic potency model's job, and the digital twin's "
    "thermal model is unchanged.")
LIMITATIONS = [
    "Until enough real breakdowns are recorded, the model is trained on a simulated "
    "run-to-failure fleet; its validation scores then describe the simulation, not "
    "field performance.",
    "It sees only what the temperature (and humidity) probe sees. Failures with no "
    "thermal precursor, such as a sudden electrical fault, are not predictable from "
    "it beyond the base rate.",
    "Passive cooler boxes and cargo boxes are not covered: they have no mechanism to "
    "break down in this sense.",
    "Its labels are the breakdowns recorded in the log. Unrecorded breakdowns teach "
    "it that failing appliances are healthy.",
]


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


# ---------------------------------------------------------------------------
# Assemble
# ---------------------------------------------------------------------------
def count_field_breakdowns(breakdowns) -> int:
    bd = normalise_breakdowns(breakdowns)
    if bd.empty:
        return 0
    source = bd["source"] if "source" in bd.columns else pd.Series("field", index=bd.index)
    return int((source.fillna("field") != SIM_SOURCE).sum())


def assemble_training_data(readings, appliances, breakdowns,
                           cfg: BreakdownConfig = DEFAULT_CONFIG) -> dict:
    """Choose the training data, and say where it came from.

    Readings and breakdowns from this installation are used once at least
    ``min_field_breakdowns`` real breakdowns are recorded (before that, the
    appliances in the store would all look like they never fail). The
    simulated fleet is used until ``field_only_after_breakdowns``.
    """
    n_field = count_field_breakdowns(breakdowns)
    use_field = n_field >= cfg.min_field_breakdowns
    use_sim = n_field < cfg.field_only_after_breakdowns
    parts_r, parts_a, parts_b = [], [], []
    if use_field:
        apps = normalise_appliances(appliances, cfg)
        apps = apps[apps["kind"].map(eligible)]
        r = pd.DataFrame(readings)
        parts_r.append(r[r["asset_id"].isin(apps["asset_id"])])
        parts_a.append(apps)
        bd = normalise_breakdowns(breakdowns)
        parts_b.append(bd[bd["asset_id"].isin(apps["asset_id"])])
    fleet = None
    if use_sim:
        fleet = simulate_fleet(config=cfg)
        parts_r.append(fleet.readings)
        parts_a.append(fleet.appliances)
        parts_b.append(fleet.breakdowns)
    label = "field" if not use_sim else ("mixed" if use_field else "simulated")
    provenance = {
        "label": label,
        "field_breakdowns_recorded": n_field,
        "field_data_used": use_field,
        "simulated_fleet_used": use_sim,
        "simulated_fleet": fleet.summary() if fleet is not None else None,
        "rule": (f"Installation data joins at {cfg.min_field_breakdowns} recorded "
                 f"breakdowns; the simulated fleet is dropped at "
                 f"{cfg.field_only_after_breakdowns}."),
    }
    def stack(parts):
        parts = [p for p in parts if len(p)]
        return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()

    return {"readings": stack(parts_r), "appliances": stack(parts_a),
            "breakdowns": stack(parts_b), "provenance": provenance}


# ---------------------------------------------------------------------------
# Clean and featurise
# ---------------------------------------------------------------------------
def prepare(readings, appliances, breakdowns, cfg: BreakdownConfig = DEFAULT_CONFIG,
            now: pd.Timestamp | None = None) -> dict:
    now = _now() if now is None else now
    cleaned = clean_readings(readings, cfg, now=now)
    feats = build_features(cleaned.grid, appliances, breakdowns, cfg, now=now)
    return {"features": feats, "obs_end": observation_end(cleaned.grid, cfg),
            "quality": cleaned.report}


# ---------------------------------------------------------------------------
# Train, validate, gate
# ---------------------------------------------------------------------------
def gate(candidate: dict, baseline: dict, champion: dict | None, train_breakdowns: int,
         cfg: BreakdownConfig = DEFAULT_CONFIG) -> dict:
    """The promotion gate. Every check is recorded, passed or not."""
    checks = []

    def check(name, ok, detail):
        checks.append({"check": name, "passed": bool(ok), "detail": detail})

    check("enough_training_breakdowns", train_breakdowns >= cfg.min_train_events,
          f"{train_breakdowns} breakdowns >= {cfg.min_train_events}")
    check("enough_validation_breakdowns", candidate["breakdowns"] >= cfg.min_validation_events,
          f"{candidate['breakdowns']} breakdowns >= {cfg.min_validation_events}")
    c = candidate.get("c_index")
    check("ranks_better_than_chance", c is not None and np.isfinite(c) and c >= cfg.min_c_index,
          f"C-index {c} >= {cfg.min_c_index}")
    ib, bb = candidate.get("integrated_brier"), baseline.get("integrated_brier")
    need = bb * (1.0 - cfg.min_brier_improvement) if bb is not None else None
    check("beats_life_table_baseline", ib is not None and need is not None and ib <= need,
          f"IBS {ib} <= {None if need is None else round(need, 5)} "
          f"(baseline {bb} less {cfg.min_brier_improvement:.0%})")
    if champion and champion.get("comparable"):
        cc, cb = champion.get("c_index_candidate"), champion.get("c_index_champion")
        check("not_worse_than_production_ranking",
              cc is not None and cb is not None and cc >= cb - cfg.champion_c_tolerance,
              f"candidate C {cc} vs production {cb} (tolerance {cfg.champion_c_tolerance})")
        ic, ip = champion.get("ibs_candidate"), champion.get("ibs_champion")
        check("not_worse_than_production_calibration",
              ic is not None and ip is not None
              and ic <= ip * (1.0 + cfg.champion_brier_tolerance),
              f"candidate IBS {ic} vs production {ip} "
              f"(tolerance {cfg.champion_brier_tolerance:.0%})")
    return {"passed": all(c["passed"] for c in checks), "checks": checks,
            "failed": [c["check"] for c in checks if not c["passed"]]}


def _compare_with_champion(champion_model, champion_card, candidate_model, val, cfg) -> dict:
    """Head to head on validation landmarks the champion has NOT been trained on."""
    if champion_model is None:
        return {"comparable": False, "reason": "no production model"}
    if list(getattr(champion_model, "features", [])) != list(FEATURES):
        return {"comparable": False, "reason": "production model uses other features"}
    through = pd.Timestamp(champion_card.get("final_fit", {}).get("trained_through"))
    unseen = val[val["landmark_at"] >= through]
    n = distinct_breakdowns(unseen, cfg.max_horizon_days)
    if n < cfg.min_validation_events:
        return {"comparable": False,
                "reason": (f"only {n} breakdowns after the production model's data "
                           f"ended ({through.date()})")}
    edges, hz = cfg.bin_edges_days, cfg.horizons_days
    a = evaluate(unseen, candidate_model.survival(unseen), edges, hz)
    b = evaluate(unseen, champion_model.survival(unseen), edges, hz)
    return {"comparable": True, "landmarks": a["landmarks"], "breakdowns": a["breakdowns"],
            "c_index_candidate": a["c_index"], "c_index_champion": b["c_index"],
            "ibs_candidate": a["integrated_brier"], "ibs_champion": b["integrated_brier"]}


def build_reference(train_features: pd.DataFrame, val_p30: np.ndarray,
                    cfg: BreakdownConfig) -> dict:
    return {"features": {f: drift_mod.reference_profile(train_features[f], cfg.psi_bins)
                         for f in FEATURES},
            "prediction_p_30d": drift_mod.reference_profile(pd.Series(val_p30), cfg.psi_bins)}


def _versions() -> dict:
    import sklearn

    return {"python": platform.python_version(), "scikit_learn": sklearn.__version__,
            "numpy": np.__version__, "pandas": pd.__version__}


def train_and_register(prepared: dict, breakdowns, provenance: dict, registry: ModelRegistry,
                       cfg: BreakdownConfig = DEFAULT_CONFIG, trigger: str = "manual",
                       now: pd.Timestamp | None = None) -> dict:
    """Train a candidate, validate it, gate it, register it, promote it if it passes."""
    now = _now() if now is None else now
    feats, obs_end = prepared["features"], prepared["obs_end"]
    started = datetime.now(timezone.utc).isoformat()
    usable = feats[~feats["down"]] if len(feats) else feats
    if usable.empty:
        return {"status": "skipped", "reason": "no usable data", "trigger": trigger}

    cut = temporal_split(feats, cfg)
    train_lm = build_landmarks(feats, breakdowns, obs_end, cfg, cutoff=cut)
    val_lm = build_landmarks(feats[feats["landmark_at"] >= cut], breakdowns, obs_end, cfg,
                             stride=1)
    train_pp = expand_to_bins(train_lm, cfg)
    train_breakdowns = distinct_breakdowns(train_lm, cfg.max_horizon_days)
    if train_breakdowns < cfg.min_train_events or val_lm.empty or \
            int(train_pp["y"].sum() if len(train_pp) else 0) == 0:
        return {"status": "skipped", "trigger": trigger,
                "reason": (f"{train_breakdowns} breakdowns in the training window "
                           f"(needs {cfg.min_train_events})")}

    candidate = BreakdownSurvivalModel(cfg).fit(train_pp)
    baseline = LifeTableBaseline(cfg).fit(train_pp)
    edges, hz = cfg.bin_edges_days, cfg.horizons_days
    m_cand = evaluate(val_lm, candidate.survival(val_lm), edges, hz)
    m_base = evaluate(val_lm, baseline.survival(val_lm), edges, hz)
    importance = explain_mod.global_importance(candidate, val_lm, cfg)

    prod = registry.production()
    champ_model, champ_card = (prod[0], prod[1]) if prod else (None, None)
    m_champ = _compare_with_champion(champ_model, champ_card, candidate, val_lm, cfg)
    decision = gate(m_cand, m_base, m_champ, train_breakdowns, cfg)

    # Final fit on everything, same settings.
    all_lm = build_landmarks(feats, breakdowns, obs_end, cfg)
    all_pp = expand_to_bins(all_lm, cfg)
    final = BreakdownSurvivalModel(cfg).fit(all_pp)
    val_p30 = 1.0 - candidate.survival(val_lm)[:, list(edges).index(30)] \
        if 30 in edges else np.zeros(len(val_lm))

    quality = prepared.get("quality", {})
    card = {
        "family": MODEL_FAMILY, "algorithm": BreakdownSurvivalModel.name,
        "created_at": started, "trigger": trigger,
        "intended_use": INTENDED_USE, "limitations": LIMITATIONS,
        "provenance": provenance,
        "features": list(FEATURES),
        "config": cfg.as_dict(),
        "data": {
            "appliances": int(feats["asset_id"].nunique()),
            "appliance_days": int(len(feats)),
            "window": {"start": str(feats["landmark_at"].min()),
                       "end": str(feats["landmark_at"].max())},
            "validation_cutoff": str(cut),
            "train": {"landmarks": int(len(train_lm)), "person_period_rows": int(len(train_pp)),
                      "breakdowns": train_breakdowns,
                      "positive_rows": int(train_pp["y"].sum())},
            "validation": {"landmarks": int(len(val_lm)), "breakdowns": m_cand["breakdowns"]},
            "quality": {k: quality.get(k) for k in ("received", "kept", "quarantined",
                                                     "repaired", "blanked", "flags",
                                                     "quality_score")},
        },
        "metrics": {"candidate": m_cand, "baseline": m_base, "champion": m_champ},
        "gate": decision,
        "final_fit": {"landmarks": int(len(all_lm)), "person_period_rows": int(len(all_pp)),
                      "trained_through": str(feats["landmark_at"].max()),
                      "boosting_iterations": final.n_iter_},
        "software": _versions(),
        "explainability": {
            "global_method": explain_mod.METHOD_GLOBAL,
            "global_method_text": (
                "How much the model's ranking of appliances (30-day concordance) gets worse on "
                "held-out data when one input is shuffled between appliances. Higher means the "
                "model relies on it more; near zero means it barely uses it."),
            "global_importance": importance,
            "local_method": explain_mod.METHOD_LOCAL,
            "local_method_text": (
                "Each prediction is split into exact contributions from each input, measured "
                "against a typical appliance from the training data (baseline Shapley values). "
                "The contributions add up to the whole difference in risk."),
            "inputs_personal_information": False,
            "inputs_note": (
                "The model's inputs are appliance temperature and humidity readings, the kind of "
                "appliance, and its breakdown and repair dates. No information about any person "
                "is used: the name in a breakdown's 'reported by' field and its note are kept "
                "with the record but are never an input to the model."),
        },
    }
    reference = build_reference(feats[~feats["down"]], val_p30, cfg)
    version = registry.register(final, card, reference)
    if decision["passed"]:
        promoted = registry.promote(version, reason=f"passed the gate ({trigger})")
        status = "promoted"
    else:
        registry.reject(version, decision["failed"])
        promoted, status = None, "rejected"
    logger.info("[ML] Trained %s (%s): C=%.3f IBS=%.4f vs baseline %.4f -> %s",
                version, provenance.get("label"), m_cand["c_index"],
                m_cand["integrated_brier"], m_base["integrated_brier"], status)
    return {"status": status, "version": version, "trigger": trigger,
            "provenance": provenance.get("label"), "gate": decision,
            "metrics": {"c_index": m_cand["c_index"],
                        "integrated_brier": m_cand["integrated_brier"],
                        "baseline_integrated_brier": m_base["integrated_brier"]},
            "promotion": promoted}


# ---------------------------------------------------------------------------
# Score
# ---------------------------------------------------------------------------
def tier(p30: float, cfg: BreakdownConfig = DEFAULT_CONFIG) -> str:
    if p30 >= cfg.high_risk_30d:
        return "high"
    if p30 >= cfg.elevated_risk_30d:
        return "elevated"
    return "low"


def score_latest(model, card: dict, features: pd.DataFrame, appliances,
                 cfg: BreakdownConfig = DEFAULT_CONFIG,
                 now: pd.Timestamp | None = None, stale_days: float = 2.0,
                 reference: dict | None = None) -> pd.DataFrame:
    """One prediction per eligible appliance, from its latest day of data.

    With `reference` (the production model's training distributions), each
    prediction also carries its explanation: a one-sentence summary and the
    inputs that moved it most (see explain.py).
    """
    now = _now() if now is None else now
    apps = normalise_appliances(appliances, cfg).set_index("asset_id")
    cols = ["asset_id", "kind", "status", "p_7d", "p_30d", "p_90d", "median_days",
            "rmst_days", "tier", "as_of", "days_of_history", "coverage_7d", "note",
            "why", "top_factors"]
    rows = []
    latest = (features.sort_values("landmark_at").groupby("asset_id").tail(1)
              if len(features) else features)
    by_asset = {str(r.asset_id): r for r in latest.itertuples(index=False)}
    for asset_id, meta in apps.iterrows():
        kind = str(meta["kind"])
        base = {"asset_id": str(asset_id), "kind": kind}
        if not eligible(kind):
            rows.append(base | {"status": "not_applicable",
                                "note": "Passive or transport containers have no mechanism to "
                                        "break down; the storage-risk engine covers them."})
            continue
        r = by_asset.get(str(asset_id))
        if r is None:
            rows.append(base | {"status": "no_data", "note": "No usable readings yet."})
            continue
        if bool(r.down):
            rows.append(base | {"status": "under_repair",
                                "note": "A breakdown is recorded and not yet marked restored."})
            continue
        if r.days_in_spell < cfg.min_history_days:
            rows.append(base | {"status": "insufficient_history",
                                "days_of_history": float(r.days_in_spell),
                                "note": f"Needs {cfg.min_history_days} days of readings."})
            continue
        X = pd.DataFrame([r._asdict()])
        pred = model.predict_frame(X).iloc[0]
        age = (now - pd.Timestamp(r.landmark_at)).total_seconds() / 86400.0
        why, factors = None, None
        if reference is not None:
            ex = explain_mod.explain_prediction(model, r._asdict(), reference, cfg,
                                                asset_id=str(asset_id),
                                                version=(card or {}).get("version"))
            why = ex["summary"]
            factors = [{"label": d["label"], "value": d["value_text"],
                        "points": round(d["contribution"] * 100, 2)}
                       for d in ex["all"] if abs(d["contribution"]) >= 0.005][:4]
        rows.append(base | {"why": why, "top_factors": factors,
            "status": "stale" if age > stale_days else "ok",
            "p_7d": float(pred["p_7d"]), "p_30d": float(pred["p_30d"]),
            "p_90d": float(pred["p_90d"]),
            "median_days": None if pd.isna(pred["median_days"]) else float(pred["median_days"]),
            "rmst_days": float(pred["rmst_days"]), "tier": tier(float(pred["p_30d"]), cfg),
            "as_of": str(min(pd.Timestamp(r.landmark_at), now)),
            "days_of_history": float(r.days_in_spell),
            "coverage_7d": float(r.coverage_7d),
            "note": (f"Latest data is {age:.1f} days old." if age > stale_days else None)})
    out = pd.DataFrame(rows, columns=cols)
    return out.sort_values(["p_30d"], ascending=False, na_position="last").reset_index(drop=True)


def survival_curve(model, features_row: pd.DataFrame, cfg: BreakdownConfig = DEFAULT_CONFIG
                   ) -> list[dict]:
    S = model.survival(features_row)[0]
    return [{"day": int(d), "survival": round(float(s), 5),
             "p_breakdown": round(1.0 - float(s), 5)}
            for d, s in zip(cfg.bin_edges_days, S, strict=True)]


# ---------------------------------------------------------------------------
# Drift
# ---------------------------------------------------------------------------
def matured_outcomes(features: pd.DataFrame, breakdowns, obs_end: pd.Series,
                     trained_through: pd.Timestamp, cfg: BreakdownConfig = DEFAULT_CONFIG
                     ) -> pd.DataFrame:
    """Landmarks after training whose 30-day outcome is known."""
    recent = features[features["landmark_at"] > trained_through]
    lm = build_landmarks(recent, breakdowns, obs_end, cfg, stride=1)
    if lm.empty:
        return lm
    return lm[(lm["event"].astype(bool) & (lm["time_days"] <= 30)) | (lm["time_days"] >= 30)]


def check_drift(model, card: dict, reference: dict, features: pd.DataFrame, breakdowns,
                obs_end: pd.Series, cfg: BreakdownConfig = DEFAULT_CONFIG,
                now: pd.Timestamp | None = None, window_days: int = 14) -> dict:
    now = _now() if now is None else now
    usable = features[(~features["down"]) & (features["days_in_spell"] >= cfg.min_history_days)]
    recent = usable[usable["landmark_at"] >= now - pd.Timedelta(days=window_days)]
    d = drift_mod.data_drift(reference, recent, cfg)
    p30 = model.predict_frame(recent)["p_30d"] if len(recent) else pd.Series(dtype=float)
    p = drift_mod.prediction_drift(reference, p30, cfg)
    through = pd.Timestamp(card.get("final_fit", {}).get("trained_through"))
    matured = matured_outcomes(usable, breakdowns, obs_end, through, cfg)
    perf_p30 = (model.predict_frame(matured)["p_30d"].to_numpy() if len(matured)
                else np.array([]))
    perf = drift_mod.performance_drift(card, matured, perf_p30, cfg)
    verdict = drift_mod.overall(d, p, perf)
    return {"checked_at": now.isoformat(), "model_version": card.get("version"),
            "window_days": window_days, "data_drift": d, "prediction_drift": p,
            "performance_drift": perf, **verdict}


__all__ = ["INTENDED_USE", "LIMITATIONS", "MODEL_FAMILY", "assemble_training_data",
           "check_drift", "count_field_breakdowns", "gate", "matured_outcomes", "prepare",
           "score_latest", "survival_curve", "tier", "train_and_register"]
