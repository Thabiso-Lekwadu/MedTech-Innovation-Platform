"""Breakdown Risk: which appliance is likely to break down, and when.

The platform side of the breakdown prediction model (docs/ML_BREAKDOWN_MODEL.md).
Everything shown here comes from the service's /v1/ml/* and
/v1/maintenance/breakdowns routes; the platform computes nothing itself.

* The ranked list: every appliance at the monitored facility, by the
  probability of a breakdown within 30 days, with 7 and 90 days beside it and
  the expected time to breakdown. Expanding one shows its survival curve, the
  readings behind the prediction in plain words, and its breakdown log.
* Logging a breakdown and its repair (record_breakdown). These records are
  what the model learns from, so the form says so.
* Predicting from uploaded readings, for an appliance this installation does
  not monitor (a spare, or one at another site).
* The model itself (manage_ml_model): its card, validation against the
  baseline, the promotion gate, every version with rollback, training runs,
  drift, and a retrain button.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from django import forms
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from accounts.privacy import ID_MESSAGE, contains_id_number
from audit.service import record

from .. import backend
from ..charts import line_chart
from ..decorators import area
from .common import SERVICE_ERRORS, error_text, perms
from .monitor import _check_id

SAST = ZoneInfo("Africa/Johannesburg")
VERSION = re.compile(r"^v\d{4}$")
FAILURE_MODES = [("compressor", "Compressor"), ("door_seal", "Door seal"),
                 ("thermostat", "Thermostat or controller"), ("electrical", "Electrical"),
                 ("refrigerant_leak", "Refrigerant leak"), ("fan", "Fan"),
                 ("other", "Other"), ("unknown", "Unknown")]
KINDS = [("domestic_refrigerator", "Domestic refrigerator"),
         ("ice_lined_refrigerator", "Ice-lined refrigerator"),
         ("blood_bank_refrigerator", "Blood bank refrigerator"), ("freezer", "Freezer"),
         ("solar_direct_drive_refrigerator", "Solar direct-drive refrigerator")]
TIER = {"high": ("bad", "High"), "elevated": ("warn", "Elevated"), "low": ("ok", "Low")}
STATUS = {"ok": "", "stale": "Readings are old", "insufficient_history": "Too little history",
          "no_data": "No readings yet", "under_repair": "Under repair",
          "not_applicable": "Not covered"}
class BreakdownForm(forms.Form):
    asset_id = forms.RegexField(regex=r"^[A-Za-z0-9_.\-]{1,64}$", max_length=64)
    occurred_at = forms.DateTimeField(input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"])
    failure_mode = forms.ChoiceField(choices=FAILURE_MODES)
    restored_at = forms.DateTimeField(required=False,
                                      input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"])
    reported_by = forms.CharField(required=False, max_length=120)
    note = forms.CharField(required=False, max_length=2000)

    def clean(self):
        d = super().clean()
        # The same rule as every free-text field on the platform: no ID numbers.
        for f in ("reported_by", "note"):
            if contains_id_number(d.get(f) or ""):
                self.add_error(f, ID_MESSAGE)
        return d


class RestoreForm(forms.Form):
    restored_at = forms.DateTimeField(input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"])


class PredictForm(forms.Form):
    kind = forms.ChoiceField(choices=KINDS)
    readings = forms.FileField()


class PromoteForm(forms.Form):
    reason = forms.CharField(min_length=3, max_length=500)


def _iso(dt: datetime) -> str:
    """A time typed on this page is South African time."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SAST)
    return dt.isoformat()


def _now_local() -> str:
    return datetime.now(SAST).strftime("%Y-%m-%dT%H:%M")


def _decorate(p: dict) -> dict:
    tier = TIER.get(p.get("tier") or "", ("muted", "–"))
    median = p.get("median_days")
    when = (f"about {median:.0f} days" if median is not None
            else ("more than 90 days" if p.get("p_90d") is not None else "–"))
    return {**p, "tier_tag": tier[0], "tier_label": tier[1], "when": when,
            "status_label": STATUS.get(p.get("status") or "", p.get("status") or "")}


