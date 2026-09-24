#!/usr/bin/env python3
"""Execute app/dashboard.py against stubbed Streamlit and a fake backend.

    python3 run_dashboard.py <project_root> [scenario ...]

Scenarios:
    healthy     everything answers
    degraded    the backend times out on the asset list and the twin registry
    uncalibrated no twin has field evidence
    nobackend   every call times out

Exit code is non-zero if the script raises, renders an error banner, or trips
one of the structural assertions at the bottom.
"""
from __future__ import annotations

import pathlib
import runpy
import sys
import traceback

HARNESS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HARNESS))

import fakebackend                      # noqa: E402
import ststub                           # noqa: E402

# Pressing every button. Without this the harness only ever exercises the
# first-load path, and everything behind a button, the simulation results, the
# route map, the departure-window table, the forecast record, is unverified.
INTERACTIONS = {
    "plan_run": True,
    "plan_all_conditions": True,
    "evaluate_this_trip": True,
    "compare_weightings": True,
    "rank_departure_windows": True,
    "find_nearest_clinics": True,
    "generate_briefing": True,
    "run_the_validation_suite": True,
    "sim_run": True,
    # "fit_submit" was the holdover-test form's button. The form is gone: every
    # warming episode in an appliance's own telemetry is folded in
    # automatically, so a second manual path to the same Kalman update was
    # occupying the busiest screen and asking an operator to unplug a fridge.
    # `POST /v1/assets/fit` is still there and still tested.
    # Two products, so the mixed-load path and the limiting-product logic are
    # actually exercised. With one product the breakdown is correctly hidden
    # and the check would pass against a feature that had never run.
    "dispatch_products": ["Hexavalent (DTaP-IPV-Hib-HepB)",
                          "Oral polio vaccine (bOPV)"],
    # Raising a move from an appliance that is NOT in trouble. This is the
    # routine-dispatch path: most vaccine movements have nothing to do with a
    # failing fridge, and until this button existed none of them could be
    # planned from this screen at all.
    "dispatch_any_go": True,
}

# The custody record, which could not be reached from the interface at all: it
# existed as four API endpoints and nothing else, so the feature this project
# is ABOUT could not be shown in a demonstration. Driven end to end here , 
# raise, append, seal, verify, because every one of those steps writes to a
# hash chain whose whole claim is that its digests are recomputable.
CUSTODY_INTERACTIONS = {
    "evaluate_this_trip": True,
    "custody_create": True,
    "custody_append": True,
    "custody_seal": True,
    "custody_verify": True,
    "custody_new_id": "CON-HARNESS-001",
    "custody_handler": "staff-4471",
    # And confirmed at the other end, because a seal is the depot's signature
    # and a delivery is a second party's. A run that stopped at the seal would
    # leave the half of the record that makes it a handover unexercised.
    "custody_confirm": True,
    # The confirm facility is left at its default, the consignment's own
    # destination. Only that facility may confirm (the service refuses any
    # other with 403), so forcing a fixed id here would test a refusal.
    "custody_confirm_by": "staff-9920",
}

# Removing an appliance, which the register screen could not do at all: it
# could create and it could update, so an estate only ever grew. Pressed in a
# scenario of its own because decommissioning MUTATES the fleet, and a fixture
# that changes underneath the other checks is a fixture that tests itself.
REMOVAL_INTERACTIONS = {
    "decom_go": True,
    "decom_reason": "compressor failed, unit removed from site",
}

