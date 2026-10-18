"""Configuration for the breakdown model and its pipelines.

One dataclass, built from `parameters.yml` (`breakdown_model:`) by the Kedro
pipeline and from the same defaults by the service, so the two can never train
or score with different settings unless somebody changes the file.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields

#: Appliance kinds that can break down in the sense this model predicts: a
#: powered unit whose compressor, controls or seal can fail. A passive cooler
#: box or a cargo box has no mechanism to fail; it runs out of ice, which the
#: deterministic storage-risk engine already models.
ELIGIBLE_KINDS = ("ice_lined_refrigerator", "domestic_refrigerator",
                  "blood_bank_refrigerator", "fridge", "freezer",
                  "solar_direct_drive_refrigerator")

#: Recognised failure modes for a recorded breakdown. "other" and "unknown"
#: exist because a technician's report is not always specific, and a breakdown
#: with an unknown cause is still a breakdown.
FAILURE_MODES = ("compressor", "door_seal", "thermostat", "electrical",
                 "refrigerant_leak", "fan", "other", "unknown")


@dataclass(frozen=True)
class BreakdownConfig:
    # --- preprocessing -----------------------------------------------------
    #: Readings are resampled onto this grid, the same for training and
    #: scoring, so a 5-minute probe and a 30-minute logger produce the same
    #: features.
    grid_minutes: int = 30
    #: Physically possible range for a probe inside a cold-chain appliance.
    #: Outside it the value is a fault code or a broken probe, not a fridge.
    min_valid_c: float = -40.0
    max_valid_c: float = 60.0
    #: A reading this far in the future (device clock drift) is refused.
    max_future_skew_minutes: float = 10.0
    #: Readings before this year are a reset real-time clock, not history.
    min_valid_year: int = 2015
    #: A probe that reports the identical value for this long is stuck.
    stuck_hours: float = 6.0
    #: Single-sample spikes further than this from the local median, with both
    #: neighbours close to it, are glitches. A real excursion lasts longer.
    spike_threshold_c: float = 3.0
    #: Timezone given to timestamps that arrive without one.
    naive_timezone: str = "Africa/Johannesburg"

    # --- features ----------------------------------------------------------
    #: Temperature limits used for excursion features when an appliance has
    #: none registered.
    default_lower_c: float = 2.0
    default_upper_c: float = 8.0
    default_setpoint_c: float = 5.0
    #: A day needs at least this share of its grid slots filled to count.
    min_day_coverage: float = 0.25

    # --- survival target ---------------------------------------------------
    #: Edges of the discrete time bins, in days after the landmark. The model
    #: learns a hazard per bin; survival is their product.
    bin_edges_days: tuple[int, ...] = (0, 7, 14, 30, 60, 90)
    #: Horizons reported by the API.
    horizons_days: tuple[int, ...] = (7, 30, 90)
    #: One landmark every this many days per appliance in the training set.
    landmark_every_days: int = 2
    #: History needed before an appliance-day can be a landmark.
    min_history_days: int = 7

    # --- model -------------------------------------------------------------
    learning_rate: float = 0.05
    max_iter: int = 300
    max_leaf_nodes: int = 15
    min_samples_leaf: int = 40
    l2_regularization: float = 1.0
    random_state: int = 7

    # --- validation and promotion -----------------------------------------
    #: Share of the timeline (latest part) held out for validation.
    validation_fraction: float = 0.25
    #: A candidate needs at least this many breakdowns to learn from and to
    #: be judged on, or it is not promoted.
    min_train_events: int = 20
    min_validation_events: int = 5
    #: Concordance a model must reach to be used at all (0.5 is a coin).
    min_c_index: float = 0.60
    #: The candidate must beat the no-skill baseline's integrated Brier score
    #: by at least this fraction.
    min_brier_improvement: float = 0.02
    #: And may not be worse than the current production model on the same
    #: validation data by more than these tolerances.
    champion_c_tolerance: float = 0.01
    champion_brier_tolerance: float = 0.02

    # --- data provenance ---------------------------------------------------
    #: Readings and breakdowns recorded in this installation join the
    #: training data once this many real breakdowns have been logged.
    min_field_breakdowns: int = 5
    #: The simulated bootstrap fleet is dropped once this many real
    #: breakdowns are on record.
    field_only_after_breakdowns: int = 30
    #: Bootstrap fleet size and length.
    sim_appliances: int = 48
    sim_days: int = 540
    sim_seed: int = 20261018

    # --- drift -------------------------------------------------------------
    psi_bins: int = 10
    psi_moderate: float = 0.10
    psi_significant: float = 0.25
    ks_alpha: float = 0.01
    #: Share of features that must drift significantly to call the data
    #: drifted as a whole.
    drift_feature_share: float = 0.20
    #: Drop in concordance on matured recent outcomes that counts as model
    #: (performance) drift.
    performance_c_drop: float = 0.05

    # --- continuous training ----------------------------------------------
    retrain_after_new_readings: int = 5000
    retrain_after_new_breakdowns: int = 1
    retrain_every_hours: float = 24.0
    min_hours_between_trainings: float = 1.0
    score_every_minutes: float = 60.0
    worker_poll_seconds: float = 60.0

    # --- risk tiers --------------------------------------------------------
    #: Probability of breakdown within 30 days at which an appliance is
    #: labelled "high" or "elevated". Only a label: ranking is by probability.
    high_risk_30d: float = 0.30
    elevated_risk_30d: float = 0.10

    @property
    def bins(self) -> list[tuple[int, int]]:
        e = self.bin_edges_days
        return [(int(e[i]), int(e[i + 1])) for i in range(len(e) - 1)]

    @property
    def max_horizon_days(self) -> int:
        return int(self.bin_edges_days[-1])

    @property
    def slots_per_day(self) -> int:
        return int(round(24 * 60 / self.grid_minutes))

    def as_dict(self) -> dict:
        d = asdict(self)
        d["bin_edges_days"] = list(self.bin_edges_days)
        d["horizons_days"] = list(self.horizons_days)
        return d

    @classmethod
    def from_params(cls, params: dict | None) -> BreakdownConfig:
        """Build from a parameters mapping, ignoring unknown keys loudly."""
        params = dict(params or {})
        known = {f.name for f in fields(cls)}
        unknown = sorted(set(params) - known)
        if unknown:
            raise ValueError(f"Unknown breakdown_model parameters: {unknown}")
        for key in ("bin_edges_days", "horizons_days"):
            if key in params:
                params[key] = tuple(int(v) for v in params[key])
        cfg = cls(**params)
        cfg.validate()
        return cfg

    def validate(self) -> None:
        e = self.bin_edges_days
        if len(e) < 2 or e[0] != 0 or any(b <= a for a, b in zip(e, e[1:], strict=False)):
            raise ValueError("bin_edges_days must start at 0 and increase strictly")
        if any(h not in e for h in self.horizons_days):
            raise ValueError("every horizon must be a bin edge")
        if not 0 < self.validation_fraction < 0.9:
            raise ValueError("validation_fraction must be in (0, 0.9)")
        if 24 * 60 % self.grid_minutes:
            raise ValueError("grid_minutes must divide a day")


DEFAULT_CONFIG = BreakdownConfig()

__all__ = ["BreakdownConfig", "DEFAULT_CONFIG", "ELIGIBLE_KINDS", "FAILURE_MODES"]
