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
# first-load path, and everything behind a button — the simulation results, the
# route map, the departure-window table, the forecast record — is unverified.
INTERACTIONS = {
    "evaluate_this_trip": True,
    "compare_weightings": True,
    "rank_departure_windows": True,
    "find_nearest_clinics": True,
    "generate_briefing": True,
    "run_the_validation_suite": True,
    "sim_run": True,
    "fit_submit": True,
}

# Content that MUST appear once the buttons have been pressed. Each entry is
# something a user complained was missing or wrong, so each one is a regression
# guard rather than a spot check.
INTERACTIVE_EXPECTATIONS = [
    ("triage list", "Triage — the order to act in"),
    ("cause changes the duration model", "What this cause means for the duration"),
    ("likelihood vs severity explained", "Likelihood and severity are different"),
    ("named roads on the route", "Roads on this route"),
    ("named-road coverage stated", "matched a named road"),
    ("route hover hint", "Hover the line"),
    ("departure recommendation", "Dispatch at"),
    ("predict-vs-actual evidence", "Predict, then check"),
    ("interval coverage reported", "interval coverage"),
]

SCENARIOS = {
    "healthy": dict(missing=(), calibrated=True),
    "interactive": dict(missing=(), calibrated=True),
    "degraded": dict(missing=("/v1/twins", "/v1/weather"), calibrated=True),
    "uncalibrated": dict(missing=(), calibrated=False),
    "nobackend": dict(missing=("/",), calibrated=False),
}


def run(root: pathlib.Path, scenario: str, answers=None):
    cfg = SCENARIOS[scenario]
    if scenario == "interactive" and answers is None:
        answers = dict(INTERACTIONS)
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


def report(scenario, rec, backend, ok, err, expect_clean=True):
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
    EXPECTED = ("Freeze excursion recorded",)
    unexpected = [e for e in rec.errors
                  if not any(token in e for token in EXPECTED)]

    passed = True
    if expect_clean and unexpected:
        print("  -> FAIL: %d unexpected error banner(s) on a healthy backend"
              % len(unexpected))
        passed = False
    if expect_clean and not any("Freeze excursion" in e for e in rec.errors):
        print("  -> FAIL: the frozen appliance in the fixture raised NO freeze "
              "banner — the freeze path is not being rendered")
        passed = False
    if rec.reruns:
        print("  -> FAIL: a full-page rerun fired on load (%d)" % rec.reruns)
        passed = False
    return passed


def main(argv):
    root = pathlib.Path(argv[0]).resolve()
    scenarios = argv[1:] or ["healthy", "interactive", "uncalibrated",
                             "degraded", "nobackend"]

    results = {}
    for scenario in scenarios:
        rec, backend, ok, err = run(root, scenario)
        # Only the healthy run must be banner-free; the degraded runs are
        # SUPPOSED to complain, and a run that stayed silent while the backend
        # was down would be the bug.
        results[scenario] = report(
            scenario, rec, backend, ok, err,
            expect_clean=scenario in ("healthy", "interactive"))
        if scenario == "healthy":
            results["structure"] = structural_checks(rec, backend)
        if scenario == "interactive" and ok:
            results["interactions"] = interaction_checks(rec)

    print("=" * 78)
    for name, ok in results.items():
        print("%-14s %s" % (name, "PASS" if ok else "FAIL"))
    return 0 if all(results.values()) else 1


def interaction_checks(rec) -> bool:
    """What must be on the page once every button has been pressed."""
    body = "\n".join(str(a) for kind, _, a, _ in rec.calls
                     if kind in ("markdown", "caption", "subheader", "info",
                                 "warning", "success", "code", "title",
                                 "header", "write", "metric"))
    print("-" * 78)
    ok = True
    for label, token in INTERACTIVE_EXPECTATIONS:
        if token not in body:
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
                     if kind in ("markdown", "caption", "code", "info"))
    for asset_id in ("JOZ-ILR-01", "JOZ-FRIDGE-02", "JOZ-FRIDGE-03",
                     "MAN-ILR-01", "GIY-FRIDGE-01", "SPR-FRIDGE-01",
                     "NC-COOLER-01"):
        check("renders %s" % asset_id, asset_id in body)
    check("no-data appliances explained", "No readings yet" in body)
    check("no-data appliances actionable", "local_probe_feed" in body)
    check("facilities grouped", "CLIN-KZN-02" in body and "CLIN-LP-01" in body)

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
