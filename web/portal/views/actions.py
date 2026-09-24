"""Action requests: from a recommendation to a signed decision to what was done.

A Clinical User records what they did to protect stock, or asks a Manager to
approve a decision about it. A Manager signs with their authenticator code.
Nothing here changes stock in the service by itself: the approved request is
the authority, and the stock removal that follows quotes its number.

Separation of duties: nobody can approve or review their own request.
"""
from __future__ import annotations

import hashlib
import hmac
import json

from django import forms
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from accounts import security
from accounts.views import profile_for
from audit.service import record

from accounts.privacy import ID_MESSAGE, contains_id_number

from ..actions_policy import ACTIONS, PROTECTIVE, guidance, kind_of, label_of
from ..decorators import area
from ..models import ActionRequest
from ..rbac import can
from .common import SERVICE_ERRORS, error_text, estate

OPEN = ("submitted", "done_pending_review")


# --- signing --------------------------------------------------------------------------
def _content(req: ActionRequest) -> dict:
    return {"ref": req.ref, "requested_by": req.requested_by.get_username(),
            "created_at": req.created_at.isoformat(), "asset_id": req.asset_id,
            "facility_id": req.facility_id, "batch_id": req.batch_id, "action": req.action,
            "kind": req.kind, "doses": req.doses, "destination": req.destination,
            "urgency": req.urgency, "engine_recommendation": req.engine_recommendation,
            "observations": req.observations, "snapshot": req.snapshot}


