"""End to end, through the platform AND the real service, as people use it.

The platform's calls to the service go to the real FastAPI app (in process)
running against `tests/scope_world.py`: synthetic facilities around Kimberley
and Polokwane, a generated SAWS fixture, offline weather. Nothing is faked
between the platform and the service, which is what makes these ground truth.

The installation monitors one hospital in Kimberley (Northern Cape) and sends
stock to a clinic in Polokwane (Limpopo), another province:
  1. before set-up, a Manager cannot open the stock tabs;
  2. the Administrator sets the reference place (the Kimberley hospital) on
     the System tab, and gives the Polokwane Manager that clinic as their home
     facility on the Users tab;
  3. a Manager plans the trip for tomorrow, sees that day's SAWS warnings for
     both ends of the route, and the simulated risk;
  4. the Manager raises and seals the consignment (the risk is recorded);
  5. the receiving facility's Manager signs for it with their authenticator
     code; the sealer, a Manager of another facility, and a wrong code are
     all refused.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from django.test import Client

from accounts.models import TrainingAcknowledgement
from audit.models import AuditEvent
from portal.rbac import ADMINISTRATOR, MANAGER, TRAINING_STATEMENT_VERSION

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

from scope_world import CITIES, build_world, haversine_km, start_service, stop_service  # noqa: E402

LOCAL = timezone(timedelta(hours=2))
SECRET = "JBSWY3DPEHPK3PXP"          # what conftest.make_user(mfa=True) enrols


def _code(offset_steps: int = 0) -> str:
    """The current code from the test user's authenticator."""
    from accounts import security
    return security.hotp(security._key(SECRET), security.current_step() + offset_steps)


@pytest.fixture()
def live(tmp_path, monkeypatch, db):
    world = build_world(seed=21, per_city=25, scattered=40)
    now = datetime.now(LOCAL)
    tomorrow = (now + timedelta(days=1)).replace(hour=6, minute=0, second=0, microsecond=0)
    hours = (tomorrow - now.replace(minute=0, second=0, microsecond=0)).total_seconds() / 3600
    world["warnings"]["result"] = [
        {"id": 5, "sent": "-1h", "messageType": "Alert", "event": "Heat Wave",
         "alertType": "Warning Level 4", "certainty": "Likely", "description": "Hot.",
         "instruction": "Keep cool.", "startTime": f"+{hours:.0f}h", "expires": f"+{hours + 30:.0f}h",
         "urgency": "Future", "affectedAreas": [{"province": "NC", "area": "Kimberley"}]},
        {"id": 6, "sent": "-1h", "messageType": "Alert", "event": "Disruptive Snow",
         "alertType": "Warning Level 6", "certainty": "Likely", "description": "Snow.",
         "instruction": "x", "startTime": "-1h", "expires": "+200h", "urgency": "Immediate",
         "affectedAreas": [{"province": "LP", "area": "Polokwane"}]},
    ]
    world["tomorrow"] = tomorrow.date().isoformat()
    service = start_service(tmp_path, monkeypatch, world)

    from portal import backend

    def call(method, path, *, params=None, json=None, timeout=None):
        params = {k: v for k, v in (params or {}).items() if v is not None}
        resp = service.request(method, path, params=params or None, json=json)
        if resp.status_code >= 400:
            detail = resp.json().get("detail", resp.text) if resp.headers.get(
                "content-type", "").startswith("application/json") else resp.text
            raise backend.BackendError(resp.status_code, str(detail))
        return resp.json() if resp.headers.get("content-type", "").startswith("application/json") \
            else resp.content

    monkeypatch.setattr("portal.backend._call", call)
    backend.forget_shared()
    lon, lat = CITIES["Kimberley"]
    hubs = sorted((f for f in world["facilities"] if f["kind"] in ("clinic", "hospital", "depot")
                   and haversine_km(lon, lat, f["lon"], f["lat"]) <= 25),
                  key=lambda f: haversine_km(lon, lat, f["lon"], f["lat"]))
    service.world, service.hubs = world, hubs
    yield service
    backend.forget_shared()
    stop_service(service)


def _client(user, signed_in):
    return signed_in(Client(), user)


def _trained(user):
    for area in ("dispatch", "simulation"):
        TrainingAcknowledgement.objects.create(user=user, area=area,
                                               statement_version=TRAINING_STATEMENT_VERSION)


def _polokwane(live):
    lon, lat = CITIES["Polokwane"]
    return min((f for f in live.world["facilities"] if f["kind"] in ("clinic", "hospital", "depot")),
               key=lambda f: haversine_km(lon, lat, f["lon"], f["lat"]))


