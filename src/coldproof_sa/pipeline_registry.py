"""Pipeline registry, one connected data product.

Dependency order is enforced by Kedro through dataset names, not by the order
pipelines are added here:

    facilities ──> facility_registry ──┬──> road_network ──> road_graph_bundle
                                       │                     graph_metrics
                                       │                     facility_snap
                                       ├──> storage_risk ──> storage_triage
                                       └──> routing ──────> route_evaluations
                                                            departure_windows
                                       data_audit ────────> data_quality_report
                                       reporting ─────────> validation_report
                                                            system_status

    store (readings, breakdown log) ──> breakdown_model ──> registry (versioned)
                                                            breakdown_predictions
                                                            breakdown_drift_report

Named slices exist for the two things people actually do between full runs:
re-score risk without rebuilding the graph, and re-run the evidence suite.
"""
from __future__ import annotations

from kedro.pipeline import Pipeline

from coldproof_sa.pipelines import (
    breakdown_model,
    data_audit,
    digital_twin,
    facilities,
    reporting,
    road_network,
    routing,
    storage_risk,
)


def register_pipelines() -> dict[str, Pipeline]:
    p_facilities = facilities.create_pipeline()
    p_roads = road_network.create_pipeline()
    p_audit = data_audit.create_pipeline()
    p_twin = digital_twin.create_pipeline()
    p_storage = storage_risk.create_pipeline()
    p_routing = routing.create_pipeline()
    p_reporting = reporting.create_pipeline()
    p_breakdown = breakdown_model.create_pipeline()

    full = (p_facilities + p_roads + p_audit + p_twin + p_storage
            + p_routing + p_reporting + p_breakdown)

    return {
        "facilities": p_facilities,
        "road_network": p_roads,
        "data_audit": p_audit,
        "digital_twin": p_twin,
        "storage_risk": p_storage,
        "routing": p_routing,
        "reporting": p_reporting,
        # Train, validate, register, score and check drift for the breakdown
        # model. The service's worker runs the same steps when data arrives.
        "breakdown_model": p_breakdown,
        # Re-score risk and routing against an existing graph, the common
        # inner loop when tuning parameters, and it skips the expensive build.
        "analysis": (p_twin + p_storage + p_routing + p_reporting),
        # Calibration only: ingest new telemetry and update the twins, without
        # re-running risk or routing. The loop you run most often.
        "calibrate": p_twin,
        # Rebuild everything that depends on the geography.
        "geography": (p_facilities + p_roads + p_audit),
        # The evidence suite on its own.
        "validation": p_reporting,
        "__default__": full,
    }
