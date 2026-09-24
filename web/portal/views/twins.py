"""Digital Twins, ported from the retired Streamlit console."""
from __future__ import annotations

from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from audit.service import record

from .. import backend
from ..charts import line_chart
from ..decorators import area
from .common import SERVICE_ERRORS, error_text, perms
from .monitor import _check_id

STATUS = {"field_calibrated": ("ok", "Field-calibrated"), "field_provisional": ("warn", "Field, provisional"),
          "synthetic_only": ("warn", "Simulated data only"), "uncalibrated": ("muted", "Uncalibrated")}
DRIFT = {"degrading": ("bad", "Degrading"), "improving": ("ok", "Improving"),
         "stable": ("muted", "Stable"), "insufficient_data": ("muted", "Too little history")}


def _twins_context(request, result=None) -> dict:
    ctx = {"result": result}
    try:
        payload = backend.get("/v1/twins")
    except SERVICE_ERRORS as exc:
        ctx["twin_error"] = error_text(exc)
        return ctx
    rows = []
    for r in payload.get("twins") or []:
        st = STATUS.get(r.get("calibration_status"), ("muted", r.get("calibration_status")))
        dr = DRIFT.get((r.get("drift") or {}).get("status"), ("muted", (r.get("drift") or {}).get("status")))
        rows.append({**r, "status_tag": st[0], "status_label": st[1], "drift_tag": dr[0], "drift_label": dr[1]})
    ctx.update({"payload": payload, "twins": rows,
                "total_calibrations": sum(int(r.get("calibrations_accepted") or 0) for r in rows)})
    ctx.update(perms(request, "calibrate_twin"))
    return ctx


@area("twin")
@require_GET
def twin(request):
    return render(request, "portal/twins/page.html", _twins_context(request))


def _num(value, lo, hi, default):
    try:
        return min(max(float(value), lo), hi)
    except (TypeError, ValueError):
        return default


@area("twin", audit_view=False)
@require_GET
def twin_detail(request, asset_id: str):
    _check_id(asset_id)
    detail = backend.try_get(f"/v1/twins/{asset_id}", default={}) or {}
    hist = detail.get("calibration_history") or []
    accepted = [h for h in hist if h.get("accepted")]
    chart = None
    if len(accepted) > 1:
        chart = line_chart([
            {"name": "Measured this episode", "points": [(h.get("timestamp"), h.get("k_measured")) for h in accepted], "style": "s2"},
            {"name": "Twin's estimate", "points": [(h.get("timestamp"), h.get("k_after")) for h in accepted], "style": "s0"},
        ], y_unit="k /h", height=200)
    hours = _num(request.GET.get("hours"), 0.5, 48, 6.0)
    ambient = _num(request.GET.get("ambient"), 5, 50, 30.0)
    threshold = _num(request.GET.get("threshold"), 2, 40, 8.0)
    fc = backend.try_get(f"/v1/twins/{asset_id}/forecast", default=None,
                         hours=hours, ambient_c=ambient, threshold_c=threshold)
    ctx = {"asset_id": asset_id, "history": hist, "chart": chart, "fc": fc,
           "f": {"hours": hours, "ambient": ambient, "threshold": threshold}}
    ctx.update(perms(request, "calibrate_twin"))
    template = "portal/twins/_forecast.html" if request.GET.get("only") == "forecast" else "portal/twins/_detail.html"
    return render(request, template, ctx)


@area("twin", permission="calibrate_twin")
@require_POST
def twin_calibrate(request, asset_id: str):
    _check_id(asset_id)
    try:
        out = backend.post("/v1/twins/calibrate", {"asset_id": asset_id})
        record("twin_calibrated", request=request, target_type="asset", target_id=asset_id,
               detail={"episodes_accepted": out.get("episodes_accepted"),
                       "status": out.get("calibration_status")})
        result = ("success", f"{asset_id}: {out.get('episodes_accepted')} of {out.get('episodes_found')} "
                             f"episode(s) accepted · k = {float(out.get('k_per_hour') or 0):.3f}/h "
                             f"±{float(out.get('k_uncertainty_pct') or 0):.1f}% · {out.get('calibration_status')}")
    except SERVICE_ERRORS as exc:
        result = ("error", error_text(exc))
    return render(request, "portal/twins/_list.html", _twins_context(request, result))
