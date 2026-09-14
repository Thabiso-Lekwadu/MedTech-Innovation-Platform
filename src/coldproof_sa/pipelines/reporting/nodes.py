"""Reporting — the validation suite and the run's system status.

The validation suite is the project's most credible artefact, for the same
reason its predecessor's was: it publishes its failures. A SKIP is never
recorded as a PASS.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from coldproof_sa.lib.validation import run_suite, to_markdown

logger = logging.getLogger("coldproof_sa")


def run_validation_suite(graph_metrics: dict) -> dict:
    """Run every check. Never raises — a check that explodes records FAIL."""
    report = run_suite(graph_metrics if graph_metrics.get("available") else None)
    logger.info("[VALIDATION] %s", report["headline"])
    for check in report["checks"]:
        if check["status"] in ("FAIL", "WARN"):
            logger.warning("[VALIDATION] %s: %s — %s",
                           check["status"], check["metric"], check["value"])
    return report


def render_validation_markdown(report: dict) -> str:
    """The submittable evidence document."""
    return to_markdown(report)


def build_system_status(coverage: dict, graph_metrics: dict, quality: dict,
                        triage: dict, routes: dict, windows: dict,
                        validation: dict, runtime_params: dict) -> dict:
    """One object describing what this run produced and what it could not.

    `degraded` is the field that matters. It is the honest inventory of every
    way this run fell short of a full national build, in plain sentences, so
    nothing downstream has to infer it from a missing file.
    """
    degraded: list[str] = []

    if not graph_metrics.get("available"):
        degraded.append(
            "No national road graph: every route is a flagged straight-line "
            "estimate. Build it with `uv run coldproof-build --roads --graph`.")
    elif int(graph_metrics.get("edges_main", 0)) < 200_000:
        degraded.append(
            f"Road graph has only {graph_metrics.get('edges_main'):,} edges, fewer "
            "than a national freight network should. Check the bbox and that a "
            "stale province-scoped extract was not reused.")

    sources = coverage.get("by_source", {})
    if not sources.get("hdx"):
        degraded.append(
            f"Facility registry is the bundled seed set only "
            f"({coverage.get('total', 0)} facilities), not the national HDX export.")

    if coverage.get("province_approximate_count"):
        degraded.append(
            f"{coverage['province_approximate_count']} facilities have an "
            "approximate (nearest-centroid) province, not a spatial join.")

    if routes.get("estimated_legs"):
        degraded.append(
            f"{routes['estimated_legs']} of "
            f"{len(routes.get('evaluations', []))} routed legs are straight-line "
            "estimates.")

    if not quality.get("passed"):
        degraded.append("Data audit recorded a FAIL — see data_quality_report.json.")

    skipped = [c["metric"] for c in validation.get("checks", [])
               if c["status"] == "SKIP"]
    if skipped:
        degraded.append(f"Validation SKIPPED {len(skipped)} check(s): "
                        f"{', '.join(skipped)}. A SKIP is not a PASS.")

    urgent = []
    for window_name, entries in (triage.get("by_window") or {}).items():
        for entry in entries:
            if entry.get("recommended_action") == "evacuate_stock_now":
                urgent.append(f"{entry['asset_id']} ({window_name})")

    status = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "strict_mode": bool(runtime_params.get("strict", False)),
        "facilities": {
            "total": coverage.get("total", 0),
            "provinces_represented": coverage.get("provinces_represented", 0),
            "by_source": sources,
        },
        "road_graph": {
            "available": graph_metrics.get("available", False),
            "nodes": graph_metrics.get("nodes_main", 0),
            "edges": graph_metrics.get("edges_main", 0),
            "stranded_fraction": graph_metrics.get("stranded_fraction"),
        },
        "data_audit": quality.get("headline"),
        "validation": validation.get("headline"),
        "routing": {
            "legs_evaluated": len(routes.get("evaluations", [])),
            "estimated_legs": routes.get("estimated_legs", 0),
            "max_peak_temp_spread_c": max(
                (leg.get("peak_temp_spread_c", 0.0) for leg in windows.get("legs", [])),
                default=0.0),
        },
        "storage_risk": {
            "windows_evaluated": len(triage.get("by_window") or {}),
            "assets_needing_evacuation": urgent,
        },
        "degraded": degraded,
        "fully_national": not degraded,
    }

    if degraded:
        logger.warning("[REPORTING] This run is DEGRADED in %d way(s):", len(degraded))
        for item in degraded:
            logger.warning("[REPORTING]   - %s", item)
    else:
        logger.info("[REPORTING] Full national run: no degraded components.")
    return status
