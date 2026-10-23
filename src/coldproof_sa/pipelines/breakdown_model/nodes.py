"""Breakdown model nodes: thin wrappers over `coldproof_sa.lib.breakdown`.

    installation store ─► assemble (with provenance) ─► clean ─► features
         ─► temporal split ─► train ─► validate vs baseline and production
         ─► promotion gate ─► register (and promote) ─► score ─► drift report

The same functions run inside the API's continuous-training worker
(`lib/breakdown/service.py`), so `kedro run --pipeline breakdown_model` and
the worker produce the same model from the same data.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

import pandas as pd

from coldproof_sa.lib.breakdown import pipeline as P
from coldproof_sa.lib.breakdown.config import BreakdownConfig
from coldproof_sa.lib.breakdown.registry import ModelRegistry
from coldproof_sa.lib.breakdown.service import appliances_from_store

logger = logging.getLogger("coldproof_sa")


def _cfg(params: dict) -> BreakdownConfig:
    return BreakdownConfig.from_params(params.get("config") or {})


def _registry(params: dict) -> ModelRegistry:
    path = os.environ.get("COLDPROOF_ML_REGISTRY") or params.get("registry_path",
                                                                 "data/06_models/breakdown")
    return ModelRegistry(Path(path))


def load_installation_data(params: dict):
    """Readings, appliances and breakdowns from this installation's store."""
    from coldproof_sa.lib.store import ColdProofStore

    path = os.environ.get("COLDPROOF_DB") or params.get("store_path", "data/coldproof.sqlite3")
    if not Path(path).exists():
        logger.warning("[ML] No store at %s: the model trains on the simulated fleet only.",
                       path)
        empty = pd.DataFrame(columns=["asset_id", "measured_at", "temp_c", "humidity_pct",
                                      "probe_origin"])
        return empty, [], []
    st = ColdProofStore(path)
    try:
        readings = pd.DataFrame(st.all_readings())
        if readings.empty:
            readings = pd.DataFrame(columns=["asset_id", "measured_at", "temp_c",
                                             "humidity_pct", "probe_origin"])
        return readings, appliances_from_store(st), st.breakdowns()
    finally:
        st.close()


def prepare_model_input(params: dict):
    """Assemble the training data (with provenance), clean it and build features."""
    cfg = _cfg(params)
    readings, appliances, breakdowns = load_installation_data(params)
    data = P.assemble_training_data(readings, appliances, breakdowns, cfg)
    prepared = P.prepare(data["readings"], data["appliances"], data["breakdowns"], cfg)
    logger.info("[ML] Training data: %s, %d appliance-days",
                data["provenance"]["label"], len(prepared["features"]))
    model_input = {"features": prepared["features"], "obs_end": prepared["obs_end"],
                   "breakdowns": data["breakdowns"], "provenance": data["provenance"],
                   "quality": prepared["quality"]}
    quality = {k: v for k, v in prepared["quality"].items() if k != "per_asset"}
    quality["provenance"] = data["provenance"]
    return model_input, quality


def train_validate_register(model_input: dict, params: dict) -> dict:
    """Train a candidate, validate it, gate it, register it, promote it if it passes."""
    prepared = {"features": model_input["features"], "obs_end": model_input["obs_end"],
                "quality": model_input["quality"]}
    result = P.train_and_register(prepared, model_input["breakdowns"],
                                  model_input["provenance"], _registry(params), _cfg(params),
                                  trigger="kedro")
    return dict(result)


def score_and_monitor(training_result: dict, params: dict):
    """Score the installation with whatever is in production, and check drift."""
    cfg = _cfg(params)
    prod = _registry(params).production()
    if prod is None:
        return pd.DataFrame(columns=["asset_id", "status"]), {
            "status": "no_production_model",
            "training_result": training_result.get("status")}
    model, card, reference = prod
    readings, appliances, breakdowns = load_installation_data(params)
    prepared = P.prepare(readings, appliances, breakdowns, cfg)
    preds = P.score_latest(model, card, prepared["features"], appliances, cfg,
                           reference=reference)
    preds["model_version"] = card.get("version")
    report = P.check_drift(model, card, reference, prepared["features"], breakdowns,
                           prepared["obs_end"], cfg)
    return preds, report
