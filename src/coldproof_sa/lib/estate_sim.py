"""A live simulated estate: every appliance behaving like itself, in real time.

## Why this replaces the scripted feed

`app/local_probe_feed.py` plays a scripted scenario at whatever speed you ask
for, which is right for showing one story. It is wrong for showing a system: it
drives one appliance at a time from a fixed curve, so a whole estate on that
feed looks like one fridge copied seven times, and nothing ever happens that the
person running the demonstration did not type.

This module gives each appliance its own behaviour and lets it run. Every unit
gets a generator seeded from its own asset id, so the same fridge behaves the
same way on every run (a demonstration has to be repeatable) while no two
fridges look alike. What each one does comes from its own registered thermal
model, not from a script:

  * powered, the load sits around its setpoint on a compressor duty cycle whose
    amplitude and period are properties of that unit, with sensor noise on top;
  * doors open at a rate set by how busy the site is, each opening a step of
    warm air that then decays away;
  * power fails at a rate set per unit, for a duration drawn from the same cause
    profiles the risk engine uses, so an outage here is the event the engine
    says it is;
  * unpowered, the load warms on its own decay constant AND its own ice reserve,
    which is exactly `FridgeThermalProfile.temp_after`;
  * when power returns, the unit pulls back down to setpoint at a recovery rate,
    because a fridge does not teleport back to 5 degC.

Everything it emits is tagged `local_sim`, which the service reports as a
simulated feed and never as hardware, and the timestamp is wall-clock time
because this runs in real time. Nothing here compresses hours into minutes, so
nothing it produces can teach the digital twin a decay constant no refrigerator
has.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field

import numpy as np

from .storage_risk import FridgeThermalProfile, cause_profile, sample_durations

# Causes drawn when a unit loses power, and how often each one comes up. Load
# reduction is scheduled and short; a distribution fault or a failing appliance
# is neither, and the difference is the point of the cause model.
# Each entry is (cause key, how often it comes up, the duration the cause is
# drawn around in hours). The shape of that duration comes from the cause
# profile itself, which is what makes a fault different from a published window.
OUTAGE_CAUSES = ("load_reduction", "municipal_planned", "distribution_fault",
                 "equipment_failure")
OUTAGE_CAUSE_WEIGHTS = (0.40, 0.20, 0.25, 0.15)
OUTAGE_CAUSE_HOURS = {"load_reduction": 2.0, "municipal_planned": 4.0,
                      "distribution_fault": 4.0, "equipment_failure": 6.0}

# Hours between power interruptions, on average, for a unit of ordinary luck.
# Each appliance is given its own figure around this one.
MEAN_HOURS_BETWEEN_OUTAGES = 36.0
# Hours between door openings during clinic hours.
MEAN_HOURS_BETWEEN_DOOR_OPENINGS = 1.5
# How fast the unit pulls the load back down once power returns, as a multiple
# of its warming constant. Cooling is faster than warming: the compressor is
# working, the gradient is smaller.
RECOVERY_K_MULTIPLE = 1.6


def _seed_for(asset_id: str) -> int:
    return int(hashlib.sha256(asset_id.encode("utf-8")).hexdigest()[:8], 16)


@dataclass
class ApplianceSim:
    """One appliance's own behaviour, advanced in real time."""

    asset_id: str
    profile: FridgeThermalProfile
    sensor_noise_c: float = 0.08
    # Mean hours of SIMULATED time between power interruptions for this unit,
    # before its own luck is applied. Left at the default it is realistic; a
    # demonstration turns it down so the estate has something to show.
    outage_mean_hours: float = MEAN_HOURS_BETWEEN_OUTAGES
    temp_c: float | None = None
    powered: bool = True
    outage_hours_left: float = 0.0
    outage_cause: str | None = None
    hours_to_next_outage: float = 0.0
    door_step_left_c: float = 0.0
    duty_phase: float = 0.0
    # Ice reserve still unspent in the current outage, in hours.
    reserve_left_h: float = 0.0
    readings: int = 0
    rng: np.random.Generator = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self.rng = np.random.default_rng(_seed_for(self.asset_id))
        # Each unit gets its own compressor rhythm, its own luck with the grid
        # and its own traffic at the door.
        self.duty_period_h = float(self.rng.uniform(0.25, 0.9))
        self.duty_phase = float(self.rng.uniform(0.0, 1.0))
        self.outage_rate_h = float(self.outage_mean_hours * self.rng.uniform(0.5, 2.0))
        self.door_rate_h = float(MEAN_HOURS_BETWEEN_DOOR_OPENINGS
                                 * self.rng.uniform(0.6, 3.0))
        if self.temp_c is None:
            self.temp_c = self.profile.setpoint_c + float(
                self.rng.uniform(-self.profile.powered_swing_c,
                                 self.profile.powered_swing_c))
        self.hours_to_next_outage = float(self.rng.exponential(self.outage_rate_h))

    # -- the state machine ------------------------------------------------
    def _start_outage(self, ambient_c: float) -> None:
        cause_key = str(self.rng.choice(OUTAGE_CAUSES, p=OUTAGE_CAUSE_WEIGHTS))
        cause = cause_profile(cause_key)
        hours = float(sample_durations(OUTAGE_CAUSE_HOURS[cause_key], cause,
                                       1, self.rng)[0])
        self.powered = False
        self.outage_cause = cause_key
        self.outage_hours_left = max(0.05, hours)
        # The ice reserve this unit actually has at this ambient, which is the
        # same figure the risk engine would quote for it.
        self.reserve_left_h = self.profile._effective_reserve_hours(
            float(self.temp_c), ambient_c)

    def force_outage(self, ambient_c: float, hours: float | None = None,
                     cause: str | None = None) -> None:
        """Cut the power now. What the demonstration button calls."""
        self._start_outage(ambient_c)
        if cause:
            self.outage_cause = cause
        if hours is not None:
            self.outage_hours_left = max(0.05, float(hours))

    def restore_power(self) -> None:
        self.powered = True
        self.outage_cause = None
        self.outage_hours_left = 0.0
        self.hours_to_next_outage = float(self.rng.exponential(self.outage_rate_h))

    def open_door(self) -> None:
        self.door_step_left_c += self.profile.door_open_step_c

    def step(self, hours: float, ambient_c: float) -> float:
        """Advance by `hours` of real time and return what the probe reads."""
        if hours <= 0:
            return self._reading()
        temp = float(self.temp_c)

        # Power, and how long it stays that way.
        if self.powered:
            self.hours_to_next_outage -= hours
            if self.hours_to_next_outage <= 0:
                self._start_outage(ambient_c)
        if not self.powered:
            self.outage_hours_left -= hours
            if self.outage_hours_left <= 0:
                self.powered = True
                self.outage_cause = None
                self.hours_to_next_outage = float(self.rng.exponential(self.outage_rate_h))

        # Doors. One opening is a step of warm air that then decays away with
        # the load, so a busy clinic reads warmer than a quiet one.
        if self.rng.random() < hours / max(self.door_rate_h, 1e-6):
            self.door_step_left_c += self.profile.door_open_step_c
        if self.door_step_left_c > 0:
            taken = min(self.door_step_left_c, self.door_step_left_c * 0.5 + 0.05)
            temp += taken
            self.door_step_left_c -= taken

        if self.powered:
            # Duty cycle around the setpoint, plus a pull back toward it: a
            # compressor that has just come back on does not jump to setpoint.
            self.duty_phase = (self.duty_phase + hours / max(self.duty_period_h, 1e-6)) % 1.0
            swing = self.profile.powered_swing_c * math.sin(2 * math.pi * self.duty_phase)
            target = self.profile.setpoint_c + swing
            pull = 1.0 - math.exp(-RECOVERY_K_MULTIPLE * self.profile.k_per_hour * hours)
            temp += (target - temp) * pull
        else:
            # The registered thermal model: the ice reserve holds the load for
            # as much of this step as it lasts, and Newton takes the rest. The
            # reserve is a budget that the outage spends, which is exactly how
            # the risk engine treats it.
            hold = min(self.reserve_left_h, hours)
            self.reserve_left_h -= hold
            warming = hours - hold
            if warming > 0:
                temp = ambient_c + (temp - ambient_c) * math.exp(
                    -self.profile.k_per_hour * warming)

        self.temp_c = temp
        self.readings += 1
        return self._reading()

    def _reading(self) -> float:
        return round(float(self.temp_c) + float(self.rng.normal(0.0, self.sensor_noise_c)), 3)

    def as_dict(self) -> dict:
        return {
            "asset_id": self.asset_id,
            "temp_c": None if self.temp_c is None else round(self.temp_c, 2),
            "powered": self.powered,
            "outage_cause": self.outage_cause,
            "outage_hours_left": (None if self.powered
                                  else round(self.outage_hours_left, 2)),
            "hours_to_next_outage": (round(self.hours_to_next_outage, 2)
                                     if self.powered else None),
            "readings": self.readings,
            "duty_period_h": round(self.duty_period_h, 3),
            "mean_hours_between_outages": round(self.outage_rate_h, 1),
        }
