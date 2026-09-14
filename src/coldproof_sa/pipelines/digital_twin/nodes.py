"""Digital twin nodes — the calibration loop.

Runs every time the pipeline runs:

    asset_register ─> initialise/refresh twins ─> ingest new telemetry
                                                  ─> detect warming episodes
                                                  ─> recalibrate each twin
                                                  ─> report drift
                                                  ─> hand calibrated parameters
                                                     to the risk engine

The twin registry is PERSISTED (`asset_twins` in the catalog). A re-run refreshes
metadata from configuration but never resets learned parameters — throwing away
accumulated calibration would discard the only real evidence the system has.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone

import pandas as pd

from coldproof_sa.lib.digital_twin import TwinRegistry

logger = logging.getLogger("coldproof_sa")


def initialise_twins(asset_register: list[dict], twin_params: dict) -> dict:
    """Create twins for new appliances; refresh metadata on known ones.

    Loads the persisted registry itself rather than taking it as a catalog
    input. The alternative — a second catalog entry aliased to the same file —
    was tried and silently discarded a run's calibration, because two entries
    pointing at one path is ambiguous about who writes last.

    Accumulated calibration is the only real evidence this system holds, so
    losing it must be impossible by construction, not merely unlikely.
    """
    from pathlib import Path
    import json

    registry_path = Path(twin_params.get("registry_path",
                                         "data/06_models/asset_twins.json"))
    registry = TwinRegistry()
    if registry_path.exists():
        try:
            registry = TwinRegistry.from_dict(
                json.loads(registry_path.read_text(encoding="utf-8")))
            calibrations = sum(len(t.accepted_calibrations) for t in registry)
            logger.info("[TWIN] Loaded %d existing twin(s) carrying %d accepted "
                        "calibration(s) from %s.", len(registry), calibrations,
                        registry_path)
        except Exception as exc:
            # Refusing to start fresh is deliberate: silently resetting would
            # destroy the accumulated evidence and look like a successful run.
            raise RuntimeError(
                f"Could not read the twin registry at {registry_path} ({exc}). "
                "Refusing to start from scratch, because that would discard every "
                "calibration this system has learned. Move the file aside "
                "deliberately if you intend to reset.") from exc
    else:
        logger.info("[TWIN] No registry at %s — first run, twins start on their "
                    "configured priors.", registry_path)

    before = len(registry)

    for record in asset_register:
        twin = registry.upsert_from_asset_record(record)
        twin.process_noise_per_day = float(
            twin_params.get("process_noise_per_day", twin.process_noise_per_day))

    retired = set(registry.twins) - {r["asset_id"] for r in asset_register}
    if retired and twin_params.get("drop_retired_assets", False):
        for asset_id in retired:
            registry.twins.pop(asset_id, None)
        logger.info("[TWIN] Dropped %d retired twin(s): %s",
                    len(retired), ", ".join(sorted(retired)))
    elif retired:
        logger.info("[TWIN] %d twin(s) no longer in the asset register, KEPT so their "
                    "calibration history survives: %s. Set "
                    "digital_twin.drop_retired_assets=true to remove them.",
                    len(retired), ", ".join(sorted(retired)))

    logger.info("[TWIN] Registry: %d twin(s) (%d new this run).",
                len(registry), len(registry) - before)
    return registry.as_dict()


def load_telemetry(twin_params: dict, asset_register: list[dict]) -> dict:
    """Collect telemetry for calibration, or say plainly there is none.

    Real telemetry arrives from the API's recorded history (written to
    `telemetry.source_path`). When that file is absent the node can generate a
    demonstration stream, but ONLY when explicitly enabled, and every reading it
    makes is tagged `local_sim` — which the twin refuses to count as field
    evidence. Synthetic data can never quietly become proof about a real fridge.
    """
    from pathlib import Path
    import json

    source = Path(twin_params.get("telemetry_path", ""))
    if source.exists():
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
            # `streams` is this pipeline's own key; `by_asset` is the API's. Both
            # are accepted BY NAME rather than falling back to "the whole
            # payload", which previously counted the characters of a
            # `generated_at` string as though they were readings.
            if isinstance(payload, dict):
                container = (payload.get("streams") or payload.get("by_asset")
                             or payload)
            else:
                container = {}
            streams = {k: v for k, v in container.items() if isinstance(v, list)}
            if not streams:
                raise ValueError(
                    "no per-asset reading lists found (expected a 'streams' or "
                    "'by_asset' object mapping asset_id -> [readings])")
            total = sum(len(v) for v in streams.values())
            logger.info("[TWIN] Loaded %d reading(s) across %d asset(s) from %s.",
                        total, len(streams), source)
            # The file-level label is only a DEFAULT. Each reading carries its
            # own provenance and that is what decides the standing of the
            # calibration it produces.
            return {"available": True, "source": "field", "streams": streams,
                    "path": str(source)}
        except Exception as exc:
            logger.warning("[TWIN] Could not read %s (%s).", source, exc)

    if not twin_params.get("synthesise_telemetry", False):
        logger.info("[TWIN] No telemetry at %s and synthesise_telemetry=false. "
                    "Twins keep their existing calibration; nothing new is learned "
                    "this run.", source)
        return {"available": False, "source": "none", "streams": {},
                "reason": "no telemetry file and synthesis disabled"}

    streams = _synthesise(asset_register, twin_params)
    logger.warning("[TWIN] Generating SIMULATED telemetry for %d asset(s). Every "
                   "reading is tagged 'local_sim' and can never count as field "
                   "calibration.", len(streams))
    return {"available": True, "source": "local_sim", "streams": streams,
            "reason": "synthesised for demonstration"}


def _synthesise(asset_register: list[dict], twin_params: dict) -> dict:
    """Demonstration streams: normal operation punctuated by outages.

    Each appliance warms at its own configured k, with sensor noise, so the
    calibration loop has something real-shaped to learn from.
    """
    import random

    seed = int(twin_params.get("synthetic_seed", 42))
    episodes = int(twin_params.get("synthetic_episodes", 6))
    interval_h = float(twin_params.get("synthetic_interval_hours", 1 / 12))
    ambient = float(twin_params.get("synthetic_ambient_c", 28.0))
    noise = float(twin_params.get("synthetic_noise_c", 0.15))

    rng = random.Random(seed)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    streams: dict[str, list[dict]] = {}

    for record in asset_register:
        k = float(record.get("k_per_hour", 0.8))
        setpoint = float(record.get("setpoint_c", 5.0))
        readings: list[dict] = []
        clock = start
        for _ in range(episodes):
            for _ in range(24):  # quiet running
                readings.append({
                    "ts": clock.isoformat(),
                    "temp_c": round(setpoint + rng.gauss(0, 0.3), 3),
                    "probe_origin": "local_sim"})
                clock += timedelta(hours=interval_h)
            hours = rng.uniform(1.5, 3.0)
            steps = max(6, int(hours / interval_h))
            for step in range(steps):     # cooling lost
                t = step * interval_h
                temp = ambient + (setpoint - ambient) * math.exp(-k * t)
                readings.append({
                    "ts": clock.isoformat(),
                    "temp_c": round(temp + rng.gauss(0, noise), 3),
                    "probe_origin": "local_sim"})
                clock += timedelta(hours=interval_h)
            clock += timedelta(hours=rng.uniform(6, 30))   # gap before the next
        streams[record["asset_id"]] = readings
    return streams


def _reading_source(reading: dict, default: str) -> str:
    """Provenance of one reading.

    `source` is what the API writes; `probe_origin` is what the MQTT bridge and
    the synthesiser write. Both are read, neither is guessed at: a reading with
    no provenance at all is `unknown`, which is not in FIELD_SOURCES and so can
    never promote a twin to field-calibrated.
    """
    value = reading.get("source") or reading.get("probe_origin")
    return str(value) if value else default


def _runs_by_source(readings, default: str = "unknown"):
    """Split a stream into contiguous runs that share one provenance."""
    run: list[dict] = []
    current: str | None = None
    for reading in readings:
        label = _reading_source(reading, default)
        if current is None or label == current:
            current = label
            run.append(reading)
            continue
        yield current, run
        current, run = label, [reading]
    if run and current is not None:
        yield current, run


def calibrate_twins(twins: dict, telemetry: dict, twin_params: dict,
                    storage_params: dict) -> tuple[dict, dict]:
    """Fold every detected warming episode into its twin.

    Returns the updated registry and a calibration log. The log records
    rejections as well as acceptances — "why has this fridge not calibrated in
    six weeks" must be answerable.
    """
    registry = TwinRegistry.from_dict(twins)
    generated_at = datetime.now(timezone.utc).isoformat()

    if not telemetry.get("available"):
        logger.info("[TWIN] No telemetry to calibrate from this run.")
        return registry.as_dict(), {
            "generated_at": generated_at, "telemetry_available": False,
            "reason": telemetry.get("reason", "no telemetry"),
            "episodes_detected": 0, "calibrations_accepted": 0,
            "calibrations_rejected": 0, "by_asset": {}}

    ambient = float(twin_params.get("calibration_ambient_c",
                                    storage_params.get("ambient_c") or 28.0))
    source = telemetry.get("source", "field")
    interval = twin_params.get("synthetic_interval_hours") \
        if source == "local_sim" else None

    by_asset: dict[str, dict] = {}
    detected = accepted = rejected = 0

    for asset_id, readings in (telemetry.get("streams") or {}).items():
        # A stream can mix provenance — a clinic running a simulated feed while
        # its hardware probe is repaired, for instance. Splitting it into
        # contiguous same-source runs means an episode is calibrated under the
        # provenance of the readings that actually produced it, and an episode
        # straddling a source change is simply too short to qualify. Labelling
        # the whole file by its first reading would let one simulated segment
        # promote a twin to "field-calibrated".
        outcomes = []
        for run_source, run in _runs_by_source(readings, default=source):
            outcomes.extend(registry.ingest(
                asset_id, run, ambient_c=ambient, source=run_source,
                interval_hours=interval if run_source == "local_sim" else None))
        detected += len(outcomes)
        a = sum(1 for o in outcomes if o["event"]["accepted"])
        accepted += a
        rejected += len(outcomes) - a
        twin = registry.get(asset_id)
        by_asset[asset_id] = {
            "readings": len(readings),
            "sources": sorted({s for s, _ in _runs_by_source(readings, default=source)}),
            "episodes_detected": len(outcomes),
            "accepted": a,
            "rejected": len(outcomes) - a,
            "rejection_reasons": [o["event"]["reason"] for o in outcomes
                                  if not o["event"]["accepted"]],
            "k_after": round(twin.k.value, 5) if twin else None,
            "k_relative_sd": round(twin.k.relative_sd, 4) if twin else None,
            "calibration_status": twin.calibration_status if twin else None,
        }

    logger.info("[TWIN] Calibration: %d episode(s) detected, %d accepted, %d rejected "
                "(source=%s).", detected, accepted, rejected, source)
    return registry.as_dict(), {
        "generated_at": generated_at, "telemetry_available": True,
        "telemetry_source": source, "ambient_c": ambient,
        "episodes_detected": detected, "calibrations_accepted": accepted,
        "calibrations_rejected": rejected, "by_asset": by_asset}


def twin_status_report(twins: dict, calibration_log: dict) -> dict:
    """Fleet-level twin health: what is calibrated, what is drifting, what is guessed."""
    registry = TwinRegistry.from_dict(twins)
    summaries = registry.summary()

    by_status: dict[str, int] = {}
    degrading, biased, uncalibrated = [], [], []
    for summary in summaries:
        status = summary["calibration_status"]
        by_status[status] = by_status.get(status, 0) + 1
        if summary["drift"]["status"] == "degrading":
            degrading.append({"asset_id": summary["asset_id"],
                              "facility_id": summary["facility_id"],
                              "change_pct": summary["drift"]["change_pct"],
                              "detail": summary["drift"]["detail"]})
        if summary["residuals"]["biased"]:
            biased.append({"asset_id": summary["asset_id"],
                           "mean_error_c": summary["residuals"]["mean_error_c"]})
        if status in ("uncalibrated", "synthetic_only"):
            uncalibrated.append(summary["asset_id"])

    field_calibrated = sum(1 for s in summaries if s["is_field_calibrated"])
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "twins": len(summaries),
        "by_calibration_status": dict(sorted(by_status.items())),
        "field_calibrated": field_calibrated,
        "field_calibrated_fraction": round(field_calibrated / len(summaries), 3)
        if summaries else 0.0,
        "degrading_assets": degrading,
        "biased_residual_assets": biased,
        "not_field_calibrated": uncalibrated,
        "last_calibration_run": {
            "episodes_detected": calibration_log.get("episodes_detected", 0),
            "accepted": calibration_log.get("calibrations_accepted", 0),
            "rejected": calibration_log.get("calibrations_rejected", 0),
            "source": calibration_log.get("telemetry_source", "none"),
        },
        "assets": summaries,
    }

    if degrading:
        logger.warning("[TWIN] %d appliance(s) DEGRADING — k rising beyond noise: %s",
                       len(degrading), ", ".join(d["asset_id"] for d in degrading))
    if uncalibrated:
        logger.warning("[TWIN] %d appliance(s) have NO field calibration: %s. Their "
                       "margins are order-of-magnitude guides, not measurements.",
                       len(uncalibrated), ", ".join(uncalibrated))
    return report


def twin_table(report: dict) -> pd.DataFrame:
    """Flat per-appliance twin state, for inspection and the dashboard."""
    rows = []
    for asset in report.get("assets", []):
        k = asset["k"]
        rows.append({
            "asset_id": asset["asset_id"],
            "facility_id": asset["facility_id"],
            "k_per_hour": k["value"],
            "k_ci95_low": k["ci95_low"],
            "k_ci95_high": k["ci95_high"],
            "k_uncertainty_pct": round(k["relative_sd"] * 100, 1),
            "observations": k["observations"],
            "calibration_status": asset["calibration_status"],
            "field_calibrated": asset["is_field_calibrated"],
            "drift": asset["drift"]["status"],
            "drift_change_pct": asset["drift"].get("change_pct"),
            "residual_bias_c": asset["residuals"]["mean_error_c"],
            "updated_at": asset["updated_at"],
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(["calibration_status", "asset_id"]).reset_index(drop=True)
    return df
