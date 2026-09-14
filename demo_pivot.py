"""End-to-end demonstration of the three new modules.

Run:  python demo_pivot.py

Scenario: a hexavalent consignment leaves a provincial depot, travels to a rural
clinic, and sits in the clinic fridge through a scheduled load-reduction window.
Two fridges at that clinic are compared -- identical make, different condition.
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

import numpy as np

from coldproof_sa.lib.custody_record import CustodyChain, pseudonymise, to_epi_stock_event
from coldproof_sa.lib.potency import (
    EPI_PRODUCTS,
    ExposureState,
    mean_kinetic_temperature_c,
)
from coldproof_sa.lib.storage_risk import (
    FridgeThermalProfile,
    InterruptionWindow,
    simulate_storage_interruption,
    triage_assets,
)

RULE = "=" * 72


def section(title: str) -> None:
    print("\n" + RULE)
    print(title)
    print(RULE)


# ---------------------------------------------------------------------------
section("1. MKT vs arithmetic mean -- why the average temperature lies")
# ---------------------------------------------------------------------------
# Two fridges, same arithmetic mean, very different damage.
steady = [5.0] * 24
spiky = [3.0] * 20 + [23.0, 23.0, 3.0, 3.0]
print(f"  steady trace: mean {np.mean(steady):.2f} degC   MKT {mean_kinetic_temperature_c(steady):.2f} degC")
print(f"  spiky  trace: mean {np.mean(spiky):.2f} degC   MKT {mean_kinetic_temperature_c(spiky):.2f} degC")
print("  -> identical means, MKT separates them. This is the number that goes on the record.")


# ---------------------------------------------------------------------------
section("2. Two-sided failure -- the asymmetry the fish model could not express")
# ---------------------------------------------------------------------------
hexa = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
measles = EPI_PRODUCTS["measles_rubella"]

for label, product, trace in [
    ("hexavalent, 6h at 15 degC (heat)", hexa, [15.0] * 6),
    ("hexavalent, 1h at -2 degC (freeze)", hexa, [-2.0] * 1),
    ("measles,    1h at -2 degC (freeze)", measles, [-2.0] * 1),
]:
    st = ExposureState(product=product)
    st.observe_series(trace, interval_hours=1.0)
    v = st.verdict()
    used = st.vvm_budget_used_fraction
    print(f"  {label:38s} -> {v['status']:8s} ({v['reason']})")
    print(f"    {'':38s}    budget used {used * 100:.2f}%")
print("  -> one hour below zero destroys the hexavalent and leaves the measles untouched.")
print("     A VVM on either vial would show nothing. That is the gap.")


# ---------------------------------------------------------------------------
section("3. Learning each appliance's own decay constant from its own data")
# ---------------------------------------------------------------------------
rng = np.random.default_rng(7)
TRUE_K = 1.35        # a tired fridge
AMBIENT = 28.0
interval = 1.0 / 12  # 5-minute logger

t = np.arange(0, 3.0, interval)
clean = AMBIENT + (4.0 - AMBIENT) * np.exp(-TRUE_K * t)
observed = clean + rng.normal(0, 0.15, size=clean.size)  # sensor noise

fitted = FridgeThermalProfile.fit_decay_constant(
    asset_id="JOZ-FRIDGE-02",
    temps_c=observed,
    interval_hours=interval,
    ambient_c=AMBIENT,
)
print(f"  true k = {TRUE_K:.3f} /h")
print(f"  fitted k = {fitted.k_per_hour:.3f} /h   (R^2 = {fitted.fit_r_squared:.4f}, n={fitted.fitted_from_samples})")
print("  -> the parameter is measured, not assumed. Rising k over months = failing door seal.")


# ---------------------------------------------------------------------------
section("4. Same clinic, same outage, opposite advice")
# ---------------------------------------------------------------------------
# Ice-lined refrigerator: modest Newtonian k, but a large latent reserve. WHO PQS
# rates these by holdover time (commonly 20h+ at 43 degC), which is phase change,
# not exponential decay.
ilr = FridgeThermalProfile(
    asset_id="JOZ-ILR-01", k_per_hour=0.35, setpoint_c=5.0,
    latent_reserve_hours=20.0, latent_reference_ambient_c=43.0,
)
# Domestic fridge, well packed with water bottles: small reserve.
domestic = FridgeThermalProfile(
    asset_id="JOZ-FRIDGE-02", k_per_hour=0.55, setpoint_c=5.0, latent_reserve_hours=1.5,
)
# Domestic fridge, near-empty, perished door seal: no reserve at all.
tired = FridgeThermalProfile(
    asset_id="JOZ-FRIDGE-03", k_per_hour=1.35, setpoint_c=5.0, latent_reserve_hours=0.0,
)

for hours, label in ((1.5, "1.5 h evening load-reduction block"), (4.0, "4 h distribution fault")):
    window = InterruptionWindow(
        start_iso="2026-09-16T17:00:00+02:00",
        expected_hours=hours,
        source="load_reduction" if hours < 2 else "fault",
        duration_std_hours=0.2 if hours < 2 else 1.2,
        scheduled=hours < 2,
    )
    print(f"\n  --- {label}, ambient 27 degC ---")
    results = []
    for fridge in (ilr, domestic, tired):
        r = simulate_storage_interruption(
            fridge=fridge, window=window, product=hexa,
            ambient_mean_c=27.0, ambient_std_c=2.5,
            door_openings_lambda=0.5, trials=1500, seed=11,
        )
        results.append(r)
        margin = r["safe_margin_minutes"]
        print(f"    {r['asset_id']:15s} k={r['k_per_hour']:.2f}/h  "
              f"P(breach)={r['prob_breach'] * 100:5.1f}%  "
              f"margin={margin:.0f} min  peak(p95)={r['p95_peak_temp_c']:.1f} degC")

    print("    Triage -> ", end="")
    print(" | ".join(
        f"{row['asset_id'].split('-')[-1]}: {row['recommended_action']}"
        for row in triage_assets(results)
    ))

print("\n  -> Three appliances in one room, one interruption, three different answers.")
print("     The ILR rides it out on latent heat; the packed domestic fridge needs")
print("     watching; the one with the perished seal has six minutes. No threshold")
print("     alarm can say that, because it is a property of the asset, not the reading.")


# ---------------------------------------------------------------------------
section("5. Tamper-evident custody record + EPI stock handoff")
# ---------------------------------------------------------------------------
FACILITY_KEY = b"provincial-depot-demo-key-not-for-production"
SALT = "jozini-clinic-salt"

chain = CustodyChain(consignment_id="CON-2026-0914-0031", product=hexa.name)
chain.append("dispatch", {
    "from_facility": "KZN-PROV-DEPOT",
    "to_facility": "JOZ-CLINIC",
    "doses": 600,
    "handler": pseudonymise("staff-44812", SALT),
    "temp_at_load_c": 4.6,
})
chain.append("leg_summary", {
    "hours": 5.4, "mkt_c": 6.1, "max_c": 9.2, "min_c": 3.9, "freeze_event": False,
})
chain.append("receipt", {
    "facility": "JOZ-CLINIC", "handler": pseudonymise("staff-90217", SALT), "temp_at_receipt_c": 5.8,
})

# Fold the storage episode through the potency model.
storage = ExposureState(product=hexa)
storage.observe_series([5.0] * 60 + [9.5, 11.0, 12.5, 10.0] + [5.0] * 20, interval_hours=1.0)
exposure = storage.as_dict()
chain.append("storage_summary", exposure)

verify = chain.verify()
print(f"  chain verify (untampered): {verify}")

cert = chain.seal(FACILITY_KEY, facility_id="JOZ-CLINIC")
print(f"  certificate head : {cert['head_hash'][:32]}...")
print(f"  signature valid  : {CustodyChain.verify_seal(cert, FACILITY_KEY)}")

# Now tamper with history, the way a disputed discard would be covered up.
chain.entries[1] = type(chain.entries[1])(
    seq=1, timestamp_iso=chain.entries[1].timestamp_iso, event_type="leg_summary",
    payload={**chain.entries[1].payload, "max_c": 7.4},  # quietly lower the excursion
    prev_hash=chain.entries[1].prev_hash, entry_hash=chain.entries[1].entry_hash,
)
print(f"  chain verify (after edit) : {chain.verify()}")

print("\n  EPI stock-system message:")
print(json.dumps(to_epi_stock_event(cert, exposure), indent=4)[:900])

print("\n" + RULE)
print("Done.")
print(RULE)
