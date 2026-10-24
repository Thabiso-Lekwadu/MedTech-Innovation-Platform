"""Digital twin, a persistent, self-calibrating model of each physical appliance.

## What was missing before this module

`storage_risk.FridgeThermalProfile.fit_decay_constant` was a **one-shot fitter**:
give it a warming curve, get a number back. Nothing persisted, nothing improved,
and every run started from the indicative constants in `parameters.yml`. That is
a model of a fridge, not a twin of one.

A twin is defined by three properties this module adds:

1. **Persistent identity.** Each appliance has a record that survives runs,
   carrying its parameters, its uncertainty, and every calibration it has ever
   had. It gets better the longer it is installed.
2. **Continuous calibration from ordinary operation.** It does not wait for
   someone to run a holdover test. `detect_warming_episodes` finds the natural
   experiments already in the telemetry, every power cut, every long door-open,
   every defrost cycle is a free measurement of this appliance's thermal decay
   constant, and folds each one in.
3. **Confrontation with reality.** The twin predicts, reality arrives, and the
   residual is scored. A twin whose residuals are unbiased is trustworthy; one
   drifting systematically is telling you the model is wrong about this asset,
   and it says so rather than quietly being wrong.

## How calibration actually updates

Not by refitting from scratch, by a **scalar Kalman update on log k**, treating
the appliance's true decay constant as a slowly-drifting random walk:

    predict:   P ← P + Q·Δt        (uncertainty grows between measurements)
    gain:      K = P / (P + R)     (R = this measurement's own variance)
    update:    x ← x + K·(z − x)
               P ← (1 − K)·P       (uncertainty shrinks with evidence)

Two things follow that a refit cannot give you:

* **Uncertainty is first-class.** A new appliance has a wide interval and the
  risk engine can be told to be conservative with it. After a dozen real
  episodes the interval is tight and the margin estimate is worth acting on.
* **Genuine drift is distinguishable from noise.** Q is the statement "a fridge
  can plausibly change this fast". A rise larger than Q explains is a real
  physical change, a perishing door seal, lost thermal mass, a failing
  compressor, and `drift_report` reports it with a significance, months before
  it costs a batch.

Work in log-space because k is strictly positive and its errors are
multiplicative: a 10% error on k=0.3 and on k=1.5 should count the same.

## Provenance is enforced, not promised

A twin calibrated from simulated telemetry is marked as such, permanently, and
`is_field_calibrated` is False until at least one episode came from real
hardware. Synthetic data can never quietly become evidence, which for a system
informing a discard decision is the difference between a tool and a liability.
"""
from __future__ import annotations

import json
import logging
import statistics
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

logger = logging.getLogger("coldproof_sa.twin")

# --- Kalman tuning -----------------------------------------------------------
# Process noise on log k, per day. "How fast can a refrigerator's thermal
# behaviour plausibly change on its own?" A door seal perishes over months, so
# a small value: with 0.0008/day the 1-sigma drift over a year is 0.54 in
# log k (about a factor of 1.7, i.e. +72% or -42%), which
# comfortably covers a seal going from good to bad without being so loose that
# noise reads as drift.
DEFAULT_PROCESS_NOISE_PER_DAY = 0.0008

# Prior uncertainty on log k for an uncalibrated appliance. 0.35 means roughly
# "somewhere within a factor of two", which is honest for a datasheet guess.
DEFAULT_PRIOR_LOG_SD = 0.35

# A fit worse than this is not evidence about the appliance, it is noise or a
# mis-detected episode. Rejected, with the reason recorded.
MIN_FIT_R_SQUARED = 0.90

# Irreducible episode-to-episode variability, as a log-variance floor.
#
# This matters more than it looks. The regression's own residual variance
# answers "how cleanly did this curve fit?", which on a quiet 3-hour outage is
# near-perfect, and taking that at face value gives a plus-or-minus 1%
# confidence interval on k after ONE episode. That is badly overconfident, and
# it is overconfident in the dangerous direction: it would let the system report
# a tight margin it has no right to.
#
# A single episode measures THIS episode: that load, that door discipline, that
# ambient gradient, that defrost phase. The appliance's behaviour across
# episodes genuinely varies by more than the fit residual suggests. 0.006 in
# log-space is about an 8% standard deviation, so one clean episode buys roughly
# plus-or-minus 16% at 95%, and ten buy about plus-or-minus 5%, which is what
# repeated measurement should earn you, and no more.
#
# Calibrate this against real repeated holdover tests on one appliance; it is
# currently a reasoned assumption, not a measured one.
EPISODE_VARIABILITY_LOG_VARIANCE = 0.006

# Episodes shorter or shallower than this are not informative enough to move a
# parameter, however good the fit looks.
MIN_EPISODE_SAMPLES = 6
MIN_EPISODE_RISE_C = 2.0

# Sources that count as evidence from the physical world.
FIELD_SOURCES = frozenset({"field", "hardware", "holdover_test", "physical_probe"})

# --- Physical plausibility ---------------------------------------------------
# A cold-chain appliance's decay constant is bounded by physics and by what a
# refrigerator IS. At k=0.02/h a fridge would hold for days; at k=6/h it reaches
# room temperature in under an hour, which is a cooler box with the lid off, not
# an appliance. A fit outside this range is not a measurement of a fridge, it
# is a measurement of a broken clock, a mislabelled stream or a sensor fault,
# and letting it through would silently poison every margin downstream.
MIN_PLAUSIBLE_K_PER_HOUR = 0.02
MAX_PLAUSIBLE_K_PER_HOUR = 6.0

