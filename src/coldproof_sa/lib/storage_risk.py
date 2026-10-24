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

Design note on scope: `power` here means "the appliance is not cooling", from
whatever cause. National load shedding has not been implemented in South Africa
since 16 May 2025, so grid-scale generation shortfall is no longer the main
threat; Eskom's targeted LOAD REDUCTION in overloaded distribution areas,
municipal maintenance, local distribution faults and outright compressor
failure are.

The engine therefore takes an interruption window rather than a load-shedding
stage. It is *not*, however, indifferent to the cause: the cause determines the
SHAPE of the duration distribution, which is the one thing that decides how much
of the risk sits in the tail. A published four-hour load-reduction window and a
"probably about four hours" distribution fault are the same expectation and
completely different risks. See `InterruptionCause` below -- getting this wrong
is what made the cause selector cosmetic in earlier revisions.
"""
from __future__ import annotations

import math
import secrets
from dataclasses import dataclass, replace
from typing import Sequence

import numpy as np

from .potency import ExposureState, ProductProfile

# Below some ambient the gradient stops being the limiting factor and the
# unit's own insulation does, so extrapolating the reserve ratio without a bound
# claims days of holdover in a cool room. Four times the rated figure, the same
# bound the transport engine uses, so the fridge, the twin and the cooler box
# scale their ice reserve identically.
LATENT_RESERVE_MAX_MULTIPLE = 4.0
# Each door opening lets in warm air that melts ice. Hours of latent reserve one
# opening costs in the Monte Carlo. Indicative, and named so it can be found.
DOOR_OPENING_RESERVE_COST_HOURS = 0.25


def scaled_reserve_hours(rated_hours: float, reference_ambient_c: float,
                         load_c: float, ambient_c: float) -> float:
    """Latent holdover at this ambient from a rating at `reference_ambient_c`.

    Melt rate scales with the gradient driving heat in, so the reserve scales
    inversely with (ambient - load), bounded above by
    `LATENT_RESERVE_MAX_MULTIPLE` times the rating.
    """
    if rated_hours <= 0:
        return 0.0
    gradient = max(1.0, float(ambient_c) - float(load_c))
    ref_gradient = max(1.0, float(reference_ambient_c) - float(load_c))
    return min(rated_hours * (ref_gradient / gradient),
               rated_hours * LATENT_RESERVE_MAX_MULTIPLE)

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

    # --- the appliance's OWN alarm thresholds ---------------------------
    # What this physical unit is set to alarm at, which is not the same thing as
    # what the product tolerates. Both matter and they are different facts:
    #
    #   The PRODUCT window is clinical and comes from the manufacturer's
    #   stability data. It decides whether a dose is still a dose.
    #
    #   The APPLIANCE thresholds are operational and come from how this unit is
    #   commissioned. A site may run a fridge at 3-7 degC to hold a margin
    #   inside the 2-8 degC label, or may be using a freezer whose band does not
    #   overlap a 2-8 degC product at all.
    #
    # Leave them None to be governed by the product window alone. When both are
    # present the TIGHTER bound governs, which is safe in both directions: a
    # site can warn itself earlier than the label requires, and cannot loosen a
    # clinical limit by mis-commissioning a thermostat. `effective_limits`
    # reports which bound won, so a recommendation can always be traced to the
    # thing that produced it.
    alarm_min_c: float | None = None
    alarm_max_c: float | None = None
    # Free text from commissioning: "PQS E003/003, ILR, 2019", "domestic
    # chest fridge, ward 3". Not used in any calculation.
    appliance_model: str = ""

    fitted_from_samples: int = 0
    fit_r_squared: float | None = None

    def __post_init__(self) -> None:
        if self.k_per_hour <= 0:
            raise ValueError("k_per_hour must be positive")
        if self.latent_reserve_hours < 0:
            raise ValueError("latent_reserve_hours must be non-negative")
        if (self.alarm_min_c is not None and self.alarm_max_c is not None
                and self.alarm_min_c >= self.alarm_max_c):
            raise ValueError(
                "alarm_min_c (%.2f) must be below alarm_max_c (%.2f)"
                % (self.alarm_min_c, self.alarm_max_c))

    @property
    def alarm_band_c(self) -> tuple[float | None, float | None]:
        return (self.alarm_min_c, self.alarm_max_c)

    # --- forward model -------------------------------------------------
    def _effective_reserve_hours(self, start_c: float, ambient_c: float) -> float:
        """Holdover actually available at this ambient.

        Melt rate is proportional to the driving temperature difference, so the
        reserve scales inversely with (ambient - load). Quoted at the reference
        ambient; longer in a cool room, shorter in a hot one.
        """
        return scaled_reserve_hours(self.latent_reserve_hours,
                                    self.latent_reference_ambient_c,
                                    start_c, ambient_c)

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
# Where the breach limits come from
# ---------------------------------------------------------------------------
def effective_limits(fridge: FridgeThermalProfile, product) -> dict:
    """The temperatures at which THIS load in THIS appliance is in breach.

    The tighter of the product's label window and the appliance's own alarm
    band, with the source of each bound named. Naming the source is the point:
    "you have 40 minutes" is a different instruction depending on whether the
    clock is running against a clinical limit or against a thermostat somebody
    set by hand, and an operator is entitled to know which.
    """
    product_min = float(getattr(product, "target_min_c", 2.0))
    product_max = float(getattr(product, "target_max_c", 8.0))

    lower, lower_source = product_min, "product label"
    upper, upper_source = product_max, "product label"

    if fridge.alarm_min_c is not None and fridge.alarm_min_c > lower:
        lower, lower_source = float(fridge.alarm_min_c), "appliance alarm"
    if fridge.alarm_max_c is not None and fridge.alarm_max_c < upper:
        upper, upper_source = float(fridge.alarm_max_c), "appliance alarm"

    return {
        "lower_c": lower, "upper_c": upper,
        "lower_source": lower_source, "upper_source": upper_source,
        "product_window_c": [product_min, product_max],
        "appliance_alarm_band_c": [fridge.alarm_min_c, fridge.alarm_max_c],
    }


def appliance_compatibility(fridge: FridgeThermalProfile, product) -> dict:
    """Can this appliance hold this product at all?

    A check worth running at registration rather than discovering during an
    outage. The failure it catches is an appliance whose alarm band does not
    overlap the product's window -- a 2-8 degC vaccine assigned to a -25 to
    -15 degC freezer, say. Nothing downstream would notice: the engine would
    dutifully compute a breach probability of 1.0 and call it a very urgent
    fridge, when the actual finding is that the stock is in the wrong appliance.
    """
    findings: list[str] = []
    product_min = float(getattr(product, "target_min_c", 2.0))
    product_max = float(getattr(product, "target_max_c", 8.0))
    label = getattr(product, "label", getattr(product, "name", "this product"))
    lo, hi = fridge.alarm_min_c, fridge.alarm_max_c

    status = "ok"
    if lo is not None and hi is not None:
        if hi < product_min or lo > product_max:
            status = "incompatible"
            findings.append(
                f"This appliance is commissioned for {lo:g} to {hi:g} degC and "
                f"{label} must be held at {product_min:g} to {product_max:g} "
                f"degC. The two bands do not overlap at all, so the stock is in "
                f"the wrong appliance -- no amount of monitoring fixes that.")
        elif lo < product_min or hi > product_max:
            status = "wider_than_label"
            findings.append(
                f"The appliance may alarm as late as {hi:g} degC / as low as "
                f"{lo:g} degC, which is outside {label}'s "
                f"{product_min:g}-{product_max:g} degC window. The label bound "
                f"governs the verdict, so the appliance can sit in breach "
                f"without sounding its own alarm. Tighten the thermostat.")

    if getattr(product, "freeze_sensitive", False):
        if lo is not None and lo <= float(getattr(product, "freeze_point_c", -0.5)):
            # Not merely "wider than the label". An appliance permitted to go
            # below a freeze-sensitive product's freeze point can destroy the
            # stock without ever sounding its own alarm, and no amount of
            # monitoring recovers an aggregated adjuvant. This is the stronger
            # finding and it overrides whatever was set above.
            status = "incompatible"
            findings.append(
                f"{label} is destroyed irreversibly by freezing and this "
                f"appliance is allowed down to {lo:g} degC. A vial monitor will "
                f"show nothing when it happens.")

    if lo is None and hi is None:
        findings.append(
            "No alarm thresholds recorded for this appliance, so the product "
            "label alone governs. Record them at registration: they are what "
            "lets the system tell a device fault from a product risk.")

    return {"status": status, "findings": findings,
            "limits": effective_limits(fridge, product)}


# ---------------------------------------------------------------------------
# Interruption windows
# ---------------------------------------------------------------------------
@dataclass
class InterruptionCause:
    """How an interruption's DURATION behaves, given what caused it.

    This type exists because of a real defect. For several revisions the cause
    was carried as a bare string and entered the physics only through a boolean
    `scheduled` flag, which set a standard deviation. The consequence: choosing
    "load reduction" or "municipal maintenance" produced bit-identical output,
    and so did "distribution fault" or "equipment failure". A user changing the
    cause saw nothing change and reasonably concluded the simulation was not
    recalculating. It was; there was simply nothing to recalculate.

    The cause matters because the expectation is the least interesting thing
    about an outage. A published load-reduction window of four hours is four
    hours give or take twenty minutes. A distribution fault "expected to take
    about four hours" has a long right tail -- a crew has to be dispatched, the
    fault has to be found, and a third of the time it takes twice as long. Those
    two produce the same mean and very different probabilities of breach,
    because breach is a threshold-crossing event and threshold crossings live in
    the tail.

    Fields
    ------
    duration_shape
        ``"normal"`` for a duration that is announced in advance and therefore
        symmetric about its stated length. ``"lognormal"`` for anything
        unplanned: repair times are multiplicative processes and are strongly
        right-skewed, never symmetric. A normal distribution on an unplanned
        outage both invents impossible negative durations (which then have to be
        clipped at zero, distorting the low end) and truncates the long tail
        that carries the actual risk.
    dispersion
        For ``"normal"``: the standard deviation in hours. For
        ``"lognormal"``: the standard deviation of the natural log of the
        duration, so `expected_hours` is the MEDIAN and the mean sits above it.
    cooling_returns
        Whether cooling resumes when the window closes. False for equipment
        failure: a dead compressor does not come back when the power does, so
        `expected_hours` there means "hours until someone intervenes", not
        "hours until supply is restored". Recorded so the recommendation can say
        which of those two it is; it does not change the integration, which runs
        only to the end of the window either way.

    Dispersion values are judgement calibrated against published outage
    statistics, not measurements of a specific network. They are configuration,
    they are stated here in one place rather than scattered through the engine,
    and they should be refitted from a district's own outage log once there is
    one. `provenance` on every result records which profile was used.
    """

    key: str
    label: str
    duration_shape: str            # "normal" | "lognormal"
    dispersion: float
    cooling_returns: bool
    scheduled: bool
    guidance: str


INTERRUPTION_CAUSES: dict[str, InterruptionCause] = {
    "load_reduction": InterruptionCause(
        key="load_reduction",
        label="Eskom load reduction (published window)",
        duration_shape="normal", dispersion=0.20,
        cooling_returns=True, scheduled=True,
        guidance="Published in advance and adhered to closely, so the duration "
                 "is near its stated length. Pre-cool and pre-freeze packs "
                 "before the window opens -- the whole risk is known hours "
                 "ahead and is the cheapest of all of these to plan around."),
    "municipal_planned": InterruptionCause(
        key="municipal_planned",
        label="Planned municipal maintenance",
        duration_shape="lognormal", dispersion=0.30,
        cooling_returns=True, scheduled=True,
        guidance="Notified in advance but routinely overruns, so the stated "
                 "duration is a median rather than a bound. Plan for the "
                 "95th percentile shown, not the expectation."),
    "distribution_fault": InterruptionCause(
        key="distribution_fault",
        label="Unplanned distribution fault",
        duration_shape="lognormal", dispersion=0.65,
        cooling_returns=True, scheduled=False,
        guidance="No warning, and restoration depends on fault-finding and "
                 "crew availability, so the duration is strongly right-skewed. "
                 "This is where most residual cold-chain risk now sits, and it "
                 "is the case that justifies holding backup cooling ready "
                 "rather than sourcing it on the day."),
    "equipment_failure": InterruptionCause(
        key="equipment_failure",
        label="Appliance / compressor failure",
        duration_shape="lognormal", dispersion=0.95,
        cooling_returns=False, scheduled=False,
        guidance="The appliance itself has failed, so cooling does NOT resume "
                 "when grid power does. The duration here is time-to-"
                 "intervention -- a technician, or a decision to move the "
                 "stock -- and it is the longest-tailed of the four. Evacuating "
                 "stock is usually the correct first action rather than the "
                 "fallback, because waiting has no upside."),
}

DEFAULT_CAUSE = InterruptionCause(
    key="unknown", label="Unspecified interruption",
    duration_shape="lognormal", dispersion=0.50,
    cooling_returns=True, scheduled=False,
    guidance="Cause not stated. Treated as unplanned with moderate dispersion, "
             "which is the conservative reading: naming the cause narrows the "
             "distribution and usually lowers the risk.")


def cause_profile(key: str | None) -> InterruptionCause:
    """Look up a cause. An unrecognised cause is UNKNOWN, never assumed benign."""
    if not key:
        return DEFAULT_CAUSE
    return INTERRUPTION_CAUSES.get(str(key).strip().lower(), DEFAULT_CAUSE)


RNG_NAME = "NumPy PCG64"


def fresh_seed() -> int:
    """A new 63-bit seed from the operating system's secure random source."""
    return secrets.randbits(63)


