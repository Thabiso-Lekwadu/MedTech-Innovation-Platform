"""AI Advisory: what to do about an appliance, and what the monitor means.

Two parts, kept apart on purpose:

* **What to do now** comes from the deterministic engine's own verdicts
  (portal/actions_policy.py). It is the same for everyone and never depends on
  a language model.
* **The briefing** explains those numbers in plain language. It comes from the
  local model when one is installed, otherwise from a fixed template. It never
  decides anything.

Anything that would change what happens to stock is not done from here: it
goes through an action request, and executive decisions need a Manager's
signed approval first.
"""
from __future__ import annotations

import re
import threading
from datetime import datetime

from django import forms
from django.core.cache import cache
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_http_methods

from audit.service import record

from .. import backend
from ..actions_policy import guidance
from ..decorators import area
from ..render import briefing_html
from .common import SERVICE_ERRORS, error_text, estate, perms

ASSET_ID = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")


class AdvisoryForm(forms.Form):
    asset_id = forms.RegexField(regex=ASSET_ID, max_length=64)
    force_deterministic = forms.BooleanField(required=False)


def _key(request):
    if not request.session.session_key:
        request.session.save()
    return f"cp:briefing:{request.session.session_key}"


def _ranked(assets: list[dict]) -> list[dict]:
    order = {"act_now": 0, "at_risk": 1, "watch": 2, "nominal": 3}
    return sorted(assets, key=lambda a: (order.get((a.get("priority") or {}).get("tier_key"), 4),
                                         a.get("asset_id", "")))


_MODEL_SLOTS = threading.BoundedSemaphore(2)
_MODEL_TIMEOUT_S = 600


@area("advisory")
@require_http_methods(["GET", "POST"])
def advisory(request):
    try:
        assets = _ranked(estate().get("assets", []))
        status = backend.try_get("/v1/ai/status", default={}) or {}
    except SERVICE_ERRORS as exc:
        return render(request, "portal/advisory.html", {"service_error": error_text(exc)}, status=503)
    by_id = {a["asset_id"]: a for a in assets}
    selected = request.POST.get("asset_id") or request.GET.get("asset_id") or (assets[0]["asset_id"] if assets else "")
    if selected and selected not in by_id:
        selected = assets[0]["asset_id"] if assets else ""
    ctx = {"assets": assets, "status": status, "selected": selected,
           "asset": by_id.get(selected), "guide": guidance(by_id[selected]) if selected else None}
    ctx.update(perms(request, "request_action"))
    if request.method == "POST":
        form = AdvisoryForm(request.POST)
        if not form.is_valid() or form.cleaned_data["asset_id"] not in by_id:
            ctx["error"] = "Choose an appliance from the list."
        else:
            asset_id = form.cleaned_data["asset_id"]
            template_only = bool(form.cleaned_data["force_deterministic"])
            # A local model can take minutes on a clinic computer, and every
            # one of those minutes holds a platform thread. So: one explanation
            # at a time per person, and at most MODEL_SLOTS being written at
            # once for everybody. The written template is cheap and never waits.
            user_key = f"cp-adv-busy:{request.user.pk}"
            slot = template_only or _MODEL_SLOTS.acquire(blocking=False)
            mine = slot and (template_only or cache.add(user_key, 1, timeout=_MODEL_TIMEOUT_S))
            if not mine:
                if slot and not template_only:
                    _MODEL_SLOTS.release()
                ctx["error"] = ("An explanation is already being written. Try again in a minute; "
                                "the What to do now steps above do not need it.")
                out = None
            else:
                try:
                    # Only the identifier crosses to the service. The service builds the
                    # figures from its own record; the engine has already decided.
                    out = backend.post("/v1/ai/advisory", {
                        "asset_id": asset_id, "force_deterministic": template_only},
                        timeout=_MODEL_TIMEOUT_S)
                except SERVICE_ERRORS as exc:
                    ctx["error"] = error_text(exc)
                    out = None
                finally:
                    if not template_only:
                        cache.delete(user_key)
                        _MODEL_SLOTS.release()
            if out is not None:
                record("advisory_requested", request=request, target_type="asset", target_id=asset_id,
                       detail={"mode": out.get("mode", "")})
                cache.set(_key(request), {"asset_id": asset_id, "markdown": out.get("markdown", "")}, 3600)
                ctx["briefing"] = {"html": briefing_html(out.get("markdown", "")), "asset_id": asset_id,
                                   "ai_available": out.get("ai_available"), "error": out.get("error")}
    partial = request.headers.get("HX-Request") and request.method == "POST"
    return render(request, "portal/advisory_part.html" if partial else "portal/advisory.html", ctx)


@area("advisory", audit_view=False)
@require_GET
def briefing_download(request):
    data = cache.get(_key(request))
    if not data:
        raise Http404
    record("export", request=request, target_type="briefing", target_id=data["asset_id"])
    resp = HttpResponse(data["markdown"], content_type="text/markdown; charset=utf-8")
    resp["Content-Disposition"] = (f'attachment; filename="briefing_{data["asset_id"]}_'
                                   f'{datetime.now():%Y%m%d_%H%M}.md"')
    return resp
