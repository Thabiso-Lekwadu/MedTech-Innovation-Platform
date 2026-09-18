"""The FastAPI service, driven through its own HTTP interface.

Every other module tests the library the service is built on. These tests go
through `app.backend` itself, because the defects they cover lived in the
endpoint code and nowhere else:

  * a wrong receiving key was accepted, stored, marked the certificate final
    and then read back as INVALID, locking the real receiver out for good;
  * any facility could confirm a delivery addressed to another one;
  * sealing a chain a second time replaced the issued certificate, wiping a
    confirmed delivery's countersignature;
  * a certificate whose entries had been edited still reported a valid seal;
  * a reading for an unregistered asset id created a phantom appliance;
  * origin == destination was routed, planned and certified as a trip.

The service is imported against a throwaway data directory: the seed facility
registry, no road graph, and a fresh SQLite store, so nothing here reads or
writes the working copy's data.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ORIGIN, DEST, OTHER = "DEP-KZN-01", "CLIN-KZN-01", "CLIN-LP-01"


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    data = tmp_path_factory.mktemp("api_data")
    mp = pytest.MonkeyPatch()
    mp.setenv("COLDPROOF_DATA_DIR", str(data))
    mp.setenv("COLDPROOF_DB", str(data / "coldproof.sqlite3"))
    mp.setenv("COLDPROOF_AUTOCAL", "0")
    mp.setenv("COLDPROOF_FORECAST", "0")
    mp.delenv("COLDPROOF_AUTOREGISTER", raising=False)
    mp.delenv("COLDPROOF_SIGNING_KEY", raising=False)
    for name in ("COLDPROOF_RECEIVER_KEY_CLIN_KZN_01",
                 "COLDPROOF_RECEIVER_KEY_CLIN_LP_01"):
        mp.delenv(name, raising=False)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    store_module = importlib.import_module("coldproof_sa.lib.store")
    store_module.reset_store()
    sys.modules.pop("app.backend", None)
    backend = importlib.import_module("app.backend")
    with TestClient(backend.app) as client:
        client.backend = backend
        yield client
    store_module.reset_store()
    sys.modules.pop("app.backend", None)
    mp.undo()


def _sealed(api, cid: str) -> dict:
    r = api.post("/v1/consignments", json={
        "consignment_id": cid, "origin_id": ORIGIN, "destination_id": DEST,
        "doses": 100, "handler_ref": "S1"})
    assert r.status_code == 200, r.text
    r = api.post(f"/v1/consignments/{cid}/seal", params={"facility_id": DEST})
    assert r.status_code == 200, r.text
    return r.json()["certificate"]


# --- the two-party seal ----------------------------------------------------
def test_a_wrong_receiving_key_is_refused_and_nothing_is_stored(api):
    _sealed(api, "API-WRONGKEY")
    r = api.post("/v1/consignments/API-WRONGKEY/confirm",
                 json={"facility_id": DEST, "key": "not-the-clinic-key"})
    assert r.status_code == 403
    v = api.get("/v1/consignments/API-WRONGKEY/verify").json()
    assert v["state"] == "provisional"
    assert v["receipt_valid"] is None
    # ...and the real receiver can still confirm afterwards.
    r = api.post("/v1/consignments/API-WRONGKEY/confirm",
                 json={"facility_id": DEST})
    assert r.status_code == 200, r.text
    assert r.json()["receipt_valid"] is True


def test_only_the_destination_can_confirm_delivery(api):
    _sealed(api, "API-WRONGSITE")
    r = api.post("/v1/consignments/API-WRONGSITE/confirm",
                 json={"facility_id": OTHER})
    assert r.status_code == 403
    assert api.get("/v1/consignments/API-WRONGSITE/verify").json()["state"] \
        == "provisional"


def test_a_configured_receiver_key_must_be_entered(api, monkeypatch):
    _sealed(api, "API-CONFKEY")
    monkeypatch.setenv("COLDPROOF_RECEIVER_KEY_CLIN_KZN_01", "clinic-secret")
    r = api.post("/v1/consignments/API-CONFKEY/confirm",
                 json={"facility_id": DEST})
    assert r.status_code == 401
    r = api.post("/v1/consignments/API-CONFKEY/confirm",
                 json={"facility_id": DEST, "key": "clinic-secret"})
    assert r.status_code == 200, r.text
    assert api.get("/v1/consignments/API-CONFKEY/verify").json()["receipt_valid"] is True


def test_a_confirmed_delivery_cannot_be_confirmed_again(api):
    _sealed(api, "API-TWICE")
    assert api.post("/v1/consignments/API-TWICE/confirm",
                    json={"facility_id": DEST}).status_code == 200
    assert api.post("/v1/consignments/API-TWICE/confirm",
                    json={"facility_id": DEST}).status_code == 409


def test_a_chain_is_sealed_once(api):
    _sealed(api, "API-RESEAL")
    api.post("/v1/consignments/API-RESEAL/confirm", json={"facility_id": DEST})
    r = api.post("/v1/consignments/API-RESEAL/seal", params={"facility_id": DEST})
    assert r.status_code == 409
    v = api.get("/v1/consignments/API-RESEAL/verify").json()
    assert v["state"] == "final" and v["receipt_valid"] is True


def test_an_unknown_event_type_is_refused(api):
    api.post("/v1/consignments", json={
        "consignment_id": "API-EVENT", "origin_id": ORIGIN,
        "destination_id": DEST})
    r = api.post("/v1/consignments/API-EVENT/event",
                 params={"event_type": "dispatch"}, json={})
    assert r.status_code == 400
    r = api.post("/v1/consignments/API-EVENT/event",
                 params={"event_type": "excursion"}, json={"note": "door"})
    assert r.status_code == 200


def test_edited_entries_break_the_seal(api):
    from coldproof_sa.lib.custody_record import CustodyChain
    cert = _sealed(api, "API-EDIT")
    key = api.backend._DEMO_KEY
    assert CustodyChain.verify_seal(cert, key) is True
    forged = dict(cert, entries=[dict(e) for e in cert["entries"]])
    forged["entries"][0] = dict(forged["entries"][0],
                                payload={**forged["entries"][0]["payload"],
                                         "doses": 999999})
    assert CustodyChain.verify_seal(forged, key) is False


# --- ingest and routing guards ---------------------------------------------
def test_an_unregistered_asset_is_stored_not_invented(api):
    r = api.post("/v1/telemetry/incoming",
                 json={"asset_id": "TYPO-FRIDGE", "temperature": 5.0,
                       "probe_origin": "hardware"})
    assert r.status_code == 202
    assert r.json()["registered"] is False and r.json()["stored"] is True
    ids = [a["asset_id"] for a in api.get("/v1/assets").json()["assets"]]
    assert "TYPO-FRIDGE" not in ids
    # Registering it attaches what was kept.
    r = api.post("/v1/assets", json={"asset_id": "TYPO-FRIDGE",
                                     "facility_id": DEST, "product": "bcg"})
    assert r.status_code == 200, r.text
    assert r.json()["readings_replayed_from_store"] == 1


def test_a_registered_appliance_has_a_twin(api):
    api.post("/v1/assets", json={"asset_id": "API-TWIN", "facility_id": DEST})
    ids = [t["asset_id"] for t in api.get("/v1/twins").json()["twins"]]
    assert "API-TWIN" in ids


@pytest.mark.parametrize("call", [
    ("post", "/v1/trip/evaluate", {"json": {"origin_id": ORIGIN, "destination_id": ORIGIN}}),
    ("post", "/v1/trip/departure-windows", {"json": {"origin_id": ORIGIN, "destination_id": ORIGIN}}),
    ("post", "/v1/consignments", {"json": {"consignment_id": "API-SAME",
                                           "origin_id": ORIGIN, "destination_id": ORIGIN}}),
])
def test_origin_and_destination_must_differ(api, call):
    method, path, kwargs = call
    assert getattr(api, method)(path, **kwargs).status_code == 400


def test_health_does_not_publish_local_paths(api):
    body = api.get("/health").json()
    boundary_source = str((body.get("boundary") or {}).get("source", ""))
    assert "/" not in boundary_source and "\\" not in boundary_source


# --- SAWS weather warnings, through the service ------------------------------
# Driven by the simulated fixture, which is in the exact AfriGIS response shape.
# Live credentials are not needed and are never used here.
SAWS_FIXTURE = str(ROOT / "data" / "01_raw" / "weather" / "saws_warnings_sample.json")


@pytest.fixture
def saws_fixture(api, monkeypatch):
    for name in ("SAWS_CLIENT_ID", "SAWS_CLIENT_SECRET", "SAWS_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(api.backend.saws, "_from_credentials_file",
                        lambda: ({}, ""))
    monkeypatch.setenv("SAWS_WARNINGS_FIXTURE", SAWS_FIXTURE)
    api.backend._WARNINGS.update({"records": {}, "fetched_at": 0.0,
                                  "last_request": None})
    yield api
    api.backend._WARNINGS.update({"records": {}, "fetched_at": 0.0,
                                  "last_request": None})


def test_without_credentials_or_fixture_no_warning_is_invented(api, monkeypatch):
    for name in ("SAWS_CLIENT_ID", "SAWS_CLIENT_SECRET", "SAWS_API_KEY",
                 "SAWS_WARNINGS_FIXTURE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(api.backend.saws, "_from_credentials_file",
                        lambda: ({}, ""))
    body = api.get("/v1/weather/warnings").json()
    assert body["available"] is False and body["warnings"] == []


def test_the_feed_is_reduced_to_what_is_in_force(saws_fixture):
    body = saws_fixture.get("/v1/weather/warnings").json()
    assert body["available"] is True and body["simulated"] is True
    ids = [w["id"] for w in body["warnings"]]
    assert 90005 not in ids, "a cancelled warning must not be in force"
    assert ids.count(90001) == 1
    heat = next(w for w in body["warnings"] if w["id"] == 90001)
    assert heat["level"] == 4, "the Update supersedes the Alert"
    assert all(w["simulated"] for w in body["warnings"])


def test_a_facility_sees_only_warnings_naming_its_area(saws_fixture):
    jozini = saws_fixture.get("/v1/weather/warnings",
                              params={"facility_id": "CLIN-KZN-01"}).json()
    assert [w["event"] for w in jozini["warnings"]] == ["Heat Wave"]
    assert jozini["warnings"][0]["match_basis"] == "area"
    durban = saws_fixture.get("/v1/weather/warnings",
                              params={"facility_id": "HOSP-KZN-01"}).json()
    assert durban["warnings"] == []
    wide = saws_fixture.get("/v1/weather/warnings",
                            params={"facility_id": "HOSP-KZN-01",
                                    "include_province": True}).json()
    assert {w["match_basis"] for w in wide["warnings"]} == {"province"}


def test_a_route_collects_warnings_at_both_ends(saws_fixture):
    body = saws_fixture.get("/v1/weather/warnings", params={
        "origin_id": ORIGIN, "destination_id": DEST}).json()
    events = {w["event"] for w in body["warnings"]}
    assert {"Heat Wave", "Disruptive Rain"} <= events
    assert body["scope"] == "route"


def test_history_over_31_days_is_refused(saws_fixture):
    r = saws_fixture.get("/v1/weather/warnings", params={
        "start": "2026-07-01T00:00:00Z", "end": "2026-08-15T00:00:00Z"})
    assert r.status_code == 400


def test_the_planner_scores_each_slot_against_its_own_warnings(saws_fixture):
    r = saws_fixture.post("/v1/trip/plan", json={
        "origin_id": ORIGIN, "destination_id": DEST, "days": 3,
        "slot_hours": 3.0, "product": "hexavalent_dtp_hepb_hib_ipv",
        "doses": 100})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["warnings"]["used"] is True
    assert body["warnings"]["simulated"] is True
    assert body["warnings"]["matched_to_route"] >= 2
    slots = body["slots"]
    assert any(s["not_advised"] for s in slots), "orange rain at the depot"
    assert any(any(w["event"] == "Heat Wave" for w in s["warnings"])
               for s in slots)
    assert any(not s["warnings"] for s in slots), "clean slots exist too"
    assert not slots[0]["not_advised"], "a clean slot is recommended first"


def test_the_planner_can_ignore_warnings(saws_fixture):
    body = saws_fixture.post("/v1/trip/plan", json={
        "origin_id": ORIGIN, "destination_id": DEST, "days": 2,
        "use_warnings": False}).json()
    assert body["warnings"]["used"] is False
    assert all(not s["warnings"] for s in body["slots"])


def test_the_storage_simulation_reports_the_warnings_it_applied(saws_fixture):
    body = saws_fixture.post("/v1/storage/simulate", json={
        "expected_hours": 30.0, "trials": 100, "apply_warnings": True}).json()
    assert body["warnings"]["applied"] is True
    jozini = [r for r in body["results"] if r["facility_id"] == DEST]
    assert jozini and all("warnings" in r for r in jozini)
    assert any(r["warnings"]["ambient_offset_c"] > 0 for r in jozini)
