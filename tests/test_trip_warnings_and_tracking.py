"""The journey simulator with SAWS warnings for a chosen day and the road
estimate, consignments en route, and old-vs-new comparisons at the service.

Runs against `scope_world` (synthetic city, generated SAWS fixture, offline
weather), so it is deterministic and needs no network.
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from scope_world import CITIES, build_world, haversine_km, start_service, stop_service  # noqa: E402


def _kimberley_world():
    w = build_world(seed=3, per_city=25, scattered=40)
    # One known heat wave over Kimberley, starting tomorrow 06:00 SAST and
    # running 30 hours, and one disruptive-snow warning for the day after.
    local = timezone(timedelta(hours=2))
    now = datetime.now(local)
    tomorrow = (now + timedelta(days=1)).replace(hour=6, minute=0, second=0, microsecond=0)
    hours = (tomorrow - now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
             .astimezone(local)).total_seconds() / 3600.0
    w["warnings"]["result"] = [
        {"id": 1, "sent": "-1h", "messageType": "Alert", "event": "Heat Wave",
         "alertType": "Warning Level 4", "certainty": "Likely", "description": "Hot.",
         "instruction": "Keep cool.", "startTime": f"+{hours:.0f}h", "expires": f"+{hours + 30:.0f}h",
         "urgency": "Future", "affectedAreas": [{"province": "NC", "area": "Kimberley"}]},
        {"id": 2, "sent": "-1h", "messageType": "Alert", "event": "Heat Wave",
         "alertType": "Warning Level 4", "certainty": "Likely", "description": "Hot elsewhere.",
         "instruction": "x", "startTime": "-2h", "expires": "+300h",
         "urgency": "Immediate", "affectedAreas": [{"province": "LP", "area": "Polokwane"}]},
    ]
    w["tomorrow"] = tomorrow.date().isoformat()
    return w


@pytest.fixture()
def kim(tmp_path, monkeypatch):
    world = _kimberley_world()
    client = start_service(tmp_path, monkeypatch, world)
    lon, lat = CITIES["Kimberley"]
    hubs = sorted((f for f in world["facilities"] if f["kind"] in ("clinic", "hospital", "depot")
                   and haversine_km(lon, lat, f["lon"], f["lat"]) <= 25),
                  key=lambda f: haversine_km(lon, lat, f["lon"], f["lat"]))
    ref = hubs[0]
    r = client.post("/v1/deployment/reference", json={"facility_id": ref["facility_id"],
                                                      "city_label": "Kimberley"})
    assert r.status_code == 200, r.text
    client.world, client.ref, client.hubs = world, ref, hubs
    yield client
    stop_service(client)


def _trip(api, **extra):
    o, d = api.hubs[0]["facility_id"], api.hubs[-1]["facility_id"]
    body = {"origin_id": o, "destination_id": d, "idle_hours": 0.5, "active_cooling": True,
            "products": [{"product": "hexavalent_dtp_hepb_hib_ipv", "doses": 100}]}
    body.update(extra)
    r = api.post("/v1/trip/evaluate", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_forecast_for_tomorrow_shows_the_monitored_facilitys_heat_wave_only(kim):
    body = kim.get("/v1/weather/warnings", params={"date": kim.world["tomorrow"]}).json()
    assert body["scope"] == "reference"
    assert [w["event"] for w in body["warnings"]] == ["Heat Wave"]
    assert body["warnings"][0]["area"] == "Kimberley"
    assert body["day"]["state"] == "issued"
    today = datetime.now(timezone(timedelta(hours=2))).date().isoformat()
    assert kim.get("/v1/weather/warnings", params={"date": today}).json()["count"] == 0
    far = (datetime.now(timezone(timedelta(hours=2))) + timedelta(days=14)).date().isoformat()
    assert kim.get("/v1/weather/warnings", params={"date": far}).json()["day"]["state"] == "none_issued_yet"


def test_trip_on_a_warned_day_is_hotter_and_says_why(kim):
    calm = _trip(kim)                                       # today: no city warning
    hot = _trip(kim, date=kim.world["tomorrow"], depart_hour=10)
    assert [w["event"] for w in hot["warnings_applied"]] == ["Heat Wave"]
    assert hot["journey"]["simulated_ambient_c"] == pytest.approx(
        hot["journey"]["forecast_ambient_c"] + 10.0, abs=0.01)
    assert hot["peak_temp_c"] >= calm["peak_temp_c"]
    reasons = " ".join(hot["lines"][0]["reasons"])
    assert "Heat Wave" in reasons and "Road quality estimate (from map data)" in reasons
    assert hot["warnings_day"]["state"] == "issued"


def test_road_estimate_is_reported_and_labelled(kim):
    trip = _trip(kim)
    rq = trip["road_quality"]
    assert rq["label"] == "Road quality estimate (from map data)"
    assert 0 <= rq["score"] <= 100 and 0 <= rq["confidence"] <= 1
    assert rq["effect"]["extra_stop_hours"] >= 0


def test_old_vs_new_service_trip_evaluation(kim):
    """With the road estimate and warnings off, the service gives exactly the
    old numbers. With the road estimate on, the only difference is the extra
    stopped time it adds, so arrival and peak can only move by that."""
    rng = random.Random(4)
    hubs = kim.hubs
    for _ in range(12):
        a, b = rng.sample(hubs, 2)
        base = {"origin_id": a["facility_id"], "destination_id": b["facility_id"],
                "idle_hours": rng.choice([0.0, 0.5, 2.0]), "ambient_c": rng.uniform(15, 42),
                "active_cooling": rng.random() < 0.7}
        old = kim.post("/v1/trip/evaluate", json={**base, "road_quality": False,
                                                  "use_warnings": False}).json()
        new = kim.post("/v1/trip/evaluate", json={**base, "use_warnings": False}).json()
        extra = new["road_quality"]["effect"]["extra_stop_hours"]
        assert new["journey"]["simulated_stop_hours"] == pytest.approx(base["idle_hours"] + extra, abs=1e-3)
        assert old["journey"]["simulated_stop_hours"] == pytest.approx(base["idle_hours"], abs=1e-9)
        if extra == 0:
            assert new["peak_temp_c"] == old["peak_temp_c"]
        else:
            # More stopped time in heat never cools the load.
            if base["ambient_c"] >= 18:
                assert new["peak_temp_c"] >= old["peak_temp_c"]


def test_consignment_en_route_states_and_places(kim):
    o, d = kim.hubs[0], kim.hubs[-1]
    assert kim.post("/v1/consignments", json={"consignment_id": "CR1", "origin_id": o["facility_id"],
                                              "destination_id": d["facility_id"], "doses": 5}).status_code == 200
    assert kim.get("/v1/consignments/CR1/en-route").json()["state"] == "no_vehicle_assigned"
    assert kim.post("/v1/consignments/CR1/vehicle", json={"vehicle_id": "VAN-1"}).status_code == 200
    assert kim.get("/v1/consignments/CR1/en-route").json()["state"] == "no_tracker_data"
    now = datetime.now(timezone.utc).timestamp()
    for i, f in enumerate([o, d]):
        r = kim.post("/v1/fleet/position", json={"asset_id": "VAN-1", "lat": f["lat"], "lon": f["lon"],
                                                 "timestamp": now + 60 * i})
        assert r.status_code == 200, r.text
    far = kim.world["facilities"][-1]
    kim.post("/v1/fleet/position", json={"asset_id": "VAN-1", "lat": far["lat"], "lon": far["lon"],
                                         "timestamp": now + 600})
    out = kim.get("/v1/consignments/CR1/en-route", params={"date": kim.world["tomorrow"]}).json()
    assert out["state"] == "tracked"
    # The whole journey is shown, wherever it goes: it is our consignment.
    assert out["fixes_outside_scope"] == 0 and out["fixes_used"] == 3
    assert any(s["label"] == far["name"] for s in out["stretches"])
    assert any(w["area"] == "Kimberley" for s in out["stretches"] for w in s["warnings"])


def test_old_vs_new_region_lookup(kim):
    """The facility lookup is unchanged from before scoping: national, for
    every reference place. What the reference place changes is whose stock is
    shown (tests/test_deployment_scope.py)."""
    rng = random.Random(8)
    world = kim.world
    old = {f["facility_id"] for f in world["facilities"]}
    for _ in range(20):
        ref = rng.choice([f for f in world["facilities"] if f["kind"] in ("clinic", "hospital", "depot")])
        kim.post("/v1/deployment/reference", json={"facility_id": ref["facility_id"]})
        new = {f["facility_id"] for f in kim.get("/v1/facilities", params={"limit": 5000}).json()["facilities"]}
        assert new == old
