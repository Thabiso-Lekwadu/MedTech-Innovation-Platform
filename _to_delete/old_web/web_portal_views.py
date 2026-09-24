"""Portal pages. Every one is wrapped in `area()` (see decorators.py)."""
from __future__ import annotations

import csv
import re

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import transaction
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import Profile, TrainingAcknowledgement
from accounts.security import generate_temporary_password, pseudonymise_staff_number
from audit.models import AuditEvent
from audit.service import record, verify_chain

from . import backend
from .decorators import area, signed_in_only
from .rbac import (AREAS_BY_KEY, MANAGER, ROLES, TRAINING_STATEMENT_VERSION, areas_for,
                   primary_role, roles_of)
from .render import briefing_html, temperature_svg

ASSET_ID = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")

TIER_CLASS = {"act_now": "tier-act", "at_risk": "tier-risk", "watch": "tier-watch",
              "ok": "tier-ok"}


def _service_error(request, exc: Exception, template: str, context: dict | None = None,
                   status: int = 503):
    ctx = {"service_error": str(exc)}
    ctx.update(context or {})
    return render(request, template, ctx, status=status)


# ---------------------------------------------------------------------------
@signed_in_only
def home(request):
    allowed = areas_for(request.user)
    if not allowed:
        return render(request, "portal/no_role.html", status=403)
    return redirect(allowed[0].url_name)


# --- Cold Chain Monitor ---------------------------------------------------------------
@area("monitor")
def monitor(request):
    try:
        data = backend.get("/v1/assets")
    except (backend.BackendUnavailable, backend.BackendError) as exc:
        return _service_error(request, exc, "portal/monitor.html")
    rows = []
    for a in data.get("assets", []):
        pr = a.get("priority") or {}
        rows.append({
            "asset_id": a.get("asset_id"), "facility_id": a.get("facility_id"),
            "model": a.get("appliance_model") or a.get("kind", ""),
            "disposition": a.get("disposition", "unknown"),
            "last_temp_c": a.get("last_temp_c"), "minutes": a.get("minutes_to_limit"),
            "tier_key": pr.get("tier_key", ""), "tier_label": pr.get("tier_label", ""),
            "tier_class": TIER_CLASS.get(pr.get("tier_key", ""), ""),
            "headline": pr.get("headline", ""), "origin": a.get("probe_origin") or "none",
            "fresh": a.get("sensor_fresh"), "doses": a.get("doses"),
        })
    return render(request, "portal/monitor.html", {
        "rows": rows, "summary": data.get("summary") or {},
        "simulated": any(r["origin"] == "local_sim" for r in rows)})


@area("monitor")
def monitor_asset(request, asset_id: str):
    if not ASSET_ID.match(asset_id):
        raise Http404
    try:
        asset = backend.get(f"/v1/assets/{asset_id}")
        history = backend.get(f"/v1/assets/{asset_id}/history")
    except backend.BackendError as exc:
        if exc.status == 404:
            raise Http404 from exc
        return _service_error(request, exc, "portal/asset.html")
    except backend.BackendUnavailable as exc:
        return _service_error(request, exc, "portal/asset.html")
    limits = asset.get("limits") or {}
    readings = history.get("readings") or []
    return render(request, "portal/asset.html", {
        "a": asset, "limits": limits, "priority": asset.get("priority") or {},
        "exposure": asset.get("exposure") or {}, "calibration": asset.get("calibration") or {},
        "product_name": ((asset.get("product_detail") or {}).get("display_name")
                         or asset.get("product") or "n/a"),
        "chart": temperature_svg(readings, limits.get("lower_c"), limits.get("upper_c")),
        "reading_count": len(readings),
        "recent": list(reversed(readings[-10:])),
    })


# --- AI Advisory ------------------------------------------------------------------------
class AdvisoryForm(forms.Form):
    asset_id = forms.RegexField(regex=ASSET_ID, max_length=64)


