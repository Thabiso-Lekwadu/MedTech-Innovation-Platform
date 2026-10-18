"""Deployment reference place: the one facility an installation monitors.

ColdProof SA is configured per hospital (or clinic, or depot). Hospital A's
installation must never show hospital B's stock, but A can send stock to any
facility in the country.

Examples say what should happen; the property tests (seeded, thousands of
generated cases) say what must never happen:

  * a caller never sees an appliance, twin, consignment or vehicle that does
    not belong to the monitored facility, through a list, a detail URL or a
    parameter, while every facility in the country stays reachable for
    routes, destinations and weather;
  * changing the reference place never leaves the old facility's stock
    behind: not in any answer, not in the caches, not in the simulated feed.

The service runs against `scope_world` (synthetic facilities, a generated SAWS
fixture, offline weather): deterministic, no network.
"""
from __future__ import annotations

import random

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from scope_world import CITIES, build_world, haversine_km, start_service, stop_service  # noqa: E402

SEED = 20261006


@pytest.fixture(scope="module")
def world():
    return build_world(seed=11)


@pytest.fixture()
def api(tmp_path, monkeypatch, world):
    client = start_service(tmp_path, monkeypatch, world)
    yield client
    stop_service(client)


def _hub(world, city):
    lon, lat = CITIES[city]
    return min((f for f in world["facilities"] if f["kind"] in ("clinic", "hospital", "depot")),
               key=lambda f: haversine_km(lon, lat, f["lon"], f["lat"]))


def _hubs(world):
    return [f for f in world["facilities"] if f["kind"] in ("clinic", "hospital", "depot")]


def _set(api, fid):
    r = api.post("/v1/deployment/reference", json={"facility_id": fid, "set_by": "admin"})
    assert r.status_code == 200, r.text
    return r.json()


def _populate(api, world, rng, appliances=60, consignments=50, hubs_only=None):
    """Appliances and consignments all over the country, made BEFORE any
    reference place exists (the unscoped service accepts them). Appliances are
    concentrated on a few hubs so each reference has some of its own."""
    assert api.get("/v1/deployment/reference").json()["configured"] is False
    pool = hubs_only or [f["facility_id"] for f in rng.sample(_hubs(world), 8)]
    fac = [f["facility_id"] for f in world["facilities"]]
    assets = {}
    for i in range(appliances):
        fid = rng.choice(pool)
        aid = f"A{i:03d}"
        r = api.post("/v1/assets", json={"asset_id": aid, "facility_id": fid,
                                         "kind": "domestic_refrigerator",
                                         "products": ["hexavalent_dtp_hepb_hib_ipv"]})
        assert r.status_code == 200, r.text
        assets[aid] = fid
    cons = {}
    for i in range(consignments):
        o = rng.choice(pool) if rng.random() < 0.6 else rng.choice(fac)
        d = rng.choice([x for x in fac if x != o])
        if rng.random() < 0.3:
            o, d = d, o
        cid = f"C{i:03d}"
        r = api.post("/v1/consignments", json={"consignment_id": cid, "origin_id": o,
                                               "destination_id": d, "doses": 10})
        assert r.status_code == 200, r.text
        cons[cid] = (o, d)
        if rng.random() < 0.5:
            vid = f"VAN-{i:03d}"
            api.post(f"/v1/consignments/{cid}/vehicle", json={"vehicle_id": vid})
            f = rng.choice(world["facilities"])
            api.post("/v1/fleet/position", json={"asset_id": vid, "lat": f["lat"], "lon": f["lon"]})
    return pool, assets, cons


# ---------------------------------------------------------------------------
# Examples
# ---------------------------------------------------------------------------
def test_unset_reference_shows_everything_and_says_so(api, world):
    h = api.get("/health").json()
    assert h["reference_place"] is None
    assert any("No reference place" in d for d in h["degraded"])


def test_reference_is_the_monitored_facility_and_registry_stays_national(api, world):
    ref = _hub(world, "Kimberley")
    out = _set(api, ref["facility_id"])
    assert out["reference"]["facility_id"] == ref["facility_id"]
    got = api.get("/v1/facilities", params={"limit": 5000}).json()["facilities"]
    assert len(got) == len(world["facilities"])              # every facility is a destination
    body = api.get("/v1/deployment/reference").json()
    assert body["configured"] and "Kimberley" in body["reference"]["saws_areas"]
    assert body["history"][0]["set_by"] == "admin"


