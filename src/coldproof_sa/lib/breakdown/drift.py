"""Data drift and model drift monitoring.

Three questions, asked every time the fleet is scored:

1. **Has the input data changed?** (data drift). For every feature, the
   current distribution is compared with the one the production model was
   trained on, using the Population Stability Index (PSI) on the training
   quantile bins and the two-sample Kolmogorov-Smirnov test. PSI below 0.10
   is stable, 0.10-0.25 a moderate shift, above 0.25 a significant one (the
   thresholds used in credit-risk model monitoring, where PSI comes from). A
   change in the share of missing values is reported too, because a probe
   that stops sending humidity is a data change the model will feel.
2. **Have the predictions changed?** (prediction drift). The same PSI on the
   distribution of predicted 30-day breakdown probability.
3. **Has the model got worse?** (performance or concept drift). Once
   outcomes after training have matured (a breakdown was recorded, or 30 days
   passed without one), the model's concordance on them is compared with its
   validation concordance. This needs real recorded breakdowns, so until
   there are enough, it reports ``not_assessable`` rather than a number.

Small samples make PSI noisy, so a comparison with fewer than ``min_rows``
current rows reports ``insufficient_data`` rather than a false alarm.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from .config import DEFAULT_CONFIG, BreakdownConfig
from .evaluation import concordance_index, distinct_breakdowns

EPS = 1e-4


def reference_profile(values: pd.Series, bins: int = 10, sample: int = 500,
                      seed: int = 0) -> dict:
    """Quantile bin edges, bin shares, missing share and a sample, for later."""
    v = pd.to_numeric(values, errors="coerce")
    present = v.dropna().to_numpy(dtype=float)
    profile = {"n": int(len(v)), "missing": float(v.isna().mean()) if len(v) else 0.0}
    if len(present) == 0:
        return profile | {"edges": [], "shares": [], "sample": []}
    edges = np.unique(np.quantile(present, np.linspace(0, 1, bins + 1)))
    if len(edges) < 2:
        edges = np.array([present.min() - 0.5, present.max() + 0.5])
    shares = _shares(present, edges)
    rng = np.random.default_rng(seed)
    pick = present if len(present) <= sample else rng.choice(present, sample, replace=False)
    return profile | {"edges": edges.tolist(), "shares": shares.tolist(),
                      "sample": np.round(pick, 5).tolist()}


def _shares(values: np.ndarray, edges: np.ndarray) -> np.ndarray:
    inner = np.asarray(edges, float)[1:-1]
    idx = np.searchsorted(inner, values, side="right")
    counts = np.bincount(idx, minlength=len(edges) - 1).astype(float)
    return counts / max(1.0, counts.sum())


def psi(expected: np.ndarray, actual: np.ndarray) -> float:
    e = np.clip(np.asarray(expected, float), EPS, None)
    a = np.clip(np.asarray(actual, float), EPS, None)
    return float(np.sum((a - e) * np.log(a / e)))


def _status(value: float, cfg: BreakdownConfig) -> str:
    if value >= cfg.psi_significant:
        return "significant"
    if value >= cfg.psi_moderate:
        return "moderate"
    return "stable"


def compare(profile: dict, current: pd.Series, cfg: BreakdownConfig) -> dict:
    v = pd.to_numeric(current, errors="coerce")
    present = v.dropna().to_numpy(dtype=float)
    out = {"missing_reference": round(profile.get("missing", 0.0), 4),
           "missing_current": round(float(v.isna().mean()) if len(v) else 0.0, 4),
           "n_current": int(len(present))}
    if not profile.get("edges") or len(present) == 0:
        return out | {"psi": None, "ks_p": None, "status": "insufficient_data"}
    value = psi(np.asarray(profile["shares"]), _shares(present, np.asarray(profile["edges"])))
    ks = stats.ks_2samp(np.asarray(profile["sample"], float), present)
    status = _status(value, cfg)
    if status == "stable" and abs(out["missing_current"] - out["missing_reference"]) > 0.25:
        status = "moderate"
    return out | {"psi": round(value, 4), "ks_statistic": round(float(ks.statistic), 4),
                  "ks_p": float(ks.pvalue), "status": status}


def data_drift(reference: dict, current: pd.DataFrame, cfg: BreakdownConfig = DEFAULT_CONFIG,
               min_rows: int = 30) -> dict:
    feats = reference.get("features", {})
    if len(current) < min_rows:
        return {"status": "insufficient_data", "rows": int(len(current)),
                "min_rows": min_rows, "features": {}}
    per = {name: compare(prof, current[name], cfg)
           for name, prof in feats.items() if name in current.columns}
    significant = [n for n, r in per.items() if r["status"] == "significant"
                   and (r.get("ks_p") is None or r["ks_p"] < cfg.ks_alpha)]
    moderate = [n for n, r in per.items() if r["status"] in ("moderate", "significant")]
    share = len(significant) / max(1, len(per))
    status = ("significant" if share >= cfg.drift_feature_share
              else "moderate" if moderate else "stable")
    return {"status": status, "rows": int(len(current)),
            "significant_features": significant, "moderate_features": moderate,
            "share_significant": round(share, 4), "features": per}


def prediction_drift(reference: dict, current_p30: pd.Series,
                     cfg: BreakdownConfig = DEFAULT_CONFIG, min_rows: int = 30) -> dict:
    prof = reference.get("prediction_p_30d")
    if not prof or len(current_p30) < min_rows:
        return {"status": "insufficient_data", "rows": int(len(current_p30))}
    r = compare(prof, current_p30, cfg)
    return r | {"mean_reference": round(float(np.mean(prof.get("sample") or [0.0])), 4),
                "mean_current": round(float(pd.to_numeric(current_p30).mean()), 4)}


def performance_drift(card: dict, matured: pd.DataFrame, p30: np.ndarray,
                      cfg: BreakdownConfig = DEFAULT_CONFIG) -> dict:
    """Concordance on outcomes that have happened since training, vs validation."""
    baseline = (card.get("metrics", {}).get("candidate") or {}).get("c_index")
    events = distinct_breakdowns(matured, 30.0) if len(matured) else 0
    if baseline is None or events < cfg.min_validation_events or len(matured) < 30:
        return {"status": "not_assessable", "matured_landmarks": int(len(matured)),
                "breakdowns": events,
                "note": (f"Needs at least {cfg.min_validation_events} breakdowns recorded "
                         "after the model was trained.")}
    c = concordance_index(np.minimum(matured["time_days"], 30.0),
                          matured["event"].astype(bool) & (matured["time_days"] <= 30.0),
                          p30, horizon=30.0)
    drop = baseline - c
    return {"status": "degraded" if drop > cfg.performance_c_drop else "stable",
            "c_index_validation": baseline, "c_index_recent": round(c, 4),
            "drop": round(drop, 4), "matured_landmarks": int(len(matured)), "breakdowns": events}


def overall(data: dict, prediction: dict, performance: dict) -> dict:
    """The verdict that drives retraining."""
    reasons = []
    if data.get("status") == "significant":
        reasons.append("data_drift")
    if prediction.get("status") == "significant":
        reasons.append("prediction_drift")
    if performance.get("status") == "degraded":
        reasons.append("performance_drift")
    return {"retrain": bool(reasons), "reasons": reasons}


__all__ = ["compare", "data_drift", "overall", "performance_drift", "prediction_drift",
           "psi", "reference_profile"]
