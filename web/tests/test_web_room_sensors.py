"""Registering room sensors from the platform."""
from __future__ import annotations

import pytest
from django.urls import reverse

from audit.models import AuditEvent
from portal.rbac import ADMINISTRATOR, CLINICAL


@pytest.mark.django_db
def test_rooms_are_listed_with_their_reading_and_appliances(as_role, service):
    client, _ = as_role(ADMINISTRATOR)
    html = client.get(reverse("portal:room_sensors")).content.decode()
    assert "PHARM-ROOM" in html and "23.4 °C" in html and "TEST-FRIDGE-01" in html


@pytest.mark.django_db
def test_a_room_sensor_is_registered_at_the_reference_place_and_audited(as_role, service):
    client, _ = as_role(ADMINISTRATOR)
    r = client.post(reverse("portal:room_sensor_submit"),
                    {"room_id": "WARD3-ROOM", "name": "Ward 3", "sensor": "tmp117"})
    assert r.status_code == 200 and b"registered at" in r.content
    sent = [c for c in service.calls if c[0] == "POST" and c[1] == "/v1/rooms"][-1][3]
    assert sent == {"room_id": "WARD3-ROOM", "facility_id": "CLIN-TEST-01",
                    "name": "Ward 3", "sensor": "tmp117"}
    assert AuditEvent.objects.filter(action="room_sensor_registered", target_id="WARD3-ROOM").exists()
    bad = client.post(reverse("portal:room_sensor_submit"), {"room_id": "../x"})
    assert b"room_id" in bad.content


@pytest.mark.django_db
def test_clinical_users_cannot_register_room_sensors(as_role, service):
    client, _ = as_role(CLINICAL)
    assert client.post(reverse("portal:room_sensor_submit"), {"room_id": "R"}).status_code == 403
