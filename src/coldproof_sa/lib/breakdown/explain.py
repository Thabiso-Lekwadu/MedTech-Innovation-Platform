"""Explanations: why the model gave this appliance this risk, and what drives it overall.

Two kinds, both computed from the model itself rather than described after
the fact:

## Local: why this appliance, now

**Baseline Shapley values** (Sundararajan and Najmi, 2020, "The many Shapley
values for model explanation"). The prediction for one appliance is compared
with the prediction for a *typical* appliance: the median of every feature in
the data the model was trained on. The difference is shared out among the
features by the Shapley value, the only attribution that is

* **complete:** the contributions add up exactly to
  ``risk(this appliance) - risk(typical appliance)``, so nothing is hidden in
  a remainder;
* **symmetric:** two features that affect the prediction identically get the
  same share;
* **null-respecting:** a feature that changes nothing gets nothing.

It is computed by permutation sampling: features are switched from the typical
value to this appliance's value in random orders, and each feature is credited
with the change in 30-day risk at the moment it is switched. Every single
permutation already adds up exactly (completeness holds per permutation); more
permutations only make the split between features more stable. The orders are
seeded from the appliance id, so the same appliance and model always give the
same explanation, which an audit can reproduce.

## Global: what the model relies on

**Permutation importance** (Breiman, 2001; Fisher, Rudin and Dominici, 2019),
measured at training time on the held-out validation data: how much the
model's ranking (30-day concordance) drops when one feature's values are
shuffled between appliances. A feature the model does not use costs nothing
when shuffled. It is written into the model card.

Both are stated in plain words with units, next to where the appliance's
value sits among the appliances the model learned from, because an
explanation a facility manager cannot read is not an explanation.
"""
from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

from .config import DEFAULT_CONFIG, BreakdownConfig
from .evaluation import concordance_index
from .features import FEATURES

METHOD_LOCAL = "baseline_shapley_permutation"
METHOD_GLOBAL = "permutation_importance_c_index_30d"

#: feature -> (plain label, unit, what a higher value means for a fridge, scale)
#: `scale` turns the stored value into the unit shown (fractions become %).
FEATURE_INFO: dict[str, tuple[str, str, str, float]] = {
    "temp_mean_1d": ("Average temperature today", "°C", "warmer", 1.0),
    "temp_mean_7d": ("Average temperature, last 7 days", "°C", "warmer", 1.0),
    "temp_mean_30d": ("Average temperature, last 30 days", "°C", "warmer", 1.0),
    "temp_std_7d": ("Temperature variability, last 7 days", "°C", "less steady", 1.0),
    "temp_std_30d": ("Temperature variability, last 30 days", "°C", "less steady", 1.0),
    "temp_p95_7d": ("Warmest typical reading, last 7 days", "°C", "warmer peaks", 1.0),
    "temp_p05_7d": ("Coldest typical reading, last 7 days", "°C", "warmer troughs", 1.0),
    "temp_max_7d": ("Highest reading, last 7 days", "°C", "hotter peak", 1.0),
    "temp_min_7d": ("Lowest reading, last 7 days", "°C", "warmer minimum", 1.0),
    "setpoint_dev_7d": ("Holding above (+) or below (−) its setpoint", "°C",
                        "further above setpoint", 1.0),
    "mean_shift_7_30": ("Last week compared with the last month", "°C",
                        "warming recently", 1.0),
    "frac_above_7d": ("Time above its upper limit, last 7 days", "%", "more time too warm", 100.0),
    "frac_above_30d": ("Time above its upper limit, last 30 days", "%", "more time too warm",
                       100.0),
    "frac_below_7d": ("Time below its lower limit, last 7 days", "%", "more time too cold", 100.0),
    "frac_below_30d": ("Time below its lower limit, last 30 days", "%", "more time too cold",
                       100.0),
    "excursions_7d": ("Times it left its range, last 7 days", "", "more often", 1.0),
    "excursions_30d": ("Times it left its range, last 30 days", "", "more often", 1.0),
    "longest_excursion_h_30d": ("Longest time out of range, last 30 days", "h", "longer", 1.0),
    "cycling_7d": ("Compressor cycling (average step between readings)", "°C", "bigger swings",
                   1.0),
    "cycling_ratio": ("Compressor cycling now vs. its 30-day normal", "×", "changing", 1.0),
    "daily_range_7d": ("Daily temperature range, last 7 days", "°C", "wider", 1.0),
    "trend_mean_14d": ("Temperature trend, last 14 days", "°C/day", "rising", 1.0),
    "trend_std_30d": ("Variability trend, last 30 days", "°C/day", "growing", 1.0),
    "coverage_7d": ("Readings received, last 7 days", "%", "more complete data", 100.0),
    "humidity_mean_7d": ("Average humidity, last 7 days", "%", "more humid", 1.0),
    "kind_code": ("Kind of appliance", "", "", 1.0),
    "days_since_repair": ("Days since installed or last repaired", "days", "older", 1.0),
    "prior_breakdowns": ("Breakdowns recorded before", "", "more", 1.0),
}
KIND_NAMES = {0: "ice-lined refrigerator", 1: "domestic refrigerator",
              2: "blood bank refrigerator", 3: "freezer", 4: "solar direct-drive refrigerator"}


