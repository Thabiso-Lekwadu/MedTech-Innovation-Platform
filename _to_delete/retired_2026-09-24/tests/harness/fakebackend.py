"""A fake ColdProof backend for the dashboard harness.

Payloads are generated from the REAL library wherever that is cheap, the
product catalogue, the facility register, the storage simulation, so the shapes
the dashboard consumes are the shapes the backend actually produces rather than
hand-written guesses that drift. Where the real thing needs the graph or the
network, a representative payload is returned instead.

`missing` lets a test make chosen paths fail, which is how the dashboard's
degraded rendering gets exercised: an appliance with no readings, a backend that
does not answer, a twin that has never calibrated.
"""
from __future__ import annotations

import json
import sys
import types
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "src")

from coldproof_sa.lib.potency import EPI_PRODUCTS, ExposureState      # noqa: E402
from coldproof_sa.lib.sensors import assess_sensor, qualify_verdict    # noqa: E402
from coldproof_sa.lib.storage_risk import (                            # noqa: E402
    FridgeThermalProfile,
    InterruptionWindow,
    effective_limits,
    simulate_storage_interruption,
    triage_assets,
)

NOW = datetime(2026, 9, 16, 14, 0, tzinfo=timezone.utc)

_FAKE_KEY = b"harness-key"


def _fake_receiver_key(facility_id: str) -> bytes:
    """Mirrors the service's fallback: derived per facility, never the seal
    key, so the harness cannot pass a test the product would fail."""
    import hashlib
    return hashlib.sha256(b"receiver|" + _FAKE_KEY + b"|"
                          + str(facility_id).encode()).digest()


# The demo-key warning must reach the screen, because a certificate signed with
# a key published in the source proves nothing and the interface has to say so.
_KEY_STATUS = {
    "configured": False, "level": "demonstration",
    "warning": ("Sealed with the DEMO key published in this project's source. "
                "Anyone with the repository can forge this signature, so it "
                "demonstrates the mechanism and proves nothing about this "
                "consignment. Set COLDPROOF_SIGNING_KEY to a secret held by "
                "the provincial depot before any certificate is relied on."),
}

# asset_id, facility, product, k, reserve, alarm band, doses, sensor, readings
FLEET = [
    ("JOZ-ILR-01", "CLIN-KZN-01", "hexavalent_dtp_hepb_hib_ipv", 0.35, 20.0,
     (2.0, 8.0), 600, "dht22", "steady"),
    ("JOZ-FRIDGE-02", "CLIN-KZN-01", "pcv13", 0.55, 1.5,
     (3.0, 7.0), 400, "dht22", "none"),
    ("JOZ-FRIDGE-03", "CLIN-KZN-01", "opv", 1.35, 0.0,
     (2.0, 8.0), 600, "dht22", "outage"),
    ("MAN-ILR-01", "CLIN-KZN-02", "measles_rubella", 0.30, 18.0,
     (2.0, 8.0), 400, "tmp117", "none"),
    ("GIY-FRIDGE-01", "CLIN-LP-01", "rotavirus", 0.80, 0.5,
     (2.0, 8.0), 320, "dht22", "freeze"),
    ("SPR-FRIDGE-01", "CLIN-NC-01", "bcg", 0.95, 0.0,
     (2.0, 8.0), 300, "ds18b20", "none"),
    ("NC-COOLER-01", "DEP-NC-01", "hexavalent_dtp_hepb_hib_ipv", 2.40, 6.0,
     (2.0, 8.0), 180, "tmp117", "steady"),
]


def _trace(kind: str):
    if kind == "none":
        return []
    if kind == "steady":
        return [5.0 + 0.4 * ((i % 7) - 3) / 3.0 for i in range(60)]
    if kind == "outage":
        return ([5.0 + 0.3 * ((i % 5) - 2) for i in range(20)]
                + [27.0 + (5.0 - 27.0) * (2.718281828 ** (-1.35 * i * 5 / 60))
                   for i in range(30)])
    if kind == "freeze":
        return ([5.0] * 20 + [5.0 - 0.6 * i for i in range(14)]
                + [-3.2] * 10 + [0.5 * i - 3.2 for i in range(12)])
    return []


def _history(asset_id: str, kind: str, origin: str):
    temps = _trace(kind)
    return [{"ts": (NOW - timedelta(minutes=5 * (len(temps) - i))).isoformat(),
             "received_at": (NOW - timedelta(minutes=5 * (len(temps) - i))).isoformat(),
             "temp_c": round(t, 3), "humidity_pct": 48.0,
             "probe_origin": origin, "sensor": None}
            for i, t in enumerate(temps)]


def _asset_snapshot(row, calibrated: bool):
    (asset_id, facility, product_key, k, reserve, band, doses, sensor,
     kind) = row
    product = EPI_PRODUCTS[product_key]
    profile = FridgeThermalProfile(
        asset_id=asset_id, k_per_hour=k, latent_reserve_hours=reserve,
        setpoint_c=5.0, alarm_min_c=band[0], alarm_max_c=band[1],
        appliance_model="Test unit")
    origin = "hardware" if sensor != "simulated" else "local_sim"
    history = _history(asset_id, kind, origin)

    exposure = ExposureState(product=product)
    for reading in history:
        exposure.observe(reading["temp_c"], 5 / 60.0)

    last = history[-1]["temp_c"] if history else None
    assessment = assess_sensor(sensor, product, origin if history else None)
    verdict = qualify_verdict(exposure.verdict(), assessment)
    limits = effective_limits(profile, product)

    device_alarm = None
    if last is not None:
        if band[1] is not None and last > band[1]:
            device_alarm = "above this appliance's own %g degC alarm threshold" % band[1]
        elif band[0] is not None and last < band[0]:
            device_alarm = "below this appliance's own %g degC alarm threshold" % band[0]

    if calibrated:
        calibration = {"parameter_source": "digital_twin",
                       "calibration_status": "field_calibrated",
                       "field_calibrated": True, "calibrations": 3,
                       "k_ci95": [k * 0.9, k * 1.1],
                       "k_uncertainty_pct": 8.4, "drift": "stable",
                       "k_learned_per_hour": k,
                       "conservative_bound_applied": False,
                       "confidence_note": "Calibrated from three real episodes."}
    else:
        calibration = {"parameter_source": "configured",
                       "calibration_status": "uncalibrated",
                       "field_calibrated": False, "calibrations": 0,
                       "k_ci95": None, "k_uncertainty_pct": None,
                       "drift": "insufficient_data",
                       "k_learned_per_hour": None,
                       "conservative_bound_applied": False,
                       "confidence_note": "Using the indicative value."}

    snap = {
        "asset_id": asset_id, "facility_id": facility, "kind": "fridge",
        "product": product_key, "doses": doses,
        "last_temp_c": last, "last_humidity_pct": 48.0 if history else None,
        "in_spec": last is not None and limits["lower_c"] <= last <= limits["upper_c"],
        "target_range_c": [product.target_min_c, product.target_max_c],
        "limits": limits,
        "effective_range_c": [limits["lower_c"], limits["upper_c"]],
        "alarm_band_c": list(band),
        "device_alarm": device_alarm,
        "appliance_model": "Test unit",
        "product_detail": product.as_dict(),
        "vials": None, "doses_are_estimated": False,
        "sensor_fresh": bool(history),
        "probe_origin": origin if history else None,
        "data_feed_source": ("GENUINE HARDWARE PROBE" if history
                             else "NO PROBE DATA, thermal model only"),
        "k_per_hour": k, "k_per_hour_in_use": k,
        "k_fit_r_squared": 0.98 if calibrated else None,
        "latent_reserve_hours": reserve,
        "exposure": exposure.as_dict(),
        "disposition": verdict["status"], "reason": verdict["reason"],
        "detail": verdict.get("detail", ""),
        "reading_count": len(history),
        "sensor": assessment.sensor.as_dict(),
        "sensor_assessment": assessment.as_dict(),
        "freeze_detection": assessment.freeze_detection,
        "downgraded_by_sensor": verdict.get("downgraded_by_sensor", False),
        "calibration": calibration,
        "stock_tracking": "pooled", "stock": None, "batches": [],
        "products_allowed": [product_key],
    }
    # One appliance tracks its stock by batch, so the stock panel renders.
    if asset_id == "JOZ-ILR-01":
        extra = _stock_for(snap, profile)
        extra.pop("_outlook", None)
        snap.update(extra)
        snap["doses"] = extra["stock"]["doses"]
        snap["disposition"] = extra["stock"]["disposition"]
        snap["reason"] = extra["stock"]["reason"]
        snap["detail"] = extra["stock"]["detail"]
    return snap


