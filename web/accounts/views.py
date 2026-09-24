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
                # Same status as a wrong password, so a lock cannot be used to
                # find out whether a username exists.
                return render(request, "accounts/login.html", {"form": LoginForm()}, status=401)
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
                # login() keeps the session of a returning user, so nothing from
                # an earlier sign-in may count towards this one.
                for key in ("cp_mfa_method", "cp_mfa_ok", "cp_privacy_ok", "cp_last_activity"):
                    request.session.pop(key, None)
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
        if step is not None and security.accept_totp_step(profile, step):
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


# ---------------------------------------------------------------------------
# POPIA: notice, choices, and the person's own information
# ---------------------------------------------------------------------------
from . import privacy as _privacy  # noqa: E402
from .models import PrivacyDecision, TrainingAcknowledgement  # noqa: E402


class PrivacyForm(forms.Form):
    acknowledged = forms.BooleanField(required=True, error_messages={
        "required": "Tick the box to confirm you have read the notice. Without it the platform cannot be used, "
                    "because the processing it describes is how the platform works."})
    consent_email = forms.BooleanField(required=False)
    email = forms.EmailField(required=False)
    consent_staff_number = forms.BooleanField(required=False)
    staff_number = forms.CharField(max_length=32, required=False, strip=True)

    def __init__(self, *args, has_staff_hash=False, **kwargs):
        self.has_staff_hash = has_staff_hash
        super().__init__(*args, **kwargs)

    def clean(self):
        d = super().clean()
        if d.get("consent_email") and not d.get("email"):
            self.add_error("email", "Type the email address you agree to us keeping, or untick the box.")
        if d.get("consent_staff_number") and not d.get("staff_number") and not self.has_staff_hash:
            self.add_error("staff_number", "Type your staff number, or untick the box.")
        return d


def _apply_choices(request, d: dict, *, require_ack: bool) -> PrivacyDecision:
    """Save the choices and make the stored data match them at once."""
    user = request.user
    profile = profile_for(user)
    before = _privacy.latest(user)
    with transaction.atomic():
        if d.get("consent_email"):
            user.email = d["email"]
        else:
            user.email = ""                               # withdrawn or never given: deleted now
        user.save(update_fields=["email"])
        if d.get("consent_staff_number"):
            if d.get("staff_number"):
                profile.staff_ref_hash = security.pseudonymise_staff_number(d["staff_number"])
        else:
            profile.staff_ref_hash = ""
        profile.save(update_fields=["staff_ref_hash"])
        decision = PrivacyDecision.objects.create(
            user=user, notice_version=_privacy.NOTICE_VERSION,
            acknowledged=bool(d.get("acknowledged")) or (not require_ack and bool(before and before.acknowledged)),
            consent_email=bool(d.get("consent_email")),
            consent_staff_number=bool(d.get("consent_staff_number")))
    if require_ack:
        record("privacy_acknowledged", request=request, target_type="privacy_notice",
               target_id=_privacy.NOTICE_VERSION)
    for field, label in (("consent_email", "email address"), ("consent_staff_number", "staff number")):
        was = bool(getattr(before, field, False)) if before else False
        now = getattr(decision, field)
        if now != was or (before is None and now):
            record("consent_given" if now else "consent_withdrawn", request=request,
                   target_type="consent", target_id=label, detail={"notice_version": _privacy.NOTICE_VERSION})
    request.session["cp_privacy_ok"] = _privacy.NOTICE_VERSION
    return decision


def _notice_ctx():
    return {"register": _privacy.REGISTER, "officer": _privacy.officer(),
            "version": _privacy.NOTICE_VERSION, "not_collected": _privacy.NOT_COLLECTED}


@login_not_required
@require_http_methods(["GET"])
def privacy_notice(request):
    """The notice itself, readable before signing in (s18: at or before collection)."""
    return render(request, "accounts/privacy_notice.html", _notice_ctx())


@never_cache
@require_http_methods(["GET", "POST"])
def privacy_confirm(request):
    profile = profile_for(request.user)
    before = _privacy.latest(request.user)
    initial = {"email": request.user.email,
               "consent_email": bool(before and before.consent_email),
               "consent_staff_number": bool(before and before.consent_staff_number)}
    form = PrivacyForm(request.POST if request.method == "POST" else None, initial=initial, has_staff_hash=bool(profile.staff_ref_hash))
    if request.method == "POST" and form.is_valid():
        _apply_choices(request, form.cleaned_data, require_ack=True)
        messages.success(request, "Thank you. You can see and change what is kept about you under My information.")
        return redirect("portal:home")
    ctx = _notice_ctx()
    ctx.update({"form": form, "existing_email": request.user.email,
                "existing_staff": bool(profile.staff_ref_hash), "renewal": before is not None})
    return render(request, "accounts/privacy_confirm.html", ctx)


