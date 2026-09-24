"""Validation & Evidence, ported from the retired Streamlit console."""
from __future__ import annotations

import io
import re
from datetime import datetime

from django.core.cache import cache
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from audit.service import record

from .. import backend
from ..charts import scatter_chart
from ..csvsafe import SafeWriter
from ..decorators import area
from .common import SERVICE_ERRORS, error_text, estate

ASSET_ID = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
REGIMES = ["excursion", "all", "steady"]


def _key(request, name):
    if not request.session.session_key:
        request.session.save()
    return f"cp:{name}:{request.session.session_key}"


@area("validation")
@require_GET
def validation(request):
    try:
        assets = estate()
    except SERVICE_ERRORS:
        assets = {}
    ctx = {"report": cache.get(_key(request, "validation")),
           "asset_ids": [a["asset_id"] for a in assets.get("assets") or []], "regimes": REGIMES}
    return render(request, "portal/validation/page.html", ctx)


@area("validation")
@require_POST
def validation_run(request):
    try:
        report = backend.get("/v1/validation/run")
        cache.set(_key(request, "validation"), report, 3600)
        record("validation_run", request=request, detail={k: v for k, v in (report.get("tally") or {}).items()})
        return render(request, "portal/validation/_report.html", {"report": report})
    except SERVICE_ERRORS as exc:
        return render(request, "portal/validation/_report.html", {"error": error_text(exc)})


@area("validation", audit_view=False)
@require_GET
def validation_markdown(request):
    try:
        md = backend.get("/v1/validation/markdown").get("markdown", "")
    except SERVICE_ERRORS as exc:
        return HttpResponse(error_text(exc), status=503, content_type="text/plain")
    record("export", request=request, target_type="validation_report", target_id="markdown")
    resp = HttpResponse(md, content_type="text/markdown; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="validation_report_{datetime.now():%Y%m%d}.md"'
    return resp


def _forecast_params(request):
    which = request.GET.get("asset", "")
    regime = request.GET.get("regime", "excursion")
    return {"asset_id": which if ASSET_ID.match(which or "x!") else None,
            "regime": regime if regime in REGIMES else "excursion",
            "hardware_only": request.GET.get("hardware", "on") == "on"}


@area("validation", audit_view=False)
@require_GET
def forecasts(request):
    params = _forecast_params(request)
    try:
        data = backend.get("/v1/validation/forecasts", **params)
    except SERVICE_ERRORS as exc:
        return render(request, "portal/validation/_forecasts.html", {"error": error_text(exc)})
    metrics = data.get("metrics") or {}
    recent = data.get("recent") or []
    scored = [r for r in recent if r.get("observed_c") is not None]
    by_h = sorted((data.get("by_horizon") or {}).items(), key=lambda kv: float(kv[0]))
    bias = metrics.get("bias_c") or 0
    return render(request, "portal/validation/_forecasts.html", {
        "f": data, "m": metrics, "n": metrics.get("n") or 0, "params": params,
        "integrity": data.get("data_integrity") or {}, "expired": data.get("expired") or {},
        "by_regime": data.get("by_regime") or {}, "by_horizon": [(float(h), p) for h, p in by_h],
        "recent": recent, "bias_word": "warm" if bias > 0.2 else ("cold" if bias < -0.2 else "balanced"),
        "scatter": scatter_chart([(r["predicted_c"], r["observed_c"]) for r in scored],
                                 x_label="Predicted (°C)", y_label="Observed (°C)") if len(scored) > 2 else None,
    })


@area("validation", audit_view=False)
@require_GET
def forecasts_csv(request):
    params = _forecast_params(request)
    data = backend.try_get("/v1/validation/forecasts", default=None, **params)
    if not data:
        raise Http404
    out = io.StringIO()
    w = SafeWriter(out)
    w.writerow(["Appliance", "Made at", "Horizon (h)", "Predicted (°C)", "Band low (°C)", "Band high (°C)",
                "Observed (°C)", "Error (°C)", "In band", "Observed by", "Calibrated twin"])
    for r in data.get("recent") or []:
        w.writerow([r.get("asset_id"), r.get("made_at"), r.get("horizon_hours"), r.get("predicted_c"),
                    r.get("lower_c"), r.get("upper_c"), r.get("observed_c"), r.get("error_c"),
                    "" if r.get("inside_interval") is None else ("yes" if r["inside_interval"] else "no"),
                    r.get("observed_origin"), bool(r.get("field_calibrated"))])
    record("export", request=request, target_type="forecast_record", target_id=params["asset_id"] or "all")
    resp = HttpResponse(out.getvalue(), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="forecast_record_{datetime.now():%Y%m%d}.csv"'
    return resp
