"""The service token in front of the FastAPI service (platform build).

Before this, SECURITY_AND_COMPLIANCE.md listed "no authentication on the
service" and "CORS open to every origin" as open gaps. These tests pin the
fix: with a token set, nothing but /health answers without it, and a field
device's ingest token opens the ingest routes and nothing else.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

from fastapi.testclient import TestClient  # noqa: E402

SERVICE = "svc-test-token-0123456789"
INGEST = "ingest-test-token-0123456789"


@pytest.fixture()
def api(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    mp = pytest.MonkeyPatch()
    mp.setenv("COLDPROOF_DATA_DIR", str(data))
    mp.setenv("COLDPROOF_DB", str(data / "coldproof.sqlite3"))
    mp.setenv("COLDPROOF_AUTOCAL", "0")
    mp.setenv("COLDPROOF_FORECAST", "0")
    mp.delenv("COLDPROOF_AUTOREGISTER", raising=False)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    store_module = importlib.import_module("coldproof_sa.lib.store")
    store_module.reset_store()
    sys.modules.pop("app.backend", None)
    backend = importlib.import_module("app.backend")
    with TestClient(backend.app) as client:
        client.mp = mp
        yield client
    store_module.reset_store()
    sys.modules.pop("app.backend", None)
    mp.undo()


def test_open_mode_is_reported_as_degraded(api):
    h = api.get("/health").json()
    assert h["service_auth"] == "open"
    assert any("COLDPROOF_SERVICE_TOKEN" in note for note in h["degraded"])


def test_without_a_token_the_service_refuses_unless_open_mode_was_chosen(api):
    api.mp.delenv("COLDPROOF_SERVICE_TOKEN", raising=False)
    api.mp.delenv("COLDPROOF_ALLOW_OPEN_SERVICE", raising=False)
    assert api.get("/health").status_code == 200
    for path in ("/v1/assets", "/v1/consignments", "/docs"):
        r = api.get(path)
        assert r.status_code == 503 and "COLDPROOF_SERVICE_TOKEN" in r.json()["detail"], path
    api.mp.setenv("COLDPROOF_ALLOW_OPEN_SERVICE", "1")
    assert api.get("/v1/assets").status_code == 200


def test_with_a_token_every_route_but_health_refuses_an_anonymous_call(api):
    api.mp.setenv("COLDPROOF_SERVICE_TOKEN", SERVICE)
    assert api.get("/health").status_code == 200
    assert api.get("/health").json()["service_auth"] == "token"
    for path in ("/", "/v1/assets", "/v1/consignments", "/v1/ai/status",
                 "/v1/system/credentials", "/docs", "/openapi.json"):
        r = api.get(path)
        assert r.status_code == 401, path
    assert api.post("/v1/demo/estate").status_code == 401


def test_the_service_token_opens_the_service(api):
    api.mp.setenv("COLDPROOF_SERVICE_TOKEN", SERVICE)
    ok = api.get("/v1/assets", headers={"Authorization": f"Bearer {SERVICE}"})
    assert ok.status_code == 200
    alt = api.get("/v1/assets", headers={"X-ColdProof-Token": SERVICE})
    assert alt.status_code == 200
    bad = api.get("/v1/assets", headers={"Authorization": "Bearer wrong"})
    assert bad.status_code == 401


def test_the_ingest_token_opens_ingest_and_nothing_else(api):
    api.mp.setenv("COLDPROOF_SERVICE_TOKEN", SERVICE)
    api.mp.setenv("COLDPROOF_INGEST_TOKEN", INGEST)
    hdr = {"Authorization": f"Bearer {INGEST}"}
    # Past the gate: whatever the route decides about the body, it is not 401.
    r = api.post("/v1/telemetry/incoming", json={}, headers=hdr)
    assert r.status_code != 401
    assert api.get("/v1/assets", headers=hdr).status_code == 401
    assert api.post("/v1/demo/estate", headers=hdr).status_code == 401


def test_no_cross_origin_access_by_default(api):
    r = api.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


def test_a_phone_tracker_may_send_the_ingest_token_in_the_query(api):
    api.mp.setenv("COLDPROOF_SERVICE_TOKEN", SERVICE)
    api.mp.setenv("COLDPROOF_INGEST_TOKEN", INGEST)
    q = {"id": "phone-1", "lat": -26.2, "lon": 28.0}
    assert api.get("/v1/telematics/incoming", params=q).status_code == 401
    assert api.get("/v1/telematics/incoming", params={**q, "token": INGEST}).status_code != 401
    # The service token is never accepted in a query string, and nothing else
    # takes a query token at all.
    assert api.get("/v1/telematics/incoming", params={**q, "token": SERVICE}).status_code == 401
    assert api.get("/v1/assets", params={"token": INGEST}).status_code == 401
