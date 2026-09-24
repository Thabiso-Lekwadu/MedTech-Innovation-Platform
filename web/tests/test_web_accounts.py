"""Sign-in, second factor, lockout, rate limit, sessions."""
from __future__ import annotations

import time

import pytest
from django.core.cache import cache
from django.urls import reverse

from accounts import security
from accounts.models import Profile
from audit.models import AuditEvent
from portal.rbac import ADMINISTRATOR, CLINICAL, MANAGER
PASSWORD = "Unit-Test-Password-42"  # same as conftest.PASSWORD


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    cache.clear()
    yield
    cache.clear()


# --- TOTP against RFC 6238 Appendix B ---------------------------------------------------
RFC_KEY = b"12345678901234567890"


@pytest.mark.parametrize("epoch,expected8", [
    (59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"),
    (1234567890, "89005924"), (2000000000, "69279037"), (20000000000, "65353130"),
])
def test_totp_matches_the_rfc_vectors(epoch, expected8):
    assert security.hotp(RFC_KEY, epoch // 30, digits=8) == expected8


def test_a_code_cannot_be_used_twice():
    secret = security.new_secret()
    now = time.time()
    code = security.hotp(security._key(secret), security.current_step(now))
    step = security.verify_totp(secret, code, 0, now=now)
    assert step is not None
    assert security.verify_totp(secret, code, step, now=now) is None


def test_wrong_and_malformed_codes_are_refused():
    secret = security.new_secret()
    assert security.verify_totp(secret, "000000x", 0) is None
    assert security.verify_totp(secret, "", 0) is None


def test_second_factor_secrets_are_encrypted_at_rest():
    token = security.encrypt("JBSWY3DPEHPK3PXP")
    assert "JBSWY3DPEHPK3PXP" not in token
    assert security.decrypt(token) == "JBSWY3DPEHPK3PXP"
    assert security.decrypt("tampered" + token) is None


# --- sign-in -----------------------------------------------------------------------------
def _login(client, username, password=PASSWORD):
    return client.post(reverse("accounts:login"), {"username": username, "password": password})


@pytest.mark.django_db
def test_clinical_user_signs_in_without_a_second_factor(client, make_user, service):
    make_user("nurse", CLINICAL)
    r = _login(client, "nurse")
    assert r.status_code == 302
    r = client.get(reverse("portal:home"))
    assert r.status_code == 302 and r["Location"] == reverse("portal:monitor")
    assert AuditEvent.objects.filter(action="login", actor_username="nurse").exists()


@pytest.mark.parametrize("role", [MANAGER, ADMINISTRATOR])
@pytest.mark.django_db
def test_managers_and_administrators_cannot_pass_without_a_second_factor(role, client, make_user, service):
    make_user("boss", role)
    _login(client, "boss")
    for name in ("portal:monitor", "portal:weather", "portal:home"):
        r = client.get(reverse(name))
        assert r.status_code == 302 and r["Location"] == reverse("accounts:mfa_enrol"), name
    assert not service.calls


@pytest.mark.django_db
def test_enrolment_then_verification(client, make_user, service):
    make_user("boss", MANAGER)
    _login(client, "boss")
    client.get(reverse("accounts:mfa_enrol"))
    secret = client.session["cp_mfa_candidate"]
    code = security.hotp(security._key(secret), security.current_step())
    r = client.post(reverse("accounts:mfa_enrol"), {"code": code})
    assert r.status_code == 302
    prof = Profile.objects.get(user__username="boss")
    assert prof.totp_confirmed and secret not in prof.totp_secret_enc
    assert client.get(reverse("portal:monitor")).status_code == 200
    # Next sign-in asks for a code, and the one just used is refused.
    client.post(reverse("accounts:logout"))
    _login(client, "boss")
    assert client.get(reverse("portal:monitor"))["Location"] == reverse("accounts:mfa_verify")
    r = client.post(reverse("accounts:mfa_verify"), {"code": code})
    assert r.status_code == 200 and b"not accepted" in r.content


@pytest.mark.django_db
def test_lockout_after_repeated_failures(client, make_user, settings):
    make_user("nurse", CLINICAL)
    for _ in range(settings.COLDPROOF_LOCKOUT_THRESHOLD):
        assert _login(client, "nurse", "wrong-password").status_code == 401
    # Even the right password is refused while locked.
    assert _login(client, "nurse").status_code == 401     # same as a wrong password
    assert AuditEvent.objects.filter(action="account_locked").count() == 1
    prof = Profile.objects.get(user__username="nurse")
    prof.locked_until = None
    prof.save()
    assert _login(client, "nurse").status_code == 302


@pytest.mark.django_db
def test_unknown_usernames_are_not_recorded_verbatim(client, make_user):
    _login(client, "my-password-typed-in-the-wrong-box")
    ev = AuditEvent.objects.get(action="login_failed")
    assert "my-password" not in str(ev.payload())


@pytest.mark.django_db
def test_per_address_rate_limit(client, make_user, settings):
    settings.COLDPROOF_LOGIN_RATE = 3
    for _ in range(3):
        _login(client, "nobody", "x")
    assert _login(client, "nobody", "x").status_code == 429


@pytest.mark.django_db
def test_superuser_cannot_sign_in(client, make_user):
    make_user("root", None, is_superuser=True, is_staff=True)
    assert _login(client, "root").status_code == 401


@pytest.mark.django_db
def test_temporary_password_must_be_changed_first(client, make_user, service):
    make_user("nurse", CLINICAL, must_change=True)
    _login(client, "nurse")
    r = client.get(reverse("portal:monitor"))
    assert r["Location"] == reverse("accounts:password_change")
    new = "A-Much-Better-Passphrase-7"
    r = client.post(reverse("accounts:password_change"),
                    {"old_password": PASSWORD, "new_password1": new, "new_password2": new})
    assert r.status_code == 302
    assert client.get(reverse("portal:monitor")).status_code == 200


@pytest.mark.django_db
def test_sessions_end_after_the_absolute_lifetime(client, make_user, service, settings):
    make_user("nurse", CLINICAL)
    _login(client, "nurse")
    s = client.session
    s["cp_auth_at"] = time.time() - settings.COLDPROOF_SESSION_ABSOLUTE_S - 1
    s.save()
    r = client.get(reverse("portal:monitor"))
    assert r.status_code == 302 and r["Location"] == reverse("accounts:login")
    assert AuditEvent.objects.filter(action="session_expired").exists()


@pytest.mark.django_db
def test_sign_out_needs_a_post(client, make_user):
    make_user("nurse", CLINICAL)
    _login(client, "nurse")
    assert client.get(reverse("accounts:logout")).status_code == 405
    assert client.post(reverse("accounts:logout")).status_code == 302
    assert AuditEvent.objects.filter(action="logout").exists()


@pytest.mark.django_db
def test_csrf_is_enforced_on_sign_in(make_user):
    from django.test import Client
    c = Client(enforce_csrf_checks=True)
    make_user("nurse", CLINICAL)
    assert c.post(reverse("accounts:login"), {"username": "nurse",
                                              "password": PASSWORD}).status_code == 403


@pytest.mark.django_db
def test_promotion_mid_session_demands_the_second_factor_at_once(client, make_user, service):
    from django.contrib.auth.models import Group
    nurse = make_user("nurse", CLINICAL)
    _login(client, "nurse")
    assert client.get(reverse("portal:monitor")).status_code == 200
    nurse.groups.set([Group.objects.get(name=MANAGER)])
    r = client.get(reverse("portal:monitor"))
    assert r.status_code == 302 and r["Location"] == reverse("accounts:mfa_enrol")