def _my_data(user) -> dict:
    """Everything the platform database holds that is about this person (s23)."""
    from audit.models import AuditEvent
    from portal.actions_policy import label_of
    from portal.models import ActionRequest

    profile = profile_for(user)
    audit = AuditEvent.objects.filter(actor_id=user.pk).order_by("-seq")
    return {
        "account": {"username": user.get_username(), "first_name": user.first_name,
                    "last_name": user.last_name, "email": user.email,
                    "active": user.is_active, "date_joined": user.date_joined.isoformat(),
                    "last_login": user.last_login.isoformat() if user.last_login else None,
                    "roles": [g.name for g in user.groups.all()],
                    "staff_number_stored": "yes, as a scrambled value only" if profile.staff_ref_hash else "no",
                    "authenticator_set_up": profile.totp_confirmed},
        "privacy_decisions": [{"notice_version": d.notice_version, "acknowledged": d.acknowledged,
                               "consent_email": d.consent_email,
                               "consent_staff_number": d.consent_staff_number,
                               "decided_at": d.decided_at.isoformat()}
                              for d in PrivacyDecision.objects.filter(user=user)],
        "training_confirmations": [{"area": t.area, "statement_version": t.statement_version,
                                    "at": t.acknowledged_at.isoformat()}
                                   for t in TrainingAcknowledgement.objects.filter(user=user)],
        "action_requests_made": [{"ref": r.ref, "action": label_of(r.action),
                                  "status": r.get_status_display(),
                                  "created_at": r.created_at.isoformat()}
                                 for r in ActionRequest.objects.filter(requested_by=user)],
        "action_requests_signed": [{"ref": r.ref, "decision": r.get_status_display(),
                                    "at": r.decided_at.isoformat() if r.decided_at else None}
                                   for r in ActionRequest.objects.filter(decided_by=user)],
        "audit_trail": {"entries": audit.count(),
                        "recent": [{"seq": e.seq, "at": e.ts.isoformat(), "action": e.action,
                                    "target": f"{e.target_type}:{e.target_id}".strip(":"),
                                    "outcome": e.outcome, "ip": e.ip}
                                   for e in audit[:200]]},
    }


@never_cache
@require_http_methods(["GET", "POST"])
def my_information(request):
    profile = profile_for(request.user)
    before = _privacy.latest(request.user)
    initial = {"email": request.user.email, "acknowledged": True,
               "consent_email": bool(before and before.consent_email),
               "consent_staff_number": bool(before and before.consent_staff_number)}
    form = PrivacyForm(request.POST if request.method == "POST" else None, initial=initial, has_staff_hash=bool(profile.staff_ref_hash))
    if request.method == "POST":
        if request.POST.get("download") == "1":
            from audit.describe import describe
            from audit.models import AuditEvent
            from django.http import HttpResponse

            from .my_information_pdf import RECENT_AUDIT, build

            info = _privacy.officer()
            events = [(e.ts, describe(e), e.outcome) for e in
                      AuditEvent.objects.filter(actor_id=request.user.pk).order_by("-seq")[:RECENT_AUDIT]]
            pdf = build(_my_data(request.user), info.get("org") or "", info, events)
            record("personal_data_exported", request=request, target_type="user",
                   target_id=request.user.pk, detail={"format": "pdf"})
            resp = HttpResponse(pdf, content_type="application/pdf")
            safe = "".join(c for c in request.user.get_username() if c.isalnum() or c in "-_.") or "user"
            resp["Content-Disposition"] = f'attachment; filename="my-information-{safe}.pdf"'
            return resp
        if form.is_valid():
            _apply_choices(request, form.cleaned_data, require_ack=False)
            messages.success(request, "Saved. Anything you withdrew consent for has been deleted.")
            return redirect("accounts:my_information")
    ctx = _notice_ctx()
    ctx.update({"form": form, "data": _my_data(request.user), "decision": before,
                "existing_staff": bool(profile.staff_ref_hash)})
    return render(request, "accounts/my_information.html", ctx)
