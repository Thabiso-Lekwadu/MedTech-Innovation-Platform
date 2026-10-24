"""Cold Chain Monitor: the live estate, feed controls, stock, registration,
decommissioning. Ported from the retired Streamlit console, same calls, same rules,
same wording where the wording carries a rule."""
from __future__ import annotations

import re
from datetime import datetime

from django import forms
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.html import escape
from django.views.decorators.http import require_GET, require_POST

from audit.service import record

from .. import backend
from ..charts import line_chart
from ..decorators import area
from ..rbac import can
from accounts.privacy import ID_MESSAGE, contains_id_number
from .common import SERVICE_ERRORS, error_text, estate, perms, products, respond

ASSET_ID = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
LIVE_REFRESH_SECONDS = 5
KINDS = ["domestic_refrigerator", "ice_lined_refrigerator", "blood_bank_refrigerator", "cooler_box", "freezer", "cold_room"]
SENSORS = ["", "tmp117", "sht4x", "ds18b20", "dht22", "dht11", "pt100", "simulated"]
TIERS = {"act_now": ("tier-act", "Act now"), "at_risk": ("tier-risk", "At risk"),
         "watch": ("tier-watch", "Watch"), "nominal": ("tier-ok", "Nominal")}


def _check_id(value: str) -> str:
    if not value or not ASSET_ID.match(value):
        raise Http404
    return value


# ---------------------------------------------------------------------------
# The live panel
# ---------------------------------------------------------------------------
def _chart(asset: dict):
    history = backend.try_get(f"/v1/assets/{asset['asset_id']}/history", default={}, limit=400) or {}
    readings = history.get("readings") or []
    limits = asset.get("limits") or {}
    lo, hi = limits.get("lower_c"), limits.get("upper_c")
    hl = []
    if lo is not None and hi is not None:
        hl = [{"y": hi, "label": "Upper limit"}, {"y": lo, "label": "Lower limit"}]
    return line_chart([{"name": "Temperature", "points": [(r.get("ts"), r.get("temp_c")) for r in readings],
                        "style": "s0"}], y_unit="°C", hlines=hl, height=190, width=1100,
                      title=f"{asset['asset_id']} probe temperature", chart_id=f"temp-{asset['asset_id']}")


def _card(asset: dict) -> dict:
    pr = asset.get("priority") or {}
    tier_class, tier_label = TIERS.get(pr.get("tier_key") or "", ("", ""))
    limits = asset.get("limits") or {}
    target = asset.get("target_range_c") or [2.0, 8.0]
    lo = limits.get("lower_c", target[0])
    hi = limits.get("upper_c", target[1])
    temp = asset.get("last_temp_c")
    product = asset.get("product_detail") or {}
    doses_note = f"{int(asset.get('doses') or 0):,} doses"
    if asset.get("doses_are_estimated") and asset.get("vials") is not None:
        doses_note = f"{int(asset['vials']):,} vials ≈ {int(asset.get('doses') or 0):,} doses (est.)"
    cal = asset.get("calibration") or {}
    k_used = asset.get("k_per_hour_in_use", asset.get("k_per_hour")) or 0.0
    source = cal.get("parameter_source")
    if source == "digital_twin":
        n = cal.get("calibrations", 0)
        k_note = (f"decay constant k = {k_used:.3f}/h ±{cal.get('k_uncertainty_pct') or 0.0:.0f}% "
                  f"(learned from {n} episode{'s' if n != 1 else ''}"
                  f"{'' if cal.get('field_calibrated') else ', simulated'})")
    elif source == "digital_twin_conservative_bound":
        k_note = (f"decay constant k = {k_used:.3f}/h (configured, the twin learned "
                  f"{cal.get('k_learned_per_hour')}/h from simulated data only, which would "
                  "lengthen the margin, so it is not used)")
    else:
        k_note = f"decay constant k = {k_used:.3f}/h (assumed, not measured)"
    assessment = asset.get("sensor_assessment") or {}
    spec = assessment.get("sensor") or {}
    batches = [b for b in (asset.get("batches") or []) if b.get("active")]
    stock = asset.get("stock") or {}
    by_status = stock.get("by_status") or {}
    worst = next((b for b in batches if b["batch_id"] == stock.get("worst")), None)
    return {
        "a": asset, "tier_class": tier_class, "tier_label": tier_label, "priority": pr,
        "product": product, "doses_note": doses_note, "temp": temp, "lo": lo, "hi": hi,
        "in_range": temp is not None and lo <= temp <= hi,
        "upper_source": limits.get("upper_source", "product label"),
        "exposure": asset.get("exposure") or {}, "k_note": k_note,
        "assessment": assessment, "spec": spec,
        "spec_range": spec.get("range_c") or [0, 0],
        "batches": batches, "stock": stock, "stock_open": bool(by_status.get("review") or by_status.get("discard")),
        "worst": worst if worst and worst.get("disposition") != "usable" else None,
        "outlook": asset.get("stock_outlook") or {},
        "chart": _chart(asset),
    }


