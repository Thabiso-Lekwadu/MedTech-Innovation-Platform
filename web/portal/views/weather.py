"""Weather & Ambient, ported from the retired Streamlit console.

Defaults to the deployment's reference place. A date selector shows the SAWS
warnings issued for that day; a consignment selector shows the warnings for
each place its tracker has passed while en route.
"""
from __future__ import annotations

import re

from django.core.cache import cache
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from .. import backend, scope
from ..charts import line_chart
from ..decorators import area
from .common import SERVICE_ERRORS, error_text
from .dispatch import FAC_ID, _facility_list, _key

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _date_param(request) -> str | None:
    value = (request.GET.get("date") or "").strip()
    return value if DATE_RE.match(value) else None


@area("weather")
@require_GET
def weather(request):
    facs = _facility_list()
    ref = (scope.reference().get("reference") or {})
    default = ref.get("facility_id") or (facs[0]["facility_id"] if facs else "")
    listed = facs[:40]
    if default and not any(f["facility_id"] == default for f in listed):
        hit = next((f for f in facs if f["facility_id"] == default), None)
        if hit:
            listed = [hit] + listed
    consignments = (backend.try_get("/v1/consignments", default={}) or {}).get("consignments") or []
    ctx = {"facilities": listed, "selected": default, "reference": ref,
           "today": timezone.localtime().date().isoformat(),
           "consignments": [c for c in consignments if c.get("sealed")][:50]}
    trip = cache.get(_key(request, "trip"))
    if trip:
        leg = trip.get("leg") or {}
        prof = backend.try_get("/v1/weather/route", default=None, origin_id=leg.get("origin_id"),
                               destination_id=leg.get("destination_id"), samples=5)
        if prof:
            pts = prof.get("points") or []
            ctx["route_points"] = pts
            ctx["route_chart"] = line_chart(
                [{"name": "Ambient", "points": [(i, p.get("temp_c")) for i, p in enumerate(pts)], "style": "s2"}],
                x_kind="number", y_unit="°C", x_label="point along the route (0 = origin)", height=220)
    ctx["has_trip"] = bool(trip)
    return render(request, "portal/weather/page.html", ctx)


@area("weather", audit_view=False)
@require_GET
def facility_weather(request):
    fid = request.GET.get("facility_id", "")
    day = _date_param(request)
    if not FAC_ID.match(fid or "x!"):
        return render(request, "portal/weather/_facility.html", {"error": "Choose a facility."})
    params = {"facility_id": fid}
    if day:
        params["date"] = day
    ctx = {"warnings": backend.try_get("/v1/weather/warnings", default=None, **params), "day": day}
    if not day or day == timezone.localtime().date().isoformat():
        try:
            ctx["wx"] = backend.get(f"/v1/weather/facility/{fid}")
        except SERVICE_ERRORS as exc:
            ctx["error"] = error_text(exc)
    return render(request, "portal/weather/_facility.html", ctx)


@area("weather", audit_view=False)
@require_GET
def en_route_weather(request):
    cid = request.GET.get("consignment_id", "")
    day = _date_param(request)
    if not cid:
        return render(request, "portal/weather/_en_route.html", {"none": True})
    if not FAC_ID.match(cid):
        return render(request, "portal/weather/_en_route.html", {"error": "Choose a consignment."})
    try:
        data = backend.get(f"/v1/consignments/{cid}/en-route", **({"date": day} if day else {}))
    except SERVICE_ERRORS as exc:
        return render(request, "portal/weather/_en_route.html", {"error": error_text(exc)})
    return render(request, "portal/weather/_en_route.html", {"r": data, "day": day})
