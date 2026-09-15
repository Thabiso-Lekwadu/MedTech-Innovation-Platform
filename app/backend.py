"""ColdProof SA — FastAPI backend.

Successor to EcoTransit's `live_backend.py`, rebuilt for the vaccine domain and
cut down from 154k of one file to something a reviewer can read.

What carries over, because it was right:

  * **Ground-truth override.** A fresh probe reading within `SENSOR_STALE_SECONDS`
    *is* the temperature; the thermal model is suppressed while it holds and
    resumes only when readings stop. Best idea in the original codebase.
  * **Provenance on every reading.** `probe_origin` travels with the data and is
    surfaced in the API and the dashboard, so a simulated reading can never
    masquerade as a real one. In a system informing a discard decision that is a
    safety property, not housekeeping.
  * **Fail loud.** An endpoint whose artefact does not exist returns 503. It never
    fabricates. Carried over verbatim in spirit from `app/backend/main.py`:
    "the frontend must never show a graph the pipeline has not produced".

What is new:

  * Storage is a first-class citizen. `/v1/storage/*` covers clinic refrigerators,
    which is where vaccines spend more than 99% of their life and where the
    original system had nothing at all.
  * Every disposition is a potency verdict, not a temperature threshold.
  * Consignments carry a sealed, hash-chained custody record.

Run:  uvicorn app.backend:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from coldproof_sa.lib import ai_advisor, weather_engine
from coldproof_sa.lib.custody_record import CustodyChain, pseudonymise, to_epi_stock_event
from coldproof_sa.lib.digital_twin import FIELD_SOURCES, TwinRegistry, detect_warming_episodes
from coldproof_sa.lib.facilities import FacilityRegistry, province_of
from coldproof_sa.lib.potency import EPI_PRODUCTS, ExposureState, ProductProfile
from coldproof_sa.lib.sensors import (
    SENSORS,
    assess_sensor,
    get_sensor,
    qualify_verdict,
)
from coldproof_sa.lib.telematics import (
    Position,
    PositionTrack,
    locate_on_route,
    parse_osmand,
    progress_report,
)
from coldproof_sa.lib.routing import (
    compare_departure_windows,
    compare_weightings,
    evaluate_route,
    nearest_reachable_facilities,
    route_between,
)
from coldproof_sa.lib.sa_boundary import (
    SA_BBOX_DICT,
    SA_CENTRE,
    boundary_info,
    classify_point,
)
from coldproof_sa.lib.storage_risk import (
    FridgeThermalProfile,
    InterruptionWindow,
    simulate_storage_interruption,
    triage_assets,
)
from coldproof_sa.lib.validation import run_suite, to_markdown

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s | %(message)s")
logger = logging.getLogger("coldproof.backend")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
# Paths MUST match conf/base/catalog.yml. The pipeline writes these artefacts
# and the service reads them — one graph, one registry, no drift. Overridable by
# environment for containerised deployment, never divergent by default.
DATA_DIR = Path(os.environ.get("COLDPROOF_DATA_DIR", "data"))
GRAPH_PATH = Path(os.environ.get(
    "COLDPROOF_GRAPH", DATA_DIR / "08_graph" / "road_graph_bundle.pkl"))
FACILITIES_PATH = Path(os.environ.get(
    "COLDPROOF_FACILITIES", DATA_DIR / "03_primary" / "facility_registry.json"))
SNAP_PATH = Path(os.environ.get(
    "COLDPROOF_SNAP", DATA_DIR / "08_graph" / "facility_snap.json"))
ASSET_REGISTER_PATH = Path(os.environ.get(
    "COLDPROOF_ASSETS", DATA_DIR / "05_model_input" / "asset_register.json"))
# The persistent twin registry. Written by the `digital_twin` pipeline, read
# here, and written back when the service calibrates from live telemetry —
# ONE file, so the API and the pipeline cannot drift into two different beliefs
# about the same physical appliance.
TWIN_REGISTRY_PATH = Path(os.environ.get(
    "COLDPROOF_TWINS", DATA_DIR / "06_models" / "asset_twins.json"))
# Where recorded probe readings are appended for the calibration pipeline to
# pick up. `digital_twin.telemetry_path` in conf/base/parameters.yml.
TELEMETRY_PATH = Path(os.environ.get(
    "COLDPROOF_TELEMETRY", DATA_DIR / "02_intermediate" / "telemetry_readings.json"))
# Readings are appended to disk in batches; a per-reading write would fsync on
# every MQTT message.
TELEMETRY_FLUSH_EVERY = int(os.environ.get("COLDPROOF_TELEMETRY_FLUSH", "20"))
# Cap the on-disk stream so an unattended demo cannot fill a disk. At a
# 5-minute logging interval this is about six weeks per appliance.
TELEMETRY_MAX_PER_ASSET = int(os.environ.get("COLDPROOF_TELEMETRY_MAX", "12000"))

# A fresh probe reading is the truth for this long. Carried over from the
# original's SENSOR_STALE_SECONDS.
SENSOR_STALE_SECONDS = float(os.environ.get("COLDPROOF_SENSOR_STALE_S", "30"))

# Facility signing keys. In production these come from a secret store, one per
# facility, held by the PROVINCIAL DEPOT — never by the reporting clinic, which
# is what makes the record attributable rather than merely hashed.
_DEMO_KEY = os.environ.get("COLDPROOF_SIGNING_KEY", "").encode() or b"coldproof-demo-key-not-for-production"
_PSEUDONYM_SALT = os.environ.get("COLDPROOF_SALT", "coldproof-demo-salt")

app = FastAPI(
    title="ColdProof SA — Vaccine Cold-Chain Integrity API",
    version="0.1.0",
    description="Predictive cold-chain integrity for temperature-sensitive medicines. "
                "TRL 4 prototype — not a registered medical device.",
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                   allow_headers=["*"])

_lock = threading.Lock()


# ---------------------------------------------------------------------------
# In-memory state
# ---------------------------------------------------------------------------
class AssetState:
    """One monitored appliance or cargo box."""

    def __init__(self, asset_id: str, facility_id: str, kind: str = "fridge",
                 product_key: str = "hexavalent_dtp_hepb_hib_ipv",
                 profile: FridgeThermalProfile | None = None):
        self.asset_id = asset_id
        self.facility_id = facility_id
        self.kind = kind
        self.product_key = product_key
        self.profile = profile or FridgeThermalProfile(asset_id=asset_id)
        self.exposure = ExposureState(product=EPI_PRODUCTS[product_key])
        self.last_temp_c: float | None = None
        self.last_humidity_pct: float | None = None
        self.last_reading_ts: float | None = None
        self.probe_origin: str | None = None
        self.history: list[dict] = []
        self.doses: int = 0
        # What instrument is reporting. Set from the reading itself, because the
        # node knows and configuration only thinks it does.
        self.sensor_key: str | None = None
        # When the last reading was MEASURED, as distinct from when it arrived.
        # A bridge flushing a buffer after a reconnect delivers hours of
        # readings in milliseconds; using arrival times would compress that into
        # no elapsed exposure at all and hand the twin a nonsense time axis.
        self.last_measured_epoch: float | None = None

    @property
    def sensor_is_fresh(self) -> bool:
        return (self.last_reading_ts is not None
                and (time.time() - self.last_reading_ts) <= SENSOR_STALE_SECONDS)

    def observe(self, temp_c: float, hours: float, origin: str,
                humidity_pct: float | None = None,
                measured_epoch: float | None = None,
                sensor_key: str | None = None) -> None:
        self.exposure.observe(temp_c, hours)
        self.last_temp_c = temp_c
        self.last_humidity_pct = humidity_pct
        self.last_reading_ts = time.time()
        self.last_measured_epoch = measured_epoch
        self.probe_origin = origin
        if sensor_key and sensor_key != self.sensor_key:
            if self.sensor_key:
                logger.warning(
                    "%s was configured with a %s but is reporting a %s. The "
                    "REPORTED model wins — the node knows what is wired to it. "
                    "Update assets.register if the probe was changed on purpose.",
                    self.asset_id, self.sensor_key, sensor_key)
            self.sensor_key = sensor_key
        measured = (datetime.fromtimestamp(measured_epoch, timezone.utc)
                    if measured_epoch else datetime.now(timezone.utc))
        self.history.append({
            # The MEASUREMENT time when the device supplied one, so a replayed
            # buffer keeps the time axis it was actually recorded on.
            "ts": measured.isoformat(),
            "received_at": datetime.now(timezone.utc).isoformat(),
            "temp_c": round(temp_c, 3),
            "humidity_pct": humidity_pct,
            "probe_origin": origin,
            "sensor": self.sensor_key,
        })
        if len(self.history) > 5000:
            self.history = self.history[-5000:]

    def snapshot(self) -> dict:
        product = EPI_PRODUCTS[self.product_key]
        # The verdict is qualified by what the instrument can actually support.
        # A freeze-blind probe on a freeze-sensitive product cannot certify "no
        # freeze excursion", so `usable` becomes `review` with the reason
        # stated. The verdict is never upgraded here, only held back.
        assessment = assess_sensor(self.sensor_key, product, self.probe_origin)
        verdict = qualify_verdict(self.exposure.verdict(), assessment)
        in_spec = (self.last_temp_c is not None
                   and product.target_min_c <= self.last_temp_c <= product.target_max_c)
        return {
            "asset_id": self.asset_id,
            "facility_id": self.facility_id,
            "kind": self.kind,
            "product": self.product_key,
            "doses": self.doses,
            "last_temp_c": self.last_temp_c,
            "last_humidity_pct": self.last_humidity_pct,
            "in_spec": in_spec,
            "target_range_c": [product.target_min_c, product.target_max_c],
            "sensor_fresh": self.sensor_is_fresh,
            "probe_origin": self.probe_origin,
            "data_feed_source": _feed_source_label(self.probe_origin, self.sensor_is_fresh),
            "k_per_hour": self.profile.k_per_hour,
            "k_fit_r_squared": self.profile.fit_r_squared,
            "latent_reserve_hours": self.profile.latent_reserve_hours,
            "exposure": self.exposure.as_dict(),
            "disposition": verdict["status"],
            "reason": verdict["reason"],
            "detail": verdict.get("detail", ""),
            "reading_count": len(self.history),
            "sensor": assessment.sensor.as_dict(),
            "sensor_assessment": assessment.as_dict(),
            "freeze_detection": assessment.freeze_detection,
            "downgraded_by_sensor": verdict.get("downgraded_by_sensor", False),
        }


def _feed_source_label(origin: str | None, fresh: bool) -> str:
    """State plainly whether a temperature is real or simulated. Never blur it."""
    if origin is None:
        return "NO PROBE DATA — thermal model only"
    if not fresh:
        return f"STALE ({origin}) — thermal model has resumed"
    if origin in ("hardware", "esp32_hardware", "physical_probe"):
        return "GENUINE HARDWARE PROBE"
    if origin in ("wokwi", "wokwi_hardware"):
        return "SIMULATED DEVICE (Wokwi) — not physical hardware"
    if origin in ("local_sim", "simulator"):
        return "SIMULATED FALLBACK FEED"
    if origin in ("unspecified", "traccar"):
        # A transport is not an instrument. Something is reporting a number and
        # has not said what took it, which is not the same as a probe.
        return "UNDECLARED PROBE — source not stated by the device"
    return f"UNVERIFIED SOURCE ({origin})"


STATE: dict[str, AssetState] = {}
CHAINS: dict[str, CustodyChain] = {}
CERTIFICATES: dict[str, dict] = {}
_registry: FacilityRegistry | None = None
_bundle: Any = None
_snapped: dict = {}
_graph_meta: dict | None = None
_twins: TwinRegistry | None = None
_pending_telemetry: int = 0


# ---------------------------------------------------------------------------
# Digital twins
# ---------------------------------------------------------------------------
def twins() -> TwinRegistry:
    """The persistent twin registry, shared with the pipeline.

    Loaded lazily and cached. If the file is missing this is an EMPTY registry,
    not a fabricated one: an appliance the system has never learned anything
    about must report that, not be handed a plausible-looking twin.
    """
    global _twins
    if _twins is None:
        _twins = TwinRegistry.load(TWIN_REGISTRY_PATH)
        if len(_twins):
            field_calibrated = sum(1 for t in _twins if t.is_field_calibrated)
            logger.info("Loaded %d twin(s) from %s — %d field-calibrated.",
                        len(_twins), TWIN_REGISTRY_PATH, field_calibrated)
        else:
            logger.warning(
                "No twin registry at %s. Every appliance will use the CONFIGURED "
                "indicative constants and report itself uncalibrated. Run "
                "`uv run kedro run --pipeline digital_twin` to create it.",
                TWIN_REGISTRY_PATH)
    return _twins


def _persist_twins() -> None:
    try:
        twins().save(TWIN_REGISTRY_PATH)
    except Exception as exc:                                     # pragma: no cover
        logger.error("Could not write the twin registry to %s (%s). Calibration "
                     "learned in this process will be lost on restart.",
                     TWIN_REGISTRY_PATH, exc)


def _twin_provenance(asset_id: str) -> dict:
    """What the risk numbers for this asset are actually founded on."""
    twin = twins().get(asset_id)
    if twin is None or not twin.accepted_calibrations:
        return {"parameter_source": "configured", "calibration_status": "uncalibrated",
                "field_calibrated": False, "calibrations": 0, "k_ci95": None,
                "k_uncertainty_pct": None, "drift": "insufficient_data",
                "confidence_note": (
                    "Using the indicative value from parameters.yml. This appliance "
                    "has taught the system nothing yet — treat the margin as an "
                    "order-of-magnitude guide.")}
    lo, hi = twin.k.interval()
    return {"parameter_source": "digital_twin",
            "calibration_status": twin.calibration_status,
            "field_calibrated": twin.is_field_calibrated,
            "calibrations": len(twin.accepted_calibrations),
            "k_ci95": [round(lo, 4), round(hi, 4)],
            "k_uncertainty_pct": round(twin.k.relative_sd * 100, 1),
            "drift": twin.drift_report()["status"],
            "confidence_note": twin.confidence_note()}


def _profile_for(state: "AssetState"):
    """Prefer what the appliance has demonstrated over what configuration guessed."""
    twin = twins().get(state.asset_id)
    if twin is not None and twin.accepted_calibrations:
        profile = twin.to_profile()
        profile.latent_reserve_hours = twin.latent_reserve_hours
        return profile
    return state.profile


# ---------------------------------------------------------------------------
# Telemetry persistence
# ---------------------------------------------------------------------------
def _telemetry_on_disk() -> dict[str, list[dict]]:
    if not TELEMETRY_PATH.exists():
        return {}
    try:
        data = json.loads(TELEMETRY_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Could not read %s (%s) — this run's readings will start a "
                       "new file; move the old one aside rather than losing it.",
                       TELEMETRY_PATH, exc)
        return {}
    return data.get("by_asset", {}) if isinstance(data, dict) else {}


def _flush_telemetry(force: bool = False) -> None:
    """Append recorded readings to the file the calibration pipeline reads.

    This is what closes the loop end to end: a probe reading arrives over MQTT,
    lands here, and the next `kedro run --pipeline calibrate` folds any warming
    episode it contains into that appliance's twin. Without this the twin can
    only ever learn from telemetry someone remembered to export by hand.

    Each reading keeps its `source`, and the source is what decides whether the
    twin it calibrates counts as field-calibrated. A simulated feed stays
    simulated all the way through.
    """
    global _pending_telemetry
    if not force and _pending_telemetry < TELEMETRY_FLUSH_EVERY:
        return
    by_asset = _telemetry_on_disk()
    for asset_id, st in STATE.items():
        if not st.history:
            continue
        known = {r.get("ts") for r in by_asset.get(asset_id, [])}
        # `sensor` is persisted alongside `source` because the instrument is
        # half the provenance. The API accepts it, `AssetState.observe` keeps
        # it in memory, and the verdict qualification depends on it — but it
        # used to be dropped on the way to disk, so the stored history could
        # not answer "which probe produced the readings behind this verdict"
        # after a restart, and the pipeline (which reads this file, not live
        # state) never saw it at all. A freeze claim rests on the instrument
        # being able to read below zero; that has to survive persistence.
        fresh = [{"ts": r["ts"], "temp_c": r["temp_c"],
                  "source": r.get("probe_origin") or "unknown",
                  "sensor": r.get("sensor") or "unknown"}
                 for r in st.history if r["ts"] not in known]
        if not fresh:
            continue
        merged = by_asset.get(asset_id, []) + fresh
        by_asset[asset_id] = merged[-TELEMETRY_MAX_PER_ASSET:]
    try:
        TELEMETRY_PATH.parent.mkdir(parents=True, exist_ok=True)
        TELEMETRY_PATH.write_text(json.dumps({
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "written_by": "coldproof_sa.backend",
            "by_asset": by_asset,
        }, indent=1), encoding="utf-8")
        _pending_telemetry = 0
    except Exception as exc:                                     # pragma: no cover
        logger.error("Could not write telemetry to %s (%s).", TELEMETRY_PATH, exc)


def registry() -> FacilityRegistry:
    global _registry
    if _registry is None:
        if FACILITIES_PATH.exists():
            _registry = FacilityRegistry.load(FACILITIES_PATH)
            logger.info("Loaded %d facilities from %s", len(_registry), FACILITIES_PATH)
        else:
            _registry = FacilityRegistry()
            logger.warning("No facility export at %s — using the %d-facility seed set. "
                           "Run `uv run coldproof-build --facilities` for the "
                           "national registry.",
                           FACILITIES_PATH, len(_registry))
    return _registry


def bundle():
    """Load the graph the PIPELINE produced. Never build one here.

    The catalog stores the bundle as a plain dict, which `GraphBundle.load`
    reads directly — the service and the pipeline share one artefact rather
    than two implementations of the same thing.
    """
    global _bundle, _snapped, _graph_meta
    if _bundle is not None or not GRAPH_PATH.exists():
        return _bundle

    from coldproof_sa.lib.road_network import GraphBundle, snap_facilities

    loaded = GraphBundle.load(GRAPH_PATH)
    if loaded.G_main is None or loaded.G_main.number_of_nodes() == 0:
        logger.warning("Graph at %s is empty (the pipeline ran without a road "
                       "extract). Staying in estimate mode.", GRAPH_PATH)
        return None

    _bundle = loaded
    _graph_meta = {**_bundle.meta, "available": True}

    # Prefer the snap the pipeline already computed; only recompute if absent.
    if SNAP_PATH.exists():
        try:
            saved = json.loads(SNAP_PATH.read_text(encoding="utf-8"))
            _snapped = {fid: {**rec, "node": tuple(rec["node"])}
                        for fid, rec in (saved.get("snapped") or {}).items()}
            logger.info("Loaded facility snap for %d facilities from %s.",
                        len(_snapped), SNAP_PATH)
        except Exception as exc:
            logger.warning("Could not read %s (%s) — recomputing the snap.",
                           SNAP_PATH, exc)
            _snapped = snap_facilities(_bundle, registry())
    else:
        _snapped = snap_facilities(_bundle, registry())

    logger.info("Loaded national graph: %d nodes / %d edges",
                _bundle.node_count, _bundle.edge_count)
    return _bundle


@app.on_event("startup")
def _startup() -> None:
    registry()
    bundle()
    if _bundle is None:
        logger.warning(
            "No usable road graph at %s. Routing will return FLAGGED straight-line "
            "estimates. This is a declared degraded mode and the API says so on "
            "every route. Build it with: uv run coldproof-build --roads --graph",
            GRAPH_PATH)
    _load_asset_register()
    twins()
    _load_device_map()


@app.on_event("shutdown")
def _shutdown() -> None:
    """Never lose readings that were recorded but not yet appended."""
    _flush_telemetry(force=True)


def _load_asset_register() -> None:
    """Load the appliances the pipeline resolved; fall back to the demo three.

    The register is configuration (`conf/base/parameters.yml: assets.register`),
    resolved against the facility registry by the storage_risk pipeline. Reading
    its output keeps one definition of the estate instead of two.
    """
    if STATE:
        return

    entries: list[dict] = []
    if ASSET_REGISTER_PATH.exists():
        try:
            entries = json.loads(ASSET_REGISTER_PATH.read_text(encoding="utf-8"))
            logger.info("Loaded %d appliances from %s.", len(entries),
                        ASSET_REGISTER_PATH)
        except Exception as exc:
            logger.warning("Could not read %s (%s).", ASSET_REGISTER_PATH, exc)

    if not entries:
        logger.info("No asset register at %s — seeding the three demo appliances. "
                    "Run `uv run kedro run --pipeline storage_risk` to generate it.",
                    ASSET_REGISTER_PATH)
        entries = [
            {"asset_id": "JOZ-ILR-01", "facility_id": "CLIN-KZN-01",
             "k_per_hour": 0.35, "latent_reserve_hours": 20.0, "doses": 600},
            {"asset_id": "JOZ-FRIDGE-02", "facility_id": "CLIN-KZN-01",
             "k_per_hour": 0.55, "latent_reserve_hours": 1.5, "doses": 400},
            {"asset_id": "JOZ-FRIDGE-03", "facility_id": "CLIN-KZN-01",
             "k_per_hour": 1.35, "latent_reserve_hours": 0.0, "doses": 250},
        ]

    for entry in entries:
        product = entry.get("product", "hexavalent_dtp_hepb_hib_ipv")
        if product not in EPI_PRODUCTS:
            logger.warning("Asset %s declares unknown product '%s' — skipped.",
                           entry.get("asset_id"), product)
            continue
        state = AssetState(
            asset_id=entry["asset_id"],
            facility_id=entry.get("facility_id", "UNASSIGNED"),
            kind=entry.get("kind", "fridge"),
            product_key=product,
            profile=FridgeThermalProfile(
                asset_id=entry["asset_id"],
                k_per_hour=float(entry.get("k_per_hour", 0.8)),
                setpoint_c=float(entry.get("setpoint_c", 5.0)),
                latent_reserve_hours=float(entry.get("latent_reserve_hours", 0.0)),
            ),
        )
        state.doses = int(entry.get("doses", 0))
        # The probe configuration EXPECTS. A node that reports a different model
        # overrides this and the mismatch is logged — someone changed the
        # hardware, which is worth knowing about.
        state.sensor_key = entry.get("sensor")
        STATE[state.asset_id] = state
    logger.info("Monitoring %d appliances.", len(STATE))


def _require(obj, label: str):
    """Fail loud. Never fabricate."""
    if obj is None:
        raise HTTPException(status_code=503,
                            detail=f"{label} not available — see the service logs.")
    return obj


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------
class TelemetryIn(BaseModel):
    asset_id: str
    temperature: float = Field(..., ge=-60.0, le=80.0)
    humidity: float | None = Field(None, ge=0.0, le=100.0)
    # Unix epoch seconds at which the reading was MEASURED, from the device's
    # own clock. Supply it whenever the device has one: it is what keeps a
    # replayed buffer on the time axis it was recorded on, rather than the one
    # it happened to arrive on.
    timestamp: float | None = None
    probe_origin: str = "unspecified"
    # The instrument model, e.g. "dht22", "tmp117", "sht4x". The backend's
    # capability registry uses it to decide what this reading can support: a
    # probe that cannot read below 0 degC may not certify "no freeze excursion".
    sensor: str | None = None
    sequence: int | None = None
    lat: float | None = None
    lon: float | None = None


class AssetIn(BaseModel):
    asset_id: str
    facility_id: str
    kind: str = "fridge"
    product: str = "hexavalent_dtp_hepb_hib_ipv"
    k_per_hour: float = Field(0.8, gt=0.0, le=10.0)
    latent_reserve_hours: float = Field(0.0, ge=0.0, le=48.0)
    setpoint_c: float = 5.0
    doses: int = 0


class FitIn(BaseModel):
    asset_id: str
    temps_c: list[float] = Field(..., min_length=4)
    interval_hours: float = Field(..., gt=0.0)
    ambient_c: float
    # Where this curve came from. It decides whether the resulting calibration
    # counts as evidence about a physical appliance, so it is not cosmetic and
    # it defaults to the honest answer rather than the flattering one.
    source: str = Field("field", pattern=r"^[a-z0-9_]+$")


class CalibrateIn(BaseModel):
    asset_id: str
    # Omit to calibrate from the readings the service has already recorded.
    ambient_c: float | None = None
    source: str | None = None


class InterruptionIn(BaseModel):
    asset_ids: list[str] | None = None
    expected_hours: float = Field(2.0, gt=0.0, le=72.0)
    source: str = "load_reduction"
    scheduled: bool = True
    ambient_c: float | None = None
    trials: int = Field(1500, ge=100, le=20000)
    door_openings_lambda: float = Field(0.5, ge=0.0, le=20.0)
    seed: int = 42


class TripIn(BaseModel):
    origin_id: str
    destination_id: str
    product: str = "hexavalent_dtp_hepb_hib_ipv"
    ambient_c: float | None = None
    idle_hours: float = Field(0.5, ge=0.0, le=24.0)
    active_cooling: bool = True
    doses: int = 0


class WindowsIn(BaseModel):
    origin_id: str
    destination_id: str
    product: str = "hexavalent_dtp_hepb_hib_ipv"
    windows: int = Field(8, ge=2, le=24)
    window_hours: float = Field(3.0, gt=0.0, le=12.0)
    idle_hours: float = Field(0.5, ge=0.0, le=24.0)


class AdvisoryIn(BaseModel):
    asset_id: str | None = None
    consignment_id: str | None = None
    force_deterministic: bool = False


class ConsignmentIn(BaseModel):
    consignment_id: str
    product: str = "hexavalent_dtp_hepb_hib_ipv"
    origin_id: str
    destination_id: str
    doses: int = Field(0, ge=0)
    handler_ref: str = "unknown"


# ---------------------------------------------------------------------------
# System
# ---------------------------------------------------------------------------
@app.get("/")
def root():
    return {"service": "ColdProof SA", "version": app.version,
            "status": "ok", "docs": "/docs"}


@app.get("/health")
def health():
    return {
        "status": "ok",
        "graph_loaded": bundle() is not None,
        "graph_meta": _graph_meta,
        "facilities": len(registry()),
        "facility_sources": registry().source_counts(),
        "assets_monitored": len(STATE),
        "ai": ai_advisor.ai_status(),
        "weather_provider": weather_engine.ACTIVE_PROVIDER,
        "national_bbox": SA_BBOX_DICT,
        "boundary": boundary_info(),
        "fleet": {"vehicles_tracked": len(TRACKS),
                  "devices_mapped": len(DEVICE_MAP)},
        "twins": {
            "count": len(twins()),
            "field_calibrated": sum(1 for t in twins() if t.is_field_calibrated),
            "registry_path": str(TWIN_REGISTRY_PATH),
            "telemetry_path": str(TELEMETRY_PATH),
        },
        "degraded": _degraded_modes(),
    }


def _degraded_modes() -> list[str]:
    """Everything this instance cannot currently do properly, stated plainly.

    A system that informs a discard decision should be loud about the ways it
    is running below full capability, not quietly produce numbers that look the
    same either way.
    """
    notes = []
    if bundle() is None:
        notes.append("No national road graph — routing returns flagged "
                     "straight-line estimates.")
    uncalibrated = [t.asset_id for t in twins() if not t.is_field_calibrated]
    if not len(twins()):
        notes.append("No digital twins — every appliance uses the configured "
                     "indicative constants. Run `kedro run --pipeline digital_twin`.")
    elif uncalibrated:
        notes.append(f"{len(uncalibrated)} of {len(twins())} twin(s) have no FIELD "
                     f"calibration: {', '.join(uncalibrated[:6])}"
                     f"{'…' if len(uncalibrated) > 6 else ''}. Their margins are "
                     "guides, not measurements.")
    return notes


@app.get("/v1/products")
def products():
    return {k: {"name": p.name, "target_min_c": p.target_min_c,
                "target_max_c": p.target_max_c,
                "freeze_sensitive": p.freeze_sensitive,
                "vvm_days_at_37c": p.vvm_days_at_37c,
                "q10_at_5c": round(p.q10_at(5.0), 3)}
            for k, p in EPI_PRODUCTS.items()}


# ---------------------------------------------------------------------------
# Facilities
# ---------------------------------------------------------------------------
@app.get("/v1/facilities")
def facilities(q: str | None = None, kind: str | None = None,
               province: str | None = None, limit: int = Query(200, ge=1, le=5000)):
    reg = registry()
    if province:
        pool = reg.by_province(province)
    elif q:
        pool = reg.search(q, limit=limit)
    else:
        pool = reg.facilities
    if kind:
        pool = [f for f in pool if f.kind == kind]
    out = []
    for f in pool[:limit]:
        prov, exact = province_of(f)
        d = f.as_dict()
        d["province"] = prov
        d["province_is_exact"] = exact
        out.append(d)
    return {"count": len(out), "total_registered": len(reg),
            "sources": reg.source_counts(), "facilities": out}


@app.get("/v1/facilities/geojson")
def facilities_geojson():
    return registry().to_geojson()


@app.get("/v1/facilities/nearest")
def facilities_nearest(facility_id: str, kind: str | None = None,
                       limit: int = Query(5, ge=1, le=25)):
    origin = registry().get(facility_id)
    if origin is None:
        raise HTTPException(404, f"Unknown facility '{facility_id}'")
    return {"origin": origin.as_dict(),
            "candidates": nearest_reachable_facilities(
                bundle(), registry(), origin, _snapped, kind=kind, limit=limit)}


@app.get("/v1/geo/validate")
def geo_validate(lon: float, lat: float):
    """Replaces the NC_BBOX check with a national one that explains itself."""
    return classify_point(lon, lat)


# ---------------------------------------------------------------------------
# Assets and telemetry
# ---------------------------------------------------------------------------
@app.get("/v1/assets")
def assets():
    with _lock:
        rows = []
        for st in STATE.values():
            snap = st.snapshot()
            # What the appliance itself has demonstrated, alongside what
            # configuration merely asserts about it.
            snap["calibration"] = _twin_provenance(st.asset_id)
            snap["k_per_hour_in_use"] = round(_profile_for(st).k_per_hour, 5)
            rows.append(snap)
        return {"count": len(rows), "assets": rows}


@app.post("/v1/assets")
def upsert_asset(body: AssetIn):
    if body.product not in EPI_PRODUCTS:
        raise HTTPException(400, f"Unknown product '{body.product}'")
    with _lock:
        st = AssetState(
            body.asset_id, body.facility_id, body.kind, body.product,
            FridgeThermalProfile(asset_id=body.asset_id, k_per_hour=body.k_per_hour,
                                 setpoint_c=body.setpoint_c,
                                 latent_reserve_hours=body.latent_reserve_hours))
        st.doses = body.doses
        STATE[body.asset_id] = st
    return st.snapshot()


@app.get("/v1/assets/{asset_id}")
def asset(asset_id: str):
    st = STATE.get(asset_id)
    if st is None:
        raise HTTPException(404, f"Unknown asset '{asset_id}'")
    return st.snapshot()


@app.get("/v1/assets/{asset_id}/history")
def asset_history(asset_id: str, limit: int = Query(500, ge=1, le=5000)):
    st = STATE.get(asset_id)
    if st is None:
        raise HTTPException(404, f"Unknown asset '{asset_id}'")
    return {"asset_id": asset_id, "readings": st.history[-limit:]}


@app.post("/v1/telemetry/incoming")
def telemetry_incoming(body: TelemetryIn):
    """Ingest one probe reading. The MQTT bridge posts here.

    Ground-truth override: this reading *is* the temperature for
    SENSOR_STALE_SECONDS. The thermal model does not argue with a live sensor.
    """
    with _lock:
        st = STATE.get(body.asset_id)
        if st is None:
            st = AssetState(body.asset_id, facility_id="UNASSIGNED")
            STATE[body.asset_id] = st
            logger.info("Auto-registered asset %s on first reading.", body.asset_id)

        now = time.time()
        # Prefer the interval between MEASUREMENTS. Falling back to arrival
        # times is right for a live feed and wrong for a replayed buffer, so the
        # device's own clock wins whenever it offers one.
        if body.timestamp is not None and st.last_measured_epoch is not None:
            elapsed_h = (body.timestamp - st.last_measured_epoch) / 3600.0
        elif st.last_reading_ts:
            elapsed_h = (now - st.last_reading_ts) / 3600.0
        else:
            elapsed_h = 0.0
        # Out-of-order delivery books no exposure rather than negative exposure.
        # Cap the interval so a long gap does not book hours of exposure at a
        # temperature nobody observed.
        elapsed_h = min(max(elapsed_h, 0.0), 1.0)
        st.observe(body.temperature, elapsed_h, body.probe_origin, body.humidity,
                   measured_epoch=body.timestamp, sensor_key=body.sensor)

        # A position may ride along with a probe reading (the Traccar path sends
        # both). It is stored as a POSITION, not folded into the temperature
        # record — they are different observations with different provenance.
        if body.lat is not None and body.lon is not None:
            _record_position(Position(
                asset_id=body.asset_id, lon=body.lon, lat=body.lat,
                measured_epoch=body.timestamp, source=body.probe_origin))

        # Score the twin's prediction against what actually arrived. This is the
        # third property of a twin: it is confronted with reality, and a twin
        # whose residuals drift is telling you the model is wrong about this
        # appliance rather than quietly being wrong.
        twin = twins().get(body.asset_id)
        if twin is not None and elapsed_h > 0 and st.history[-2:]:
            previous = st.history[-2]["temp_c"] if len(st.history) > 1 else None
            if previous is not None:
                ambient = _ambient_cached(st.facility_id)
                if ambient > previous + 0.5:
                    twin.score_prediction(
                        twin.predict_temperature(previous, ambient, elapsed_h),
                        body.temperature)

        global _pending_telemetry
        _pending_telemetry += 1
        _flush_telemetry()

    snap = st.snapshot()
    assessment = snap["sensor_assessment"]
    warning = None
    if assessment["freeze_detection"] == "blind":
        warning = f"{assessment['sensor']['name']} cannot measure below 0 degC"
    elif not assessment["sensor"]["meets_pqs_accuracy"] and \
            assessment["freeze_detection"] != "simulated":
        warning = (f"{assessment['sensor']['name']} accuracy "
                   f"±{assessment['sensor']['accuracy_c']} degC misses WHO PQS")
    return {"accepted": True, "asset_id": body.asset_id,
            "temp_c": body.temperature,
            "data_feed_source": snap["data_feed_source"],
            "disposition": snap["disposition"],
            "in_spec": snap["in_spec"],
            "sensor": assessment["sensor"]["name"],
            "freeze_detection": assessment["freeze_detection"],
            "sensor_warning": warning,
            "recorded_for_calibration": True}


@app.post("/v1/assets/fit")
def fit_decay_constant(body: FitIn):
    """Fold one warming curve into this appliance's twin.

    This endpoint used to REPLACE the appliance's decay constant with whatever
    the latest curve said. It no longer does, and the difference matters: a
    single curve is one noisy observation of a quantity that also drifts, so it
    is folded in as evidence (a Kalman update on log k) rather than treated as
    the truth. The twin persists, so the next curve builds on this one instead
    of discarding it.
    """
    st = STATE.get(body.asset_id)
    if st is None:
        raise HTTPException(404, f"Unknown asset '{body.asset_id}'")

    with _lock:
        registry_ = twins()
        twin = registry_.get(body.asset_id)
        if twin is None:
            twin = registry_.upsert_from_asset_record({
                "asset_id": st.asset_id, "facility_id": st.facility_id,
                "kind": st.kind, "product": st.product_key,
                "k_per_hour": st.profile.k_per_hour,
                "setpoint_c": st.profile.setpoint_c,
                "latent_reserve_hours": st.profile.latent_reserve_hours,
                "doses": st.doses})
        previous = twin.k.value
        event = twin.calibrate_from_episode(
            body.temps_c, body.interval_hours, body.ambient_c, source=body.source)
        _persist_twins()

    if not event.accepted:
        raise HTTPException(422, {
            "accepted": False, "asset_id": body.asset_id, "reason": event.reason,
            "k_measured": event.k_measured, "r_squared": event.r_squared,
            "note": ("The curve was rejected, so nothing was changed. A rejected "
                     "episode is recorded in the twin's history with its reason.")})

    lo, hi = twin.k.interval()
    drift = twin.drift_report()
    return {
        "accepted": True,
        "asset_id": body.asset_id,
        "previous_k_per_hour": round(previous, 5),
        "measured_k_per_hour": event.k_measured,
        "k_per_hour": round(twin.k.value, 5),
        "k_ci95": [round(lo, 4), round(hi, 4)],
        "k_uncertainty_pct": round(twin.k.relative_sd * 100, 1),
        "r_squared": event.r_squared,
        "samples": event.samples,
        "observations": twin.k.observations,
        "calibration_status": twin.calibration_status,
        "field_calibrated": twin.is_field_calibrated,
        "confidence_note": twin.confidence_note(),
        "drift": drift,
        "interpretation": drift.get("detail", "Not enough history to judge drift yet."),
    }


# ---------------------------------------------------------------------------
# Digital twins
# ---------------------------------------------------------------------------
@app.get("/v1/twins")
def list_twins():
    """Every appliance twin, with what it knows and how well it knows it."""
    registry_ = twins()
    summaries = registry_.summary()
    return {
        "registry_path": str(TWIN_REGISTRY_PATH),
        "count": len(summaries),
        "field_calibrated": sum(1 for s in summaries if s["is_field_calibrated"]),
        "degrading": [s["asset_id"] for s in summaries
                      if s["drift"]["status"] == "degrading"],
        "twins": summaries,
    }


@app.get("/v1/twins/{asset_id}")
def get_twin(asset_id: str):
    twin = twins().get(asset_id)
    if twin is None:
        raise HTTPException(404, f"No twin for '{asset_id}'. It is created on the "
                                 f"first pipeline run or first calibration.")
    return {**twin.summary(),
            "calibration_history": [e.as_dict() for e in twin.calibration_history]}


@app.get("/v1/twins/{asset_id}/forecast")
def twin_forecast(asset_id: str,
                  hours: float = Query(6.0, gt=0, le=72),
                  ambient_c: float | None = None,
                  start_c: float | None = None,
                  threshold_c: float = Query(8.0)):
    """What this appliance will do if the power goes now — with the band.

    The band is the point. An uncalibrated twin returns a wide one and says so,
    which is the difference between a number an operator can act on and one
    they merely believe.
    """
    twin = twins().get(asset_id)
    if twin is None:
        raise HTTPException(404, f"No twin for '{asset_id}'.")
    st = STATE.get(asset_id)
    if start_c is None:
        start_c = st.last_temp_c if (st and st.sensor_is_fresh) else twin.setpoint_c
    if ambient_c is None:
        ambient_c = _ambient_cached(st.facility_id if st else twin.facility_id)

    band = twin.predict_with_uncertainty(start_c, ambient_c, hours)
    return {
        "asset_id": asset_id,
        "start_c": round(float(start_c), 2),
        "ambient_c": round(float(ambient_c), 2),
        "hours": hours,
        "start_temp_source": ("live probe" if (st and st.sensor_is_fresh)
                              else "setpoint (no fresh probe reading)"),
        **band,
        "minutes_to_threshold_conservative": twin.minutes_to_threshold(
            start_c, ambient_c, threshold_c, conservative=True),
        "minutes_to_threshold_expected": twin.minutes_to_threshold(
            start_c, ambient_c, threshold_c, conservative=False),
        "threshold_c": threshold_c,
        "confidence_note": twin.confidence_note(),
        "margin_note": ("The conservative margin uses the fast end of the "
                        "uncertainty interval. Being told you have less time than "
                        "you do costs a cooler box; being told you have more costs "
                        "a batch of vaccine."),
    }


@app.post("/v1/twins/calibrate")
def calibrate_twin(body: CalibrateIn):
    """Scan the readings this service has recorded and calibrate on every
    warming episode in them.

    No holdover test, no technician, no scheduled downtime: every power cut and
    every long door-open already in the stream is a free measurement of this
    appliance's decay constant.
    """
    st = STATE.get(body.asset_id)
    if st is None:
        raise HTTPException(404, f"Unknown asset '{body.asset_id}'")
    if len(st.history) < 6:
        raise HTTPException(400, f"Only {len(st.history)} reading(s) recorded for "
                                 f"'{body.asset_id}' — not enough to find an episode.")

    ambient = body.ambient_c
    if ambient is None:
        ambient = _ambient_cached(st.facility_id)

    with _lock:
        registry_ = twins()
        if registry_.get(body.asset_id) is None:
            registry_.upsert_from_asset_record({
                "asset_id": st.asset_id, "facility_id": st.facility_id,
                "kind": st.kind, "product": st.product_key,
                "k_per_hour": st.profile.k_per_hour,
                "setpoint_c": st.profile.setpoint_c,
                "latent_reserve_hours": st.profile.latent_reserve_hours,
                "doses": st.doses})
        # The source of the DATA decides the standing of the calibration, so it
        # is taken from the probe that produced the readings, not asserted by
        # the caller — unless the caller is explicitly downgrading it.
        source = body.source or (st.probe_origin or "unknown")
        outcomes = registry_.ingest(body.asset_id, st.history, ambient, source=source)
        _persist_twins()
        twin = registry_.get(body.asset_id)

    accepted = [o for o in outcomes if o["event"]["accepted"]]
    return {
        "asset_id": body.asset_id,
        "readings_scanned": len(st.history),
        "ambient_c": round(float(ambient), 2),
        "source": source,
        "counts_as_field_evidence": source in FIELD_SOURCES,
        "episodes_found": len(outcomes),
        "episodes_accepted": len(accepted),
        "k_per_hour": round(twin.k.value, 5),
        "k_uncertainty_pct": round(twin.k.relative_sd * 100, 1),
        "calibration_status": twin.calibration_status,
        "field_calibrated": twin.is_field_calibrated,
        "drift": twin.drift_report(),
        "episodes": outcomes,
    }


@app.get("/v1/twins/{asset_id}/episodes")
def twin_episodes(asset_id: str, ambient_c: float | None = None):
    """Preview the calibration opportunities in the recorded stream, without
    folding any of them in. Useful when deciding whether a feed is worth
    trusting before it is allowed to move a parameter."""
    st = STATE.get(asset_id)
    if st is None:
        raise HTTPException(404, f"Unknown asset '{asset_id}'")
    ambient = ambient_c if ambient_c is not None else _ambient_cached(st.facility_id)
    episodes = detect_warming_episodes(st.history, ambient)
    return {"asset_id": asset_id, "readings": len(st.history),
            "ambient_c": round(float(ambient), 2),
            "episodes": [{k: v for k, v in e.items() if k != "temps_c"}
                         for e in episodes]}


# ---------------------------------------------------------------------------
# Storage risk — the new core
# ---------------------------------------------------------------------------
@app.post("/v1/storage/simulate")
def storage_simulate(body: InterruptionIn):
    """Will these appliances breach during an interruption, and in how long?"""
    ids = body.asset_ids or list(STATE.keys())
    if not ids:
        raise HTTPException(400, "No assets registered.")

    window = InterruptionWindow(
        start_iso=datetime.now(timezone.utc).isoformat(),
        expected_hours=body.expected_hours, source=body.source,
        duration_std_hours=0.2 if body.scheduled else max(0.5, body.expected_hours * 0.3),
        scheduled=body.scheduled)

    results = []
    for asset_id in ids:
        st = STATE.get(asset_id)
        if st is None:
            continue
        ambient = body.ambient_c
        if ambient is None:
            ambient = _ambient_for_facility(st.facility_id)
        result = simulate_storage_interruption(
            fridge=_profile_for(st), window=window, product=EPI_PRODUCTS[st.product_key],
            ambient_mean_c=ambient, door_openings_lambda=body.door_openings_lambda,
            trials=body.trials, seed=body.seed,
            start_temp_mean_c=st.last_temp_c if st.sensor_is_fresh else None)
        # Every risk number travels with what it was founded on. A margin
        # computed from a guess must never be mistaken for one computed from a
        # measurement of this appliance.
        result["calibration"] = _twin_provenance(asset_id)
        result["facility_id"] = st.facility_id
        result["doses"] = st.doses
        results.append(result)

    if not results:
        raise HTTPException(404, "None of the requested assets are registered.")
    return {"window": {"expected_hours": body.expected_hours, "source": body.source,
                       "scheduled": body.scheduled},
            "results": results, "triage": triage_assets(results)}


@app.get("/v1/storage/triage")
def storage_triage(expected_hours: float = Query(2.0, gt=0, le=72),
                   source: str = "load_reduction"):
    """The one-call view a district pharmacist needs during an interruption."""
    return storage_simulate(InterruptionIn(expected_hours=expected_hours, source=source))


def _ambient_for_facility(facility_id: str) -> float:
    f = registry().get(facility_id)
    if f is None:
        return 25.0
    try:
        return float(weather_engine.get_current_weather(f.lat, f.lon)["temp_c"])
    except Exception:
        return 25.0


_AMBIENT_CACHE: dict[str, tuple[float, float]] = {}
_AMBIENT_TTL_S = 900.0


def _ambient_cached(facility_id: str) -> float:
    """Ambient for the hot path. Outdoor temperature does not move in seconds,
    and a probe stream would otherwise hit the weather API on every message.
    """
    hit = _AMBIENT_CACHE.get(facility_id)
    now = time.time()
    if hit and now - hit[1] < _AMBIENT_TTL_S:
        return hit[0]
    value = _ambient_for_facility(facility_id)
    _AMBIENT_CACHE[facility_id] = (value, now)
    return value


# ---------------------------------------------------------------------------
# Trip / routing
# ---------------------------------------------------------------------------
@app.post("/v1/trip/evaluate")
def trip_evaluate(body: TripIn):
    reg = registry()
    origin, dest = reg.get(body.origin_id), reg.get(body.destination_id)
    if origin is None or dest is None:
        raise HTTPException(404, "Unknown origin or destination facility id.")
    if body.product not in EPI_PRODUCTS:
        raise HTTPException(400, f"Unknown product '{body.product}'")

    leg = route_between(bundle(), origin, dest, _snapped, "spoilage")
    ambient = body.ambient_c
    if ambient is None:
        ambient = (_ambient_for_facility(body.origin_id)
                   + _ambient_for_facility(body.destination_id)) / 2.0

    result = evaluate_route(leg, EPI_PRODUCTS[body.product], ambient_c=ambient,
                            idle_hours=body.idle_hours,
                            active_cooling=body.active_cooling,
                            trace_points=90)
    result["doses"] = body.doses
    result["geometry"] = _leg_geometry(leg, origin, dest)
    result["origin"] = {"facility_id": origin.facility_id, "name": origin.name,
                        "lon": origin.lon, "lat": origin.lat}
    result["destination"] = {"facility_id": dest.facility_id, "name": dest.name,
                             "lon": dest.lon, "lat": dest.lat}
    return result


# Enough shape to read as a road on a national map, small enough to ship to a
# browser. A cross-country leg can be tens of thousands of graph nodes.
MAX_GEOMETRY_POINTS = 1200


def _leg_geometry(leg, origin, dest) -> dict:
    """The route as drawable coordinates.

    Returns the ROAD polyline when there is a graph path, and the honest
    two-point straight line when there is not — flagged as such, because a
    straight line drawn in the same colour as a road route is exactly the kind
    of picture that makes an estimate look like a measurement.
    """
    b = bundle()
    coords: list[list[float]] = []
    if b is not None and getattr(leg, "path_nodes", None):
        lookup = getattr(b, "cluster_coord", {}) or {}
        for node in leg.path_nodes:
            point = lookup.get(node)
            if point is None:
                attrs = b.G_main.nodes.get(node, {})
                if "lon" in attrs and "lat" in attrs:
                    point = (attrs["lon"], attrs["lat"])
            if point is not None:
                coords.append([round(float(point[0]), 5), round(float(point[1]), 5)])

    if len(coords) >= 2:
        # The facility itself is usually a few hundred metres off the road
        # network, so the drawn line starts and ends at the building.
        coords = ([[origin.lon, origin.lat]] + _thin(coords, MAX_GEOMETRY_POINTS)
                  + [[dest.lon, dest.lat]])
        return {"type": "road", "estimated": False, "coordinates": coords,
                "source_nodes": len(leg.path_nodes)}

    return {"type": "straight_line", "estimated": True,
            "coordinates": [[origin.lon, origin.lat], [dest.lon, dest.lat]],
            "source_nodes": 0,
            "note": "No road path — this line is a flagged straight-line estimate, "
                    "not a route anyone can drive."}


def _thin(coords: list[list[float]], limit: int) -> list[list[float]]:
    """Even stride, keeping both ends. Not Douglas-Peucker: the aim is a bounded
    payload, and dropping every n-th vertex of a national route is invisible at
    map scale."""
    if len(coords) <= limit:
        return coords
    stride = len(coords) / float(limit - 1)
    thinned = [coords[int(i * stride)] for i in range(limit - 1)]
    thinned.append(coords[-1])
    return thinned


@app.get("/v1/trip/compare-weightings")
def trip_compare(origin_id: str, destination_id: str):
    """Spoilage-optimal vs time-optimal path, reported honestly.

    The original project's validation measured a 0.4% gain against a 5% target.
    This endpoint exists so that claim keeps being checked rather than repeated.
    """
    reg = registry()
    o, d = reg.get(origin_id), reg.get(destination_id)
    if o is None or d is None:
        raise HTTPException(404, "Unknown facility id.")
    return compare_weightings(bundle(), o, d, _snapped)


@app.post("/v1/trip/departure-windows")
def trip_windows(body: WindowsIn):
    """Rank departure slots. The transport decision that actually pays."""
    reg = registry()
    o, d = reg.get(body.origin_id), reg.get(body.destination_id)
    if o is None or d is None:
        raise HTTPException(404, "Unknown facility id.")
    leg = route_between(bundle(), o, d, _snapped, "spoilage")

    forecast = _forecast_lookup(o.lat, o.lon)
    rows = compare_departure_windows(
        leg, EPI_PRODUCTS[body.product], forecast,
        windows=body.windows, window_hours=body.window_hours,
        idle_hours=body.idle_hours)
    return {"leg": leg.as_dict(), "windows": rows,
            "geometry": _leg_geometry(leg, o, d),
            "origin": {"facility_id": o.facility_id, "name": o.name,
                       "lon": o.lon, "lat": o.lat},
            "destination": {"facility_id": d.facility_id, "name": d.name,
                            "lon": d.lon, "lat": d.lat},
            "recommended": next((r for r in rows if r["recommended"]), None)}


def _forecast_lookup(lat: float, lon: float):
    """Ambient-by-hour closure.

    Uses the live current reading as the daily mean and imposes a diurnal curve
    on it. A real forecast feed (OpenWeatherMap's 5-day/3-hour tier, as the
    original used) replaces this; the shape of the call is identical so the
    swap is one function.
    """
    import math

    try:
        base = float(weather_engine.get_current_weather(lat, lon)["temp_c"])
    except Exception:
        base = 25.0
    amplitude = 8.0

    def ambient(dt: datetime) -> float:
        h = dt.hour + dt.minute / 60.0
        return base + amplitude * math.cos((h - 15.0) / 24.0 * 2 * math.pi)

    return ambient


# ---------------------------------------------------------------------------
# Telematics — live vehicle positions (Traccar)
# ---------------------------------------------------------------------------
# One track per vehicle. Positions are observations with provenance, exactly
# like temperature readings: a simulated position can never be reported as a
# GPS fix.
TRACKS: dict[str, PositionTrack] = {}

# Traccar Client identifies a phone by a device id the user types into the app.
# Mapping it to an asset is CONFIGURATION, never a guess — an unmapped device is
# tracked under its own id and reported as unmapped rather than being attached
# to whichever vehicle seems likely.
DEVICE_MAP: dict[str, str] = {}


def _load_device_map() -> None:
    """`telematics.devices` from parameters.yml, or the environment."""
    global DEVICE_MAP
    raw = os.environ.get("COLDPROOF_DEVICE_MAP", "").strip()
    if raw:
        try:
            DEVICE_MAP = {str(k): str(v) for k, v in json.loads(raw).items()}
            logger.info("Device map from the environment: %d device(s).", len(DEVICE_MAP))
            return
        except Exception as exc:
            logger.warning("COLDPROOF_DEVICE_MAP is not valid JSON (%s) — ignored.", exc)

    params = Path("conf/base/parameters.yml")
    if not params.exists():
        return
    try:
        import yaml

        block = (yaml.safe_load(params.read_text(encoding="utf-8")) or {}).get("telematics", {})
        DEVICE_MAP = {str(k): str(v) for k, v in (block.get("devices") or {}).items()}
        if DEVICE_MAP:
            logger.info("Device map from parameters.yml: %s", ", ".join(
                f"{k}->{v}" for k, v in DEVICE_MAP.items()))
    except Exception as exc:
        logger.warning("Could not read telematics.devices (%s).", exc)


def _asset_for_device(device_id: str | None) -> tuple[str, bool]:
    """(asset_id, mapped). An unknown device keeps its own id and says so."""
    if not device_id:
        return "UNKNOWN-DEVICE", False
    if device_id in DEVICE_MAP:
        return DEVICE_MAP[device_id], True
    if device_id in STATE:
        return device_id, True
    return device_id, False


def _record_position(position: Position) -> PositionTrack:
    track = TRACKS.setdefault(position.asset_id, PositionTrack(position.asset_id))
    track.add(position)
    return track


async def _osmand_fields_from_request(request: Request) -> dict:
    """Collect the OsmAnd fields from wherever the client actually put them.

    This endpoint used to declare `lat`, `lon`, … as plain function arguments,
    which makes FastAPI bind them from the QUERY STRING only. Traccar Client
    POSTs the OsmAnd fields as a **form-encoded body**, so every field arrived
    as None, `lat`/`lon` were missing, and the endpoint answered 422 on every
    ping — while a hand-built GET with the same fields in the query string
    returned 200. The docstring already promised it "accepts both without the
    phone being reconfigured"; this makes that true.

    Query string wins over the body, so an explicit URL parameter can still
    override a client that hard-codes something in its payload.
    """
    raw: dict = dict(request.query_params)
    if request.method == "GET":
        return raw

    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    try:
        if content_type in ("application/x-www-form-urlencoded", "multipart/form-data"):
            for key, value in (await request.form()).items():
                raw.setdefault(key, value)
        elif content_type == "application/json":
            body = await request.json()
            if isinstance(body, dict):
                for key, value in body.items():
                    raw.setdefault(key, value)
        else:
            # No or unknown content type: sniff it. Some OsmAnd clients send a
            # urlencoded body with no header at all.
            text = (await request.body()).decode("utf-8", "replace").strip()
            if text.startswith("{"):
                body = json.loads(text)
                if isinstance(body, dict):
                    for key, value in body.items():
                        raw.setdefault(key, value)
            elif "=" in text:
                for key, value in parse_qsl(text):
                    raw.setdefault(key, value)
    except Exception as exc:
        logger.warning("Could not parse the telematics request body (%s); "
                       "falling back to query parameters only.", exc)
    return raw


@app.api_route("/v1/telematics/incoming", methods=["GET", "POST"])
async def telematics_incoming(request: Request):
    """OsmAnd-protocol endpoint — point Traccar Client straight at this.

    In Traccar Client (Android/iOS) set:

        Server URL:  http://<this-host>:8000/v1/telematics/incoming
        Identifier:  the asset id, or a device id mapped in
                     `parameters.yml: telematics.devices`

    `id`, `lat`, `lon`, `timestamp`, `speed`, `bearing`, `altitude`,
    `accuracy`, `batt` are accepted on GET or POST, and on POST whether the
    client puts them in the query string, a form body or a JSON body. No phone
    reconfiguration, and no guessing which dialect a client speaks.

    Two things this does that the predecessor did not:

    * **Speed is converted from knots.** The OsmAnd protocol reports speed in
      knots. Treating that as km/h overstates every speed by 85%, and every ETA
      computed from it is then wrong in the direction that makes a late
      consignment look on time.
    * **Position and temperature stay separate observations.** A phone can
      carry a cargo probe reading alongside its fix; each is stored with its own
      provenance rather than merged into one record where a GPS timestamp ends
      up vouching for a temperature.
    """
    raw = await _osmand_fields_from_request(request)
    # Provenance of the TEMPERATURE, if one rides along. It defaults to
    # "unspecified" rather than "traccar" on purpose: Traccar is a transport,
    # not an instrument, and it says nothing about what measured the cargo. A
    # node that knows it is a real probe should say `probe_origin=hardware`.
    probe_origin = str(raw.get("probe_origin") or "unspecified")
    sensor = raw.get("sensor") or None
    # Keep the ingest work in a worker thread, as it was when this was a sync
    # endpoint: it writes the telemetry file, and that must not sit on the
    # event loop.
    return await run_in_threadpool(_ingest_osmand, raw, probe_origin, sensor)


def _ingest_osmand(raw: dict, probe_origin: str, sensor: str | None) -> dict:
    fields = parse_osmand(raw)

    has_fix = fields["lat"] is not None and fields["lon"] is not None
    if not has_fix and fields["temperature_c"] is None:
        # Name what arrived. A bare "must carry lat+lon" sent this project
        # looking at the phone, the URL and the firewall in turn while the real
        # answer was that the fields were in a body nobody read.
        raise HTTPException(
            422,
            "A ping must carry either lat+lon or a temperature. Fields received: "
            f"{sorted(raw) or '(none)'}. If that list is empty the client sent "
            "the OsmAnd fields somewhere this endpoint did not look — it reads "
            "the query string, a form body and a JSON body.")

    asset_id, mapped = _asset_for_device(fields["device_id"])
    result: dict = {"status": "received", "asset_id": asset_id,
                    "device_mapped": mapped}
    if not mapped and fields["device_id"]:
        result["note"] = (
            f"Device '{fields['device_id']}' is not in telematics.devices and is "
            f"not a registered asset, so its fixes are tracked under its own id "
            f"and attached to no vehicle. Map it in parameters.yml.")

    with _lock:
        if has_fix:
            track = _record_position(Position(
                asset_id=asset_id, lon=fields["lon"], lat=fields["lat"],
                speed_kmh=fields["speed_kmh"], bearing_deg=fields["bearing_deg"],
                measured_epoch=fields["measured_epoch"], source="traccar",
                device_id=fields["device_id"], accuracy_m=fields["accuracy_m"],
                battery_pct=fields["battery_pct"]))
            result["position"] = track.latest.as_dict()
            result["fix_count"] = len(track.fixes)
            # Outside South Africa is not automatically an error (a border post,
            # a bad fix), but it is worth saying rather than plotting silently.
            verdict = classify_point(fields["lon"], fields["lat"])
            if not verdict["inside"]:
                result["geo_warning"] = verdict["detail"]

        if fields["temperature_c"] is not None:
            st = STATE.get(asset_id)
            if st is None:
                st = AssetState(asset_id, facility_id="IN-TRANSIT", kind="cargo_box")
                STATE[asset_id] = st
                logger.info("Auto-registered in-transit asset %s from a "
                            "telematics ping.", asset_id)
            now = time.time()
            measured = fields["measured_epoch"]
            if measured is not None and st.last_measured_epoch is not None:
                elapsed_h = (measured - st.last_measured_epoch) / 3600.0
            elif st.last_reading_ts:
                elapsed_h = (now - st.last_reading_ts) / 3600.0
            else:
                elapsed_h = 0.0
            st.observe(fields["temperature_c"], min(max(elapsed_h, 0.0), 1.0),
                       probe_origin, fields["humidity_pct"],
                       measured_epoch=measured, sensor_key=sensor)
            global _pending_telemetry
            _pending_telemetry += 1
            _flush_telemetry()
            snap = st.snapshot()
            result["cargo"] = {
                "temp_c": fields["temperature_c"],
                "disposition": snap["disposition"],
                "in_spec": snap["in_spec"],
                "data_feed_source": snap["data_feed_source"],
                "freeze_detection": snap["freeze_detection"],
            }
    return result


class PositionIn(BaseModel):
    asset_id: str
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    speed_kmh: float | None = None
    bearing_deg: float | None = None
    timestamp: float | None = None
    source: str = "traccar"
    device_id: str | None = None
    accuracy_m: float | None = None
    battery_pct: float | None = None


@app.post("/v1/fleet/position")
def post_position(body: PositionIn):
    """JSON position ingest — what `app/traccar_client.py` posts when it polls a
    Traccar server, and the programmatic equivalent of the OsmAnd endpoint."""
    with _lock:
        track = _record_position(Position(
            asset_id=body.asset_id, lon=body.lon, lat=body.lat,
            speed_kmh=body.speed_kmh, bearing_deg=body.bearing_deg,
            measured_epoch=body.timestamp, source=body.source,
            device_id=body.device_id, accuracy_m=body.accuracy_m,
            battery_pct=body.battery_pct))
    return {"status": "received", "asset_id": body.asset_id,
            "fix_count": len(track.fixes), "position": track.latest.as_dict()}


#: Plural/collection names people type after /v1/fleet/ when they mean the
#: collection endpoint or the ingest endpoint. Matching one is a routing
#: mistake, not a missing vehicle, and saying so saves a wrong diagnosis.
_COLLECTION_LOOKALIKES = frozenset({
    "positions", "position", "vehicles", "vehicle", "tracks", "track",
    "all", "list", "incoming", "telematics",
})


@app.get("/v1/fleet")
def fleet():
    """Every vehicle the system has heard from."""
    rows = []
    for asset_id, track in TRACKS.items():
        latest = track.latest
        st = STATE.get(asset_id)
        rows.append({
            "asset_id": asset_id,
            "fix_count": len(track.fixes),
            "distance_travelled_km": round(track.distance_travelled_km(), 2),
            "observed_speed_kmh": track.observed_speed_kmh(),
            "position": latest.as_dict() if latest else None,
            "cargo_temp_c": st.last_temp_c if st else None,
            "cargo_fresh": st.sensor_is_fresh if st else False,
        })
    rows.sort(key=lambda r: r["asset_id"])
    return {"count": len(rows), "vehicles": rows,
            "devices_mapped": DEVICE_MAP,
            "note": ("Empty until a Traccar Client posts to "
                     "/v1/telematics/incoming or the poller runs."
                     if not rows else None)}


@app.get("/v1/fleet/{asset_id}")
def fleet_vehicle(asset_id: str, limit: int = Query(500, ge=1, le=2000)):
    track = TRACKS.get(asset_id)
    if track is None:
        # This path swallows anything after /v1/fleet/, so a mistyped
        # collection URL like /v1/fleet/positions arrives here as an asset id
        # and used to answer "No position fix has been received for
        # 'positions'" — which reads as "the vehicle exists and has no fix",
        # sending you to debug telemetry that was never the problem. It cost
        # real debugging time twice. Say which of the two it is.
        detail = f"No position fix has been received for '{asset_id}'."
        if asset_id in _COLLECTION_LOOKALIKES:
            detail = (f"There is no '/v1/fleet/{asset_id}' endpoint — this path "
                      f"takes a single asset id. For every vehicle the system "
                      f"has heard from, use GET /v1/fleet. To INGEST a position "
                      f"from Traccar Client, point the phone at "
                      f"/v1/telematics/incoming.")
        elif asset_id not in STATE:
            detail = (f"'{asset_id}' is not a known asset and has sent no "
                      f"position. Known assets: "
                      f"{', '.join(sorted(STATE)) or '(none registered)'}. "
                      f"Vehicles with fixes: "
                      f"{', '.join(sorted(TRACKS)) or '(none yet)'}.")
        raise HTTPException(404, detail)
    return track.as_dict(limit=limit)


class ProgressIn(BaseModel):
    asset_id: str
    origin_id: str
    destination_id: str
    product: str = "hexavalent_dtp_hepb_hib_ipv"
    idle_hours: float = Field(0.5, ge=0.0, le=12.0)
    active_cooling: bool = True
    ambient_c: float | None = None


@app.post("/v1/fleet/progress")
def fleet_progress(body: ProgressIn):
    """Where this vehicle is against its plan — the dispatcher's question.

    Returns progress along the planned route, deviation from it, an ETA from
    OBSERVED speed rather than the planned one, and the gap between the cargo
    temperature the plan predicted for this point and what the probe actually
    reports. That gap is available hours before arrival, which is the whole
    point of watching a trip rather than auditing it afterwards.
    """
    track = TRACKS.get(body.asset_id)
    if track is None:
        raise HTTPException(404, f"No position fix has been received for "
                                 f"'{body.asset_id}'.")

    plan = trip_evaluate(TripIn(
        origin_id=body.origin_id, destination_id=body.destination_id,
        product=body.product, idle_hours=body.idle_hours,
        active_cooling=body.active_cooling, ambient_c=body.ambient_c))

    st = STATE.get(body.asset_id)
    observed = st.last_temp_c if (st and st.sensor_is_fresh) else None
    report = progress_report(
        track, plan["geometry"]["coordinates"], trace=plan.get("trace"),
        planned_hours=plan["leg"]["drive_hours"], observed_temp_c=observed)

    report["plan"] = {
        "origin": plan["origin"], "destination": plan["destination"],
        "distance_km": plan["leg"]["distance_km"],
        "drive_hours": plan["leg"]["drive_hours"],
        "estimated_leg": plan["leg"]["estimated"],
        "arrival_temp_c": plan["arrival_temp_c"],
        "peak_temp_c": plan["peak_temp_c"],
        "disposition": plan["disposition"],
    }
    report["geometry"] = plan["geometry"]
    report["trace"] = plan.get("trace")
    if plan["leg"]["estimated"]:
        report["plan_warning"] = (
            "The planned leg is a straight-line estimate, not a road route, so "
            "'progress along the route' is progress along a line nobody drives. "
            "Build the road graph before reading these numbers.")
    if observed is None:
        report["cargo_note"] = ("No fresh cargo probe reading, so the "
                                "predicted-versus-observed comparison is not "
                                "available for this vehicle.")
    return report


# ---------------------------------------------------------------------------
# Sensors
# ---------------------------------------------------------------------------
@app.get("/v1/sensors")
def sensors():
    """The probe capability registry, and what each model is fit to conclude."""
    return {
        "sensors": [spec.as_dict() for spec in SENSORS.values()],
        "pqs_accuracy_requirement_c": 0.5,
        "note": ("WHO PQS E006 asks for ±0.5 degC over 2–8 degC. A probe that "
                 "cannot read below 0 degC cannot support a 'no freeze "
                 "excursion' claim at all, whatever its accuracy."),
    }


@app.get("/v1/sensors/assess")
def sensors_assess(sensor: str, product: str = "hexavalent_dtp_hepb_hib_ipv",
                   probe_origin: str = "hardware"):
    """Judge one probe against one product before you deploy it."""
    if product not in EPI_PRODUCTS:
        raise HTTPException(400, f"Unknown product '{product}'")
    return assess_sensor(sensor, EPI_PRODUCTS[product], probe_origin).as_dict()


# ---------------------------------------------------------------------------
# Credentials
# ---------------------------------------------------------------------------
@app.get("/v1/system/credentials")
def system_credentials(probe: bool = Query(
        False, description="Make one real call per provider to check the key "
                           "actually works, rather than merely being present.")):
    """What is configured, where it came from, and whether it works.

    No secret is returned. A key is reported by length and last four characters,
    which distinguishes two keys without being usable as one.
    """
    status = weather_engine.credential_status(probe=probe)
    status["mqtt"] = {
        "host": os.environ.get("COLDPROOF_MQTT_HOST") or None,
        "user_configured": bool(os.environ.get("COLDPROOF_MQTT_USER")),
        "required": False,
        "note": ("Set by the bridge process, not by this service. The bridge "
                 "refuses public test brokers unless explicitly overridden."),
    }
    status["traccar"] = {
        "server": os.environ.get("TRACCAR_URL") or None,
        "user_configured": bool(os.environ.get("TRACCAR_USER")
                                or os.environ.get("TRACCAR_TOKEN")),
        "required": False,
        "note": ("Only needed for the POLLING mode. A phone posting straight to "
                 "/v1/telematics/incoming needs no credentials here at all."),
        "devices_mapped": len(DEVICE_MAP),
    }
    status["signing_key"] = {
        "configured": os.environ.get("COLDPROOF_SIGNING_KEY") not in (None, ""),
        "required": True,
        "note": ("Seals the custody record. The built-in demo key is NOT a "
                 "secret — it is in the source. Set COLDPROOF_SIGNING_KEY per "
                 "facility, held by the provincial depot, before any record "
                 "from this system is relied on."),
    }
    status["degraded"] = [
        note for note in [
            None if status["openweathermap"]["configured"] else
            "No OpenWeatherMap key — using keyless Open-Meteo. Not a fault.",
            None if status["signing_key"]["configured"] else
            "Custody records are sealed with the DEMO key that ships in the "
            "source. Anyone can forge a seal until COLDPROOF_SIGNING_KEY is set.",
        ] if note
    ]
    return status


# ---------------------------------------------------------------------------
# Weather
# ---------------------------------------------------------------------------
@app.get("/v1/weather")
def weather(lat: float, lon: float):
    reading = weather_engine.get_current_weather(lat, lon)
    return {**reading, "lat": lat, "lon": lon}


@app.get("/v1/weather/facility/{facility_id}")
def weather_facility(facility_id: str):
    f = registry().get(facility_id)
    if f is None:
        raise HTTPException(404, f"Unknown facility '{facility_id}'")
    reading = weather_engine.get_current_weather(f.lat, f.lon)
    product = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    return {
        "facility": f.as_dict(), **reading,
        "cold_chain_note": weather_engine.cold_chain_note(reading["temp_c"], product.target_max_c),
    }


@app.get("/v1/weather/route")
def weather_route(origin_id: str, destination_id: str, samples: int = Query(4, ge=2, le=10)):
    """Ambient profile along a route — origin, midpoints, destination."""
    reg = registry()
    o, d = reg.get(origin_id), reg.get(destination_id)
    if o is None or d is None:
        raise HTTPException(404, "Unknown facility id.")
    points = []
    for i in range(samples):
        f = i / (samples - 1)
        points.append((o.lon + (d.lon - o.lon) * f, o.lat + (d.lat - o.lat) * f))
    profile = weather_engine.get_weather_profile(points)
    labels = ["Origin"] + [f"Waypoint {i}" for i in range(1, samples - 1)] + ["Destination"]
    return {"points": [{"label": lab, "lon": p[0], "lat": p[1], **r}
                       for lab, p, r in zip(labels, points, profile)]}


# ---------------------------------------------------------------------------
# Custody record
# ---------------------------------------------------------------------------
@app.post("/v1/consignments")
def create_consignment(body: ConsignmentIn):
    reg = registry()
    o, d = reg.get(body.origin_id), reg.get(body.destination_id)
    if o is None or d is None:
        raise HTTPException(404, "Unknown facility id.")
    if body.product not in EPI_PRODUCTS:
        raise HTTPException(400, f"Unknown product '{body.product}'")

    chain = CustodyChain(consignment_id=body.consignment_id, product=body.product)
    chain.append("dispatch", {
        "from_facility": o.facility_id, "from_name": o.name,
        "to_facility": d.facility_id, "to_name": d.name,
        "doses": body.doses,
        "handler": pseudonymise(body.handler_ref, _PSEUDONYM_SALT),
    })
    CHAINS[body.consignment_id] = chain
    return {"consignment_id": body.consignment_id, "entries": len(chain.entries),
            "head_hash": chain.head_hash}


@app.get("/v1/consignments")
def list_consignments():
    return {"consignments": [
        {"consignment_id": cid, "product": c.product, "entries": len(c.entries),
         "head_hash": c.head_hash, "sealed": cid in CERTIFICATES}
        for cid, c in CHAINS.items()]}


@app.get("/v1/consignments/{consignment_id}")
def get_consignment(consignment_id: str):
    chain = CHAINS.get(consignment_id)
    if chain is None:
        raise HTTPException(404, f"Unknown consignment '{consignment_id}'")
    return {"consignment_id": consignment_id, "product": chain.product,
            "verification": chain.verify(),
            "entries": [e.as_dict() for e in chain.entries],
            "certificate": CERTIFICATES.get(consignment_id)}


@app.post("/v1/consignments/{consignment_id}/event")
def append_event(consignment_id: str, event_type: str, payload: dict):
    chain = CHAINS.get(consignment_id)
    if chain is None:
        raise HTTPException(404, f"Unknown consignment '{consignment_id}'")
    if consignment_id in CERTIFICATES:
        raise HTTPException(409, "This consignment is sealed; its chain is closed.")
    entry = chain.append(event_type, payload)
    return entry.as_dict()


@app.post("/v1/consignments/{consignment_id}/seal")
def seal_consignment(consignment_id: str, facility_id: str, asset_id: str | None = None):
    """Close the chain, sign the head, and emit the EPI stock disposition."""
    chain = CHAINS.get(consignment_id)
    if chain is None:
        raise HTTPException(404, f"Unknown consignment '{consignment_id}'")

    exposure = None
    if asset_id and asset_id in STATE:
        exposure = STATE[asset_id].exposure.as_dict()
        chain.append("storage_summary", exposure)

    cert = chain.seal(_DEMO_KEY, facility_id=facility_id)
    CERTIFICATES[consignment_id] = cert
    stock_event = to_epi_stock_event(cert, exposure or {"verdict": {}})
    return {"certificate": cert, "epi_stock_event": stock_event,
            "signature_valid": CustodyChain.verify_seal(cert, _DEMO_KEY)}


@app.get("/v1/consignments/{consignment_id}/verify")
def verify_consignment(consignment_id: str):
    chain = CHAINS.get(consignment_id)
    cert = CERTIFICATES.get(consignment_id)
    if chain is None:
        raise HTTPException(404, f"Unknown consignment '{consignment_id}'")
    return {"chain": chain.verify(),
            "seal_valid": CustodyChain.verify_seal(cert, _DEMO_KEY) if cert else None}


# ---------------------------------------------------------------------------
# AI advisory
# ---------------------------------------------------------------------------
@app.get("/v1/ai/status")
def ai_status():
    return ai_advisor.ai_status()


@app.post("/v1/ai/advisory")
def ai_advisory(body: AdvisoryIn):
    """Generate an operational briefing.

    The disposition is decided before this is called and is written outside the
    generated text. The model explains; it does not decide.
    """
    ctx: dict = {}
    if body.asset_id:
        st = STATE.get(body.asset_id)
        if st is None:
            raise HTTPException(404, f"Unknown asset '{body.asset_id}'")
        snap = st.snapshot()
        facility = registry().get(st.facility_id)
        ambient = _ambient_for_facility(st.facility_id)
        margin = st.profile.time_to_threshold_hours(
            st.last_temp_c if st.last_temp_c is not None else st.profile.setpoint_c,
            ambient, EPI_PRODUCTS[st.product_key].target_max_c)
        exposure = snap["exposure"]
        ctx = {
            "subject": f"Appliance {st.asset_id}",
            "facility": facility.name if facility else st.facility_id,
            "product": st.product_key, "doses": st.doses,
            "disposition": snap["disposition"], "reason": snap["reason"],
            "mkt_c": exposure.get("mkt_c"),
            "vvm_budget_used_pct": (exposure.get("vvm_budget_used_fraction") or 0) * 100,
            "freeze_event": exposure.get("freeze_event"),
            "min_temp_c": exposure.get("min_temp_c"),
            "max_temp_c": exposure.get("max_temp_c"),
            "total_hours": exposure.get("total_hours"),
            "ambient_c": round(ambient, 1),
            "safe_margin_minutes": round(margin * 60, 0) if margin else None,
            "k_per_hour": st.profile.k_per_hour,
        }
    elif body.consignment_id:
        chain = CHAINS.get(body.consignment_id)
        if chain is None:
            raise HTTPException(404, f"Unknown consignment '{body.consignment_id}'")
        ctx = {"subject": f"Consignment {body.consignment_id}",
               "product": chain.product, "disposition": "usable",
               "reason": "in_transit"}
    else:
        raise HTTPException(400, "Provide asset_id or consignment_id.")

    return ai_advisor.generate_advisory(ctx, force_deterministic=body.force_deterministic)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
@app.get("/v1/validation/run")
def validation_run():
    report = run_suite(_graph_meta)
    return report


@app.get("/v1/validation/markdown")
def validation_markdown():
    return {"markdown": to_markdown(run_suite(_graph_meta))}


@app.get("/v1/map/centre")
def map_centre():
    return {"lon": SA_CENTRE[0], "lat": SA_CENTRE[1], "bbox": SA_BBOX_DICT}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.environ.get("COLDPROOF_HOST", "0.0.0.0"),
                port=int(os.environ.get("COLDPROOF_PORT", "8000")))
