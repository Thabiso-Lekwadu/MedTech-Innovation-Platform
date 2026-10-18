"""Daily features per appliance, from cleaned grid readings.

The same function builds the training set and the features scored in the
service, so training and serving cannot drift apart (no training-serving
skew). Every feature for day *d* uses only readings up to the end of day *d*;
the model predicts what happens after it.

Two rules keep the features about the appliance's *current* condition:

* Readings taken while an appliance was broken (between a recorded breakdown
  and its repair) are left out. They describe a failure that already
  happened, not the state of the unit.
* Windows restart at each repair ("spells"). A rebuilt compressor should not
  inherit the warm, sluggish trace of the one it replaced. What the appliance
  has been through is carried instead by ``prior_breakdowns`` and
  ``days_since_repair``.

Feature groups (w = window in days):

=================================  ===========================================
temp_mean_1d/7d/30d, temp_std_*    Level and spread of the load temperature.
temp_p95_7d, temp_p05_7d,          Upper and lower tails, extremes.
temp_max_7d, temp_min_7d
setpoint_dev_7d, mean_shift_7_30   Holding warmer or colder than it should,
                                   and whether that is recent.
frac_above_*, frac_below_*         Share of time outside the appliance's limits.
excursions_*, longest_excursion_h  How often, and how long, it left its range.
cycling_7d, cycling_ratio          Compressor cycling (mean step change) and
                                   whether it is changing.
daily_range_7d                     Daily max minus min.
trend_mean_14d, trend_std_30d      Slope of the daily mean and spread (degC/day).
coverage_7d                        Share of expected readings received.
humidity_mean_7d                   Door-seal symptom where a probe measures it.
kind_code, days_since_repair,      What it is, and what it has been through.
prior_breakdowns
=================================  ===========================================
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import DEFAULT_CONFIG, ELIGIBLE_KINDS, BreakdownConfig

KIND_CODES = {"ice_lined_refrigerator": 0, "domestic_refrigerator": 1, "fridge": 1,
              "blood_bank_refrigerator": 2, "freezer": 3,
              "solar_direct_drive_refrigerator": 4}

FEATURES = [
    "temp_mean_1d", "temp_mean_7d", "temp_mean_30d", "temp_std_7d", "temp_std_30d",
    "temp_p95_7d", "temp_p05_7d", "temp_max_7d", "temp_min_7d",
    "setpoint_dev_7d", "mean_shift_7_30",
    "frac_above_7d", "frac_above_30d", "frac_below_7d", "frac_below_30d",
    "excursions_7d", "excursions_30d", "longest_excursion_h_30d",
    "cycling_7d", "cycling_ratio", "daily_range_7d",
    "trend_mean_14d", "trend_std_30d", "coverage_7d", "humidity_mean_7d",
    "kind_code", "days_since_repair", "prior_breakdowns",
]
CATEGORICAL = ["kind_code"]
#: Columns carried alongside the features (identity, provenance, eligibility).
META = ["asset_id", "day", "landmark_at", "spell", "days_in_spell", "down", "simulated_share"]


def _empty_breakdowns() -> pd.DataFrame:
    return pd.DataFrame({"asset_id": pd.Series(dtype="string"),
                         "occurred_at": pd.Series(dtype="datetime64[ns, UTC]"),
                         "restored_at": pd.Series(dtype="datetime64[ns, UTC]")})


def normalise_breakdowns(breakdowns) -> pd.DataFrame:
    """Breakdown records with UTC timestamps; open breakdowns have NaT restored."""
    if breakdowns is None or len(breakdowns) == 0:
        return _empty_breakdowns()
    df = pd.DataFrame(breakdowns).copy()
    df["asset_id"] = df["asset_id"].astype("string").str.strip()
    df["occurred_at"] = pd.to_datetime(df["occurred_at"], utc=True, errors="coerce",
                                       format="mixed")
    if "restored_at" not in df.columns:
        df["restored_at"] = pd.NaT
    df["restored_at"] = pd.to_datetime(df["restored_at"], utc=True, errors="coerce",
                                       format="mixed")
    df = df[df["occurred_at"].notna()]
    return df.sort_values(["asset_id", "occurred_at"]).reset_index(drop=True)


def normalise_appliances(appliances, cfg: BreakdownConfig = DEFAULT_CONFIG) -> pd.DataFrame:
    df = pd.DataFrame(appliances if appliances is not None else []).copy()
    for col, default in (("kind", "domestic_refrigerator"), ("setpoint_c", cfg.default_setpoint_c),
                         ("lower_c", cfg.default_lower_c), ("upper_c", cfg.default_upper_c),
                         ("commissioned_at", pd.NaT)):
        if col not in df.columns:
            df[col] = default
    if "asset_id" not in df.columns:
        df["asset_id"] = pd.Series(dtype="string")
    df["asset_id"] = df["asset_id"].astype("string").str.strip()
    for col, default in (("setpoint_c", cfg.default_setpoint_c),
                         ("lower_c", cfg.default_lower_c), ("upper_c", cfg.default_upper_c)):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(default)
    df["kind"] = df["kind"].fillna("domestic_refrigerator").astype(str)
    df["commissioned_at"] = pd.to_datetime(df["commissioned_at"], utc=True, errors="coerce",
                                           format="mixed")
    return df.drop_duplicates("asset_id", keep="last")[
        ["asset_id", "kind", "setpoint_c", "lower_c", "upper_c", "commissioned_at"]]


def eligible(kind: str | None) -> bool:
    return str(kind or "") in ELIGIBLE_KINDS


def _utc64(values) -> np.ndarray:
    """Naive UTC datetime64[ns] from tz-aware timestamps (NaT kept)."""
    idx = pd.DatetimeIndex(pd.to_datetime(pd.Series(values), utc=True))
    return idx.tz_convert("UTC").tz_localize(None).to_numpy(dtype="datetime64[ns]")


def mask_downtime(grid: pd.DataFrame, breakdowns: pd.DataFrame,
                  now: pd.Timestamp | None = None) -> pd.DataFrame:
    """Drop grid slots that fall inside a recorded breakdown."""
    if grid.empty or breakdowns.empty:
        return grid
    end_default = pd.Timestamp.now(tz="UTC") if now is None else now
    keep = np.ones(len(grid), dtype=bool)
    slots = _utc64(grid["slot"])
    assets = grid["asset_id"].astype(str).to_numpy()
    occ = _utc64(breakdowns["occurred_at"])
    res = _utc64(breakdowns["restored_at"].fillna(end_default))
    for a, o, r in zip(breakdowns["asset_id"].astype(str), occ, res, strict=True):
        keep &= ~((assets == a) & (slots >= o) & (slots < r))
    return grid[keep]


def daily_stats(grid: pd.DataFrame, appliances: pd.DataFrame,
                cfg: BreakdownConfig = DEFAULT_CONFIG) -> pd.DataFrame:
    """One row per appliance and local day with aggregate statistics."""
    if grid.empty:
        return pd.DataFrame()
    g = grid.merge(appliances[["asset_id", "lower_c", "upper_c"]], on="asset_id", how="left")
    g["lower_c"] = g["lower_c"].fillna(cfg.default_lower_c)
    g["upper_c"] = g["upper_c"].fillna(cfg.default_upper_c)
    g = g.sort_values(["asset_id", "slot"]).reset_index(drop=True)
    g["day"] = g["slot"].dt.tz_convert(cfg.naive_timezone).dt.tz_localize(None).dt.normalize()

    step = pd.Timedelta(minutes=cfg.grid_minutes)
    same_asset = g["asset_id"].eq(g["asset_id"].shift())
    contiguous = same_asset & (g["slot"] - g["slot"].shift()).eq(step)
    above = g["temp_c"] > g["upper_c"]
    below = g["temp_c"] < g["lower_c"]
    prev_above = above.shift(fill_value=False)
    g["exc_start"] = above & ~(prev_above & contiguous)
    run_id = (~(above & prev_above & contiguous)).cumsum()
    # Length of the excursion SO FAR at each slot (a running count, not the
    # run's total length): an excursion still going at midnight must not
    # credit today with slots that only happen tomorrow.
    run_so_far = g.groupby(run_id).cumcount() + 1
    g["above_run"] = np.where(above, run_so_far, 0)
    g["abs_diff"] = (g["temp_c"] - g["temp_c"].shift()).abs().where(contiguous)
    g["above"] = above.astype(float)
    g["below"] = below.astype(float)
    g["t2"] = g["temp_c"] ** 2

    grp = g.groupby(["asset_id", "day"], sort=True)
    daily = grp.agg(n=("temp_c", "size"), s1=("temp_c", "sum"), s2=("t2", "sum"),
                    t_min=("temp_c", "min"), t_max=("temp_c", "max"),
                    n_above=("above", "sum"), n_below=("below", "sum"),
                    exc=("exc_start", "sum"), longest=("above_run", "max"),
                    abs_diff=("abs_diff", "mean"), hum=("humidity_pct", "mean"),
                    sim=("simulated", "mean"))
    q = grp["temp_c"].quantile([0.05, 0.95]).unstack()
    daily["p05"], daily["p95"] = q[0.05], q[0.95]
    daily = daily.reset_index()
    daily["asset_id"] = daily["asset_id"].astype("string")
    return daily


def _roll(series: pd.Series, w: int, how: str) -> pd.Series:
    r = series.rolling(w, min_periods=1)
    return getattr(r, how)()


def _rolling_slope(y: pd.Series, w: int, min_points: int = 5) -> pd.Series:
    x = pd.Series(np.arange(len(y), dtype=float), index=y.index)
    valid = y.notna()
    xv, yv = x.where(valid, 0.0), y.fillna(0.0)
    c = valid.astype(float).rolling(w, min_periods=1).sum()
    sx = xv.rolling(w, min_periods=1).sum()
    sy = yv.rolling(w, min_periods=1).sum()
    sxy = (xv * yv).rolling(w, min_periods=1).sum()
    sxx = (xv * xv).rolling(w, min_periods=1).sum()
    den = c * sxx - sx ** 2
    slope = (c * sxy - sx * sy) / den.replace(0.0, np.nan)
    return slope.where(c >= min_points)


def build_features(grid: pd.DataFrame, appliances, breakdowns=None,
                   cfg: BreakdownConfig = DEFAULT_CONFIG,
                   now: pd.Timestamp | None = None) -> pd.DataFrame:
    """Feature rows for every appliance-day with data. See the module docstring."""
    apps = normalise_appliances(appliances, cfg)
    bd = normalise_breakdowns(breakdowns)
    grid = mask_downtime(grid, bd, now)
    daily = daily_stats(grid, apps, cfg)
    if daily.empty:
        return pd.DataFrame(columns=META + FEATURES)
    apps_by_id = apps.set_index("asset_id")
    spd = cfg.slots_per_day
    out = []
    for asset_id, d in daily.groupby("asset_id", sort=True):
        d = d.set_index("day").sort_index()
        days = pd.date_range(d.index.min(), d.index.max(), freq="D")
        d = d.reindex(days)
        d.index.name = "day"
        d["n"] = d["n"].fillna(0.0)
        for col in ("s1", "s2", "n_above", "n_below", "exc"):
            d[col] = d[col].fillna(0.0)
        meta = apps_by_id.loc[asset_id] if asset_id in apps_by_id.index else None
        setpoint = float(meta["setpoint_c"]) if meta is not None else cfg.default_setpoint_c
        kind = str(meta["kind"]) if meta is not None else "domestic_refrigerator"
        commissioned = meta["commissioned_at"] if meta is not None else pd.NaT

        # End of each local day, in UTC: the moment the prediction is made.
        landmark = (pd.DatetimeIndex(days) + pd.Timedelta(days=1)).tz_localize(
            cfg.naive_timezone).tz_convert("UTC")
        abd = bd[bd["asset_id"] == asset_id]
        occ = _utc64(abd["occurred_at"])
        res = _utc64(abd["restored_at"])
        lm = landmark.tz_localize(None).to_numpy(dtype="datetime64[ns]")
        prior = np.searchsorted(np.sort(occ), lm, side="left") if len(occ) else np.zeros(len(lm), int)
        restored_sorted = np.sort(res[~pd.isna(res)]) if len(res) else np.array([], "datetime64[ns]")
        spell = (np.searchsorted(restored_sorted, lm, side="right")
                 if len(restored_sorted) else np.zeros(len(lm), int))
        down = np.zeros(len(lm), dtype=bool)
        for o, r in zip(occ, res, strict=True):
            end = np.datetime64("2262-01-01") if pd.isna(r) else r
            down |= (lm > o) & (lm <= end)
        last_restore = np.full(len(lm), np.datetime64("NaT"), dtype="datetime64[ns]")
        if len(restored_sorted):
            idx = np.searchsorted(restored_sorted, lm, side="right") - 1
            ok = idx >= 0
            last_restore[ok] = restored_sorted[idx[ok]]

        d["spell"] = spell
        feats = []
        for _, s in d.groupby("spell", sort=True):
            f = pd.DataFrame(index=s.index)
            valid_day = s["n"] >= cfg.min_day_coverage * spd
            mean_day = (s["s1"] / s["n"].replace(0, np.nan)).where(valid_day)
            std_day = np.sqrt(np.clip(s["s2"] / s["n"].replace(0, np.nan) - mean_day ** 2, 0, None))
            for w in (7, 30):
                n_w = _roll(s["n"], w, "sum").replace(0, np.nan)
                m_w = _roll(s["s1"], w, "sum") / n_w
                f[f"temp_mean_{w}d"] = m_w
                f[f"temp_std_{w}d"] = np.sqrt(np.clip(_roll(s["s2"], w, "sum") / n_w - m_w ** 2,
                                                      0, None))
                f[f"frac_above_{w}d"] = _roll(s["n_above"], w, "sum") / n_w
                f[f"frac_below_{w}d"] = _roll(s["n_below"], w, "sum") / n_w
                f[f"excursions_{w}d"] = _roll(s["exc"], w, "sum")
            f["temp_mean_1d"] = s["s1"] / s["n"].replace(0, np.nan)
            f["temp_p95_7d"] = _roll(s["p95"], 7, "mean")
            f["temp_p05_7d"] = _roll(s["p05"], 7, "mean")
            f["temp_max_7d"] = _roll(s["t_max"], 7, "max")
            f["temp_min_7d"] = _roll(s["t_min"], 7, "min")
            f["setpoint_dev_7d"] = f["temp_mean_7d"] - setpoint
            f["mean_shift_7_30"] = f["temp_mean_7d"] - f["temp_mean_30d"]
            f["longest_excursion_h_30d"] = (_roll(s["longest"].fillna(0.0), 30, "max")
                                            * cfg.grid_minutes / 60.0)
            c7 = _roll(s["abs_diff"], 7, "mean")
            c30 = _roll(s["abs_diff"], 30, "mean")
            f["cycling_7d"] = c7
            f["cycling_ratio"] = c7 / c30.replace(0, np.nan)
            f["daily_range_7d"] = _roll(s["t_max"] - s["t_min"], 7, "mean")
            f["trend_mean_14d"] = _rolling_slope(mean_day, 14)
            f["trend_std_30d"] = _rolling_slope(std_day.where(valid_day), 30)
            f["coverage_7d"] = _roll(s["n"], 7, "sum") / (7 * spd)
            f["humidity_mean_7d"] = _roll(s["hum"], 7, "mean")
            f["days_in_spell"] = np.arange(1, len(s) + 1, dtype=float)
            f["simulated_share"] = _roll(s["sim"], 30, "mean")
            feats.append(f)
        f = pd.concat(feats).sort_index()
        f["asset_id"] = asset_id
        f["day"] = f.index
        f["landmark_at"] = landmark
        f["spell"] = spell
        f["down"] = down
        f["prior_breakdowns"] = prior.astype(float)
        since = np.where(pd.isna(last_restore),
                         np.nan,
                         (lm - last_restore) / np.timedelta64(1, "D"))
        first = commissioned if pd.notna(commissioned) else landmark[0] - pd.Timedelta(days=1)
        age = (landmark - first).total_seconds().to_numpy() / 86400.0
        f["days_since_repair"] = np.where(np.isnan(since), age, since)
        f["kind_code"] = float(KIND_CODES.get(kind, 1))
        f["has_data"] = d["n"].to_numpy() > 0
        out.append(f[f["has_data"]])
    feats = pd.concat(out, ignore_index=True)
    feats["asset_id"] = feats["asset_id"].astype("string")
    return feats[META + FEATURES].reset_index(drop=True)


__all__ = ["CATEGORICAL", "FEATURES", "KIND_CODES", "META", "build_features", "daily_stats",
           "eligible", "mask_downtime", "normalise_appliances", "normalise_breakdowns"]