def test_reference_must_be_clinic_hospital_or_depot(api, world):
    pharmacy = next(f for f in world["facilities"] if f["kind"] == "pharmacy")
    assert api.post("/v1/deployment/reference", json={"facility_id": pharmacy["facility_id"]}).status_code == 422
    assert api.post("/v1/deployment/reference", json={"facility_id": "NOPE"}).status_code == 404


def test_appliances_are_registered_only_at_the_monitored_facility(api, world):
    ref, other = _hub(world, "Kimberley"), _hub(world, "Polokwane")
    _set(api, ref["facility_id"])
    body = {"kind": "domestic_refrigerator", "products": ["hexavalent_dtp_hepb_hib_ipv"]}
    ok = api.post("/v1/assets", json={**body, "asset_id": "OURS-1", "facility_id": ref["facility_id"]})
    assert ok.status_code == 200
    no = api.post("/v1/assets", json={**body, "asset_id": "THEIRS-1", "facility_id": other["facility_id"]})
    assert no.status_code == 422 and "monitors" in no.json()["detail"]


def test_consignments_go_anywhere_in_the_country_but_must_involve_us(api, world):
    ref, other = _hub(world, "Kimberley"), _hub(world, "Polokwane")
    third = next(f for f in _hubs(world) if f["facility_id"] not in (ref["facility_id"], other["facility_id"]))
    _set(api, ref["facility_id"])
    out = api.post("/v1/consignments", json={"consignment_id": "OUT-1", "origin_id": ref["facility_id"],
                                             "destination_id": other["facility_id"], "doses": 5})
    assert out.status_code == 200                              # another province: allowed
    inc = api.post("/v1/consignments", json={"consignment_id": "IN-1", "origin_id": third["facility_id"],
                                             "destination_id": ref["facility_id"], "doses": 5})
    assert inc.status_code == 200                              # incoming: allowed
    no = api.post("/v1/consignments", json={"consignment_id": "X-1", "origin_id": other["facility_id"],
                                            "destination_id": third["facility_id"], "doses": 5})
    assert no.status_code == 422
    trip = api.post("/v1/trip/evaluate", json={"origin_id": ref["facility_id"],
                                               "destination_id": other["facility_id"], "use_warnings": False})
    assert trip.status_code == 200


def test_demo_estate_is_the_monitored_facility(api, world):
    ref = _hub(world, "Polokwane")
    _set(api, ref["facility_id"])
    created = api.post("/v1/demo/estate").json()["created"]
    assert created and all(a.startswith(ref["facility_id"] + "-DEMO-") for a in created)
    for a in api.get("/v1/assets").json()["assets"]:
        assert a["facility_id"] == ref["facility_id"]
    centre = api.get("/v1/map/centre").json()
    assert (centre["lon"], centre["lat"]) == (ref["lon"], ref["lat"])


# ---------------------------------------------------------------------------
# Properties: never another facility's stock, through any door
# ---------------------------------------------------------------------------
ASSET_ROUTES = ["/v1/assets/{a}", "/v1/assets/{a}/history", "/v1/assets/{a}/stock",
                "/v1/twins/{a}", "/v1/twins/{a}/forecast"]
CONSIGNMENT_ROUTES = ["/v1/consignments/{c}", "/v1/consignments/{c}/verify",
                      "/v1/consignments/{c}/en-route"]
FACILITY_ROUTES = ["/v1/weather/facility/{f}", "/v1/facilities/nearest?facility_id={f}",
                   "/v1/weather/warnings?facility_id={f}", "/v1/weather/forecast?facility_id={f}"]