# Content that MUST appear once the buttons have been pressed. Each entry is
# something a user complained was missing or wrong, so each one is a regression
# guard rather than a spot check.
INTERACTIVE_EXPECTATIONS = [
    ("triage list", "Triage, the order to act in"),
    ("cause changes the duration model", "What this cause means for the duration"),
    ("likelihood vs severity explained", "Likelihood and severity are different"),
    ("named roads on the route", "Roads on this route"),
    ("named-road coverage stated", "matched a named road"),
    ("route hover hint", "Hover the line"),
    ("departure recommendation", "Depart "),
    ("predict-vs-actual evidence", "Predict, then check"),
    ("interval coverage reported", "interval coverage"),
    ("multi-product load evaluated", "Each product in this load"),
    ("limiting product named", "Limited by the"),
    ("future departure planning", "Plan a future trip"),
    # Either a real forecast is cited, or the climatology fallback is called
    # out as NOT a forecast. Silence about provenance is the failure.
    ("forecast provenance stated", "not a forecast"),
    ("condition scenarios offered", "Compare every condition side by side"),
    ("dispatch linked to the monitor", "hold stock that should be moved"),
    # Dispatch is not only an alarm queue. An operator must be able to raise a
    # planned move from any appliance, not merely from the ones in trouble.
    ("any appliance can be dispatched", "Move stock from any appliance"),
    ("routine dispatch explained", "Most moves are routine"),
    ("routine dispatch is pre-filled", "Pre-filled from"),
]

# What the custody scenario must produce. Each of these was unreachable from
# the dashboard before.
CUSTODY_EXPECTATIONS = [
    ("custody record is on screen", "Proof of cold"),
    ("the chain is explained", "append-only hash chain"),
    ("the demo key is called out", "forge this signature"),
    ("durability is stated", "survive a restart"),
    ("verification checks the disk", "not from the copy this process"),
    ("route criterion is explained", "Why this road"),
    ("the roughness cost is disowned", "bruises a fish"),
    # The confirmation calls st.rerun, and this harness counts a rerun rather
    # than re-running, so the success banner is not what to look for. The
    # receiver's signature is: it only exists on the page once a second party
    # has countersigned the depot's seal.
    ("a delivery is a second signature", "receiver signature"),
]

# What the removal scenario must produce.
REMOVAL_EXPECTATIONS = [
    ("appliance can be removed", "Decommission or delete an appliance"),
    ("decommission keeps the evidence", "keep every reading"),
    ("purge is named as destructive", "destroy the record permanently"),
    ("retirement actually happened", "has left the live estate"),
    ("out-of-service list shown", "Out of service"),
]

# SAWS warnings, from the SIMULATED fixture through the real adapter and
# planner. The route is DEP-KZN-01 (Msunduzi, orange disruptive rain) to
# CLIN-KZN-01 (Jozini, heat wave), the harness's default trip.
WARNINGS_INTERACTIONS = {
    "origin_depot": "KwaZulu-Natal Provincial Depot  ·  DEP-KZN-01",
    "destination_drop_point": "Jozini Clinic (uMkhanyakude)  ·  CLIN-KZN-01",
    "plan_run": True,
    "plan_use_warnings": True,
}
WARNINGS_EXPECTATIONS = [
    ("warnings reach the planner", "SAWS warnings on this route"),
    ("simulated warnings are labelled", "SIMULATED"),
    ("the planner explains per-slot scoring", "touch this route"),
    ("the conditions banner names the warning", "SAWS has warnings in force"),
]

SCENARIOS = {
    "warnings": dict(missing=(), calibrated=True, warnings=True),
    "healthy": dict(missing=(), calibrated=True),
    "interactive": dict(missing=(), calibrated=True),
    "removal": dict(missing=(), calibrated=True),
    "custody": dict(missing=(), calibrated=True),
    "degraded": dict(missing=("/v1/twins", "/v1/weather"), calibrated=True),
    "uncalibrated": dict(missing=(), calibrated=False),
    "nobackend": dict(missing=("/",), calibrated=False),
}


def run(root: pathlib.Path, scenario: str, answers=None):
    cfg = SCENARIOS[scenario]
    if scenario == "interactive" and answers is None:
        answers = dict(INTERACTIONS)
    if scenario == "removal" and answers is None:
        answers = dict(REMOVAL_INTERACTIONS)
    if scenario == "custody" and answers is None:
        answers = dict(CUSTODY_INTERACTIONS)
    if scenario == "warnings" and answers is None:
        answers = dict(WARNINGS_INTERACTIONS)
    backend = fakebackend.FakeBackend(**cfg)
    fakebackend.install(backend)
    rec = ststub.install(answers or {})

    # Re-import the project fresh each run so module-level state does not leak.
    for name in [m for m in sys.modules
                 if m.startswith(("coldproof_sa", "app", "route_map"))]:
        del sys.modules[name]

    sys.path.insert(0, str(root / "src"))
    sys.path.insert(0, str(root / "app"))
    sys.argv = ["dashboard.py"]

    ok, err = True, None
    try:
        runpy.run_path(str(root / "app" / "dashboard.py"),
                       run_name="__main__")
    except SystemExit:
        pass
    except Exception:
        ok, err = False, traceback.format_exc()
    return rec, backend, ok, err


