"""Sign-in, second factor, password change, sign-out."""
from __future__ import annotations

import time

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.forms import PasswordChangeForm
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils.safestring import mark_safe
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_POST

from audit.service import client_ip, record

from . import security
from .models import Profile

GENERIC_FAILURE = ("Sign-in failed. Check your username and password. After "
                   "{n} failed attempts an account is locked for {m} minutes.")


class LoginForm(forms.Form):
    username = forms.CharField(max_length=150, strip=True,
                               widget=forms.TextInput(attrs={"autocomplete": "username",
                                                             "autofocus": True}))
    password = forms.CharField(max_length=256, strip=False,
                               widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class CodeForm(forms.Form):
    code = forms.RegexField(regex=r"^\s*\d{3}\s?\d{3}\s*$", max_length=8,
                            error_messages={"invalid": "Enter the six-digit code."},
                            widget=forms.TextInput(attrs={"autocomplete": "one-time-code",
                                                          "inputmode": "numeric",
                                                          "autofocus": True}))


def profile_for(user) -> Profile:
    profile, _ = Profile.objects.get_or_create(user=user)
    return profile


def _failure_message() -> str:
    return GENERIC_FAILURE.format(n=settings.COLDPROOF_LOCKOUT_THRESHOLD,
                                  m=settings.COLDPROOF_LOCKOUT_MINUTES)


@login_not_required
@never_cache
@csrf_protect
@require_http_methods(["GET", "HEAD", "POST"])
def login_view(request):
    if request.user.is_authenticated:
        return redirect("portal:home")
    form = LoginForm(request.POST or None)
    status = 200
    if request.method == "POST":
        if security.rate_limited(client_ip(request)):
            record("login_failed", request=request, outcome="denied",
                   detail={"reason": "rate limit for this address"})
            messages.error(request, "Too many sign-in attempts from this device. "
                                    "Wait a few minutes and try again.")
            return render(request, "accounts/login.html", {"form": LoginForm()}, status=429)
        if form.is_valid():
            username = form.cleaned_data["username"]
            User = get_user_model()
            existing = User.objects.filter(username__iexact=username).first()
            profile = profile_for(existing) if existing else None
            if profile is not None and profile.is_locked():
                record("login_failed", request=request, user=None, username=existing.username,
                       outcome="denied", target_type="user", target_id=existing.pk,
                       detail={"reason": "account locked"})
                messages.error(request, _failure_message())
                return render(request, "accounts/login.html", {"form": LoginForm()}, status=403)
            user = authenticate(request, username=existing.username if existing else username,
                                password=form.cleaned_data["password"])
            if user is None or user.is_superuser:
                if profile is not None:
                    locked = security.register_failure(profile)
                    record("login_failed", request=request, username=existing.username,
                           outcome="failure", target_type="user", target_id=existing.pk,
                           detail={"reason": "superuser accounts are not permitted"
                                   if (user is not None) else "wrong password"})
                    if locked:
                        record("account_locked", request=request, username=existing.username,
                               outcome="success", target_type="user", target_id=existing.pk,
                               detail={"minutes": settings.COLDPROOF_LOCKOUT_MINUTES})
                else:
                    # An unknown name is recorded without the text typed: people
                    # type their password into the username box.
                    record("login_failed", request=request, outcome="failure",
                           detail={"reason": "unknown username"})
                messages.error(request, _failure_message())
                status = 401
            else:
                security.clear_failures(profile)
                login(request, user)   # rotates the session key
                request.session["cp_auth_at"] = time.time()
                request.session["cp_mfa_ok"] = False
                record("login", request=request, user=user,
                       detail={"second_factor_pending": True})
                return redirect("portal:home")
        else:
            status = 400
    return render(request, "accounts/login.html", {"form": form}, status=status)


@require_POST
def logout_view(request):
    record("logout", request=request)
    logout(request)
    messages.info(request, "You have signed out.")
    return redirect("accounts:login")


@never_cache
@require_http_methods(["GET", "POST"])
def mfa_verify(request):
    profile = profile_for(request.user)
    if not profile.totp_confirmed:
        return redirect("accounts:mfa_enrol")
    if request.session.get("cp_mfa_ok"):
        return redirect("portal:home")
    form = CodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        secret = security.decrypt(profile.totp_secret_enc)
        step = security.verify_totp(secret, form.cleaned_data["code"],
                                    profile.totp_last_step) if secret else None
        if step is not None:
            profile.totp_last_step = step
            profile.save(update_fields=["totp_last_step"])
            security.clear_failures(profile)
            request.session.cycle_key()
            request.session["cp_mfa_ok"] = True
            request.session["cp_mfa_method"] = "totp"
            record("mfa_verified", request=request)
            return redirect("portal:home")
        locked = security.register_failure(profile)
        record("mfa_failed", request=request, outcome="failure")
        if locked:
            record("account_locked", request=request, detail={"reason": "second factor"})
            logout(request)
            messages.error(request, _failure_message())
            return redirect("accounts:login")
        form.add_error("code", "That code was not accepted. Codes change every 30 seconds.")
    return render(request, "accounts/mfa_verify.html", {"form": form})


@never_cache
@require_http_methods(["GET", "POST"])
def mfa_enrol(request):
    profile = profile_for(request.user)
    if profile.totp_confirmed:
        return redirect("accounts:mfa_verify")
    # The candidate secret lives only in the session until it is proved with a
    # code, so an abandoned enrolment leaves nothing behind.
    secret = request.session.get("cp_mfa_candidate")
    if not secret:
        secret = security.new_secret()
        request.session["cp_mfa_candidate"] = secret
    form = CodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        step = security.verify_totp(secret, form.cleaned_data["code"], 0)
        if step is not None:
            with transaction.atomic():
                profile.totp_secret_enc = security.encrypt(secret)
                profile.totp_confirmed = True
                profile.totp_last_step = step
                profile.save(update_fields=["totp_secret_enc", "totp_confirmed", "totp_last_step"])
                del request.session["cp_mfa_candidate"]
                request.session.cycle_key()
                request.session["cp_mfa_ok"] = True
                request.session["cp_mfa_method"] = "totp"
                record("mfa_enrolled", request=request)
            messages.success(request, "Your authenticator app is set up.")
            return redirect("portal:home")
        form.add_error("code", "That code did not match. Check the app shows ColdProof SA "
                               "and try the current code.")
    uri = security.provisioning_uri(secret, request.user.get_username())
    svg = security.qr_svg(uri)
    grouped = " ".join(secret[i:i + 4] for i in range(0, len(secret), 4))
    return render(request, "accounts/mfa_enrol.html", {
        "form": form, "qr": mark_safe(svg) if svg else None,  # noqa: S308 - segno output, no user text
        "secret": grouped})


@never_cache
@require_http_methods(["GET", "POST"])
def password_change(request):
    profile = profile_for(request.user)
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        profile.must_change_password = False
        profile.save(update_fields=["must_change_password"])
        record("password_changed", request=request)
        messages.success(request, "Password changed.")
        return redirect("portal:home")
    return render(request, "accounts/password_change.html",
                  {"form": form, "forced": profile.must_change_password})
