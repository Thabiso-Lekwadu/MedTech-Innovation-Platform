"""data_audit: quality gates on the registry and the graph."""
from __future__ import annotations

from kedro.pipeline import Pipeline, node, pipeline

from .nodes import audit_facilities, audit_graph, combine_audit


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(audit_facilities, ["facility_coverage_report", "params:audit"],
             "facility_audit", name="data_audit_facilities"),
        node(audit_graph, ["graph_metrics", "facility_snap", "params:audit"],
             "graph_audit", name="data_audit_graph"),
        node(combine_audit, ["facility_audit", "graph_audit", "params:runtime"],
             "data_quality_report", name="data_audit_combine"),
    ])
