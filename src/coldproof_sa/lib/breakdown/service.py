"""The breakdown model inside the running service: continuous training.

## How new sensor data reaches the model

    probe ─► MQTT bridge / POST /v1/telemetry/incoming ─► store (reading table)
                                                              │
                     ┌──────────── worker, every poll ◄───────┘
                     ▼
        retrain due? ── yes ─► assemble ► clean ► features ► train ► validate ► gate
             │                                                         │
             no                                       promoted ◄───────┘
             ▼                                           │
        score due? ── yes ─► score every appliance ◄─────┘ (always after a promotion)
                                   │
                                   ▼
                         drift check ─► significant? ─► retrain next poll

Kedro is the right tool for defining and running the pipeline as a batch job
(`kedro run --pipeline breakdown_model`), and the project already uses it.
It is not an orchestrator: nothing in Kedro notices that new readings have
arrived. The trigger therefore lives here, in the process that receives the
readings, and calls the same pipeline functions (`pipeline.py`). An
installation that prefers an external scheduler can turn this worker off
(``COLDPROOF_ML_AUTO=0``) and run ``coldproof-ml run`` from Windows Task
Scheduler or cron instead; the result is identical.

Retraining is due when any of these holds, and never more often than
``min_hours_between_trainings``:

* there is no production model yet (bootstrap);
* ``retrain_after_new_readings`` readings have arrived since the last run;
* ``retrain_after_new_breakdowns`` breakdowns have been recorded since then;
* ``retrain_every_hours`` have passed (scheduled refresh);
* the last drift check asked for it.

Every run is recorded in the store (`ml_run`) with its trigger and outcome,
whether the candidate was promoted or not. A failure in the worker is logged
and recorded; it never takes the service down.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pandas as pd

from . import pipeline as P
from .config import DEFAULT_CONFIG, BreakdownConfig
from .registry import ModelRegistry

logger = logging.getLogger("coldproof_sa.breakdown.service")


@dataclass
class DataSource:
    """How the service hands its data to the model, without the model knowing the store."""

    readings: Callable[[], list[dict]]
    appliances: Callable[[], list[dict]]
    breakdowns: Callable[[], list[dict]]
    reading_total: Callable[[], int]
    store: object | None = None     # has start_ml_run / finish_ml_run / record_drift


def appliances_from_store(store) -> list[dict]:
    """Every appliance in service, in the shape the model's features expect."""
    return [{"asset_id": row["asset_id"], "kind": row.get("kind"),
             "setpoint_c": row.get("setpoint_c"), "lower_c": row.get("alarm_min_c"),
             "upper_c": row.get("alarm_max_c"), "commissioned_at": row.get("created_at"),
             "facility_id": row.get("facility_id")}
            for row in store.appliances()]


def store_data_source(store) -> DataSource:
    """A DataSource reading straight from a `ColdProofStore`."""
    return DataSource(readings=lambda: store.all_readings(),
                      appliances=lambda: appliances_from_store(store),
                      breakdowns=lambda: store.breakdowns(),
                      reading_total=lambda: store.reading_total(),
                      store=store)


@dataclass
class _State:
    last_train_at: float | None = None
    readings_at_last_train: int = 0
    breakdowns_at_last_train: int = 0
    last_score_at: float | None = None
    drift_wants_retrain: bool = False
    last_error: str | None = None
    running: str | None = None
    predictions: pd.DataFrame | None = None
    features: pd.DataFrame | None = None
    reference: dict | None = None
    obs_end: pd.Series | None = None
    quality: dict = field(default_factory=dict)
    last_drift: dict | None = None
    last_run: dict | None = None