def _panel_context(request, order: str | None = None) -> dict:
    if order in ("priority", "facility"):
        request.session["cp_monitor_order"] = order
    order = request.session.get("cp_monitor_order", "priority")
    ctx: dict = {"order": order, "refresh_s": LIVE_REFRESH_SECONDS,
                 "updated": timezone.localtime().strftime("%H:%M:%S")}
    try:
        data = estate()
    except SERVICE_ERRORS as exc:
        ctx["panel_error"] = error_text(exc)
        return ctx
    rows = data.get("assets") or []
    cards = [_card(r) for r in rows]
    reporting = [r for r in rows if r.get("last_temp_c") is not None]
    groups = []
    if order == "facility":
        by: dict[str, list] = {}
        for c in cards:
            by.setdefault(c["a"].get("facility_id") or "n/a", []).append(c)
        groups = [{"facility": f, "cards": cs,
                   "doses": sum(int(c["a"].get("doses") or 0) for c in cs)} for f, cs in by.items()]
    ctx.update({
        "rows": rows, "cards": cards, "groups": groups, "summary": data.get("summary") or {},
        "reporting": len(reporting),
        "discard_count": sum(1 for r in rows if r.get("disposition") == "discard"),
    })
    return ctx


@area("monitor")
@require_GET
def monitor(request):
    ctx = _panel_context(request)
    ctx.update(_feed_context())
    ctx.update(perms(request, "record_stock", "manage_appliances", "purge_appliances",
                     "control_simulator", "use_advisory"))
    return render(request, "portal/monitor/page.html", ctx)


@area("monitor")
@require_GET
def monitor_panel(request):
    ctx = _panel_context(request, request.GET.get("order"))
    ctx.update(perms(request, "use_advisory"))
    return render(request, "portal/monitor/_panel.html", ctx)


# ---------------------------------------------------------------------------
# Live feed (the simulator)
# ---------------------------------------------------------------------------
def _feed_context() -> dict:
    status = backend.try_get("/v1/simulator", default={}) or {}
    try:
        empty = not (estate().get("assets") or [])
    except SERVICE_ERRORS:
        empty = False
    return {"feed": status, "feed_running": bool(status.get("running")),
            "estate_empty": empty,
            "feed_intervals": [5, 10, 30, 60], "feed_outages": [3, 6, 12, 36, 168]}


@area("monitor")
@require_GET
def feed(request):
    ctx = _feed_context()
    ctx.update(perms(request, "control_simulator"))
    return render(request, "portal/monitor/_feed.html", ctx)


