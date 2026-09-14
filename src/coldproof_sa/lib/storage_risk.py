"""Stationary-storage risk engine: will THIS fridge breach during an interruption?

This is the generalisation the pivot turns on. The original engine answered one
question -- "will this truck's route cause a breach" -- by integrating a Newton's
-law-of-cooling state equation along a route. The equation does not care that the
thing it is describing is moving. Substitute a power-interruption window for the
route and the same integrator answers a second, larger question:

    "will the fridge in Ward 3 at Jozini Clinic cross 8 degC before the power
     comes back, and if so, in how many minutes?"

That is worth more than the transport answer, because the stationary leg is where
vaccines actually spend 99% of their life, and because the answer is per-asset:
two fridges in the same clinic, on the same feeder, in the same outage have
different answers, and the difference is the thing nobody currently measures.

The per-asset parameter is `k`, the thermal decay constant (1/hour). It is not
assumed -- `fit_decay_constant` estimates it from the fridge's OWN recorded
warming curve. A full, well-packed fridge with water bottles in the empty space
has a low k and survives for hours; a half-empty fridge with a perished door seal
has a high k and fails in twenty minutes. Same clinic, same outage, opposite
advice.

Design note on scope: `power` here means "the appliance is not cooling". A
national load-shedding stage is one cause and, as of 2026, the least common one;
scheduled municipal maintenance, local feeder load reduction, distribution
faults, and outright compressor failure are the rest. The engine takes an
interruption WINDOW and is indifferent to why -- which is what keeps it useful
now that national load shedding has been suspended for over a year.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

import numpy as np

from .potency import ExposureState, ProductProfile

ABSOLUTE_MIN_K = 1e-6


# ---------------------------------------------------------------------------
# Per-asset thermal profile
# ---------------------------------------------------------------------------
@dataclass
class FridgeThermalProfile:
    """Thermal behaviour of one physical cold-chain appliance.

    `k_per_hour` is the Newton decay constant while unpowered. Indicative values
    from bench measurement on domestic and PQS-rated appliances:

        ~0.10 - 0.25   ice-lined refrigerator (ILR), full, sealed
        ~0.40 - 0.90   domestic fridge, full, good seal
        ~1.20 - 2.50   domestic fridge, near-empty or degraded seal
        ~3.00+         cooler box with exhausted ice packs

    Do not ship these as defaults for a real site. Fit from the asset's own data.
    """

    asset_id: str
    k_per_hour: float = 0.8
    setpoint_c: float = 5.0
    # Compressor duty cycle keeps a powered fridge oscillating around setpoint.
    # This is the HALF-AMPLITUDE of that oscillation, and it is sampled
    # uniformly, not normally: a duty cycle sweeps evenly between its cut-in and
    # cut-out points, it does not cluster at the middle. Modelling it as Gaussian
    # (the obvious shortcut) invents a tail of impossible starting temperatures
    # and inflates the early-breach percentiles.
    powered_swing_c: float = 0.8
    # Each door opening injects warm air. Modelled as an instantaneous step.
    door_open_step_c: float = 0.8

    # Latent-heat reserve, in hours. Newton's law alone is WRONG for any
    # appliance carrying a phase-change mass: an ice-lined refrigerator or a
    # cooler box packed with conditioned ice packs holds near-constant
    # temperature while its ice melts, because the latent heat of fusion absorbs
    # the incoming energy at constant temperature. WHO PQS rates ILRs by
    # "holdover time" for precisely this reason, and a single exponential
    # underestimates it by an order of magnitude.
    #
    # Modelled first-order: the load holds at its starting temperature for
    # `latent_reserve_hours` (scaled by how hard the ambient is pushing), then
    # decays Newtonially once the reserve is spent. Crude, but correct in kind,
    # and the reserve is itself fittable from observed holdover.
    #   0.0        domestic fridge, no ice mass
    #   ~2 - 4     fridge with water bottles / frozen packs in the empty space
    #   ~18 - 24   WHO PQS ice-lined refrigerator at 43 degC ambient
    latent_reserve_hours: float = 0.0
    # Ambient at which `latent_reserve_hours` was measured or is quoted. The
    # reserve shortens as ambient rises, because melt rate scales with the
    # temperature gradient driving heat in.
    latent_reference_ambient_c: float = 43.0

    fitted_from_samples: int = 0
    fit_r_squared: float | None = None

    def __post_init__(self) -> None:
        if self.k_per_hour <= 0:
            raise ValueError("k_per_hour must be positive")
        if self.latent_reserve_hours < 0:
            raise ValueError("latent_reserve_hours must be non-negative")

    # --- forward model -------------------------------------------------
    def _effective_reserve_hours(self, start_c: float, ambient_c: float) -> float:
        """Holdover actually available at this ambient.

        Melt rate is proportional to the driving temperature difference, so the
        reserve scales inversely with (ambient - load). Quoted at the reference
        ambient; longer in a cool room, shorter in a hot one.
        """
        if self.latent_reserve_hours <= 0:
            return 0.0
        gradient = max(1.0, ambient_c - start_c)
        ref_gradient = max(1.0, self.latent_reference_ambient_c - start_c)
        return self.latent_reserve_hours * (ref_gradient / gradient)

    def temp_after(self, start_c: float, ambient_c: float, hours: float) -> float:
        """Temperature after `hours` unpowered.

        Phase-change hold first (if any), then Newton's law of cooling.
        """
        reserve = self._effective_reserve_hours(start_c, ambient_c)
        if hours <= reserve:
            return start_c
        decay_hours = hours - reserve
        return ambient_c + (start_c - ambient_c) * math.exp(-self.k_per_hour * decay_hours)

    def time_to_threshold_hours(
        self, start_c: float, ambient_c: float, threshold_c: float
    ) -> float | None:
        """Hours until the load crosses `threshold_c`, or None if it never does.

        Closed form -- no stepping, so this is cheap enough to recompute for
        every fridge in a province on every telemetry tick.
        """
        if start_c >= threshold_c:
            return 0.0
        if ambient_c <= threshold_c:
            # The room is cooler than the threshold; the load asymptotes below it
            # and never breaches, however long the power stays off.
            return None
        ratio = (threshold_c - ambient_c) / (start_c - ambient_c)
        if ratio <= 0:
            return None
        return self._effective_reserve_hours(start_c, ambient_c) + (
            -math.log(ratio) / self.k_per_hour
        )

    # --- inverse model (the learning step) ------------------------------
    @classmethod
    def fit_decay_constant(
        cls,
        asset_id: str,
        temps_c: Sequence[float],
        interval_hours: float,
        ambient_c: float,
        setpoint_c: float = 5.0,
    ) -> "FridgeThermalProfile":
        """Estimate `k` from an observed unpowered warming trace.

        Linearises Newton's law -- ln((T_t - T_amb)/(T_0 - T_amb)) = -k*t -- and
        fits the slope by least squares through the origin. Returns the profile
        with the fit's R^2 attached so a poor fit can be rejected rather than
        silently trusted.

        This runs on every real outage the site experiences, so each appliance's
        parameter improves with use and a degrading door seal shows up as a
        rising k before it shows up as a spoiled batch. That drift signal is the
        preventive-maintenance product hiding inside the monitoring product.
        """
        temps = np.asarray(temps_c, dtype=float)
        if temps.size < 4:
            raise ValueError("need at least 4 samples to fit a decay constant")
        t0 = float(temps[0])
        if ambient_c <= t0:
            raise ValueError("ambient must exceed the starting temperature to fit warming")

        t_hours = np.arange(temps.size, dtype=float) * float(interval_hours)
        gap = ambient_c - temps
        # Drop samples that have reached ambient (log undefined / noise-dominated).
        usable = gap > 1e-6
        if usable.sum() < 4:
            raise ValueError("trace reaches ambient too quickly to fit")

        y = np.log(gap[usable] / (ambient_c - t0))
        x = t_hours[usable]

        # Least squares through the origin: slope = sum(xy)/sum(x^2)
        denom = float(np.sum(x * x))
        slope = float(np.sum(x * y)) / denom if denom > 0 else 0.0
        k = max(ABSOLUTE_MIN_K, -slope)

        resid = y - slope * x
        ss_res = float(np.sum(resid**2))
        ss_tot = float(np.sum((y - y.mean()) ** 2))
        r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else None

        return cls(
            asset_id=asset_id,
            k_per_hour=k,
            setpoint_c=setpoint_c,
            fitted_from_samples=int(temps.size),
            fit_r_squared=r2,
        )


# ---------------------------------------------------------------------------
# Interruption windows
# ---------------------------------------------------------------------------
@dataclass
class InterruptionWindow:
    """A period during which an appliance is expected to be without cooling.

    `source` records provenance and materially changes how the duration should be
    treated. Scheduled sources have tight duration variance; unplanned ones are
    heavy-tailed and are where the residual risk now lives.
    """

    start_iso: str
    expected_hours: float
    source: str = "unknown"  # load_reduction | municipal_planned | fault | equipment
    duration_std_hours: float = 0.25
    scheduled: bool = True


# ---------------------------------------------------------------------------
# Monte Carlo over an interruption
# ---------------------------------------------------------------------------
def simulate_storage_interruption(
    fridge: FridgeThermalProfile,
    window: InterruptionWindow,
    product: ProductProfile,
    ambient_mean_c: float,
    ambient_std_c: float = 2.5,
    start_temp_mean_c: float | None = None,
    start_temp_swing_c: float | None = None,
    door_openings_lambda: float = 0.0,
    trials: int = 2000,
    seed: int = 42,
    dt_hours: float = 0.05,
) -> dict:
    """Probability that a stored load breaches during one interruption window.

    Reuses the same Monte-Carlo shape as the transport engine -- sample the
    uncertain inputs, integrate the state equation, summarise the distribution --
    so the two risk surfaces are directly comparable and one codebase maintains
    both.

    Returns breach probability, the time-to-breach distribution, and the potency
    consequence via the pharmaceutical model rather than a bare temperature.
    """
    rng = np.random.default_rng(seed)

    start_mean = fridge.setpoint_c if start_temp_mean_c is None else start_temp_mean_c
    swing = fridge.powered_swing_c if start_temp_swing_c is None else start_temp_swing_c

    upper = product.target_max_c
    lower = product.target_min_c

    breaches = 0
    freeze_events = 0
    minutes_to_breach: list[float] = []
    peak_temps = np.empty(trials)
    budget_used = np.empty(trials)

    for i in range(trials):
        ambient = float(rng.normal(ambient_mean_c, ambient_std_c))
        start = float(rng.uniform(start_mean - swing, start_mean + swing))
        duration = max(0.0, float(rng.normal(window.expected_hours, window.duration_std_hours)))
        n_doors = int(rng.poisson(door_openings_lambda)) if door_openings_lambda > 0 else 0
        door_times = sorted(rng.uniform(0.0, duration, size=n_doors)) if n_doors else []

        state = ExposureState(product=product)
        temp = start
        peak = temp
        elapsed = 0.0
        breach_at: float | None = None
        next_door = 0

        # Latent reserve is a budget that depletes as the episode runs; it cannot
        # be re-evaluated per step against dt (that would make it never expire).
        reserve_left = fridge._effective_reserve_hours(temp, ambient)

        steps = max(1, int(duration / dt_hours))
        for _ in range(steps):
            # Door openings land as instantaneous steps at their sampled times.
            while next_door < len(door_times) and door_times[next_door] <= elapsed:
                temp += fridge.door_open_step_c
                # Warm air ingress melts ice: a door opening costs reserve too.
                reserve_left = max(0.0, reserve_left - 0.25)
                next_door += 1

            if reserve_left > 0.0:
                reserve_left -= dt_hours          # phase-change hold
            else:
                temp = ambient + (temp - ambient) * math.exp(
                    -fridge.k_per_hour * dt_hours
                )
            elapsed += dt_hours
            peak = max(peak, temp)
            state.observe(temp, dt_hours)

            if breach_at is None and (temp > upper or temp < lower):
                breach_at = elapsed

        peak_temps[i] = peak
        budget_used[i] = state.vvm_budget_used_fraction or 0.0
        if state.freeze_event:
            freeze_events += 1
        if breach_at is not None:
            breaches += 1
            minutes_to_breach.append(breach_at * 60.0)

    # Deterministic headline figure for the nurse-facing view: expected minutes
    # of safe margin at the mean ambient and mean starting temperature.
    margin_h = fridge.time_to_threshold_hours(start_mean, ambient_mean_c, upper)

    mtb = np.asarray(minutes_to_breach) if minutes_to_breach else np.asarray([])
    return {
        "asset_id": fridge.asset_id,
        "product": product.name,
        "window": {
            "start": window.start_iso,
            "expected_hours": window.expected_hours,
            "source": window.source,
            "scheduled": window.scheduled,
        },
        "trials": trials,
        "prob_breach": round(breaches / trials, 4),
        "prob_freeze": round(freeze_events / trials, 4),
        "safe_margin_minutes": None if margin_h is None else round(margin_h * 60.0, 1),
        "p05_minutes_to_breach": (
            round(float(np.percentile(mtb, 5)), 1) if mtb.size else None
        ),
        "median_minutes_to_breach": (
            round(float(np.median(mtb)), 1) if mtb.size else None
        ),
        "mean_peak_temp_c": round(float(peak_temps.mean()), 2),
        "p95_peak_temp_c": round(float(np.percentile(peak_temps, 95)), 2),
        "mean_vvm_budget_consumed": round(float(budget_used.mean()), 5),
        "k_per_hour": round(fridge.k_per_hour, 4),
        "k_fit_r_squared": fridge.fit_r_squared,
    }


# ---------------------------------------------------------------------------
# Triage across a facility or district
# ---------------------------------------------------------------------------
def triage_assets(results: Sequence[dict], breach_threshold: float = 0.15) -> list[dict]:
    """Rank assessed assets so scarce intervention capacity goes where it counts.

    This is the Track 2 output proper. A district pharmacist with one generator,
    one cooler box and four hours does not need forty temperature readings; they
    need to know which three fridges to move stock out of, in what order, and how
    long they have. Ranking is by urgency (least remaining margin first), with
    breach probability breaking ties.
    """
    def sort_key(r: dict):
        # Rank on the deterministic central-case margin, not the 5th percentile.
        # The percentile is noisy at practical trial counts and is not the number
        # a pharmacist can sanity-check against the clock on the wall; the worst
        # case breaks ties. Assets that never breach sort last.
        margin = r.get("safe_margin_minutes")
        worst = r.get("p05_minutes_to_breach")
        return (
            margin if margin is not None else float("inf"),
            worst if worst is not None else float("inf"),
            -r.get("prob_breach", 0.0),
        )

    ranked = sorted(results, key=sort_key)
    out = []
    for rank, r in enumerate(ranked, start=1):
        prob = r.get("prob_breach", 0.0)
        margin = r.get("safe_margin_minutes")
        window_minutes = float(r.get("window", {}).get("expected_hours", 0.0)) * 60.0

        if margin is None or prob < breach_threshold:
            action = "monitor" if prob > 0 else "no_action"
        elif margin >= window_minutes:
            # Survives the window on its own thermal mass.
            action = "monitor"
        elif margin <= 30:
            action = "evacuate_stock_now"
        elif margin <= 90:
            action = "stage_backup_cooling"
        else:
            action = "prepare_contingency"

        out.append(
            {
                "rank": rank,
                "asset_id": r["asset_id"],
                "prob_breach": prob,
                "minutes_available": margin,
                "window_minutes": round(window_minutes),
                "recommended_action": action,
                "product": r.get("product"),
            }
        )
    return out
