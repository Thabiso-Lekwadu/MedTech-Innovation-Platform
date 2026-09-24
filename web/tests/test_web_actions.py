"""Action requests: guidance, the protective/executive split, signed approval,
separation of duties, and the stock-removal gate."""
from __future__ import annotations

import pytest
from django.test import Client
from django.urls import reverse

from accounts import security
from audit.models import AuditEvent
from portal.actions_policy import guidance
from portal.models import ActionRequest
from portal.rbac import CLINICAL, MANAGER
from portal.views.actions import content_hash, signature_valid

from conftest import ASSET, signed_in

SECRET = "JBSWY3DPEHPK3PXP"


def _code():
    return security.hotp(security._key(SECRET), security.current_step())


@pytest.fixture()
def people(make_user):
    nurse = make_user("nurse", CLINICAL)
    mgr = make_user("mgr", MANAGER, mfa=True)
    mgr2 = make_user("mgr2", MANAGER, mfa=True)
    return {"nurse": signed_in(Client(), nurse), "mgr": signed_in(Client(), mgr),
            "mgr2": signed_in(Client(), mgr2)}


def _submit(client, action, **extra):
    data = {"asset_id": "TEST-FRIDGE-01", "action": action, "urgency": "urgent",
            "observations": "Door seal torn, temperature rising since 13:40."}
    data.update(extra)
    return client.post(reverse("portal:action_new"), data)


def test_guidance_follows_the_engine():
    act = dict(ASSET, priority={"tier_key": "act_now", "headline": "About 4 minutes"}, doses=300)
    g = guidance(act)
    assert g["level"] == "act_now" and any("cooler box" in s for s in g["now"])
    assert ("move_to_cooler", ) == tuple(x[0] for x in g["suggest"][:1])
    frozen = dict(ASSET, exposure={"freeze_event": True})
    g = guidance(frozen)
    assert {x[0] for x in g["suggest"]} == {"quarantine", "discard_stock"}
    assert [x[3] for x in g["suggest"] if x[0] == "discard_stock"] == ["executive"]


@pytest.mark.django_db
def test_advisory_shows_what_to_do_and_links_to_a_request(people, service):
    r = people["nurse"].get(reverse("portal:advisory"), {"asset_id": "TEST-FRIDGE-01"})
    html = r.content.decode()
    assert r.status_code == 200 and "What to do now" in html
    r = people["nurse"].post(reverse("portal:advisory"), {"asset_id": "TEST-FRIDGE-01"})
    assert b"Keep monitoring" in r.content
    posts = [c for c in service.calls if c[0] == "POST"]
    assert posts == [("POST", "/v1/ai/advisory", None,
                      {"asset_id": "TEST-FRIDGE-01", "force_deterministic": False})]


@pytest.mark.django_db
def test_protective_action_is_recorded_at_once_and_reviewed_after(people, service):
    r = _submit(people["nurse"], "move_to_cooler")
    assert r.status_code == 200 and b"Tick the box" in r.content     # must confirm it was done
    r = _submit(people["nurse"], "move_to_cooler", done="on")
    req = ActionRequest.objects.get()
    assert r.status_code == 302 and req.kind == "protective" and req.status == "done_pending_review"
    assert req.snapshot["temperature_c"] == 5.0 and req.content_hash == content_hash(req)
    r = people["mgr"].post(reverse("portal:action_detail", args=[req.ref]),
                           {"step": "decide", "decision": "reviewed", "code": _code()})
    req.refresh_from_db()
    assert req.status == "reviewed" and signature_valid(req) is True