def _list_context(request, result=None) -> dict:
    ctx = {"result": result, "failure_modes": FAILURE_MODES, "kinds": KINDS,
           "now_local": _now_local()}
    ctx.update(perms(request, "record_breakdown", "manage_ml_model"))
    try:
        ctx["status"] = backend.get("/v1/ml/status")
    except SERVICE_ERRORS as exc:
        ctx["ml_error"] = error_text(exc)
        return ctx
    try:
        body = backend.get("/v1/ml/predictions", limit=500)
    except backend.BackendError as exc:
        if exc.status == 503:
            ctx["no_model"] = str(exc.detail)
            return ctx
        ctx["ml_error"] = error_text(exc)
        return ctx
    except SERVICE_ERRORS as exc:
        ctx["ml_error"] = error_text(exc)
        return ctx
    rows = [_decorate(p) for p in body.get("predictions") or []]
    scored = [r for r in rows if r.get("p_30d") is not None]
    ctx.update({
        "body": body, "rows": rows, "scored": scored,
        "counts": {t: sum(1 for r in scored if r.get("tier") == t)
                   for t in ("high", "elevated", "low")},
        # The expected number of breakdowns in the next 30 days is the sum of
        # the probabilities: the figure to plan spares and call-outs against.
        "expected_30d": sum(r["p_30d"] for r in scored),
        "unscored": [r for r in rows if r.get("p_30d") is None],
        "simulated": (body.get("provenance") or "simulated") != "field",
    })
    try:
        ctx["log"] = (backend.get("/v1/maintenance/breakdowns") or {}).get("breakdowns", [])[-20:][::-1]
    except SERVICE_ERRORS:
        ctx["log"] = []
    ctx["card"] = backend.try_get("/v1/ml/model", default=None)
    return ctx


@area("breakdown")
@require_GET
def breakdown(request):
    return render(request, "portal/breakdown/page.html", _list_context(request))


@area("breakdown", audit_view=False)
@require_GET
def breakdown_detail(request, asset_id: str):
    _check_id(asset_id)
    try:
        d = backend.get(f"/v1/ml/predictions/{asset_id}")
    except SERVICE_ERRORS as exc:
        return render(request, "portal/breakdown/_detail.html", {"error": error_text(exc)})
    curve = d.get("survival_curve") or []
    chart = line_chart([
        {"name": "Chance it has broken down by then", "style": "s3",
         "points": [(pt["day"], 100.0 * pt["p_breakdown"]) for pt in curve]},
    ], x_kind="number", y_unit="%", x_label="days from now", height=200) if curve else None
    ex = d.get("explanation") or None
    why_rows = _why_rows(ex) if ex else []
    history = (backend.try_get(f"/v1/ml/predictions/{asset_id}/history", default={}, limit=20)
               or {}).get("history", [])
    ctx = {"d": _decorate(d), "chart": chart, "ex": ex, "why_rows": why_rows,
           "history": history, "log": d.get("breakdowns") or [], "failure_modes": FAILURE_MODES,
           "now_local": _now_local(), "asset_id": asset_id}
    ctx.update(perms(request, "record_breakdown"))
    return render(request, "portal/breakdown/_detail.html", ctx)