@area("monitor", permission="control_simulator")
@require_POST
def feed_action(request):
    op = request.POST.get("op", "")
    result = None
    try:
        if op == "demo":
            out = backend.post("/v1/demo/estate", {})
            record("demo_estate_loaded", request=request, detail={"created": out.get("created") or []})
            result = ("success", f"Registered {len(out.get('created') or [])} appliance(s): "
                                 f"{', '.join(out.get('created') or [])}")
        elif op == "start":
            interval = float(request.POST.get("interval_s", "5"))
            outage = float(request.POST.get("outage_mean_hours", "36"))
            if interval not in (5, 10, 30, 60) or outage not in (3, 6, 12, 36, 168):
                raise backend.BackendError(400, "Choose an interval and outage rate from the lists.")
            backend.post("/v1/simulator/start", {"interval_s": interval, "outage_mean_hours": outage})
            record("simulator_started", request=request, detail={"interval_s": interval,
                                                                 "outage_mean_hours": outage})
        elif op == "stop":
            backend.post("/v1/simulator/stop", {})
            record("simulator_stopped", request=request)
        elif op in ("outage", "restore", "door"):
            asset_id = _check_id(request.POST.get("asset_id", ""))
            backend.post("/v1/simulator/event", {"asset_id": asset_id, "event": op})
            record("simulator_event", request=request, target_type="asset", target_id=asset_id,
                   detail={"event": op})
        else:
            raise backend.BackendError(400, "Unknown action.")
    except SERVICE_ERRORS as exc:
        result = ("error", error_text(exc))
    ctx = _feed_context()
    ctx.update(perms(request, "control_simulator"))
    ctx["result"] = result
    return respond(request, "portal/monitor/_feed.html", "portal/monitor/_feed.html", ctx,
                   trigger="cp-refresh")


# ---------------------------------------------------------------------------
# Stock in and out
# ---------------------------------------------------------------------------
def _stock_context(request, asset_id: str | None, mode: str) -> dict:
    ctx: dict = {"mode": mode if mode in ("in", "out") else "in"}
    try:
        rows = estate().get("assets") or []
    except SERVICE_ERRORS as exc:
        ctx.update({"stock_rows": [], "load_error": error_text(exc)})
        return ctx
    ctx["stock_rows"] = rows
    if not rows:
        return ctx
    ids = [r["asset_id"] for r in rows]
    asset_id = asset_id if asset_id in ids else ids[0]
    current = next(r for r in rows if r["asset_id"] == asset_id)
    info = backend.try_get(f"/v1/assets/{asset_id}/stock", default={}) or {}
    catalogue = products()
    allowed = [k for k in (current.get("products_allowed") or [current.get("product")]) if k]
    ordered = allowed + [k for k in catalogue if k not in allowed]
    options = info.get("options") or {}
    active = [b for b in (info.get("batches") or []) if b.get("active")]
    ctx.update({
        "asset_id": asset_id, "current": current, "info": info,
        "product_choices": [(k, (catalogue.get(k) or {}).get("label", k)) for k in ordered],
        "packaging": options.get("packaging") or [{"key": "as_probe", "label": "Same as probe"}],
        "reasons": options.get("removal_reasons") or ["used", "discarded"],
        "active_batches": active, "pooled": info.get("pooled_stock") or {},
    })
    wanted = request.GET.get("batch", "")
    ids_b = [b["batch_id"] for b in active]
    ctx["selected_batch"] = wanted if wanted in ids_b else (ids_b[0] if ids_b else "")
    return ctx


@area("monitor")
@require_GET
def stock(request):
    ctx = _stock_context(request, request.GET.get("asset"), request.GET.get("mode", "in"))
    ctx.update(perms(request, "record_stock"))
    return render(request, "portal/monitor/_stock.html", ctx)


class StockInForm(forms.Form):
    product = forms.RegexField(regex=r"^[a-z0-9_]{1,64}$")
    unit = forms.ChoiceField(choices=[("vials", "Vials"), ("doses", "Doses")])
    qty = forms.IntegerField(min_value=1, max_value=10_000_000)
    lot = forms.CharField(max_length=64, required=False)
    expiry = forms.RegexField(regex=r"^(\d{4}-\d{2}(-\d{2})?)?$", required=False,
                              error_messages={"invalid": "Use YYYY-MM-DD or YYYY-MM."})
    packaging = forms.RegexField(regex=r"^[a-z0-9_]{1,40}$")
    arrival_temp = forms.FloatField(min_value=-40, max_value=60, required=False)
    use_arrival = forms.BooleanField(required=False)
    consignment = forms.RegexField(regex=r"^[A-Za-z0-9_.\-]{0,64}$", required=False)
    prior = forms.FloatField(min_value=0, max_value=200, required=False)
    note = forms.CharField(max_length=500, required=False)

    def clean(self):
        d = super().clean()
        for f in ("note", "lot"):
            if contains_id_number(d.get(f) or ""):
                self.add_error(f, ID_MESSAGE)
        return d


