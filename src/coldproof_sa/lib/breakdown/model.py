"""The breakdown model: a discrete-time hazard model with gradient boosting.

`BreakdownSurvivalModel` learns h_b(x), the probability of a breakdown in time
bin b given survival to its start, from person-period rows (see
`dataset.py`), with scikit-learn's `HistGradientBoostingClassifier`:

* it handles missing values natively (a probe without humidity, a day with
  too few readings for a trend), so nothing has to be imputed;
* it is fast and small enough to retrain on a clinic computer in seconds;
* it models interactions (a warm mean matters more in a domestic fridge than
  in an ice-lined one) without hand-written terms.

No class reweighting is applied: breakdowns are rare per bin, and reweighting
would make the predicted probabilities wrong, which matters more here than a
slightly higher recall at some threshold.

From the bin hazards it derives, for each appliance:

* survival S(t) at every bin edge, and P(breakdown within t) = 1 - S(t) for
  each reporting horizon;
* the median time to breakdown, if it falls inside the horizon, by
  interpolating with a constant hazard inside the bin (piecewise
  exponential);
* the restricted mean time to breakdown up to the last horizon (RMST): the
  expected number of working days out of the next 90.

`LifeTableBaseline` is the same interface without covariates (the actuarial
life table). It is the no-skill reference every candidate must beat.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from .config import DEFAULT_CONFIG, BreakdownConfig
from .features import CATEGORICAL, FEATURES

BIN_FEATURES = ["bin_start", "bin_width"]


class _CurveMixin:
    cfg: BreakdownConfig

    def hazards(self, X: pd.DataFrame) -> np.ndarray:  # pragma: no cover - interface
        raise NotImplementedError

    def survival(self, X: pd.DataFrame) -> np.ndarray:
        """S at each bin edge, shape (n, n_bins + 1); column 0 is S(0) = 1."""
        h = np.clip(self.hazards(X), 0.0, 1.0)
        s = np.cumprod(1.0 - h, axis=1)
        return np.hstack([np.ones((len(X), 1)), s])

    def predict_frame(self, X: pd.DataFrame) -> pd.DataFrame:
        """Probabilities at the reporting horizons, median and RMST."""
        edges = np.asarray(self.cfg.bin_edges_days, dtype=float)
        S = self.survival(X)
        out = pd.DataFrame(index=X.index)
        for h in self.cfg.horizons_days:
            j = int(np.where(edges == h)[0][0])
            out[f"p_{h}d"] = 1.0 - S[:, j]
        out["median_days"] = _median_time(S, edges)
        out["rmst_days"] = _rmst(S, edges)
        return out


def _median_time(S: np.ndarray, edges: np.ndarray) -> np.ndarray:
    out = np.full(len(S), np.nan)
    for i in range(len(S)):
        below = np.where(S[i] <= 0.5)[0]
        if not len(below):
            continue
        j = below[0]
        a, b = edges[j - 1], edges[j]
        sa, sb = S[i, j - 1], S[i, j]
        if sb <= 0 or sa <= 0 or sa == sb:
            out[i] = b
        else:
            out[i] = a + (b - a) * np.log(0.5 / sa) / np.log(sb / sa)
    return out


def _rmst(S: np.ndarray, edges: np.ndarray) -> np.ndarray:
    total = np.zeros(len(S))
    for j in range(1, len(edges)):
        w = edges[j] - edges[j - 1]
        sa, sb = S[:, j - 1], S[:, j]
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.where(sa > 0, sb / sa, 0.0)
            seg = np.where(np.isclose(r, 1.0), sa * w,
                           np.where(r > 0, sa * w * (r - 1.0) / np.log(r), sa * w * 0.5))
        total += np.nan_to_num(seg)
    return total


def _bin_rows(X: pd.DataFrame, cfg: BreakdownConfig) -> pd.DataFrame:
    """Every landmark row repeated once per bin, for prediction."""
    parts = []
    for lo, hi in cfg.bins:
        part = X[FEATURES].copy()
        part["bin_start"] = float(lo)
        part["bin_width"] = float(hi - lo)
        parts.append(part)
    return pd.concat(parts, ignore_index=True)


class BreakdownSurvivalModel(_CurveMixin):
    name = "discrete_time_hazard_hgb"

    def __init__(self, cfg: BreakdownConfig = DEFAULT_CONFIG):
        self.cfg = cfg
        self.features = list(FEATURES)
        self.columns = self.features + BIN_FEATURES
        self.estimator = HistGradientBoostingClassifier(
            learning_rate=cfg.learning_rate, max_iter=cfg.max_iter,
            max_leaf_nodes=cfg.max_leaf_nodes, min_samples_leaf=cfg.min_samples_leaf,
            l2_regularization=cfg.l2_regularization,
            categorical_features=[self.columns.index(c) for c in CATEGORICAL],
            early_stopping=True, validation_fraction=0.15, n_iter_no_change=20,
            scoring="loss", random_state=cfg.random_state)
        self.fitted_ = False

    def fit(self, person_period: pd.DataFrame) -> BreakdownSurvivalModel:
        y = person_period["y"].to_numpy().astype(int)
        if y.sum() == 0 or y.sum() == len(y):
            raise ValueError("Training rows need both breakdowns and survivals.")
        self.estimator.fit(person_period[self.columns].to_numpy(dtype=float), y)
        self.fitted_ = True
        self.n_iter_ = int(self.estimator.n_iter_)
        return self

    def hazards(self, X: pd.DataFrame) -> np.ndarray:
        rows = _bin_rows(X, self.cfg)[self.columns].to_numpy(dtype=float)
        p = self.estimator.predict_proba(rows)[:, 1]
        return p.reshape(len(self.cfg.bins), len(X)).T


class LifeTableBaseline(_CurveMixin):
    """Population bin hazards (events / at risk), the same for every appliance."""

    name = "life_table_baseline"

    def __init__(self, cfg: BreakdownConfig = DEFAULT_CONFIG):
        self.cfg = cfg
        self.hazard_ = np.zeros(len(cfg.bins))

    def fit(self, person_period: pd.DataFrame) -> LifeTableBaseline:
        for b in range(len(self.cfg.bins)):
            rows = person_period[person_period["bin"] == b]
            self.hazard_[b] = rows["y"].mean() if len(rows) else 0.0
        return self

    def hazards(self, X: pd.DataFrame) -> np.ndarray:
        return np.tile(self.hazard_, (len(X), 1))


__all__ = ["BIN_FEATURES", "BreakdownSurvivalModel", "LifeTableBaseline"]
