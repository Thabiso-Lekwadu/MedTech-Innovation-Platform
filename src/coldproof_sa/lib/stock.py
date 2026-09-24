"""Stock batches: what is inside a fridge, and how the fridge ages it.

## Why this exists

The appliance model answers a question about the **fridge**: how fast does
this unit warm when cooling stops, and how long until its air crosses a limit.
The potency model answers a question about the **vials**: how much of their
heat budget has been spent, and have they frozen.

Before this module the two were joined by a single `ExposureState` per
appliance. That treats everything that was ever in the fridge as one load with
one history, so a nurse who removed damaged vials and put fresh ones in got a
fresh delivery that had inherited the old stock's heat dose. A restart then
rebuilt that pooled history from the stored readings, so even a manual reset
did not last.

Here each delivery into an appliance is a `StockBatch` with its own time in
the fridge and its own exposure. The fridge drives every batch that is inside
it at the moment of a reading, and none that is not.

## How the fridge model drives the vial model

Three links, each one explicit and separately inspectable:

1. **Air to vial (thermal lag).** A probe measures air, or a buffered bottle.
   A vial inside a carton lags behind the air: it warms later and cools later.
   Modelled first order, `dT_vial/dt = (T_air - T_vial) / tau`, with `tau`
   chosen by packaging. The constants are indicative, not measured, which is
   why the verdict never relies on the lag alone (see point 3).

2. **Temperature to rate (Arrhenius acceleration).** Degradation rate scales
   as `exp(-Ea / (R T))`. The ratio of that rate at the vial's temperature to
   the rate at 5 degC storage is how many times faster the stock is ageing
   right now; the ratio to the 37 degC reference is how fast the WHO VVM
   budget is being spent. Both come from the same `ProductProfile` the rest of
   the system uses, so there is one model, not two.

3. **Fridge forecast to batch forecast.** The appliance's thermal model (the
   digital twin's calibrated `k` and latent reserve) projects the AIR
   temperature through an outage. Every batch is then integrated along that
   projection from its OWN current state, which gives, per batch, how long
   until it reaches review (half its budget) or discard. A fresh batch and a
   half-spent batch in the same fridge get different answers, because the
   fridge warms them identically but they start from different places.

## The conservative rule

Each batch carries two exposures:

* `at_probe` integrates the reading as measured. This is what the system did
  before, and what has been validated.
* `in_vial` integrates the lagged vial temperature.

The verdict is the WORSE of the two. The lag is there to explain and to
forecast, never to make stock look better than the probe says it is. During a
warm-up the probe reads hotter than the vials, so `at_probe` governs; during a
slow recovery the vials stay warm after the air has cooled, and `in_vial` can
govern. Freezing is judged on both, so a probe dipping below the freeze point
is never argued away by a carton.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable, Sequence

from .potency import (
    EPI_PRODUCTS,
    R_GAS,
    ExposureState,
    ProductProfile,
    c_to_k,
)

# Indicative first-order time constants, in hours, from air to vial contents.
# They are engineering estimates for small glass vials in the stated packaging,
# NOT measurements, and they are shown as such wherever they are used. A site
# with a buffered probe (probe in a glycol bottle, as WHO recommends) is already
# reading something close to product temperature and should use `as_probe`.
PACKAGING_TAU_HOURS: dict[str, float] = {
    "as_probe": 0.0,        # the probe already represents the product
    "loose_vials": 0.25,    # vials standing in a basket
    "carton": 0.75,         # vials in their secondary carton
    "shipping_box": 2.0,    # a closed insulated or multi-carton box
}
PACKAGING_LABELS: dict[str, str] = {
    "as_probe": "Same as probe (buffered probe, or no packaging information)",
    "loose_vials": "Loose vials in a basket",
    "carton": "Vials in their carton",
    "shipping_box": "Closed box of cartons",
}
DEFAULT_PACKAGING = "as_probe"

# The storage temperature an ageing factor is quoted against. 5 degC is the
# centre of the 2 to 8 degC window, so "3x" reads as "three times as fast as a
# fridge doing its job".
REFERENCE_STORAGE_C = 5.0

REMOVAL_REASONS = ("used", "discarded", "transferred", "returned", "correction")

_STATUS_RANK = {"usable": 0, "review": 1, "discard": 2}


# ---------------------------------------------------------------------------
# Arrhenius helpers
# ---------------------------------------------------------------------------
def arrhenius_factor(temp_c: float, reference_c: float,
                     product: ProductProfile) -> float:
    """Budget-consumption rate at `temp_c` divided by the rate at `reference_c`.

    Uses the product's budget kinetics (the WHO VVM category's two-point
    Arrhenius rate), so the ageing speed shown is the one the budget is spent at.
    """
    return product.heat_rate_vs(temp_c, reference_c)


def budget_burn_per_hour(temp_c: float, product: ProductProfile) -> float | None:
    """Fraction of the VVM budget spent per hour held at `temp_c`.

    Zero at or below the accrual threshold (the upper label limit), which is
    the WHO convention the rest of the system uses. None for a product with no
    VVM budget.
    """
    if not product.vvm_days_at_37c:
        return None
    if temp_c <= product.heat_accrual_threshold_c:
        return 0.0
    per_hour_equiv_37 = arrhenius_factor(temp_c, 37.0, product)
    return per_hour_equiv_37 / (product.vvm_days_at_37c * 24.0)


def ageing_now(temp_c: float | None, product: ProductProfile,
               used_fraction: float | None = None) -> dict:
    """How fast this product is ageing at `temp_c`, in terms a person can use."""
    if temp_c is None:
        return {"temp_c": None, "note": "No temperature yet."}
    if product.vvm_days_at_37c is None:
        # Blood has no published Arrhenius ageing rate and no vial monitor, so
        # an "ageing x times faster" figure would be invented. Its rule is time
        # above the storage window, reported by time_allowance_used_fraction.
        limit = product.max_hours_above_window
        above = temp_c > product.heat_accrual_threshold_c
        return {"temp_c": round(float(temp_c), 2), "rate_vs_5c": None,
                "budget_burn_pct_per_hour": None, "counts_against_budget": above,
                "accrual_threshold_c": product.heat_accrual_threshold_c,
                "note": (f"At {temp_c:.1f} degC this is "
                         + (f"above {product.heat_accrual_threshold_c:g} degC: every minute counts "
                            f"against the {limit * 60:.0f}-minute allowance." if above and limit
                            else "inside the storage window: nothing is used up."))}
    factor = arrhenius_factor(temp_c, REFERENCE_STORAGE_C, product)
    burn = budget_burn_per_hour(temp_c, product)
    out = {
        "temp_c": round(float(temp_c), 2),
        "rate_vs_5c": round(factor, 3),
        "budget_burn_pct_per_hour": None if burn is None else round(burn * 100.0, 4),
        "counts_against_budget": bool(burn),
        "accrual_threshold_c": product.heat_accrual_threshold_c,
    }
    if burn and used_fraction is not None:
        out["hours_to_review_at_this_temp"] = (
            round(max(0.0, 0.5 - used_fraction) / burn, 2) if used_fraction < 0.5 else 0.0)
        out["hours_to_discard_at_this_temp"] = round(max(0.0, 1.0 - used_fraction) / burn, 2)
    if not burn:
        out["note"] = (f"At {temp_c:.1f} degC the stock ages about {factor:.1f}x "
                       f"as fast as at {REFERENCE_STORAGE_C:g} degC, but this is "
                       f"at or below {product.heat_accrual_threshold_c:g} degC, "
                       "so nothing is taken from the vial monitor budget.")
    else:
        out["note"] = (f"At {temp_c:.1f} degC the stock ages about {factor:.1f}x "
                       f"as fast as at {REFERENCE_STORAGE_C:g} degC and spends "
                       f"{burn * 100:.3f}% of its heat budget every hour.")
    return out


# ---------------------------------------------------------------------------
# Exposure (de)serialisation
# ---------------------------------------------------------------------------
def exposure_from_dict(product: ProductProfile, data: dict | None) -> ExposureState:
    """Rebuild an `ExposureState` from `ExposureState.as_dict()` output.

    Used to carry stock history in: the exposure a batch had when it arrived
    (from a consignment, or from the fridge's pooled record when existing stock
    is adopted as a batch). MKT is restored from its value and the hours it was
    computed over, which reproduces the accumulator exactly.
    """
    state = ExposureState(product=product)
    if not data:
        return state
    state.heat_dose_equiv_hours_37c = float(data.get("heat_dose_equiv_hours_37c") or 0.0)
    if not state.heat_dose_equiv_hours_37c and data.get("vvm_budget_used_fraction") \
            and product.vvm_days_at_37c:
        state.heat_dose_equiv_hours_37c = (float(data["vvm_budget_used_fraction"])
                                           * product.vvm_days_at_37c * 24.0)
    state.total_hours = float(data.get("total_hours") or 0.0)
    state.freeze_event = bool(data.get("freeze_event"))
    state.minutes_below_freeze_point = float(data.get("minutes_below_freeze_point") or 0.0)
    state.minutes_in_current_freeze_run = float(data.get("minutes_in_current_freeze_run") or 0.0)
    state.hours_above_threshold = float(data.get("hours_above_threshold") or 0.0)
    state.min_temp_c = data.get("min_temp_c")
    state.max_temp_c = data.get("max_temp_c")
    mkt = data.get("mkt_c")
    if mkt is not None and state.total_hours > 0:
        dh_over_r = product.activation_energy_j_per_mol / R_GAS
        state._mkt_weight = state.total_hours
        state._mkt_acc = state.total_hours * math.exp(-dh_over_r / c_to_k(float(mkt)))
    return state


# The vial curve inside one interval is integrated in segments no longer than
# this fraction of tau (and never longer than MAX_SEGMENT_HOURS), each booked at
# its exact mean temperature. One midpoint for a whole interval misjudged every
# threshold rule (heat accrual above 8 degC, blood's time above its window, the
# freeze run) whenever the vial crossed the threshold inside the interval.
SEGMENT_FRACTION_OF_TAU = 0.1
MAX_SEGMENT_HOURS = 5.0 / 60.0
MAX_SEGMENTS = 400


def vial_segments(start_c: float, air_c: float, hours: float,
                  tau_hours: float) -> list[tuple[float, float]]:
    """Exact first-order vial curve over one interval at constant air.

    Returns (mean temperature, hours) per segment; the last segment ends at the
    exact end temperature `air + (start - air) * exp(-hours / tau)`.
    """
    if hours <= 0:
        return []
    if not tau_hours or tau_hours <= 0:
        return [(air_c, hours)]
    seg = min(MAX_SEGMENT_HOURS, SEGMENT_FRACTION_OF_TAU * tau_hours)
    n = max(1, min(MAX_SEGMENTS, int(math.ceil(hours / seg))))
    dt = hours / n
    out = []
    t = start_c
    decay = math.exp(-dt / tau_hours)
    # exact mean of air + (t - air) e^{-s/tau} over [0, dt]
    mean_factor = tau_hours / dt * (1.0 - decay)
    for _ in range(n):
        out.append((air_c + (t - air_c) * mean_factor, dt))
        t = air_c + (t - air_c) * decay
    return out


def vial_end_temp(start_c: float, air_c: float, hours: float, tau_hours: float) -> float:
    if hours <= 0:
        return start_c
    if not tau_hours or tau_hours <= 0:
        return air_c
    return air_c + (start_c - air_c) * math.exp(-hours / tau_hours)


def worse_verdict(a: dict, b: dict) -> tuple[dict, str]:
    """The more severe of two verdicts, and which one it was ('probe'/'vial')."""
    ra = _STATUS_RANK.get(a.get("status"), 0)
    rb = _STATUS_RANK.get(b.get("status"), 0)
    if rb > ra:
        return b, "vial"
    if ra == rb:
        ua = a.get("vvm_budget_used") or 0.0
        ub = b.get("vvm_budget_used") or 0.0
        if ub > ua:
            return b, "vial"
    return a, "probe"


def _to_epoch(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# The batch
# ---------------------------------------------------------------------------
@dataclass
class StockBatch:
    """One delivery of one product into one appliance."""

    batch_id: str
    asset_id: str
    product_key: str
    added_epoch: float
    doses: int = 0
    vials: int | None = None
    doses_are_estimated: bool = False
    lot: str = ""
    expiry: str = ""
    packaging: str = DEFAULT_PACKAGING
    tau_hours: float | None = None
    source: str = "manual"          # manual | consignment | adopted
    consignment_id: str | None = None
    note: str = ""
    prior: dict = field(default_factory=dict)
    removed_epoch: float | None = None
    removal_reason: str | None = None
    initial_temp_c: float | None = None

    # Live state, rebuilt from readings; never persisted directly.
    at_probe: ExposureState = field(init=False)
    in_vial: ExposureState = field(init=False)
    vial_temp_c: float | None = field(init=False, default=None)
    last_air_c: float | None = field(init=False, default=None)
    readings_counted: int = field(init=False, default=0)

    def __post_init__(self) -> None:
        if self.product_key not in EPI_PRODUCTS:
            raise ValueError(f"Unknown product '{self.product_key}'.")
        if self.packaging not in PACKAGING_TAU_HOURS:
            raise ValueError(
                f"Unknown packaging '{self.packaging}'. Use one of "
                f"{', '.join(PACKAGING_TAU_HOURS)}.")
        if self.tau_hours is None:
            self.tau_hours = PACKAGING_TAU_HOURS[self.packaging]
        if self.tau_hours < 0:
            raise ValueError("tau_hours must be zero or positive")
        self.reset_exposure()

    # -- identity ---------------------------------------------------------
    @property
    def product(self) -> ProductProfile:
        return EPI_PRODUCTS[self.product_key]

    @property
    def active(self) -> bool:
        return self.removed_epoch is None

    def reset_exposure(self) -> None:
        """Back to what the batch had when it arrived. Replay rebuilds the rest."""
        self.at_probe = exposure_from_dict(self.product, self.prior)
        self.in_vial = exposure_from_dict(self.product, self.prior)
        self.vial_temp_c = self.initial_temp_c
        self.last_air_c = None
        self.readings_counted = 0

    # -- ingest -------------------------------------------------------------
    def observe(self, air_temp_c: float, hours: float, end_epoch: float) -> float:
        """Fold one interval ending at `end_epoch` into the batch.

        Only the part of the interval the batch was actually in the fridge is
        counted. Returns the hours counted.
        """
        if hours < 0:
            return 0.0
        start_epoch = end_epoch - hours * 3600.0
        lo = max(start_epoch, self.added_epoch)
        hi = end_epoch if self.removed_epoch is None else min(end_epoch, self.removed_epoch)
        if hi < lo or (hours > 0 and hi == lo):
            return 0.0
        counted = (hi - lo) / 3600.0 if hours > 0 else 0.0
        air = float(air_temp_c)

        if self.vial_temp_c is None:
            # First sight of the batch: assume the vials sit at the air
            # temperature unless the delivery told us otherwise.
            self.vial_temp_c = air
        # A zero-length interval (first reading, duplicate or late timestamp)
        # moves no heat, so it must not move the vials either: setting them to
        # the air here used to wipe out a warm delivery and any lag built up.
        if counted > 0:
            self.at_probe.observe(air, counted)
            for mean_c, dt in vial_segments(self.vial_temp_c, air, counted,
                                            self.tau_hours or 0.0):
                self.in_vial.observe(mean_c, dt)
            self.vial_temp_c = vial_end_temp(self.vial_temp_c, air, counted,
                                             self.tau_hours or 0.0)
        self.last_air_c = air
        self.readings_counted += 1
        return counted

    # -- read out -------------------------------------------------------------
    def verdict(self) -> dict:
        chosen, basis = worse_verdict(self.at_probe.verdict(), self.in_vial.verdict())
        out = dict(chosen)
        out["basis"] = basis
        return out

    def governing_exposure(self) -> ExposureState:
        return self.in_vial if self.verdict()["basis"] == "vial" else self.at_probe

    def remove(self, epoch: float, reason: str) -> None:
        if reason not in REMOVAL_REASONS:
            raise ValueError(f"Removal reason must be one of {', '.join(REMOVAL_REASONS)}.")
        if epoch < self.added_epoch:
            raise ValueError("A batch cannot be removed before it was added.")
        self.removed_epoch = epoch
        self.removal_reason = reason

    def record(self) -> dict:
        """The persistent fields, for the store."""
        return {
            "batch_id": self.batch_id, "asset_id": self.asset_id,
            "product_key": self.product_key, "doses": self.doses,
            "vials": self.vials, "doses_are_estimated": self.doses_are_estimated,
            "lot": self.lot, "expiry": self.expiry, "packaging": self.packaging,
            "tau_hours": self.tau_hours, "source": self.source,
            "consignment_id": self.consignment_id, "note": self.note,
            "prior": self.prior, "added_at": _iso(self.added_epoch),
            "removed_at": _iso(self.removed_epoch),
            "removal_reason": self.removal_reason,
            "initial_temp_c": self.initial_temp_c,
        }

    @classmethod
    def from_record(cls, row: dict) -> "StockBatch":
        return cls(
            batch_id=row["batch_id"], asset_id=row["asset_id"],
            product_key=row["product_key"],
            added_epoch=_to_epoch(row["added_at"]) or 0.0,
            doses=int(row.get("doses") or 0), vials=row.get("vials"),
            doses_are_estimated=bool(row.get("doses_are_estimated")),
            lot=row.get("lot") or "", expiry=row.get("expiry") or "",
            packaging=row.get("packaging") or DEFAULT_PACKAGING,
            tau_hours=row.get("tau_hours"), source=row.get("source") or "manual",
            consignment_id=row.get("consignment_id"), note=row.get("note") or "",
            prior=row.get("prior") or {},
            removed_epoch=_to_epoch(row.get("removed_at")),
            removal_reason=row.get("removal_reason"),
            initial_temp_c=row.get("initial_temp_c"),
        )

    def as_dict(self) -> dict:
        verdict = self.verdict()
        used = self.governing_exposure().vvm_budget_used_fraction
        product = self.product
        return {
            **self.record(),
            "active": self.active,
            "product_label": product.label,
            "vvm_class": product.vvm_class,
            "packaging_label": PACKAGING_LABELS.get(self.packaging, self.packaging),
            "tau_is_indicative": self.packaging != "as_probe",
            "days_in_fridge": round(
                ((self.removed_epoch or datetime.now(timezone.utc).timestamp())
                 - self.added_epoch) / 86400.0, 3),
            "air_temp_c": None if self.last_air_c is None else round(self.last_air_c, 2),
            "vial_temp_c": None if self.vial_temp_c is None else round(self.vial_temp_c, 2),
            "disposition": verdict["status"],
            "reason": verdict["reason"],
            "detail": verdict.get("detail", ""),
            "verdict_basis": verdict["basis"],
            "vvm_budget_used_fraction": None if used is None else round(used, 6),
            "time_allowance_used_fraction": self.governing_exposure().time_allowance_used_fraction,
            "freeze_event": self.at_probe.freeze_event or self.in_vial.freeze_event,
            "exposure_at_probe": self.at_probe.as_dict(),
            "exposure_in_vial": self.in_vial.as_dict(),
            "ageing_now": ageing_now(self.vial_temp_c, product, used),
            "carried_in": bool(self.prior),
            "readings_counted": self.readings_counted,
        }


# ---------------------------------------------------------------------------
# Fridge forecast -> batch forecast
# ---------------------------------------------------------------------------
def air_trajectory(fridge, start_c: float, ambient_c: float, hours: float,
                   step_hours: float = 5.0 / 60.0) -> list[tuple[float, float]]:
    """(hours from now, air temperature) through an outage, from the fridge model.

    `fridge` is anything with `temp_after(start, ambient, hours)`: a
    `FridgeThermalProfile` or a twin's `to_profile()`. The latent reserve and
    the calibrated decay constant are therefore both in the curve.
    """
    n = max(1, int(math.ceil(hours / step_hours)))
    return [(i * step_hours, float(fridge.temp_after(start_c, ambient_c, i * step_hours)))
            for i in range(n + 1)]


def project_batch(batch: StockBatch, trajectory: Sequence[tuple[float, float]]) -> dict:
    """Integrate one batch along an air trajectory from its current state."""
    probe = copy.deepcopy(batch.at_probe)
    vial = copy.deepcopy(batch.in_vial)
    vial_t = batch.vial_temp_c if batch.vial_temp_c is not None else trajectory[0][1]
    tau = batch.tau_hours or 0.0
    first_review = first_discard = None
    start_status = batch.verdict()["status"]
    prev_h = trajectory[0][0]
    peak_vial = vial_t
    for h, air in trajectory[1:]:
        dt = h - prev_h
        prev_h = h
        probe.observe(air, dt)
        for mean_c, seg in vial_segments(vial_t, air, dt, tau):
            vial.observe(mean_c, seg)
        vial_t = vial_end_temp(vial_t, air, dt, tau)
        peak_vial = max(peak_vial, vial_t)
        # Integrated to the horizon even after discard, so the values
        # reported "at the horizon" really are at the horizon.
        if first_discard is None:
            status = worse_verdict(probe.verdict(), vial.verdict())[0]["status"]
            if first_review is None and _STATUS_RANK[status] >= 1:
                first_review = h
            if status == "discard":
                first_discard = h
    final = worse_verdict(probe.verdict(), vial.verdict())[0]
    horizon = trajectory[-1][0]
    used = max(probe.vvm_budget_used_fraction or 0.0, vial.vvm_budget_used_fraction or 0.0)
    return {
        "batch_id": batch.batch_id,
        "product": batch.product_key,
        "doses": batch.doses,
        "status_now": start_status,
        "minutes_to_review": (0.0 if start_status in ("review", "discard")
                              else None if first_review is None
                              else round(first_review * 60.0, 1)),
        "minutes_to_discard": (0.0 if start_status == "discard"
                               else None if first_discard is None
                               else round(first_discard * 60.0, 1)),
        "status_at_horizon": final["status"],
        "budget_used_at_horizon": round(used, 5),
        "peak_vial_temp_c": round(peak_vial, 2),
        "horizon_hours": horizon,
    }


def project_outage(fridge, batches: Iterable[StockBatch], start_c: float,
                   ambient_c: float, hours: float = 24.0,
                   threshold_c: float = 8.0) -> dict:
    """The whole link in one call: fridge curve, then every batch along it."""
    trajectory = air_trajectory(fridge, start_c, ambient_c, hours)
    fridge_h = fridge.time_to_threshold_hours(start_c, ambient_c, threshold_c)
    per_batch = [project_batch(b, trajectory) for b in batches if b.active]
    per_batch.sort(key=lambda r: (
        float("inf") if r["minutes_to_review"] is None else r["minutes_to_review"],
        -(r["doses"] or 0)))
    # Thin the curve for display: every 15 minutes is plenty for a chart.
    keep = max(1, int(round(0.25 / (trajectory[1][0] - trajectory[0][0])))) \
        if len(trajectory) > 1 else 1
    return {
        "start_c": round(start_c, 2),
        "ambient_c": round(ambient_c, 2),
        "horizon_hours": hours,
        "fridge_minutes_to_limit": None if fridge_h is None else round(fridge_h * 60.0, 1),
        "limit_c": threshold_c,
        "air_curve": [{"hours": round(h, 3), "air_c": round(t, 2)}
                      for i, (h, t) in enumerate(trajectory) if i % keep == 0],
        "batches": per_batch,
        "note": ("The fridge model gives the air curve; each batch is then aged "
                 "along it from its own current state. Crossing the limit is not "
                 "the same as losing the stock: heat damage is a budget, so a "
                 "fresh batch can survive a breach that sends a half-spent one "
                 "to review."),
    }


def stock_summary(batches: Iterable[StockBatch]) -> dict:
    """Roll active batches up to what the appliance card needs."""
    active = [b for b in batches if b.active]
    if not active:
        return {"active_batches": 0, "doses": 0, "worst": None,
                "disposition": None}
    verdicts = [(b, b.verdict()) for b in active]
    worst_batch, worst = max(
        verdicts, key=lambda bv: (_STATUS_RANK.get(bv[1]["status"], 0),
                                  bv[1].get("vvm_budget_used") or 0.0))
    return {
        "active_batches": len(active),
        "doses": sum(int(b.doses or 0) for b in active),
        "by_status": {s: sum(1 for _, v in verdicts if v["status"] == s)
                      for s in ("usable", "review", "discard")},
        "worst": worst_batch.batch_id,
        "disposition": worst["status"],
        "reason": worst["reason"],
        "detail": f"Batch {worst_batch.batch_id}: {worst.get('detail', '')}",
    }
