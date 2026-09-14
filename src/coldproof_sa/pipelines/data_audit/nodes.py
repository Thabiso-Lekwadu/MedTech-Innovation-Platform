"""Data audit — quality gates with published thresholds.

Carried over from the predecessor's best habit, and reframed. In a medical
context this is not MLOps hygiene: it is change control and data governance,
which is the vocabulary a Health Technology Assessment reviewer and an
ISO 13485 quality system both use.

Every check declares its threshold in `conf/base/parameters.yml` so a reviewer
can see the bar and argue with it, and a failure is reported rather than
silently tolerated — unless `runtime.strict`, in which case it stops the run.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

logger = logging.getLogger("coldproof_sa")

OK, WARN, FAIL = "OK", "WARN", "FAIL"


def _check(name: str, value, threshold, status: str, detail: str) -> dict:
    return {"check": name, "value": value, "threshold": threshold,
            "status": status, "detail": detail}


def audit_facilities(coverage: dict, audit_params: dict) -> dict:
    """Is the facility registry fit to route against?"""
    rules = audit_params.get("facilities", {})
    checks = []

    total = int(coverage.get("total", 0))
    min_count = int(rules.get("min_count", 20))
    checks.append(_check(
        "facility_count", total, f">= {min_count}",
        OK if total >= min_count else WARN,
        "At or below the seed-set size, the national export did not load. Routing "
        "still works but covers only the bundled facilities."))

    provinces = int(coverage.get("provinces_represented", 0))
    min_provinces = int(rules.get("min_provinces", 9))
    checks.append(_check(
        "provinces_represented", provinces, f">= {min_provinces}",
        OK if provinces >= min_provinces else FAIL,
        f"Missing: {', '.join(coverage.get('provinces_missing', [])) or 'none'}. "
        "A province with no facilities cannot be served."))

    unnamed = float(coverage.get("unnamed_fraction", 0.0))
    max_unnamed = float(rules.get("max_unnamed_fraction", 0.6))
    checks.append(_check(
        "unnamed_fraction", round(unnamed, 4), f"<= {max_unnamed}",
        OK if unnamed <= max_unnamed else WARN,
        "OSM health tagging is sparsest in rural districts — exactly where the "
        "target clinics are. Unnamed nodes are kept with a generated label, not "
        "dropped, so the gap is visible."))

    approximate = float(coverage.get("province_approximate_fraction", 0.0))
    checks.append(_check(
        "province_approximate_fraction", round(approximate, 4), "informational",
        OK if approximate == 0 else WARN,
        "Provinces assigned by nearest centroid rather than a spatial join. "
        "Demonstrably wrong near borders (Kimberley reads as Free State)."))

    return _summarise("facilities", checks)


def audit_graph(metrics: dict, snap: dict, audit_params: dict) -> dict:
    """Is the road graph national, connected, and reachable from the facilities?"""
    rules = audit_params.get("graph", {})
    checks = []

    available = bool(metrics.get("available", False))
    checks.append(_check(
        "graph_available", available, "true",
        OK if available else WARN,
        "Without a graph every route is a flagged straight-line estimate. That is "
        "a declared degraded mode, not a silent substitution."))

    if available:
        edges = int(metrics.get("edges_main", 0))
        min_edges = int(rules.get("min_edges_national", 200_000))
        checks.append(_check(
            "edges_main", edges, f">= {min_edges}",
            OK if edges >= min_edges else WARN,
            "Fewer edges than a national freight network should have. Check the "
            "bbox, and that a stale province-scoped extract was not reused."))

        stranded = float(metrics.get("stranded_fraction", 0.0))
        max_stranded = float(rules.get("max_stranded_fraction", 0.05))
        checks.append(_check(
            "stranded_fraction", round(stranded, 5), f"<= {max_stranded}",
            OK if stranded <= max_stranded else WARN,
            "Nodes on disconnected components. Expected at national scale because "
            "rural OSM road tagging is sparse; routing to them falls back to a "
            "flagged estimate."))

        snapped = snap.get("snapped") or {}
        unreachable = len(snap.get("unreachable") or [])
        fraction = unreachable / len(snapped) if snapped else 0.0
        max_unreachable = float(rules.get("max_unreachable_facility_fraction", 0.10))
        checks.append(_check(
            "unreachable_facility_fraction", round(fraction, 4), f"<= {max_unreachable}",
            OK if fraction <= max_unreachable else WARN,
            f"{unreachable} facilities sit further than {snap.get('max_km', 25)} km "
            "from any mapped road — almost certainly an OSM coverage gap rather "
            "than a real location."))

    return _summarise("road_graph", checks)


def _summarise(subject: str, checks: list[dict]) -> dict:
    tally = {s: sum(1 for c in checks if c["status"] == s) for s in (OK, WARN, FAIL)}
    for check in checks:
        log = logger.info if check["status"] == OK else (
            logger.warning if check["status"] == WARN else logger.error)
        log("[DATA AUDIT] %s/%s: %s = %s (want %s)", subject, check["check"],
            check["status"], check["value"], check["threshold"])
    return {"subject": subject, "checks": checks, "tally": tally,
            "passed": tally[FAIL] == 0}


def combine_audit(facility_audit: dict, graph_audit: dict,
                  runtime_params: dict) -> dict:
    """One quality report, and a hard stop when strict mode is on."""
    tally = {
        status: facility_audit["tally"].get(status, 0) + graph_audit["tally"].get(status, 0)
        for status in (OK, WARN, FAIL)
    }
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sections": [facility_audit, graph_audit],
        "tally": tally,
        "passed": tally[FAIL] == 0,
        "headline": f"{tally[OK]} OK | {tally[WARN]} WARN | {tally[FAIL]} FAIL",
    }
    logger.info("[DATA AUDIT] %s", report["headline"])

    if tally[FAIL] and runtime_params.get("strict", False):
        failures = [c["check"] for section in report["sections"]
                    for c in section["checks"] if c["status"] == FAIL]
        raise RuntimeError(
            f"Data audit failed in strict mode: {', '.join(failures)}. "
            "Fix the data, or set runtime.strict=false to continue with the "
            "failures recorded in data/09_reporting/data_quality_report.json.")
    return report
