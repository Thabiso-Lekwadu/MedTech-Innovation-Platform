"""digital_twin: persist, calibrate and monitor a twin of every appliance."""
from __future__ import annotations

from kedro.pipeline import Pipeline, node, pipeline

from .nodes import (
    calibrate_twins,
    initialise_twins,
    load_telemetry,
    twin_status_report,
    twin_table,
)


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(initialise_twins, ["asset_register", "params:digital_twin"],
             "asset_twins_initialised", name="twin_initialise"),
        node(load_telemetry, ["params:digital_twin", "asset_register"],
             "twin_telemetry", name="twin_load_telemetry"),
        node(calibrate_twins,
             ["asset_twins_initialised", "twin_telemetry", "params:digital_twin",
              "params:storage_risk"],
             ["asset_twins", "twin_calibration_log"], name="twin_calibrate"),
        node(twin_status_report, ["asset_twins", "twin_calibration_log"],
             "twin_status_report", name="twin_status_report"),
        node(twin_table, ["twin_status_report"], "twin_table", name="twin_table"),
    ])
