"""The audit trail is append-only and tamper-evident."""
from __future__ import annotations

import pytest
from django.db import connection
from django.urls import reverse

from audit.models import AppendOnlyError, AuditEvent
from audit.service import record, verify_chain
from portal.rbac import ADMINISTRATOR


def _seed(n=5):
    for i in range(n):
        record("view", target_type="test", target_id=str(i))


@pytest.mark.django_db
def test_a_fresh_chain_verifies():
    before = AuditEvent.objects.count()
    _seed()
    result = verify_chain()
    assert result["ok"] and result["entries"] == before + 5


@pytest.mark.django_db
def test_rows_cannot_be_changed_through_the_model():
    _seed(1)
    ev = AuditEvent.objects.order_by("-seq").first()
    ev.action = "login"
    with pytest.raises(AppendOnlyError):
        ev.save()
    with pytest.raises(AppendOnlyError):
        ev.delete()
    with pytest.raises(AppendOnlyError):
        AuditEvent.objects.all().update(action="x")
    with pytest.raises(AppendOnlyError):
        AuditEvent.objects.all().delete()


@pytest.mark.django_db
def test_the_database_refuses_changes_made_around_the_model():
    _seed(1)
    with pytest.raises(Exception, match="append-only"), connection.cursor() as cur:
        cur.execute("UPDATE audit_auditevent SET action='x'")
    with pytest.raises(Exception, match="append-only"), connection.cursor() as cur:
        cur.execute("DELETE FROM audit_auditevent")


def _drop_triggers():
    with connection.cursor() as cur:
        cur.execute("DROP TRIGGER audit_no_update")
        cur.execute("DROP TRIGGER audit_no_delete")


@pytest.mark.django_db
def test_an_edited_row_is_found():
    _seed()
    target = AuditEvent.objects.order_by("-seq").first().seq - 2
    _drop_triggers()   # an attacker with direct database access
    with connection.cursor() as cur:
        cur.execute("UPDATE audit_auditevent SET actor_username='someone-else' WHERE seq=%s",
                    [target])
    result = verify_chain()
    assert not result["ok"] and result["first_bad_seq"] == target and "edited" in result["reason"]


@pytest.mark.django_db
def test_a_removed_row_is_found():
    _seed()
    target = AuditEvent.objects.order_by("-seq").first().seq - 2
    _drop_triggers()
    with connection.cursor() as cur:
        cur.execute("DELETE FROM audit_auditevent WHERE seq=%s", [target])
    result = verify_chain()
    assert (not result["ok"] and result["first_bad_seq"] == target + 1
            and "removed" in result["reason"])


@pytest.mark.django_db
def test_a_chain_rebuilt_without_the_key_is_found():
    """Edit a row AND recompute every hash after it, as someone holding the
    database but not the audit key would. Only the MAC catches this."""
    from coldproof_sa.lib.custody_record import _digest
    _seed()
    target = AuditEvent.objects.order_by("-seq").first().seq - 3
    _drop_triggers()
    prev = None
    for ev in AuditEvent.objects.order_by("seq"):
        if ev.seq == target:
            ev.actor_username = "forged"
        if prev is not None:
            ev.prev_hash = prev
        new_hash = _digest(ev.prev_hash, ev.payload())
        with connection.cursor() as cur:
            cur.execute("UPDATE audit_auditevent SET actor_username=%s, prev_hash=%s, "
                        "entry_hash=%s WHERE seq=%s",
                        [ev.actor_username, ev.prev_hash, new_hash, ev.seq])
        prev = new_hash
    result = verify_chain()
    assert (not result["ok"] and result["first_bad_seq"] == target
            and "signature" in result["reason"])


@pytest.mark.django_db
def test_credentials_never_reach_the_detail():
    ev = record("view", detail={"password": "hunter2", "api_token": "abc", "area": "monitor"})
    assert ev.detail == {"area": "monitor"}


@pytest.mark.django_db
def test_unknown_actions_are_refused():
    with pytest.raises(ValueError):
        record("made_up_action")


@pytest.mark.django_db
def test_export_is_audited_and_safe_for_spreadsheets(as_role, service):
    client, _ = as_role(ADMINISTRATOR)
    record("login_failed", username="=HYPERLINK(\"http://x\")")
    r = client.get(reverse("portal:audit_export"))
    body = b"".join(r.streaming_content).decode()
    assert r.status_code == 200 and "entry_mac" in body
    assert "'=HYPERLINK" in body
    assert AuditEvent.objects.filter(action="export").exists()


@pytest.mark.django_db
def test_the_audit_page_verifies_on_request(as_role, service):
    client, _ = as_role(ADMINISTRATOR)
    r = client.get(reverse("portal:audit") + "?verify=1")
    assert b"Chain intact" in r.content