def baseline_from_reference(reference: dict) -> dict[str, float]:
    """The typical appliance: each feature's median in the training data."""
    out = {}
    for f in FEATURES:
        sample = ((reference.get("features") or {}).get(f) or {}).get("sample") or []
        out[f] = float(np.median(sample)) if len(sample) else float("nan")
    return out


def _p30(model, X: pd.DataFrame, cfg: BreakdownConfig) -> np.ndarray:
    j = list(cfg.bin_edges_days).index(30)
    return 1.0 - model.survival(X)[:, j]


def _seed(asset_id: str, version: str | None) -> int:
    return int(hashlib.sha256(f"{asset_id}|{version}".encode()).hexdigest()[:8], 16)


def shapley_contributions(model, row: dict, baseline: dict, cfg: BreakdownConfig = DEFAULT_CONFIG,
                          permutations: int = 48, seed: int = 0) -> dict:
    """Baseline Shapley values of the 30-day risk for one appliance.

    Returns {"base": risk of the typical appliance, "prediction": this
    appliance's risk, "contributions": {feature: share}}; the shares add up
    to prediction - base exactly (to floating-point precision).
    """
    x = np.array([row.get(f, np.nan) for f in FEATURES], dtype=float)
    b = np.array([baseline.get(f, np.nan) for f in FEATURES], dtype=float)
    # A feature missing in this appliance stays missing: the model treats
    # missing as information, and the explanation must describe the same
    # input the prediction was made from.
    n = len(FEATURES)
    rng = np.random.default_rng(seed)
    orders = [rng.permutation(n) for _ in range(permutations)]
    rows = np.empty((permutations * (n + 1), n))
    k = 0
    for order in orders:
        cur = b.copy()
        rows[k] = cur
        k += 1
        for j in order:
            cur[j] = x[j]
            rows[k] = cur
            k += 1
    p = _p30(model, pd.DataFrame(rows, columns=FEATURES), cfg)
    phi = np.zeros(n)
    for i, order in enumerate(orders):
        seg = p[i * (n + 1):(i + 1) * (n + 1)]
        phi[order] += np.diff(seg)
    phi /= permutations
    base, pred = float(p[0]), float(p[n])
    return {"base": base, "prediction": pred,
            "contributions": {f: float(v) for f, v in zip(FEATURES, phi, strict=True)}}


def _percentile(reference: dict, feature: str, value: float) -> float | None:
    sample = ((reference.get("features") or {}).get(feature) or {}).get("sample") or []
    if not len(sample) or value is None or not np.isfinite(value):
        return None
    return float(100.0 * np.mean(np.asarray(sample, dtype=float) <= value))


def _fmt(feature: str, value) -> str:
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        return "not available"
    label, unit, _, scale = FEATURE_INFO.get(feature, (feature, "", "", 1.0))
    if feature == "kind_code":
        return KIND_NAMES.get(int(value), "appliance")
    v = float(value) * scale
    digits = 0 if unit in ("", "days", "%") and abs(v) >= 10 else (2 if unit == "°C/day" else 1)
    text = f"{v:.{digits}f}"
    return f"{text} {unit}".strip() if unit not in ("%", "×") else f"{text}{unit}"


