"""Session rules that apply to every request after sign-in."""
from __future__ import annotations

import time

from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse

from audit.service import record

#: Paths a signed-in user may reach before the second factor is satisfied.
_PRE_MFA = ("accounts:mfa_verify", "accounts:mfa_enrol", "accounts:logout")
#: Paths reachable while a password change is outstanding.
_PRE_PASSWORD = _PRE_MFA + ("accounts:password_change",)


def _allowed(request, names) -> bool:
    path = request.path_info
    if path.startswith("/" + settings.STATIC_URL.lstrip("/")):
        return True
    return any(path == reverse(n) for n in names)


class SessionPolicyMiddleware:
    """An absolute session lifetime on top of Django's idle timeout.

    The idle limit (SESSION_COOKIE_AGE, refreshed every request) ends a session
    left open on a shared clinic PC. The absolute limit ends one that is kept
    alive all day, so a stolen session cookie has a bounded life whatever its
    holder does.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            now = time.time()
            started = request.session.get("cp_auth_at")
            last = request.session.get("cp_last_activity", started)
            reason = None
            if started is None:
                reason = "no start time"
            elif now - float(started) > settings.COLDPROOF_SESSION_ABSOLUTE_S:
                reason = "absolute lifetime"
            elif now - float(last) > settings.SESSION_COOKIE_AGE:
                # The pages refresh themselves every few seconds, and each
                # refresh renews the session cookie. Only what a person does
                # counts as activity here, so a screen left open still signs out.
                reason = "idle"
            if reason:
                record("session_expired", request=request, detail={"reason": reason})
                logout(request)
                if request.headers.get("HX-Request"):
                    from django.http import HttpResponse
                    resp = HttpResponse(status=204)
                    resp["HX-Redirect"] = reverse("accounts:login")
                    return resp
                return redirect("accounts:login")
            if request.headers.get("X-CP-Background") != "1":
                request.session["cp_last_activity"] = now
        return self.get_response(request)


class SecondFactorMiddleware:
    """Nothing but the second-factor pages until the second factor is done,
    then nothing but the password page until a temporary password is changed.

    This runs on every route, so no view can forget to check it.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            if not _allowed(request, _PRE_MFA):
                from portal.rbac import requires_second_factor
                profile = getattr(user, "coldproof_profile", None)
                # Checked on every request, not once at sign-in, so a Clinical
                # User promoted to Manager mid-session is stopped at once.
                if requires_second_factor(user):
                    if request.session.get("cp_mfa_method") != "totp":
                        request.session["cp_mfa_ok"] = False
                        if profile is not None and profile.totp_confirmed:
                            return redirect("accounts:mfa_verify")
                        return redirect("accounts:mfa_enrol")
                elif not request.session.get("cp_mfa_ok"):
                    request.session["cp_mfa_ok"] = True
            profile = getattr(user, "coldproof_profile", None)
            if (profile is not None and profile.must_change_password
                    and not _allowed(request, _PRE_PASSWORD)):
                return redirect("accounts:password_change")
        return self.get_response(request)


class HtmxRedirectMiddleware:
    """A live panel asking for an update after the session has ended gets a
    redirect to the sign-in page. Swapped into the panel, that would draw a
    sign-in form inside the monitor. Tell htmx to navigate the whole page
    instead."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (request.headers.get("HX-Request") == "true" and response.status_code in (301, 302)
                and response.get("Location", "").startswith("/account/")):
            from django.http import HttpResponse
            out = HttpResponse(status=204)
            out["HX-Redirect"] = response["Location"]
            return out
        return response


#: Paths reachable before the privacy notice is confirmed.
_PRE_PRIVACY = _PRE_PASSWORD + ("accounts:privacy_notice", "accounts:privacy_confirm")


class PrivacyNoticeMiddleware:
    """After sign-in, the second factor and any password change, nothing but the
    privacy notice until the person has confirmed the current version (POPIA
    s18). A new notice version asks again."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .privacy import NOTICE_VERSION, needs_notice

        user = getattr(request, "user", None)
        if (user is not None and user.is_authenticated and request.session.get("cp_mfa_ok")
                and request.session.get("cp_privacy_ok") != NOTICE_VERSION
                and not _allowed(request, _PRE_PRIVACY)):
            profile = getattr(user, "coldproof_profile", None)
            if not (profile is not None and profile.must_change_password):
                if needs_notice(user):
                    if request.headers.get("HX-Request"):
                        from django.http import HttpResponse
                        resp = HttpResponse(status=204)
                        resp["HX-Redirect"] = reverse("accounts:privacy_confirm")
                        return resp
                    return redirect("accounts:privacy_confirm")
                request.session["cp_privacy_ok"] = NOTICE_VERSION
        return self.get_response(request)