def report(scenario, rec, backend, ok, err, expect_clean=True,
           allow_reruns=False):
    print("=" * 78)
    print("SCENARIO: %s" % scenario)
    print("-" * 78)
    if not ok:
        print("SCRIPT RAISED:\n%s" % err)
        return False

    print("render calls   : %d" % len(rec.calls))
    print("metrics        : %d" % len(rec.metrics))
    print("charts         : %d" % rec.charts)
    print("fragments      : %s" % rec.fragments)
    print("full reruns    : %d" % rec.reruns)
    print("backend paths  : %d distinct"
          % len({p for _, p in backend.seen}))
    print("error banners  : %d" % len(rec.errors))
    for e in rec.errors[:12]:
        print("    ERROR  %s" % e)
    print("warn banners   : %d" % len(rec.warnings))
    for w in rec.warnings[:12]:
        print("    WARN   %s" % w)

    # The fixture DELIBERATELY contains a frozen appliance and an appliance
    # above its own alarm threshold, because those banners are the product
    # working. They are expected; anything else on a healthy backend is not.
    EXPECTED = (
        "Freeze excursion recorded",
        # The fixture contains an appliance in the act-now tier, so the fleet
        # banner and the dispatch prompt SHOULD fire. Silence here would be the
        # bug: an appliance minutes from a limit that raises nothing is exactly
        # the failure the priority ranking was added to prevent.
        "need action now",
        "hold stock that should be moved",
        # The harness container has no network, so the planner correctly falls
        # back to a climatology curve and says so loudly. On a machine with
        # connectivity this banner does not appear; its ABSENCE here would mean
        # the fallback was being passed off as a forecast.
        "This is not a forecast",
    )
    unexpected = [e for e in rec.errors
                  if not any(token in e for token in EXPECTED)]

    passed = True
    if expect_clean and unexpected:
        print("  -> FAIL: %d unexpected error banner(s) on a healthy backend"
              % len(unexpected))
        passed = False
    if expect_clean and not any("Freeze excursion" in e for e in rec.errors):
        print("  -> FAIL: the frozen appliance in the fixture raised NO freeze "
              "banner, the freeze path is not being rendered")
        passed = False
    # A rerun on LOAD is the blink this design removed. A rerun caused by a
    # button that is supposed to rerun, raising a move, clearing a pre-fill , 
    # is the feature working, so the scenarios that press those buttons are
    # allowed one.
    if rec.reruns and not allow_reruns:
        print("  -> FAIL: a full-page rerun fired on load (%d)" % rec.reruns)
        passed = False
    return passed


def main(argv):
    root = pathlib.Path(argv[0]).resolve()
    scenarios = argv[1:] or ["healthy", "interactive", "removal", "custody",
                             "warnings", "uncalibrated", "degraded",
                             "nobackend"]

    results = {}
    for scenario in scenarios:
        rec, backend, ok, err = run(root, scenario)
        # Only the healthy run must be banner-free; the degraded runs are
        # SUPPOSED to complain, and a run that stayed silent while the backend
        # was down would be the bug.
        results[scenario] = report(
            scenario, rec, backend, ok, err,
            expect_clean=scenario in ("healthy", "interactive", "removal",
                                      "custody"),
            allow_reruns=scenario in ("interactive", "removal", "custody"))
        if scenario == "healthy":
            results["structure"] = structural_checks(rec, backend)
        if scenario == "interactive" and ok:
            results["interactions"] = interaction_checks(rec)
        if scenario == "removal" and ok:
            results["removal checks"] = _expect(
                rec, REMOVAL_EXPECTATIONS, "removal")
        if scenario == "custody" and ok:
            results["custody checks"] = _expect(
                rec, CUSTODY_EXPECTATIONS, "custody")
        if scenario == "warnings" and ok:
            results["warnings checks"] = _expect(
                rec, WARNINGS_EXPECTATIONS, "warnings")

    print("=" * 78)
    for name, ok in results.items():
        print("%-14s %s" % (name, "PASS" if ok else "FAIL"))
    return 0 if all(results.values()) else 1


