"""The Digital Twins tab shows how each twin did against reality."""
from __future__ import annotations

import pytest
from django.urls import reverse

from portal.rbac import ADMINISTRATOR

TWIN = {"asset_id": "F-1", "kind": "domestic_refrigerator", "facility_id": "CLIN-TEST-01",
        "doses": 10, "calibration_status": "field_calibrated", "confidence_note": "Calibrated.",
        "k": {"value": 0.9, "ci95_low": 0.8, "ci95_high": 1.0, "relative_sd": 0.05,
              "observations": 6},
        "calibrations_accepted": 6, "calibrations_rejected": 0,
        "drift": {"status": "stable", "detail": "No change."},
        "validation": {"field": {"episodes": 6, "mae_c": 0.41, "bias_c": -0.05,
                                 "coverage": 0.93},
                       "simulated": {"episodes": 0}, "note": "Validated."},
        "model_fit": {"status": "ok", "detail": "Fits."}}


@pytest.mark.django_db
def test_each_twin_shows_its_out_of_sample_check(as_role, service):
    service.twins = {"count": 1, "field_calibrated": 1, "degrading": [], "twins": [TWIN]}
    client, _ = as_role(ADMINISTRATOR)
    html = client.get(reverse("portal:twin")).content.decode()
    assert "Checked against reality" in html and "6 real warming episodes" in html
    assert "0.41 °C" in html and "93%" in html


@pytest.mark.django_db
def test_a_twin_whose_model_does_not_fit_says_so(as_role, service):
    bad = dict(TWIN, validation={"field": {"episodes": 0}, "simulated": {"episodes": 0},
                                 "note": "Not yet validated against a real warming episode."},
               model_fit={"status": "poor_fit", "detail": "4 of the last 5 warming episodes "
                                                          "did not fit the twin's model."})
    service.twins = {"count": 1, "field_calibrated": 0, "degrading": [], "twins": [bad]}
    client, _ = as_role(ADMINISTRATOR)
    html = client.get(reverse("portal:twin")).content.decode()
    assert "does not fit this appliance well" in html and "Not yet validated" in html