@area("monitor", permission="record_stock")
@require_POST
def stock_in(request, asset_id: str):
    _check_id(asset_id)
    form = StockInForm(request.POST)
    result = None
    if not form.is_valid():
        result = ("error", "; ".join(f"{k}: {' '.join(v)}" for k, v in form.errors.items()))
    else:
        d = form.cleaned_data
        body = {"product": d["product"], "lot": d["lot"], "expiry": d["expiry"] or "",
                "packaging": d["packaging"], "note": d["note"],
                d["unit"]: int(d["qty"])}
        if d["use_arrival"] and d["arrival_temp"] is not None:
            body["initial_temp_c"] = float(d["arrival_temp"])
        if d["consignment"]:
            body["consignment_id"] = d["consignment"]
        if d["prior"]:
            body["prior_budget_used_fraction"] = d["prior"] / 100.0
        try:
            out = backend.post(f"/v1/assets/{asset_id}/stock", body)
            added = out.get("added") or {}
            record("stock_in", request=request, target_type="asset", target_id=asset_id,
                   detail={"batch": added.get("batch_id"), "product": d["product"],
                           "quantity": int(d["qty"]), "unit": d["unit"], "lot": d["lot"]})
            if out.get("merged_into_existing"):
                msg = (f"Added {int(out.get('doses_added') or 0):,} doses to the existing batch "
                       f"{added.get('batch_id')}, now {int(added.get('doses') or 0):,} doses.")
            else:
                msg = (f"Recorded {added.get('batch_id')}: {int(added.get('doses') or 0):,} doses, "
                       f"{(added.get('disposition') or '').upper()}.")
            if out.get("adopted_existing"):
                msg += (f" The stock already in {asset_id} became batch "
                        f"{out['adopted_existing'].get('batch_id')} and keeps its history.")
            result = ("success", msg)
        except SERVICE_ERRORS as exc:
            result = ("error", error_text(exc))
    ctx = _stock_context(request, asset_id, "in")
    ctx.update(perms(request, "record_stock"))
    ctx["result"] = result
    return respond(request, "portal/monitor/_stock.html", "portal/monitor/_stock.html", ctx,
                   trigger="cp-refresh")


REMOVAL_REASONS = {"used", "discarded", "transferred", "returned", "correction"}


def _needs_approval(request, asset_id: str, batch_id: str, reason: str, doses: int):
    """Discarding, transferring or returning stock is an executive decision.
    Anyone without approval rights must quote an approved action request for
    this appliance; Managers act on their own authority and are audited. A
    correction changes the record itself, so only a Manager records one.

    On success the approval is claimed (it cannot be used twice) and left on
    the request for `stock_out` to complete or release."""
    from ..actions_policy import REMOVAL_NEEDS_APPROVAL
    from .actions import approval_covers, approved_request_for, claim

    request._cp_approval = None
    if reason == "correction" and not can(request.user, "approve_action"):
        return ("error", "A stock correction changes the record, so a Manager records it. "
                         "Ask your facility manager, and tell them the batch and the right count.")
    wanted = REMOVAL_NEEDS_APPROVAL.get(reason)
    if not wanted:
        return None
    ref = (request.POST.get("approval_ref") or "").strip()
    if can(request.user, "approve_action") and not ref:
        return None
    approval = approved_request_for(ref, asset_id, wanted)
    if approval is None:
        return ("error", f"Recording stock as {reason} needs an approved action request for "
                         f"{asset_id}. Ask for one on the Guidance or Action Requests tab, and type "
                         "its number (for example AR-2026-0001) here once a Manager has approved it.")
    problem = approval_covers(approval, request.user, batch_id, doses)
    if problem:
        return ("error", problem)
    if not claim(approval):
        return ("error", f"{approval.ref} has just been used for another removal.")
    request._cp_approval = approval
    return None