@area("breakdown", permission="record_breakdown")
@require_POST
def breakdown_record(request):
    form = BreakdownForm(request.POST)
    if not form.is_valid():
        msg = "; ".join(f"{k}: {' '.join(v)}" for k, v in form.errors.items())
        return render(request, "portal/breakdown/_list.html",
                      _list_context(request, ("error", f"Not recorded. {msg}")))
    c = form.cleaned_data
    body = {"asset_id": c["asset_id"], "occurred_at": _iso(c["occurred_at"]),
            "failure_mode": c["failure_mode"],
            "reported_by": c["reported_by"] or request.user.get_username(),
            "note": c["note"] or None}
    if c["restored_at"]:
        body["restored_at"] = _iso(c["restored_at"])
    try:
        out = backend.post("/v1/maintenance/breakdowns", body)
        record("breakdown_recorded", request=request, target_type="asset",
               target_id=c["asset_id"], detail={"failure_mode": c["failure_mode"],
                                                "id": out.get("id"),
                                                "restored": bool(c["restored_at"])})
        result = ("success", f"Breakdown of {c['asset_id']} recorded"
                             + ("" if out.get("created", True) else " (it was already on record)")
                             + ". The model retrains with it automatically.")
    except SERVICE_ERRORS as exc:
        result = ("error", error_text(exc))
    return render(request, "portal/breakdown/_list.html", _list_context(request, result))


@area("breakdown", permission="record_breakdown")
@require_POST
def breakdown_restore(request, breakdown_id: int):
    form = RestoreForm(request.POST)
    if not form.is_valid():
        return render(request, "portal/breakdown/_list.html",
                      _list_context(request, ("error", "Enter the date and time it was back in service.")))
    try:
        out = backend.post(f"/v1/maintenance/breakdowns/{int(breakdown_id)}/restore",
                           {"restored_at": _iso(form.cleaned_data["restored_at"])})
        record("breakdown_restored", request=request, target_type="asset",
               target_id=out.get("asset_id", ""), detail={"id": breakdown_id})
        result = ("success", f"{out.get('asset_id')} is recorded as back in service.")
    except SERVICE_ERRORS as exc:
        result = ("error", error_text(exc))
    return render(request, "portal/breakdown/_list.html", _list_context(request, result))


def _bars(items: list[dict], key: str, n: int) -> list[dict]:
    """Rows for a diverging bar chart drawn in HTML (no script needed, prints)."""
    items = [d for d in items if abs(d.get(key) or 0) > 0][:n]
    top = max((abs(d[key]) for d in items), default=0) or 1.0
    return [{**d, "width": round(100.0 * abs(d[key]) / top, 1),
             "half": round(50.0 * abs(d[key]) / top, 1),
             "side": "up" if d[key] > 0 else "down"} for d in items]


def _why_rows(ex: dict, n: int = 8) -> list[dict]:
    rows = [d for d in (ex.get("all") or []) if abs(d.get("contribution") or 0) >= 0.0005]
    return [{**d, "points": round(100.0 * d["contribution"], 1)} for d in _bars(rows, "contribution", n)]


def _parse_csv(raw: bytes) -> list[dict]:
    """measured_at,temp_c[,humidity_pct], with or without a header row."""
    text = raw.decode("utf-8-sig", errors="replace")
    rows = []
    for row in csv.reader(io.StringIO(text)):
        if not row or not row[0].strip():
            continue
        if row[0].strip().lower() in ("measured_at", "time", "timestamp", "datetime"):
            continue
        item = {"measured_at": row[0].strip(),
                "temp_c": row[1].strip() if len(row) > 1 else None}
        if len(row) > 2 and row[2].strip():
            item["humidity_pct"] = row[2].strip()
        rows.append(item)
    return rows


