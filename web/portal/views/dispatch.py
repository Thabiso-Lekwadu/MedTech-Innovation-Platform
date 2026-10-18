"""Dispatch & Routing: ported from the retired Streamlit console, with the custody record
("proof of cold"), departure planning, nearest drop points and the live
vehicle. The route map is the console's own map builder (app/route_map.py),
served in a frame, so the picture is drawn by exactly the same code."""
from __future__ import annotations

import io
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_POST

from audit.service import record

from accounts.privacy import ID_MESSAGE, contains_id_number
from .. import backend, scope
from ..charts import bar_chart, line_chart
from ..csvsafe import SafeWriter
from ..decorators import area
from .common import SERVICE_ERRORS, error_text, perms, products
from .monitor import _check_id, facility_matches

ROOT = Path(settings.ROOT)
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))
import route_map  # noqa: E402  (the console's map builder, unchanged)
from route_map import route_map_html  # noqa: E402

# Serve Leaflet from this platform instead of unpkg.com, so the map code works
# with no internet. Only the OpenStreetMap tiles still need the network.
_STATIC = "/" + settings.STATIC_URL.strip("/")
route_map.LEAFLET_JS = f"{_STATIC}/vendor/leaflet/leaflet.js"
route_map.LEAFLET_CSS = f"{_STATIC}/vendor/leaflet/leaflet.css"

FAC_ID = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
EVENT_TYPES = ["leg_summary", "receipt", "excursion", "intervention", "disposition"]
CACHE_TTL = 3600


def _key(request, name: str) -> str:
    if not request.session.session_key:
        request.session.save()
    return f"cp:{name}:{request.session.session_key}"


def _state(request) -> dict:
    return request.session.get("cp_dispatch") or {}


def _save_state(request, **changes) -> dict:
    st = {**_state(request), **changes}
    request.session["cp_dispatch"] = st
    return st


def _facility_list() -> list[dict]:
    # Keyed by the reference place, so a change of place can never serve the
    # previous city's list (portal/scope.py).
    key = scope.cache_key("facilities:all")
    data = cache.get(key)
    if data is None:
        data = (backend.try_get("/v1/facilities", default={}, limit=3000) or {}).get("facilities") or []
        cache.set(key, data, 300)
    return data


def _is_hub(fid: str) -> bool:
    return str(fid).startswith(("DEP-", "HOSP-"))


