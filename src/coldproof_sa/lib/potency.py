"""Pharmaceutical potency / thermal-exposure model.

Replaces the fish shelf-life table (`_spoilage_loss_fraction`, a one-sided linear
ramp above -18 degC) with a model appropriate to 2-8 degC biologicals.

Three departures from the fish model, all of them material:

1.  **Two-sided.** Fish cargo only fails upward. A 2-8 degC vaccine fails in BOTH
    directions, and the downward failure is the one the installed base of tooling
    cannot see: WHO vaccine vial monitors respond to accumulated heat only and are
    blind to freezing (Matthias et al. 2007 found 21.9% of storage devices and
    35.3% of transport shipments in developing countries exposed vaccines to
    freezing temperatures). For an aluminium-adjuvanted product a single freeze is
    an irreversible, total loss with no graded ramp.

2.  **Cumulative, not peak.** The fish model scored the PEAK temperature of a trip.
    Vaccine potency loss is the integral of an Arrhenius rate over the whole
    life of the vial, across every leg and every storage episode. Two hours at
    20 degC today is added to what the vial already spent in a depot last month.

3.  **Anchored to a published standard.** Heat exposure is expressed as a
    percentage of the product's WHO VVM category budget, so the number a nurse
    sees is the same quantity the VVM dot on the vial is trying to show -- but
    computed continuously, quantitatively, and BEFORE the dot changes colour.

Units: temperatures in degC at the API boundary, Kelvin internally. Time in hours.

Scientific status: the Arrhenius formulation and the MKT definition are standard
(ICH Q1A(R2); USP General Chapter <1079>). The VVM-budget normalisation is an
engineering approximation used to produce an interpretable index -- it is NOT a
substitute for a manufacturer's stability data, and any operational deployment
must parameterise `ProductProfile` from the product's own stability dossier.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable, Sequence

# Universal gas constant, J/(mol K)
R_GAS = 8.314462618

# ICH / USP <1079> conventional default activation energy for MKT, J/mol.
# Chosen so that dH/R = 10_000 K exactly, the value used in most MKT software.
DEFAULT_ACTIVATION_ENERGY_J_PER_MOL = 83_144.62618

KELVIN_OFFSET = 273.15

# WHO PQS E006/IN05.4, Table 1a: maximum time to the VVM end point, as
# (days at +37 degC, (second temperature degC, days at that temperature)).
# The specification states each category as an Arrhenius reaction rate
# defined by two points, so the activation energy a VVM actually integrates is
# fixed by those two points. It is NOT the 83.1 kJ/mol ICH convention used for
# mean kinetic temperature: for VVM30/14/11/7 the spec implies about 119 kJ/mol
# (193 days at 25 degC against 30 at 37 degC), and for VVM2 about 106 kJ/mol.
# Using the MKT convention for the budget overstated heat damage below 37 degC
# and understated it above, so the "% of VVM budget" was not the quantity the
# dot on the vial shows. The budget now uses these; MKT keeps the convention.
VVM_SPEC_POINTS: dict[float, tuple[float, tuple[float, float]]] = {
    30.0: (30.0, (25.0, 193.0)),
    14.0: (14.0, (25.0, 90.0)),
    11.0: (11.0, (25.0, 71.0)),
    7.0: (7.0, (25.0, 45.0)),
    2.0: (2.0, (5.0, 225.0)),
    1.0: (1.0, (5.0, 100.0)),
    0.5: (0.5, (25.0, 2.0)),
}
VVM_SPEC_SOURCE = "WHO/PQS/E006/IN05.4, Table 1a (maximum time to end point)"


def vvm_activation_energy_j_per_mol(vvm_days_at_37c: float | None) -> float | None:
    """Activation energy implied by a WHO VVM category's two specified points."""
    if vvm_days_at_37c is None:
        return None
    spec = VVM_SPEC_POINTS.get(float(vvm_days_at_37c))
    if spec is None:
        return None
    days_37, (t2_c, days_t2) = spec
    # rate is inversely proportional to time to end point
    return (R_GAS * math.log(days_t2 / days_37)
            / (1.0 / c_to_k(t2_c) - 1.0 / c_to_k(37.0)))


def c_to_k(temp_c: float) -> float:
    return float(temp_c) + KELVIN_OFFSET