@pytest.mark.django_db
def test_executive_decision_needs_a_signed_approval_from_someone_else(people, service):
    _submit(people["mgr"], "discard_stock")
    own = ActionRequest.objects.get()
    assert own.status == "submitted"
    people["mgr"].post(reverse("portal:action_detail", args=[own.ref]),
                       {"step": "decide", "decision": "approved", "code": _code()})
    own.refresh_from_db()
    assert own.status == "submitted"                                   # cannot sign your own
    r = people["mgr2"].post(reverse("portal:action_detail", args=[own.ref]),
                            {"step": "decide", "decision": "approved", "code": "000000"})
    own.refresh_from_db()
    assert own.status == "submitted" and b"did not match" in r.content  # wrong code, no signature
    assert AuditEvent.objects.filter(action="action_signature_failed").exists()


@pytest.mark.django_db
def test_rejection_needs_a_reason(people, service):
    _submit(people["nurse"], "release_review")
    req = ActionRequest.objects.get()
    r = people["mgr"].post(reverse("portal:action_detail", args=[req.ref]),
                           {"step": "decide", "decision": "rejected", "code": _code()})
    req.refresh_from_db()
    assert req.status == "submitted" and b"Say why" in r.content


@pytest.mark.django_db
def test_clinical_user_cannot_discard_without_an_approved_request(people, service):
    url = reverse("portal:stock_out", args=["TEST-FRIDGE-01", "TEST-FRIDGE-01-B1"])
    r = people["nurse"].post(url, {"reason": "discarded", "doses": "10"})
    assert b"needs an approved action request" in r.content
    assert not [c for c in service.calls if c[1].endswith("/remove")]

    _submit(people["nurse"], "discard_stock", doses="10")
    req = ActionRequest.objects.get()
    r = people["nurse"].post(url, {"reason": "discarded", "doses": "10", "approval_ref": req.ref})
    assert b"needs an approved action request" in r.content          # submitted is not approved

    people["mgr"].post(reverse("portal:action_detail", args=[req.ref]),
                       {"step": "decide", "decision": "approved", "code": _code(), "note": "Frozen stock."})
    req.refresh_from_db()
    assert req.status == "approved" and signature_valid(req) is True
    r = people["nurse"].post(url, {"reason": "discarded", "doses": "10", "approval_ref": req.ref})
    removes = [c for c in service.calls if c[1].endswith("/remove")]
    assert len(removes) == 1 and removes[0][3]["note"].startswith(f"[{req.ref}]")
    req.refresh_from_db()
    assert req.status == "completed"
    # An approval is used once.
    r = people["nurse"].post(url, {"reason": "discarded", "doses": "10", "approval_ref": req.ref})
    assert b"needs an approved action request" in r.content


@pytest.mark.django_db
def test_used_needs_no_approval(people, service):
    url = reverse("portal:stock_out", args=["TEST-FRIDGE-01", "TEST-FRIDGE-01-B1"])
    people["nurse"].post(url, {"reason": "used", "doses": "2"})
    assert [c for c in service.calls if c[1].endswith("/remove")]


@pytest.mark.django_db
def test_a_changed_request_no_longer_verifies(people, service):
    _submit(people["nurse"], "discard_stock")
    req = ActionRequest.objects.get()
    people["mgr"].post(reverse("portal:action_detail", args=[req.ref]),
                       {"step": "decide", "decision": "approved", "code": _code()})
    ActionRequest.objects.filter(pk=req.pk).update(doses=999)       # edited behind the platform
    req.refresh_from_db()
    assert signature_valid(req) is False


@pytest.mark.django_db
def test_nurses_see_only_their_own_and_managers_see_the_queue(people, service, make_user):
    _submit(people["nurse"], "release_review")
    other = signed_in(Client(), make_user("nurse2", CLINICAL))
    req = ActionRequest.objects.get()
    assert other.get(reverse("portal:action_detail", args=[req.ref])).status_code == 404
    page = people["mgr"].get(reverse("portal:actions")).content.decode()
    assert req.ref in page and "Waiting for you" in page
    assert people["mgr"].get(reverse("portal:action_print", args=[req.ref])).status_code == 200
    html = people["mgr"].get(reverse("portal:monitor")).content.decode()
    assert 'class="nav-badge"' in html