def _rendered_text(rec) -> str:
    return "\n".join(str(a) for kind, _, a, _ in rec.calls
                     if kind in ("markdown", "caption", "subheader", "info",
                                 "warning", "success", "error", "code", "title",
                                 "header", "write", "metric", "expander",
                                 "radio", "selectbox", "text_input", "button"))


def _expect(rec, expectations, label) -> bool:
    body = _rendered_text(rec)
    print("-" * 78)
    ok = True
    for name, token in expectations:
        # The token is printed either way, so a caller reading this output can
        # assert on what the page actually said rather than on a bare count.
        if token in body:
            print("  ok    %-44s %r" % (name, token))
        else:
            ok = False
            print("  FAIL  %-44s expected %r" % (name, token))
    print("%s checks: %d/%d expectations present"
          % (label, sum(1 for _, t in expectations if t in body),
             len(expectations)))
    return ok


def interaction_checks(rec) -> bool:
    """What must be on the page once every button has been pressed."""
    body = _rendered_text(rec)
    print("-" * 78)
    ok = True
    for label, token in INTERACTIVE_EXPECTATIONS:
        if token in body:
            print("  ok    %-44s %r" % (label, token))
        else:
            ok = False
            print("  FAIL  %-44s expected %r" % (label, token))
    charts = rec.charts
    if charts < 10:
        ok = False
        print("  FAIL  %-44s only %d charts drawn" % ("charts rendered", charts))
    maps = sum(1 for kind, _, _, _ in rec.calls if kind == "components.html")
    if maps < 1:
        ok = False
        print("  FAIL  %-44s no route map embedded" % "route map")

    # The origin picker, tested on its OPTIONS rather than on its prose.
    #
    # The list used to be filtered to ids beginning DEP- or HOSP-. That is the
    # exact defect behind the screenshot where "Plan a move" from a failing
    # CLINIC fridge in KwaZulu-Natal left the origin sitting on a depot in the
    # Eastern Cape: the facility the pre-fill asked for was not in the list, so
    # nothing could select it and nothing said so. A string match on the help
    # text would pass against a picker that still had the bug.
    origins = [a[2] for kind, _, a, _ in rec.calls
               if kind == "selectbox" and a and a[0] == "Origin"
               and len(a) > 2]
    if not origins:
        ok = False
        print("  FAIL  %-44s no Origin picker rendered" % "origin picker")
    else:
        ids = [str(o).split("·")[-1].strip() for o in origins[0]]
        clinics = [i for i in ids if not i.startswith(("DEP-", "HOSP-"))]
        if not clinics:
            ok = False
            print("  FAIL  %-44s offers only depots and hospitals (%d options)"
                  % ("origin accepts any facility", len(ids)))
        else:
            print("  ok    %-44s %d option(s), %d of them not a depot"
                  % ("origin accepts any facility", len(ids), len(clinics)))

    # And the pre-fill has to reach the WIDGET key, not merely a private one.
    # Streamlit restores a keyed widget from session_state and IGNORES the
    # `index=`/`default=` the script passes, so setting `dispatch_from` alone
    # changed nothing from the second render onward: the banner claimed the
    # screen had been pre-filled while the pickers kept their old values.
    import streamlit as _st
    state = getattr(_st, "session_state", None)
    if state is not None and "dispatch_from" in state:
        for widget_key in ("origin_depot", "dispatch_products"):
            if widget_key not in state:
                ok = False
                print("  FAIL  %-44s a move was raised but %r was never set, "
                      "so the picker keeps its old value"
                      % ("pre-fill reaches the widget", widget_key))
    print("interaction checks: %d/%d expectations present, %d charts, %d maps"
          % (sum(1 for _, t in INTERACTIVE_EXPECTATIONS if t in body),
             len(INTERACTIVE_EXPECTATIONS), charts, maps))
    return ok