# The fit is only as good as the time axis under it. These bounds exist because
# of a real failure observed in testing: a bridge replaying buffered readings
# after a reconnect delivered forty samples within a few milliseconds of each
# other, timestamps and all. The inferred interval was microseconds, the fit was
# beautiful (R^2 = 0.999), and the answer was k = 82/h, an appliance that loses
# its cold in seconds. Nothing in the fit itself could have caught it.
MIN_PLAUSIBLE_INTERVAL_HOURS = 5.0 / 3600.0      # 5-second logging
MAX_PLAUSIBLE_INTERVAL_HOURS = 3.0               # 3-hourly logging

# Out-of-sample validation (`AssetTwin.holdout_check`). The horizons recorded
# as forecast rows, and the sensor tolerance added to the parameter band when
# judging coverage: the band describes uncertainty in k, and a probe reading
# carries its own error on top (about +/-0.1-0.3 degC for the sensors used).
HOLDOUT_HORIZONS_H = (0.5, 1.0, 2.0)
HOLDOUT_SENSOR_TOLERANCE_C = 0.3


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        parsed = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    # A naive timestamp is taken as UTC. Mixing naive and aware datetimes
    # raised TypeError inside calibration, which is meant never to raise.
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
@dataclass
class ParameterEstimate:
    """A scalar parameter with uncertainty, updated by Kalman filtering.

    Stored in log-space (`log_value`) because decay constants are positive and
    their errors are proportional.
    """

    log_value: float
    log_variance: float
    observations: int = 0
    last_updated: str | None = None

    @classmethod
    def from_prior(cls, value: float, log_sd: float = DEFAULT_PRIOR_LOG_SD
                   ) -> "ParameterEstimate":
        return cls(log_value=math.log(max(value, 1e-6)),
                   log_variance=log_sd ** 2, observations=0, last_updated=_now())

    @property
    def value(self) -> float:
        return math.exp(self.log_value)

    @property
    def log_sd(self) -> float:
        return math.sqrt(max(self.log_variance, 0.0))

    @property
    def relative_sd(self) -> float:
        """Approximate fractional uncertainty, e.g. 0.12 = plus or minus 12%."""
        return math.expm1(self.log_sd)

    def interval(self, z: float = 1.96) -> tuple[float, float]:
        """Confidence interval on the natural-scale value."""
        return (math.exp(self.log_value - z * self.log_sd),
                math.exp(self.log_value + z * self.log_sd))

    def predict_forward(self, days: float,
                        process_noise_per_day: float = DEFAULT_PROCESS_NOISE_PER_DAY
                        ) -> "ParameterEstimate":
        """Grow uncertainty for elapsed time. Confidence decays without evidence."""
        if days <= 0:
            return self
        return ParameterEstimate(
            log_value=self.log_value,
            log_variance=self.log_variance + process_noise_per_day * days,
            observations=self.observations, last_updated=self.last_updated)

    def update(self, measurement: float, measurement_log_variance: float,
               timestamp: str | None = None) -> "ParameterEstimate":
        """Fold in one measurement. Standard scalar Kalman update."""
        z = math.log(max(measurement, 1e-6))
        gain = self.log_variance / (self.log_variance + max(measurement_log_variance, 1e-9))
        return ParameterEstimate(
            log_value=self.log_value + gain * (z - self.log_value),
            log_variance=(1.0 - gain) * self.log_variance,
            observations=self.observations + 1,
            last_updated=timestamp or _now())

    def as_dict(self) -> dict:
        lo, hi = self.interval()
        return {"value": round(self.value, 5),
                "ci95_low": round(lo, 5), "ci95_high": round(hi, 5),
                "relative_sd": round(self.relative_sd, 4),
                "observations": self.observations,
                "last_updated": self.last_updated}


@dataclass
class CalibrationEvent:
    """One calibration attempt, accepted or rejected. The audit trail."""

    timestamp: str
    source: str
    samples: int
    ambient_c: float
    k_measured: float | None
    r_squared: float | None
    k_before: float
    k_after: float
    accepted: bool
    reason: str
    # Out-of-sample check, made BEFORE this episode was learned from: how well
    # the twin, as it stood, predicted this warming curve. None on events
    # recorded before this existed, and on rejected episodes.
    holdout: dict | None = None

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ResidualStats:
    """Predicted-versus-observed, exponentially weighted toward recent evidence.

    One observation per warming episode: the twin's mean prediction over the
    episode (made before learning from it) against the mean of what was
    measured. Scoring every reading of a working fridge against a no-cooling
    prediction, as an earlier version did, measured nothing.

    Bias is the number that matters. Scatter means the world is noisy; a
    persistent one-sided bias means the twin's model is wrong for this asset,
    and no amount of recalibrating k will fix a structural mismatch.
    """

    count: int = 0
    mean_error_c: float = 0.0
    mean_abs_error_c: float = 0.0
    decay: float = 0.9

    def observe(self, predicted_c: float, observed_c: float) -> None:
        error = observed_c - predicted_c
        if self.count == 0:
            self.mean_error_c = error
            self.mean_abs_error_c = abs(error)
        else:
            self.mean_error_c = self.decay * self.mean_error_c + (1 - self.decay) * error
            self.mean_abs_error_c = (self.decay * self.mean_abs_error_c
                                     + (1 - self.decay) * abs(error))
        self.count += 1

    @property
    def biased(self) -> bool:
        """A consistent one-sided error the size of a real excursion."""
        return self.count >= 5 and abs(self.mean_error_c) > 1.0

    def as_dict(self) -> dict:
        return {"count": self.count,
                "mean_error_c": round(self.mean_error_c, 3),
                "mean_abs_error_c": round(self.mean_abs_error_c, 3),
                "biased": self.biased,
                "interpretation": (
                    "The twin reads systematically "
                    + ("cooler" if self.mean_error_c > 0 else "warmer")
                    + " than reality. Recalibrating k will not fix a structural "
                      "mismatch, check the sensor placement and the appliance type."
                    if self.biased else
                    "No systematic bias detected." if self.count >= 5 else
                    "Too few predictions scored to judge bias.")}


