"""Clean raw sensor readings before anything learns from them.

Sensor data from clinics is messy in ways that are known in advance, and each
one would quietly break or bias a model if it reached it:

==========================  ==================================================
Problem                     What happens here
==========================  ==================================================
Missing or unparseable      Quarantined, with the reason counted.
time or temperature
Mixed time formats          ISO strings with or without an offset, epoch
                            seconds and epoch milliseconds are all accepted.
                            A timestamp without an offset is read in
                            ``naive_timezone`` (a device's local clock).
Decimal commas ("4,5")      Read as 4.5.
Future-dated readings       Quarantined (a device clock running ahead).
Reset real-time clock       Readings before ``min_valid_year`` are quarantined.
Kelvin values (e.g. 278.1)  Converted: no cold-chain probe reads 233-333 degC.
Fault codes and broken      Values outside [min_valid_c, max_valid_c], e.g. the
probes                      DS18B20's 85.0 and -127.0, are quarantined.
Duplicates                  Exact replays dropped; conflicting readings at the
                            same instant are replaced by their median.
Out-of-order delivery       Sorted by measurement time, not arrival time.
Single-sample spikes        Removed when both neighbours agree with each other
                            and disagree with the spike (a real excursion
                            lasts longer than one sample).
Stuck sensors               A run of identical values longer than
                            ``stuck_hours`` is blanked: a working probe in a
                            working fridge always moves.
Impossible humidity         Outside 0-100 % is blanked.
Irregular sampling          Resampled onto a fixed grid (median per slot), so a
                            5-minute probe and a 30-minute logger give the same
                            features. Gaps stay gaps: nothing is interpolated.
==========================  ==================================================

Nothing is dropped silently. `CleanResult.report` counts every reading
received, kept, quarantined (by reason), converted and blanked, per appliance.
Possible Fahrenheit data is flagged, not converted: a broken fridge at 35 degC
and a working one reporting 41 degF look alike, and guessing wrong would hide
exactly the failure this model exists to catch.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..sensors import SIMULATED_ORIGINS
from .config import DEFAULT_CONFIG, BreakdownConfig

GRID_COLUMNS = ["asset_id", "slot", "temp_c", "humidity_pct", "simulated"]
_OFFSET_RE = re.compile(r"(?:Z|[+-]\d{2}:?\d{2})$", re.IGNORECASE)


@dataclass
class CleanResult:
    """Readings on the fixed grid, plus an account of what was done to them."""

    grid: pd.DataFrame
    report: dict = field(default_factory=dict)


def _as_frame(readings) -> pd.DataFrame:
    if isinstance(readings, pd.DataFrame):
        df = readings.copy()
    else:
        df = pd.DataFrame(list(readings or []))
    for col in ("asset_id", "measured_at", "temp_c", "humidity_pct", "probe_origin"):
        if col not in df.columns:
            df[col] = np.nan
    return df[["asset_id", "measured_at", "temp_c", "humidity_pct", "probe_origin"]]


def _to_number(series: pd.Series) -> pd.Series:
    """Numbers from numbers or strings, accepting a decimal comma."""
    if pd.api.types.is_numeric_dtype(series):
        return series.astype(float)
    text = series.astype("string").str.strip()
    single_comma = text.str.count(",").eq(1) & ~text.str.contains(r"\.", regex=True)
    text = text.where(~single_comma.fillna(False), text.str.replace(",", ".", regex=False))
    return pd.to_numeric(text, errors="coerce").astype(float)


def parse_times(series: pd.Series, naive_timezone: str) -> pd.Series:
    """UTC timestamps from ISO strings, epoch seconds or epoch milliseconds."""
    out = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns, UTC]")
    if series.empty:
        return out
    if pd.api.types.is_datetime64_any_dtype(series):
        s = series
        if s.dt.tz is None:
            s = s.dt.tz_localize(naive_timezone, ambiguous="NaT", nonexistent="shift_forward")
        return s.dt.tz_convert("UTC")
    numeric = pd.to_numeric(series, errors="coerce")
    is_num = numeric.notna()
    if is_num.any():
        vals = numeric[is_num].astype(float)
        ms = vals > 1e11
        sec = vals.where(~ms, vals / 1000.0)
        out.loc[is_num] = pd.to_datetime(sec, unit="s", utc=True, errors="coerce")
    rest = series[~is_num & series.notna()]
    if not rest.empty:
        text = rest.astype(str).str.strip()
        aware = text.str.contains(_OFFSET_RE)
        if aware.any():
            out.loc[aware[aware].index] = pd.to_datetime(
                text[aware], utc=True, errors="coerce", format="ISO8601")
        naive_idx = aware[~aware].index
        if len(naive_idx):
            parsed = pd.to_datetime(text.loc[naive_idx], errors="coerce", format="ISO8601")
            parsed = parsed.dt.tz_localize(naive_timezone, ambiguous="NaT",
                                           nonexistent="shift_forward")
            out.loc[naive_idx] = parsed.dt.tz_convert("UTC")
    return out


def _stuck_mask(df: pd.DataFrame, stuck_hours: float) -> pd.Series:
    """True for readings inside a run of identical values lasting too long."""
    if df.empty:
        return pd.Series(False, index=df.index)
    key = df["temp_c"].round(3)
    # A run is broken by a change of value, a change of appliance, or a gap of
    # more than three hours: two equal readings a day apart are not a stuck
    # probe, they are two readings.
    gap = df["t"].diff().dt.total_seconds()
    new_run = ((key != key.groupby(df["asset_id"]).shift())
               | (df["asset_id"] != df["asset_id"].shift())
               | (gap > 3 * 3600.0))
    run_id = new_run.cumsum()
    grouped = df.groupby(run_id)["t"]
    span = (grouped.transform("max") - grouped.transform("min")).dt.total_seconds()
    return (span >= stuck_hours * 3600.0) & df["temp_c"].notna()


def _spike_mask(df: pd.DataFrame, threshold: float) -> pd.Series:
    """Isolated single-sample glitches."""
    g = df.groupby("asset_id")
    prev_t, next_t = g["temp_c"].shift(1), g["temp_c"].shift(-1)
    prev_gap = (df["t"] - g["t"].shift(1)).dt.total_seconds()
    next_gap = (g["t"].shift(-1) - df["t"]).dt.total_seconds()
    close = (prev_gap <= 7200) & (next_gap <= 7200)
    x = df["temp_c"]
    return (close & ((x - prev_t).abs() > threshold) & ((x - next_t).abs() > threshold)
            & ((prev_t - next_t).abs() < threshold / 2.0)).fillna(False)


def clean_readings(readings, config: BreakdownConfig = DEFAULT_CONFIG,
                   now: pd.Timestamp | None = None) -> CleanResult:
    """Validate, repair and grid raw readings. Never raises on bad data."""
    cfg = config
    now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now).tz_convert("UTC")
    raw = _as_frame(readings)
    report: dict = {"received": int(len(raw)), "quarantined": {}, "repaired": {},
                    "blanked": {}, "flags": {}, "per_asset": {}}

    def quarantine(mask: pd.Series, reason: str) -> None:
        nonlocal raw
        n = int(mask.sum())
        if n:
            report["quarantined"][reason] = report["quarantined"].get(reason, 0) + n
            raw = raw[~mask]

    raw = raw.copy()
    raw["asset_id"] = raw["asset_id"].astype("string").str.strip()
    quarantine(raw["asset_id"].isna() | raw["asset_id"].eq(""), "missing_asset_id")

    raw["t"] = parse_times(raw["measured_at"], cfg.naive_timezone)
    quarantine(raw["t"].isna(), "unparseable_time")
    quarantine(raw["t"] > now + pd.Timedelta(minutes=cfg.max_future_skew_minutes),
               "future_dated")
    quarantine(raw["t"].dt.year < cfg.min_valid_year, "clock_reset")

    raw["temp_c"] = _to_number(raw["temp_c"])
    quarantine(raw["temp_c"].isna() | ~np.isfinite(raw["temp_c"]), "missing_temperature")
    kelvin = raw["temp_c"].between(cfg.min_valid_c + 273.15, cfg.max_valid_c + 273.15)
    if kelvin.any():
        raw.loc[kelvin, "temp_c"] = raw.loc[kelvin, "temp_c"] - 273.15
        report["repaired"]["kelvin_converted"] = int(kelvin.sum())
    quarantine(~raw["temp_c"].between(cfg.min_valid_c, cfg.max_valid_c), "out_of_range")

    raw["humidity_pct"] = _to_number(raw["humidity_pct"])
    bad_h = raw["humidity_pct"].notna() & ~raw["humidity_pct"].between(0.0, 100.0)
    if bad_h.any():
        raw.loc[bad_h, "humidity_pct"] = np.nan
        report["blanked"]["impossible_humidity"] = int(bad_h.sum())

    origin = raw["probe_origin"].astype("string").str.strip().str.lower()
    raw["simulated"] = origin.isin(SIMULATED_ORIGINS).fillna(False).astype(bool)

    # Duplicates: an exact replay is one reading; a conflict is resolved by median.
    before = len(raw)
    raw = raw.drop_duplicates(subset=["asset_id", "t", "temp_c"])
    if before - len(raw):
        report["repaired"]["exact_duplicates_dropped"] = before - len(raw)
    dup = raw.duplicated(subset=["asset_id", "t"], keep=False)
    if dup.any():
        report["repaired"]["conflicting_duplicates_merged"] = int(dup.sum())
        raw = (raw.groupby(["asset_id", "t"], as_index=False)
               .agg(temp_c=("temp_c", "median"), humidity_pct=("humidity_pct", "median"),
                    simulated=("simulated", "max")))

    raw = raw.sort_values(["asset_id", "t"]).reset_index(drop=True)

    spikes = _spike_mask(raw, cfg.spike_threshold_c)
    if spikes.any():
        raw.loc[spikes, "temp_c"] = np.nan
        report["blanked"]["spikes"] = int(spikes.sum())
    stuck = _stuck_mask(raw, cfg.stuck_hours)
    if stuck.any():
        raw.loc[stuck, "temp_c"] = np.nan
        report["blanked"]["stuck_sensor"] = int(stuck.sum())

    # Possible Fahrenheit: flagged only (see the module docstring for why).
    if not raw.empty:
        med = raw.groupby("asset_id")["temp_c"].median()
        suspects = sorted(med[(med >= 33.0) & (med <= 47.0)].index.astype(str))
        if suspects:
            report["flags"]["possible_fahrenheit"] = suspects

    raw = raw[raw["temp_c"].notna()]
    grid = _to_grid(raw, cfg.grid_minutes)
    for asset_id, n in grid.groupby("asset_id").size().items():
        report["per_asset"][str(asset_id)] = {"grid_slots": int(n)}
    for asset_id, n in raw.groupby("asset_id").size().items():
        report["per_asset"].setdefault(str(asset_id), {})["readings_kept"] = int(n)
    report["kept"] = int(len(raw))
    report["grid_slots"] = int(len(grid))
    report["quarantined_total"] = int(sum(report["quarantined"].values()))
    report["quality_score"] = (round(report["kept"] / report["received"], 4)
                               if report["received"] else None)
    return CleanResult(grid=grid, report=report)


def _to_grid(df: pd.DataFrame, grid_minutes: int) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame({c: pd.Series(dtype=t) for c, t in (
            ("asset_id", "string"), ("slot", "datetime64[ns, UTC]"), ("temp_c", float),
            ("humidity_pct", float), ("simulated", bool))})
    slot = df["t"].dt.floor(f"{grid_minutes}min")
    grid = (df.assign(slot=slot)
              .groupby(["asset_id", "slot"], as_index=False)
              .agg(temp_c=("temp_c", "median"), humidity_pct=("humidity_pct", "median"),
                   simulated=("simulated", "max")))
    grid["asset_id"] = grid["asset_id"].astype("string")
    return grid[GRID_COLUMNS].sort_values(["asset_id", "slot"]).reset_index(drop=True)


__all__ = ["CleanResult", "GRID_COLUMNS", "clean_readings", "parse_times"]