# ---------------------------------------------------------------------------
# Product profile
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ProductProfile:
    """Thermal tolerance of one pharmaceutical product.

    Defaults describe a generic WHO-prequalified 2-8 degC freeze-sensitive
    liquid vaccine (the adjuvanted-combination case: hexavalent, HepB, PCV, HPV).
    Override per product from the manufacturer's stability data.
    """

    name: str = "generic_2_8_freeze_sensitive"

    # Label storage window.
    target_min_c: float = 2.0
    target_max_c: float = 8.0

    # Freeze behaviour. Aluminium-adjuvanted liquid vaccines lose potency
    # irreversibly on a single freeze-thaw; the adjuvant aggregates and does not
    # re-disperse. `freeze_point_c` is slightly below 0 degC because the
    # formulation is a salt solution, not pure water.
    freeze_sensitive: bool = True
    freeze_point_c: float = -0.5
    # Minutes below freeze_point_c required to call the product lost. Kept small
    # and explicit rather than instantaneous, so single-sample sensor noise does
    # not condemn a batch.
    freeze_dwell_minutes: float = 15.0

    # WHO VVM category: days to the discard endpoint at a sustained 37 degC.
    # VVM30 = 30 (HepB, BCG, TT), VVM14 = 14 (measles, MMR), VVM7 = 7 (DTP-family),
    # VVM2 = 2 (OPV). Set to None for products carrying no VVM.
    vvm_days_at_37c: float | None = 30.0

    # Activation energy used for MEAN KINETIC TEMPERATURE. The ICH / USP
    # <1079> convention (dH/R = 10,000 K) unless the stability dossier says
    # otherwise. The heat BUDGET uses `budget_activation_energy_j_per_mol`.
    activation_energy_j_per_mol: float = DEFAULT_ACTIVATION_ENERGY_J_PER_MOL
    # Activation energy for the heat budget. None means: take it from the WHO
    # VVM category (`VVM_SPEC_POINTS`), so the budget integrates the same
    # kinetics as the vial monitor. Set it only from product stability data.
    budget_activation_energy_override: float | None = None

    # Excursions at or below this temperature accrue no heat damage. The WHO
    # convention treats the upper label limit as the accrual threshold.
    heat_accrual_threshold_c: float = 8.0

    # --- descriptive fields -------------------------------------------
    # None of the following enters the physics. They exist so the product can
    # be CHOSEN and UNDERSTOOD by a person rather than typed in as a key, and so
    # a dose count means something: a nurse counts vials, the risk engine counts
    # doses, and the conversion has to live somewhere explicit.
    display_name: str = ""
    # Typical WHO/UNICEF presentation. It is TYPICAL, not authoritative: the
    # vial in the fridge is whatever the depot sent, and the register lets a
    # site override it. Never quote a dose count computed from this as though it
    # were counted.
    doses_per_vial: int = 1
    presentation: str = ""
    epi_schedule: str = ""
    storage_note: str = ""
    # Where the thermal figures came from. A stability claim without a source is
    # an assertion, and this field is what stops one being made silently.
    stability_source: str = ""

    # --- the asymmetry that the UI has to teach ------------------------
    # Heat damage and freeze damage are NOT two versions of the same thing, and
    # a system that presents them as a matching pair of limits teaches the wrong
    # model of the product.
    #
    #   FREEZING is a threshold. One excursion below `freeze_point_c` for
    #   `freeze_dwell_minutes` destroys an aluminium-adjuvanted vaccine
    #   irreversibly. Duration barely matters past the threshold, recovery is
    #   impossible, and a vaccine vial monitor registers nothing at all.
    #
    #   HEAT is a budget. Nothing is destroyed by touching 9 degC. Damage
    #   accrues with time AND temperature through the Arrhenius term, so an hour
    #   at 20 degC and a week at 10 degC are commensurable, and the VVM is a
    #   physical integrator of exactly that budget.
    #
    # So there is no "spoiling point" to put beside the freezing point. Asking
    # for the temperature at which a vaccine spoils is like asking for the speed
    # at which a car runs out of fuel. `target_max_c` is the LABEL LIMIT, which
    # is a regulatory boundary rather than a destruction threshold, and
    # `vvm_days_at_37c` is the budget.
    heat_damage_is_cumulative: bool = True

    # --- products with no vial monitor -----------------------------------
    # A product with `vvm_days_at_37c=None` has no heat budget to spend, so the
    # budget rule can never fire for it. Left at that, blood held at 20 degC
    # for a day would still come back `usable`, because nothing in the verdict
    # looked at it. For such products the rule is a time limit instead: total
    # hours spent above `heat_accrual_threshold_c`. Any time above it sends the
    # stock to `review`; more than this limit sends it to `discard`. None means
    # no time limit is configured, and the product then relies on the budget.
    max_hours_above_window: float | None = None
    # A ceiling that must never be crossed, for products whose rules say so.
    # Red cells may be stored at 2 to 6 degC and must never go above 10 degC,
    # even in transit; a unit that did is discarded whatever the time. None
    # means the product has no such ceiling (vaccines: heat is a budget).
    absolute_max_c: float | None = None

    @property
    def budget_activation_energy_j_per_mol(self) -> float:
        """The activation energy the heat budget integrates."""
        if self.budget_activation_energy_override is not None:
            return float(self.budget_activation_energy_override)
        from_vvm = vvm_activation_energy_j_per_mol(self.vvm_days_at_37c)
        return from_vvm if from_vvm is not None else self.activation_energy_j_per_mol

    def heat_rate_vs(self, temp_c: float, reference_c: float) -> float:
        """Budget-consumption rate at `temp_c` relative to `reference_c`."""
        ea_over_r = self.budget_activation_energy_j_per_mol / R_GAS
        return math.exp(ea_over_r * (1.0 / c_to_k(reference_c) - 1.0 / c_to_k(temp_c)))

    @property
    def label(self) -> str:
        """A name for a human. Falls back to the key rather than being empty."""
        return self.display_name or self.name.replace("_", " ").title()

    @property
    def vvm_class(self) -> str:
        """WHO VVM category, from the days-to-endpoint figure."""
        if self.vvm_days_at_37c is None:
            return "none"
        for days, name in ((30, "VVM30"), (14, "VVM14"), (7, "VVM7"), (2, "VVM2")):
            if abs(self.vvm_days_at_37c - days) < 0.5:
                return name
        return "VVM%g" % self.vvm_days_at_37c

    def doses_from_vials(self, vials: int) -> int:
        return int(vials) * max(1, int(self.doses_per_vial))

    def as_dict(self) -> dict:
        """Everything a picker or a product card needs, in one payload."""
        return {
            "key": self.name,
            "name": self.name,
            "label": self.label,
            "display_name": self.label,
            "target_min_c": self.target_min_c,
            "target_max_c": self.target_max_c,
            "storage_window_c": [self.target_min_c, self.target_max_c],
            "freeze_sensitive": self.freeze_sensitive,
            "freeze_point_c": self.freeze_point_c,
            "freeze_dwell_minutes": self.freeze_dwell_minutes,
            "vvm_days_at_37c": self.vvm_days_at_37c,
            "vvm_class": self.vvm_class,
            "heat_accrual_threshold_c": self.heat_accrual_threshold_c,
            "heat_damage_is_cumulative": self.heat_damage_is_cumulative,
            "max_hours_above_window": self.max_hours_above_window,
            "absolute_max_c": self.absolute_max_c,
            "activation_energy_j_per_mol": self.activation_energy_j_per_mol,
            "budget_activation_energy_j_per_mol": round(
                self.budget_activation_energy_j_per_mol, 1),
            "budget_kinetics_source": (
                "stability data override"
                if self.budget_activation_energy_override is not None
                else VVM_SPEC_SOURCE
                if vvm_activation_energy_j_per_mol(self.vvm_days_at_37c) is not None
                else "ICH MKT convention (no VVM category)"),
            "q10_at_5c": round(self.q10_at(5.0), 3),
            "doses_per_vial": self.doses_per_vial,
            "presentation": self.presentation,
            "epi_schedule": self.epi_schedule,
            "storage_note": self.storage_note,
            "stability_source": self.stability_source,
            # Said once, in the payload, so every surface says the same thing.
            "spoil_point_c": None,
            "spoil_point_note": (
                "There is no single spoiling temperature. Freezing is a "
                "threshold: one excursion below "
                f"{self.freeze_point_c} degC for "
                f"{self.freeze_dwell_minutes:.0f} minutes is irreversible for a "
                "freeze-sensitive product. Heat is a budget: damage accrues with "
                "time and temperature, and "
                + (f"{self.vvm_class} means the WHO vial monitor reaches its "
                   f"discard endpoint after {self.vvm_days_at_37c:g} days at a "
                   "sustained 37 degC."
                   if self.vvm_days_at_37c is not None
                   else "this product carries no VVM, so the budget is tracked "
                        "by the engine alone.")),
        }

    def q10_at(self, temp_c: float) -> float:
        """Rate multiplier for a 10 degC rise starting at `temp_c`.

        Reported for interpretability: Q10 is what a clinician or reviewer
        recognises, while the engine integrates the Arrhenius form it is
        derived from. They are the same model. Computed with the budget
        kinetics, because that is the rate the heat budget is spent at.
        """
        return self.heat_rate_vs(temp_c + 10.0, temp_c)