def _complete_approval(request, approval, batch_id: str, doses: int) -> None:
    approval.refresh_from_db()
    approval.status = "completed"
    approval.completed_by, approval.completed_at = request.user, timezone.now()
    approval.outcome_note = f"Recorded on the Cold Chain Monitor: {doses:,} doses removed from batch {batch_id}."
    approval.save()
    record("action_completed", request=request, target_type="action_request", target_id=approval.ref,
           detail={"action": approval.action, "asset_id": approval.asset_id, "note": approval.outcome_note})


@area("monitor", permission="record_stock")
@require_POST
def stock_out(request, asset_id: str, batch_id: str):
    _check_id(asset_id)
    _check_id(batch_id)
    reason = request.POST.get("reason", "")
    note = (request.POST.get("note") or "")[:500]
    result = None
    try:
        part = int(request.POST.get("doses") or 0)
        if part < 0 or reason not in REMOVAL_REASONS:
            raise ValueError
    except ValueError:
        result = ("error", "Choose a reason and a whole, non-negative number of doses.")
    else:
        result = (("error", ID_MESSAGE) if contains_id_number(note)
                  else _needs_approval(request, asset_id, batch_id, reason, part))
    if result is None:
        approval = getattr(request, "_cp_approval", None)
        if approval is not None:
            note = (f"[{approval.ref}] " + note)[:500]
        body = {"reason": reason, "note": note}
        if part:
            body["doses"] = part
        try:
            out = backend.post(f"/v1/assets/{asset_id}/stock/{batch_id}/remove", body)
            at = out.get("exposure_at_removal") or {}
            record("stock_out", request=request, target_type="batch", target_id=batch_id,
                   detail={"asset": asset_id, "reason": reason,
                           "doses": int(out.get("doses_removed") or 0),
                           "approved_request": approval.ref if approval else ""})
            if approval is not None:
                _complete_approval(request, approval, batch_id, int(out.get("doses_removed") or 0))
            result = ("success", f"Recorded: {int(out.get('doses_removed') or 0):,} doses "
                                 f"{out.get('reason')}. At removal the batch was "
                                 f"{(at.get('disposition') or '').upper()}.")
        except SERVICE_ERRORS as exc:
            if approval is not None:
                from .actions import release
                release(approval)
            result = ("error", error_text(exc))
    ctx = _stock_context(request, asset_id, "out")
    ctx.update(perms(request, "record_stock"))
    ctx["result"] = result
    return respond(request, "portal/monitor/_stock.html", "portal/monitor/_stock.html", ctx,
                   trigger="cp-refresh")


# ---------------------------------------------------------------------------
# Facility search (the console's facility_picker)
# ---------------------------------------------------------------------------
def facility_matches(term: str, kind: str | None = None, limit: int = 40) -> list[dict]:
    params = {"limit": limit}
    if term:
        params["q"] = term[:80]
    if kind:
        params["kind"] = kind
    return (backend.try_get("/v1/facilities", default={}, **params) or {}).get("facilities") or []


def _facility_label(f: dict) -> str:
    return f"{f['name']} · {f['facility_id']}" + (f" · {f['province']}" if f.get("province") else "")


@area("monitor")
@require_GET
def facility_options(request):
    """<option>s for a facility search box, swapped into its <select>."""
    matches = facility_matches(request.GET.get("q", "").strip(), request.GET.get("kind") or None)
    if not matches:
        return HttpResponse('<option value="">No registered facility matches that</option>')
    selected = request.GET.get("selected", "")
    html = "".join(
        f'<option value="{escape(f["facility_id"])}"{" selected" if f["facility_id"] == selected else ""}>'
        f'{escape(_facility_label(f))}</option>' for f in matches)
    return HttpResponse(html)


