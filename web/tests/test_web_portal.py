"""What the platform sends to the service, what it shows, and how."""
from __future__ import annotations

import pytest
from django.urls import reverse

from audit.models import AuditEvent
from portal import backend
from portal.rbac import ADMINISTRATOR, CLINICAL, MANAGER
from portal.charts import bar_chart, line_chart
from portal.render import briefing_html


@pytest.mark.django_db
def test_monitor_lists_appliances_and_labels_simulated_data(as_role, service):
    client, _ = as_role(CLINICAL)
    html = client.get(reverse("portal:monitor")).content.decode()
    assert "TEST-FRIDGE-01" in html and "Simulated" in html


@pytest.mark.django_db
def test_opening_pages_is_not_audited_only_what_people_do(as_role, service):
    """Navigation proves nothing an auditor needs and buried what does."""
    client, _ = as_role(CLINICAL)
    before = AuditEvent.objects.count()
    r = client.get(reverse("portal:asset", args=["TEST-FRIDGE-01"]))
    assert r.status_code == 200 and b"uchart" in r.content
    client.get(reverse("portal:monitor"))
    client.get(reverse("portal:monitor_panel"), HTTP_HX_REQUEST="true")
    assert AuditEvent.objects.count() == before
    assert not AuditEvent.objects.filter(action="view").exists()


@pytest.mark.django_db
def test_bad_or_unknown_ids_never_reach_the_service_as_paths(as_role, service):
    client, _ = as_role(CLINICAL)
    assert client.get("/monitor/..%2Fv1%2Fsystem%2Fcredentials/").status_code == 404
    assert client.get(reverse("portal:asset", args=["NOPE-1"])).status_code == 404
    assert all("credentials" not in c[1] for c in service.calls)


@pytest.mark.django_db
def test_service_down_is_said_plainly(as_role, service):
    service.down = True
    client, _ = as_role(CLINICAL)
    r = client.get(reverse("portal:monitor"))
    assert b"did not answer" in r.content


@pytest.mark.django_db
def test_security_headers_on_every_response(client, as_role, service):
    for c, path in ((client, reverse("accounts:login")),):
        r = c.get(path)
        csp = r["Content-Security-Policy"]
        assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
        assert "'unsafe-inline'" not in csp
        assert r["X-Frame-Options"] == "DENY"
        assert r["X-Content-Type-Options"] == "nosniff"
        assert r["Cache-Control"] == "no-store"
        assert "Permissions-Policy" in r


def test_the_service_client_sends_the_token(monkeypatch, settings):
    seen = {}

    class Resp:
        status_code = 200

        def json(self):
            return {"ok": True}

    def fake_request(method, url, **kw):
        seen.update(kw, url=url)
        return Resp()

    settings.COLDPROOF_SERVICE_TOKEN = "abc123"
    monkeypatch.setattr("portal.backend.requests.request", fake_request)
    assert backend.get("/v1/assets") == {"ok": True}
    assert seen["headers"] == {"Authorization": "Bearer abc123"}


def test_a_refused_token_is_reported_as_misconfiguration(monkeypatch):
    class Resp:
        status_code = 401

    monkeypatch.setattr("portal.backend.requests.request", lambda *a, **k: Resp())
    with pytest.raises(backend.BackendUnavailable, match="service token"):
        backend.get("/v1/assets")


def test_a_missing_clinic_key_is_not_reported_as_a_token_problem(monkeypatch):
    class Resp:
        status_code = 401
        text = ""

        def json(self):
            return {"detail": "CLIN-KZN-02 has its own receiving key configured. "
                              "Enter it to confirm delivery. Nothing was stored."}

    monkeypatch.setattr("portal.backend.requests.request", lambda *a, **k: Resp())
    with pytest.raises(backend.BackendError, match="receiving key"):
        backend.post("/v1/consignments/C1/confirm", {"facility_id": "CLIN-KZN-02"})


def test_briefing_text_cannot_inject_markup():
    html = briefing_html("# Title <script>alert(1)</script>\n\n**bold** <img src=x onerror=y>")
    assert "<script>" not in html and "<img" not in html
    assert "&lt;script&gt;" in html and "<strong>bold</strong>" in html


def test_chart_escapes_and_needs_two_points():
    one = [("2026-09-24T08:00:00+00:00", 5)]
    assert line_chart([{"name": "t", "points": one}]) is None
    two = one + [("2026-09-24T09:00:00+00:00", 6)]
    svg = line_chart([{"name": "<script>x</script>", "points": two}], hlines=[{"y": 8, "label": "Upper"}])
    assert svg.startswith("<figure") and "<script>x" not in svg and "data-spec" in svg
    bars = bar_chart(["<b>A</b>", "B"], [1, 2])
    assert "<b>" not in bars