class BreakdownService:
    def __init__(self, registry: ModelRegistry, source: DataSource,
                 cfg: BreakdownConfig = DEFAULT_CONFIG):
        self.registry = registry
        self.source = source
        self.cfg = cfg
        self.state = _State()
        self._lock = threading.RLock()
        self._run_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def restore(self) -> None:
        """Pick up where the last process left off, so a restart is not a trigger."""
        store = self.source.store
        if store is None:
            return
        try:
            runs = [r for r in store.ml_runs(limit=20) if r.get("finished_at")]
        except Exception:                                       # pragma: no cover
            return
        for run in runs:
            summary = run.get("summary") or {}
            if "readings_total" not in summary:
                continue
            finished = pd.Timestamp(run["finished_at"])
            self.state.last_train_at = finished.timestamp()
            self.state.readings_at_last_train = int(summary["readings_total"])
            self.state.breakdowns_at_last_train = int(summary.get("breakdowns_total", 0))
            return

    # -- policy ------------------------------------------------------------
    def due_reason(self) -> str | None:
        """Why a retrain is due, ignoring the minimum interval."""
        st, cfg = self.state, self.cfg
        if self.registry.production_version() is None:
            return "bootstrap"
        if st.drift_wants_retrain:
            return "drift"
        try:
            readings = int(self.source.reading_total())
            breakdowns = len(self.source.breakdowns())
        except Exception:                                       # pragma: no cover
            readings, breakdowns = st.readings_at_last_train, st.breakdowns_at_last_train
        if breakdowns - st.breakdowns_at_last_train >= cfg.retrain_after_new_breakdowns:
            return "new_breakdowns"
        if readings - st.readings_at_last_train >= cfg.retrain_after_new_readings:
            return "new_readings"
        if st.last_train_at is None or \
                time.time() - st.last_train_at >= cfg.retrain_every_hours * 3600:
            return "schedule"
        return None

    def cooldown_until(self) -> float | None:
        last = self.state.last_train_at
        if last is None:
            return None
        until = last + self.cfg.min_hours_between_trainings * 3600
        return until if until > time.time() else None

    def retrain_reason(self, now: float | None = None) -> str | None:
        """The reason to retrain now, or None (nothing due, or still cooling down).

        A model in production is never retrained more often than
        ``min_hours_between_trainings``; a bootstrap is not held back.
        """
        reason = self.due_reason()
        if reason and reason != "bootstrap" and self.cooldown_until() is not None:
            return None
        return reason

    def invalidate(self) -> None:
        """Forget cached predictions (after a breakdown is logged or restored)."""
        with self._lock:
            self.state.predictions = None
            self.state.last_score_at = None

    def score_due(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        last = self.state.last_score_at
        return last is None or now - last >= self.cfg.score_every_minutes * 60

    # -- data --------------------------------------------------------------
    def _frames(self):
        readings = pd.DataFrame(self.source.readings())
        if readings.empty:
            readings = pd.DataFrame(columns=["asset_id", "measured_at", "temp_c",
                                             "humidity_pct", "probe_origin"])
        return readings, list(self.source.appliances()), list(self.source.breakdowns())

    # -- actions -----------------------------------------------------------
    def train(self, trigger: str = "manual") -> dict:
        """Run the training pipeline once. Serialised: one run at a time."""
        if not self._run_lock.acquire(blocking=False):
            return {"status": "busy", "detail": "A training run is already in progress."}
        store = self.source.store
        run_id = store.start_ml_run(trigger) if store is not None else None
        self.state.running = trigger
        try:
            readings, appliances, breakdowns = self._frames()
            total = int(self.source.reading_total())
            data = P.assemble_training_data(readings, appliances, breakdowns, self.cfg)
            prepared = P.prepare(data["readings"], data["appliances"], data["breakdowns"],
                                 self.cfg)
            result = P.train_and_register(prepared, data["breakdowns"], data["provenance"],
                                          self.registry, self.cfg, trigger=trigger)
            result["readings_total"] = total
            result["breakdowns_total"] = len(breakdowns)
            with self._lock:
                self.state.last_train_at = time.time()
                self.state.readings_at_last_train = total
                self.state.breakdowns_at_last_train = len(breakdowns)
                self.state.drift_wants_retrain = False
                self.state.last_error = None
                self.state.last_run = result
            if store is not None:
                store.finish_ml_run(run_id, result["status"], result.get("version"), result)
            if result["status"] == "promoted":
                self.score()
            return result
        except Exception as exc:
            logger.exception("[ML] Training run failed")
            with self._lock:
                self.state.last_error = f"{exc.__class__.__name__}: {exc}"
                self.state.last_train_at = time.time()
            if store is not None:
                store.finish_ml_run(run_id, "failed", None, {"error": self.state.last_error})
            return {"status": "failed", "error": self.state.last_error, "trigger": trigger}
        finally:
            self.state.running = None
            self._run_lock.release()

    def _installation_features(self):
        readings, appliances, breakdowns = self._frames()
        prepared = P.prepare(readings, appliances, breakdowns, self.cfg)
        return prepared, appliances, breakdowns

    def score(self) -> pd.DataFrame | None:
        """Score this installation's appliances with the production model."""
        prod = self.registry.production()
        if prod is None:
            return None
        model, card, reference = prod
        prepared, appliances, breakdowns = self._installation_features()
        preds = P.score_latest(model, card, prepared["features"], appliances, self.cfg,
                               reference=reference)
        preds["model_version"] = card.get("version")
        store = self.source.store
        if store is not None and hasattr(store, "record_predictions"):
            try:
                store.record_predictions(preds.to_dict(orient="records"), card.get("version"))
            except Exception:                                   # pragma: no cover
                logger.exception("[ML] Could not record the prediction history")
        with self._lock:
            self.state.predictions = preds
            self.state.features = prepared["features"]
            self.state.reference = reference
            self.state.obs_end = prepared["obs_end"]
            self.state.quality = prepared["quality"]
            self.state.last_score_at = time.time()
        self.check_drift(model, card, reference, prepared, breakdowns)
        return preds

    def check_drift(self, model=None, card=None, reference=None, prepared=None,
                    breakdowns=None) -> dict | None:
        if model is None:
            prod = self.registry.production()
            if prod is None:
                return None
            model, card, reference = prod
            prepared, _, breakdowns = self._installation_features()
        report = P.check_drift(model, card, reference, prepared["features"], breakdowns,
                               prepared["obs_end"], self.cfg)
        with self._lock:
            self.state.last_drift = report
            if report.get("retrain"):
                self.state.drift_wants_retrain = True
        store = self.source.store
        if store is not None:
            store.record_drift(report)
        return report

    def tick(self) -> dict:
        """One worker iteration. Public so tests and the CLI can drive it."""
        done = {}
        reason = self.retrain_reason()
        if reason:
            done["train"] = self.train(reason)
        elif self.score_due() and self.registry.production_version():
            preds = self.score()
            done["score"] = 0 if preds is None else int(len(preds))
        return done

    # -- worker ------------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="ml-worker", daemon=True)
        self._thread.start()
        logger.info("[ML] Continuous-training worker started.")

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)

    @property
    def worker_alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:                            # pragma: no cover
                logger.exception("[ML] Worker iteration failed")
                self.state.last_error = f"{exc.__class__.__name__}: {exc}"
            self._stop.wait(self.cfg.worker_poll_seconds)

    # -- reporting ---------------------------------------------------------
    def status(self) -> dict:
        st = self.state

        def iso(ts):
            return None if ts is None else datetime.fromtimestamp(ts, timezone.utc).isoformat()

        version = self.registry.production_version()
        card = self.registry.card(version) if version else None
        return {
            "production_version": version,
            "provenance": (card or {}).get("provenance", {}).get("label"),
            "trained_on_simulated_data": bool(card) and
            (card.get("provenance", {}).get("label") != "field"),
            "worker": {"running": self.worker_alive, "busy_with": st.running,
                       "poll_seconds": self.cfg.worker_poll_seconds},
            "last_training": iso(st.last_train_at),
            "last_scoring": iso(st.last_score_at),
            "next_training_reason": self.due_reason(),
            "cooldown_until": iso(self.cooldown_until()),
            "readings_since_training": max(0, int(self.source.reading_total())
                                           - st.readings_at_last_train),
            "drift_requests_retrain": st.drift_wants_retrain,
            "last_error": st.last_error,
            "policy": {k: getattr(self.cfg, k) for k in (
                "retrain_after_new_readings", "retrain_after_new_breakdowns",
                "retrain_every_hours", "min_hours_between_trainings",
                "score_every_minutes")},
        }


__all__ = ["BreakdownService", "DataSource", "appliances_from_store", "store_data_source"]
