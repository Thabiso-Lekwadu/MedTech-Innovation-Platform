"""Fixes from the production-readiness security review (24 September 2026).

Each test pins one finding so it cannot quietly come back. See
docs/PRODUCTION_READINESS.md for the review itself.
"""
from __future__ import annotations

import io
import re
import time
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from accounts import security
from accounts.models import Profile
from audit.models import AuditEvent
from portal.csvsafe import SafeWriter, csv_safe
from portal.models import ActionRequest
from portal.rbac import ADMINISTRATOR, CLINICAL, MANAGER

from conftest import PASSWORD, signed_in

SECRET = "JBSWY3DPEHPK3PXP"
URL_B1 = ("portal:stock_out", ["TEST-FRIDGE-01", "TEST-FRIDGE-01-B1"])
URL_B2 = ("portal:stock_out", ["TEST-FRIDGE-01", "TEST-FRIDGE-01-B2"])


def _code(offset=0):
    return security.hotp(security._key(SECRET), security.current_step() + offset)


@pytest.fixture()
def people(make_user):
    return {"nurse": signed_in(Client(), make_user("nurse", CLINICAL)),
            "nurse2": signed_in(Client(), make_user("nurse2", CLINICAL)),
            "mgr": signed_in(Client(), make_user("mgr", MANAGER, mfa=True))}


def _approved(people, **fields):
    data = {"asset_id": "TEST-FRIDGE-01", "action": "discard_stock", "urgency": "urgent",
            "observations": "Freeze excursion overnight, vials look normal."}
    data.update(fields)
    people["nurse"].post(reverse("portal:action_new"), data)
    req = ActionRequest.objects.latest("created_at")
    people["mgr"].post(reverse("portal:action_detail", args=[req.ref]),
                       {"step": "decide", "decision": "approved", "code": _code(), "note": "Frozen."})
    req.refresh_from_db()
    assert req.status == "approved"
    return req


def _removes(service):
    return [c for c in service.calls if c[1].endswith("/remove")]


# --- the approval gate --------------------------------------------------------------------
@pytest.mark.django_db
def test_an_approval_covers_only_its_own_batch_and_dose_count(people, service):
    req = _approved(people, batch_id="TEST-FRIDGE-01-B1", doses="10")
    other = people["nurse"].post(reverse(URL_B2[0], args=URL_B2[1]),
                                 {"reason": "discarded", "doses": "10", "approval_ref": req.ref})
    assert b"approved batch TEST-FRIDGE-01-B1" in other.content
    whole = people["nurse"].post(reverse(URL_B1[0], args=URL_B1[1]),
                                 {"reason": "discarded", "doses": "0", "approval_ref": req.ref})
    assert b"not 0 for the whole batch" in whole.content
    more = people["nurse"].post(reverse(URL_B1[0], args=URL_B1[1]),
                                {"reason": "discarded", "doses": "11", "approval_ref": req.ref})
    assert b"approved 10 doses" in more.content
    assert not _removes(service)
    people["nurse"].post(reverse(URL_B1[0], args=URL_B1[1]),
                         {"reason": "discarded", "doses": "10", "approval_ref": req.ref})
    assert len(_removes(service)) == 1


@pytest.mark.django_db
def test_someone_elses_approval_cannot_be_quoted(people, service):
    req = _approved(people)
    r = people["nurse2"].post(reverse(URL_B1[0], args=URL_B1[1]),
                              {"reason": "discarded", "doses": "5", "approval_ref": req.ref})
    assert b"requested by someone else" in r.content and not _removes(service)


@pytest.mark.django_db
def test_an_approval_is_given_back_when_the_removal_fails(people, service):
    req = _approved(people)
    service.fail_remove = True
    people["nurse"].post(reverse(URL_B1[0], args=URL_B1[1]),
                         {"reason": "discarded", "doses": "5", "approval_ref": req.ref})
    req.refresh_from_db()
    assert req.status == "approved" and req.completed_at is None
    service.fail_remove = False
    people["nurse"].post(reverse(URL_B1[0], args=URL_B1[1]),
                         {"reason": "discarded", "doses": "5", "approval_ref": req.ref})
    req.refresh_from_db()
    assert req.status == "completed"


@pytest.mark.django_db
def test_an_approval_can_be_claimed_only_once():
    from portal.views.actions import claim
    from django.contrib.auth import get_user_model
    u = get_user_model().objects.create_user("x", password=PASSWORD)
    req = ActionRequest.objects.create(ref="AR-2026-9999", requested_by=u, asset_id="A", action="discard_stock",
                                       kind="executive", observations="o", content_hash="h", status="approved")
    assert claim(req) is True and claim(req) is False


@pytest.mark.django_db
def test_a_stock_correction_is_for_a_manager(people, service):
    r = people["nurse"].post(reverse(URL_B1[0], args=URL_B1[1]), {"reason": "correction", "doses": "3"})
    assert b"a Manager records it" in r.content and not _removes(service)
    people["mgr"].post(reverse(URL_B1[0], args=URL_B1[1]), {"reason": "correction", "doses": "3"})
    assert len(_removes(service)) == 1


# --- the second factor when signing ----------------------------------------------------------
@pytest.mark.django_db
def test_wrong_approval_codes_lock_the_account(people, service, settings):
    people["nurse"].post(reverse("portal:action_new"), {
        "asset_id": "TEST-FRIDGE-01", "action": "discard_stock", "urgency": "urgent",
        "observations": "Freeze excursion overnight."})
    req = ActionRequest.objects.get()
    url = reverse("portal:action_detail", args=[req.ref])
    for _ in range(settings.COLDPROOF_LOCKOUT_THRESHOLD - 1):
        r = people["mgr"].post(url, {"step": "decide", "decision": "approved", "code": "000000"})
        assert b"did not match" in r.content
    r = people["mgr"].post(url, {"step": "decide", "decision": "approved", "code": "000000"})
    assert r.status_code == 302 and r["Location"] == reverse("accounts:login")
    assert Profile.objects.get(user__username="mgr").is_locked()
    req.refresh_from_db()
    assert req.status == "submitted"