FACILITIES = [
    ("CLIN-KZN-01", "Jozini Clinic (uMkhanyakude)", "clinic", "KwaZulu-Natal", 32.056, -27.43),
    ("CLIN-KZN-02", "Manguzi Hospital Clinic", "clinic", "KwaZulu-Natal", 32.75, -26.98),
    ("CLIN-LP-01", "Giyani Health Centre", "clinic", "Limpopo", 30.719, -23.303),
    ("CLIN-NC-01", "Springbok Clinic (Namakwa)", "clinic", "Northern Cape", 17.885, -29.664),
    ("DEP-NC-01", "Northern Cape Provincial Depot (Kimberley)", "depot", "Northern Cape", 24.762, -28.742),
    ("DEP-KZN-01", "KwaZulu-Natal Provincial Depot", "depot", "KwaZulu-Natal", 30.413, -29.658),
]


def _stock_for(snap: dict, profile, ambient_c: float = 30.0) -> dict:
    """Give an appliance two real batches: the old stock and a fresh delivery.

    Built from the REAL StockBatch and project_outage, so the panel renders the
    same shapes the service returns.
    """
    from coldproof_sa.lib.stock import StockBatch, project_outage, stock_summary
    t0 = NOW.timestamp() - 5 * 86400
    old = StockBatch(f"{snap['asset_id']}-EXISTING", snap["asset_id"], snap["product"],
                     added_epoch=t0, doses=snap["doses"], source="adopted",
                     prior={"vvm_budget_used_fraction": 0.52})
    new = StockBatch(f"{snap['asset_id']}-NEW", snap["asset_id"], snap["product"],
                     added_epoch=NOW.timestamp() - 3600, doses=60, packaging="carton",
                     lot="L-42")
    for b in (old, new):
        b.observe(snap["last_temp_c"] or 5.0, 0.0, NOW.timestamp())
    batches = [old.as_dict(), new.as_dict()]
    summary = stock_summary([old, new])
    outlook = project_outage(profile, [old, new], snap["last_temp_c"] or 5.0,
                             ambient_c, hours=24.0)
    return {"stock_tracking": "batches", "stock": summary, "batches": batches,
            "stock_outlook": {"horizon_hours": 24.0,
                              "fridge_minutes_to_limit": outlook["fridge_minutes_to_limit"],
                              "batches": outlook["batches"]},
            "_outlook": outlook}


def _facility(row):
    fid, name, kind, province, lon, lat = row
    return {"facility_id": fid, "name": name, "kind": kind,
            "province": province, "province_is_exact": True,
            "lon": lon, "lat": lat, "source": "seed", "osm_id": None, "tags": {}}


_TWIN_CACHE: dict = {}


def _twins(calibrated: bool):
    """Real AssetTwin objects, so `summary()` is the genuine payload shape."""
    key = bool(calibrated)
    if key in _TWIN_CACHE:
        return _TWIN_CACHE[key]
    from coldproof_sa.lib.digital_twin import AssetTwin

    built = {}
    for row in FLEET:
        asset_id, facility, product_key, k, reserve, band, doses, sensor, kind = row
        twin = AssetTwin.from_asset_record({
            "asset_id": asset_id, "facility_id": facility,
            "product": product_key, "kind": "fridge", "doses": doses,
            "k_per_hour": k, "latent_reserve_hours": reserve,
            "setpoint_c": 5.0})
        if calibrated:
            # Two real episodes, so the twin reports field evidence, a tightened
            # interval and a genuine calibration history.
            temps = [27.0 + (5.0 - 27.0) * (2.718281828 ** (-k * i * 5 / 60))
                     for i in range(30)]
            for _ in range(2):
                twin.calibrate_from_episode(temps, 5 / 60.0, 27.0,
                                            source="hardware")
            for i in range(8):
                twin.score_prediction(5.0 + i * 0.4, 5.0 + i * 0.4 + 0.1)
        built[asset_id] = twin
    _TWIN_CACHE[key] = built
    return built


_REG_CACHE: dict = {}


def _registry():
    """Real `Facility` objects for the fixture's facilities."""
    if _REG_CACHE:
        return _REG_CACHE
    from coldproof_sa.lib.facilities import Facility

    for fid, name, kind, province, lon, lat in FACILITIES:
        _REG_CACHE[fid] = Facility(fid, name, lon, lat, kind, province, "seed")
    return _REG_CACHE


def _fixture_warnings():
    """The SIMULATED SAWS fixture, read through the REAL adapter and reducer.

    Same reason as everything else here that calls the library: a hand-built
    payload would test the harness, not the product."""
    import os
    import pathlib
    from coldproof_sa.lib import saws
    from coldproof_sa.lib import weather_warnings as ww

    fixture = (pathlib.Path(__file__).resolve().parents[2] / "data" / "01_raw"
               / "weather" / "saws_warnings_sample.json")
    previous = os.environ.get("SAWS_WARNINGS_FIXTURE")
    os.environ["SAWS_WARNINGS_FIXTURE"] = str(fixture)
    try:
        rows = saws._fixture_warnings() or []
    finally:
        if previous is None:
            os.environ.pop("SAWS_WARNINGS_FIXTURE", None)
        else:
            os.environ["SAWS_WARNINGS_FIXTURE"] = previous
    return ww.current_set(rows)


def _matched(rows, facilities, include_province=False):
    from coldproof_sa.lib import weather_warnings as ww

    import pathlib
    import yaml
    params = (pathlib.Path(__file__).resolve().parents[2] / "conf" / "base"
              / "parameters.yml")
    areas = ((yaml.safe_load(params.read_text(encoding="utf-8")) or {})
             .get("weather_warnings", {}) or {}).get("facility_areas", {}) or {}
    places = [ww.place_for_facility(f, areas.get(f.facility_id))
              for f in facilities if f is not None]
    out = []
    for row in rows:
        found = ww.match_route(row, places)
        if ww.applies(found, include_province):
            out.append({**row, "match_basis": found["basis"],
                        "match_detail": found["detail"]})
    return out