def content_hash(req: ActionRequest) -> str:
    blob = json.dumps(_content(req), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _sign(req: ActionRequest, decision: str, username: str, when, note: str) -> str:
    msg = f"{req.content_hash}|{decision}|{username}|{when.isoformat()}|{note}"
    return hmac.new(settings.COLDPROOF_AUDIT_KEY.encode("utf-8"), msg.encode("utf-8"),
                    hashlib.sha256).hexdigest()


def signature_valid(req: ActionRequest) -> bool | None:
    """True if the request is unchanged and its decision signature holds; None
    if nothing has been signed yet."""
    if not req.decision_signature or not req.decided_by:
        return None
    if content_hash(req) != req.content_hash:
        return False
    decision = {"approved": "approved", "completed": "approved", "rejected": "rejected",
                "reviewed": "reviewed"}.get(req.status, req.status)
    good = _sign(req, decision, req.decided_by.get_username(), req.decided_at, req.decision_note)
    return hmac.compare_digest(good, req.decision_signature)


def _next_ref() -> str:
    year = timezone.now().year
    prefix = f"AR-{year}-"
    last = (ActionRequest.objects.filter(ref__startswith=prefix).order_by("-ref")
            .values_list("ref", flat=True).first())
    n = int(last.rsplit("-", 1)[1]) + 1 if last else 1
    return f"{prefix}{n:04d}"


def _snapshot(a: dict) -> dict:
    e = a.get("exposure") or {}
    pr = a.get("priority") or {}
    return {"captured_at": timezone.now().isoformat(), "temperature_c": a.get("last_temp_c"),
            "limits": a.get("limits"), "disposition": a.get("disposition"),
            "reason": a.get("reason"), "priority": pr.get("tier_label"),
            "headline": pr.get("headline"), "minutes_to_limit": a.get("minutes_to_limit"),
            "minutes_to_limit_side": a.get("minutes_to_limit_side"), "mkt_c": e.get("mkt_c"),
            "heat_budget_used": e.get("vvm_budget_used_fraction"),
            "freeze_event": e.get("freeze_event"), "doses": a.get("doses"),
            "probe_origin": a.get("probe_origin"), "facility_id": a.get("facility_id")}


# --- forms -------------------------------------------------------------------------------
class NewRequestForm(forms.Form):
    asset_id = forms.ChoiceField()
    action = forms.ChoiceField(choices=[(k, v[0]) for k, v in ACTIONS.items()])
    batch_id = forms.CharField(max_length=64, required=False)
    doses = forms.IntegerField(min_value=0, max_value=10_000_000, required=False)
    destination = forms.CharField(max_length=120, required=False)
    urgency = forms.ChoiceField(choices=[("routine", "Routine"), ("urgent", "Urgent")])
    observations = forms.CharField(min_length=10, max_length=2000, widget=forms.Textarea(attrs={"rows": 4}))
    done = forms.BooleanField(required=False)

    def __init__(self, *args, asset_ids=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["asset_id"].choices = [(i, i) for i in asset_ids]

    def clean(self):
        d = super().clean()
        for f in ("observations", "destination", "batch_id"):
            if contains_id_number(d.get(f) or ""):
                self.add_error(f, ID_MESSAGE)
        action = d.get("action")
        if action in ("transfer_stock", "return_to_depot") and not (d.get("destination") or "").strip():
            self.add_error("destination", "Say where the stock is going.")
        if action and kind_of(action) == PROTECTIVE and not d.get("done"):
            self.add_error("done", "Protective actions are recorded after they are done. Tick the box "
                                   "to confirm you have done it or are doing it now.")
        return d


class DecisionForm(forms.Form):
    decision = forms.ChoiceField(choices=[("approved", "Approve"), ("rejected", "Reject"),
                                          ("reviewed", "Reviewed")])
    note = forms.CharField(max_length=2000, required=False, widget=forms.Textarea(attrs={"rows": 3}))
    def clean_note(self):
        v = self.cleaned_data.get("note") or ""
        if contains_id_number(v):
            raise forms.ValidationError(ID_MESSAGE)
        return v

    code = forms.RegexField(regex=r"^\d{6}$", max_length=6,
                            error_messages={"invalid": "Type the six-digit code from your authenticator app."})


class CompleteForm(forms.Form):
    outcome = forms.CharField(min_length=5, max_length=2000, widget=forms.Textarea(attrs={"rows": 3}))

    def clean_outcome(self):
        v = self.cleaned_data["outcome"]
        if contains_id_number(v):
            raise forms.ValidationError(ID_MESSAGE)
        return v


# --- views -------------------------------------------------------------------------------
def _visible(request, req: ActionRequest) -> bool:
    return can(request.user, "approve_action") or req.requested_by_id == request.user.pk


def _audit_detail(req: ActionRequest, **extra) -> dict:
    d = {"action": req.action, "label": label_of(req.action), "kind": req.kind,
         "asset_id": req.asset_id, "content_hash": req.content_hash}
    d.update({k: v for k, v in extra.items() if v not in (None, "")})
    return d


@area("actions")
@require_GET
def actions(request):
    approver = can(request.user, "approve_action")
    qs = ActionRequest.objects.select_related("requested_by", "decided_by")
    if not approver:
        qs = qs.filter(requested_by=request.user)
    status = request.GET.get("status", "")
    if status in dict(ActionRequest.STATUS):
        qs = qs.filter(status=status)
    rows = list(qs[:300])
    pending = [r for r in rows if r.status in OPEN] if approver else []
    return render(request, "portal/actions/list.html", {
        "rows": rows, "pending": pending, "approver": approver, "status": status,
        "statuses": ActionRequest.STATUS, "labels": {k: v[0] for k, v in ACTIONS.items()}})


@area("actions")
@require_http_methods(["GET", "POST"])
def action_new(request):
    try:
        assets = estate().get("assets", [])
    except SERVICE_ERRORS as exc:
        return render(request, "portal/actions/new.html", {"service_error": error_text(exc)}, status=503)
    by_id = {a["asset_id"]: a for a in assets}
    initial = {"asset_id": request.GET.get("asset_id", ""), "action": request.GET.get("action", ""),
               "urgency": "routine"}
    form = NewRequestForm(request.POST or None, initial=initial, asset_ids=list(by_id))
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        asset = by_id[d["asset_id"]]
        g = guidance(asset)
        kind = kind_of(d["action"])
        with transaction.atomic():
            req = ActionRequest(
                ref=_next_ref(), requested_by=request.user, asset_id=asset["asset_id"],
                facility_id=asset.get("facility_id") or "", batch_id=d.get("batch_id") or "",
                action=d["action"], kind=kind, doses=d.get("doses"),
                destination=(d.get("destination") or "").strip(), urgency=d["urgency"],
                engine_recommendation=g["summary"], observations=d["observations"].strip(),
                snapshot=_snapshot(asset),
                status="done_pending_review" if kind == PROTECTIVE else "submitted")
            req.created_at = timezone.now()
            req.content_hash = content_hash(req)
            req.save()
            # auto_now_add overwrote created_at on save; hash what is stored.
            req.refresh_from_db()
            req.content_hash = content_hash(req)
            req.save(update_fields=["content_hash"])
        record("action_recorded" if kind == PROTECTIVE else "action_requested", request=request,
               target_type="action_request", target_id=req.ref,
               detail=_audit_detail(req, urgency=req.urgency, doses=req.doses))
        messages.success(request, (f"{req.ref} recorded. A Manager will review and sign it."
                                   if kind == PROTECTIVE else
                                   f"{req.ref} submitted. Do not carry it out until a Manager approves it."))
        return redirect("portal:action_detail", ref=req.ref)
    selected = by_id.get(form["asset_id"].value() or initial["asset_id"])
    return render(request, "portal/actions/new.html", {
        "form": form, "asset": selected, "guide": guidance(selected) if selected else None,
        "kinds": {k: v[1] for k, v in ACTIONS.items()}, "actions": ACTIONS})


def _get(request, ref: str) -> ActionRequest:
    try:
        req = ActionRequest.objects.select_related("requested_by", "decided_by", "completed_by").get(ref=ref)
    except ActionRequest.DoesNotExist:
        raise Http404
    if not _visible(request, req):
        raise Http404
    return req


@area("actions")
@require_http_methods(["GET", "POST"])
def action_detail(request, ref: str):
    req = _get(request, ref)
    approver = can(request.user, "approve_action")
    own = req.requested_by_id == request.user.pk
    decide_form = DecisionForm(request.POST if request.POST.get("step") == "decide" else None)
    complete_form = CompleteForm(request.POST if request.POST.get("step") == "complete" else None)

    if request.method == "POST":
        step = request.POST.get("step")
        if step == "decide":
            if not approver:
                return HttpResponseForbidden("Only a Manager or Administrator can sign a decision.")
            if own:
                messages.error(request, "You cannot approve or review your own request. Another Manager must sign it.")
                return redirect("portal:action_detail", ref=ref)
            if req.status not in OPEN:
                messages.error(request, "This request has already been decided.")
                return redirect("portal:action_detail", ref=ref)
            if decide_form.is_valid():
                d = decide_form.cleaned_data
                allowed = ({"approved", "rejected"} if req.status == "submitted" else {"reviewed"})
                if d["decision"] not in allowed:
                    decide_form.add_error("decision", "That decision does not apply to this request.")
                elif d["decision"] == "rejected" and len((d.get("note") or "").strip()) < 5:
                    decide_form.add_error("note", "Say why it is rejected, so the requester knows what to do instead.")
                else:
                    profile = profile_for(request.user)
                    secret = security.decrypt(profile.totp_secret_enc) if profile.totp_secret_enc else None
                    step_ok = security.verify_totp(secret, d["code"], profile.totp_last_step) if secret else None
                    if step_ok is None or not security.accept_totp_step(profile, step_ok):
                        record("action_signature_failed", request=request, outcome="failure",
                               target_type="action_request", target_id=req.ref)
                        # The code is a second factor: guessing it is limited
                        # exactly as guessing it at sign-in is.
                        if security.register_failure(profile):
                            record("account_locked", request=request, outcome="success",
                                   target_type="user", target_id=request.user.pk,
                                   detail={"minutes": settings.COLDPROOF_LOCKOUT_MINUTES,
                                           "reason": "wrong approval codes"})
                            from django.contrib.auth import logout
                            logout(request)
                            messages.error(request, "Too many wrong codes. The account is locked for "
                                                    f"{settings.COLDPROOF_LOCKOUT_MINUTES} minutes.")
                            return redirect("accounts:login")
                        decide_form.add_error("code", "That code did not match. Use the current code from your authenticator app.")
                    else:
                        security.clear_failures(profile)
                        now = timezone.now()
                        note = (d.get("note") or "").strip()
                        with transaction.atomic():
                            req.status = d["decision"]
                            req.decided_by, req.decided_at, req.decision_note = request.user, now, note
                            req.decision_signature = _sign(req, d["decision"], request.user.get_username(), now, note)
                            req.save()
                        record(f"action_{d['decision']}", request=request, target_type="action_request",
                               target_id=req.ref, detail=_audit_detail(req, note=note,
                                                                       signature=req.decision_signature[:16]))
                        messages.success(request, f"{req.ref} {dict(ActionRequest.STATUS)[req.status].lower()}, signed by you.")
                        return redirect("portal:action_detail", ref=ref)
        elif step == "complete":
            if req.status != "approved" or not (own or approver):
                messages.error(request, "Only an approved request can be marked as carried out.")
                return redirect("portal:action_detail", ref=ref)
            if complete_form.is_valid():
                req.status = "completed"
                req.completed_by, req.completed_at = request.user, timezone.now()
                req.outcome_note = complete_form.cleaned_data["outcome"].strip()
                req.save()
                record("action_completed", request=request, target_type="action_request",
                       target_id=req.ref, detail=_audit_detail(req, note=req.outcome_note))
                messages.success(request, f"{req.ref} recorded as carried out.")
                return redirect("portal:action_detail", ref=ref)
        elif step == "cancel":
            if own and req.status == "submitted":
                req.status = "cancelled"
                req.save(update_fields=["status"])
                record("action_cancelled", request=request, target_type="action_request",
                       target_id=req.ref, detail=_audit_detail(req))
                messages.success(request, f"{req.ref} cancelled.")
            return redirect("portal:action_detail", ref=ref)

    return render(request, "portal/actions/detail.html", {
        "req": req, "label": label_of(req.action), "approver": approver, "own": own,
        "can_decide": approver and not own and req.status in OPEN,
        "can_complete": req.status == "approved" and (own or approver),
        "decide_form": decide_form, "complete_form": complete_form,
        "signature_ok": signature_valid(req), "unchanged": content_hash(req) == req.content_hash,
        "statuses": dict(ActionRequest.STATUS)})


@area("actions", audit_view=False)
@require_GET
def action_print(request, ref: str):
    req = _get(request, ref)
    record("export", request=request, target_type="action_request", target_id=req.ref)
    return render(request, "portal/actions/print.html", {
        "req": req, "label": label_of(req.action), "signature_ok": signature_valid(req),
        "unchanged": content_hash(req) == req.content_hash, "statuses": dict(ActionRequest.STATUS),
        "now": timezone.now()})


def approved_request_for(ref: str, asset_id: str, allowed_actions: set[str]) -> ActionRequest | None:
    """The approved, not yet used request that authorises a stock removal."""
    ref = (ref or "").strip().upper()
    if not ref:
        return None
    req = ActionRequest.objects.filter(ref=ref, asset_id=asset_id, status="approved",
                                       action__in=allowed_actions).first()
    if req is None or signature_valid(req) is not True:
        return None
    return req


def approval_covers(req: ActionRequest, user, batch_id: str, doses: int) -> str | None:
    """Why this approval does not cover this removal, or None if it does.

    An approval is for what was asked for: the batch named on the request (if
    one was), no more doses than were approved (if a number was), carried out
    by the person who asked or by someone who could have approved it."""
    if req.batch_id and req.batch_id != batch_id:
        return f"{req.ref} approved batch {req.batch_id}, not {batch_id}."
    if req.doses:
        if doses <= 0:
            return (f"{req.ref} approved {req.doses:,} doses. Type the number of doses, "
                    "not 0 for the whole batch.")
        if doses > req.doses:
            return f"{req.ref} approved {req.doses:,} doses; you entered {doses:,}."
    if req.requested_by_id != user.pk and not can(user, "approve_action"):
        return (f"{req.ref} was requested by someone else. The person who asked, or a "
                "Manager, records it.")
    return None


def claim(req: ActionRequest) -> bool:
    """Take the approval for this removal, once. A conditional update, so two
    removals posted at the same moment cannot both use it."""
    return ActionRequest.objects.filter(pk=req.pk, status="approved").update(status="completed") == 1


def release(req: ActionRequest) -> None:
    """Give the approval back when the removal did not happen."""
    ActionRequest.objects.filter(pk=req.pk, status="completed", completed_at__isnull=True
                                 ).update(status="approved")
