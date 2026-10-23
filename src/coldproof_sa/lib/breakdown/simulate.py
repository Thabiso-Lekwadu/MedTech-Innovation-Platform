"""A simulated run-to-failure fleet, so the model has breakdowns to learn from.

## Why this exists

A breakdown model learns from breakdowns. On the day it is installed, this
system has none on record: every reading in a fresh store is from the
simulated estate, and no installation has yet logged a real failure. A model
trained only on that would have no positive examples at all.

So the first model is trained on a fleet simulated here, the standard approach
for prognostics when run-to-failure data does not exist yet (the NASA C-MAPSS
turbofan datasets are the best-known example). It is replaced, automatically,
by data from this installation as real breakdowns are recorded (see
`BreakdownConfig.min_field_breakdowns` and `field_only_after_breakdowns`), and
until then every prediction says it came from a simulation-trained model.

## What is simulated

Each appliance is the same physics the rest of the project uses
(`FridgeThermalProfile`, `estate_sim`): a compressor duty cycle around the
setpoint, door openings in clinic hours, grid outages with an ice reserve and
Newtonian warming, recovery when power returns.

On top of that, each appliance wears out. Hidden health starts at 1 and falls
as a gamma process (monotone, random, faster under heat and after outages,
which restart the compressor). Health reaching 0 is a breakdown: cooling stops,
the load warms towards ambient, and after a repair of 1 to 6 days the unit
returns with restored health and a newly drawn failure mode. Four modes, each
with its own signature in the temperature trace, appearing gradually as damage
`d = 1 - health` grows:

==============  =============================================================
compressor      Holds a warmer mean (+3.5 d^2 degC), wider and slower cycles,
                slower recovery after a door opening or an outage.
door_seal       Faster warming (k grows up to 3.5x), bigger door-opening
                steps, higher humidity.
thermostat      Setpoint drifts, usually colder (towards freezing).
electrical      No warning at all: an exponentially distributed lifetime with
                no precursor in the data. Included on purpose, so the model's
                validation shows honestly that some failures cannot be
                foreseen from temperature alone.
==============  =============================================================

Raw data problems are injected into a small share of readings (offline
periods, stuck probes, spikes, fault codes, replays), so the training data
passes through the same cleaning as real data does.

Every reading is tagged `probe_origin="simulator"` and every breakdown
`source="simulated"`. Nothing here is evidence about a real appliance.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import DEFAULT_CONFIG, BreakdownConfig

SIM_ORIGIN = "simulator"
SIM_SOURCE = "simulated"

_KINDS = ("ice_lined_refrigerator", "domestic_refrigerator", "blood_bank_refrigerator")
_KIND_P = (0.30, 0.50, 0.20)
_MODES = ("compressor", "door_seal", "thermostat", "electrical")
_MODE_P = (0.42, 0.25, 0.15, 0.18)
RECOVERY_K_MULTIPLE = 1.6   # as in estate_sim


@dataclass
class SimulatedFleet:
    readings: pd.DataFrame      # asset_id, measured_at, temp_c, humidity_pct, probe_origin
    appliances: pd.DataFrame    # asset_id, kind, setpoint_c, lower_c, upper_c, commissioned_at
    breakdowns: pd.DataFrame    # asset_id, occurred_at, restored_at, failure_mode, source

    def summary(self) -> dict:
        return {"appliances": int(len(self.appliances)),
                "readings": int(len(self.readings)),
                "breakdowns": int(len(self.breakdowns)),
                "by_mode": self.breakdowns["failure_mode"].value_counts().to_dict()
                if len(self.breakdowns) else {}}


def simulate_fleet(n_appliances: int | None = None, days: int | None = None,
                   seed: int | None = None, start: str = "2025-01-01T00:00:00Z",
                   config: BreakdownConfig = DEFAULT_CONFIG,
                   inject_faults: bool = True) -> SimulatedFleet:
    """Simulate `n_appliances` appliances for `days` days, sampled every grid step."""
    n = int(n_appliances or config.sim_appliances)
    days = int(days or config.sim_days)
    rng = np.random.default_rng(config.sim_seed if seed is None else seed)
    dt_h = config.grid_minutes / 60.0
    steps = int(days * 24 / dt_h)
    t0 = pd.Timestamp(start).tz_convert("UTC")

    ids = np.array([f"SIM-{i:03d}" for i in range(n)])
    kind_idx = rng.choice(len(_KINDS), size=n, p=_KIND_P)
    kinds = np.array(_KINDS)[kind_idx]
    is_ilr, is_dom, is_bb = kind_idx == 0, kind_idx == 1, kind_idx == 2

    k = np.where(is_ilr, rng.uniform(0.15, 0.30, n),
                 np.where(is_dom, rng.uniform(0.5, 1.2, n), rng.uniform(0.6, 1.0, n)))
    reserve_h = np.where(is_ilr, rng.uniform(15, 24, n),
                         np.where(is_dom, rng.uniform(0, 2, n), 0.0))
    swing = np.where(is_ilr, 0.6, np.where(is_dom, 1.0, 0.4)) * rng.uniform(0.8, 1.2, n)
    setpoint = np.where(is_bb, 4.0, 5.0)
    lower = np.full(n, 2.0)
    upper = np.where(is_bb, 6.0, 8.0)
    door_step = np.where(is_dom, 0.9, 0.6) * rng.uniform(0.7, 1.3, n)
    door_rate_h = np.where(is_dom, 1.2, 2.0) * rng.uniform(0.6, 2.5, n)
    outage_mean_h = rng.uniform(24, 120, n)
    duty_period_h = rng.uniform(0.3, 0.9, n)
    site_offset = rng.uniform(-3.0, 4.0, n)
    # Humidity is mostly the room's, shared by every unit in the region and
    # moving with the season and the time of day, plus a small offset per
    # site. An earlier version gave each unit its own fixed level (35-60 %),
    # which the explanations showed the model using as a fingerprint for
    # "which unit is this" rather than as a symptom. Only door-seal damage
    # now moves one unit's humidity away from its neighbours'.
    humidity_site = rng.uniform(-3.0, 3.0, n)
    # Each unit has its own robustness: expected life of a spell, in days.
    life_days = rng.uniform(90, 420, n) * np.where(is_ilr, 1.25, 1.0)

    # --- spell state ------------------------------------------------------
    def draw_mode(size):
        return rng.choice(len(_MODES), size=size, p=_MODE_P)

    mode = draw_mode(n)
    health = np.ones(n)
    electrical_left_days = rng.exponential(life_days * 1.6)
    therm_sign = np.where(rng.random(n) < 0.7, -1.0, 1.0)
    down_left_h = np.zeros(n)          # >0 while broken
    temp = setpoint + rng.uniform(-swing, swing)
    phase = rng.uniform(0, 1, n)
    powered = np.ones(n, dtype=bool)
    outage_left_h = np.zeros(n)
    to_next_outage_h = rng.exponential(outage_mean_h)
    reserve_left = np.zeros(n)
    door_left = np.zeros(n)

    temps = np.empty((steps, n), dtype=np.float32)
    hums = np.empty((steps, n), dtype=np.float32)
    events: list[dict] = []
    open_breakdown: dict[int, dict] = {}

    day_of_year0 = t0.dayofyear
    for s in range(steps):
        hours = s * dt_h
        local_hour = (hours + 2.0) % 24.0
        doy = day_of_year0 + hours / 24.0
        # Southern hemisphere: warmest in January.
        season = 6.0 * np.cos(2 * np.pi * (doy - 15) / 365.25)
        diurnal = 4.0 * np.sin(2 * np.pi * (local_hour - 9) / 24.0)
        ambient = 24.0 + season + diurnal + site_offset + rng.normal(0, 0.8, n)

        broken = down_left_h > 0
        d = 1.0 - health
        is_m = [mode == j for j in range(len(_MODES))]
        d_comp = np.where(is_m[0], d, 0.0)
        d_seal = np.where(is_m[1], d, 0.0)
        d_therm = np.where(is_m[2], d, 0.0)

        # --- grid power ---------------------------------------------------
        to_next_outage_h -= np.where(powered, dt_h, 0.0)
        start_out = powered & (to_next_outage_h <= 0)
        if start_out.any():
            idx = np.where(start_out)[0]
            powered[idx] = False
            outage_left_h[idx] = rng.lognormal(np.log(3.0), 0.6, idx.size)
            reserve_left[idx] = reserve_h[idx]
        outage_left_h -= np.where(~powered, dt_h, 0.0)
        end_out = (~powered) & (outage_left_h <= 0)
        if end_out.any():
            idx = np.where(end_out)[0]
            powered[idx] = True
            to_next_outage_h[idx] = rng.exponential(outage_mean_h[idx])

        # --- wear (gamma process) -----------------------------------------
        stress = 1.0 + 0.04 * np.clip(ambient - 28.0, 0, None) + 0.6 * end_out
        gradual = ~is_m[3] & ~broken
        shape = 4.0 * dt_h / 24.0
        dec = rng.gamma(shape, (dt_h / 24.0) / (life_days * shape)) * stress
        health = np.where(gradual, health - dec, health)
        electrical_left_days = np.where(is_m[3] & ~broken,
                                        electrical_left_days - dt_h / 24.0,
                                        electrical_left_days)
        fails = ~broken & ((gradual & (health <= 0)) | (is_m[3] & (electrical_left_days <= 0)))
        if fails.any():
            for i in np.where(fails)[0]:
                rec = {"asset_id": ids[i], "occurred_at": t0 + pd.Timedelta(hours=hours),
                       "failure_mode": _MODES[mode[i]], "source": SIM_SOURCE,
                       "restored_at": None}
                events.append(rec)
                open_breakdown[i] = rec
                down_left_h[i] = rng.uniform(24, 144)
            broken = down_left_h > 0

        # --- thermal step -------------------------------------------------
        eff_k = k * (1.0 + 2.5 * d_seal)
        newton = ambient + (temp - ambient) * np.exp(-eff_k * dt_h)
        # Powered and working: duty cycle around a (possibly drifted) target.
        period = duty_period_h * (1.0 + 2.0 * d_comp)
        phase = (phase + dt_h / period) % 1.0
        amp = swing * (1.0 + 1.5 * d_comp)
        target = (setpoint + 3.5 * d_comp ** 2 + 1.0 * d_seal ** 2
                  + therm_sign * 4.5 * d_therm ** 2 + amp * np.sin(2 * np.pi * phase))
        pull = 1.0 - np.exp(-RECOVERY_K_MULTIPLE * k * dt_h * (1.0 - 0.7 * d_comp)
                            * np.maximum(0.2, 1.0 - 0.3 * np.clip(ambient - 30, 0, None) * d_comp))
        cooled = temp + (target - temp) * pull
        # Unpowered: ice reserve first, then Newton.
        hold = np.minimum(reserve_left, dt_h)
        reserve_left = np.where(~powered & ~broken, reserve_left - hold, reserve_left)
        warm_frac = np.where(dt_h > 0, (dt_h - hold) / dt_h, 1.0)
        unpowered = temp + (newton - temp) * warm_frac
        temp = np.where(broken, newton, np.where(powered, cooled, unpowered))

        # Doors in clinic hours, on working or broken units alike.
        clinic = 8.0 <= local_hour < 16.0
        if clinic:
            opened = rng.random(n) < dt_h / door_rate_h
            door_left += np.where(opened, door_step * (1.0 + 1.5 * d_seal), 0.0)
        taken = np.minimum(door_left, door_left * 0.5 + 0.05)
        temp = temp + taken
        door_left -= taken

        temps[s] = temp + rng.normal(0, 0.08, n)
        room_rh = 50.0 - 12.0 * np.cos(2 * np.pi * (doy - 15) / 365.25) \
            - 6.0 * np.sin(2 * np.pi * (local_hour - 9) / 24.0)
        hums[s] = room_rh + humidity_site + 25.0 * d_seal + rng.normal(0, 2.0, n)

        # --- repair -------------------------------------------------------
        down_left_h = np.where(broken, down_left_h - dt_h, down_left_h)
        repaired = broken & (down_left_h <= 0)
        if repaired.any():
            idx = np.where(repaired)[0]
            for i in idx:
                rec = open_breakdown.pop(i, None)
                if rec is not None:
                    rec["restored_at"] = t0 + pd.Timedelta(hours=hours)
            down_left_h[idx] = 0.0
            new_mode = draw_mode(idx.size)
            mode[idx] = new_mode
            health[idx] = rng.uniform(0.85, 1.0, idx.size)
            electrical_left_days[idx] = rng.exponential(life_days[idx] * 1.6)
            therm_sign[idx] = np.where(rng.random(idx.size) < 0.7, -1.0, 1.0)

    times = t0 + pd.to_timedelta(np.arange(steps) * dt_h, unit="h")
    readings = pd.DataFrame({
        # Appliance-major order: each appliance's trace is contiguous, so the
        # injected faults below hit one probe over time, as real faults do.
        "asset_id": np.repeat(ids, steps),
        "measured_at": np.tile(times.values, n),
        "temp_c": temps.T.ravel().astype(float).round(3),
        "humidity_pct": hums.T.ravel().astype(float).round(1),
        "probe_origin": SIM_ORIGIN,
    })
    readings["measured_at"] = pd.to_datetime(readings["measured_at"], utc=True)
    if inject_faults:
        readings = _inject_raw_problems(readings, rng)

    appliances = pd.DataFrame({
        "asset_id": ids, "kind": kinds, "setpoint_c": setpoint, "lower_c": lower,
        "upper_c": upper, "commissioned_at": t0,
        "simulated": True})
    breakdowns = pd.DataFrame(events, columns=["asset_id", "occurred_at", "restored_at",
                                               "failure_mode", "source"])
    return SimulatedFleet(readings=readings, appliances=appliances, breakdowns=breakdowns)


def _inject_raw_problems(df: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """The raw-data faults real probes produce, at low rates."""
    n = len(df)
    df = df.copy()
    # Offline periods: drop ~2% of readings in contiguous chunks.
    keep = np.ones(n, dtype=bool)
    for start in rng.choice(n, size=max(1, n // 4000), replace=False):
        keep[start:start + int(rng.integers(6, 96))] = False
    # Fault codes and broken probes.
    codes = rng.random(n) < 0.0005
    df.loc[codes, "temp_c"] = rng.choice([85.0, -127.0, np.nan], size=int(codes.sum()))
    # Single-sample spikes.
    spikes = rng.random(n) < 0.0005
    df.loc[spikes, "temp_c"] = df.loc[spikes, "temp_c"] + rng.choice([-9.0, 9.0], int(spikes.sum()))
    # Stuck probes: repeat one value for a run.
    temp = df["temp_c"].to_numpy(copy=True)
    for start in rng.choice(n, size=max(1, n // 20000), replace=False):
        temp[start:start + int(rng.integers(14, 40))] = temp[start]
    df["temp_c"] = temp
    # Impossible humidity.
    bad_h = rng.random(n) < 0.0005
    df.loc[bad_h, "humidity_pct"] = 180.0
    df = df[keep]
    # Replays after a reconnect.
    replay = df.sample(frac=0.002, random_state=int(rng.integers(1 << 31)))
    return pd.concat([df, replay], ignore_index=True)


__all__ = ["SIM_ORIGIN", "SIM_SOURCE", "SimulatedFleet", "simulate_fleet"]
