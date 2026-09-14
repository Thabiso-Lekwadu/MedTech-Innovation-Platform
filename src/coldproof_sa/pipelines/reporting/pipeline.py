"""reporting: validation suite + system status."""
from __future__ import annotations

from kedro.pipeline import Pipeline, node, pipeline

from .nodes import build_system_status, render_validation_markdown, run_validation_suite


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(run_validation_suite, ["graph_metrics"], "validation_report",
             name="reporting_run_validation"),
        node(render_validation_markdown, ["validation_report"], "validation_report_md",
             name="reporting_validation_markdown"),
        node(build_system_status,
             ["facility_coverage_report", "graph_metrics", "data_quality_report",
              "storage_triage", "route_evaluations", "departure_windows",
              "validation_report", "params:runtime"],
             "system_status", name="reporting_system_status"),
    ])