def _trip_inputs(request, data) -> dict:
    """The consignment and trip set-up, validated, from a form or the session."""
    st = _state(request)
    catalogue = products()
    keys = list(catalogue) or ["hexavalent_dtp_hepb_hib_ipv"]
    origin = data.get("origin_id") or st.get("origin") or ""
    dest = data.get("destination_id") or st.get("destination") or ""
    if not FAC_ID.match(origin or "x!"):
        origin = ""
    if not FAC_ID.match(dest or "x!"):
        dest = ""
    chosen = [p for p in (data.getlist("products") if hasattr(data, "getlist") else []) if p in catalogue]
    if not chosen:
        chosen = [ln["product"] for ln in (st.get("lines") or []) if ln.get("product") in catalogue]
    if not chosen:
        chosen = [keys[0]]
    prefill = {ln["product"]: ln.get("doses") or 0 for ln in (st.get("lines") or [])}
    lines = []
    for k in chosen:
        raw = data.get(f"doses_{k}")
        try:
            doses = max(0, min(int(raw), 1_000_000)) if raw not in (None, "") else int(prefill.get(k, 600))
        except ValueError:
            doses = int(prefill.get(k, 600))
        lines.append({"product": k, "doses": doses})
    try:
        idle = max(0.0, min(float(data.get("idle_hours", st.get("idle", 0.5))), 12.0))
    except (TypeError, ValueError):
        idle = 0.5
    cargo = data.get("cargo") or st.get("cargo") or "active"
    cooling = cargo != "passive"
    trip_date = (data.get("trip_date") or st.get("trip_date") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", trip_date):
        trip_date = ""
    try:
        depart_hour = max(0, min(int(data.get("depart_hour", st.get("depart_hour", 8))), 23))
    except (TypeError, ValueError):
        depart_hour = 8
    return {"origin": origin, "destination": dest, "lines": lines, "chosen": chosen,
            "idle": idle, "cargo": "active" if cooling else "passive", "cooling": cooling,
            "catalogue": catalogue, "trip_date": trip_date, "depart_hour": depart_hour}


def _today() -> str:
    """Today in South Africa, the day the service plans in."""
    return timezone.localtime().date().isoformat()


def _setup_context(request, inputs: dict) -> dict:
    facs = _facility_list()
    by_id = {f["facility_id"]: f for f in facs}
    hubs = [f for f in facs if _is_hub(f["facility_id"])]
    # Stock leaves from the facility this installation monitors, by default.
    ref_id = (scope.reference().get("reference") or {}).get("facility_id")
    if ref_id and ref_id in by_id:
        hubs = [by_id[ref_id]] + [f for f in hubs if f["facility_id"] != ref_id]
    origin = inputs["origin"] or ref_id or (hubs[0]["facility_id"] if hubs else (facs[0]["facility_id"] if facs else ""))
    dest = inputs["destination"] or (facs[min(len(facs) - 1, 24)]["facility_id"] if facs else "")
    inputs = {**inputs, "origin": origin, "destination": dest}
    cat = inputs["catalogue"]
    windows = {tuple((cat.get(k) or {}).get("storage_window_c") or [2.0, 8.0]) for k in inputs["chosen"]}
    freezers = [(cat.get(k) or {}).get("label", k) for k in inputs["chosen"] if (cat.get(k) or {}).get("freeze_sensitive")]
    tolerant = [(cat.get(k) or {}).get("label", k) for k in inputs["chosen"] if not (cat.get(k) or {}).get("freeze_sensitive")]
    return {
        "t": inputs, "hubs": hubs, "origin_f": by_id.get(origin), "dest_f": by_id.get(dest),
        "origin_list": _around(hubs, by_id.get(origin)), "dest_list": _around(facs[:40], by_id.get(dest)),
        "line_rows": [{"key": ln["product"], "doses": ln["doses"], "p": cat.get(ln["product"]) or {}}
                      for ln in inputs["lines"]],
        "windows": sorted(windows) if len(windows) > 1 else None,
        "freezers": freezers if freezers and tolerant else None, "tolerant": tolerant,
        "note": _state(request).get("note"), "today": _today(),
    }


def _around(base: list[dict], selected: dict | None) -> list[dict]:
    """A short option list that always contains the current selection."""
    out = list(base)
    if selected and all(f["facility_id"] != selected["facility_id"] for f in out):
        out.insert(0, selected)
    return out


# ---------------------------------------------------------------------------
@area("dispatch")
@require_GET
def dispatch(request):
    inputs = _trip_inputs(request, {})
    ctx = _setup_context(request, inputs)
    ctx.update(_candidates_context())
    ctx.update(perms(request, "manage_consignments"))
    ctx["trip"] = cache.get(_key(request, "trip"))
    if ctx["trip"]:
        ctx.update(_trip_result_context(request, ctx["trip"], inputs))
    ctx["conditions"] = _conditions(ctx["t"]["origin"])
    return render(request, "portal/dispatch/page.html", ctx)


def _candidates_context() -> dict:
    roster = backend.try_get("/v1/dispatch/candidates", default={}, limit=200, max_tier=3) or {}
    entries = roster.get("candidates") or []
    return {"candidates": entries, "pending": [c for c in entries if c.get("urgent")][:8],
            "routine_count": sum(1 for c in entries if not c.get("urgent"))}


@area("dispatch", audit_view=False)
@require_GET
def facility_search(request):
    """Origin/destination search, over the whole register."""
    matches = facility_matches(request.GET.get("q", "").strip(), None, limit=60)
    return render(request, "portal/dispatch/_facility_options.html",
                  {"matches": matches, "selected": request.GET.get("selected", "")})


@area("dispatch")
@require_POST
def plan_move(request):
    """Carry an appliance's facility, product and dose count onto the trip set-up."""
    asset_id = _check_id(request.POST.get("asset_id", ""))
    roster = backend.try_get("/v1/dispatch/candidates", default={}, limit=200, max_tier=3) or {}
    cand = next((c for c in roster.get("candidates") or [] if c["asset_id"] == asset_id), None)
    if cand is None:
        raise Http404
    _save_state(request, origin=cand["facility_id"], lines=cand.get("consignment") or [],
                note=f"Pre-filled from {cand['asset_id']} at "
                     f"{cand.get('facility_name') or cand['facility_id']}, {cand.get('why') or ''}")
    # A verdict computed for a different load must not survive the change of load.
    cache.delete(_key(request, "trip"))
    cache.delete(_key(request, "plan"))
    resp = HttpResponse(status=204)
    resp["HX-Redirect"] = request.build_absolute_uri("/dispatch/") + "#setup"
    return resp


@area("dispatch")
@require_POST
def clear_prefill(request):
    request.session["cp_dispatch"] = {}
    cache.delete(_key(request, "trip"))
    cache.delete(_key(request, "plan"))
    resp = HttpResponse(status=204)
    resp["HX-Redirect"] = request.build_absolute_uri("/dispatch/")
    return resp


@area("dispatch", audit_view=False)
@require_GET
def setup(request):
    """Re-render the consignment block when products change."""
    inputs = _trip_inputs(request, request.GET)
    return render(request, "portal/dispatch/_consignment.html", _setup_context(request, inputs))


# ---------------------------------------------------------------------------
# Trip evaluation
# ---------------------------------------------------------------------------
def _trip_result_context(request, trip: dict, inputs: dict) -> dict:
    cat = inputs["catalogue"]
    leg = trip.get("leg") or {}
    geom = trip.get("geometry") or {}
    roads = [r for r in (geom.get("roads") or []) if r.get("distance_km", 0) >= 0.5]
    limiting = trip.get("limiting_product") or inputs["chosen"][0]
    window = cat.get(limiting) or {}
    trace = trip.get("trace") or []
    return {
        "trip": trip, "leg": leg, "geom": geom, "roads": roads,
        "window": window, "surface": list((leg.get("surface_profile") or {}).items())[:6],
        "trace_chart": line_chart([{"name": "Cargo temperature", "points": [(p.get("hours"), p.get("temp_c")) for p in trace], "style": "s0"}],
                                  x_kind="number", y_unit="°C", x_label="hours elapsed", height=200,
                                  band=(float(window.get("target_min_c", 2.0)), float(window.get("target_max_c", 8.0))))
        if trace else None,
        "cost_model": trip.get("cost_model") or {},
        "map_nonce": timezone.now().strftime("%H%M%S%f"),
    }


@area("dispatch")
@require_POST
def evaluate(request):
    inputs = _trip_inputs(request, request.POST)
    _save_state(request, origin=inputs["origin"], destination=inputs["destination"],
                lines=inputs["lines"], idle=inputs["idle"], cargo=inputs["cargo"],
                trip_date=inputs["trip_date"], depart_hour=inputs["depart_hour"])
    ctx = {"t": inputs}
    if not inputs["origin"] or not inputs["destination"]:
        ctx["error"] = "Choose an origin and a destination."
    elif inputs["origin"] == inputs["destination"]:
        ctx["error"] = "Origin and destination are the same facility. Pick a different drop point before evaluating."
    else:
        try:
            trip = backend.post("/v1/trip/evaluate", {
                "origin_id": inputs["origin"], "destination_id": inputs["destination"],
                "products": inputs["lines"], "idle_hours": inputs["idle"],
                "active_cooling": inputs["cooling"],
                **({"date": inputs["trip_date"], "depart_hour": inputs["depart_hour"]}
                   if inputs["trip_date"] and inputs["trip_date"] != _today() else {})})
            cache.set(_key(request, "trip"), trip, CACHE_TTL)
            record("trip_evaluated", request=request, detail={
                "origin": inputs["origin"], "destination": inputs["destination"],
                "disposition": trip.get("disposition"), "products": inputs["chosen"]})
            ctx.update(_trip_result_context(request, trip, inputs))
        except SERVICE_ERRORS as exc:
            ctx["error"] = error_text(exc)
    ctx.update(perms(request, "manage_consignments"))
    ctx.update(_custody_context(request, inputs))
    return render(request, "portal/dispatch/_trip.html", ctx)


@area("dispatch", audit_view=False)
@require_GET
@xframe_options_sameorigin
def trip_map(request):
    trip = cache.get(_key(request, "trip"))
    if not trip or not (trip.get("geometry") or {}).get("coordinates"):
        raise Http404
    inputs = _trip_inputs(request, {})
    cat = inputs["catalogue"]
    leg = trip["leg"]
    limiting = trip.get("limiting_product") or inputs["chosen"][0]
    w = cat.get(limiting) or {}
    html = route_map_html(
        geometry=trip["geometry"], origin=trip["origin"], destination=trip["destination"],
        trace=trip.get("trace"), target_min_c=float(w.get("target_min_c", 2.0)),
        target_max_c=float(w.get("target_max_c", 8.0)), drive_hours=float(leg["drive_hours"]),
        distance_km=float(leg["distance_km"]), vehicle="🚚" if inputs["cooling"] else "🧊",
        title=f"{leg.get('origin_name')} → {leg.get('destination_name')}")
    return _map_response(html)


def _map_response(html: str) -> HttpResponse:
    """The map page is the console's own Leaflet page, with Leaflet served from
    this platform. It keeps its inline script, so this one response carries a
    policy that allows inline script and OpenStreetMap tiles, and may only be
    framed by this platform."""
    resp = HttpResponse(html)
    # OpenStreetMap refuses tile requests that carry no Referer ("Access
    # blocked"). The platform's default policy (same-origin) strips it for
    # cross-site requests, so this page sends its origin, and only its origin.
    resp["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data: https://*.tile.openstreetmap.org; "
        "connect-src 'none'; font-src 'none'; frame-ancestors 'self'; base-uri 'none'; "
        "form-action 'none'")
    return resp


# ---------------------------------------------------------------------------
# Departure planning
# ---------------------------------------------------------------------------
def _conditions(origin: str) -> dict:
    payload = backend.try_get("/v1/trip/conditions", default={}, facility_id=origin) or {}
    return {"list": payload.get("conditions") or [{"key": "as_forecast", "label": "As forecast"}],
            "live": payload.get("live") or {}}


@area("dispatch", audit_view=False)
@require_GET
def conditions(request):
    origin = request.GET.get("origin_id", "")
    if not FAC_ID.match(origin or "x!"):
        raise Http404
    return render(request, "portal/dispatch/_conditions.html",
                  {"conditions": _conditions(origin), "t": {"origin": origin}})


def _plan_body(inputs, data, scenario):
    def num(name, lo, hi, default, cast=float):
        try:
            return max(lo, min(cast(data.get(name, default)), hi))
        except (TypeError, ValueError):
            return default
    return {
        "origin_id": inputs["origin"], "destination_id": inputs["destination"],
        "products": inputs["lines"], "days": num("days", 1, 16, 5, int),
        "slot_hours": num("slot", 1.0, 6.0, 3.0), "idle_hours": inputs["idle"],
        "active_cooling": inputs["cooling"], "scenario": scenario,
        "earliest_hour": num("earliest", 0, 23, 5, int), "latest_hour": num("latest", 0, 23, 18, int),
        "use_warnings": data.get("use_warnings") == "on",
        **({"date": data.get("plan_date")} if re.match(r"^\d{4}-\d{2}-\d{2}$", data.get("plan_date") or "") else {}),
        "warnings_province_level": data.get("province_level") == "on"}


@area("dispatch")
@require_POST
def plan(request):
    inputs = _trip_inputs(request, request.POST)
    scenario = request.POST.get("scenario", "as_forecast")
    ctx: dict = {}
    if not re.match(r"^[a-z_]{1,40}$", scenario):
        scenario = "as_forecast"
    if inputs["origin"] == inputs["destination"] or not inputs["origin"]:
        ctx["error"] = "Choose different origin and destination facilities first."
        return render(request, "portal/dispatch/_plan.html", ctx)
    try:
        body = _plan_body(inputs, request.POST, scenario)
        result = backend.post("/v1/trip/plan", body)
        cache.set(_key(request, "plan"), {"result": result, "body": body}, CACHE_TTL)
        record("departure_plan_ranked", request=request, detail={
            "origin": inputs["origin"], "destination": inputs["destination"], "scenario": scenario})
        ctx.update(_plan_context(result))
    except SERVICE_ERRORS as exc:
        ctx["error"] = error_text(exc)
    return render(request, "portal/dispatch/_plan.html", ctx)


def _plan_context(plan: dict) -> dict:
    slots = plan.get("slots") or []
    by_time = sorted(slots, key=lambda s: s.get("depart_at") or "")
    hourly = plan.get("hourly") or []
    return {
        "plan": plan, "forecast": plan.get("forecast") or {}, "summary": plan.get("summary") or {},
        "warn": plan.get("warnings") or {}, "slots": slots, "best": slots[0] if slots else None,
        "slot_chart": bar_chart([s["depart_label"] for s in by_time],
                                [s.get("peak_cargo_temp_c") for s in by_time], y_unit="°C",
                                title="Peak cargo temperature by departure") if slots else None,
        "hourly_chart": line_chart([{"name": "Ambient along the route", "points": [(h.get("ts"), h.get("temp_c")) for h in hourly], "style": "s2"}],
                                   y_unit="°C", height=220) if hourly else None,
    }


@area("dispatch", audit_view=False)
@require_GET
def plan_csv(request):
    cached = cache.get(_key(request, "plan"))
    if not cached:
        raise Http404
    slots = cached["result"].get("slots") or []
    out = io.StringIO()
    w = SafeWriter(out)
    w.writerow(["Rank", "Depart", "Days ahead", "Mean ambient (°C)", "Max ambient (°C)", "Peak cargo (°C)",
                "Arrival (°C)", "Disposition", "Limited by", "Doses lost", "Heat budget", "Freeze risk",
                "SAWS warnings", "Advised"])
    for s in slots:
        w.writerow([s.get("rank"), s.get("depart_label"), s.get("days_ahead"), s.get("mean_ambient_c"),
                    s.get("max_ambient_c"), s.get("peak_cargo_temp_c"), s.get("arrival_temp_c"),
                    s.get("disposition"), s.get("limiting_product_label"), s.get("doses_at_discard"),
                    "%.3f%%" % float(s.get("vvm_budget_used_pct") or 0), "yes" if s.get("any_freeze") else "",
                    ", ".join(sorted({w_.get("event") or "?" for w_ in s.get("warnings") or []})),
                    "NO" if s.get("not_advised") else ""])
    record("export", request=request, target_type="departure_plan", target_id=cached["body"]["origin_id"])
    resp = HttpResponse(out.getvalue(), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = (f'attachment; filename="departure_plan_{cached["body"]["origin_id"]}_'
                                   f'{datetime.now():%Y%m%d}.csv"')
    return resp


@area("dispatch")
@require_POST
def plan_all(request):
    inputs = _trip_inputs(request, request.POST)
    rows = []
    for entry in _conditions(inputs["origin"])["list"]:
        try:
            result = backend.post("/v1/trip/plan", {**_plan_body(inputs, request.POST, entry["key"]),
                                                    "use_warnings": False})
        except SERVICE_ERRORS:
            continue
        if not result.get("slots"):
            continue
        top = result["slots"][0]
        info = result.get("summary") or {}
        rows.append({"condition": entry["label"], "best": top.get("depart_label"),
                     "peak": top.get("peak_cargo_temp_c"), "disposition": top.get("disposition"),
                     "limited_by": top.get("limiting_product_label"), "lost": top.get("doses_at_discard"),
                     "safe": f"{info.get('safe_slots', 0)}/{info.get('slots', 0)}"})
    return render(request, "portal/dispatch/_plan_all.html", {"rows": rows})


@area("dispatch", audit_view=False)
@require_GET
def nearest(request):
    origin = request.GET.get("origin_id", "")
    if not FAC_ID.match(origin or "x!"):
        raise Http404
    try:
        near = backend.get("/v1/facilities/nearest", facility_id=origin, kind="clinic", limit=8)
        ctx = {"near": near.get("candidates") or []}
    except SERVICE_ERRORS as exc:
        ctx = {"error": error_text(exc)}
    return render(request, "portal/dispatch/_nearest.html", ctx)


# ---------------------------------------------------------------------------
# Proof of cold: the custody record
# ---------------------------------------------------------------------------
def _custody_context(request, inputs: dict | None = None, result=None) -> dict:
    inputs = inputs or _trip_inputs(request, {})
    existing = backend.try_get("/v1/consignments", default={}) or {}
    cid = request.session.get("cp_consignment")
    chain = backend.try_get(f"/v1/consignments/{cid}", default=None) if cid else None
    cat = inputs["catalogue"]
    total = sum(int(ln.get("doses") or 0) for ln in inputs["lines"])
    first = inputs["lines"][0]["product"] if inputs["lines"] else None
    cert = (chain or {}).get("certificate")
    receipt = (cert or {}).get("receipt") or {}
    return {
        "key_status": existing.get("key_status") or {}, "chain": chain, "cert": cert, "receipt": receipt,
        "is_final": bool(receipt.get("countersignature")),
        "verification": (chain or {}).get("verification") or {},
        "entry_count": ((chain or {}).get("verification") or {}).get(
            "entries", len((chain or {}).get("entries") or [])),
        "proof": request.session.get("cp_custody_proof") if cid else None,
        "default_id": "CON-%s-%s" % (datetime.now().strftime("%Y%m%d"),
                                     str(abs(hash((inputs["origin"], inputs["destination"]))))[:4]),
        "total_doses": total, "first_label": (cat.get(first) or {}).get("label", first or "n/a"),
        "product_label": (cat.get((chain or {}).get("product")) or {}).get("label", (chain or {}).get("product")),
        "event_types": EVENT_TYPES, "t": inputs, "custody_result": result,
        "manage_consignments": perms(request, "manage_consignments")["manage_consignments"],
        "risk": _risk_for(request, chain) if chain and not cert else None,
        "destination": _chain_ends(chain)[1],
        "sign_problem": (_receiving_manager_problem(request, cid, _chain_ends(chain)[1])
                         if chain and cert and not receipt.get("countersignature") else None),
        "consignments": [c for c in (existing.get("consignments") or [])][:50],
        "vehicle_id": next((c.get("vehicle_id") for c in (existing.get("consignments") or [])
                            if c.get("consignment_id") == cid), None),
    }


@area("dispatch", audit_view=False)
@require_GET
def custody(request):
    return render(request, "portal/dispatch/_custody.html", _custody_context(request))


def _custody_after(request, result, action=None, **detail):
    if action:
        record(action, request=request, target_type="consignment",
               target_id=request.session.get("cp_consignment", ""), detail=detail)
    return render(request, "portal/dispatch/_custody.html", _custody_context(request, result=result))


@area("dispatch", permission="manage_consignments")
@require_POST
def custody_create(request):
    inputs = _trip_inputs(request, request.POST)
    cid = request.POST.get("consignment_id", "").strip()
    handler = (request.POST.get("handler_ref") or "").strip()[:64] or "unspecified"
    if not FAC_ID.match(cid or "x!"):
        return _custody_after(request, ("error", "Consignment IDs use letters, digits, dot, dash and underscore."))
    try:
        out = backend.post("/v1/consignments", {
            "consignment_id": cid, "origin_id": inputs["origin"], "destination_id": inputs["destination"],
            "product": inputs["lines"][0]["product"] if inputs["lines"] else None,
            "doses": sum(int(ln.get("doses") or 0) for ln in inputs["lines"]), "handler_ref": handler})
        request.session["cp_consignment"] = out["consignment_id"]
        request.session.pop("cp_custody_proof", None)
        return _custody_after(request, None, "consignment_created",
                              origin=inputs["origin"], destination=inputs["destination"])
    except SERVICE_ERRORS as exc:
        return _custody_after(request, ("error", error_text(exc)))


@area("dispatch", permission="manage_consignments")
@require_POST
def custody_event(request):
    cid = request.session.get("cp_consignment")
    event_type = request.POST.get("event_type", "")
    if not cid or event_type not in EVENT_TYPES:
        return _custody_after(request, ("error", "Choose an event type."))
    note = (request.POST.get("note") or "")[:500]
    if contains_id_number(note):
        return _custody_after(request, ("error", ID_MESSAGE))
    payload = {"note": note} if note else {}
    trip = cache.get(_key(request, "trip"))
    if event_type == "leg_summary" and trip:
        leg = trip.get("leg") or {}
        payload.update({"distance_km": leg.get("distance_km"), "drive_hours": leg.get("drive_hours"),
                        "arrival_temp_c": trip.get("arrival_temp_c"), "peak_temp_c": trip.get("peak_temp_c"),
                        "disposition": trip.get("disposition"),
                        "limiting_product": trip.get("limiting_product")})
    try:
        backend.post(f"/v1/consignments/{cid}/event", payload, event_type=event_type)
        return _custody_after(request, None, "consignment_event", event_type=event_type)
    except SERVICE_ERRORS as exc:
        return _custody_after(request, ("error", error_text(exc)))


def _chain_ends(chain: dict | None) -> tuple[str | None, str | None]:
    """(origin, destination) from the chain's own dispatch entry."""
    for e in (chain or {}).get("entries") or []:
        if e.get("event_type") == "dispatch":
            p = e.get("payload") or {}
            return p.get("from_facility"), p.get("to_facility")
    return None, None


def _risk_for(request, chain: dict | None) -> dict | None:
    """The simulated journey risk for THIS consignment, if it was evaluated.

    The evaluated trip must have the same origin and destination as the
    consignment. A trip evaluated for some other pair is not this journey's
    risk, and showing it before dispatch would be worse than showing nothing.
    """
    trip = cache.get(_key(request, "trip"))
    origin, dest = _chain_ends(chain)
    if not trip or not origin or not dest:
        return None
    if ((trip.get("origin") or {}).get("facility_id") != origin
            or (trip.get("destination") or {}).get("facility_id") != dest):
        return None
    rq = trip.get("road_quality") or {}
    return {
        "disposition": trip.get("disposition"),
        "limiting_product": trip.get("limiting_product_label") or trip.get("limiting_product"),
        "arrival_temp_c": trip.get("arrival_temp_c"), "peak_temp_c": trip.get("peak_temp_c"),
        "lines": [{"product": ln.get("product_label") or ln.get("product"),
                   "disposition": ln.get("disposition"),
                   "within_range": ln.get("within_range", True),
                   "reasons": ln.get("reasons") or [ln.get("detail")]}
                  for ln in trip.get("lines") or []],
        "road_quality": {"label": rq.get("label"), "score": rq.get("score"),
                         "band": rq.get("band"), "confidence": rq.get("confidence"),
                         "unknown_share": rq.get("unknown_share")},
        "warnings": [{"id": w.get("id"), "event": w.get("event"),
                      "alert_type": w.get("alert_type"), "simulated": w.get("simulated")}
                     for w in trip.get("warnings_applied") or []],
        "warnings_note": trip.get("warnings_note"),
        "journey": trip.get("journey") or {},
    }


@area("dispatch", permission="manage_consignments")
@require_POST
def custody_seal(request):
    """Seal at dispatch, only after the simulated risk has been seen.

    The evaluated trip for this consignment's own origin and destination is
    required. DISCARD refuses the seal (send nothing that the simulation says
    arrives unusable); REVIEW needs an explicit acknowledgement. The risk that
    was shown is written into the chain as a `risk_assessment` entry before
    the seal, so the certificate carries what the dispatcher saw.
    """
    cid = request.session.get("cp_consignment")
    facility = request.POST.get("facility_id", "")
    if not cid or not FAC_ID.match(facility or "x!"):
        return _custody_after(request, ("error", "Name the facility this consignment is addressed to."))
    chain = backend.try_get(f"/v1/consignments/{cid}", default=None)
    _origin, dest = _chain_ends(chain)
    if dest and facility != dest:
        return _custody_after(request, ("error", f"This consignment was raised for {dest}. "
                                                 "It can only be consigned to that facility."))
    risk = _risk_for(request, chain)
    if risk is None:
        return _custody_after(request, ("error", "Evaluate this trip first (same origin and destination, "
                                                 "and the day it will travel). The simulated risk must be "
                                                 "seen before dispatch."))
    disposition = (risk.get("disposition") or "").lower()
    if disposition == "discard":
        return _custody_after(request, ("error", "The simulation says this load would arrive DISCARD. "
                                                 "Do not send it: change the cargo container, the day or "
                                                 "time, and evaluate again."))
    if disposition == "review" and request.POST.get("risk_ack") != "on":
        return _custody_after(request, ("error", "The simulation says REVIEW. Tick the box to confirm the "
                                                 "pharmacist has been consulted before sealing."))
    try:
        backend.post(f"/v1/consignments/{cid}/event",
                     {**risk, "acknowledged_review": disposition == "review"},
                     event_type="risk_assessment")
        record("consignment_risk_recorded", request=request, target_type="consignment", target_id=cid,
               detail={"disposition": disposition,
                       "road_quality": risk["road_quality"].get("score"),
                       "warnings": len(risk["warnings"])})
        backend.post(f"/v1/consignments/{cid}/seal", None, facility_id=facility)
        return _custody_after(request, None, "consignment_sealed", facility=facility)
    except SERVICE_ERRORS as exc:
        return _custody_after(request, ("error", error_text(exc)))


def _sealer_of(cid: str) -> str | None:
    from audit.models import AuditEvent
    ev = (AuditEvent.objects.filter(action="consignment_sealed", target_type="consignment",
                                    target_id=cid, outcome="success")
          .order_by("-seq").first())
    return ev.actor_username if ev else None


def _receiving_manager_problem(request, cid: str, destination: str | None) -> str | None:
    """Why this person may not sign the delivery, or None if they may.

    The receiving facility manager signs: a Manager whose home facility (set
    by an Administrator on the Users tab) is this consignment's destination,
    who did not seal it.
    """
    from accounts.views import profile_for
    from ..rbac import MANAGER, roles_of
    if MANAGER not in roles_of(request.user):
        return ("Only the receiving facility's Manager can sign for this delivery. "
                "Your role is not Manager.")
    home = (profile_for(request.user).home_facility_id or "").strip()
    if not destination:
        return "This consignment does not name its destination, so nobody can sign for it."
    if home != destination:
        return (f"Only the Manager of {destination} can sign for this delivery. "
                + (f"Your home facility is {home}." if home else
                   "You have no home facility; an Administrator sets it on the Users tab."))
    if _sealer_of(cid) == request.user.get_username():
        return "You sealed this consignment, so you cannot also sign for its delivery."
    return None


@area("dispatch", permission="manage_consignments")
@require_POST
def custody_confirm(request):
    """The receiving facility manager signs for the delivery.

    Three things together: the person (a Manager whose home facility is the
    destination, not the person who sealed it), their authenticator code (the
    same second-factor signature as an action request, with replay protection
    and lockout), and the facility's receiving key (checked by the service).
    """
    from django.conf import settings as dj_settings
    from accounts import security
    from accounts.views import profile_for
    cid = request.session.get("cp_consignment")
    if not cid:
        return _custody_after(request, ("error", "Open a consignment first."))
    chain = backend.try_get(f"/v1/consignments/{cid}", default=None)
    _origin, facility = _chain_ends(chain)
    problem = _receiving_manager_problem(request, cid, facility)
    if problem:
        record("access_denied", request=request, outcome="denied", target_type="consignment",
               target_id=cid, detail={"reason": "not the receiving facility manager"})
        return _custody_after(request, ("error", problem))
    profile = profile_for(request.user)
    code = (request.POST.get("code") or "").strip()
    secret = security.decrypt(profile.totp_secret_enc) if profile.totp_secret_enc else None
    step = security.verify_totp(secret, code, profile.totp_last_step) if (secret and code) else None
    if step is None or not security.accept_totp_step(profile, step):
        record("action_signature_failed", request=request, outcome="failure",
               target_type="consignment", target_id=cid)
        if security.register_failure(profile):
            record("account_locked", request=request, outcome="success", target_type="user",
                   target_id=request.user.pk,
                   detail={"minutes": dj_settings.COLDPROOF_LOCKOUT_MINUTES,
                           "reason": "wrong delivery signature codes"})
            from django.contrib.auth import logout
            logout(request)
            resp = HttpResponse(status=204)
            resp["HX-Redirect"] = "/accounts/login/"
            return resp
        return _custody_after(request, ("error", "That code did not match. Use the current code from "
                                                 "your authenticator app. Nothing was signed."))
    security.clear_failures(profile)
    try:
        out = backend.post(f"/v1/consignments/{cid}/confirm", {
            "facility_id": facility, "key": request.POST.get("key", "")[:256],
            "received_by": request.user.get_username()})
        request.session.pop("cp_custody_proof", None)
        result = None
        if not out.get("receiver_key_configured"):
            result = ("warning", f"Confirmed with a key this instance derived for {facility}, because no "
                                 f"COLDPROOF_RECEIVER_KEY_{facility.upper().replace('-', '_')} is set. That "
                                 "demonstrates the mechanism; it does not prove the facility was present.")
        return _custody_after(request, result, "consignment_confirmed", facility=facility)
    except SERVICE_ERRORS as exc:
        return _custody_after(request, ("error", error_text(exc)))


@area("dispatch", permission="manage_consignments")
@require_POST
def custody_open(request):
    """Open an existing consignment (one of this city's) by its id."""
    cid = request.POST.get("consignment_id", "").strip()
    if not FAC_ID.match(cid or "x!"):
        return _custody_after(request, ("error", "Choose a consignment."))
    if backend.try_get(f"/v1/consignments/{cid}", default=None) is None:
        return _custody_after(request, ("error", f"No consignment {cid} in this city."))
    request.session["cp_consignment"] = cid
    request.session.pop("cp_custody_proof", None)
    return _custody_after(request, None)


@area("dispatch", permission="manage_consignments")
@require_POST
def custody_vehicle(request):
    """Say which tracker is carrying the open consignment."""
    cid = request.session.get("cp_consignment")
    vehicle = request.POST.get("vehicle_id", "").strip()
    if not cid or (vehicle and not FAC_ID.match(vehicle)):
        return _custody_after(request, ("error", "Tracker ids use letters, digits, dot, dash and underscore."))
    try:
        backend.post(f"/v1/consignments/{cid}/vehicle", {"vehicle_id": vehicle})
        return _custody_after(request, ("success", f"Tracker {vehicle or '(none)'} assigned."),
                              "consignment_vehicle_assigned", vehicle=vehicle or "(none)")
    except SERVICE_ERRORS as exc:
        return _custody_after(request, ("error", error_text(exc)))


@area("dispatch")
@require_POST
def custody_verify(request):
    cid = request.session.get("cp_consignment")
    if not cid:
        raise Http404
    try:
        proof = backend.get(f"/v1/consignments/{cid}/verify")
        request.session["cp_custody_proof"] = proof
        return _custody_after(request, None, "consignment_verified",
                              seal_valid=bool(proof.get("seal_valid")))
    except SERVICE_ERRORS as exc:
        return _custody_after(request, ("error", error_text(exc)))


@area("dispatch")
@require_POST
def custody_clear(request):
    request.session.pop("cp_consignment", None)
    request.session.pop("cp_custody_proof", None)
    return render(request, "portal/dispatch/_custody.html", _custody_context(request))


@area("dispatch", audit_view=False)
@require_GET
def certificate(request, fmt: str):
    cid = request.session.get("cp_consignment")
    if not cid or fmt not in ("json", "pdf"):
        raise Http404
    if fmt == "json":
        chain = backend.try_get(f"/v1/consignments/{cid}", default={}) or {}
        cert = chain.get("certificate")
        if not cert:
            raise Http404
        body, ctype = json.dumps(cert, indent=2, sort_keys=True), "application/json"
    else:
        body = backend.get_bytes(f"/v1/consignments/{cid}/certificate.pdf")
        if not body:
            raise Http404
        ctype = "application/pdf"
    record("export", request=request, target_type="certificate", target_id=cid, detail={"format": fmt})
    resp = HttpResponse(body, content_type=ctype)
    resp["Content-Disposition"] = f'attachment; filename="{cid}-certificate.{fmt}"'
    return resp