def structural_checks(rec, backend) -> bool:
    """Assertions about what the healthy page must contain."""
    checks = []

    def check(name, condition, detail=""):
        checks.append((name, bool(condition), detail))

    fragments = {f["name"]: f["run_every"] for f in rec.fragments}
    check("monitor is a fragment", "_monitor_body" in fragments, str(fragments))
    check("fragment refreshes on a timer",
          fragments.get("_monitor_body") not in (None, 0),
          str(fragments.get("_monitor_body")))
    check("monitor wrapped exactly once",
          len([f for f in rec.fragments if f["name"] == "_monitor_body"]) == 1)

    paths = {p for _, p in backend.seen}
    check("product catalogue fetched", "/v1/products" in paths)
    check("facility register searched", "/v1/facilities" in paths)
    check("asset list fetched", "/v1/assets" in paths)
    check("per-asset history fetched",
          any(p.endswith("/history") for p in paths))

    labels = [m[0] for m in rec.metrics]
    check("reporting-coverage metric present", "Reporting" in labels,
          str(sorted(set(labels))[:14]))
    check("heat budget renamed from VVM", "Heat budget used" in labels)
    check("storage window shown at registration", "Storage window" in labels)
    check("freeze point shown at registration", "Freeze point" in labels)

    # Every appliance must be rendered, including the ones with no readings.
    body = "\n".join(str(a) for kind, _, a, _ in rec.calls
                     if kind in ("markdown", "caption", "code", "info",
                                 "error", "success", "warning", "radio",
                                 "expander"))
    for asset_id in ("JOZ-ILR-01", "JOZ-FRIDGE-02", "JOZ-FRIDGE-03",
                     "MAN-ILR-01", "GIY-FRIDGE-01", "SPR-FRIDGE-01",
                     "NC-COOLER-01"):
        check("renders %s" % asset_id, asset_id in body)
    check("no-data appliances explained", "No readings yet" in body)
    check("no-data appliances actionable", "Live feed panel" in body or "Start live feed" in body)
    check("facilities grouped", "CLIN-KZN-02" in body and "CLIN-LP-01" in body)
    check("fleet priority summary shown",
          "doses exposed" in body or "Nothing needs attention" in body)
    check("appliances carry an action tier",
          "Act now" in body or "At risk" in body)
    check("time-to-limit shown per appliance",
          "to a limit if cooling stops now" in body or "holds" in body)
    check("priority ordering is the default",
          any(len(a) > 2 and a[0] == "Order by" and list(a[2])[:1] == ["Priority"]
              for kind, _, a, _ in rec.calls if kind == "radio"),
          "the monitor must arrive in action order, not register order")

    # Stock tracked by batch: the panel, the outage outlook and the forms.
    check("stock panel shown for a batch-tracked appliance",
          "Stock: 2 batches" in body, "expander title missing")
    check("outage outlook per batch", "If cooling stops now" in body)
    check("breach is not loss, explained",
          "Crossing the limit is not the same as losing the stock" in body)
    check("pooled appliances told how to start batches",
          "judged as **one load**" in body)
    check("stock in and out form offered", "Stock in and out" in body)
    check("stock endpoint fetched",
          any(p.endswith("/stock") for p in paths))

    # A chart per reporting appliance, and none for the silent ones.
    check("charts drawn only where there is data", rec.charts >= 3,
          "charts=%d" % rec.charts)

    print("-" * 78)
    ok = True
    for name, passed, detail in checks:
        if not passed:
            ok = False
            print("  FAIL  %-44s %s" % (name, detail))
    print("structural checks: %d/%d passed"
          % (sum(1 for _, p, _ in checks if p), len(checks)))
    return ok


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
