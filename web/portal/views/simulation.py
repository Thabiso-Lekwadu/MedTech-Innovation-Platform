"""Interruption Simulator, ported from the retired Streamlit console."""
from __future__ import annotations

from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from audit.service import record

from .. import backend
from ..charts import bar_chart
from ..decorators import area
from .common import SERVICE_ERRORS, error_text

TRIALS = [500, 1500, 3000, 8000]
ACTION_STYLE = {
    "evacuate_stock_now": ("error", "bad", "Evacuate stock now"),
    "stage_backup_cooling": ("warning", "warn", "Stage backup cooling"),
    "prepare_contingency": ("warning", "warn", "Prepare contingency"),
    "monitor": ("success", "ok", "Monitor"),
    "no_action": ("success", "ok", "No action"),
    "no_stock": ("info", "muted", "No stock inside"),
}


def _causes() -> list[dict]:
    payload = backend.try_get("/v1/storage/causes", default={}) or {}
    if payload.get("causes"):
        return payload["causes"]
    return [{"key": k, "label": k.replace("_", " ").title(), "guidance": ""}
            for k in ("load_reduction", "municipal_planned", "distribution_fault", "equipment_failure")]


def _float(value, lo, hi, default):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return min(max(v, lo), hi)


@area("simulation")
@require_GET
def simulation(request):
    causes = _causes()
    return render(request, "portal/simulation/page.html", {
        "causes": causes, "cause": causes[0] if causes else {}, "trials": TRIALS,
        "v": {"hours": 2.0, "source": causes[0]["key"] if causes else "", "ambient": 0.0,
              "doors": 0.5, "trials": 1500, "apply_warnings": False}})


@area("simulation")
@require_GET
def cause_note(request):
    key = request.GET.get("source", "")
    cause = next((c for c in _causes() if c["key"] == key), {})
    return render(request, "portal/simulation/_cause.html", {"cause": cause})


@area("simulation")
@require_POST
def simulation_run(request):
    causes = _causes()
    keys = [c["key"] for c in causes]
    source = request.POST.get("source", "")
    hours = _float(request.POST.get("hours"), 0.25, 48.0, 2.0)
    ambient = _float(request.POST.get("ambient"), 0.0, 50.0, 0.0)
    doors = _float(request.POST.get("doors"), 0.0, 20.0, 0.5)
    try:
        trials = int(request.POST.get("trials", "1500"))
    except ValueError:
        trials = 1500
    if trials not in TRIALS:
        trials = 1500
    apply_warnings = request.POST.get("apply_warnings") == "on"
    raw_seed = (request.POST.get("seed") or "").strip()
    seed = None
    if raw_seed:
        if not raw_seed.isdigit() or int(raw_seed) >= 2 ** 63:
            return render(request, "portal/simulation/_results.html",
                          {"error": "A seed is a whole number shown under an earlier run's "
                                    "results. Leave it empty for new random numbers."},
                          status=400)
        seed = int(raw_seed)
    ctx: dict = {"v": {"hours": hours, "source": source, "ambient": ambient, "doors": doors,
                       "trials": trials, "apply_warnings": apply_warnings, "seed": raw_seed}}
    if source not in keys:
        ctx["error"] = "Choose a cause from the list."
        return render(request, "portal/simulation/_results.html", ctx, status=400)
    try:
        sim = backend.post("/v1/storage/simulate", {
            "expected_hours": hours, "source": source, "ambient_c": ambient or None,
            "trials": trials, "door_openings_lambda": doors, "apply_warnings": apply_warnings,
            "seed": seed})
    except SERVICE_ERRORS as exc:
        ctx["error"] = error_text(exc)
        return render(request, "portal/simulation/_results.html", ctx)
    record("simulation_run", request=request, detail={
        "hours": hours, "cause": source, "trials": trials, "ambient": ambient,
        "seed": (sim.get("window") or {}).get("seed"),
        "seed_source": (sim.get("window") or {}).get("seed_source")})
    window = dict(sim.get("window") or {})
    used = window.get("cause") or {}
    results = sim.get("results") or []
    if window.get("duration_hours_p95") is None and results:
        first = results[0].get("window") or {}
        for f in ("duration_hours_p50", "duration_hours_p95", "duration_hours_mean"):
            window.setdefault(f, first.get(f))
            if window.get(f) is None:
                window[f] = first.get(f)
        used = used or first.get("cause") or {}
    triage = []
    for row in sim.get("triage") or []:
        callout, tag, label = ACTION_STYLE.get(row.get("recommended_action"),
                                               ("info", "muted", row.get("recommended_action")))
        triage.append({**row, "callout": callout, "tag": tag, "label": label})
    warn_info = sim.get("warnings") or {}
    touched = [r for r in results if (r.get("warnings") or {}).get("thermal_warnings")
               or (r.get("warnings") or {}).get("road_warnings")]
    calib = [r.get("calibration") or {} for r in results]
    ctx.update({
        "sim": sim, "window": window, "used": used, "triage": triage, "results": results,
        "warn_info": warn_info, "touched": touched,
        "basis": triage[0].get("window_basis") if triage else None,
        "guessed": sum(1 for c in calib if not c.get("field_calibrated")),
        "bounded": sum(1 for c in calib if c.get("conservative_bound_applied")),
        "margin_chart": bar_chart([r["asset_id"] for r in results],
                                  [r.get("safe_margin_minutes") or 0 for r in results],
                                  y_unit="min", title="Minutes of margin"),
    })
    return render(request, "portal/simulation/_results.html", ctx)