def sample_durations(
    expected_hours: float,
    cause: InterruptionCause,
    trials: int,
    rng,
) -> "np.ndarray":
    """Draw `trials` interruption durations for this cause.

    Drawn as one vector rather than per-trial so the duration distribution can
    be reported alongside the risk. An operator who changes the cause and sees
    the p95 duration move can tell that the model responded; that visibility is
    the difference between a working control and a decorative one.
    """
    expected_hours = max(1e-6, float(expected_hours))
    if cause.duration_shape == "normal":
        draws = rng.normal(expected_hours, cause.dispersion, size=trials)
        # A published window can run short but not negative.
        return np.clip(draws, 0.0, None)
    # Lognormal about the stated duration as MEDIAN.
    return expected_hours * np.exp(rng.normal(0.0, cause.dispersion, size=trials))


def sample_trial_inputs(rng, trials: int, ambient_mean_c: float, ambient_std_c: float,
                        start_mean_c: float, start_swing_c: float,
                        door_openings_lambda: float, durations) -> dict:
    """Every random input of a Monte Carlo run except the durations, drawn at once.

    What each one is, and why it has the distribution it has:

    * ambient_c ~ Normal(mean, sd). The room or outdoor temperature over the
      interruption: the forecast or observed mean, with forecast-sized error.
    * start_c ~ Uniform(mean - swing, mean + swing). Where in its compressor
      cycle the load is when power goes: a thermostat cycles the temperature
      between cut-in and cut-out at a roughly constant rate (a triangle wave),
      and a time chosen at random on a triangle wave is uniformly distributed.
    * door openings: the count is Poisson(lambda) (independent openings at a
      constant rate), and given the count, the opening times are independent
      and uniform over the interruption, which is exactly a homogeneous Poisson
      process.

    Drawn as vectors so their distributions can be tested directly
    (tests/test_simulation_randomness.py) and reported.
    """
    ambient = rng.normal(ambient_mean_c, ambient_std_c, size=trials)
    start = rng.uniform(start_mean_c - start_swing_c, start_mean_c + start_swing_c, size=trials)
    if door_openings_lambda > 0:
        counts = rng.poisson(door_openings_lambda, size=trials)
    else:
        counts = np.zeros(trials, dtype=int)
    door_times = [sorted(rng.uniform(0.0, float(durations[i]), size=int(counts[i])))
                  if counts[i] else [] for i in range(trials)]
    return {"ambient_c": ambient, "start_c": start, "door_counts": counts,
            "door_times_h": door_times}