@area("breakdown", audit_view=False)
@require_POST
def breakdown_predict(request):
    form = PredictForm(request.POST, request.FILES)
    ctx = {"kinds": KINDS}
    if not form.is_valid():
        ctx["error"] = "Choose the kind of appliance and a CSV file of readings."
        return render(request, "portal/breakdown/_predict.html", ctx)
    upload = form.cleaned_data["readings"]
    if upload.size > 20 * 1024 * 1024:
        ctx["error"] = "That file is over 20 MB. Send at most a few months of readings."
        return render(request, "portal/breakdown/_predict.html", ctx)
    readings = _parse_csv(upload.read())
    if not readings:
        ctx["error"] = "No readings found. Expected columns: measured_at, temp_c (and optionally humidity_pct)."
        return render(request, "portal/breakdown/_predict.html", ctx)
    try:
        out = backend.post("/v1/ml/predict", {"kind": form.cleaned_data["kind"],
                                              "readings": readings[:200_000]})
        record("breakdown_predicted", request=request, target_type="upload",
               target_id=upload.name[:100], detail={"readings": len(readings),
                                                    "status": out.get("status")})
        curve = out.get("survival_curve") or []
        ctx.update({"p": _decorate(out), "q": out.get("data_quality") or {},
                    "ex": out.get("explanation"),
                    "why_rows": _why_rows(out["explanation"]) if out.get("explanation") else [],
                    "chart": line_chart([
                        {"name": "Chance it has broken down by then", "style": "s3",
                         "points": [(pt["day"], 100.0 * pt["p_breakdown"]) for pt in curve]},
                    ], x_kind="number", y_unit="%", x_label="days from now", height=180)
                    if curve else None})
    except SERVICE_ERRORS as exc:
        ctx["error"] = error_text(exc)
    return render(request, "portal/breakdown/_predict.html", ctx)


def _model_context(request, result=None) -> dict:
    ctx = {"result": result}
    ctx["status"] = backend.try_get("/v1/ml/status", default={}) or {}
    try:
        ctx["card"] = backend.get("/v1/ml/model")
    except SERVICE_ERRORS:
        ctx["card"] = None
    models = backend.try_get("/v1/ml/models", default={}) or {}
    ctx["versions"] = list(reversed(models.get("versions") or []))[:15]
    ctx["runs"] = (backend.try_get("/v1/ml/runs", default={}, limit=10) or {}).get("runs", [])
    ctx["drift"] = backend.try_get("/v1/ml/drift", default=None)
    card = ctx["card"] or {}
    metrics = card.get("metrics") or {}
    ctx["m"] = metrics.get("candidate") or {}
    ctx["b"] = metrics.get("baseline") or {}
    expl = card.get("explainability") or {}
    ctx["expl"] = expl
    ctx["importance"] = _bars([d for d in (expl.get("global_importance") or [])
                               if d.get("importance", 0) > 0], "importance", 12)
    return ctx


@area("breakdown", permission="manage_ml_model", audit_view=False)
@require_GET
def ml_model(request):
    return render(request, "portal/breakdown/_model.html", _model_context(request))


@area("breakdown", permission="manage_ml_model")
@require_POST
def ml_retrain(request):
    try:
        backend.post("/v1/ml/retrain", None)
        record("ml_retrain_requested", request=request, target_type="model", target_id="breakdown")
        result = ("success", "Training started. It takes about a minute; this panel shows the run "
                             "when you refresh it. A new version goes live only if it passes the gate.")
    except SERVICE_ERRORS as exc:
        result = ("error", error_text(exc))
    return render(request, "portal/breakdown/_model.html", _model_context(request, result))


@area("breakdown", permission="manage_ml_model")
@require_POST
def ml_promote(request, version: str):
    if not VERSION.match(version):
        return render(request, "portal/breakdown/_model.html",
                      _model_context(request, ("error", "Unknown version.")))
    form = PromoteForm(request.POST)
    if not form.is_valid():
        return render(request, "portal/breakdown/_model.html",
                      _model_context(request, ("error", "Say why (at least a few words): "
                                                        "it is kept in the model's history.")))
    try:
        backend.post(f"/v1/ml/models/{version}/promote", {"reason": form.cleaned_data["reason"]})
        record("ml_model_promoted", request=request, target_type="model", target_id=version,
               detail={"reason": form.cleaned_data["reason"]})
        result = ("success", f"{version} is now in production.")
    except SERVICE_ERRORS as exc:
        result = ("error", error_text(exc))
    return render(request, "portal/breakdown/_model.html", _model_context(request, result))