def test_admin_sets_place_manager_sends_to_another_province_receiver_signs(live, make_user, signed_in):
    admin = make_user("adm1", ADMINISTRATOR, mfa=True)
    sender = make_user("mgr1", MANAGER, mfa=True)
    receiver = make_user("mgr2", MANAGER, mfa=True)
    stranger = make_user("mgr3", MANAGER, mfa=True)
    for u in (sender, receiver, stranger):
        _trained(u)
    origin, dest = live.hubs[0], _polokwane(live)
    neighbour = live.hubs[-1]

    # 1. Before set-up, a Manager cannot open the stock tabs.
    m = _client(sender, signed_in)
    assert m.get("/monitor/").status_code == 409
    assert "not set up yet" in m.get("/dispatch/").content.decode()

    # 2. The Administrator sets the monitored facility and home facilities.
    a = _client(admin, signed_in)
    r = a.post("/system/reference/set/", {"facility_id": origin["facility_id"],
                                          "city_label": "Kimberley Hospital", "saws_areas": "Sol Plaatje"})
    assert r.status_code == 302
    assert live.get("/v1/deployment/reference").json()["reference"]["facility_id"] == origin["facility_id"]
    ev = AuditEvent.objects.filter(action="reference_place_set").last()
    assert ev and ev.detail["facility"] == origin["facility_id"]
    page = a.get("/system/").content.decode()
    assert "Kimberley Hospital" in page and "Sol Plaatje" in page
    for u, fid in ((receiver, dest["facility_id"]), (stranger, neighbour["facility_id"])):
        assert a.post(f"/manage/users/{u.pk}/", {"op": "home_facility",
                                                 "home_facility_id": fid}).status_code == 302
    receiver.coldproof_profile.refresh_from_db()
    assert receiver.coldproof_profile.home_facility_id == dest["facility_id"]
    a.post(f"/manage/users/{stranger.pk}/", {"op": "home_facility", "home_facility_id": "NOT-A-FACILITY"})
    stranger.coldproof_profile.refresh_from_db()
    assert stranger.coldproof_profile.home_facility_id == neighbour["facility_id"]

    # 3. Plan tomorrow's trip to Polokwane. Destinations are national; the
    #    origin defaults to the monitored hospital.
    m = _client(sender, signed_in)
    page = m.get("/dispatch/").content.decode()
    assert f'value="{origin["facility_id"]}" selected' in page
    assert "Polokwane" in m.get("/dispatch/facilities/", {"q": "Polokwane"}).content.decode()
    wx = m.get("/weather/facility/", {"facility_id": origin["facility_id"],
                                      "date": live.world["tomorrow"]}).content.decode()
    assert "Heat Wave" in wx and "Disruptive Snow" not in wx
    trip_form = {"origin_id": origin["facility_id"], "destination_id": dest["facility_id"],
                 "products": "hexavalent_dtp_hepb_hib_ipv", "doses_hexavalent_dtp_hepb_hib_ipv": "200",
                 "idle_hours": "0.5", "cargo": "active", "trip_date": live.world["tomorrow"],
                 "depart_hour": "9"}
    page = m.post("/dispatch/evaluate/", trip_form).content.decode()
    assert "Heat Wave" in page and "Disruptive Snow" in page      # both ends of the route
    assert "Road quality estimate (from map data)" in page
    assert "Simulated for " + live.world["tomorrow"] in page

    # 4. Raise and seal: the risk is shown first and written into the record.
    out = m.post("/dispatch/custody/create/", {**trip_form, "consignment_id": "CON-E2E-1",
                                               "handler_ref": "S77"}).content.decode()
    assert "Simulated risk before dispatch" in out
    trip = live.post("/v1/trip/evaluate", json={
        "origin_id": origin["facility_id"], "destination_id": dest["facility_id"],
        "products": [{"product": "hexavalent_dtp_hepb_hib_ipv", "doses": 200}],
        "date": live.world["tomorrow"], "depart_hour": 9}).json()
    assert trip["disposition"] != "discard"
    seal = {"facility_id": dest["facility_id"]}
    if trip["disposition"] == "review":
        seal["risk_ack"] = "on"
    m.post("/dispatch/custody/seal/", seal)
    chain = live.get("/v1/consignments/CON-E2E-1").json()
    assert "risk_assessment" in [e["event_type"] for e in chain["entries"]]
    assert chain["certificate"] is not None
    risk = next(e for e in chain["entries"] if e["event_type"] == "risk_assessment")["payload"]
    assert risk["road_quality"]["label"] == "Road quality estimate (from map data)"
    assert {w["event"] for w in risk["warnings"]} == {"Heat Wave", "Disruptive Snow"}

    # 5. Who may sign for the delivery.
    out = m.post("/dispatch/custody/confirm/", {"code": _code()}).content.decode()
    assert "Only the Manager of" in out
    s = _client(stranger, signed_in)
    s.post("/dispatch/custody/open/", {"consignment_id": "CON-E2E-1"})
    out = s.post("/dispatch/custody/confirm/", {"code": _code()}).content.decode()
    assert f"Only the Manager of {dest['facility_id']}" in out
    rcv = _client(receiver, signed_in)
    rcv.post("/dispatch/custody/open/", {"consignment_id": "CON-E2E-1"})
    out = rcv.post("/dispatch/custody/confirm/", {"code": "000000"}).content.decode()
    assert "did not match" in out
    assert live.get("/v1/consignments/CON-E2E-1/verify").json()["state"] == "provisional"
    out = rcv.post("/dispatch/custody/confirm/", {"code": _code()}).content.decode()
    assert "Delivered and confirmed" in out, out
    proof = live.get("/v1/consignments/CON-E2E-1/verify").json()
    assert proof["state"] == "final" and proof["receipt_valid"] is True
    assert AuditEvent.objects.filter(action="consignment_confirmed", actor_username="mgr2").exists()