@dataclass
class InterruptionWindow:
    """A period during which an appliance is expected to be without cooling.

    `source` names the cause, and the cause is not cosmetic: it selects an
    `InterruptionCause` profile that sets the shape and dispersion of the
    duration distribution. See `InterruptionCause`.

    `expected_hours` is the MEDIAN duration for an unplanned cause and the
    stated window length for a scheduled one.
    """

    start_iso: str
    expected_hours: float
    source: str = "unknown"  # see INTERRUPTION_CAUSES
    duration_std_hours: float | None = None   # legacy override; normal shape only
    scheduled: bool | None = None             # derived from the cause when None

    @property
    def cause(self) -> InterruptionCause:
        """The duration model this window's cause implies."""
        profile = cause_profile(self.source)
        # An explicit legacy std overrides the profile's dispersion and forces
        # the symmetric shape, so older callers keep their exact behaviour.
        if self.duration_std_hours is not None:
            return replace(profile, duration_shape="normal",
                           dispersion=float(self.duration_std_hours))
        return profile

    @property
    def is_scheduled(self) -> bool:
        return self.cause.scheduled if self.scheduled is None else bool(self.scheduled)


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
    seed: int | None = None,
    dt_hours: float = 0.05,
) -> dict:
    """Probability that a stored load breaches during one interruption window.

    Reuses the same Monte-Carlo shape as the transport engine -- sample the
    uncertain inputs, integrate the state equation, summarise the distribution --
    so the two risk surfaces are directly comparable and one codebase maintains
    both.

    Returns breach probability, the time-to-breach distribution, and the potency
    consequence via the pharmaceutical model rather than a bare temperature.

    Randomness: NumPy's PCG64 generator. With ``seed=None`` (the default) every
    call draws a FRESH seed from the operating system's secure random source,
    so two runs never share their random numbers; the seed is returned in the
    result so any run can be repeated exactly by passing it back. Pipelines and
    the validation suite pass a fixed seed on purpose, because evidence has to
    be reproducible.
    """
    if seed is None:
        seed = fresh_seed()
    rng = np.random.default_rng(seed)

    # The duration distribution comes from the CAUSE, and is drawn as one vector
    # so it can be summarised in the result. This is what makes the cause
    # selector functional rather than a label.
    cause = window.cause
    durations = sample_durations(window.expected_hours, cause, trials, rng)

    start_mean = fridge.setpoint_c if start_temp_mean_c is None else start_temp_mean_c
    swing = fridge.powered_swing_c if start_temp_swing_c is None else start_temp_swing_c

    # The tighter of the product label and this appliance's own alarm band.
    limits = effective_limits(fridge, product)
    upper = limits["upper_c"]
    lower = limits["lower_c"]

    breaches = 0
    freeze_events = 0
    minutes_to_breach: list[float] = []
    peak_temps = np.empty(trials)
    budget_used = np.empty(trials)

    inputs = sample_trial_inputs(rng, trials, ambient_mean_c, ambient_std_c,
                                 start_mean, swing, door_openings_lambda, durations)
    for i in range(trials):
        ambient = float(inputs["ambient_c"][i])
        start = float(inputs["start_c"][i])
        duration = float(durations[i])
        door_times = inputs["door_times_h"][i]

        state = ExposureState(product=product)
        temp = start
        peak = temp
        elapsed = 0.0
        breach_at: float | None = None
        next_door = 0

        # Latent reserve is a budget that depletes as the episode runs; it cannot
        # be re-evaluated per step against dt (that would make it never expire).
        reserve_left = fridge._effective_reserve_hours(temp, ambient)

        # Whole steps plus an exact final partial step, so a window shorter
        # than one step (or not a multiple of it) is simulated for its real
        # length.
        n_full = int(duration // dt_hours)
        step_lengths = [dt_hours] * n_full
        remainder = duration - n_full * dt_hours
        if remainder > 1e-9 or not step_lengths:
            step_lengths.append(max(remainder, 1e-9))
        # A start already below the lower limit is the appliance's condition
        # before the outage, not something the outage did. Only a crossing
        # from inside the band is a breach.
        started_below = start < lower
        for dt in step_lengths:
            # Door openings land as instantaneous steps at their sampled times.
            while next_door < len(door_times) and door_times[next_door] <= elapsed:
                temp += fridge.door_open_step_c
                # Warm air ingress melts ice: a door opening costs reserve too.
                reserve_left = max(0.0, reserve_left - DOOR_OPENING_RESERVE_COST_HOURS)
                next_door += 1

            # The reserve holds the load for as much of this step as it lasts,
            # and Newtonian warming runs for the rest of it.
            hold = min(reserve_left, dt)
            reserve_left -= hold
            warm = dt - hold
            if warm > 0:
                temp = ambient + (temp - ambient) * math.exp(-fridge.k_per_hour * warm)
            elapsed += dt
            peak = max(peak, temp)
            state.observe(temp, dt)

            if breach_at is None:
                if temp > upper or (temp < lower and not started_below):
                    breach_at = elapsed
            if started_below and temp >= lower:
                started_below = False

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
            "scheduled": window.is_scheduled,
            # The duration model actually used, and the duration distribution it
            # produced. Reported so that changing the cause is VISIBLE: these
            # move even when the deterministic margin cannot.
            "cause": {
                "key": cause.key,
                "label": cause.label,
                "duration_shape": cause.duration_shape,
                "dispersion": cause.dispersion,
                "cooling_returns": cause.cooling_returns,
                "guidance": cause.guidance,
            },
            "duration_hours_p50": round(float(np.percentile(durations, 50)), 2),
            "duration_hours_p95": round(float(np.percentile(durations, 95)), 2),
            "duration_hours_mean": round(float(durations.mean()), 2),
        },
        # Which numbers the breach was judged against, and where each came
        # from. "40 minutes of margin" means something different against a
        # clinical limit than against a thermostat setting.
        "limits": limits,
        "trials": trials,
        "seed": int(seed),
        "rng": RNG_NAME,
        # Monte Carlo error of the breach probability (binomial standard
        # error), so a difference between two runs can be judged against it.
        "prob_breach_se": round(math.sqrt(max(breaches / trials * (1 - breaches / trials), 0.0)
                                          / trials), 4),
        "prob_breach": round(breaches / trials, 4),
        "prob_freeze": round(freeze_events / trials, 4),
        # Share of trials in which the load NEVER crossed a limit. The
        # time-to-breach percentiles below are conditional on breaching, and
        # quoting them without this number overstates them badly at low breach
        # rates: a 5th-percentile time-to-breach drawn from 2% of trials is a
        # statement about that 2%, not about the appliance.
        "no_breach_fraction": round(1.0 - breaches / trials, 4),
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
        # Severity in the tail, reported next to likelihood on purpose.
        #
        # Read these two together or you will misread the model. At the same
        # stated duration, a heavy-tailed cause can have a LOWER breach
        # probability than a published window and a much WORSE outcome when it
        # does breach. That is not a defect, it is the arithmetic of a skewed
        # distribution: half of all faults are restored sooner than the median,
        # so fewer trials cross the limit at all -- but the ones that do run far
        # longer and end far hotter. A published four-hour window, by contrast,
        # lasts four hours essentially every time, so it breaches almost always
        # and lands in the same place each time.
        #
        # Likelihood is `prob_breach`. Severity is these. A triage decision
        # needs both, which is why neither is offered alone.
        "p95_vvm_budget_consumed": round(float(np.percentile(budget_used, 95)), 5),
        "p99_peak_temp_c": round(float(np.percentile(peak_temps, 99)), 2),
        "k_per_hour": round(fridge.k_per_hour, 4),
        "k_fit_r_squared": fridge.fit_r_squared,
    }