# ---------------------------------------------------------------------------
@dataclass
class AssetTwin:
    """A persistent, self-calibrating model of one physical appliance."""

    asset_id: str
    facility_id: str = "UNASSIGNED"
    product: str = "hexavalent_dtp_hepb_hib_ipv"
    kind: str = "fridge"
    setpoint_c: float = 5.0
    doses: int = 0

    k: ParameterEstimate = field(
        default_factory=lambda: ParameterEstimate.from_prior(0.8))
    latent_reserve_hours: float = 0.0
    latent_reference_ambient_c: float = 43.0

    residuals: ResidualStats = field(default_factory=ResidualStats)
    calibration_history: list[CalibrationEvent] = field(default_factory=list)

    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    process_noise_per_day: float = DEFAULT_PROCESS_NOISE_PER_DAY

    # --- status ---------------------------------------------------------
    @property
    def accepted_calibrations(self) -> list[CalibrationEvent]:
        return [e for e in self.calibration_history if e.accepted]

    @property
    def is_field_calibrated(self) -> bool:
        """True only once a real appliance has actually taught it something."""
        return any(e.source in FIELD_SOURCES for e in self.accepted_calibrations)

    @property
    def calibration_status(self) -> str:
        if not self.accepted_calibrations:
            return "uncalibrated"
        if not self.is_field_calibrated:
            return "synthetic_only"
        if self.k.relative_sd > 0.25:
            return "field_provisional"
        return "field_calibrated"

    def confidence_note(self) -> str:
        return {
            "uncalibrated": ("Parameters are the configured indicative values. No "
                             "measurement from this appliance has been folded in, "
                             "treat every margin as an order-of-magnitude guide."),
            "synthetic_only": ("Calibrated from SIMULATED telemetry only. Usable for "
                               "demonstration; not evidence about a physical asset."),
            "field_provisional": ("Calibrated from real episodes, but uncertainty is "
                                  "still wide. Margins are directional."),
            "field_calibrated": ("Calibrated from this appliance's own recorded "
                                 "behaviour, with tight uncertainty."),
        }[self.calibration_status]

    # --- forward model --------------------------------------------------
    def effective_reserve_hours(self, start_c: float, ambient_c: float) -> float:
        # One rule for every engine (see storage_risk.scaled_reserve_hours).
        from .storage_risk import scaled_reserve_hours
        return scaled_reserve_hours(self.latent_reserve_hours,
                                    self.latent_reference_ambient_c,
                                    start_c, ambient_c)

    def predict_temperature(self, start_c: float, ambient_c: float,
                            hours: float, k: float | None = None) -> float:
        """Temperature after `hours` without cooling."""
        k = self.k.value if k is None else k
        reserve = self.effective_reserve_hours(start_c, ambient_c)
        if hours <= reserve:
            return start_c
        return ambient_c + (start_c - ambient_c) * math.exp(-k * (hours - reserve))

    def predict_with_uncertainty(self, start_c: float, ambient_c: float,
                                 hours: float, z: float = 1.96) -> dict:
        """Prediction plus the band implied by the parameter's own uncertainty.

        The band is what makes a twin honest: an uncalibrated appliance returns
        a wide one, and the operator can see that the number is a guess.
        """
        lo_k, hi_k = self.k.interval(z)
        # Higher k moves the load toward ambient faster: warmer when the room is
        # warmer, cooler when it is cooler. Label by value, not by k.
        a = self.predict_temperature(start_c, ambient_c, hours, hi_k)
        b = self.predict_temperature(start_c, ambient_c, hours, lo_k)
        return {
            "expected_c": round(self.predict_temperature(start_c, ambient_c, hours), 3),
            "warm_bound_c": round(max(a, b), 3),
            "cool_bound_c": round(min(a, b), 3),
            "k_used": round(self.k.value, 4),
            "k_ci95": [round(lo_k, 4), round(hi_k, 4)],
            "calibration_status": self.calibration_status,
        }

    def minutes_to_threshold(self, start_c: float, ambient_c: float,
                             threshold_c: float, conservative: bool = True) -> float | None:
        """Minutes of margin. Conservative uses the upper k bound, the fast case.

        Defaulting to conservative is a deliberate safety asymmetry: being told
        you have less time than you do costs a precautionary cooler box; being
        told you have more costs a batch of vaccine.
        """
        k = self.k.interval()[1] if conservative else self.k.value
        if start_c >= threshold_c:
            return 0.0
        if ambient_c <= threshold_c:
            return None
        ratio = (threshold_c - ambient_c) / (start_c - ambient_c)
        if ratio <= 0:
            return None
        hours = self.effective_reserve_hours(start_c, ambient_c) - math.log(ratio) / k
        return round(hours * 60.0, 1)

    # --- validation -----------------------------------------------------
    def holdout_check(self, temps_c: Sequence[float], interval_hours: float,
                      ambient_c: float, horizons_h: Sequence[float] = HOLDOUT_HORIZONS_H
                      ) -> dict | None:
        """Predict a real warming episode BEFORE learning from it, and score it.

        This is the twin's validation against reality, in the one regime it
        claims to model: what an appliance does once cooling stops. The
        prediction uses only what the twin knew before the episode (its current
        k and band), starts from the episode's first reading, and runs the
        full forward model (latent reserve, then Newtonian warming). It is
        prequential (Dawid, 1984): each episode is scored by a model that has
        not seen it, then folded in.

        Why not score every reading against a forecast? Because "if the power
        failed now, it would be at X in 2 h" is a counterfactual. Scoring it
        against a fridge whose power stayed on measures how often the power
        stayed on, not whether the model is right.
        """
        temps = [float(t) for t in temps_c]
        if len(temps) < 2 or interval_hours <= 0:
            return None
        start = temps[0]
        lo_k, hi_k = self.k.interval()
        errors, inside = [], 0
        for i, observed in enumerate(temps[1:], start=1):
            t = i * interval_hours
            expected = self.predict_temperature(start, ambient_c, t)
            a = self.predict_temperature(start, ambient_c, t, lo_k)
            b = self.predict_temperature(start, ambient_c, t, hi_k)
            errors.append(observed - expected)
            inside += int(min(a, b) - HOLDOUT_SENSOR_TOLERANCE_C <= observed
                          <= max(a, b) + HOLDOUT_SENSOR_TOLERANCE_C)
        points = []
        for h in horizons_h:
            i = int(round(h / interval_hours))
            if 1 <= i < len(temps):
                t = i * interval_hours
                a = self.predict_temperature(start, ambient_c, t, lo_k)
                b = self.predict_temperature(start, ambient_c, t, hi_k)
                points.append({"horizon_hours": float(h), "observed_c": round(temps[i], 3),
                               "predicted_c": round(self.predict_temperature(start, ambient_c, t), 3),
                               "lower_c": round(min(a, b), 3), "upper_c": round(max(a, b), 3)})
        n = len(errors)
        return {"n": n, "start_c": round(start, 3), "k_used": round(self.k.value, 5),
                "mae_c": round(sum(abs(e) for e in errors) / n, 4),
                "bias_c": round(sum(errors) / n, 4),
                "coverage": round(inside / n, 4),
                "mean_predicted_c": round(sum(temps[1:]) / n - sum(errors) / n, 4),
                "mean_observed_c": round(sum(temps[1:]) / n, 4),
                "points": points}

    def validation_summary(self) -> dict:
        """How well this twin predicted real warming before learning from it."""
        out = {}
        for label in ("field", "simulated"):
            events = [e for e in self.accepted_calibrations if e.holdout and (
                (e.source in FIELD_SOURCES) == (label == "field"))]
            if not events:
                out[label] = {"episodes": 0}
                continue
            w = [e.holdout["n"] for e in events]
            tot = sum(w)
            out[label] = {
                "episodes": len(events),
                "mae_c": round(sum(e.holdout["mae_c"] * n for e, n in zip(events, w)) / tot, 3),
                "bias_c": round(sum(e.holdout["bias_c"] * n for e, n in zip(events, w)) / tot, 3),
                "coverage": round(sum(e.holdout["coverage"] * n for e, n in zip(events, w)) / tot, 4),
            }
        f = out["field"]
        out["note"] = (
            "Validated on %d real warming episode(s): each was predicted before the twin "
            "learned from it." % f["episodes"] if f.get("episodes") else
            "Not yet validated against a real warming episode. Simulated episodes "
            "show the method working; they are not evidence about this appliance.")
        return out

    # --- calibration ----------------------------------------------------
    def calibrate_from_episode(self, temps_c: Sequence[float], interval_hours: float,
                               ambient_c: float, source: str = "field",
                               timestamp: str | None = None) -> CalibrationEvent:
        """Fold one warming episode into the twin.

        Never raises. A rejected episode is recorded with its reason, which
        matters: "why has this fridge not calibrated in six weeks" is a question
        the history must be able to answer.
        """
        timestamp = timestamp or _now()
        k_before = self.k.value

        def reject(reason: str, k_measured=None, r2=None) -> CalibrationEvent:
            event = CalibrationEvent(
                timestamp=timestamp, source=source, samples=len(temps_c),
                ambient_c=round(float(ambient_c), 2), k_measured=k_measured,
                r_squared=r2, k_before=round(k_before, 5), k_after=round(k_before, 5),
                accepted=False, reason=reason)
            self.calibration_history.append(event)
            self.updated_at = timestamp
            logger.info("[TWIN] %s: calibration REJECTED (%s)", self.asset_id, reason)
            return event

        # The time axis is checked BEFORE the fit, because a fit on a nonsense
        # time axis is not a bad fit, it is a good fit to the wrong question,
        # and it looks excellent right up until it moves a parameter.
        if not (MIN_PLAUSIBLE_INTERVAL_HOURS <= interval_hours
                <= MAX_PLAUSIBLE_INTERVAL_HOURS):
            return reject(
                f"sampling interval of {interval_hours * 3600:.3g} s is not credible "
                f"for a temperature logger (expected {MIN_PLAUSIBLE_INTERVAL_HOURS * 3600:.0f} s "
                f"to {MAX_PLAUSIBLE_INTERVAL_HOURS:.0f} h). The readings' timestamps "
                "are wrong, or a buffered batch was replayed with the arrival times "
                "of the replay rather than of the measurements.")

        fit = fit_decay_constant(temps_c, interval_hours, ambient_c)
        if fit is None:
            return reject("episode could not be fitted (not a warming curve, or too short)")
        k_measured, r_squared, n_used = fit

        if not (MIN_PLAUSIBLE_K_PER_HOUR <= k_measured <= MAX_PLAUSIBLE_K_PER_HOUR):
            return reject(
                f"fitted k={k_measured:.4g}/h is outside the physically plausible "
                f"range for a cold-chain appliance "
                f"({MIN_PLAUSIBLE_K_PER_HOUR}-{MAX_PLAUSIBLE_K_PER_HOUR}/h). This is "
                "a sensor, clock or labelling fault, not a property of the fridge.",
                k_measured, r_squared)

        if n_used < MIN_EPISODE_SAMPLES:
            return reject(f"only {n_used} usable samples (need {MIN_EPISODE_SAMPLES})",
                          k_measured, r_squared)
        if r_squared < MIN_FIT_R_SQUARED:
            return reject(f"fit quality R^2={r_squared:.3f} below {MIN_FIT_R_SQUARED}",
                          k_measured, r_squared)

        # Measurement variance has two parts, and both are needed:
        #   fit term      , how cleanly this curve fitted (short/ragged = less trust)
        #   variability floor, how much this appliance varies BETWEEN episodes,
        #                       which no single episode can measure at all.
        # Without the floor a clean episode claims plus-or-minus 1% after one
        # observation. See EPISODE_VARIABILITY_LOG_VARIANCE.
        fit_term = (1.0 - r_squared) / max(n_used, 1) * 4.0
        measurement_log_variance = fit_term + EPISODE_VARIABILITY_LOG_VARIANCE

        # Validate first, learn second: the twin as it stood predicts this
        # episode, and the error is the twin's residual against reality.
        holdout = self.holdout_check(temps_c, interval_hours, ambient_c)
        # The bias monitor is for a CALIBRATED twin whose structure is wrong
        # (a misplaced probe, the wrong ambient, a model that does not fit the
        # appliance). A prediction made from the uncalibrated datasheet prior
        # is expected to be off and says nothing about structure; counting it
        # raised the alarm on 27 of 60 correct simulated twins.
        if holdout is not None and self.k.observations >= 1:
            self.residuals.observe(holdout["mean_predicted_c"], holdout["mean_observed_c"])

        elapsed_days = 0.0
        previous = _parse(self.k.last_updated)
        current = _parse(timestamp)
        if previous and current:
            elapsed_days = max(0.0, (current - previous).total_seconds() / 86400.0)

        self.k = (self.k
                  .predict_forward(elapsed_days, self.process_noise_per_day)
                  .update(k_measured, measurement_log_variance, timestamp))
        self.updated_at = timestamp

        event = CalibrationEvent(
            timestamp=timestamp, source=source, samples=n_used,
            ambient_c=round(float(ambient_c), 2), k_measured=round(k_measured, 5),
            r_squared=round(r_squared, 5), k_before=round(k_before, 5),
            k_after=round(self.k.value, 5), accepted=True,
            reason=f"accepted ({source})", holdout=holdout)
        self.calibration_history.append(event)
        logger.info("[TWIN] %s: k %.4f -> %.4f (measured %.4f, R^2=%.3f, +/-%.0f%%, n=%d, %s)",
                    self.asset_id, k_before, self.k.value, k_measured, r_squared,
                    self.k.relative_sd * 100, self.k.observations, source)
        return event

    def score_prediction(self, predicted_c: float, observed_c: float) -> None:
        self.residuals.observe(predicted_c, observed_c)

    # --- drift ----------------------------------------------------------
    def drift_report(self, window: int = 5) -> dict:
        """Is this appliance's thermal behaviour changing?

        Compares the mean of the earliest accepted calibrations against the most
        recent, in log space, using the spread of the measurements themselves.
        A rising k is the signature of a perishing door seal or lost thermal
        mass, visible months before it costs a batch.
        """
        accepted = self.accepted_calibrations
        if len(accepted) < 2 * 2:
            return {"status": "insufficient_data", "calibrations": len(accepted),
                    "detail": f"{len(accepted)} accepted calibration(s); at least 4 "
                              "are needed before drift can be separated from noise."}

        half = min(window, len(accepted) // 2)
        early = [math.log(e.k_measured) for e in accepted[:half] if e.k_measured]
        late = [math.log(e.k_measured) for e in accepted[-half:] if e.k_measured]
        if not early or not late:
            return {"status": "insufficient_data", "calibrations": len(accepted),
                    "detail": "no usable measured values in the history."}

        def mean(xs):
            return sum(xs) / len(xs)

        def var(xs, m):
            return sum((x - m) ** 2 for x in xs) / max(len(xs) - 1, 1)

        m_early, m_late = mean(early), mean(late)
        # Each group's variance is floored at the known episode-to-episode
        # variability. Without it, two near-identical fits gave a spread of
        # almost zero and a 1% change read as z = 393, "degrading".
        v_early = max(var(early, m_early), EPISODE_VARIABILITY_LOG_VARIANCE)
        v_late = max(var(late, m_late), EPISODE_VARIABILITY_LOG_VARIANCE)
        pooled = math.sqrt(v_early / len(early) + v_late / len(late))
        z = (m_late - m_early) / pooled
        change_pct = (math.exp(m_late - m_early) - 1.0) * 100.0

        if abs(z) < 2.0:
            status, detail = "stable", "No statistically significant change in k."
        elif z > 0:
            status = "degrading"
            detail = (f"k has risen {change_pct:.0f}% (z={z:.1f}). This appliance is "
                      "losing cold faster than it used to, the usual causes are a "
                      "perishing door seal, lost thermal mass, or a failing "
                      "compressor. Inspect it before it costs a batch.")
        else:
            status = "improving"
            detail = (f"k has fallen {abs(change_pct):.0f}% (z={z:.1f}), consistent "
                      "with a repair, a re-seal, or the appliance being kept fuller.")

        return {"status": status, "calibrations": len(accepted),
                "k_early": round(math.exp(m_early), 4),
                "k_late": round(math.exp(m_late), 4),
                "change_pct": round(change_pct, 1), "z_score": round(z, 2),
                "detail": detail}

    def structure_report(self, window: int = 5) -> dict:
        """Does this appliance behave the way the twin's model says it should?

        Two signals, both about the MODEL rather than its parameter:

        * most recent warming episodes rejected because they do not fit a
          Newtonian curve (R^2 too low), so the twin keeps refusing to learn;
        * a persistent one-sided error in its out-of-sample predictions
          (`ResidualStats.biased`).

        Either means recalibrating k will not help: the probe may be badly
        placed (near the door or the evaporator), the ambient used may not be
        the room's, defrost cycles may be read as warming, or the appliance may
        not be the kind registered.
        """
        attempts = [e for e in self.calibration_history
                    if e.accepted or (e.reason or "").startswith("fit quality")][-window:]
        poor = sum(1 for e in attempts if not e.accepted)
        if len(attempts) >= 3 and poor / len(attempts) >= 0.6:
            return {"status": "poor_fit", "recent_episodes": len(attempts), "poor_fits": poor,
                    "detail": (f"{poor} of the last {len(attempts)} warming episodes did not fit "
                               "the twin's model, so it could not learn from them. Check the "
                               "probe's placement, the ambient temperature used, and whether "
                               "the registered appliance type is right.")}
        if self.residuals.biased:
            return {"status": "biased", "recent_episodes": len(attempts), "poor_fits": poor,
                    "detail": self.residuals.as_dict()["interpretation"]}
        if not attempts:
            return {"status": "insufficient_data", "recent_episodes": 0, "poor_fits": 0,
                    "detail": "No warming episode seen yet."}
        return {"status": "ok", "recent_episodes": len(attempts), "poor_fits": poor,
                "detail": "The appliance's warming curves fit the twin's model."}

    # --- interop --------------------------------------------------------
    def to_profile(self):
        """Hand calibrated parameters to the risk engine."""
        from .storage_risk import FridgeThermalProfile

        profile = FridgeThermalProfile(
            asset_id=self.asset_id, k_per_hour=self.k.value,
            setpoint_c=self.setpoint_c,
            latent_reserve_hours=self.latent_reserve_hours,
            latent_reference_ambient_c=self.latent_reference_ambient_c)
        profile.fitted_from_samples = sum(
            e.samples for e in self.accepted_calibrations)
        accepted = self.accepted_calibrations
        profile.fit_r_squared = accepted[-1].r_squared if accepted else None
        return profile

    def summary(self) -> dict:
        drift = self.drift_report()
        return {
            "asset_id": self.asset_id, "facility_id": self.facility_id,
            "product": self.product, "kind": self.kind, "doses": self.doses,
            "k": self.k.as_dict(),
            "latent_reserve_hours": self.latent_reserve_hours,
            "calibration_status": self.calibration_status,
            "is_field_calibrated": self.is_field_calibrated,
            "confidence_note": self.confidence_note(),
            "calibrations_accepted": len(self.accepted_calibrations),
            "calibrations_rejected": len(self.calibration_history) - len(self.accepted_calibrations),
            "drift": drift,
            "residuals": self.residuals.as_dict(),
            "validation": self.validation_summary(),
            "model_fit": self.structure_report(),
            "created_at": self.created_at, "updated_at": self.updated_at,
        }

    def as_dict(self) -> dict:
        return {
            "asset_id": self.asset_id, "facility_id": self.facility_id,
            "product": self.product, "kind": self.kind,
            "setpoint_c": self.setpoint_c, "doses": self.doses,
            "k": asdict(self.k),
            "latent_reserve_hours": self.latent_reserve_hours,
            "latent_reference_ambient_c": self.latent_reference_ambient_c,
            "residuals": asdict(self.residuals),
            "calibration_history": [e.as_dict() for e in self.calibration_history],
            "created_at": self.created_at, "updated_at": self.updated_at,
            "process_noise_per_day": self.process_noise_per_day,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AssetTwin":
        twin = cls(
            asset_id=data["asset_id"],
            facility_id=data.get("facility_id", "UNASSIGNED"),
            product=data.get("product", "hexavalent_dtp_hepb_hib_ipv"),
            kind=data.get("kind", "fridge"),
            setpoint_c=float(data.get("setpoint_c", 5.0)),
            doses=int(data.get("doses", 0)),
            latent_reserve_hours=float(data.get("latent_reserve_hours", 0.0)),
            latent_reference_ambient_c=float(data.get("latent_reference_ambient_c", 43.0)),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
            process_noise_per_day=float(
                data.get("process_noise_per_day", DEFAULT_PROCESS_NOISE_PER_DAY)),
        )
        if "k" in data:
            twin.k = ParameterEstimate(**data["k"])
        if "residuals" in data:
            twin.residuals = ResidualStats(**data["residuals"])
        twin.calibration_history = [CalibrationEvent(**e)
                                    for e in data.get("calibration_history", [])]
        return twin

    @classmethod
    def from_asset_record(cls, record: dict) -> "AssetTwin":
        """Seed a twin from a `parameters.yml` asset entry.

        The configured k becomes a PRIOR, not a fact, wide uncertainty, zero
        observations, and `calibration_status == "uncalibrated"` until the
        appliance itself says otherwise.
        """
        return cls(
            asset_id=record["asset_id"],
            facility_id=record.get("facility_id", "UNASSIGNED"),
            product=record.get("product", "hexavalent_dtp_hepb_hib_ipv"),
            kind=record.get("kind", "fridge"),
            setpoint_c=float(record.get("setpoint_c", 5.0)),
            doses=int(record.get("doses", 0)),
            k=ParameterEstimate.from_prior(float(record.get("k_per_hour", 0.8))),
            latent_reserve_hours=float(record.get("latent_reserve_hours", 0.0)),
            latent_reference_ambient_c=float(record.get("latent_reference_ambient_c", 43.0)),
        )


# ---------------------------------------------------------------------------
# Fitting and episode detection
# ---------------------------------------------------------------------------
def fit_decay_constant(temps_c: Sequence[float], interval_hours: float,
                       ambient_c: float) -> tuple[float, float, int] | None:
    """Least-squares fit of k from a warming curve. Returns (k, R^2, n) or None.

    Linearises Newton's law, ln((T_amb − T_t)/(T_amb − T_0)) = −k·t, and fits
    the slope through the origin. Returns None rather than raising: a
    mis-detected episode is an ordinary event in a live stream, not an error.
    """
    temps = [float(t) for t in temps_c]
    if len(temps) < 4 or interval_hours <= 0:
        return None
    start = temps[0]
    if ambient_c <= start + 0.5:
        return None

    xs, ys = [], []
    denominator = ambient_c - start
    for i, temp in enumerate(temps):
        gap = ambient_c - temp
        if gap <= 1e-6:
            break
        xs.append(i * interval_hours)
        ys.append(math.log(gap / denominator))
    if len(xs) < 4:
        return None

    sxx = sum(x * x for x in xs)
    if sxx <= 0:
        return None
    slope = sum(x * y for x, y in zip(xs, ys)) / sxx
    k = max(-slope, 1e-6)

    mean_y = sum(ys) / len(ys)
    ss_res = sum((y - slope * x) ** 2 for x, y in zip(xs, ys))
    ss_tot = sum((y - mean_y) ** 2 for y in ys)
    r_squared = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return k, r_squared, len(xs)


def detect_warming_episodes(
    readings: Sequence[dict],
    ambient_c: float,
    interval_hours: float | None = None,
    min_samples: int = MIN_EPISODE_SAMPLES,
    min_rise_c: float = MIN_EPISODE_RISE_C,
    max_dip_c: float = 0.4,
) -> list[dict]:
    """Find the natural experiments already present in a telemetry stream.

    This is what makes the twin self-calibrating rather than something a
    technician has to remember to run. Every power cut, every long door-open,
    every defrost is an appliance measuring its own decay constant for free , 
    the stream is full of calibration data nobody was collecting.

    An episode is a run of readings that rises by at least `min_rise_c` without
    dipping more than `max_dip_c` (tolerating sensor noise), starting below
    ambient. Each `reading` needs `temp_c` and optionally `ts`.
    """
    if len(readings) < min_samples:
        return []

    temps = [float(r["temp_c"]) for r in readings]
    episodes: list[dict] = []
    start_index = 0
    peak = temps[0]

    def close(end_index: int) -> None:
        # Trim the quiet running that precedes the warming. Newton's law is
        # fitted from the moment cooling stopped, so hours of the appliance
        # sitting at its setpoint before the power cut are not part of the
        # curve, they are a flat prefix that drags the fit down and makes a
        # perfectly good episode look unfittable. (Found in end-to-end testing:
        # a clean 5-minute logger produced R^2 = 0.74 on a textbook outage
        # purely because two hours of flat setpoint readings were included.)
        offset = _trim_leading_plateau(temps[start_index:end_index + 1],
                                       threshold=max(0.15, max_dip_c * 0.5))
        begin = start_index + offset
        segment = temps[begin:end_index + 1]
        if len(segment) < min_samples:
            return
        if segment[-1] - segment[0] < min_rise_c:
            return
        if ambient_c <= segment[0] + 0.5:
            return
        episodes.append({
            "start_index": begin,
            "end_index": end_index,
            "samples": len(segment),
            "temps_c": segment,
            "rise_c": round(segment[-1] - segment[0], 3),
            "trimmed_leading_samples": offset,
            "start_ts": readings[begin].get("ts"),
            "end_ts": readings[end_index].get("ts"),
            "interval_hours": interval_hours or _infer_interval(readings, begin,
                                                                end_index),
        })

    for i in range(1, len(temps)):
        if temps[i] >= peak - max_dip_c:
            peak = max(peak, temps[i])
            continue
        close(i - 1)
        start_index = i
        peak = temps[i]
    close(len(temps) - 1)

    logger.info("[TWIN] Episode scan: %d warming episode(s) in %d readings.",
                len(episodes), len(readings))
    return episodes


def _trim_leading_plateau(segment: Sequence[float], threshold: float,
                          sustain: int = 3) -> int:
    """Index of the last sample before the temperature departs its baseline.

    Returns an OFFSET into `segment`, so the caller keeps the final flat sample
    as the curve's starting point -- that reading is the appliance's true
    pre-excursion temperature and the fit needs it.

    Why this is more careful than it looks
    --------------------------------------
    A powered fridge does not sit still. Its compressor duty cycle sweeps the
    load between cut-in and cut-out, typically +-0.3 to +-0.8 degC, and a probe
    adds its own noise on top. The earlier implementation took `segment[0]` as
    the baseline and then tracked the running MINIMUM, so a normal downswing
    lowered the baseline and the next normal upswing cleared the threshold -- it
    declared the excursion to have started in the middle of ordinary cycling,
    hours before the power actually went off.

    The consequence was not a slightly worse fit. Those retained flat samples
    sit at the start of the curve where Newton's law expects the steepest
    descent, so the fitted slope is dragged toward zero and `k` comes out far
    too LOW -- meaning the appliance is reported as holding far longer than it
    really does, which is the dangerous direction to be wrong in. Measured over
    a sweep of five true `k` values (0.15 to 2.5/hour), three probe-noise levels
    and two duty-cycle amplitudes: the old rule was wrong by a median of 57% and
    by as much as 70%, and it was biased LOW in every single case. This rule is
    wrong by a median of 3%. Episodes that used to be rejected on R^2 now fit,
    which is what makes automatic calibration from live telemetry actually work
    rather than merely run.

    Two changes do that work:

    * The baseline is the MEDIAN of a leading window, not the first sample and
      not a running minimum, so one cold swing cannot move it.
    * Departure must be SUSTAINED for `sustain` samples and must clear a bar set
      from the plateau's own observed spread rather than from a fixed constant.
      An appliance whose duty cycle swings +-0.8 degC has to be allowed to swing
      +-0.8 degC without that being mistaken for the start of an outage.
    """
    n = len(segment)
    if n < 3:
        return 0
    # Enough of a window to have a median, never so much that a short episode
    # measures its baseline from its own warming.
    lead = max(3, min(n // 4, 24))
    head = list(segment[:lead])
    baseline = statistics.median(head)
    # The plateau's own half-range: what this appliance's cycling actually does,
    # rather than what a threshold constant assumes it does.
    spread = (max(head) - min(head)) / 2.0
    bar = baseline + max(threshold, 2.0 * spread)
    for i in range(1, n):
        window = range(i, min(i + sustain, n))
        if all(segment[j] > bar for j in window):
            return max(i - 1, 0)
    return 0


def _infer_interval(readings: Sequence[dict], start: int, end: int) -> float:
    """Sampling interval in hours, from timestamps when they are present."""
    a = _parse(readings[start].get("ts"))
    b = _parse(readings[end].get("ts"))
    span = end - start
    if a and b and span > 0:
        hours = (b - a).total_seconds() / 3600.0
        if hours > 0:
            interval = hours / span
            if not (MIN_PLAUSIBLE_INTERVAL_HOURS <= interval
                    <= MAX_PLAUSIBLE_INTERVAL_HOURS):
                # Returned anyway, NOT replaced with a plausible-looking default:
                # calibration rejects it by name and the history records why. A
                # silent substitution here would turn a data fault into a
                # confident wrong answer.
                logger.warning(
                    "[TWIN] Timestamps imply a %.4g s sampling interval across %d "
                    "readings. That is not a logger; it is most likely a replayed "
                    "buffer stamped with arrival times. The episode will be "
                    "rejected rather than fitted.", interval * 3600, span + 1)
            return interval
    return 1.0 / 12.0  # 5-minute default


# ---------------------------------------------------------------------------
@dataclass
class TwinRegistry:
    """Every appliance twin, persisted between runs."""

    twins: dict[str, AssetTwin] = field(default_factory=dict)
    version: str = "1.0"

    def __len__(self) -> int:
        return len(self.twins)

    def __iter__(self):
        return iter(self.twins.values())

    def get(self, asset_id: str) -> AssetTwin | None:
        return self.twins.get(asset_id)

    def upsert_from_asset_record(self, record: dict) -> AssetTwin:
        """Add a new twin, or update a known one's metadata WITHOUT resetting it.

        Metadata (facility, product, doses) follows configuration. Learned
        parameters do not: re-running the pipeline must never throw away a
        twin's accumulated calibration, which would silently discard the only
        real evidence the system has.
        """
        asset_id = record["asset_id"]
        existing = self.twins.get(asset_id)
        if existing is None:
            twin = AssetTwin.from_asset_record(record)
            self.twins[asset_id] = twin
            logger.info("[TWIN] Created twin for %s (prior k=%.3f, uncalibrated).",
                        asset_id, twin.k.value)
            return twin

        existing.facility_id = record.get("facility_id", existing.facility_id)
        existing.product = record.get("product", existing.product)
        existing.kind = record.get("kind", existing.kind)
        existing.doses = int(record.get("doses", existing.doses))
        existing.setpoint_c = float(record.get("setpoint_c", existing.setpoint_c))
        if not existing.accepted_calibrations:
            # Still on the prior, so configuration may legitimately change it.
            existing.k = ParameterEstimate.from_prior(
                float(record.get("k_per_hour", existing.k.value)))
            existing.latent_reserve_hours = float(
                record.get("latent_reserve_hours", existing.latent_reserve_hours))
        return existing

    def ingest(self, asset_id: str, readings: Sequence[dict], ambient_c: float,
               source: str = "field", interval_hours: float | None = None) -> list[dict]:
        """Scan a telemetry stream for episodes and calibrate on each."""
        twin = self.twins.get(asset_id)
        if twin is None:
            logger.warning("[TWIN] No twin for %s, readings ignored.", asset_id)
            return []

        outcomes = []
        for episode in detect_warming_episodes(readings, ambient_c,
                                               interval_hours=interval_hours):
            event = twin.calibrate_from_episode(
                episode["temps_c"], episode["interval_hours"], ambient_c,
                source=source, timestamp=episode.get("end_ts"))
            outcomes.append({**{k: v for k, v in episode.items() if k != "temps_c"},
                             "event": event.as_dict()})
        return outcomes

    def summary(self) -> list[dict]:
        return [t.summary() for t in self.twins.values()]

    def as_dict(self) -> dict:
        return {"version": self.version, "generated_at": _now(),
                "twins": {k: t.as_dict() for k, t in self.twins.items()}}

    @classmethod
    def from_dict(cls, data: dict) -> "TwinRegistry":
        return cls(twins={k: AssetTwin.from_dict(v)
                          for k, v in (data.get("twins") or {}).items()},
                   version=data.get("version", "1.0"))

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.as_dict(), indent=1), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: str | Path) -> "TwinRegistry":
        path = Path(path)
        if not path.exists():
            return cls()
        try:
            return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except Exception as exc:
            logger.warning("[TWIN] Could not read %s (%s), starting empty. "
                           "Accumulated calibration is NOT silently discarded: "
                           "move the file aside rather than letting this recur.",
                           path, exc)
            return cls()