@pytest.mark.django_db
def test_administrator_creates_a_user_with_a_one_time_password(as_role, service):
    from django.contrib.auth import get_user_model
    client, _ = as_role(ADMINISTRATOR)
    r = client.post(reverse("portal:users"), {"username": "sister.m", "role": CLINICAL,
                                              "staff_number": "PERSAL-12345"})
    assert r.status_code == 200 and b"shown once" in r.content
    u = get_user_model().objects.get(username="sister.m")
    assert u.coldproof_profile.must_change_password
    # POPIA s12: the staff number is not taken from the administrator at all.
    assert u.coldproof_profile.staff_ref_hash == ""
    assert AuditEvent.objects.filter(action="role_changed", target_id=str(u.pk)).exists()


@pytest.mark.django_db
def test_administrator_cannot_demote_themselves(as_role, service):
    client, admin = as_role(ADMINISTRATOR)
    client.post(reverse("portal:user_action", args=[admin.pk]), {"op": "role", "role": CLINICAL})
    assert admin.groups.filter(name=ADMINISTRATOR).exists()


# --- actions inside a tab: the second level of the matrix ----------------------
@pytest.mark.django_db
def test_opening_other_peoples_personal_information_is_audited_once_per_look(as_role, service):
    """POPIA asks who accessed personal information. The Users page, the audit
    trail and the accounts tables of the Data browser show it; a reload or a
    page turn of the same look is not a new access, a new search is."""
    client, admin = as_role(ADMINISTRATOR)
    access = AuditEvent.objects.filter(action="personal_data_accessed", actor_id=admin.pk)
    client.get(reverse("portal:users"))
    client.get(reverse("portal:users"))
    assert access.filter(target_type="users").count() == 1
    client.get(reverse("portal:audit"))
    client.get(reverse("portal:audit") + "?page=2")
    assert access.filter(target_type="audit").count() == 1
    client.get(reverse("portal:audit") + "?user=someone")
    assert access.filter(target_type="audit").count() == 2
    assert access.filter(target_type="audit").first().detail["user"] == "someone"
    client.get(reverse("portal:data") + "?db=platform&table=auth_user")
    client.get(reverse("portal:data") + "?db=platform&table=django_migrations")
    assert list(access.filter(target_type="data").values_list("target_id", flat=True)) == [
        "platform:auth_user"]
    from audit.describe import describe
    assert "opened staff accounts" in describe(access.filter(target_type="users").first())
    assert not AuditEvent.objects.filter(action="view").exists()


@pytest.mark.django_db
def test_old_page_opening_entries_are_hidden_but_kept(as_role, service):
    from audit.service import record, verify_chain
    for i in range(3):
        record("view", target_type="monitor", target_id=f"F-{i}")
    client, _ = as_role(ADMINISTRATOR)
    html = client.get(reverse("portal:audit")).content.decode()
    assert "opened the Cold Chain Monitor" not in html and "3 older entries" in html
    html = client.get(reverse("portal:audit") + "?nav=1").content.decode()
    assert "opened the Cold Chain Monitor" in html
    assert verify_chain()["ok"]


@pytest.mark.django_db
def test_clinical_user_records_stock_but_cannot_register_or_purge(as_role, service):
    client, _ = as_role(CLINICAL)
    r = client.post(reverse("portal:stock_in", args=["TEST-FRIDGE-01"]), {
        "product": "hexavalent_dtp_hepb_hib_ipv", "unit": "doses", "qty": "20", "packaging": "as_probe",
        "lot": "L1", "expiry": "2027-04"})
    posts = [c for c in service.calls if c[0] == "POST"]
    assert r.status_code == 200 and posts and posts[-1][1] == "/v1/assets/TEST-FRIDGE-01/stock"
    assert posts[-1][3]["doses"] == 20 and posts[-1][3]["lot"] == "L1"
    assert AuditEvent.objects.filter(action="stock_in", target_id="TEST-FRIDGE-01").exists()
    n = len(service.calls)
    for name, args in (("register_submit", []), ("purge_submit", ["TEST-FRIDGE-01"]),
                       ("decommission_submit", ["TEST-FRIDGE-01"]), ("feed_action", [])):
        r = client.post(reverse(f"portal:{name}", args=args), {"op": "start", "confirm": "TEST-FRIDGE-01"})
        assert r.status_code == 403, name
    assert len(service.calls) == n, "a refused action must not reach the service"


@pytest.mark.django_db
def test_manager_registers_but_cannot_purge_or_drive_the_simulator(client, make_user, service, signed_in):
    mgr = make_user("mgr", MANAGER)
    signed_in(client, mgr)
    assert client.get(reverse("portal:register")).status_code == 200
    assert client.post(reverse("portal:purge_submit", args=["TEST-FRIDGE-01"]),
                       {"confirm": "TEST-FRIDGE-01"}).status_code == 403
    assert client.post(reverse("portal:feed_action"), {"op": "stop"}).status_code == 403