# ---------------------------------------------------------------------------
# Register or update an appliance
# ---------------------------------------------------------------------------
class RegisterForm(forms.Form):
    facility_id = forms.RegexField(regex=r"^[A-Za-z0-9_.\-]{1,64}$",
                                   error_messages={"required": "Pick a facility first."})
    asset_id = forms.RegexField(regex=ASSET_ID, max_length=64)
    appliance_model = forms.CharField(max_length=200, required=False)
    kind = forms.ChoiceField(choices=[(k, k) for k in KINDS])
    products = forms.MultipleChoiceField(choices=[], error_messages={
        "required": "Choose at least one product this unit may hold."})
    alarm_min = forms.FloatField(min_value=-60, max_value=60)
    alarm_max = forms.FloatField(min_value=-60, max_value=60)
    setpoint = forms.FloatField(min_value=-40, max_value=20)
    k_per_hour = forms.FloatField(min_value=0.05, max_value=10)
    reserve = forms.FloatField(min_value=0, max_value=40)
    sensor = forms.ChoiceField(choices=[(s, s or "(not fitted yet)") for s in SENSORS], required=False)
    room_id = forms.RegexField(regex=ASSET_ID, max_length=64, required=False)

    def __init__(self, *a, catalogue=None, **kw):
        super().__init__(*a, **kw)
        self.fields["products"].choices = [(k, v.get("label", k)) for k, v in (catalogue or {}).items()]

    def clean(self):
        d = super().clean()
        if d.get("alarm_min") is not None and d.get("alarm_max") is not None \
                and d["alarm_min"] >= d["alarm_max"]:
            raise forms.ValidationError("The low alarm must be below the high alarm.")
        return d


def _register_context(request, data=None, result=None, compat=None) -> dict:
    catalogue = products()
    data = data or {}
    chosen = [p for p in (data.getlist("products") if hasattr(data, "getlist") else data.get("products", []))
              if p in catalogue]
    if not chosen and "asset_id" not in data and catalogue:
        chosen = [next(iter(catalogue))]   # first visit: start with one ticked, as the console does
    first = catalogue.get(chosen[0]) if chosen else {}
    window = (first or {}).get("storage_window_c") or [2.0, 8.0]

    def val(name, default):
        v = data.get(name) if data else None
        return v if v not in (None, "") else default

    q = val("q", "Jozini")
    facilities = None
    fixed = None
    from .. import scope
    ref = scope.reference().get("reference") or {}
    if ref.get("facility_id"):
        # This installation monitors one facility: appliances are registered there.
        fixed = {"facility_id": ref["facility_id"], "name": ref.get("name", ref["facility_id"])}
        facilities = [fixed]
    return {
        "catalogue": catalogue, "chosen": chosen, "first_product": first or {},
        "kinds": KINDS, "sensors": SENSORS, "fixed_facility": fixed,
        "facility_q": q, "facilities": facilities if facilities is not None else facility_matches(q),
        "v": {"facility_id": (fixed or {}).get("facility_id") or val("facility_id", ""), "asset_id": val("asset_id", "NEW-FRIDGE-01"),
              "appliance_model": val("appliance_model", ""), "kind": val("kind", KINDS[0]),
              "alarm_min": val("alarm_min", window[0]), "alarm_max": val("alarm_max", window[1]),
              "setpoint": val("setpoint", (window[0] + window[1]) / 2.0),
              "k_per_hour": val("k_per_hour", 0.8), "reserve": val("reserve", 0.0),
              "sensor": val("sensor", ""), "room_id": val("room_id", "")},
        "result": result, "compat": compat,
    }


@area("monitor", permission="manage_appliances")
@require_GET
def register(request):
    ctx = _register_context(request, request.GET)
    return render(request, "portal/monitor/_register.html", ctx)


@area("monitor", permission="manage_appliances")
@require_POST
def register_submit(request):
    catalogue = products()
    form = RegisterForm(request.POST, catalogue=catalogue)
    result, compat = None, None
    if not form.is_valid():
        errs = form.errors.get("__all__") or []
        errs += [f"{k}: {' '.join(v)}" for k, v in form.errors.items() if k != "__all__"]
        result = ("error", "; ".join(errs))
    else:
        d = form.cleaned_data
        try:
            out = backend.post("/v1/assets", {
                "asset_id": d["asset_id"], "facility_id": d["facility_id"], "kind": d["kind"],
                "products": d["products"], "product": d["products"][0],
                "k_per_hour": d["k_per_hour"], "latent_reserve_hours": d["reserve"],
                "setpoint_c": d["setpoint"], "alarm_min_c": d["alarm_min"],
                "alarm_max_c": d["alarm_max"], "appliance_model": d["appliance_model"],
                "sensor": d["sensor"] or None, "room_id": d.get("room_id") or None})
            record("appliance_registered", request=request, target_type="asset",
                   target_id=out.get("asset_id", d["asset_id"]),
                   detail={"created": bool(out.get("created")), "facility": d["facility_id"],
                           "products": d["products"]})
            verb = "Registered" if out.get("created") else "Updated"
            extra = "" if out.get("created") else f", {int(out.get('readings_preserved') or 0)} existing readings kept"
            result = ("success", f"{verb} {out.get('asset_id')} at {out.get('facility_name', d['facility_id'])}, "
                                 f"may hold {len(d['products'])} product(s), alarm band "
                                 f"{d['alarm_min']:g}–{d['alarm_max']:g} °C{extra}. "
                                 "Put stock in from Stock in and out.")
            compat = out.get("compatibility") or {}
        except SERVICE_ERRORS as exc:
            result = ("error", error_text(exc))
    ctx = _register_context(request, request.POST, result, compat)
    return respond(request, "portal/monitor/_register.html", "portal/monitor/_register.html", ctx,
                   trigger="cp-refresh, cp-estate-reg")


