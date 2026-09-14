"""storage_risk: asset register -> interruption Monte-Carlo -> triage."""
from __future__ import annotations

from kedro.pipeline import Pipeline, node, pipeline

from .nodes import (
    build_asset_register,
    build_triage,
    run_interruption_simulation,
    triage_table,
)


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(build_asset_register, ["params:assets", "facility_registry"],
             "asset_register", name="storage_risk_asset_register"),
        node(run_interruption_simulation,
             ["asset_register", "asset_twins", "params:storage_risk",
              "params:reproducibility"],
             "storage_risk_results", name="storage_risk_simulate"),
        node(build_triage, ["storage_risk_results", "params:storage_risk"],
             "storage_triage", name="storage_risk_triage"),
        node(triage_table, ["storage_triage"], "storage_triage_table",
             name="storage_risk_triage_table"),
    ])
