"""Fixtures for the platform tests: users in each role, a signed-in client
that has passed the second factor, and a fake ColdProof service."""
from __future__ import annotations

import time

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

from accounts.models import Profile
from portal.rbac import ADMINISTRATOR, CLINICAL, MANAGER
from portal.signals import sync_roles

PASSWORD = "Unit-Test-Password-42"

ASSET = {
    "asset_id": "TEST-FRIDGE-01", "facility_id": "CLIN-TEST-01", "kind": "domestic_refrigerator",
    "appliance_model": "Test fridge", "disposition": "usable", "reason": "within_specification",
    "last_temp_c": 5.0, "minutes_to_limit": 90.0, "probe_origin": "local_sim",
    "sensor_fresh": True, "doses": 10,
    "priority": {"tier_key": "watch", "tier_label": "Watch", "headline": "Fine for now.",
                 "reasons": ["Fine for now."]},
    "limits": {"lower_c": 2.0, "upper_c": 8.0},
    "exposure": {"mkt_c": 5.0, "vvm_budget_used_fraction": 0.01, "freeze_event": False},
    "calibration": {"field_calibrated": False, "calibration_status": "uncalibrated"},
    "product_detail": {"display_name": "Test vaccine"},
}


ML_PREDICTION = {"asset_id": "TEST-FRIDGE-01", "kind": "domestic_refrigerator", "status": "ok",
                 "p_7d": 0.05, "p_30d": 0.41, "p_90d": 0.85, "median_days": 37.0,
                 "rmst_days": 51.0, "tier": "high", "coverage_7d": 0.98,
                 "as_of": "2026-10-18T10:00:00+00:00", "model_version": "v0002",
                 "why": "The model puts this appliance's chance of a breakdown in the next 30 days "
                        "at 41.0%, against 2.0% for a typical appliance.",
                 "top_factors": [{"label": "Time above its upper limit, last 7 days",
                                  "value": "12%", "points": 21.5}]}
ML_EXPLANATION = {
    "method": "baseline_shapley_permutation", "method_text": "Compared with a typical appliance.",
    "typical_risk": 0.02, "risk": 0.41, "difference": 0.39, "sum_of_contributions": 0.39,
    "summary": "The model puts this appliance's chance of a breakdown in the next 30 days at "
               "41.0%, against 2.0% for a typical appliance. The main reasons it is higher: "
               "time above its upper limit, last 7 days.",
    "all": [{"feature": "frac_above_7d", "label": "Time above its upper limit, last 7 days",
             "value_text": "12%", "typical_text": "2.0%", "where_text": "higher than 95% of appliances",
             "percentile": 95.0, "contribution": 0.30},
            {"feature": "days_since_repair", "label": "Days since installed or last repaired",
             "value_text": "40 days", "typical_text": "81 days", "where_text": "lower than 70% of appliances",
             "percentile": 30.0, "contribution": -0.04}]}