def test_a_totp_step_is_accepted_once(db, make_user):
    user = make_user("m", MANAGER, mfa=True)
    prof = user.coldproof_profile
    step = security.current_step()
    assert security.accept_totp_step(prof, step) is True
    stale = Profile.objects.get(pk=prof.pk)
    stale.totp_last_step = 0              # a second request that read the row earlier
    assert security.accept_totp_step(stale, step) is False


# --- sessions ---------------------------------------------------------------------------------
@pytest.mark.django_db
def test_automatic_refreshes_do_not_keep_a_session_alive(make_user, service, settings):
    c = signed_in(Client(), make_user("nurse", CLINICAL))
    s = c.session
    s["cp_last_activity"] = time.time() - settings.SESSION_COOKIE_AGE + 5
    s.save()
    assert c.get(reverse("portal:status"), HTTP_HX_REQUEST="true",
                 HTTP_X_CP_BACKGROUND="1").status_code == 200
    s = c.session
    s["cp_last_activity"] -= 10          # the same idle clock, now past the limit
    s.save()
    r = c.get(reverse("portal:status"), HTTP_HX_REQUEST="true", HTTP_X_CP_BACKGROUND="1")
    assert r.status_code in (204, 302) and r.get("HX-Redirect", r.get("Location")) == reverse("accounts:login")
    assert AuditEvent.objects.filter(action="session_expired", detail__reason="idle").exists()


@pytest.mark.django_db
def test_a_person_using_the_page_stays_signed_in(make_user, service, settings):
    c = signed_in(Client(), make_user("nurse", CLINICAL))
    s = c.session
    s["cp_last_activity"] = time.time() - settings.SESSION_COOKIE_AGE + 5
    s.save()
    assert c.get(reverse("portal:monitor")).status_code == 200
    assert time.time() - c.session["cp_last_activity"] < 5


@pytest.mark.django_db
def test_an_old_second_factor_does_not_carry_over_to_a_new_sign_in(client, make_user, service):
    make_user("mgr", MANAGER, mfa=True)
    s = client.session
    s["cp_mfa_method"] = "totp"
    s["cp_mfa_ok"] = True
    s.save()
    client.post(reverse("accounts:login"), {"username": "mgr", "password": PASSWORD})
    r = client.get(reverse("portal:monitor"))
    assert r.status_code == 302 and r["Location"] == reverse("accounts:mfa_verify")


# --- exports and paging -----------------------------------------------------------------------
@pytest.mark.parametrize("value,expected", [
    ("=HYPERLINK(\"x\")", "'=HYPERLINK(\"x\")"), ("\t=1+1", "'\t=1+1"), ("\r@SUM(A1)", "'\r@SUM(A1)"),
    ("  =cmd", "'  =cmd"), ("-1.25", "-1.25"), ("+3", "+3"), ("-", "'-"), ("-2e-3", "-2e-3"),
    ("Jozini Clinic", "Jozini Clinic"), (-4.5, -4.5), (None, ""),
])
def test_csv_cells_cannot_become_formulas(value, expected):
    assert csv_safe(value) == expected


def test_the_safe_writer_is_what_the_exports_use():
    out = io.StringIO()
    SafeWriter(out).writerow(["=1+1", -2.0, "ok"])
    assert out.getvalue().strip() == "'=1+1,-2.0,ok"
    root = Path(__file__).resolve().parents[1] / "portal" / "views"
    for name in ("dispatch.py", "validation.py"):
        assert "csv.writer(" not in (root / name).read_text(), name


@pytest.mark.django_db
def test_huge_page_numbers_do_not_break_the_audit_or_data_pages(as_role, service):
    client, _ = as_role(ADMINISTRATOR)
    assert client.get(reverse("portal:audit"), {"page": "9" * 40}).status_code == 200
    assert client.get(reverse("portal:data"), {"db": "platform", "table": "audit_auditevent",
                                               "page": "9" * 40}).status_code == 200


# --- the audit trail names who did it ---------------------------------------------------------
@pytest.mark.django_db
def test_user_creation_and_role_changes_name_the_administrator(as_role, service):
    client, admin = as_role(ADMINISTRATOR)
    client.post(reverse("portal:users"), {"username": "newbie", "role": CLINICAL,
                                          "first_name": "N", "last_name": "B"})
    for action in ("user_created", "role_changed"):
        ev = AuditEvent.objects.filter(action=action).order_by("seq").last()
        assert ev is not None and ev.actor_username == admin.username, action


# --- templates --------------------------------------------------------------------------------
def test_help_icons_hold_only_a_question_mark():
    """`.help` is drawn as a small round "?" icon. Text inside it overflowed on
    the Change password page; explanations belong in a title or a `.hint`."""
    root = Path(__file__).resolve().parents[1] / "templates"
    bad = []
    for f in root.rglob("*.html"):
        for m in re.finditer(r'<span class="help"(?:\s+[\w-]+="[^"]*")*\s*>(.*?)</span>', f.read_text(), re.S):
            if m.group(1).strip() != "?":
                bad.append(f"{f.relative_to(root)}: {m.group(1)[:40]}")
    assert not bad, bad