# ---------------------------------------------------------------------------
# Room sensors: the air around the appliances, and mains power
# ---------------------------------------------------------------------------
class RoomForm(forms.Form):
    room_id = forms.RegexField(regex=ASSET_ID, max_length=64)
    name = forms.CharField(max_length=120, required=False)
    sensor = forms.ChoiceField(choices=[(s, s or "(not fitted yet)") for s in SENSORS], required=False)


def _rooms_context(request, result=None) -> dict:
    from .. import scope
    ref = scope.reference().get("reference") or {}
    ctx = {"result": result, "facility": ref or None, "rooms": [], "load_error": None,
           "sensors": SENSORS}
    if ref.get("facility_id"):
        try:
            ctx["rooms"] = (backend.get("/v1/rooms", facility_id=ref["facility_id"]) or {}).get("rooms") or []
        except SERVICE_ERRORS as exc:
            ctx["load_error"] = error_text(exc)
    return ctx


@area("monitor", permission="manage_appliances")
@require_GET
def room_sensors(request):
    return render(request, "portal/monitor/_rooms.html", _rooms_context(request))


@area("monitor", permission="manage_appliances")
@require_POST
def room_sensor_submit(request):
    from .. import scope
    ref = scope.reference().get("reference") or {}
    form = RoomForm(request.POST)
    if not ref.get("facility_id"):
        result = ("error", "Set this installation's reference place on the System tab first: "
                           "a room sensor belongs to the facility being monitored.")
    elif not form.is_valid():
        result = ("error", "; ".join(f"{k}: {' '.join(v)}" for k, v in form.errors.items()))
    else:
        d = form.cleaned_data
        try:
            out = backend.post("/v1/rooms", {"room_id": d["room_id"], "facility_id": ref["facility_id"],
                                             "name": d["name"], "sensor": d["sensor"] or None})
            record("room_sensor_registered", request=request, target_type="room",
                   target_id=d["room_id"], detail={"facility": ref["facility_id"], "name": d["name"]})
            result = ("success", f"Room sensor {out.get('room_id', d['room_id'])} registered at "
                                 f"{ref.get('name', ref['facility_id'])}. Set ROOM_ID to this id on the node, "
                                 "and give each appliance in the room this room sensor (not needed if it is "
                                 "the facility's only one).")
        except SERVICE_ERRORS as exc:
            result = ("error", error_text(exc))
    return render(request, "portal/monitor/_rooms.html", _rooms_context(request, result))


# ---------------------------------------------------------------------------
# Decommission, purge, restore
# ---------------------------------------------------------------------------
def _decom_context(request, asset_id: str | None, mode: str, result=None) -> dict:
    ctx: dict = {"mode": "purge" if mode == "purge" else "decommission", "result": result}
    try:
        rows = estate().get("assets") or []
    except SERVICE_ERRORS as exc:
        rows = []
        ctx["load_error"] = error_text(exc)
    ctx["decom_rows"] = rows
    ids = [r["asset_id"] for r in rows]
    if ids:
        asset_id = asset_id if asset_id in ids else ids[0]
        ctx["asset_id"] = asset_id
        ctx["detail"] = backend.try_get(f"/v1/assets/{asset_id}", default={}) or {}
    retired = backend.try_get("/v1/assets/decommissioned", default={}) or {}
    ctx["retired"] = retired.get("decommissioned") or []
    ctx.update(perms(request, "manage_appliances", "purge_appliances"))
    return ctx


