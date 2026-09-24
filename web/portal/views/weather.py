"""Weather & Ambient, ported from the retired Streamlit console."""
from __future__ import annotations

from django.core.cache import cache
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .. import backend
from ..charts import line_chart
from ..decorators import area
from .common import SERVICE_ERRORS, error_text
from .dispatch import FAC_ID, _facility_list, _key


@area("weather")
@require_GET
def weather(request):
    facs = _facility_list()
    ctx = {"facilities": facs[:40], "selected": facs[0]["facility_id"] if facs else ""}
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
    if not FAC_ID.match(fid or "x!"):
        return render(request, "portal/weather/_facility.html", {"error": "Choose a facility."})
    ctx = {"warnings": backend.try_get("/v1/weather/warnings", default=None, facility_id=fid)}
    try:
        ctx["wx"] = backend.get(f"/v1/weather/facility/{fid}")
    except SERVICE_ERRORS as exc:
        ctx["error"] = error_text(exc)
    return render(request, "portal/weather/_facility.html", ctx)