# ---------------------------------------------------------------------------
# Triage across a facility or district
# ---------------------------------------------------------------------------
def planning_horizon_minutes(result: dict) -> float:
    """The duration an operator should plan against, in minutes.

    Not the stated duration. For any unplanned cause the stated duration is a
    median, so planning against it means being wrong half the time; the 95th
    percentile of the sampled duration is the number to hold cooling ready for.
    For a published window the two are within a few minutes of each other, so
    using p95 throughout costs nothing and removes a special case.

    Falls back to the stated duration for results produced before the duration
    distribution was reported, so an old stored result still ranks.
    """
    window = result.get("window", {}) or {}
    p95 = window.get("duration_hours_p95")
    if p95 is None:
        p95 = window.get("expected_hours", 0.0)
    return float(p95) * 60.0


def triage_assets(results: Sequence[dict], breach_threshold: float = 0.15) -> list[dict]:
    """Rank assessed assets so scarce intervention capacity goes where it counts.

    This is the Track 2 output proper. A district pharmacist with one generator,
    one cooler box and four hours does not need forty temperature readings; they
    need to know which three fridges to move stock out of, in what order, and how
    long they have. Ranking is by urgency (least remaining margin first), with
    breach probability breaking ties.

    Note what is and is not cause-dependent here, because it is a question the
    numbers invite. The MARGIN is a property of the appliance, the load
    temperature and the room -- an appliance holds for as long as it holds,
    whatever knocked the power out. What the cause changes is the horizon that
    margin is judged against (`planning_horizon_minutes`), and that is enough to
    move an asset between actions: 200 minutes of margin is comfortable against
    a published 90-minute window and inadequate against a compressor failure
    whose 95th-percentile time-to-intervention is eighteen hours.
    """
    def sort_key(r: dict):
        # Rank on the deterministic central-case margin, not the 5th percentile.
        # The percentile is noisy at practical trial counts and is not the number
        # a pharmacist can sanity-check against the clock on the wall; the worst
        # case breaks ties. Assets that never breach sort last.
        margin = r.get("safe_margin_minutes")
        worst = r.get("p05_minutes_to_breach")
        return (
            bool(r.get("stock_empty")),
            margin if margin is not None else float("inf"),
            worst if worst is not None else float("inf"),
            -r.get("prob_breach", 0.0),
        )

    ranked = sorted(results, key=sort_key)
    out = []
    for rank, r in enumerate(ranked, start=1):
        prob = r.get("prob_breach", 0.0)
        margin = r.get("safe_margin_minutes")
        window_minutes = planning_horizon_minutes(r)

        if r.get("stock_empty"):
            # The appliance may still breach, but there is no stock in it to
            # protect, so no intervention is asked for.
            action = "no_stock"
        elif margin is None or prob < breach_threshold:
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

        window = r.get("window", {}) or {}
        cause = window.get("cause", {}) or {}
        out.append(
            {
                "rank": rank,
                "asset_id": r["asset_id"],
                "prob_breach": prob,
                "minutes_available": margin,
                # The horizon the margin was judged against, and where it came
                # from, so the recommendation can be argued with rather than
                # merely obeyed.
                "window_minutes": round(window_minutes),
                "window_basis": ("p95 of the sampled duration"
                                 if window.get("duration_hours_p95") is not None
                                 else "stated duration"),
                "cause": cause.get("key", window.get("source", "unknown")),
                "cause_label": cause.get("label"),
                "cooling_returns": cause.get("cooling_returns"),
                "recommended_action": action,
                "product": r.get("product"),
                # Severity alongside likelihood, see the note in
                # simulate_storage_interruption's return value.
                "p95_peak_temp_c": r.get("p95_peak_temp_c"),
                "p95_vvm_budget_consumed": r.get("p95_vvm_budget_consumed"),
            }
        )
    return out