@area("monitor", permission="manage_appliances")
@require_GET
def decommission(request):
    return render(request, "portal/monitor/_decommission.html",
                  _decom_context(request, request.GET.get("asset"), request.GET.get("mode", "")))


@area("monitor", permission="manage_appliances")
@require_POST
def decommission_submit(request, asset_id: str):
    _check_id(asset_id)
    reason = (request.POST.get("reason") or "")[:300] or None
    if contains_id_number(reason or ""):
        return respond(request, "portal/monitor/_decommission.html", "portal/monitor/_decommission.html",
                       _decom_context(request, None, "decommission", ("error", ID_MESSAGE)))
    try:
        out = backend.delete(f"/v1/assets/{asset_id}", mode="decommission", reason=reason)
        record("appliance_decommissioned", request=request, target_type="asset", target_id=asset_id,
               detail={"reason": reason or ""})
        result = ("success", out.get("detail", f"{asset_id} decommissioned."))
    except SERVICE_ERRORS as exc:
        result = ("error", error_text(exc))
    return respond(request, "portal/monitor/_decommission.html", "portal/monitor/_decommission.html",
                   _decom_context(request, None, "decommission", result), trigger="cp-refresh, cp-estate-decom")


@area("monitor", permission="purge_appliances")
@require_POST
def purge_submit(request, asset_id: str):
    _check_id(asset_id)
    if request.POST.get("confirm", "").strip() != asset_id:
        result = ("error", "The id typed does not match. Nothing was deleted.")
    else:
        try:
            out = backend.delete(f"/v1/assets/{asset_id}", mode="purge", confirm=asset_id)
            record("appliance_purged", request=request, target_type="asset", target_id=asset_id,
                   detail={"detail": out.get("detail", "")})
            result = ("warning", out.get("detail", f"{asset_id} purged."))
        except SERVICE_ERRORS as exc:
            result = ("error", error_text(exc))
    return respond(request, "portal/monitor/_decommission.html", "portal/monitor/_decommission.html",
                   _decom_context(request, None, "decommission", result), trigger="cp-refresh, cp-estate-decom")


@area("monitor", permission="manage_appliances")
@require_POST
def restore_submit(request, asset_id: str):
    _check_id(asset_id)
    try:
        out = backend.post(f"/v1/assets/{asset_id}/restore", {})
        record("appliance_restored", request=request, target_type="asset", target_id=asset_id,
               detail={"readings_replayed": int(out.get("readings_replayed") or 0)})
        result = ("success", f"{out.get('asset_id', asset_id)} is back in service with "
                             f"{int(out.get('readings_replayed') or 0)} reading(s) replayed, its "
                             "accumulated exposure and heat budget came back with it, so nothing it "
                             "had already spent is forgotten.")
    except SERVICE_ERRORS as exc:
        result = ("error", error_text(exc))
    return respond(request, "portal/monitor/_decommission.html", "portal/monitor/_decommission.html",
                   _decom_context(request, None, "decommission", result), trigger="cp-refresh, cp-estate-decom")


# ---------------------------------------------------------------------------
# One appliance on its own page (a link that can be shared inside the team)
# ---------------------------------------------------------------------------
@area("monitor")
@require_GET
def asset_page(request, asset_id: str):
    _check_id(asset_id)
    try:
        asset = backend.get(f"/v1/assets/{asset_id}")
    except backend.BackendError as exc:
        if exc.status == 404:
            raise Http404 from exc
        return render(request, "portal/monitor/asset.html", {"service_error": error_text(exc)}, status=503)
    except backend.BackendUnavailable as exc:
        return render(request, "portal/monitor/asset.html", {"service_error": error_text(exc)}, status=503)
    ctx = {"c": _card(asset), "now": datetime.now()}
    ctx.update(perms(request, "use_advisory"))
    return render(request, "portal/monitor/asset.html", ctx)