# ---------------------------------------------------------------------------
# Mean Kinetic Temperature
# ---------------------------------------------------------------------------
def mean_kinetic_temperature_c(
    temps_c: Sequence[float],
    activation_energy_j_per_mol: float = DEFAULT_ACTIVATION_ENERGY_J_PER_MOL,
    weights_hours: Sequence[float] | None = None,
) -> float:
    """Mean Kinetic Temperature (degC), per ICH Q1A(R2) / USP <1079>.

        MKT = (dH/R) / -ln( sum(w_i * exp(-dH/(R*T_i))) / sum(w_i) )

    MKT is the single isothermal temperature that would inflict the same
    cumulative thermal damage as the observed varying profile. It is higher than
    the arithmetic mean whenever the profile has excursions -- which is the whole
    point: a fridge that averages 5 degC but spikes to 25 degC every afternoon is
    not a 5 degC fridge, and MKT is the number that says so.

    `weights_hours` lets unevenly sampled traces be weighted by dwell time.
    """
    temps = [float(t) for t in temps_c]
    if not temps:
        raise ValueError("temps_c must be non-empty")

    if weights_hours is None:
        weights = [1.0] * len(temps)
    else:
        weights = [float(w) for w in weights_hours]
        if len(weights) != len(temps):
            raise ValueError("weights_hours must match temps_c in length")
        if any(w < 0 for w in weights):
            raise ValueError("weights_hours must be non-negative")

    total_w = sum(weights)
    if total_w <= 0:
        raise ValueError("weights_hours must sum to a positive value")

    dh_over_r = activation_energy_j_per_mol / R_GAS
    acc = sum(w * math.exp(-dh_over_r / c_to_k(t)) for t, w in zip(temps, weights))
    return dh_over_r / -math.log(acc / total_w) - KELVIN_OFFSET


