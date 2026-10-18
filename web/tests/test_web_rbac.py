"""Access control is enforced on the server, on every route."""
from __future__ import annotations

import pytest
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from accounts.models import TrainingAcknowledgement
from audit.models import AuditEvent
from portal.rbac import (ADMINISTRATOR, AREAS, CLINICAL, MANAGER, PERMISSIONS,
                         ROLE_PERMISSIONS, TRAINING_STATEMENT_VERSION)

EXPECTED = {
    CLINICAL: {"monitor", "advisory", "actions"},
    MANAGER: {"monitor", "advisory", "actions", "simulation", "weather", "dispatch",
              "breakdown"},
    ADMINISTRATOR: {a.key for a in AREAS},
}


def test_the_matrix_is_the_one_the_brief_asked_for():
    for role, keys in EXPECTED.items():
        held = ROLE_PERMISSIONS[role]
        assert {a.key for a in AREAS if a.permission in held} == keys, role
    assert set(ROLE_PERMISSIONS[ADMINISTRATOR]) == set(PERMISSIONS)


@pytest.mark.parametrize("role", [CLINICAL, MANAGER, ADMINISTRATOR])
@pytest.mark.django_db
def test_every_area_answers_only_to_its_roles(role, as_role, service):
    client, user = as_role(role)
    if role == MANAGER:
        for area in ("simulation", "dispatch"):
            TrainingAcknowledgement.objects.create(user=user, area=area,
                                                   statement_version=TRAINING_STATEMENT_VERSION)
    for a in AREAS:
        r = client.get(reverse(a.url_name))
        if a.key in EXPECTED[role]:
            assert r.status_code == 200, (role, a.key, r.status_code)
        else:
            assert r.status_code == 403, (role, a.key, r.status_code)


@pytest.mark.django_db
def test_a_refusal_returns_no_data_and_is_audited(as_role, service):
    client, _ = as_role(CLINICAL)
    r = client.get(reverse("portal:twin"))
    assert r.status_code == 403
    assert not service.calls, "the service must not be called for a refused request"
    denied = AuditEvent.objects.filter(action="access_denied").first()
    assert denied is not None and denied.target_id == "twin" and denied.outcome == "denied"


@pytest.mark.django_db
def test_posting_to_a_refused_area_is_refused(as_role, service):
    client, _ = as_role(CLINICAL)
    r = client.post(reverse("portal:users"), {"username": "intruder", "role": ADMINISTRATOR})
    assert r.status_code == 403
    from django.contrib.auth import get_user_model
    assert not get_user_model().objects.filter(username="intruder").exists()


@pytest.mark.django_db
def test_navigation_lists_only_the_role_s_areas(as_role, service):
    client, _ = as_role(CLINICAL)
    html = client.get(reverse("portal:monitor")).content.decode()
    assert "Cold Chain Monitor" in html and "Guidance" in html
    for label in ("Digital Twin", "Validation Suite", "Dispatch", "Audit Trail", "Users"):
        assert label not in html


@pytest.mark.django_db
def test_every_route_is_either_public_by_design_or_checked(client):
    """Walk the whole URL configuration. A new view that forgets its check
    fails here rather than in a security review."""
    public = {"accounts:login", "accounts:privacy_notice"}
    signed_in_only = {"portal:home", "portal:training", "portal:help", "portal:help_doc", "portal:help_form", "portal:status"}
    account_pages = {"accounts:logout", "accounts:mfa_verify", "accounts:mfa_enrol",
                     "accounts:password_change", "accounts:privacy_confirm", "accounts:my_information"}

    def walk(resolver, ns=""):
        for p in resolver.url_patterns:
            if isinstance(p, URLResolver):
                yield from walk(p, f"{ns}{p.namespace}:" if p.namespace else ns)
            elif isinstance(p, URLPattern):
                yield f"{ns}{p.name}", p.callback

    seen = 0
    for name, view in walk(get_resolver()):
        seen += 1
        if name in public:
            assert getattr(view, "login_required", True) is False, name
            continue
        assert getattr(view, "login_required", True) is not False, f"{name} skips sign-in"
        if name in account_pages:
            continue
        if name in signed_in_only:
            assert getattr(view, "cp_signed_in_only", False), name
            continue
        assert getattr(view, "cp_area", None), f"{name} has no role check"
    assert seen >= 15


@pytest.mark.django_db
def test_anonymous_requests_go_to_sign_in_and_reach_nothing(client, service):
    for a in AREAS:
        r = client.get(reverse(a.url_name))
        assert r.status_code == 302 and "/account/sign-in/" in r["Location"], a.key
    assert not service.calls


@pytest.mark.django_db
def test_a_superuser_is_outside_the_matrix_and_gets_nothing(client, make_user, service, signed_in):
    su = make_user("root", None, is_superuser=True, is_staff=True)
    signed_in(client, su)
    for a in AREAS:
        assert client.get(reverse(a.url_name)).status_code == 403, a.key


@pytest.mark.django_db
def test_a_manager_must_acknowledge_training_before_dispatch(client, make_user, service, signed_in):
    mgr = make_user("mgr", MANAGER)
    signed_in(client, mgr)
    r = client.get(reverse("portal:dispatch"))
    assert r.status_code == 302 and reverse("portal:training", args=["dispatch"]) in r["Location"]
    r = client.post(reverse("portal:training", args=["dispatch"]), {})
    assert r.status_code == 200  # not confirmed, stays on the statement
    r = client.post(reverse("portal:training", args=["dispatch"]), {"confirm": "yes"})
    assert r.status_code == 302
    assert client.get(reverse("portal:dispatch")).status_code == 200
    # Simulation is a separate acknowledgement.
    assert client.get(reverse("portal:simulation")).status_code == 302
    assert AuditEvent.objects.filter(action="training_acknowledged", target_id="dispatch").exists()


@pytest.mark.django_db
def test_granting_a_permission_by_hand_is_reverted_on_resync(make_user):
    from django.contrib.auth.models import Group, Permission

    from portal.signals import sync_roles
    make_user("x", CLINICAL)
    clinical = Group.objects.get(name=CLINICAL)
    clinical.permissions.add(Permission.objects.get(codename="manage_users"))
    changes = sync_roles()
    assert CLINICAL in changes
    assert not clinical.permissions.filter(codename="manage_users").exists()
