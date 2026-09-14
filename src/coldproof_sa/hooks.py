"""Kedro hooks: readable stage logging, lineage recording, credential injection.

Hook methods deliberately declare a SUBSET of each spec's arguments. Pluggy
matches hook arguments by name and permits a subset, so this stays compatible
across Kedro versions that add arguments to a spec — which they do. Declaring
the full signature is what breaks on upgrade.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from kedro.framework.hooks import hook_impl

logger = logging.getLogger("coldproof_sa")

# Values that mean "nobody filled this in". Treated as absent so a forgotten
# .env.example copy never sends a meaningless key on every request.
_PLACEHOLDERS = {
    "", "your-openweathermap-key-here", "REPLACE_ME", "paste-your-key-here",
    "changeme", "change-me", "xxx", "your-key",
}

_LINEAGE_PATH = Path("data/09_reporting/data_lineage.log")

_STAGE_BANNERS = {
    "facilit": "FACILITIES",
    "road": "ROAD NETWORK",
    "graph": "ROAD NETWORK",
    "snap": "ROAD NETWORK",
    "audit": "DATA AUDIT",
    "asset": "STORAGE RISK",
    "interruption": "STORAGE RISK",
    "triage": "STORAGE RISK",
    "route": "ROUTING",
    "departure": "ROUTING",
    "od_pair": "ROUTING",
    "validation": "VALIDATION",
    "report": "REPORTING",
    "status": "REPORTING",
}


def _banner_for(node_name: str) -> str:
    low = node_name.lower()
    for fragment, banner in _STAGE_BANNERS.items():
        if fragment in low:
            return banner
    return "PIPELINE"


class CredentialsToEnvHook:
    """Put the OpenWeatherMap key into the environment for `lib.weather_engine`.

    Read from conf/local/credentials.yml (git-ignored). The value is never
    logged, never returned in a reading, and never sent to the frontend.
    """

    @hook_impl
    def after_context_created(self, context: Any) -> None:
        try:
            creds = context.config_loader["credentials"]
        except Exception:
            creds = None
        key = ((creds or {}).get("openweathermap") or {}).get("api_key")
        if key and str(key).strip().lower() not in _PLACEHOLDERS:
            os.environ.setdefault("OPENWEATHERMAP_API_KEY", str(key).strip())
            logger.info("[WEATHER] OpenWeatherMap key loaded from credentials "
                        "(value not logged).")
        else:
            logger.info("[WEATHER] No OpenWeatherMap key configured — using the "
                        "keyless Open-Meteo provider.")


class StageBannerHook:
    """Readable per-node banners and timings."""

    def __init__(self) -> None:
        self._started: dict[str, float] = {}

    @hook_impl
    def before_node_run(self, node: Any) -> None:
        self._started[node.name] = time.time()
        logger.info("[%s] %s ...", _banner_for(node.name), node.name)

    @hook_impl
    def after_node_run(self, node: Any, outputs: dict[str, Any]) -> None:
        elapsed = time.time() - self._started.pop(node.name, time.time())
        produced = ", ".join(outputs.keys()) if outputs else "-"
        logger.info("[%s] %s done in %.2fs -> %s",
                    _banner_for(node.name), node.name, elapsed, produced)

    @hook_impl
    def on_node_error(self, node: Any, error: Exception) -> None:
        logger.error("[%s] %s FAILED: %s: %s", _banner_for(node.name), node.name,
                     error.__class__.__name__, error)


class DataLineageHook:
    """Append every dataset save to a lineage log.

    Reframed deliberately: in a medical context this is not MLOps housekeeping,
    it is the audit trail — configuration management and traceability of the
    kind ISO 13485 expects of a quality system. Same code, correct name.
    """

    @hook_impl
    def after_dataset_saved(self, dataset_name: str, data: Any) -> None:
        try:
            _LINEAGE_PATH.parent.mkdir(parents=True, exist_ok=True)
            record = {"dataset": dataset_name, "ts": time.time()}
            if dataset_name == "graph_metrics" and isinstance(data, dict):
                record["graph_available"] = data.get("available")
                record["edges_main"] = data.get("edges_main")
                logger.info("[ROAD NETWORK] Graph: available=%s, %s edges",
                            data.get("available"), data.get("edges_main"))
            elif dataset_name == "facility_registry" and isinstance(data, list):
                record["facility_count"] = len(data)
            with _LINEAGE_PATH.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")
        except Exception:
            # Lineage is best effort. It must never fail a run.
            logger.debug("lineage record skipped for %s", dataset_name, exc_info=True)
