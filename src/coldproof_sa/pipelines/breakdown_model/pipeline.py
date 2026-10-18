"""breakdown_model: train, validate, register, score and monitor the breakdown model."""
from __future__ import annotations

from kedro.pipeline import Pipeline, node, pipeline

from .nodes import prepare_model_input, score_and_monitor, train_validate_register


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(prepare_model_input, "params:breakdown_model",
             ["breakdown_model_input", "breakdown_data_quality"],
             name="ml_prepare_model_input"),
        node(train_validate_register, ["breakdown_model_input", "params:breakdown_model"],
             "breakdown_training_result", name="ml_train_validate_register"),
        node(score_and_monitor, ["breakdown_training_result", "params:breakdown_model"],
             ["breakdown_predictions", "breakdown_drift_report"], name="ml_score_and_monitor"),
    ])