# ---------------------------------------------------------------------------
# Cumulative exposure state
# ---------------------------------------------------------------------------
def _minutes_text(hours: float) -> str:
    """Hours as minutes for a person: "under 1 min" rather than "0 min"."""
    minutes = hours * 60.0
    return "under 1 min" if 0 < minutes < 1 else f"{minutes:.0f} min"


@dataclass
class ExposureState:
    """Running thermal history of one consignment or one fridge load.

    Designed to be persisted between legs: a vial's budget travels with it from
    the provincial depot, through the transport leg, into the clinic fridge.
    Serialise with `as_dict()`, restore by constructing from those fields.
    """

    product: ProductProfile = field(default_factory=ProductProfile)

    # Arrhenius-integrated heat dose, in units of "equivalent hours at 37 degC".
    heat_dose_equiv_hours_37c: float = 0.0
    total_hours: float = 0.0

    # Dwell-weighted accumulators for MKT, kept incrementally so a long history
    # never has to be re-read from storage.
    _mkt_acc: float = 0.0
    _mkt_weight: float = 0.0

    # Freeze state. Once tripped, it stays tripped: freezing is irreversible and
    # the record must not be able to un-fail itself.
    freeze_event: bool = False
    # Total minutes at or below the freeze point, for the record.
    minutes_below_freeze_point: float = 0.0
    # The CURRENT unbroken run below the freeze point. The dwell rule is
    # judged on this, so isolated noise samples months apart cannot add up to
    # a freeze, while one sustained excursion of the dwell length always does.
    minutes_in_current_freeze_run: float = 0.0
    # Time spent above the product's heat-accrual threshold (its upper label
    # limit). Drives the verdict for products with no VVM budget.
    hours_above_threshold: float = 0.0
    min_temp_c: float | None = None
    max_temp_c: float | None = None

    # --- ingest ----------------------------------------------------------
    def observe(self, temp_c: float, hours: float) -> None:
        """Fold one dwell interval at `temp_c` lasting `hours` into the state."""
        temp_c = float(temp_c)
        hours = float(hours)
        if hours < 0:
            raise ValueError("hours must be non-negative")
        if hours == 0:
            return

        p = self.product
        self.total_hours += hours
        self.min_temp_c = temp_c if self.min_temp_c is None else min(self.min_temp_c, temp_c)
        self.max_temp_c = temp_c if self.max_temp_c is None else max(self.max_temp_c, temp_c)

        # MKT accumulators
        dh_over_r = p.activation_energy_j_per_mol / R_GAS
        self._mkt_acc += hours * math.exp(-dh_over_r / c_to_k(temp_c))
        self._mkt_weight += hours

        # Heat dose, normalised to the 37 degC reference rate so the number is
        # directly comparable to a VVM category expressed in days at 37 degC,
        # using the VVM category's own kinetics (see VVM_SPEC_POINTS).
        if temp_c > p.heat_accrual_threshold_c:
            self.hours_above_threshold += hours
            self.heat_dose_equiv_hours_37c += hours * p.heat_rate_vs(temp_c, 37.0)

        # Freeze accrual, judged on an unbroken run.
        if p.freeze_sensitive and temp_c <= p.freeze_point_c:
            self.minutes_below_freeze_point += hours * 60.0
            self.minutes_in_current_freeze_run += hours * 60.0
            if self.minutes_in_current_freeze_run >= p.freeze_dwell_minutes:
                self.freeze_event = True
        else:
            self.minutes_in_current_freeze_run = 0.0

    def observe_series(
        self,
        temps_c: Iterable[float],
        interval_hours: float,
    ) -> None:
        """Fold an evenly sampled trace (e.g. a logger download)."""
        for t in temps_c:
            self.observe(t, interval_hours)

    # --- read out --------------------------------------------------------
    @property
    def mkt_c(self) -> float | None:
        if self._mkt_weight <= 0:
            return None
        dh_over_r = self.product.activation_energy_j_per_mol / R_GAS
        return dh_over_r / -math.log(self._mkt_acc / self._mkt_weight) - KELVIN_OFFSET

    @property
    def vvm_budget_used_fraction(self) -> float | None:
        """Fraction of the product's VVM heat budget consumed, 0.0-1.0+.

        1.0 corresponds to the VVM discard endpoint. Values above 1.0 are
        reported rather than clamped, because "180% of budget" is operationally
        different information from "at the endpoint".
        """
        vvm = self.product.vvm_days_at_37c
        if not vvm:
            return None
        return self.heat_dose_equiv_hours_37c / (vvm * 24.0)

    @property
    def time_allowance_used_fraction(self) -> float | None:
        """For a product without a vial monitor: the share of its permitted
        time above the storage window already spent (1.0 = the limit). This is
        what "heat budget used" means for blood; None for vaccines."""
        limit = self.product.max_hours_above_window
        if self.product.vvm_days_at_37c is not None or not limit:
            return None
        return round(self.hours_above_threshold / limit, 6)

    def verdict(self) -> dict:
        """Disposition of the consignment, with the reason attached.

        Returns `status` in {"usable", "review", "discard"} and never returns a
        bare number: the reason is what a pharmacist has to act on and what the
        proof-of-cold record has to carry.
        """
        used = self.vvm_budget_used_fraction

        if self.freeze_event:
            return {
                "status": "discard",
                "reason": "freeze_excursion",
                "detail": (
                    f"{self.minutes_below_freeze_point:.0f} min at or below "
                    f"{self.product.freeze_point_c} degC; "
                    f"{self.product.name} is freeze-sensitive and loss is irreversible"
                ),
                "potency_recoverable": False,
                "mkt_c": self.mkt_c,
                "vvm_budget_used": used,
            }

        ceiling = self.product.absolute_max_c
        if ceiling is not None and self.max_temp_c is not None and self.max_temp_c > ceiling:
            return {
                "status": "discard",
                "reason": "above_absolute_maximum",
                "detail": (
                    f"reached {self.max_temp_c:.1f} degC; {self.product.label} "
                    f"must never exceed {ceiling:g} degC, in storage or in transit"
                ),
                "potency_recoverable": False,
                "mkt_c": self.mkt_c,
                "vvm_budget_used": used,
            }

        if used is not None and used >= 1.0:
            return {
                "status": "discard",
                "reason": "heat_budget_exhausted",
                "detail": (
                    f"{used * 100:.0f}% of the VVM{self.product.vvm_days_at_37c:g} "
                    f"heat budget consumed"
                ),
                "potency_recoverable": False,
                "mkt_c": self.mkt_c,
                "vvm_budget_used": used,
            }

        limit = self.product.max_hours_above_window
        if used is None and limit is not None and self.hours_above_threshold > 0:
            over = self.hours_above_threshold
            if over > limit:
                return {
                    "status": "discard",
                    "reason": "time_above_window_exceeded",
                    "detail": (
                        f"{_minutes_text(over)} above "
                        f"{self.product.heat_accrual_threshold_c:g} degC, beyond "
                        f"the {limit * 60:.0f}-minute limit for "
                        f"{self.product.name}; there is no vial monitor, so the "
                        "temperature record is the only evidence"
                    ),
                    "potency_recoverable": False,
                    "mkt_c": self.mkt_c,
                    "vvm_budget_used": used,
                }
            return {
                "status": "review",
                "reason": "time_above_window",
                "detail": (
                    f"{_minutes_text(over)} above "
                    f"{self.product.heat_accrual_threshold_c:g} degC, within the "
                    f"{limit * 60:.0f}-minute limit; quarantine and refer to the "
                    "issuing service before use"
                ),
                "potency_recoverable": True,
                "mkt_c": self.mkt_c,
                "vvm_budget_used": used,
            }

        if used is not None and used >= 0.5:
            return {
                "status": "review",
                "reason": "heat_budget_half_consumed",
                "detail": (
                    f"{used * 100:.0f}% of the heat budget consumed; "
                    "prioritise this stock for earliest use"
                ),
                "potency_recoverable": True,
                "mkt_c": self.mkt_c,
                "vvm_budget_used": used,
            }

        return {
            "status": "usable",
            "reason": "within_specification",
            "detail": (
                f"MKT {self.mkt_c:.2f} degC over {self.total_hours:.1f} h"
                if self.mkt_c is not None
                else "no exposure recorded"
            ),
            "potency_recoverable": True,
            "mkt_c": self.mkt_c,
            "vvm_budget_used": used,
        }

    def as_dict(self) -> dict:
        return {
            "product": self.product.name,
            "total_hours": round(self.total_hours, 4),
            "mkt_c": None if self.mkt_c is None else round(self.mkt_c, 4),
            "heat_dose_equiv_hours_37c": round(self.heat_dose_equiv_hours_37c, 6),
            "vvm_budget_used_fraction": (
                None
                if self.vvm_budget_used_fraction is None
                else round(self.vvm_budget_used_fraction, 6)
            ),
            "freeze_event": self.freeze_event,
            "minutes_below_freeze_point": round(self.minutes_below_freeze_point, 2),
            "minutes_in_current_freeze_run": round(self.minutes_in_current_freeze_run, 2),
            "hours_above_threshold": round(self.hours_above_threshold, 4),
            "time_allowance_used_fraction": self.time_allowance_used_fraction,
            "min_temp_c": self.min_temp_c,
            "max_temp_c": self.max_temp_c,
            "verdict": self.verdict(),
        }


