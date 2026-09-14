"""facilities: HDX export -> national registry -> coverage report."""
from __future__ import annotations

from kedro.pipeline import Pipeline, node, pipeline

from .nodes import (
    build_facility_registry,
    facility_registry_table,
    fetch_facility_export,
    summarise_facility_coverage,
)


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(fetch_facility_export, ["params:facilities"], "raw_facility_export",
             name="facilities_fetch_export"),
        node(build_facility_registry, ["raw_facility_export", "params:facilities"],
             "facility_registry", name="facilities_build_registry"),
        node(facility_registry_table, ["facility_registry"], "facility_registry_table",
             name="facilities_registry_table"),
        node(summarise_facility_coverage, ["facility_registry"],
             "facility_coverage_report", name="facilities_coverage_report"),
    ])