@area("advisory")
@require_http_methods(["GET", "POST"])
def advisory(request):
    try:
        assets = backend.get("/v1/assets").get("assets", [])
        status = backend.get("/v1/ai/status")
    except (backend.BackendUnavailable, backend.BackendError) as exc:
        return _service_error(request, exc, "portal/advisory.html")
    choices = [(a["asset_id"], f'{a["asset_id"]} ({a.get("facility_id", "")})') for a in assets]
    form = AdvisoryForm(request.POST or request.GET or None)
    briefing = None
    if request.method == "POST" and form.is_valid():
        asset_id = form.cleaned_data["asset_id"]
        if asset_id not in {c[0] for c in choices}:
            form.add_error("asset_id", "Choose an appliance from the list.")
        else:
            # Only the identifier crosses to the service. The service assembles
            # the figures from its own record and the deterministic engine has
            # already decided the disposition; the briefing only explains it.
            try:
                result = backend.post("/v1/ai/advisory", {"asset_id": asset_id},
                                      timeout=_advisory_timeout())
            except (backend.BackendUnavailable, backend.BackendError) as exc:
                return _service_error(request, exc, "portal/advisory.html",
                                      {"form": form, "choices": choices, "status": status})
            record("advisory_requested", request=request, target_type="asset",
                   target_id=asset_id, detail={"mode": result.get("mode", "")})
            briefing = {"html": briefing_html(result.get("markdown", "")),
                        "mode": result.get("mode"), "model": result.get("model"),
                        "asset_id": asset_id}
    return render(request, "portal/advisory.html", {
        "form": form, "choices": choices, "status": status, "briefing": briefing,
        "selected": form.data.get("asset_id", "") if form.is_bound else ""})


def _advisory_timeout() -> float:
    from django.conf import settings
    return settings.COLDPROOF_ADVISORY_TIMEOUT_S


# --- Digital Twin (Administrator, read-only) ----------------------------------------------
@area("twin")
def twin(request):
    try:
        data = backend.get("/v1/twins")
    except (backend.BackendUnavailable, backend.BackendError) as exc:
        return _service_error(request, exc, "portal/twin.html")
    return render(request, "portal/twin.html", {"data": data, "twins": data.get("twins", [])})


# --- Validation Suite (Administrator) -------------------------------------------------------
@area("validation")
def validation(request):
    run = request.GET.get("run") == "1"
    report = None
    if run:
        try:
            report = backend.get("/v1/validation/run")
        except (backend.BackendUnavailable, backend.BackendError) as exc:
            return _service_error(request, exc, "portal/validation.html")
    return render(request, "portal/validation.html", {"report": report})


# --- Areas not migrated yet --------------------------------------------------------------------
def _roadmap(key: str):
    @area(key)
    def view(request):
        return render(request, "portal/roadmap.html", {"area": AREAS_BY_KEY[key]})
    view.__name__ = f"{key}_roadmap"
    return view


simulation = _roadmap("simulation")
weather = _roadmap("weather")
dispatch = _roadmap("dispatch")


# --- Manager training statement --------------------------------------------------------------
@signed_in_only
@require_http_methods(["GET", "POST"])
def training(request, area_key: str):
    spec = AREAS_BY_KEY.get(area_key)
    if spec is None or not spec.needs_training:
        raise Http404
    if MANAGER not in roles_of(request.user):
        return redirect(spec.url_name)
    if request.method == "POST":
        if request.POST.get("confirm") != "yes":
            messages.error(request, "Tick the box to confirm, or go back.")
        else:
            TrainingAcknowledgement.objects.get_or_create(
                user=request.user, area=spec.key, statement_version=TRAINING_STATEMENT_VERSION)
            record("training_acknowledged", request=request, target_type="area",
                   target_id=spec.key, detail={"statement_version": TRAINING_STATEMENT_VERSION})
            return redirect(spec.url_name)
    return render(request, "portal/training.html", {"area": spec,
                                                    "version": TRAINING_STATEMENT_VERSION})


# --- Audit trail --------------------------------------------------------------------------------
@area("audit")
def audit(request):
    action = request.GET.get("action", "")
    username = request.GET.get("user", "")[:150]
    qs = AuditEvent.objects.all()
    if action:
        qs = qs.filter(action=action)
    if username:
        qs = qs.filter(actor_username=username)
    verification = None
    if request.GET.get("verify") == "1":
        verification = verify_chain()
        record("chain_verified", request=request, outcome="success" if verification["ok"]
               else "failure", detail={"entries": verification["entries"],
                                       "first_bad_seq": verification["first_bad_seq"]})
    return render(request, "portal/audit.html", {
        "events": qs[:200], "verification": verification, "action": action,
        "username": username, "actions": sorted(AuditEvent.objects.values_list(
            "action", flat=True).distinct())})


class _Echo:
    def write(self, value):
        return value