class FakeBackend:
    def __init__(self, missing=(), calibrated=True, warnings=False):
        self.missing = set(missing)
        self.calibrated = calibrated
        # With `warnings`, the SIMULATED SAWS fixture drives the warnings
        # panel, the conditions banner and the departure planner.
        self.warnings = warnings
        self.seen: list[tuple] = []

    # ------------------------------------------------------------------
    def handle(self, method: str, path: str, params: dict, body: dict):
        self.seen.append((method, path))
        # Retirement is STATEFUL in the fake, because the thing worth testing
        # is that a decommissioned appliance actually leaves the live estate
        # and turns up in the out-of-service list. A fake that accepts the
        # delete and changes nothing would pass while the feature did nothing.
        if not hasattr(self, "retired"):
            self.retired = {}
        if not hasattr(self, "chains"):
            self.chains, self.certificates = {}, {}
        for pattern in self.missing:
            if pattern in path:
                raise _Timeout("read timed out (simulated)")
        fn = getattr(self, "_route", None)
        return self._route(method, path, params or {}, body or {})

    def _route(self, method, path, params, body):
        # --- custody record ------------------------------------------------
        #
        # Backed by the REAL CustodyChain, not a canned payload. The chain's
        # whole claim is that its hashes are recomputable, so a fake that
        # returned plausible-looking hex strings would verify nothing about the
        # screen that displays them.
        if path == "/v1/consignments" and method == "GET":
            rows = [{"consignment_id": cid, "product": c.product,
                     "entries": len(c.entries), "head_hash": c.head_hash,
                     "sealed": cid in self.certificates, "durable": True,
                     "origin_id": "DEP-KZN-01", "destination_id": "CLIN-KZN-01",
                     "doses": 600, "created_at": NOW.isoformat(),
                     "sealed_at": (self.certificates.get(cid) or {}).get("sealed_at")}
                    for cid, c in self.chains.items()]
            return {"count": len(rows), "consignments": rows,
                    "key_status": _KEY_STATUS}

        if path == "/v1/consignments" and method == "POST":
            from coldproof_sa.lib.custody_record import CustodyChain, pseudonymise
            cid = body.get("consignment_id") or "CON-TEST"
            if cid in self.chains:
                raise _HTTPError(409)
            chain = CustodyChain(consignment_id=cid,
                                 product=body.get("product") or "opv")
            chain.append("dispatch", {
                "from_facility": body.get("origin_id"),
                "to_facility": body.get("destination_id"),
                "doses": body.get("doses"),
                "handler": pseudonymise(body.get("handler_ref") or "x", "salt")})
            self.chains[cid] = chain
            return {"consignment_id": cid, "entries": len(chain.entries),
                    "head_hash": chain.head_hash, "durable": True}

        if path.startswith("/v1/consignments/") and path.endswith("/event"):
            cid = path.split("/")[3]
            chain = self.chains.get(cid)
            if chain is None or cid in self.certificates:
                raise _HTTPError(404 if chain is None else 409)
            event_type = params.get("event_type") or "receipt"
            if event_type not in ("leg_summary", "receipt", "storage_summary",
                                  "excursion", "intervention", "disposition"):
                raise _HTTPError(400)
            entry = chain.append(event_type, body or {})
            return {**entry.as_dict(), "durable": True}

        if path.startswith("/v1/consignments/") and path.endswith("/seal"):
            from coldproof_sa.lib.custody_record import CustodyChain
            cid = path.split("/")[3]
            chain = self.chains.get(cid)
            if chain is None:
                raise _HTTPError(404)
            if cid in self.certificates:
                # Sealed once, as the real service enforces.
                raise _HTTPError(409)
            cert = chain.seal(_FAKE_KEY, facility_id=params.get("facility_id")
                              or "CLIN-KZN-01")
            self.certificates[cid] = cert
            return {"certificate": cert, "durable": True,
                    "signature_valid": CustodyChain.verify_seal(cert, _FAKE_KEY),
                    "key_status": _KEY_STATUS,
                    "epi_stock_event": {"disposition": "usable",
                                        "evidence_head_hash": cert["head_hash"]}}

        # Delivery confirmation, with the real countersignature for the same
        # reason the seal above is real. The receiver key is derived per
        # facility and is deliberately NOT the dispatch key: if one key did
        # both, the fake would happily confirm deliveries the depot signed for
        # itself, and the screen would look correct while proving nothing.
        if path.startswith("/v1/consignments/") and path.endswith("/confirm"):
            from coldproof_sa.lib.custody_record import CustodyChain
            cid = path.split("/")[3]
            cert = self.certificates.get(cid)
            if cert is None:
                raise _HTTPError(404)
            if CustodyChain.certificate_state(cert) == "final":
                raise _HTTPError(409)
            facility = (body or {}).get("facility_id") or "CLIN-KZN-01"
            # Same two refusals as the real service: only the destination
            # may confirm, and only with the key receipts are checked under.
            destination = next(
                ((e.get("payload") or {}).get("to_facility")
                 for e in cert.get("entries") or []
                 if e.get("event_type") == "dispatch"), None)
            if destination and facility != destination:
                raise _HTTPError(403)
            expected = _fake_receiver_key(facility)
            key = ((body or {}).get("key") or "").encode() or expected
            confirmed = CustodyChain.confirm_receipt(
                cert, key, facility,
                received_by=(body or {}).get("received_by") or None)
            if CustodyChain.verify_receipt(confirmed, expected) is not True:
                raise _HTTPError(403)
            self.certificates[cid] = confirmed
            return {"certificate": confirmed,
                    "state": CustodyChain.certificate_state(confirmed),
                    "receipt_valid": CustodyChain.verify_receipt(confirmed, expected),
                    "durable": True,
                    "receiver_key_configured": False,
                    "key_status": _KEY_STATUS}

        # The REAL renderer, for the same reason the chain above is real: what
        # is worth checking is that a sealed record turns into a file a person
        # can open, and a canned byte string would check nothing about that.
        if (method == "GET" and path.startswith("/v1/consignments/")
                and path.endswith("/certificate.pdf")):
            from coldproof_sa.lib.certificate_pdf import certificate_pdf
            cid = path.split("/")[3]
            cert = self.certificates.get(cid)
            if cert is None:
                raise _HTTPError(404)
            return certificate_pdf(cert, key_status=_KEY_STATUS)

        if path.startswith("/v1/consignments/") and path.endswith("/verify"):
            from coldproof_sa.lib.custody_record import CustodyChain
            cid = path.split("/")[3]
            chain = self.chains.get(cid)
            if chain is None:
                raise _HTTPError(404)
            cert = self.certificates.get(cid)
            verification = chain.verify()
            receipt = (cert or {}).get("receipt") or {}
            receipt_valid = (
                CustodyChain.verify_receipt(
                    cert, _fake_receiver_key(receipt["receiver_facility_id"]))
                if receipt.get("receiver_facility_id") else None)
            return {"chain": verification,
                    "seal_valid": (CustodyChain.verify_seal(cert, _FAKE_KEY)
                                   if cert else None),
                    "receipt_valid": receipt_valid,
                    "state": (CustodyChain.certificate_state(cert)
                              if cert else None),
                    "from_durable_record": {
                        "entries_on_disk": len(chain.entries),
                        "chain": verification, "matches_memory": True,
                        "seal_valid": (CustodyChain.verify_seal(cert, _FAKE_KEY)
                                       if cert else None)},
                    "key_status": _KEY_STATUS}

        if (method == "GET" and path.startswith("/v1/consignments/")
                and path.count("/") == 3):
            cid = path.split("/")[3]
            chain = self.chains.get(cid)
            if chain is None:
                raise _HTTPError(404)
            return {"consignment_id": cid, "product": chain.product,
                    "verification": chain.verify(),
                    "entries": [e.as_dict() for e in chain.entries],
                    "certificate": self.certificates.get(cid),
                    "durable": True, "key_status": _KEY_STATUS}

        # --- registration lifecycle ---------------------------------------
        if path == "/v1/assets/decommissioned":
            out = [dict(v) for v in self.retired.values()]
            out.sort(key=lambda r: r["decommissioned_at"], reverse=True)
            return {"count": len(out), "decommissioned": out,
                    "note": "Retired appliances. Nothing has been deleted."}

        if method == "DELETE" and path.startswith("/v1/assets/"):
            asset_id = path.split("/")[3]
            row = next((r for r in FLEET if r[0] == asset_id), None)
            if row is None or asset_id in self.retired:
                raise _HTTPError(404)
            mode = params.get("mode", "decommission")
            if mode == "purge":
                if params.get("confirm") != asset_id:
                    raise _HTTPError(400)
                FLEET[:] = [r for r in FLEET if r[0] != asset_id]
                return {"asset_id": asset_id, "mode": "purge",
                        "reversible": False,
                        "rows_destroyed": {"reading": 288, "position": 0,
                                           "calibration": 1, "forecast": 12},
                        "detail": "%s is gone. 288 reading(s), 0 position(s), "
                                  "1 calibration(s) and 12 forecast(s) were "
                                  "destroyed along with it. This cannot be "
                                  "undone." % asset_id}
            self.retired[asset_id] = {
                "asset_id": asset_id, "facility_id": row[1],
                "facility_name": row[1], "kind": "domestic_refrigerator",
                "product": row[2], "appliance_model": "",
                "decommissioned_at": NOW.isoformat(),
                "reason": params.get("reason"), "readings_kept": 288}
            return {"asset_id": asset_id, "mode": "decommission",
                    "reversible": True, "reason": params.get("reason"),
                    "readings_kept": 288,
                    "detail": "%s has left the live estate. Its 288 recorded "
                              "reading(s) are untouched." % asset_id}

        if path.startswith("/v1/assets/") and path.endswith("/restore"):
            asset_id = path.split("/")[3]
            entry = self.retired.pop(asset_id, None)
            if entry is None:
                raise _HTTPError(404)
            row = next((r for r in FLEET if r[0] == asset_id), None)
            snap = _asset_snapshot(row, self.calibrated) if row else {
                "asset_id": asset_id}
            snap["restored"] = True
            snap["readings_replayed"] = 288
            return snap

        if path == "/v1/weather/warnings" and self.warnings:
            from coldproof_sa.lib.saws import credential_status
            rows = _fixture_warnings()
            facility = _registry().get(params.get("facility_id") or "")
            if facility is not None:
                rows = _matched(rows, [facility])
            return {"available": True, "count": len(rows), "warnings": rows,
                    "scope": "facility" if facility else "national",
                    "simulated": True, "provider": "saws",
                    "affecting_cold_chain": [w for w in rows
                                             if w.get("affects_cold_chain")],
                    "affecting_transit": [w for w in rows
                                          if w.get("affects_transit")],
                    "unrecognised_events": [],
                    "credential_status": credential_status()}

        if path == "/v1/weather/warnings":
            # SAWS is NOT configured in the harness, and that is the state
            # worth testing: the panel has to say the feature is unavailable
            # rather than simulating a warning, because a fabricated warning
            # would be acted on.
            from coldproof_sa.lib.saws import WARNING_EVENTS, credential_status
            return {"available": False, "warnings": [], "count": 0,
                    "provider": "saws",
                    "credential_status": credential_status(),
                    "note": ("Severe-weather warnings need SAWS credentials, "
                             "which are not configured on this instance. "
                             "Unlike a temperature, a warning cannot be "
                             "estimated or simulated into existence, so this "
                             "returns nothing rather than something."),
                    "events_covered": list(WARNING_EVENTS)}

        if path == "/health":
            # Mirrors app.backend.health() exactly. A harness whose payload
            # shape drifts from the real one verifies nothing.
            return {
                "status": "ok",
                "graph_loaded": True,
                "graph_meta": {"nodes_main": 1607796, "edges_main": 1656058,
                               "stranded_fraction": 0.012, "reason": None},
                "facilities": 1831,
                "facility_sources": {"hdx": 1796, "seed": 35},
                "assets_monitored": len(FLEET),
                "ai": {"mode": "deterministic", "model": None,
                       "available": False},
                "weather_provider": "openweathermap",
                "national_bbox": {"min_lon": 16.0, "min_lat": -35.1,
                                  "max_lon": 33.2, "max_lat": -22.0},
                "boundary": {"source": "bundled", "rings": 1},
                "fleet": {"vehicles_tracked": 1, "devices_mapped": 1},
                "twins": {"count": len(FLEET) if self.calibrated else 0,
                          "field_calibrated": 2 if self.calibrated else 0,
                          "registry_path": "data/06_models/asset_twins.json",
                          "telemetry_path": "data/02_intermediate/telemetry_readings.json"},
                "degraded": [] if self.calibrated else
                            ["No twin has field evidence"],
            }

        if path == "/v1/products":
            return {k: p.as_dict() for k, p in EPI_PRODUCTS.items()}

        if path == "/v1/assets":
            from coldproof_sa.lib.priority import fleet_summary, rank_appliances
            rows = [_asset_snapshot(r, self.calibrated) for r in FLEET
                    if r[0] not in self.retired]
            ranked = rank_appliances(rows)
            order = {e["asset_id"]: e for e in ranked}
            for row in rows:
                row["priority"] = order.get(row["asset_id"])
            rows.sort(key=lambda r: (r.get("priority") or {}).get("rank", 10**6))
            return {"count": len(rows), "assets": rows,
                    "ranked_by": "priority", "summary": fleet_summary(ranked)}

        if path == "/v1/assets/priority":
            from coldproof_sa.lib.priority import TIERS, fleet_summary, rank_appliances
            rows = [_asset_snapshot(r, self.calibrated) for r in FLEET]
            ranked = rank_appliances(rows)
            return {"generated_at": NOW.isoformat(),
                    "summary": fleet_summary(ranked), "ranked": ranked,
                    "tiers": {str(k): v[1] for k, v in TIERS.items()}}

        if path == "/v1/dispatch/candidates":
            from coldproof_sa.lib.priority import fleet_summary, rank_appliances
            rows = [_asset_snapshot(r, self.calibrated) for r in FLEET
                    if r[0] not in self.retired]
            ranked = rank_appliances(rows)
            by_id = {r["asset_id"]: r for r in rows}
            # `max_tier` is the difference between "what is alarming" and "what
            # can be moved". The dashboard asks for the whole estate and splits
            # it on `urgent`, so a fake that always returned tier<=1 would hide
            # the routine-dispatch path entirely.
            max_tier = int(params.get("max_tier", 1))
            limit = int(params.get("limit", 10))
            out = []
            for entry in ranked:
                if entry["tier"] > max_tier:
                    continue
                snap = by_id[entry["asset_id"]]
                out.append({
                    "asset_id": entry["asset_id"],
                    "facility_id": snap["facility_id"],
                    "facility_name": snap["facility_id"],
                    "tier": entry["tier"],
                    "tier_key": entry["tier_key"],
                    "tier_label": entry["tier_label"], "rank": entry["rank"],
                    "urgent": entry["tier"] <= 1,
                    "why": entry["headline"], "reasons": entry["reasons"],
                    "minutes_to_limit": entry["minutes_to_limit"],
                    "last_temp_c": snap["last_temp_c"],
                    "consignment": [{"product": snap["product"],
                                     "doses": snap["doses"]}],
                    "product_label": (snap.get("product_detail") or {}).get("label"),
                    "doses": snap["doses"]})
                if len(out) >= limit:
                    break
            urgent = sum(1 for c in out if c["urgent"])
            return {"generated_at": NOW.isoformat(),
                    "summary": fleet_summary(ranked), "candidates": out,
                    "max_tier": max_tier, "urgent_count": urgent,
                    "note": "ranked worst-first; %d of %d warrant moving on "
                            "their own" % (urgent, len(out))}

        if path == "/v1/trip/conditions":
            from coldproof_sa.lib.trip_planner import (CONDITIONS,
                                                       condition_for_warnings)
            if self.warnings:
                rows = _matched(_fixture_warnings(),
                                [_registry().get(params.get("facility_id") or "")])
                picked = condition_for_warnings(rows)
                _live = {"available": True, "simulated": True,
                         "warnings": rows,
                         "recommended_key": picked["condition"].key,
                         "recommended_label": picked["condition"].label,
                         "driven_by": picked["driven_by"],
                         "reason": picked["reason"]}
                return {"conditions": [
                    {"key": c.key, "label": c.label,
                     "ambient_offset_c": c.ambient_offset_c,
                     "active_cooling": c.active_cooling,
                     "extra_idle_hours": c.extra_idle_hours,
                     "description": c.description}
                    for c in CONDITIONS.values()], "live": _live}
            _live = {"available": False,
                     "note": ("Live warnings need SAWS credentials. Without "
                              "them these scenarios are hypotheticals, useful "
                              "ones, but chosen by a person rather than by "
                              "what the weather service has actually issued.")}
            return {"conditions": [
                {"key": c.key, "label": c.label,
                 "ambient_offset_c": c.ambient_offset_c,
                 "active_cooling": c.active_cooling,
                 "extra_idle_hours": c.extra_idle_hours,
                 "description": c.description}
                for c in CONDITIONS.values()], "live": _live}

        if path == "/v1/weather/forecast":
            from coldproof_sa.lib.weather_engine import (
                _climatology_hourly, forecast_summary)
            days = int(params.get("days", 5))
            rows = _climatology_hourly(-29.0, 30.0, days)
            return {"lat": -29.0, "lon": 30.0, "days": days,
                    "summary": forecast_summary(rows), "hourly": rows}

        if path == "/v1/trip/plan":
            from coldproof_sa.lib.routing import route_between
            from coldproof_sa.lib.trip_planner import (
                condition as trip_condition, normalise_lines, plan_departures,
                plan_summary)
            from coldproof_sa.lib.weather_engine import (
                _climatology_hourly, ambient_lookup_from_forecast,
                forecast_summary)
            reg = _registry()
            origin = reg[body.get("origin_id") or "DEP-KZN-01"]
            dest = reg[body.get("destination_id") or "CLIN-KZN-01"]
            lines = normalise_lines(body.get("products"),
                                    fallback_product=body.get("product")
                                    or "hexavalent_dtp_hepb_hib_ipv",
                                    fallback_doses=body.get("doses", 0))
            leg = route_between(None, origin, dest, None, "time")
            days = int(body.get("days", 5))
            rows = _climatology_hourly(origin.lat, origin.lon, days)
            scenario = trip_condition(body.get("scenario"))
            applied, warn_block = [], {"used": False}
            if self.warnings and body.get("use_warnings", True):
                from coldproof_sa.lib import weather_warnings as ww
                applied = _matched(_fixture_warnings(), [origin, dest])
                warn_block = {"used": True, "available": True,
                              "simulated": True,
                              "matched_to_route": len(applied),
                              "warnings": [ww.brief(w) for w in applied],
                              "note": "%d warning(s) touch this route."
                                      % len(applied)}
            slots = plan_departures(
                leg, lines, ambient_lookup_from_forecast(rows), days=days,
                slot_hours=float(body.get("slot_hours", 3.0)),
                idle_hours=body.get("idle_hours", 0.5),
                active_cooling=body.get("active_cooling", True),
                scenario=scenario,
                earliest_hour=body.get("earliest_hour"),
                latest_hour=body.get("latest_hour"), warnings=applied)
            meta = forecast_summary(rows)
            coords = [[origin.lon + (dest.lon - origin.lon) * f / 8.0,
                       origin.lat + (dest.lat - origin.lat) * f / 8.0]
                      for f in range(9)]
            return {"leg": leg.as_dict(),
                    "geometry": {"type": "road", "estimated": False,
                                 "coordinates": coords, "source_nodes": 4120,
                                 "roads": [], "point_roads": [],
                                 "roads_indexed": True},
                    "origin": {"facility_id": origin.facility_id,
                               "name": origin.name, "lon": origin.lon,
                               "lat": origin.lat},
                    "destination": {"facility_id": dest.facility_id,
                                    "name": dest.name, "lon": dest.lon,
                                    "lat": dest.lat},
                    "lines": [{"product": l.product_key, "label": l.product.label,
                               "doses": l.resolved_doses(), "vials": l.vials}
                              for l in lines],
                    "scenario": {"key": scenario.key, "label": scenario.label,
                                 "ambient_offset_c": scenario.ambient_offset_c,
                                 "active_cooling": scenario.active_cooling,
                                 "extra_idle_hours": scenario.extra_idle_hours,
                                 "description": scenario.description},
                    "forecast": meta, "hourly": rows[:days * 24],
                    "warnings": warn_block,
                    "slots": slots, "summary": plan_summary(slots, meta)}

        # GET-only, and deliberately so: `POST /v1/assets/fit` has the same
        # shape and this matcher swallowed it until the method was checked.
        if (method == "GET" and path.startswith("/v1/assets/")
                and path.count("/") == 3 and not path.endswith("/history")):
            asset_id = path.split("/")[3]
            row = next((r for r in FLEET if r[0] == asset_id), None)
            if row is None or asset_id in self.retired:
                raise _HTTPError(404)
            from coldproof_sa.lib.priority import rank_appliances
            snap = _asset_snapshot(row, self.calibrated)
            snap["priority"] = rank_appliances([snap])[0]
            return snap

        # --- the simulated estate and the demonstration data ----------------
        if path == "/v1/simulator":
            return {"running": bool(getattr(self, "feed_running", False)),
                    "settings": {"interval_s": 5.0, "speed": 1.0},
                    "appliances": [{"asset_id": r[0], "temp_c": 5.1,
                                    "powered": True, "outage_cause": None,
                                    "outage_hours_left": None,
                                    "hours_to_next_outage": 12.0,
                                    "readings": 3} for r in FLEET],
                    "readings_published": 21, "errors": 0, "last_error": None,
                    "started_at": NOW.isoformat(),
                    "simulated_now": NOW.isoformat(), "note": "Fake."}
        if path == "/v1/simulator/start":
            self.feed_running = True
            return self._route("GET", "/v1/simulator", {}, {})
        if path == "/v1/simulator/stop":
            self.feed_running = False
            return self._route("GET", "/v1/simulator", {}, {})
        if path == "/v1/simulator/event":
            return {"asset_id": body.get("asset_id"), "powered": False,
                    "outage_cause": "distribution_fault"}
        if path == "/v1/demo/estate":
            return {"created": [r[0] for r in FLEET], "updated": [],
                    "count": len(FLEET), "note": "Fake."}

        # --- stock batches -------------------------------------------------
        if path == "/v1/stock/options":
            from coldproof_sa.lib.stock import (DEFAULT_PACKAGING, PACKAGING_LABELS,
                                                PACKAGING_TAU_HOURS, REMOVAL_REASONS)
            return {"packaging": [{"key": k, "label": PACKAGING_LABELS[k],
                                   "tau_hours": PACKAGING_TAU_HOURS[k],
                                   "indicative": k != "as_probe"}
                                  for k in PACKAGING_TAU_HOURS],
                    "removal_reasons": list(REMOVAL_REASONS),
                    "default_packaging": DEFAULT_PACKAGING, "note": "Fake."}

        if path.startswith("/v1/assets/") and "/stock" in path:
            parts = path.split("/")
            asset_id = parts[3]
            row = next((r for r in FLEET if r[0] == asset_id), None)
            if row is None:
                raise _HTTPError(404)
            snap = _asset_snapshot(row, self.calibrated)
            options = self._route("GET", "/v1/stock/options", {}, {})
            if method == "GET":
                tracked = snap["stock_tracking"] == "batches"
                return {"asset_id": asset_id,
                        "stock_tracking": snap["stock_tracking"],
                        "summary": snap.get("stock"), "batches": snap["batches"],
                        "outage_outlook": snap.get("stock_outlook"),
                        "pooled_stock": None if tracked else {
                            "doses": snap["doses"], "vials": None,
                            "product": snap["product"], "note": "Fake pooled."},
                        "options": options}
            if path.endswith("/remove"):
                batch = next((b for b in snap["batches"] if b["batch_id"] == parts[5]), None)
                if batch is None:
                    raise _HTTPError(404)
                return {"asset_id": asset_id, "batch_id": parts[5], "partial": False,
                        "doses_removed": batch["doses"], "reason": body.get("reason"),
                        "batch": batch,
                        "exposure_at_removal": {"disposition": batch["disposition"]},
                        "stock": snap.get("stock"), "disposition": snap["disposition"]}
            from coldproof_sa.lib.stock import StockBatch
            added = StockBatch(body.get("batch_id") or f"{asset_id}-FAKE", asset_id,
                               body.get("product") or snap["product"],
                               added_epoch=NOW.timestamp(),
                               doses=int(body.get("doses") or body.get("vials") or 0),
                               packaging=body.get("packaging") or "as_probe")
            return {"asset_id": asset_id, "added": added.as_dict(),
                    "adopted_existing": None, "stock": snap.get("stock"),
                    "stock_outlook": snap.get("stock_outlook")}

        if path.startswith("/v1/assets/") and path.endswith("/history"):
            asset_id = path.split("/")[3]
            row = next((r for r in FLEET if r[0] == asset_id), None)
            if row is None:
                raise _HTTPError(404)
            origin = "hardware" if row[7] != "simulated" else "local_sim"
            return {"asset_id": asset_id,
                    "readings": _history(asset_id, row[8], origin)}

        if path == "/v1/facilities":
            term = (params.get("q") or "").lower()
            kind = params.get("kind")
            rows = [_facility(r) for r in FACILITIES
                    if (not term or term in r[1].lower())
                    and (not kind or kind == r[2])]
            return {"count": len(rows), "total_registered": 1831,
                    "sources": {"hdx": 1796, "seed": 35}, "facilities": rows}

        if path == "/v1/facilities/nearest":
            # Matches lib.routing.nearest_reachable_facilities' keys exactly.
            from coldproof_sa.lib.routing import haversine_km, route_between
            reg = _registry()
            origin = reg[params.get("facility_id") or "DEP-KZN-01"]
            kind = params.get("kind")
            rows = []
            for row in FACILITIES:
                if row[0] == origin.facility_id:
                    continue
                if kind and row[2] != kind:
                    continue
                target = reg[row[0]]
                leg = route_between(None, origin, target, None, "spoilage")
                rows.append({
                    "facility": _facility(row),
                    "straight_line_km": round(haversine_km(
                        origin.lon, origin.lat, target.lon, target.lat), 1),
                    "road_km": leg.distance_km,
                    "drive_hours": leg.drive_hours,
                    "estimated": leg.estimated,
                })
            rows.sort(key=lambda r: r["drive_hours"])
            return {"origin": origin.as_dict(),
                    "candidates": rows[:int(params.get("limit", 5))]}

        if path == "/v1/storage/causes":
            from coldproof_sa.lib.storage_risk import INTERRUPTION_CAUSES
            return {"causes": [{"key": c.key, "label": c.label,
                                "duration_shape": c.duration_shape,
                                "dispersion": c.dispersion,
                                "cooling_returns": c.cooling_returns,
                                "scheduled": c.scheduled,
                                "guidance": c.guidance}
                               for c in INTERRUPTION_CAUSES.values()]}

        if path == "/v1/storage/simulate":
            source = body.get("source", "load_reduction")
            hours = float(body.get("expected_hours", 2.0))
            trials = int(body.get("trials", 800))
            window = InterruptionWindow(NOW.isoformat(), expected_hours=hours,
                                        source=source)
            results = []
            for row in FLEET:
                product = EPI_PRODUCTS[row[2]]
                profile = FridgeThermalProfile(
                    asset_id=row[0], k_per_hour=row[3],
                    latent_reserve_hours=row[4], setpoint_c=5.0,
                    alarm_min_c=row[5][0], alarm_max_c=row[5][1])
                result = simulate_storage_interruption(
                    fridge=profile, window=window, product=product,
                    ambient_mean_c=body.get("ambient_c") or 27.0,
                    trials=min(trials, 400), seed=42,
                    door_openings_lambda=body.get("door_openings_lambda", 0.5))
                result["calibration"] = _asset_snapshot(row, self.calibrated)["calibration"]
                result["facility_id"] = row[1]
                result["doses"] = row[6]
                results.append(result)
            from coldproof_sa.lib.storage_risk import cause_profile
            profile = cause_profile(source)
            sampled = (results[0].get("window") or {}) if results else {}
            return {"window": {"expected_hours": hours, "source": source,
                               "scheduled": profile.scheduled,
                               "duration_hours_p50": sampled.get("duration_hours_p50"),
                               "duration_hours_p95": sampled.get("duration_hours_p95"),
                               "duration_hours_mean": sampled.get("duration_hours_mean"),
                               "cause": {"key": profile.key,
                                         "label": profile.label,
                                         "duration_shape": profile.duration_shape,
                                         "dispersion": profile.dispersion,
                                         "cooling_returns": profile.cooling_returns,
                                         "guidance": profile.guidance},
                               "trials": trials,
                               "door_openings_lambda": body.get("door_openings_lambda", 0.5),
                               "ambient_c": body.get("ambient_c"),
                               "seed": 42},
                    "results": results, "triage": triage_assets(results)}

        if path == "/v1/twins":
            summaries = [t.summary() for t in _twins(self.calibrated).values()]
            return {"registry_path": "data/06_models/asset_twins.json",
                    "count": len(summaries),
                    "field_calibrated": sum(1 for x in summaries
                                            if x["is_field_calibrated"]),
                    "degrading": [x["asset_id"] for x in summaries
                                  if x["drift"]["status"] == "degrading"],
                    "twins": summaries}

        if path.startswith("/v1/twins/") and path.endswith("/forecast"):
            asset_id = path.split("/")[3]
            twin = _twins(self.calibrated).get(asset_id)
            if twin is None:
                raise _HTTPError(404)
            hours = float(params.get("hours", 6.0))
            band = twin.predict_with_uncertainty(5.0, 27.0, hours)
            return {"asset_id": asset_id, "start_c": 5.0, "ambient_c": 27.0,
                    "hours": hours, "start_temp_source": "live probe",
                    **band,
                    "minutes_to_threshold_conservative":
                        twin.minutes_to_threshold(5.0, 27.0, 8.0, conservative=True),
                    "minutes_to_threshold_expected":
                        twin.minutes_to_threshold(5.0, 27.0, 8.0, conservative=False),
                    "threshold_c": 8.0,
                    "confidence_note": twin.confidence_note(),
                    "margin_note": "The conservative margin uses the fast end."}

        if path.startswith("/v1/twins/") and path.endswith("/autocalibration"):
            asset_id = path.split("/")[3]
            return {"asset_id": asset_id, "enabled": True,
                    "scan_every_readings": 12, "min_scan_interval_s": 15.0,
                    "readings_since_last_scan": 4, "episodes_folded": 2,
                    "events_recorded": 3, "events_accepted": 2,
                    "events": [{"asset_id": asset_id, "trigger": "automatic",
                                "source": "hardware", "samples": 41,
                                "rise_c": 12.4, "interval_hours": 0.0833,
                                "start_ts": NOW.isoformat(),
                                "end_ts": NOW.isoformat(), "accepted": True,
                                "reason": "accepted (hardware)",
                                "k_before": 0.80, "k_after": 0.57,
                                "k_measured": 0.55, "r_squared": 0.982}],
                    "in_progress": [],
                    "note": "Automatic calibration is ON."}

        if path.startswith("/v1/twins/") and path.count("/") == 3:
            asset_id = path.split("/")[3]
            twin = _twins(self.calibrated).get(asset_id)
            if twin is None:
                raise _HTTPError(404)
            return {**twin.summary(),
                    "calibration_history": [e.as_dict()
                                            for e in twin.calibration_history]}

        if path == "/v1/fleet":
            return {"count": 1, "fix_count": 2, "vehicles": [
                {"asset_id": "NC-COOLER-01", "lon": 24.76, "lat": -28.75,
                 "speed_kmh": 62.0, "bearing_deg": 210.0,
                 "source": "traccar", "device_id": "phone-01",
                 "fix_count": 2, "measured_at": NOW.isoformat(),
                 "age_seconds": 12.0, "stale": False,
                 "inside_south_africa": True}]}

        if path == "/v1/trip/evaluate":
            # Built by calling the REAL evaluate_route, so the payload shape is
            # the backend's rather than a hand-written guess that drifts. The
            # leg is the straight-line fallback (no graph in the harness), and
            # the geometry is then overwritten with a road-shaped one carrying
            # road names, which is what the dashboard has to render.
            from coldproof_sa.lib.routing import route_between
            from coldproof_sa.lib.trip_planner import (
                evaluate_consignment, normalise_lines)
            reg = _registry()
            origin = reg[params.get("origin_id") or body.get("origin_id")
                         or "DEP-KZN-01"]
            dest = reg[params.get("destination_id") or body.get("destination_id")
                       or "CLIN-KZN-01"]
            lines = normalise_lines(body.get("products"),
                                    fallback_product=body.get("product")
                                    or "hexavalent_dtp_hepb_hib_ipv",
                                    fallback_doses=body.get("doses", 0))
            leg = route_between(None, origin, dest, None, "time")
            result = evaluate_consignment(
                leg, lines, ambient_c=body.get("ambient_c") or 27.0,
                idle_hours=body.get("idle_hours", 0.5),
                active_cooling=body.get("active_cooling", True),
                trace_points=60)
            coords = [[origin.lon + (dest.lon - origin.lon) * f / 8.0,
                       origin.lat + (dest.lat - origin.lat) * f / 8.0]
                      for f in range(9)]
            result["geometry"] = {
                "type": "road", "estimated": False, "coordinates": coords,
                "source_nodes": 4120,
                "roads": [{"label": "N2 (National Route 2)", "name":
                           "National Route 2", "ref": "N2", "fclass": "trunk",
                           "distance_km": 210.0, "points": 6},
                          {"label": "R22 (Kosi Bay Road)", "name":
                           "Kosi Bay Road", "ref": "R22", "fclass": "primary",
                           "distance_km": 102.4, "points": 3}],
                "point_roads": (["N2 (National Route 2)"] * 6
                                + ["R22 (Kosi Bay Road)"] * 3),
                "roads_indexed": True,
            }
            result["origin"] = {"facility_id": origin.facility_id,
                                "name": origin.name, "lon": origin.lon,
                                "lat": origin.lat}
            result["destination"] = {"facility_id": dest.facility_id,
                                     "name": dest.name, "lon": dest.lon,
                                     "lat": dest.lat}
            # Built from the real describer, so the panel that explains WHY a
            # road was chosen is rendered against the shape the backend
            # actually returns rather than a hand-written guess.
            from coldproof_sa.lib.routing import (AmbientField,
                                                  _cost_model_description)
            field_ = AmbientField(
                [(origin.lon, origin.lat, 31.0),
                 ((origin.lon + dest.lon) / 2, (origin.lat + dest.lat) / 2, 38.0),
                 (dest.lon, dest.lat, 29.0)], source="harness")
            limiting = min(
                (EPI_PRODUCTS[l.product_key] for l in lines
                 if l.product_key in EPI_PRODUCTS),
                key=lambda pr: pr.vvm_days_at_37c or 1e9,
                default=EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"])
            result["cost_model"] = _cost_model_description(
                "thermal", limiting, field_, 1.0)
            result["ambient_field"] = field_.as_dict()
            return result

        if path == "/v1/trip/compare-weightings":
            from coldproof_sa.lib.routing import AmbientField, compare_weightings
            reg = _registry()
            origin = reg[params.get("origin_id") or "DEP-KZN-01"]
            dest = reg[params.get("destination_id") or "CLIN-KZN-01"]
            product = EPI_PRODUCTS[params.get("product")
                                   or "hexavalent_dtp_hepb_hib_ipv"]
            field_ = AmbientField(
                [(origin.lon, origin.lat, 31.0), (dest.lon, dest.lat, 29.0)],
                source="harness")
            return compare_weightings(None, origin, dest, None,
                                      product=product, ambient=field_)

        if path == "/v1/trip/departure-windows":
            # Built from the real compare_departure_windows, for the same reason
            # the trip payload is: a hand-written shape drifts.
            from coldproof_sa.lib.routing import (
                compare_departure_windows, evaluate_route, route_between)
            reg = _registry()
            origin = reg[body.get("origin_id") or "DEP-KZN-01"]
            dest = reg[body.get("destination_id") or "CLIN-KZN-01"]
            product = EPI_PRODUCTS[body.get("product")
                                   or "hexavalent_dtp_hepb_hib_ipv"]
            leg = route_between(None, origin, dest, None, "time")
            # `ambient_by_hour` is a CALLABLE in the real signature, a
            # forecast lookup in production, a closure in tests. A diurnal curve
            # peaking mid-afternoon is what makes departure timing matter.
            def ambient_by_hour(when):
                hour = when.hour + when.minute / 60.0
                return 16.0 + 11.0 * max(0.0, 1.0 - abs(hour - 14.0) / 9.0)

            rows = compare_departure_windows(
                leg, product, ambient_by_hour,
                windows=body.get("windows", 6),
                window_hours=body.get("window_hours", 4),
                idle_hours=body.get("idle_hours", 0.5))
            coords = [[origin.lon + (dest.lon - origin.lon) * f / 8.0,
                       origin.lat + (dest.lat - origin.lat) * f / 8.0]
                      for f in range(9)]
            return {"leg": leg.as_dict(), "windows": rows,
                    "geometry": {"type": "road", "estimated": False,
                                 "coordinates": coords, "source_nodes": 4120,
                                 "roads": [], "point_roads": [],
                                 "roads_indexed": True},
                    "origin": {"facility_id": origin.facility_id,
                               "name": origin.name, "lon": origin.lon,
                               "lat": origin.lat},
                    "destination": {"facility_id": dest.facility_id,
                                    "name": dest.name, "lon": dest.lon,
                                    "lat": dest.lat},
                    "recommended": next((r for r in rows
                                         if r.get("recommended")), None)}

        if path == "/v1/fleet/progress":
            return {"asset_id": "NC-COOLER-01", "on_route": True,
                    "off_route_km": 0.4, "progress_fraction": 0.42,
                    "remaining_km": 181.2, "eta_hours": 2.4,
                    "position": {"lon": 24.76, "lat": -28.75,
                                 "measured_at": NOW.isoformat()},
                    "note": ""}

        if path.startswith("/v1/weather/facility/"):
            fid = path.split("/")[-1]
            row = next((r for r in FACILITIES if r[0] == fid), FACILITIES[0])
            from coldproof_sa.lib.weather_engine import cold_chain_note
            return {"facility": _facility(row),
                    "temp_c": 25.29, "rain_mm": 0.0, "alert": "none",
                    "source": "openweathermap",
                    "cold_chain_note": cold_chain_note(25.29, 8.0)}

        if path == "/v1/weather":
            return {"temp_c": 25.29, "rain_mm": 0.0, "alert": "none",
                    "source": "openweathermap"}

        if path == "/v1/weather/route":
            labels = ["Origin", "Waypoint 1", "Waypoint 2", "Destination"]
            return {"points": [{"label": labels[i], "lon": 30.4 + i * 0.5,
                                "lat": -29.6 + i * 0.7, "temp_c": 24.0 + i * 1.5,
                                "rain_mm": 0.0,
                                "alert": "none" if i < 3 else "heat",
                                "source": "openweathermap"}
                               for i in range(4)]}

        if path == "/v1/ai/advisory":
            # The real endpoint returns `ai_advisor.generate_advisory(...)`, so
            # call that rather than guessing its keys.
            from coldproof_sa.lib import ai_advisor
            asset_id = body.get("asset_id") or FLEET[0][0]
            row = next((r for r in FLEET if r[0] == asset_id), FLEET[0])
            snap = _asset_snapshot(row, self.calibrated)
            exposure = snap["exposure"]
            context = {
                "subject": "Appliance %s" % asset_id,
                "facility": row[1], "product": row[2], "doses": row[6],
                "disposition": snap["disposition"], "reason": snap["reason"],
                "mkt_c": exposure.get("mkt_c"),
                "vvm_budget_used_pct":
                    (exposure.get("vvm_budget_used_fraction") or 0) * 100,
                "freeze_event": exposure.get("freeze_event"),
                "min_temp_c": exposure.get("min_temp_c"),
                "max_temp_c": exposure.get("max_temp_c"),
                "total_hours": exposure.get("total_hours"),
                "ambient_c": 27.0, "safe_margin_minutes": 171.0,
                "k_per_hour": row[3],
            }
            return ai_advisor.generate_advisory(context,
                                                force_deterministic=True)

        if path == "/v1/validation/run":
            return {"generated_at": NOW.isoformat(),
                    "tally": {"PASS": 16, "WARN": 0, "FAIL": 0, "SKIP": 0},
                    "checks": [{"suite": "geo",
                                "metric": "Road graph scale and connectivity",
                                "status": "PASS", "value": "1,607,796 nodes",
                                "tolerance": ">100,000 nodes",
                                "notes": "National extract."}
                               for _ in range(16)]}

        if path == "/v1/validation/forecasts":
            import math as _math
            from coldproof_sa.lib.store import ColdProofStore
            db = getattr(self, "_fcdb", None)
            if db is None:
                db = ColdProofStore(":memory:")
                base = NOW - timedelta(hours=6)
                for i in range(40):
                    made = base + timedelta(minutes=5 * i)
                    elapsed = i * 5 / 60.0
                    now_c = 27.0 + (5.0 - 27.0) * _math.exp(-0.55 * elapsed)
                    truth = 27.0 + (5.0 - 27.0) * _math.exp(-0.55 * (elapsed + 0.5))
                    db.record_reading("JOZ-FRIDGE-03",
                                      (made + timedelta(minutes=30)).isoformat(),
                                      truth + (0.3 if i % 2 else -0.2), "hardware")
                    db.record_forecast("JOZ-FRIDGE-03", 0.5, truth,
                                       lower_c=truth - 1.1, upper_c=truth + 1.1,
                                       start_c=now_c, ambient_c=27.0,
                                       k_used=0.55, field_calibrated=True,
                                       made_at=made.isoformat())
                db.score_due_forecasts(now=NOW.isoformat())
                self._fcdb = db
            asset = params.get("asset_id") or None
            regime = params.get("regime", "excursion")
            hw = params.get("hardware_only", True)
            hw = hw if isinstance(hw, bool) else str(hw).lower() not in ("false", "0")
            wanted = None if regime in ("all", "", None) else regime
            return {"metrics": db.forecast_metrics(asset_id=asset,
                                                   hardware_only=hw,
                                                   regime=wanted),
                    "by_regime": {n: db.forecast_metrics(asset_id=asset,
                                                         hardware_only=hw,
                                                         regime=n)
                                  for n in ("excursion", "steady")},
                    "by_horizon": {"0.5": db.forecast_metrics(
                        asset_id=asset, hardware_only=hw, regime=wanted,
                        horizon_hours=0.5)},
                    "pending": db.pending_forecasts(asset),
                    "expired": db.expired_forecasts(asset),
                    # Built from the REAL store, so the integrity banner is
                    # rendered against the shape the backend actually returns.
                    # The fixture below deliberately plants a future-dated
                    # reading, because the banner not appearing when the data
                    # is clean is as important as it appearing when it is not.
                    "data_integrity": {
                        "future_dated_readings": db.future_dated_readings(),
                        "scores_from_future_readings":
                            db.scores_from_future_dated_readings(),
                    },
                    "recent": db.scored_forecasts(asset_id=asset, limit=100),
                    "how_this_works": "Predictions are written down first."}

        if path == "/v1/validation/markdown":
            return {"markdown": "# Validation\n\n16 PASS / 0 FAIL."}

        if path == "/v1/assets":
            return {"count": 0, "assets": []}

        if path == "/v1/assets/fit":
            return {"asset_id": body.get("asset_id"), "measured_k_per_hour": 0.55,
                    "k_per_hour": 0.57, "previous_k_per_hour": 0.80,
                    "k_uncertainty_pct": 9.1, "r_squared": 0.982,
                    "accepted": True,
                    "confidence_note": "Two real episodes recorded.",
                    "interpretation": "This appliance warms faster than assumed."}

        if path == "/v1/twins/calibrate":
            return {"asset_id": body.get("asset_id"), "outcomes": [],
                    "note": "No new episodes."}

        raise _HTTPError(404)


class _Timeout(Exception):
    pass


class _HTTPError(Exception):
    def __init__(self, status):
        super().__init__("HTTP %d" % status)
        self.status = status


class _Response:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status
        self.text = str(payload)[:500]

    @property
    def content(self) -> bytes:
        """Raw body, for the endpoints that do not answer in JSON. A handler
        that already returned bytes is passed straight through, which is what
        the certificate PDF does."""
        if isinstance(self._payload, (bytes, bytearray)):
            return bytes(self._payload)
        return json.dumps(self._payload, default=str).encode("utf-8")

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise _HTTPError(self.status_code)


def install(backend: FakeBackend):
    """Replace `requests` with something that answers from `backend`."""
    module = types.ModuleType("requests")

    # The inheritance matters. Real requests makes Timeout, ConnectionError and
    # HTTPError all subclasses of RequestException, and the dashboard catches
    # the base class. A stub with independent exception classes lets failures
    # escape uncaught, which tests the harness rather than the product.
    class RequestException(Exception):
        pass

    class Timeout(RequestException):
        pass

    class ConnectionError_(RequestException):
        pass

    class HTTPError(RequestException):
        pass

    module.Timeout = Timeout
    module.ConnectionError = ConnectionError_
    module.ConnectionTimeout = Timeout
    module.ReadTimeout = Timeout
    module.RequestException = RequestException
    module.HTTPError = HTTPError
    exceptions = types.ModuleType("requests.exceptions")
    exceptions.Timeout = Timeout
    exceptions.ConnectionError = ConnectionError_
    exceptions.RequestException = RequestException
    exceptions.HTTPError = HTTPError
    exceptions.ReadTimeout = Timeout
    module.exceptions = exceptions

    def _call(method, url, params=None, json=None, timeout=None, **kw):
        path = url.split("://", 1)[-1]
        path = path[path.index("/"):] if "/" in path else "/"
        if "?" in path:
            path = path.split("?", 1)[0]
        try:
            payload = backend.handle(method, path, params or {}, json or {})
        except _Timeout as exc:
            raise Timeout(str(exc))
        except _HTTPError as exc:
            return _Response({"detail": str(exc)}, status=exc.status)
        return _Response(payload)

    module.get = lambda url, **kw: _call("GET", url, **kw)
    module.post = lambda url, **kw: _call("POST", url, **kw)
    module.put = lambda url, **kw: _call("PUT", url, **kw)
    module.delete = lambda url, **kw: _call("DELETE", url, **kw)

    class Session:
        get = staticmethod(module.get)
        post = staticmethod(module.post)
        delete = staticmethod(module.delete)

    module.Session = Session
    sys.modules["requests"] = module
    sys.modules["requests.exceptions"] = exceptions
    return module
