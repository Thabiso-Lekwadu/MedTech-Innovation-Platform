"""The survival target: time from a landmark to the next breakdown.

## Formulation

Discrete-time survival with landmarking (van Houwelingen, 2007; Tutz and
Schmid, 2016). At the end of a day *d* (the landmark) an appliance that is
working has features x_d. What we want is its survival curve from there:

    S(t | x_d) = P(no breakdown in (d, d + t] | working at d, x_d)

Time after the landmark is split into bins (0-7, 7-14, 14-30, 30-60, 60-90
days by default). Each landmark becomes one row per bin it was still at risk
in ("person-period" format), labelled 1 in the bin where the breakdown
happened and 0 in the bins it survived. A classifier fitted to those rows
estimates the bin hazard h_b(x) = P(breakdown in bin b | survived to b, x),
and the survival curve is the product of (1 - h_b).

Why this and not a regression on "days to failure":

* **Censoring is handled, not ignored.** Most appliances have not broken down
  by the end of the data. Dropping them biases every estimate towards early
  failure; treating them as "never fails" biases the other way. Here a
  censored landmark simply contributes the bins it was observed through.
* **One model answers both questions:** *which* appliance (rank by
  probability of breakdown within a horizon) and *when* (median and expected
  time from the same curve).
* **Any classifier fits it**, including gradient boosting, which handles the
  missing values sensor data always has.

A landmark is used only if the appliance was working and had at least
``min_history_days`` of history in its current spell. When censoring falls
inside a bin, the bin counts as survived if at least half of it was observed
(the actuarial convention).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import DEFAULT_CONFIG, BreakdownConfig
from .features import _utc64, normalise_breakdowns

LANDMARK_COLUMNS = ["time_days", "event"]


def observation_end(grid: pd.DataFrame, cfg: BreakdownConfig = DEFAULT_CONFIG) -> pd.Series:
    """Last moment each appliance was observed (end of its last grid slot)."""
    if grid.empty:
        return pd.Series(dtype="datetime64[ns, UTC]")
    return grid.groupby("asset_id")["slot"].max() + pd.Timedelta(minutes=cfg.grid_minutes)


def build_landmarks(features: pd.DataFrame, breakdowns, obs_end: pd.Series,
                    cfg: BreakdownConfig = DEFAULT_CONFIG,
                    cutoff: pd.Timestamp | None = None,
                    stride: int | None = None) -> pd.DataFrame:
    """Landmark rows with follow-up time and event indicator.

    `cutoff`, when given, censors every follow-up at that moment, so a
    training set built with the validation start as cutoff cannot see any
    outcome from the validation period.
    """
    if features.empty:
        return features.assign(time_days=pd.Series(dtype=float),
                               event=pd.Series(dtype=int))
    stride = cfg.landmark_every_days if stride is None else stride
    bd = normalise_breakdowns(breakdowns)
    f = features[(~features["down"]) & (features["days_in_spell"] >= cfg.min_history_days)]
    if stride > 1:
        f = f[(f["days_in_spell"].astype(int) % stride) == 0]
    if cutoff is not None:
        f = f[f["landmark_at"] < cutoff]
    rows = []
    for asset_id, g in f.groupby("asset_id", sort=False):
        lm = _utc64(g["landmark_at"])
        end = obs_end.get(asset_id)
        if end is None or pd.isna(end):
            continue
        end = pd.Timestamp(end)
        if cutoff is not None:
            end = min(end, pd.Timestamp(cutoff))
        end64 = _utc64([end])[0]
        occ = np.sort(_utc64(bd.loc[bd["asset_id"] == asset_id, "occurred_at"]))
        nxt_idx = np.searchsorted(occ, lm, side="right")
        has_next = nxt_idx < len(occ)
        nxt = occ[np.minimum(nxt_idx, len(occ) - 1)] if len(occ) else lm
        day = np.timedelta64(1, "D")
        follow = (end64 - lm) / day
        to_event = np.where(has_next, (nxt - lm) / day, np.inf)
        event = has_next & (to_event <= follow)
        time = np.where(event, to_event, follow)
        gg = g.copy()
        gg["time_days"] = time
        gg["event"] = event.astype(int)
        rows.append(gg[gg["time_days"] > 0])
    if not rows:
        return f.iloc[0:0].assign(time_days=pd.Series(dtype=float), event=pd.Series(dtype=int))
    return pd.concat(rows, ignore_index=True)


def expand_to_bins(landmarks: pd.DataFrame, cfg: BreakdownConfig = DEFAULT_CONFIG) -> pd.DataFrame:
    """Person-period rows: one per landmark and bin at risk, with label `y`."""
    parts = []
    t = landmarks["time_days"].to_numpy()
    e = landmarks["event"].to_numpy().astype(bool)
    for b, (lo, hi) in enumerate(cfg.bins):
        at_risk = t > lo
        evt = e & at_risk & (t <= hi)
        survived = at_risk & ((t > hi) | ((~e) & (t >= (lo + hi) / 2.0)))
        use = evt | survived
        if not use.any():
            continue
        part = landmarks.loc[use].copy()
        part["bin"] = b
        part["bin_start"] = float(lo)
        part["bin_width"] = float(hi - lo)
        part["y"] = evt[use].astype(int)
        parts.append(part)
    if not parts:
        return landmarks.iloc[0:0].assign(bin=pd.Series(dtype=int), bin_start=pd.Series(dtype=float),
                                          bin_width=pd.Series(dtype=float), y=pd.Series(dtype=int))
    return pd.concat(parts, ignore_index=True)


def temporal_split(features: pd.DataFrame, cfg: BreakdownConfig = DEFAULT_CONFIG
                   ) -> pd.Timestamp:
    """The moment that separates training (before) from validation (after).

    Chosen on the landmark timeline so the latest ``validation_fraction`` of
    it is held out. Validation is therefore always *later* than training: a
    model is judged on the future it would actually have faced.
    """
    times = features.loc[~features["down"], "landmark_at"].sort_values()
    if times.empty:
        raise ValueError("No usable landmarks to split.")
    return times.iloc[int(len(times) * (1.0 - cfg.validation_fraction))]


__all__ = ["build_landmarks", "expand_to_bins", "observation_end", "temporal_split"]
