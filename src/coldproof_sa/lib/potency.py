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

    # Arrhenius activation energy for thermal degradation of THIS product.
    activation_energy_j_per_mol: float = DEFAULT_ACTIVATION_ENERGY_J_PER_MOL

    # Excursions at or below this temperature accrue no heat damage. The WHO
    # convention treats the upper label limit as the accrual threshold.
    heat_accrual_threshold_c: float = 8.0

    def q10_at(self, temp_c: float) -> float:
        """Rate multiplier for a 10 degC rise starting at `temp_c`.

        Reported for interpretability: Q10 is what a clinician or reviewer
        recognises, while the engine integrates the Arrhenius form it is
        derived from. They are the same model, not two models.
        """
        t1 = c_to_k(temp_c)
        t2 = t1 + 10.0
        return math.exp(
            self.activation_energy_j_per_mol / R_GAS * (1.0 / t1 - 1.0 / t2)
        )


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
    minutes_below_freeze_point: float = 0.0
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
        # directly comparable to a VVM category expressed in days at 37 degC.
        if temp_c > p.heat_accrual_threshold_c:
            rate_ratio = math.exp(
                dh_over_r * (1.0 / c_to_k(37.0) - 1.0 / c_to_k(temp_c))
            )
            self.heat_dose_equiv_hours_37c += hours * rate_ratio

        # Freeze accrual
        if p.freeze_sensitive and temp_c <= p.freeze_point_c:
            self.minutes_below_freeze_point += hours * 60.0
            if self.minutes_below_freeze_point >= p.freeze_dwell_minutes:
                self.freeze_event = True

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
EPI_PRODUCTS: dict[str, ProductProfile] = {
    "hexavalent_dtp_hepb_hib_ipv": ProductProfile(
        name="hexavalent_dtp_hepb_hib_ipv",
        vvm_days_at_37c=7.0,
        freeze_sensitive=True,
    ),
    "hepatitis_b": ProductProfile(
        name="hepatitis_b", vvm_days_at_37c=30.0, freeze_sensitive=True
    ),
    "pcv13": ProductProfile(
        name="pcv13", vvm_days_at_37c=30.0, freeze_sensitive=True
    ),
    "hpv": ProductProfile(name="hpv", vvm_days_at_37c=30.0, freeze_sensitive=True),
    "measles_rubella": ProductProfile(
        # Live attenuated: heat-labile, but tolerates freezing.
        name="measles_rubella", vvm_days_at_37c=14.0, freeze_sensitive=False
    ),
    "bcg": ProductProfile(
        name="bcg", vvm_days_at_37c=30.0, freeze_sensitive=False
    ),
    "opv": ProductProfile(
        name="opv", vvm_days_at_37c=2.0, freeze_sensitive=False
    ),
    "rotavirus": ProductProfile(
        name="rotavirus", vvm_days_at_37c=14.0, freeze_sensitive=False
    ),
    # Non-vaccine cold-chain stock the same engine covers.
    "whole_blood_red_cells": ProductProfile(
        name="whole_blood_red_cells",
        target_min_c=2.0,
        target_max_c=6.0,
        freeze_sensitive=True,
        freeze_point_c=-0.5,
        vvm_days_at_37c=None,  # no VVM; governed by SANBS storage rules
        heat_accrual_threshold_c=6.0,
    ),
}