def explain_prediction(model, row: dict, reference: dict, cfg: BreakdownConfig = DEFAULT_CONFIG,
                       asset_id: str = "", version: str | None = None, top: int = 5) -> dict:
    """A complete, readable explanation of one appliance's 30-day risk."""
    baseline = baseline_from_reference(reference)
    sh = shapley_contributions(model, row, baseline, cfg, seed=_seed(asset_id, version))
    items = []
    for f, c in sh["contributions"].items():
        label, unit, higher, _ = FEATURE_INFO.get(f, (f, "", "", 1.0))
        value = row.get(f)
        value = None if value is None or (isinstance(value, float) and not np.isfinite(value)) \
            else float(value)
        pct = _percentile(reference, f, value) if f != "kind_code" else None
        items.append({
            "feature": f, "label": label, "value": value, "value_text": _fmt(f, value),
            "typical_text": _fmt(f, baseline.get(f)), "percentile": pct,
            "contribution": c, "direction": "raises" if c > 0 else "lowers",
        })
    items.sort(key=lambda d: abs(d["contribution"]), reverse=True)
    for d in items:
        where = ""
        d["where_text"] = ""
        if d["percentile"] is not None:
            p = d["percentile"]
            d["where_text"] = (f"higher than {p:.0f}% of appliances" if p >= 50
                               else f"lower than {100 - p:.0f}% of appliances")
            where = f", {d['where_text']} the model learned from"
        d["text"] = (f"{d['label']}: {d['value_text']} (typical {d['typical_text']}{where}). "
                     f"This {d['direction']} the 30-day risk by "
                     f"{abs(d['contribution']) * 100:.1f} percentage points.")
    total = sum(d["contribution"] for d in items)
    raising = [d for d in items if d["contribution"] > 0.0005][:top]
    lowering = [d for d in items if d["contribution"] < -0.0005][:top]
    summary = _summary(sh["prediction"], sh["base"], raising, lowering)
    return {
        "method": METHOD_LOCAL,
        "method_text": ("Each figure is compared with a typical appliance from the training data. "
                        "The percentage points show how much each one moved this appliance's "
                        "30-day risk away from the typical appliance's; together they add up to "
                        "the whole difference."),
        "horizon_days": 30, "typical_risk": sh["base"], "risk": sh["prediction"],
        "difference": sh["prediction"] - sh["base"], "sum_of_contributions": total,
        "summary": summary, "raising": raising, "lowering": lowering, "all": items,
    }


def _summary(risk: float, base: float, raising: list, lowering: list) -> str:
    head = (f"The model puts this appliance's chance of a breakdown in the next 30 days at "
            f"{risk * 100:.1f}%, against {base * 100:.1f}% for a typical appliance.")
    if risk >= base and raising:
        names = ", ".join(d["label"].lower() for d in raising[:3])
        return head + f" The main reasons it is higher: {names}."
    if risk < base and lowering:
        names = ", ".join(d["label"].lower() for d in lowering[:3])
        return head + f" The main reasons it is lower: {names}."
    return head


def global_importance(model, landmarks: pd.DataFrame, cfg: BreakdownConfig = DEFAULT_CONFIG,
                      repeats: int = 2, max_rows: int = 1500, seed: int = 0) -> list[dict]:
    """Permutation importance on validation landmarks: drop in 30-day concordance."""
    if landmarks.empty:
        return []
    rng = np.random.default_rng(seed)
    lm = landmarks if len(landmarks) <= max_rows else landmarks.sample(max_rows, random_state=seed)
    time = np.minimum(lm["time_days"].to_numpy(float), 30.0)
    event = lm["event"].astype(bool).to_numpy() & (lm["time_days"].to_numpy(float) <= 30.0)
    if not event.any():
        return []
    X = lm[FEATURES].reset_index(drop=True)
    base_c = concordance_index(time, event, _p30(model, X, cfg), horizon=30.0)
    out = []
    for f in FEATURES:
        drops = []
        for _ in range(repeats):
            Xp = X.copy()
            Xp[f] = rng.permutation(Xp[f].to_numpy())
            drops.append(base_c - concordance_index(time, event, _p30(model, Xp, cfg),
                                                    horizon=30.0))
        label = FEATURE_INFO.get(f, (f,))[0]
        out.append({"feature": f, "label": label, "importance": float(np.mean(drops)),
                    "spread": float(np.std(drops))})
    out.sort(key=lambda d: d["importance"], reverse=True)
    return out


__all__ = ["FEATURE_INFO", "METHOD_GLOBAL", "METHOD_LOCAL", "baseline_from_reference",
           "explain_prediction", "global_importance", "shapley_contributions"]