@area("audit", audit_view=False)
def audit_export(request):
    record("export", request=request, target_type="audit", target_id="csv")
    writer = csv.writer(_Echo())
    fields = ["seq", "ts", "actor_username", "actor_role", "action", "outcome",
              "target_type", "target_id", "ip", "prev_hash", "entry_hash", "entry_mac"]

    def rows():
        yield writer.writerow(fields)
        for e in AuditEvent.objects.order_by("seq").iterator():
            yield writer.writerow([_csv_safe(getattr(e, f)) for f in fields])

    stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    resp = StreamingHttpResponse(rows(), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="coldproof-audit-{stamp}.csv"'
    return resp


def _csv_safe(value) -> str:
    """Stop a spreadsheet treating a cell as a formula (CSV injection)."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


# --- User management ---------------------------------------------------------------------------
class NewUserForm(forms.Form):
    username = forms.RegexField(regex=r"^[A-Za-z0-9_.\-]{3,150}$", max_length=150,
                                help_text="Letters, digits, dot, dash and underscore.")
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)
    email = forms.EmailField(required=False)
    role = forms.ChoiceField(choices=[(r, r) for r in ROLES])
    staff_number = forms.CharField(max_length=32, required=False,
                                   help_text="Stored only as a salted one-way hash.")

    def clean_username(self):
        name = self.cleaned_data["username"]
        if get_user_model().objects.filter(username__iexact=name).exists():
            raise forms.ValidationError("That username is taken.")
        return name


@area("users")
@require_http_methods(["GET", "POST"])
def users(request):
    User = get_user_model()
    form = NewUserForm(request.POST or None)
    issued = None
    if request.method == "POST" and form.is_valid():
        temp = generate_temporary_password()
        with transaction.atomic():
            u = User.objects.create_user(
                username=form.cleaned_data["username"], password=temp,
                first_name=form.cleaned_data["first_name"],
                last_name=form.cleaned_data["last_name"], email=form.cleaned_data["email"])
            Profile.objects.create(user=u, must_change_password=True,
                                   staff_ref_hash=pseudonymise_staff_number(
                                       form.cleaned_data["staff_number"]))
            u.groups.set([Group.objects.get(name=form.cleaned_data["role"])])
        issued = {"username": u.username, "password": temp}
        form = NewUserForm()
    people = []
    for u in User.objects.order_by("username").prefetch_related("groups"):
        prof = Profile.objects.filter(user=u).first()
        people.append({"u": u, "role": primary_role(u) or "(none)",
                       "locked": bool(prof and prof.is_locked()),
                       "mfa": bool(prof and prof.totp_confirmed), "superuser": u.is_superuser})
    return render(request, "portal/users.html", {"form": form, "people": people,
                                                 "issued": issued, "roles": ROLES})


@area("users")
@require_POST
def user_action(request, user_id: int):
    User = get_user_model()
    target = get_object_or_404(User, pk=user_id)
    op = request.POST.get("op", "")
    if target.pk == request.user.pk and op in {"deactivate", "role"}:
        messages.error(request, "You cannot deactivate or change the role of your own account.")
        return redirect("portal:users")
    profile, _ = Profile.objects.get_or_create(user=target)
    if op == "role":
        role = request.POST.get("role", "")
        if role not in ROLES:
            messages.error(request, "Unknown role.")
        else:
            target.groups.set([Group.objects.get(name=role)])
            messages.success(request, f"{target.username} is now {role}.")
    elif op == "unlock":
        profile.failed_attempts = 0
        profile.locked_until = None
        profile.save(update_fields=["failed_attempts", "locked_until"])
        record("user_unlocked", request=request, target_type="user", target_id=target.pk)
        messages.success(request, f"{target.username} unlocked.")
    elif op == "reset_mfa":
        profile.totp_secret_enc = ""
        profile.totp_confirmed = False
        profile.totp_last_step = 0
        profile.save(update_fields=["totp_secret_enc", "totp_confirmed", "totp_last_step"])
        record("mfa_reset", request=request, target_type="user", target_id=target.pk)
        messages.success(request, f"{target.username} will set up a new authenticator at next sign-in.")
    elif op in {"deactivate", "reactivate"}:
        target.is_active = op == "reactivate"
        target.save(update_fields=["is_active"])
        record("user_deactivated" if op == "deactivate" else "user_reactivated",
               request=request, target_type="user", target_id=target.pk)
        messages.success(request, f"{target.username} {op}d.")
    else:
        messages.error(request, "Unknown action.")
    return redirect("portal:users")