@pytest.mark.django_db
def test_purge_needs_the_id_typed_back(as_role, service):
    client, _ = as_role(ADMINISTRATOR)
    r = client.post(reverse("portal:purge_submit", args=["TEST-FRIDGE-01"]), {"confirm": "wrong"})
    assert b"does not match" in r.content
    assert not [c for c in service.calls if c[0] == "DELETE"]


@pytest.mark.django_db
def test_simulation_rejects_unknown_causes_before_calling_the_service(client, make_user, service, signed_in):
    from accounts.models import TrainingAcknowledgement
    from portal.rbac import TRAINING_STATEMENT_VERSION
    mgr = make_user("mgr2", MANAGER)
    TrainingAcknowledgement.objects.create(user=mgr, area="simulation", statement_version=TRAINING_STATEMENT_VERSION)
    signed_in(client, mgr)
    r = client.post(reverse("portal:simulation_run"), {"source": "not_a_cause", "hours": "2"})
    assert r.status_code == 400
    assert not [c for c in service.calls if c[1] == "/v1/storage/simulate"]


def test_the_map_page_policy_allows_only_itself_and_osm_tiles():
    from portal.views.dispatch import _map_response
    resp = _map_response("<html></html>")
    csp = resp["Content-Security-Policy"]
    assert "unpkg" not in csp and "tile.openstreetmap.org" in csp and "frame-ancestors 'self'" in csp


@pytest.mark.django_db
def test_data_browser_shows_models_and_hides_secrets(as_role, service):
    client, _ = as_role(ADMINISTRATOR)
    r = client.get(reverse("portal:data"), {"db": "platform", "table": "auth_user"})
    html = r.content.decode()
    assert r.status_code == 200 and "Data model" in html and "password" in html
    assert "pbkdf2" not in html and "md5$" not in html and "hidden" in html
    assert client.get(reverse("portal:data"), {"db": "platform", "table": "django_session"}).status_code == 404
    # A table name is checked against the real list, never passed through.
    assert client.get(reverse("portal:data"), {"db": "platform", "table": 'x"; DROP TABLE auth_user; --'}).status_code == 404
    csv = client.get(reverse("portal:data_csv"), {"db": "platform", "table": "auth_group"})
    assert csv.status_code == 200 and b"name" in b"".join(csv.streaming_content)


@pytest.mark.django_db
def test_only_administrators_see_the_data_browser(as_role, service):
    for role in (CLINICAL, MANAGER):
        client, _ = as_role(role)
        assert client.get(reverse("portal:data")).status_code == 403


@pytest.mark.django_db
def test_clinical_sidebar_shows_status_only(as_role, service, monkeypatch):
    monkeypatch.setattr("portal.views.common.service_health",
                        lambda: {"facilities": 1831, "assets_monitored": 8, "twins": {}})
    client, _ = as_role(CLINICAL)
    html = client.get(reverse("portal:status")).content.decode()
    assert "Service online" in html and "Facilities registered" not in html
    client, _ = as_role(ADMINISTRATOR)
    html = client.get(reverse("portal:status")).content.decode()
    assert "Facilities registered" in html


@pytest.mark.django_db
def test_training_guides_are_linked_from_both_gates(as_role, service):
    client, _ = as_role(MANAGER)
    for area, slug in (("simulation", "training-interruption-simulator"),
                       ("dispatch", "training-dispatch-and-routing")):
        gate = client.get(reverse("portal:training", args=[area])).content.decode()
        assert reverse("portal:help_doc", args=[slug]) in gate


@pytest.mark.django_db
def test_help_library_serves_every_manual_and_form(as_role, service):
    client, _ = as_role(CLINICAL)
    page = client.get(reverse("portal:help")).content.decode()
    assert "User manual: Clinical User" in page and "Training record and sign-off" in page
    for slug in ("manual-clinical-user", "manual-manager", "manual-administrator",
                 "training-interruption-simulator", "training-dispatch-and-routing"):
        r = client.get(reverse("portal:help_doc", args=[slug]))
        assert r.status_code == 200, slug
    for name in ("ColdProof_SA_Training_Record_and_Signoff", "ColdProof_SA_Competency_Checklist",
                 "ColdProof_SA_Training_Attendance_Register"):
        for ext in ("docx", "pdf"):
            r = client.get(reverse("portal:help_form", args=[name, ext]))
            assert r.status_code == 200 and b"".join(r.streaming_content)[:4] in (b"PK\x03\x04", b"%PDF"), (name, ext)
    assert client.get("/help/forms/..%2F..%2F.env.docx").status_code == 404
    assert client.get(reverse("portal:help_doc", args=["nope"])).status_code == 404
