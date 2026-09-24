"""AI Advisory: tab 6 of app/dashboard.py."""
from __future__ import annotations

import re
from datetime import datetime

from django import forms
from django.core.cache import cache
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_http_methods

from audit.service import record

from .. import backend
from ..decorators import area
from ..render import briefing_html
from .common import SERVICE_ERRORS, error_text, estate

ASSET_ID = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")


class AdvisoryForm(forms.Form):
    asset_id = forms.RegexField(regex=ASSET_ID, max_length=64)
    force_deterministic = forms.BooleanField(required=False)


def _key(request):
    if not request.session.session_key:
        request.session.save()
    return f"cp:briefing:{request.session.session_key}"


@area("advisory")
@require_http_methods(["GET", "POST"])
def advisory(request):
    try:
        assets = estate().get("assets", [])
        status = backend.get("/v1/ai/status")
    except SERVICE_ERRORS as exc:
        return render(request, "portal/advisory.html", {"service_error": error_text(exc)}, status=503)
    ids = [a["asset_id"] for a in assets]
    form = AdvisoryForm(request.POST or None)
    ctx = {"ids": ids, "status": status, "selected": request.GET.get("asset_id", "")}
    if request.method == "POST":
        if not form.is_valid() or form.cleaned_data["asset_id"] not in ids:
            ctx["error"] = "Choose an appliance from the list."
        else:
            asset_id = form.cleaned_data["asset_id"]
            ctx["selected"] = asset_id
            # Only the identifier and the mode cross to the service. The service
            # assembles the figures from its own record, and the deterministic
            # engine has already decided the disposition; the briefing explains it.
            try:
                out = backend.post("/v1/ai/advisory", {
                    "asset_id": asset_id,
                    "force_deterministic": bool(form.cleaned_data["force_deterministic"])})
            except SERVICE_ERRORS as exc:
                ctx["error"] = error_text(exc)
            else:
                record("advisory_requested", request=request, target_type="asset", target_id=asset_id,
                       detail={"mode": out.get("mode", "")})
                cache.set(_key(request), {"asset_id": asset_id, "markdown": out.get("markdown", "")}, 3600)
                ctx["briefing"] = {"html": briefing_html(out.get("markdown", "")), "asset_id": asset_id,
                                   "ai_available": out.get("ai_available"), "error": out.get("error")}
    template = "portal/advisory_part.html" if request.headers.get("HX-Request") else "portal/advisory.html"
    return render(request, template, ctx)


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
