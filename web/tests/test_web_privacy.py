"""POPIA: notice before use, optional data only on consent, withdrawal deletes,
access to one's own information, no ID numbers in free text, erasure."""
from __future__ import annotations

import json

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from accounts.models import PrivacyDecision
from accounts.privacy import NOTICE_VERSION, contains_id_number
from audit.models import AuditEvent
from portal.rbac import ADMINISTRATOR, CLINICAL

from conftest import signed_in

VALID_ID = "8001015009087"          # a well-formed, published test ID number


def test_id_number_detection():
    assert contains_id_number(f"patient {VALID_ID} vaccinated")
    assert not contains_id_number("8001015009088")          # bad check digit
    assert not contains_id_number("batch 1234567890")
    assert not contains_id_number("AR-2026-0001")


@pytest.mark.django_db
def test_nothing_until_the_notice_is_confirmed(make_user, service):
    c = signed_in(Client(), make_user("nurse", CLINICAL, privacy=False), privacy=False)
    r = c.get(reverse("portal:monitor"))
    assert r.status_code == 302 and r["Location"] == reverse("accounts:privacy_confirm")
    r = c.post(reverse("accounts:privacy_confirm"), {})
    assert r.status_code == 200 and b"Tick the box" in r.content
    r = c.post(reverse("accounts:privacy_confirm"), {"acknowledged": "on"})
    assert r.status_code == 302
    d = PrivacyDecision.objects.get()
    assert d.acknowledged and d.notice_version == NOTICE_VERSION
    assert not d.consent_email and not d.consent_staff_number
    assert c.get(reverse("portal:monitor")).status_code == 200
    assert AuditEvent.objects.filter(action="privacy_acknowledged").exists()


@pytest.mark.django_db
def test_the_notice_is_public(client):
    r = client.get(reverse("accounts:privacy_notice"))
    assert r.status_code == 200 and b"Information Regulator" in r.content


@pytest.mark.django_db
def test_optional_data_only_with_consent_and_withdrawal_deletes_it(make_user, service):
    user = make_user("nurse", CLINICAL, email="set.by.admin@example.org", privacy=False)
    user.coldproof_profile.staff_ref_hash = "abc123"
    user.coldproof_profile.save()
    c = signed_in(Client(), user, privacy=False)
    # Pre-existing values not consented to are deleted on confirmation.
    c.post(reverse("accounts:privacy_confirm"), {"acknowledged": "on"})
    user.refresh_from_db()
    assert user.email == "" and user.coldproof_profile.staff_ref_hash == ""
    # Consent given on My information.
    c.post(reverse("accounts:my_information"), {"acknowledged": "on", "consent_email": "on",
                                                "email": "me@example.org", "consent_staff_number": "on",
                                                "staff_number": "S1234"})
    user.refresh_from_db()
    assert user.email == "me@example.org" and user.coldproof_profile.staff_ref_hash
    assert "S1234" not in user.coldproof_profile.staff_ref_hash
    # Withdrawn: deleted at once, and recorded.
    c.post(reverse("accounts:my_information"), {"acknowledged": "on"})
    user.refresh_from_db()
    assert user.email == "" and user.coldproof_profile.staff_ref_hash == ""
    assert AuditEvent.objects.filter(action="consent_withdrawn").count() == 2
    assert PrivacyDecision.objects.filter(user=user).count() == 3


@pytest.mark.django_db
def test_people_can_download_their_own_information(make_user, service):
    c = signed_in(Client(), make_user("nurse", CLINICAL, first_name="Thandi"))
    r = c.post(reverse("accounts:my_information"), {"download": "1"})
    data = json.loads(r.content)
    assert data["account"]["username"] == "nurse" and data["account"]["first_name"] == "Thandi"
    assert "audit_trail" in data and "privacy_decisions" in data
    assert "password" not in r.content.decode().lower().replace("password_changed", "")


@pytest.mark.django_db
def test_administrators_cannot_enter_email_or_staff_number(as_role, service):
    client, _ = as_role(ADMINISTRATOR)
    page = client.get(reverse("portal:users")).content.decode()
    assert 'name="email"' not in page and 'name="staff_number"' not in page
    client.post(reverse("portal:users"), {"username": "newbie", "role": CLINICAL,
                                          "email": "x@example.org", "staff_number": "999"})
    from django.contrib.auth import get_user_model
    u = get_user_model().objects.get(username="newbie")
    assert u.email == "" and u.coldproof_profile.staff_ref_hash == ""


@pytest.mark.django_db
def test_id_numbers_are_refused_in_free_text(make_user, service):
    c = signed_in(Client(), make_user("nurse", CLINICAL))
    r = c.post(reverse("portal:action_new"), {"asset_id": "TEST-FRIDGE-01", "action": "release_review",
                                              "urgency": "routine",
                                              "observations": f"Given to patient {VALID_ID} this morning."})
    assert r.status_code == 200 and b"South African ID number" in r.content
    url = reverse("portal:stock_out", args=["TEST-FRIDGE-01", "TEST-FRIDGE-01-B1"])
    r = c.post(url, {"reason": "used", "doses": "1", "note": f"for {VALID_ID}"})
    assert b"South African ID number" in r.content
    assert not [x for x in service.calls if x[1].endswith("/remove")]


@pytest.mark.django_db
def test_erasure_keeps_the_pseudonym_and_removes_the_person(make_user):
    user = make_user("mgr7", CLINICAL, first_name="Sipho", last_name="Dlamini", email="s@example.org")
    call_command("erase_personal_data", "mgr7", reason="left, retention ended", yes=True)
    user.refresh_from_db()
    assert (user.first_name, user.last_name, user.email, user.is_active) == ("", "", "", False)
    assert not user.has_usable_password()
    assert AuditEvent.objects.filter(action="personal_data_erased").exists()