class FakeService:
    """Records every call the platform makes and answers like the service."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict | None, dict | None]] = []
        self.down = False
        self.fail_remove = False
        self.unconfigured = False
        self.ref_version = 1
        self.no_model = False
        self.twins = None

    def __call__(self, method, path, *, params=None, json=None, timeout=None):
        from portal import backend
        self.calls.append((method, path, params, json))
        if self.down:
            raise backend.BackendUnavailable("The ColdProof service is not answering.")
        if path == "/v1/deployment/reference":
            if self.unconfigured:
                return {"configured": False, "reference": None, "history": []}
            return {"configured": True, "facilities_in_scope": 2, "history": [],
                    "reference": {"facility_id": "CLIN-TEST-01", "name": "Test Clinic",
                                  "city_label": "Testville", "radius_km": 30.0,
                                  "lon": 24.7, "lat": -28.7, "saws_areas": ["Testville"],
                                  "version": self.ref_version}}
        if path == "/v1/assets":
            return {"count": 1, "assets": [ASSET],
                    "summary": {"appliances": 1, "act_now": 0, "at_risk": 0,
                                "headline": "0 appliance(s) need action now."}}
        if path == "/v1/assets/TEST-FRIDGE-01":
            return ASSET
        if path.startswith("/v1/assets/") and path.endswith("/history"):
            return {"asset_id": "TEST-FRIDGE-01", "readings": [
                {"ts": "2026-09-24T08:00:00+00:00", "temp_c": 5.0, "probe_origin": "local_sim"},
                {"ts": "2026-09-24T08:05:00+00:00", "temp_c": 5.4, "probe_origin": "local_sim"},
            ]}
        if method == "POST" and path == "/v1/assets/TEST-FRIDGE-01/stock":
            return {"added": {"batch_id": "TEST-FRIDGE-01-B1", "doses": (json or {}).get("doses", 0),
                              "disposition": "usable"}}
        if method == "POST" and path.startswith("/v1/assets/TEST-FRIDGE-01/stock/") and path.endswith("/remove"):
            body = json or {}
            if self.fail_remove:
                raise backend.BackendError(409, "The batch has already been removed.")
            return {"doses_removed": body.get("doses", 10), "reason": body.get("reason"),
                    "exposure_at_removal": {"disposition": "usable"}}
        if path.startswith("/v1/assets/"):
            raise backend.BackendError(404, "Unknown asset")
        if path == "/v1/ml/status":
            return {"production_version": "v0002", "provenance": "simulated",
                    "trained_on_simulated_data": True, "last_training": "2026-10-18T10:00:00+00:00",
                    "next_training_reason": None, "cooldown_until": None, "last_error": None,
                    "policy": {"retrain_after_new_readings": 5000, "retrain_every_hours": 24.0}}
        if path == "/v1/ml/predictions" and method == "GET":
            if self.no_model:
                raise backend.BackendError(503, "No breakdown model is in production yet.")
            return {"model_version": "v0002", "provenance": "simulated",
                    "provenance_note": "Trained on a SIMULATED run-to-failure fleet.",
                    "predictions": [ML_PREDICTION,
                                    {"asset_id": "BOX-01", "kind": "cooler_box",
                                     "status": "not_applicable", "p_30d": None}]}
        if path == "/v1/ml/predictions/TEST-FRIDGE-01":
            return dict(ML_PREDICTION, survival_curve=[
                {"day": d, "survival": 1 - p, "p_breakdown": p}
                for d, p in ((0, 0), (7, .05), (14, .12), (30, .41), (60, .7), (90, .85))],
                features={"temp_mean_7d": 7.2, "frac_above_7d": 0.12, "excursions_30d": 9.0},
                explanation=ML_EXPLANATION, breakdowns=[])
        if path == "/v1/ml/predictions/TEST-FRIDGE-01/history":
            return {"asset_id": "TEST-FRIDGE-01", "history": [
                {"scored_at": "2026-10-18T10:00:00+00:00", "model_version": "v0002",
                 "status": "ok", "p_30d": 0.41, "tier": "high",
                 "top_factors": ML_PREDICTION["top_factors"]}]}
        if path == "/v1/maintenance/breakdowns" and method == "GET":
            return {"count": 1, "breakdowns": [{"id": 1, "asset_id": "TEST-FRIDGE-01",
                                                "occurred_at": "2026-10-01T06:00:00+00:00",
                                                "restored_at": None, "failure_mode": "door_seal",
                                                "reported_by": "tech"}]}
        if path == "/v1/maintenance/breakdowns" and method == "POST":
            return {"id": 2, "created": True, **(json or {})}
        if path == "/v1/maintenance/breakdowns/1/restore":
            return {"id": 1, "asset_id": "TEST-FRIDGE-01", **(json or {})}
        if path == "/v1/ml/predict":
            return dict(ML_PREDICTION, survival_curve=[{"day": 0, "p_breakdown": 0},
                                                       {"day": 30, "p_breakdown": .4}],
                        explanation=ML_EXPLANATION,
                        data_quality={"received": 3, "kept": 2,
                                      "quarantined": {"out_of_range": 1}})
        if path == "/v1/ml/model":
            return {"version": "v0002", "provenance": {"label": "simulated", "rule": "Rule."},
                    "intended_use": "Ranks appliances by breakdown risk.",
                    "limitations": ["It sees only what the probe sees."],
                    "explainability": {
                        "inputs_note": "No information about any person is used.",
                        "local_method_text": "Baseline Shapley values.",
                        "global_method_text": "Permutation importance.",
                        "global_importance": [{"feature": "frac_above_7d",
                                               "label": "Time above its upper limit, last 7 days",
                                               "importance": 0.08}]},
                    "metrics": {"candidate": {"c_index": 0.91, "integrated_brier": 0.084,
                                              "breakdowns": 32, "appliances": 48},
                                "baseline": {"c_index": 0.5, "integrated_brier": 0.173}},
                    "gate": {"passed": True, "checks": [
                        {"check": "beats_life_table_baseline", "passed": True, "detail": "x"}]}}
        if path == "/v1/ml/models":
            return {"production": "v0002", "versions": [
                {"version": "v0001", "stage": "archived", "c_index": 0.9},
                {"version": "v0002", "stage": "production", "c_index": 0.91}]}
        if path in ("/v1/ml/retrain",) or (path.startswith("/v1/ml/models/")
                                           and path.endswith("/promote")):
            return {"accepted": True, "production": path.split("/")[-2]}
        if path == "/v1/briefing":
            return {"markdown": "# Briefing\n\n**Disposition: USABLE**\n\n1. Keep monitoring.",
                    "mode": "deterministic"}
        if path == "/v1/twins":
            return self.twins or {"count": 0, "field_calibrated": 0, "twins": []}
        if path == "/v1/validation/run":
            return {"headline": "20 checks", "generated_at": "2026-09-24T08:00:00",
                    "tally": {"PASS": 1}, "checks": []}
        if path == "/v1/products":
            return {"hexavalent_dtp_hepb_hib_ipv": {"label": "Hexavalent", "storage_window_c": [2.0, 8.0],
                                                   "freeze_sensitive": True, "target_min_c": 2.0,
                                                   "target_max_c": 8.0}}
        if path == "/v1/facilities":
            return {"facilities": [
                {"facility_id": "DEP-TEST-01", "name": "Test Depot", "province": "Test"},
                {"facility_id": "CLIN-TEST-01", "name": "Test Clinic", "province": "Test"}]}
        if path == "/v1/rooms" and method == "GET":
            return {"rooms": [{"room_id": "PHARM-ROOM", "facility_id": "CLIN-TEST-01",
                               "name": "Pharmacy", "appliances": ["TEST-FRIDGE-01"],
                               "latest": {"ambient_c": 23.4, "mains_power": 1,
                                          "measured_at": "2026-10-24T10:00:00+00:00"}}]}
        if path == "/v1/rooms" and method == "POST":
            return {"registered": True, **(json or {})}
        if path == "/v1/storage/causes":
            return {"causes": [{"key": "load_reduction", "label": "Load reduction", "guidance": "g"}]}
        if method == "GET":
            # Every other read: an empty answer, which each panel must render
            # as "nothing yet" rather than fail on.
            return {}
        raise AssertionError(f"unexpected service call {method} {path}")


@pytest.fixture()
def service(monkeypatch):
    fake = FakeService()
    monkeypatch.setattr("portal.backend._call", fake)
    return fake


@pytest.fixture()
def make_user(db):
    sync_roles()

    def make(username: str, role: str | None, *, must_change=False, mfa=False, privacy=True, **extra):
        User = get_user_model()
        user = User.objects.create_user(username=username, password=PASSWORD, **extra)
        Profile.objects.create(user=user, must_change_password=must_change)
        if role:
            user.groups.set([Group.objects.get(name=role)])
        if privacy:
            from accounts.models import PrivacyDecision
            from accounts.privacy import NOTICE_VERSION
            PrivacyDecision.objects.create(user=user, notice_version=NOTICE_VERSION, acknowledged=True)
        if mfa:
            from accounts import security
            p = user.coldproof_profile
            p.totp_secret_enc = security.encrypt("JBSWY3DPEHPK3PXP")
            p.totp_confirmed = True
            p.save()
        return user

    return make


def signed_in(client, user, privacy=True):
    """A session exactly as a real sign-in leaves it, second factor done."""
    client.force_login(user)
    session = client.session
    session["cp_auth_at"] = time.time()
    session["cp_mfa_ok"] = True
    session["cp_mfa_method"] = "totp"
    if privacy:
        from accounts.privacy import NOTICE_VERSION
        session["cp_privacy_ok"] = NOTICE_VERSION
    session.save()
    return client


@pytest.fixture(name="signed_in")
def _signed_in_fixture():
    return signed_in


@pytest.fixture()
def as_role(client, make_user):
    def _as(role):
        user = make_user(f"user-{role.split()[0].lower()}", role)
        return signed_in(client, user), user
    return _as


ROLE_NAMES = (CLINICAL, MANAGER, ADMINISTRATOR)


@pytest.fixture(autouse=True)
def _fresh_shared_reads():
    from portal import backend
    backend.forget_shared()
    yield
    backend.forget_shared()