def test_another_hospitals_stock_is_not_shown(live, make_user, signed_in):
    """Two hospitals' appliances on record; the installation set to one shows
    only its own, on the monitor and through the appliance URL."""
    admin = make_user("adm3", ADMINISTRATOR, mfa=True)
    mgr = make_user("mgr7", MANAGER, mfa=True)
    _trained(mgr)
    ours, theirs = live.hubs[0], _polokwane(live)
    for aid, fid in (("OURS-F1", ours["facility_id"]), ("THEIRS-F1", theirs["facility_id"])):
        assert live.post("/v1/assets", json={"asset_id": aid, "facility_id": fid,
                                             "kind": "domestic_refrigerator",
                                             "products": ["hexavalent_dtp_hepb_hib_ipv"]}).status_code == 200
    _client(admin, signed_in).post("/system/reference/set/", {"facility_id": ours["facility_id"]})
    from portal import backend
    backend.forget_shared()
    m = _client(mgr, signed_in)
    panel = m.get("/monitor/panel/").content.decode()
    assert "OURS-F1" in panel and "THEIRS-F1" not in panel
    assert m.get("/monitor/appliance/THEIRS-F1/").status_code == 404
    assert m.get("/monitor/appliance/OURS-F1/").status_code == 200


def test_changing_place_clears_the_managers_session_state(live, make_user, signed_in):
    admin = make_user("adm2", ADMINISTRATOR, mfa=True)
    mgr = make_user("mgr9", MANAGER, mfa=True)
    _trained(mgr)
    a = _client(admin, signed_in)
    origin, dest = live.hubs[0], live.hubs[-1]
    a.post("/system/reference/set/", {"facility_id": origin["facility_id"]})
    m = _client(mgr, signed_in)
    m.post("/dispatch/evaluate/", {"origin_id": origin["facility_id"], "destination_id": dest["facility_id"],
                                   "products": "hexavalent_dtp_hepb_hib_ipv", "idle_hours": "0.5",
                                   "cargo": "active"})
    assert m.session.get("cp_dispatch", {}).get("origin") == origin["facility_id"]
    pol = _polokwane(live)
    a.post("/system/reference/set/", {"facility_id": pol["facility_id"]})
    from portal import backend
    backend.forget_shared()
    page = m.get("/dispatch/").content.decode()
    assert not m.session.get("cp_dispatch")
    assert f'value="{pol["facility_id"]}" selected' in page


def test_administrator_issues_a_new_temporary_password(client, make_user, signed_in):
    """The administrator creates the account and its first password; if that
    one-time password was missed, a new one is issued, shown once, and the
    person must change it at their next sign-in."""
    admin = make_user("adm5", ADMINISTRATOR, mfa=True)
    mgr = make_user("mgr5", MANAGER, mfa=True)
    a = signed_in(Client(), admin)
    r = a.post(f"/manage/users/{mgr.pk}/", {"op": "new_password"})
    assert r.status_code == 302
    page = a.get("/manage/users/").content.decode()
    assert "New temporary password for mgr5" in page
    import re
    temp = re.search(r'<span class="mono big">([^<]+)</span>', page).group(1)
    mgr.refresh_from_db()
    assert mgr.check_password(temp)
    mgr.coldproof_profile.refresh_from_db()
    assert mgr.coldproof_profile.must_change_password is True
    assert "New temporary password for" not in a.get("/manage/users/").content.decode()   # shown once
    assert AuditEvent.objects.filter(action="password_reset", target_id=str(mgr.pk)).exists()
    # Not for your own account.
    a.post(f"/manage/users/{admin.pk}/", {"op": "new_password"})
    admin.refresh_from_db()
    assert not admin.check_password(temp)
