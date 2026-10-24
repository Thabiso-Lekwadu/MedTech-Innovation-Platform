"""Validation suite, the honest successor to `system_validation_test.py`.

The original produced `validation_report.md`: six checks, 3 PASS / 1 WARN /
2 FAIL, with the failures analysed rather than buried. That document is the single
most credible artefact in the EcoTransit project, precisely *because* it reports
failures. This module preserves that posture.

Design rules carried over deliberately:

  * **A failing check stays in the report.** Nothing here silently passes; a check
    that cannot run reports SKIP with the reason, and SKIP is not PASS.
  * **Tolerances are declared next to the check**, not buried in a constant file,
    so a reviewer can see what bar was set and argue with it.
  * **Every check states what it actually demonstrates**, which is usually less
    than its name suggests. `notes` carries that caveat.

Run:  python -m coldproof_sa.lib.validation
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .custody_record import CustodyChain
from .potency import (
    EPI_PRODUCTS,
    ExposureState,
    ProductProfile,
    mean_kinetic_temperature_c,
)
from .storage_risk import (
    FridgeThermalProfile,
    InterruptionWindow,
    simulate_storage_interruption,
    triage_assets,
)

logger = logging.getLogger("coldproof_sa.lib.validation")

PASS, FAIL, WARN, SKIP = "PASS", "FAIL", "WARN", "SKIP"


@dataclass
class Check:
    suite: str
    metric: str
    value: str
    tolerance: str
    status: str
    notes: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
def check_mkt_isothermal() -> Check:
    """MKT of a constant trace must equal that constant exactly."""
    got = mean_kinetic_temperature_c([5.0] * 48)
    err = abs(got - 5.0)
    return Check(
        "Potency model", "MKT identity on an isothermal trace",
        f"{err:.2e} degC error", "< 1e-9 degC",
        PASS if err < 1e-9 else FAIL,
        "Confirms the Arrhenius integration reduces correctly; it does not "
        "validate the activation energy against any real product.",
    )


def check_mkt_exceeds_mean() -> Check:
    """MKT must exceed the arithmetic mean whenever excursions are present."""
    trace = [3.0] * 20 + [23.0, 23.0, 3.0, 3.0]
    mkt = mean_kinetic_temperature_c(trace)
    mean = float(np.mean(trace))
    return Check(
        "Potency model", "MKT vs arithmetic mean under excursion",
        f"MKT {mkt:.2f} degC vs mean {mean:.2f} degC", "MKT > mean",
        PASS if mkt > mean else FAIL,
        "This is the property that makes MKT worth computing: two fridges with "
        "the same average temperature are not equally damaged.",
    )


def check_vvm_budget_endpoint() -> Check:
    """A VVM-N product at 37 degC for N days must sit at 100% of budget."""
    worst = 0.0
    for days in (2.0, 7.0, 14.0, 30.0):
        p = ProductProfile(name=f"vvm{days:g}", vvm_days_at_37c=days, freeze_sensitive=False)
        st = ExposureState(product=p)
        st.observe(37.0, hours=days * 24)
        worst = max(worst, abs((st.vvm_budget_used_fraction or 0) - 1.0))
    return Check(
        "Potency model", "VVM budget calibration at the 37 degC endpoint",
        f"max error {worst:.2e}", "< 1e-6",
        PASS if worst < 1e-6 else FAIL,
        "Anchors the heat-dose index to the published WHO VVM categories. It is a "
        "normalisation check, NOT a substitute for manufacturer stability data.",
    )


def check_freeze_asymmetry() -> Check:
    """Freeze must destroy an adjuvanted product and spare a freeze-tolerant one."""
    hexa = ExposureState(product=EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"])
    hexa.observe(-2.0, hours=1.0)
    meas = ExposureState(product=EPI_PRODUCTS["measles_rubella"])
    meas.observe(-2.0, hours=1.0)
    ok = hexa.verdict()["status"] == "discard" and meas.verdict()["status"] == "usable"
    return Check(
        "Potency model", "Two-sided failure: freeze-sensitive vs freeze-tolerant",
        f"hexavalent={hexa.verdict()['status']}, measles={meas.verdict()['status']}",
        "hexavalent discard, measles usable",
        PASS if ok else FAIL,
        "The differentiating behaviour: a WHO vaccine vial monitor detects heat "
        "only and would show nothing on either vial after this excursion.",
    )


def check_freeze_irreversibility() -> Check:
    """Once frozen, returning to range must not rehabilitate the stock."""
    st = ExposureState(product=EPI_PRODUCTS["hepatitis_b"])
    st.observe(-2.0, hours=1.0)
    st.observe_series([5.0] * 72, interval_hours=1.0)
    ok = st.freeze_event and st.verdict()["status"] == "discard"
    return Check(
        "Potency model", "Freeze damage is irreversible after recovery to range",
        f"after 72 h back in spec: {st.verdict()['status']}", "remains discard",
        PASS if ok else FAIL,
        "Guards against a record that can un-fail itself, which is the failure "
        "mode that would make the audit trail worthless.",
    )


def check_decay_constant_recovery(noise_std_c: float = 0.15) -> Check:
    """Fitted k must recover a known k from a noisy warming trace."""
    rng = np.random.default_rng(7)
    true_k, ambient, interval = 1.35, 28.0, 1.0 / 12
    t = np.arange(0, 3.0, interval)
    trace = ambient + (4.0 - ambient) * np.exp(-true_k * t) + rng.normal(0, noise_std_c, t.size)
    prof = FridgeThermalProfile.fit_decay_constant("VAL-01", trace, interval, ambient)
    err_pct = abs(prof.k_per_hour - true_k) / true_k * 100
    status = PASS if err_pct <= 10.0 else (WARN if err_pct <= 20.0 else FAIL)
    return Check(
        "Storage risk", "Thermal decay constant recovered from a noisy trace",
        f"{err_pct:.1f}% error (fitted {prof.k_per_hour:.3f} vs true {true_k:.3f} /h, "
        f"R^2={prof.fit_r_squared:.4f})",
        "<= 10% error",
        status,
        f"Synthetic trace with {noise_std_c} degC RMS sensor noise. Demonstrates the "
        "estimator, NOT agreement with any real appliance, that requires the "
        "field holdover test (see Open items).",
    )


def check_latent_reserve_effect() -> Check:
    """An ice-lined appliance must outlast a bare one at identical k."""
    plain = FridgeThermalProfile("plain", k_per_hour=0.5, latent_reserve_hours=0.0)
    iced = FridgeThermalProfile("iced", k_per_hour=0.5, latent_reserve_hours=20.0)
    a = plain.time_to_threshold_hours(5.0, 27.0, 8.0)
    b = iced.time_to_threshold_hours(5.0, 27.0, 8.0)
    return Check(
        "Storage risk", "Latent-heat reserve extends holdover",
        f"plain {a * 60:.0f} min vs ice-lined {b * 60:.0f} min", "ice-lined > plain",
        PASS if b > a else FAIL,
        "A single exponential underestimates WHO PQS ice-lined holdover by an order "
        "of magnitude. The reserve term is first-order and itself needs field "
        "calibration.",
    )


def check_closed_form_matches_integration() -> Check:
    """time_to_threshold must agree with stepping the state equation forward."""
    f = FridgeThermalProfile("x", k_per_hour=0.5)
    hours = f.time_to_threshold_hours(5.0, 27.0, 8.0)
    temp = f.temp_after(5.0, 27.0, hours)
    err = abs(temp - 8.0)
    return Check(
        "Storage risk", "Closed-form time-to-breach vs forward model",
        f"{err:.2e} degC error at the predicted crossing", "< 1e-6 degC",
        PASS if err < 1e-6 else FAIL,
        "The closed form is what makes per-asset recomputation cheap enough to run "
        "for every fridge in a province on every telemetry tick.",
    )


def check_triage_ordering() -> Check:
    """Triage must rank the least-margin appliance first."""
    window = InterruptionWindow("2026-09-16T17:00:00+02:00", expected_hours=2.0)
    product = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    results = [
        simulate_storage_interruption(
            fridge=FridgeThermalProfile(name, k_per_hour=k, latent_reserve_hours=res),
            window=window, product=product, ambient_mean_c=27.0, trials=300, seed=5)
        for name, k, res in [("ilr", 0.3, 12.0), ("tired", 1.6, 0.0), ("domestic", 0.6, 1.0)]
    ]
    ranked = triage_assets(results)
    ok = ranked[0]["asset_id"] == "tired" and ranked[-1]["asset_id"] == "ilr"
    return Check(
        "Storage risk", "Triage ranks by remaining margin",
        f"order: {' > '.join(r['asset_id'] for r in ranked)}", "tired first, ilr last",
        PASS if ok else FAIL,
        "The Track 2 output proper: a district pharmacist with one cooler box needs "
        "an order, not forty readings.",
    )


def check_monte_carlo_reproducibility() -> Check:
    """A fixed seed must give byte-identical results."""
    args = dict(
        fridge=FridgeThermalProfile("r", k_per_hour=0.8),
        window=InterruptionWindow("2026-01-01T00:00:00+02:00", expected_hours=2.0),
        product=EPI_PRODUCTS["hepatitis_b"], ambient_mean_c=26.0, trials=250, seed=99)
    same = simulate_storage_interruption(**args) == simulate_storage_interruption(**args)
    return Check(
        "Reproducibility", "Seeded Monte-Carlo determinism",
        "identical" if same else "DIVERGED", "identical across runs",
        PASS if same else FAIL,
        "Required for any result quoted in a submission to be re-derivable by a "
        "reviewer.",
    )


def check_custody_tamper_detection() -> Check:
    """Editing history must invalidate the chain at the edited entry."""
    chain = CustodyChain(consignment_id="VAL-CON-1", product="hexavalent")
    chain.append("dispatch", {"doses": 500})
    chain.append("leg_summary", {"max_c": 9.4})
    chain.append("receipt", {"temp_at_receipt_c": 5.2})
    clean = chain.verify()["valid"]

    old = chain.entries[1]
    chain.entries[1] = type(old)(
        seq=old.seq, timestamp_iso=old.timestamp_iso, event_type=old.event_type,
        payload={"max_c": 7.1}, prev_hash=old.prev_hash, entry_hash=old.entry_hash)
    broken = chain.verify()
    ok = clean and not broken["valid"] and broken["broken_at_seq"] == 1
    return Check(
        "Custody record", "Tamper detection on a silently edited entry",
        f"clean={clean}, detected_at_seq={broken.get('broken_at_seq')}",
        "clean valid, tamper detected at seq 1",
        PASS if ok else FAIL,
        "Detects alteration. It does not prevent it, and HMAC is symmetric, an "
        "inter-organisation deployment should move to Ed25519.",
    )


def check_seal_signature() -> Check:
    """A sealed certificate must verify under its key and fail under any other."""
    chain = CustodyChain(consignment_id="VAL-CON-2", product="pcv13")
    chain.append("dispatch", {"doses": 200})
    cert = chain.seal(b"depot-key", facility_id="VAL-CLINIC")
    good = CustodyChain.verify_seal(cert, b"depot-key")
    bad = CustodyChain.verify_seal(cert, b"other-key")
    tampered = dict(cert, head_hash="0" * 64)
    bad2 = CustodyChain.verify_seal(tampered, b"depot-key")
    ok = good and not bad and not bad2
    return Check(
        "Custody record", "Seal verifies under the correct key only",
        f"correct={good}, wrong_key={bad}, altered_head={bad2}",
        "True / False / False",
        PASS if ok else FAIL,
        "Signing keys sit with the provincial depot, not the reporting facility, "
        "that is what makes the record attributable rather than merely hashed.",
    )


def check_boundary_excludes_enclaves() -> Check:
    """Lesotho and Eswatini must be outside 'South Africa'."""
    from .sa_boundary import point_in_south_africa as inza

    inside = [("Johannesburg", 28.0473, -26.2041), ("Cape Town", 18.4241, -33.9249),
              ("Durban", 31.0218, -29.8587), ("Polokwane", 29.4689, -23.9045),
              ("Upington", 21.2561, -28.4478)]
    outside = [("Maseru LS", 27.4854, -29.3151), ("Mbabane SZ", 31.1367, -26.3054),
               ("Gaborone BW", 25.9231, -24.6282), ("Maputo MZ", 32.5732, -25.9692),
               ("Windhoek NA", 17.0658, -22.5609)]
    bad = [n for n, lo, la in inside if not inza(lo, la)]
    bad += [n for n, lo, la in outside if inza(lo, la)]
    return Check(
        "National coverage", "Boundary containment incl. enclaves",
        f"{len(inside) + len(outside) - len(bad)}/{len(inside) + len(outside)} correct"
        + (f" (wrong: {', '.join(bad)})" if bad else ""),
        "all correct",
        PASS if not bad else FAIL,
        "Lesotho and Eswatini are separate countries with their own EPI programmes; "
        "a naive outer-ring polygon includes both and would route consignments "
        "across an international border.",
    )


#: One stable identity for the graph check, whether it runs or skips. It used
#: to report as "Road graph scale" when skipped and "Road graph scale and
#: connectivity" when it ran, so the same check changed name with its status:
#: anyone tracking a check across runs by name lost it exactly when the state
#: changed, which is the moment the history matters most.
GRAPH_CHECK_METRIC = "Road graph scale and connectivity"


def check_graph_coverage(graph_meta: dict | None = None) -> Check:
    """The national graph must exist and be nationally scaled."""
    if not graph_meta:
        return Check(
            "National coverage", GRAPH_CHECK_METRIC, "not built",
            "> 200,000 edges",
            SKIP,
            "Build it with `uv run coldproof-build --roads --graph` (needs the "
            "geo extra). Until then routing degrades to flagged straight-line "
            "estimates. SKIP is not PASS.",
        )
    edges = int(graph_meta.get("edges_main", 0))
    stranded = float(graph_meta.get("stranded_fraction", 0.0))
    if edges < 200_000:
        status, note = WARN, ("Fewer edges than a national freight network should "
                              "have, check the bbox and that a stale province-scoped "
                              "extract was not reused.")
    elif stranded > 0.05:
        status, note = WARN, (f"{stranded * 100:.1f}% of nodes are stranded on "
                              "disconnected components; routing to those falls back "
                              "to flagged estimates.")
    else:
        status, note = PASS, "National scale with acceptable connectivity."
    return Check(
        "National coverage", GRAPH_CHECK_METRIC,
        f"{edges:,} edges, {stranded * 100:.2f}% stranded",
        "> 200,000 edges, < 5% stranded", status, note,
    )


def check_departure_window_sensitivity() -> Check:
    """Departure timing must measurably change peak cargo temperature.

    This is the check that justifies demoting route choice. If timing did not
    matter either, the transport leg would have no decision in it at all.
    """
    from .facilities import FacilityRegistry
    from .routing import compare_departure_windows, route_between

    reg = FacilityRegistry()
    leg = route_between(None, reg.get("DEP-KZN-01"), reg.get("CLIN-KZN-01"))

    def ambient(dt):
        h = dt.hour + dt.minute / 60
        return 22.0 + 11.0 * math.cos((h - 15) / 24 * 2 * math.pi)

    rows = compare_departure_windows(
        leg, EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"], ambient,
        start=datetime(2026, 9, 16, 0, 0, tzinfo=timezone.utc), windows=8)
    spread = max(r["peak_cargo_temp_c"] for r in rows) - min(r["peak_cargo_temp_c"] for r in rows)
    status = PASS if spread >= 1.0 else WARN
    return Check(
        "Routing", "Departure-window sensitivity of peak cargo temperature",
        f"{spread:.2f} degC spread across 8 windows "
        f"(best {rows[0]['departure_local_hour']:02d}:00)",
        ">= 1.0 degC spread",
        status,
        "Uses a synthetic diurnal ambient curve, not a forecast. Establishes that "
        "dispatch timing carries a real decision, which is the transport "
        "contribution this system claims, rather than road choice.",
    )


def check_route_fallback_is_flagged() -> Check:
    """With no graph, routing must return a flagged estimate, not an error or a lie."""
    from .facilities import FacilityRegistry
    from .routing import route_between

    reg = FacilityRegistry()
    leg = route_between(None, reg.get("DEP-GP-01"), reg.get("CLIN-LP-01"))
    ok = leg.estimated and leg.method == "estimated" and leg.distance_km > 0 and leg.note
    return Check(
        "Routing", "Graceful degradation when the graph is absent",
        f"method={leg.method}, estimated={leg.estimated}, note present={bool(leg.note)}",
        "flagged estimate with a reason",
        PASS if ok else FAIL,
        "Rural OSM coverage is sparsest exactly where the target clinics are, so "
        "an unroutable pair must degrade visibly rather than fail silently.",
    )


# ---------------------------------------------------------------------------
def check_interruption_causes_are_not_cosmetic() -> Check:
    """A regression guard for a defect a user found by using the product.

    The interruption cause used to reach the physics only through a boolean, so
    "load reduction" and "municipal maintenance" produced bit-identical output,
    as did "distribution fault" and "equipment failure". Changing the cause
    appeared to do nothing, and the reasonable conclusion was that the
    simulation was not recalculating. It was; there was nothing to recalculate.
    """
    from .storage_risk import INTERRUPTION_CAUSES

    fridge = FridgeThermalProfile(asset_id="VAL-01", k_per_hour=0.55,
                                  latent_reserve_hours=1.5)
    product = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    signatures, p95 = {}, {}
    for key in INTERRUPTION_CAUSES:
        result = simulate_storage_interruption(
            fridge=fridge,
            window=InterruptionWindow("2026-01-01T00:00:00+02:00",
                                      expected_hours=4.0, source=key),
            product=product, ambient_mean_c=27.0, trials=1200, seed=42)
        signatures[key] = (result["prob_breach"], result["p95_peak_temp_c"])
        p95[key] = result["window"]["duration_hours_p95"]

    distinct = len(set(signatures.values()))
    ordered = sorted(p95, key=p95.get)
    expected = ["load_reduction", "municipal_planned", "distribution_fault",
                "equipment_failure"]
    ok = distinct == len(INTERRUPTION_CAUSES) and ordered == expected
    return Check(
        "Storage risk", "Interruption cause changes the duration model",
        "%d distinct results from %d causes; p95 duration %s"
        % (distinct, len(INTERRUPTION_CAUSES),
           " < ".join("%s %.1fh" % (k, p95[k]) for k in ordered)),
        "one distinct result per cause, tails ordered planned < unplanned",
        PASS if ok else FAIL,
        "The cause selects the shape and dispersion of the duration "
        "distribution. Identical results across causes means the selector is "
        "decorative.")


def check_appliance_thresholds_govern() -> Check:
    """An appliance commissioned tighter than the label must warn earlier, and
    one commissioned wider must NOT be able to loosen a clinical limit."""
    from .storage_risk import effective_limits

    product = EPI_PRODUCTS["pcv13"]                       # 2-8 degC label
    tighter = effective_limits(
        FridgeThermalProfile(asset_id="T", k_per_hour=0.5, alarm_min_c=3.0,
                             alarm_max_c=7.0), product)
    wider = effective_limits(
        FridgeThermalProfile(asset_id="W", k_per_hour=0.5, alarm_min_c=0.0,
                             alarm_max_c=12.0), product)
    ok = ((tighter["upper_c"], tighter["upper_source"]) == (7.0, "appliance alarm")
          and (wider["upper_c"], wider["upper_source"]) == (8.0, "product label"))
    return Check(
        "Storage risk", "Tighter of product label and appliance alarm governs",
        "tight unit breaches at %.1f degC (%s); wide unit at %.1f degC (%s)"
        % (tighter["upper_c"], tighter["upper_source"],
           wider["upper_c"], wider["upper_source"]),
        "tighter bound wins in both directions",
        PASS if ok else FAIL,
        "A site may warn itself earlier than the label requires. It may not "
        "relax a clinical limit by setting a thermostat wide.")


def check_sensor_capability_gates_the_verdict() -> Check:
    """A clean run measured by an instrument that cannot see the failure mode is
    UNVERIFIED, not passed."""
    from .potency import ExposureState
    from .sensors import assess_sensor, qualify_verdict

    product = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    state = ExposureState(product=product)
    state.observe_series([5.0] * 48, interval_hours=1.0)
    clean = state.verdict()

    blind = qualify_verdict(clean, assess_sensor("dht11", product, "hardware"))
    covered = qualify_verdict(clean, assess_sensor("dht22", product, "hardware"))
    ok = (clean["status"] == "usable"
          and blind["status"] == "review"
          and blind["downgraded_by_sensor"] is True
          and covered["status"] == "usable")
    return Check(
        "Potency model", "Instrument capability qualifies the verdict",
        "unqualified=%s, freeze-blind probe=%s, freeze-capable probe=%s"
        % (clean["status"], blind["status"], covered["status"]),
        "blind probe downgrades to review; capable probe does not",
        PASS if ok else FAIL,
        "Qualification only ever holds a verdict back; it can never upgrade "
        "one. The DHT22 reads to -40 degC and is capable; the DHT11 is not.")


def check_forecast_accuracy() -> Check:
    """The only check here that is EMPIRICAL rather than internal.

    Everything else in this suite establishes that the model is
    self-consistent. This one asks whether its predictions actually matched what
    the appliances did, using the forecasts the system wrote down before the
    outcome was known. It reports SKIP, never PASS, when nothing has been
    scored yet, because "unmeasured" and "accurate" must not look alike.
    """
    try:
        from .store import store

        db = store()
        db.score_due_forecasts()
        # Out-of-sample checks on real warming episodes only: the regime the
        # twin claims to model. "If cooling stopped now" predictions scored
        # against fridges that kept cooling are not evidence either way.
        metrics = db.forecast_metrics(hardware_only=True, kind="episode_holdout")
    except Exception as exc:
        return Check(
            "Predictive accuracy", "Forecast error against real observations",
            "store unavailable: %s" % exc, "MAE reported with coverage", SKIP,
            "The durable store could not be read, so accuracy is unmeasured.")

    if not metrics["n"]:
        return Check(
            "Predictive accuracy", "Forecast error against real observations",
            "no forecast scored against a physical probe yet",
            "MAE reported with 95% interval coverage", SKIP,
            "Every real warming episode is predicted by the twin before it learns "
            "from it, and scored. No episode from real hardware has been seen yet, "
            "so predictive accuracy is UNMEASURED, which is not the same as good. "
            "It is measured the first time a real probe records a fridge warming "
            "(a power cut, a long door opening). SKIP is not PASS.")

    coverage = metrics["interval_coverage"]
    # A small sample cannot PASS. Being right about twelve predictions is not
    # evidence, and a green tick against n=12 would be the kind of claim this
    # suite exists to prevent.
    if metrics["n"] < 30:
        status = WARN
    elif metrics["mae_c"] is not None and metrics["mae_c"] <= 2.0 and (
            coverage is None or 0.80 <= coverage <= 0.995):
        status = PASS
    else:
        status = FAIL
    return Check(
        "Predictive accuracy", "Forecast error against real observations",
        "MAE %.2f degC, bias %+.2f degC, 95%% coverage %s, n=%d"
        % (metrics["mae_c"], metrics["bias_c"],
           "n/a" if coverage is None else "%.1f%%" % (coverage * 100),
           metrics["n"]),
        "MAE <= 2.0 degC and coverage in 80-99.5%, n >= 30",
        status, metrics["note"])


ALL_CHECKS = [
    check_mkt_isothermal,
    check_mkt_exceeds_mean,
    check_vvm_budget_endpoint,
    check_freeze_asymmetry,
    check_freeze_irreversibility,
    check_decay_constant_recovery,
    check_latent_reserve_effect,
    check_closed_form_matches_integration,
    check_triage_ordering,
    check_monte_carlo_reproducibility,
    check_custody_tamper_detection,
    check_seal_signature,
    check_boundary_excludes_enclaves,
    check_departure_window_sensitivity,
    check_route_fallback_is_flagged,
    check_interruption_causes_are_not_cosmetic,
    check_appliance_thresholds_govern,
    check_sensor_capability_gates_the_verdict,
    check_forecast_accuracy,
]


def run_suite(graph_meta: dict | None = None) -> dict:
    """Run everything. Never raises, a check that explodes reports FAIL."""
    checks: list[Check] = []
    for fn in ALL_CHECKS:
        try:
            checks.append(fn())
        except Exception as exc:
            checks.append(Check(
                "Suite", fn.__name__, f"{exc.__class__.__name__}: {exc}",
                "check completes", FAIL, "The check itself raised."))
    checks.append(check_graph_coverage(graph_meta))

    tally = {s: sum(1 for c in checks if c.status == s) for s in (PASS, WARN, FAIL, SKIP)}
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "checks": [c.as_dict() for c in checks],
        "tally": tally,
        "total": len(checks),
        "headline": f"{tally[PASS]} PASS | {tally[WARN]} WARN | "
                    f"{tally[FAIL]} FAIL | {tally[SKIP]} SKIP of {len(checks)}",
    }


def to_markdown(report: dict) -> str:
    icon = {PASS: "✅", WARN: "⚠️", FAIL: "❌", SKIP: "⏭️"}
    lines = [
        "# ColdProof SA, System Validation Report",
        "",
        f"**Generated:** {report['generated_at']}",
        f"**Result:** {report['headline']}",
        "",
        "> Failures and skips are reported, not suppressed. A SKIP is not a PASS.",
        "",
        "| Suite | Check | Result | Tolerance | Status |",
        "|---|---|---|---|---|",
    ]
    for c in report["checks"]:
        lines.append(f"| {c['suite']} | {c['metric']} | {c['value']} | "
                     f"{c['tolerance']} | {icon.get(c['status'], '')} **{c['status']}** |")
    lines += ["", "## What each check does and does not demonstrate", ""]
    for c in report["checks"]:
        if c.get("notes"):
            lines.append(f"- **{c['metric']}**, {c['notes']}")
    lines += [
        "", "## Open items", "",
        "- **No field calibration.** Every thermal constant is synthetic or "
        "indicative. The decisive missing evidence is one real fridge holdover "
        "test: unplug an appliance with a logger inside, fit `k` from the observed "
        "curve, and plot fitted against observed.",
        "- **No clinical investigation and no regulatory review.** This is a TRL 4 "
        "prototype and is described as one.",
        "- **Custody sealing is symmetric (HMAC).** Fine for depot-verifies-clinic; "
        "an inter-organisation deployment needs Ed25519.",
        "- **Province assignment is approximate** for facilities whose source "
        "supplied none (nearest centroid; demonstrably wrong for Kimberley). Exact "
        "assignment needs a spatial join against admin polygons.",
    ]
    return "\n".join(lines)


def main(out_dir: str | Path = "data/09_reporting") -> dict:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    meta_path = Path("data/08_graph/national_road_graph.meta.json")
    graph_meta = None
    if meta_path.exists():
        try:
            graph_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    report = run_suite(graph_meta)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "validation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (out / "validation_report.md").write_text(to_markdown(report), encoding="utf-8")
    print(to_markdown(report))
    return report


if __name__ == "__main__":
    main()