# ---------------------------------------------------------------------------
# Catalogue of common EPI products
# ---------------------------------------------------------------------------
#
# VVM categories per WHO PQS convention. Freeze sensitivity per the standard
# adjuvanted/live distinction. VERIFY each against the specific SKU's package
# insert before any operational use -- these are programme-level defaults.
# ---------------------------------------------------------------------------
# The catalogue
#
# Every product on the South African Expanded Programme on Immunisation
# schedule, plus the non-vaccine cold-chain stock the same engine covers.
#
# All of these are 2-8 degC at SERVICE level, which is the level this system
# monitors. OPV is held frozen further up the chain, at the national and
# provincial stores, and that is noted per product rather than modelled here.
#
# `doses_per_vial` is the typical WHO/UNICEF presentation and is there to turn
# the vials a nurse counts into the doses the risk engine reports. It is not
# authoritative for any particular consignment: the asset register can override
# it, and a dose figure derived from it is an estimate, labelled as one.
#
# Freeze sensitivity is the field to get right, because it is the one the rest
# of the system cannot recover from. Lyophilised (freeze-dried) products
# tolerate freezing; liquid and aluminium-adjuvanted products do not, and are
# destroyed irreversibly by a single freeze-thaw while their vial monitor shows
# nothing.
# ---------------------------------------------------------------------------
EPI_PRODUCTS: dict[str, ProductProfile] = {
    "hexavalent_dtp_hepb_hib_ipv": ProductProfile(
        name="hexavalent_dtp_hepb_hib_ipv",
        display_name="Hexavalent (DTaP-IPV-Hib-HepB)",
        vvm_days_at_37c=7.0,
        freeze_sensitive=True,
        doses_per_vial=1,
        presentation="Liquid, single-dose prefilled syringe or vial",
        epi_schedule="6, 10 and 14 weeks, plus 18 months",
        storage_note="Aluminium-adjuvanted. A single freeze-thaw aggregates the "
                     "adjuvant irreversibly and the vial looks normal "
                     "afterwards. The most freeze-critical product on the "
                     "schedule, and the highest-value one per dose.",
        stability_source="WHO PQS / manufacturer label storage window 2-8 degC; "
                         "VVM7 category",
    ),
    "hepatitis_b": ProductProfile(
        name="hepatitis_b",
        display_name="Hepatitis B (monovalent, birth dose)",
        vvm_days_at_37c=30.0, freeze_sensitive=True,
        doses_per_vial=1,
        presentation="Liquid, single- or 10-dose vial",
        epi_schedule="Birth",
        storage_note="Aluminium-adjuvanted and freeze-sensitive. Relatively "
                     "heat-stable (VVM30), which is exactly the trap: the most "
                     "heat-tolerant products on the schedule tend to be the "
                     "most freeze-vulnerable.",
        stability_source="WHO PQS; VVM30 category",
    ),
    "pcv13": ProductProfile(
        name="pcv13",
        display_name="Pneumococcal conjugate (PCV13)",
        vvm_days_at_37c=30.0, freeze_sensitive=True,
        doses_per_vial=1,
        presentation="Liquid, single-dose prefilled syringe or vial",
        epi_schedule="6 and 14 weeks, plus 9 months",
        storage_note="Aluminium-adjuvanted, freeze-sensitive, and among the "
                     "most expensive doses in the programme.",
        stability_source="WHO PQS; VVM30 category",
    ),
    "hpv": ProductProfile(
        name="hpv",
        display_name="Human papillomavirus (HPV)",
        vvm_days_at_37c=30.0, freeze_sensitive=True,
        doses_per_vial=1,
        presentation="Liquid, single-dose prefilled syringe or vial",
        epi_schedule="Grade 5 school programme",
        storage_note="Aluminium-adjuvanted and freeze-sensitive. Delivered in "
                     "school campaigns, so it spends unusually long in "
                     "transport and in cooler boxes rather than in a fridge.",
        stability_source="WHO PQS; VVM30 category",
    ),
    "rotavirus": ProductProfile(
        name="rotavirus",
        display_name="Rotavirus (oral)",
        vvm_days_at_37c=14.0,
        # CORRECTION. This was `freeze_sensitive=False` for several revisions,
        # which is wrong and wrong in the unsafe direction: a frozen rotavirus
        # consignment would have been certified `usable`. The manufacturer's
        # own storage instruction is unambiguous -- "Do not freeze. Discard if
        # the vaccine has been frozen" -- for the liquid presentation, the
        # lyophilised vials, the diluent and the reconstituted vaccine alike.
        freeze_sensitive=True,
        doses_per_vial=1,
        presentation="Oral applicator (liquid) or lyophilised vial with diluent",
        epi_schedule="6 and 14 weeks",
        storage_note="Do not freeze; discard if frozen. Live attenuated and "
                     "heat-labile as well, so it is exposed on both sides of "
                     "the window.",
        stability_source="Rotarix prescribing information, storage and handling "
                         "('Do not freeze. Discard if the vaccine has been "
                         "frozen'); VVM14 category",
    ),
    "measles_rubella": ProductProfile(
        # Live attenuated and lyophilised: heat-labile, tolerates freezing.
        name="measles_rubella",
        display_name="Measles-rubella (MR)",
        vvm_days_at_37c=14.0, freeze_sensitive=False,
        doses_per_vial=10,
        presentation="Lyophilised, 10-dose vial with diluent",
        epi_schedule="6 and 12 months",
        storage_note="Freeze-dried, so freezing the sealed vial does not "
                     "destroy it -- but the DILUENT must never be frozen, and "
                     "once reconstituted the vaccine is discarded within six "
                     "hours. Heat is the real threat here.",
        stability_source="WHO PQS; VVM14 category",
    ),
    "bcg": ProductProfile(
        name="bcg",
        display_name="BCG (tuberculosis)",
        vvm_days_at_37c=30.0, freeze_sensitive=False,
        doses_per_vial=20,
        presentation="Lyophilised, 20-dose vial with diluent",
        epi_schedule="Birth",
        storage_note="Freeze-dried and freeze-tolerant. The diluent is not: "
                     "freeze the diluent and the vial is unusable. A 20-dose "
                     "presentation means one lost vial is twenty lost doses.",
        stability_source="WHO PQS; VVM30 category",
    ),
    "opv": ProductProfile(
        name="opv",
        display_name="Oral polio vaccine (bOPV)",
        vvm_days_at_37c=2.0, freeze_sensitive=False,
        doses_per_vial=20,
        presentation="Oral, 20-dose vial with dropper",
        epi_schedule="Birth and 6 weeks",
        storage_note="Held FROZEN at national and provincial stores and at "
                     "2-8 degC at service level, which is the level this system "
                     "monitors. The most heat-labile product on the schedule by "
                     "a wide margin: VVM2 means the discard endpoint is reached "
                     "in two days at 37 degC, so an outage costs OPV roughly "
                     "fifteen times what it costs a VVM30 product.",
        stability_source="WHO PQS; VVM2 category",
    ),
    "td": ProductProfile(
        name="td",
        display_name="Tetanus-diphtheria (Td)",
        vvm_days_at_37c=30.0, freeze_sensitive=True,
        doses_per_vial=1,
        presentation="Liquid, single- or 10-dose vial",
        epi_schedule="6 and 12 years",
        storage_note="Aluminium-adjuvanted and freeze-sensitive. Delivered "
                     "through school campaigns.",
        stability_source="WHO PQS; VVM30 category",
    ),
    # Non-vaccine cold-chain stock the same engine covers.
    "whole_blood_red_cells": ProductProfile(
        name="whole_blood_red_cells",
        display_name="Whole blood / packed red cells",
        target_min_c=2.0,
        target_max_c=6.0,
        freeze_sensitive=True,
        freeze_point_c=-0.5,
        vvm_days_at_37c=None,  # no VVM; governed by SANBS storage rules
        heat_accrual_threshold_c=6.0,
        # Conservative programme default, modelled on the common "30-minute
        # rule" for red cells out of controlled storage. Set it from the
        # issuing blood service's own SOP before operational use.
        max_hours_above_window=0.5,
        absolute_max_c=10.0,
        doses_per_vial=1,
        presentation="Single unit (approx. 280 mL)",
        epi_schedule="Not applicable, transfusion stock",
        storage_note="A 2-6 degC window, tighter than a vaccine's, and no vial "
                     "monitor at all: there is no physical indicator on the "
                     "bag, so the temperature record IS the evidence. "
                     "Haemolysis from freezing is irreversible.",
        stability_source="Storage 2-6 degC and never above 10 degC, as in "
                         "the UK Guidelines for the Blood Transfusion "
                         "Services and AABB Standards (1-10 degC in "
                         "transport); confirm against the issuing SANBS "
                         "or WCBS unit's SOP. The 30-minute limit above "
                         "6 degC is a configurable programme default "
                         "modelled on the common 30-minute rule, not a "
                         "blood-service figure",
    ),
}