def test_property_another_facilitys_stock_is_never_returned(api, world):
    rng = random.Random(SEED)
    pool, assets, cons = _populate(api, world, rng)
    checks = 0
    for _round in range(14):
        ref = rng.choice(pool)
        _set(api, ref)

        def ours(cid):
            o, d = cons[cid]
            return ref in (o, d)

        # Lists
        for row in api.get("/v1/assets").json()["assets"]:
            assert row["facility_id"] == ref
        for row in api.get("/v1/assets/priority").json()["ranked"]:
            assert assets[row["asset_id"]] == ref
        listed = {row["consignment_id"] for row in api.get("/v1/consignments").json()["consignments"]}
        assert listed == {c for c in cons if ours(c)}
        for row in api.get("/v1/twins").json()["twins"]:
            assert assets.get(row["asset_id"]) == ref
        for row in api.get("/v1/dispatch/candidates", params={"limit": 500}).json().get("candidates", []):
            assert row.get("facility_id") == ref
        our_vans = {f"VAN-{c[1:]}" for c in cons if ours(c)}
        for row in api.get("/v1/fleet").json()["vehicles"]:
            assert row["asset_id"] in our_vans
        checks += 6

        for aid in rng.sample(sorted(assets), 20):
            mine = assets[aid] == ref
            for tpl in ASSET_ROUTES:
                code = api.get(tpl.format(a=aid)).status_code
                if not mine:
                    assert code == 404, (aid, tpl, code)
                else:
                    assert code != 404 or tpl.endswith("forecast"), (aid, tpl, code)
                checks += 1
        for cid in rng.sample(sorted(cons), 20):
            for tpl in CONSIGNMENT_ROUTES:
                code = api.get(tpl.format(c=cid)).status_code
                assert (code == 404) == (not ours(cid)), (cid, tpl, code)
                checks += 1
            vid = f"VAN-{cid[1:]}"
            code = api.get(f"/v1/fleet/{vid}").status_code
            if not ours(cid):
                assert code == 404
            checks += 1
        # Every facility in the country stays usable as a place.
        for fac in rng.sample(world["facilities"], 10):
            for tpl in FACILITY_ROUTES:
                code = api.get(tpl.format(f=fac["facility_id"])).status_code
                assert code == 200, (fac["facility_id"], tpl, code)
                checks += 1
    assert checks >= 1000


def test_property_default_warnings_are_the_monitored_facilitys(api, world):
    rng = random.Random(SEED + 1)
    checked = 0
    for _ in range(30):
        ref = rng.choice(_hubs(world))
        _set(api, ref["facility_id"])
        town = world["town_of"][ref["facility_id"]]
        body = api.get("/v1/weather/warnings").json()
        assert body["scope"] == "reference"
        for w in body["warnings"]:
            assert w["area"] == town, (w["area"], town)
            checked += 1
        shown = {w["id"] for w in body["warnings"]}
        for w in api.backend.ww.current_set(api.backend._warnings_feed()[0]):
            if w.get("area") == town:
                assert w["id"] in shown
    assert checked > 0


def test_property_changing_place_leaves_nothing_behind(api, world):
    rng = random.Random(SEED + 2)
    a_ref, b_ref = _hub(world, "Kimberley"), _hub(world, "Polokwane")
    pool, assets, cons = _populate(api, world, rng, appliances=40, consignments=40,
                                   hubs_only=[a_ref["facility_id"], b_ref["facility_id"]])
    backend = api.backend
    for step in range(8):
        ref = a_ref if step % 2 == 0 else b_ref
        other = b_ref if ref is a_ref else a_ref
        _set(api, other["facility_id"])
        api.post("/v1/demo/estate")
        api.post("/v1/simulator/start", json={"interval_s": 60})
        api.post("/v1/trip/evaluate", json={"origin_id": other["facility_id"],
                                            "destination_id": ref["facility_id"], "use_warnings": False})
        backend._ambient_cached(other["facility_id"])
        assert backend._AMBIENT_CACHE or backend._ambient_field_cache

        out = _set(api, ref["facility_id"])
        assert not backend._AMBIENT_CACHE and not backend._ambient_field_cache
        assert not backend.FEED.running and not backend.FEED.sims
        assert out["previous"]["facility_id"] == other["facility_id"]
        for row in api.get("/v1/assets").json()["assets"]:
            assert row["facility_id"] == ref["facility_id"]
            assert not row["asset_id"].startswith(other["facility_id"] + "-DEMO-")
        for row in api.get("/v1/consignments").json()["consignments"]:
            assert ref["facility_id"] in (row["origin_id"], row["destination_id"])
        assert api.get("/v1/simulator").json()["appliances"] == []
