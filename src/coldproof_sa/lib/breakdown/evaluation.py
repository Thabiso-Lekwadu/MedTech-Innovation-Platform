"""Validation metrics for survival predictions, censoring-aware.

All metrics take, per landmark, the observed follow-up time ``time`` (days),
whether a breakdown was observed ``event``, and the predicted survival curve
``S`` at the bin edges. Follow-up beyond the last horizon is administratively
censored there.

* **Concordance (Harrell's C), truncated at a horizon.** Of all pairs where
  one appliance broke down before the horizon and before the other's time,
  the share where the model gave the one that broke down the higher risk.
  0.5 is chance, 1.0 is perfect ranking. This answers "does it pick the right
  appliance?".
* **Brier score with inverse probability of censoring weighting (IPCW).**
  The squared error of the predicted probability of surviving to t, with
  censored landmarks re-weighted by the Kaplan-Meier estimate of the
  censoring distribution so that censoring does not bias the score (Graf et
  al., 1999). Lower is better. **Integrated Brier score (IBS)** averages it
  over the bin edges. This answers "are the probabilities right?".
* **Time-dependent AUC at a horizon** (cumulative cases against dynamic
  controls): breakdowns by t against appliances still working at t.
* **Calibration at a horizon:** landmarks grouped into deciles of predicted
  risk, predicted against observed (Kaplan-Meier) risk in each group, with
  the expected calibration error (ECE) as a single number.

Landmarks from the same appliance overlap in time, so they are not
independent. Metrics are still unbiased point estimates, but their sampling
error is larger than the landmark count suggests; the event count is reported
next to every metric for that reason.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def kaplan_meier(time: np.ndarray, event: np.ndarray):
    """Kaplan-Meier survival function as (unique times, S just after each)."""
    time = np.asarray(time, float)
    event = np.asarray(event, bool)
    order = np.argsort(time, kind="mergesort")
    t, e = time[order], event[order]
    uniq, inverse = np.unique(t, return_inverse=True)
    at_risk = len(t) - np.searchsorted(t, uniq, side="left")
    deaths = np.zeros(len(uniq))
    np.add.at(deaths, inverse, e.astype(float))
    with np.errstate(divide="ignore", invalid="ignore"):
        factors = np.where(at_risk > 0, 1.0 - deaths / at_risk, 1.0)
    return uniq, np.cumprod(factors)


def _step_eval(times: np.ndarray, surv: np.ndarray, at: np.ndarray, left: bool) -> np.ndarray:
    """Evaluate a right-continuous step function S; `left` gives S(t-)."""
    side = "left" if left else "right"
    idx = np.searchsorted(times, at, side=side) - 1
    return np.where(idx >= 0, surv[np.clip(idx, 0, None)], 1.0)


def _truncate(time, event, horizon):
    time = np.asarray(time, float)
    event = np.asarray(event, bool)
    over = time > horizon
    return np.where(over, horizon, time), event & ~over


def concordance_index(time, event, risk, horizon: float | None = None) -> float:
    time = np.asarray(time, float)
    event = np.asarray(event, bool)
    risk = np.asarray(risk, float)
    if horizon is not None:
        time, event = _truncate(time, event, horizon)
    num, den = 0.0, 0.0
    for i in np.where(event)[0]:
        comparable = time > time[i]
        if not comparable.any():
            continue
        r = risk[comparable]
        num += np.sum(r < risk[i]) + 0.5 * np.sum(r == risk[i])
        den += comparable.sum()
    return float(num / den) if den else float("nan")


def brier_ipcw(time, event, surv_at_t, t: float) -> float:
    time = np.asarray(time, float)
    event = np.asarray(event, bool)
    surv_at_t = np.asarray(surv_at_t, float)
    ct, cs = kaplan_meier(time, ~event)          # censoring distribution G
    # G(t-): a landmark followed exactly to t was observed through t, so the
    # censoring that happens AT t (the horizon truncation) must not weight it.
    g_t = _step_eval(ct, cs, np.array([t]), left=True)[0]
    g_ti = _step_eval(ct, cs, time, left=True)
    case = (time <= t) & event
    # Still working at t; at the last horizon follow-up is truncated there.
    ctrl = (time > t) | (~event & (time >= t))
    with np.errstate(divide="ignore", invalid="ignore"):
        w_case = np.where(case & (g_ti > 0), 1.0 / g_ti, 0.0)
        w_ctrl = np.where(ctrl & (g_t > 0), 1.0 / g_t, 0.0)
    loss = w_case * surv_at_t ** 2 + w_ctrl * (1.0 - surv_at_t) ** 2
    return float(np.mean(loss)) if len(loss) else float("nan")


def integrated_brier(time, event, S: np.ndarray, edges) -> float:
    edges = np.asarray(edges, float)
    scores = np.array([brier_ipcw(time, event, S[:, j], edges[j])
                       for j in range(1, len(edges))])
    if len(edges) <= 2:
        return float(scores[0])
    x = edges[1:]
    area = float(np.sum((scores[1:] + scores[:-1]) * np.diff(x) / 2.0))
    return area / float(x[-1] - x[0])


def time_dependent_auc(time, event, risk, t: float) -> float:
    time = np.asarray(time, float)
    event = np.asarray(event, bool)
    risk = np.asarray(risk, float)
    cases = risk[(time <= t) & event]
    ctrls = risk[(time > t) | (~event & (time >= t))]
    if not len(cases) or not len(ctrls):
        return float("nan")
    ranks = pd.Series(np.concatenate([cases, ctrls])).rank().to_numpy()
    u = ranks[: len(cases)].sum() - len(cases) * (len(cases) + 1) / 2.0
    return float(u / (len(cases) * len(ctrls)))


def calibration_table(time, event, predicted_risk, t: float, groups: int = 10) -> dict:
    time = np.asarray(time, float)
    event = np.asarray(event, bool)
    p = np.asarray(predicted_risk, float)
    if len(p) < groups:
        groups = max(1, len(p))
    q = pd.qcut(pd.Series(p).rank(method="first"), groups, labels=False)
    rows, ece = [], 0.0
    for g in range(groups):
        m = (q == g).to_numpy()
        if not m.any():
            continue
        kt, ks = kaplan_meier(time[m], event[m])
        observed = 1.0 - _step_eval(kt, ks, np.array([t]), left=False)[0]
        predicted = float(p[m].mean())
        rows.append({"group": g + 1, "n": int(m.sum()), "predicted": round(predicted, 4),
                     "observed": round(float(observed), 4)})
        ece += m.mean() * abs(predicted - observed)
    return {"horizon_days": t, "groups": rows, "ece": round(float(ece), 4)}


def distinct_breakdowns(landmarks: pd.DataFrame, horizon: float | None = None) -> int:
    """How many different breakdowns the landmarks' events refer to.

    Each breakdown is the outcome of every landmark in the days before it, so
    landmark events overstate how much evidence there is. Gates and drift
    checks count breakdowns.
    """
    if landmarks.empty:
        return 0
    ev = landmarks[landmarks["event"].astype(bool)]
    if horizon is not None:
        ev = ev[ev["time_days"] <= horizon]
    if ev.empty:
        return 0
    when = (pd.to_datetime(ev["landmark_at"], utc=True)
            + pd.to_timedelta(ev["time_days"], unit="D")).dt.round("h")
    return int(pd.DataFrame({"a": ev["asset_id"].astype(str), "t": when}).drop_duplicates().shape[0])


def evaluate(landmarks: pd.DataFrame, S: np.ndarray, edges, horizons) -> dict:
    """Every metric for one model on one landmark set."""
    edges = np.asarray(edges, float)
    max_h = edges[-1]
    time, event = _truncate(landmarks["time_days"], landmarks["event"], max_h)
    out: dict = {"landmarks": int(len(time)), "landmark_events": int(event.sum()),
                 "breakdowns": distinct_breakdowns(landmarks, max_h),
                 "appliances": int(landmarks["asset_id"].nunique()),
                 "horizons": {}}
    for h in horizons:
        j = int(np.where(edges == h)[0][0])
        risk = 1.0 - S[:, j]
        out["horizons"][str(h)] = {
            "c_index": round(concordance_index(time, event, risk, horizon=h), 4),
            "brier": round(brier_ipcw(time, event, S[:, j], h), 5),
            "auc": round(time_dependent_auc(time, event, risk, h), 4),
            "landmark_events_by_horizon": int(((time <= h) & event).sum()),
        }
    mid = str(30 if 30 in horizons else horizons[len(horizons) // 2])
    j = int(np.where(edges == float(mid))[0][0])
    out["c_index"] = out["horizons"][mid]["c_index"]
    out["integrated_brier"] = round(integrated_brier(time, event, S, edges), 5)
    out["calibration"] = calibration_table(time, event, 1.0 - S[:, j], float(mid))
    return out


__all__ = ["brier_ipcw", "calibration_table", "concordance_index", "distinct_breakdowns", "evaluate",
           "integrated_brier", "kaplan_meier", "time_dependent_auc"]
