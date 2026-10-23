"""The Breakdown Risk tab: roles, the ranked list, logging, uploads, the model panel."""
from __future__ import annotations

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from audit.models import AuditEvent
from portal.rbac import ADMINISTRATOR, CLINICAL, MANAGER


@pytest.mark.django_db
def test_who_sees_the_tab(as_role, service):
    client, _ = as_role(CLINICAL)
    assert client.get(reverse("portal:breakdown")).status_code == 403
    assert "Breakdown Risk" not in client.get(reverse("portal:monitor")).content.decode()


@pytest.mark.django_db
def test_managers_see_the_ranked_list_and_the_simulation_warning(as_role, service):
    client, _ = as_role(MANAGER)
    html = client.get(reverse("portal:breakdown")).content.decode()
    assert "Breakdown Risk" in html and "TEST-FRIDGE-01" in html
    assert "Trained on simulated data" in html
    assert "41%" in html and "about 37 days" in html          # 30-day risk, median time
    assert "Log a breakdown" in html                           # Managers may log
    assert "Validation, versions" not in html                  # but not run the model
    assert "BOX-01" in html and "not covered" in html


@pytest.mark.django_db
def test_detail_explains_the_prediction(as_role, service):
    client, _ = as_role(MANAGER)
    html = client.get(reverse("portal:breakdown_detail", args=["TEST-FRIDGE-01"])).content.decode()
    assert "Why this prediction" in html and "The main reasons it is higher" in html
    assert "+30.0" in html and "-4.0" in html                  # contributions, in points
    assert "higher than 95% of appliances" in html
    assert "Prediction history" in html and "v0002" in html
    assert "uchart" in html or "<figure" in html                # the survival curve
    assert client.get(reverse("portal:breakdown_detail", args=["bad id!"])).status_code == 404


@pytest.mark.django_db
def test_logging_a_breakdown_sends_south_african_time_and_is_audited(as_role, service):
    client, user = as_role(MANAGER)
    r = client.post(reverse("portal:breakdown_record"), {
        "asset_id": "TEST-FRIDGE-01", "occurred_at": "2026-10-17T08:00",
        "failure_mode": "compressor", "note": "not starting"})
    assert r.status_code == 200 and b"recorded" in r.content
    sent = [c for c in service.calls if c[0] == "POST" and c[1] == "/v1/maintenance/breakdowns"][0][3]
    assert sent["occurred_at"] == "2026-10-17T08:00:00+02:00"
    assert sent["reported_by"] == user.get_username()
    assert AuditEvent.objects.filter(action="breakdown_recorded", target_id="TEST-FRIDGE-01").exists()
    bad = client.post(reverse("portal:breakdown_record"), {"asset_id": "TEST-FRIDGE-01",
                                                           "occurred_at": "yesterday"})
    assert b"Not recorded" in bad.content


@pytest.mark.django_db
def test_recording_a_repair(as_role, service):
    client, _ = as_role(MANAGER)
    r = client.post(reverse("portal:breakdown_restore", args=[1]), {"restored_at": "2026-10-18T09:30"})
    assert b"back in service" in r.content
    assert AuditEvent.objects.filter(action="breakdown_restored").exists()


@pytest.mark.django_db
def test_predict_from_an_uploaded_csv(as_role, service):
    client, _ = as_role(MANAGER)
    csv = b"measured_at,temp_c\n2026-10-01T00:00:00+02:00,5.1\n2026-10-01T00:30:00+02:00,5.3\n"
    r = client.post(reverse("portal:breakdown_predict"), {
        "kind": "domestic_refrigerator",
        "readings": SimpleUploadedFile("fridge.csv", csv, content_type="text/csv")})
    assert r.status_code == 200 and b"41.0%" in r.content
    sent = [c for c in service.calls if c[1] == "/v1/ml/predict"][0][3]
    assert sent["readings"] == [{"measured_at": "2026-10-01T00:00:00+02:00", "temp_c": "5.1"},
                                {"measured_at": "2026-10-01T00:30:00+02:00", "temp_c": "5.3"}]
    empty = client.post(reverse("portal:breakdown_predict"), {
        "kind": "domestic_refrigerator",
        "readings": SimpleUploadedFile("e.csv", b"measured_at,temp_c\n", content_type="text/csv")})
    assert b"No readings found" in empty.content


@pytest.mark.django_db
def test_only_administrators_manage_the_model(as_role, service):
    client, _ = as_role(MANAGER)
    assert client.get(reverse("portal:ml_model")).status_code == 403
    assert client.post(reverse("portal:ml_retrain")).status_code == 403


@pytest.mark.django_db
def test_administrators_see_validation_retrain_and_roll_back(as_role, service):
    client, _ = as_role(ADMINISTRATOR)
    html = client.get(reverse("portal:breakdown")).content.decode()
    assert "Validation, versions" in html
    panel = client.get(reverse("portal:ml_model")).content.decode()
    assert "0.910" in panel and "baseline 0.50" in panel and "v0001" in panel
    assert b"Training started" in client.post(reverse("portal:ml_retrain")).content
    refused = client.post(reverse("portal:ml_promote", args=["v0001"]), {"reason": ""})
    assert b"Say why" in refused.content
    ok = client.post(reverse("portal:ml_promote", args=["v0001"]), {"reason": "roll back after review"})
    assert b"v0001 is now in production" in ok.content
    assert AuditEvent.objects.filter(action="ml_model_promoted", target_id="v0001").exists()
    assert client.post(reverse("portal:ml_promote", args=["nonsense"]),
                       {"reason": "abc"}).status_code == 200      # refused in the view


@pytest.mark.django_db
def test_before_the_first_model_the_page_says_it_is_training(as_role, service):
    service.no_model = True
    client, _ = as_role(MANAGER)
    html = client.get(reverse("portal:breakdown")).content.decode()
    assert "The first model is being trained" in html


@pytest.mark.django_db
def test_every_viewer_can_read_what_the_model_uses_and_its_limits(as_role, service):
    client, _ = as_role(MANAGER)
    html = client.get(reverse("portal:breakdown")).content.decode()
    assert "About this model" in html and "No information about any person is used" in html
    assert "It sees only what the probe sees." in html and "Who decides" in html
    assert "Main reason" in html and "+21.5 pts" in html


@pytest.mark.django_db
def test_uploaded_predictions_are_explained_too(as_role, service):
    client, _ = as_role(MANAGER)
    csv = b"measured_at,temp_c\n2026-10-01T00:00:00+02:00,5.1\n"
    r = client.post(reverse("portal:breakdown_predict"), {
        "kind": "domestic_refrigerator",
        "readings": SimpleUploadedFile("fridge.csv", csv, content_type="text/csv")})
    assert b"Why this prediction" in r.content


@pytest.mark.django_db
def test_administrators_see_what_the_model_relies_on(as_role, service):
    client, _ = as_role(ADMINISTRATOR)
    panel = client.get(reverse("portal:ml_model")).content.decode()
    assert "What the model relies on" in panel and "0.080" in panel


@pytest.mark.django_db
def test_an_id_number_in_a_breakdown_note_is_refused(as_role, service):
    client, _ = as_role(MANAGER)
    r = client.post(reverse("portal:breakdown_record"), {
        "asset_id": "TEST-FRIDGE-01", "occurred_at": "2026-10-17T08:00",
        "failure_mode": "compressor", "note": "reported by 8001015009087"})
    assert b"Not recorded" in r.content
    assert not [c for c in service.calls if c[1] == "/v1/maintenance/breakdowns" and c[0] == "POST"]
