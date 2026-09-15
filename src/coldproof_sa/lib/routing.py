"""Facility-to-facility routing with cumulative thermal exposure along the way.

Generic in both endpoints. The EcoTransit router optimised toward a fixed set of
seven named Northern Cape towns; this one takes any two facilities from the
national registry, or any two coordinates.

Two departures from the original that matter:

**1. The route is scored for potency, not for "spoilage cost".**
`evaluate_route` walks the chosen path, models the cargo temperature along it, and
folds it into a `potency.ExposureState`. The answer is a disposition — usable /
review / discard — with the MKT and the fraction of the product's VVM heat budget
consumed, not an abstract index. And the exposure accumulated on this leg is
*added to whatever the consignment already carried*, so a vial's history survives
the handover between depot, road and clinic fridge.

**2. Route choice is deliberately not the headline.**
The original project's own validation found spoilage-weighted routing beat
time-optimal routing by 0.4% against a 5% target, across 20 long-haul pairs. That
is a real finding, not a bug: on South Africa's national network the
spoilage-optimal road and the fastest road are usually the same road. So this
module still offers both weightings and reports the difference honestly — but the
decision it is built to support is **when to dispatch**, not which road to take.
`compare_departure_windows` is the function that earns its keep.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Sequence

import networkx as nx

from .potency import EPI_PRODUCTS, ExposureState, ProductProfile
from .road_network import GraphBundle, haversine_km

logger = logging.getLogger("coldproof_sa.lib.routing")

# Straight-line detour factor applied to fallback estimates. Road distance in
# South Africa typically runs 1.2-1.4x great-circle over long hauls.
STRAIGHT_LINE_DETOUR_FACTOR = 1.30
FALLBACK_SPEED_KMH = 70.0

# Thermal behaviour of an active refrigerated vehicle carrying 2-8 degC stock.
# The cargo box holds setpoint while the unit copes, and drifts upward once
# ambient outpaces it. Same shape as the EcoTransit reefer derate, retuned from
# a -18 degC frozen setpoint to a +5 degC chilled one.
VAN_SETPOINT_C = 5.0
VAN_DERATE_ONSET_C = 30.0          # ambient above which the unit starts losing ground
VAN_DERATE_SLOPE = 0.12            # degC of cargo rise per degC of ambient above onset
VAN_IDLE_ONSET_C = 18.0            # stopped, no airflow: drifts much sooner
VAN_IDLE_SLOPE = 0.45
VAN_K_DRIVE_PER_HOUR = 0.20
VAN_K_IDLE_PER_HOUR = 0.75

# A passive cooler box (no active cooling) carried for the last mile.
COOLER_BOX_LATENT_HOURS = 6.0


@dataclass
class RouteLeg:
    """One resolved route between two points."""
    origin_id: str
    destination_id: str
    origin_name: str
    destination_name: str
    distance_km: float
    drive_hours: float
    path_nodes: list
    method: str                    # "road" | "estimated"
    weighting: str                 # "spoilage" | "time"
    estimated: bool
    surface_profile: dict
    note: str = ""

    def as_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if k != "path_nodes"}
        d["hop_count"] = len(self.path_nodes)
        return d


# ---------------------------------------------------------------------------
# Path finding
# ---------------------------------------------------------------------------
def route_between(
    bundle: GraphBundle | None,
    origin,
    destination,
    snapped: dict | None = None,
    weighting: str = "spoilage",
) -> RouteLeg:
    """Shortest path between two facilities.

    `weighting` is "spoilage" (thermal + roughness cost) or "time".

    Falls back to a **flagged straight-line estimate** when the graph is absent,
    either endpoint is unmapped, or no path exists between components. It never
    raises and never silently pretends an estimate is a road route: `estimated`
    and `method` carry that, and the dashboard surfaces it.
    """
    weight_key = "spoilage_cost_edge" if weighting == "spoilage" else "travel_time_hr"

    def fallback(note: str) -> RouteLeg:
        straight = haversine_km(origin.lon, origin.lat, destination.lon, destination.lat)
        dist = straight * STRAIGHT_LINE_DETOUR_FACTOR
        return RouteLeg(
            origin_id=origin.facility_id, destination_id=destination.facility_id,
            origin_name=origin.name, destination_name=destination.name,
            distance_km=round(dist, 2), drive_hours=round(dist / FALLBACK_SPEED_KMH, 3),
            path_nodes=[], method="estimated", weighting=weighting, estimated=True,
            surface_profile={}, note=note,
        )

    if bundle is None or bundle.G_main.number_of_nodes() == 0:
        return fallback("No national road graph loaded — straight-line estimate "
                        "(x1.30 detour factor). Build it with "
                        "`uv run coldproof-build --roads --graph`.")

    snapped = snapped or {}
    o_snap = snapped.get(origin.facility_id)
    d_snap = snapped.get(destination.facility_id)
    if not o_snap or not d_snap:
        return fallback("One or both facilities are not snapped to the road graph — "
                        "straight-line estimate.")
    if not o_snap.get("reachable") or not d_snap.get("reachable"):
        return fallback("A facility is more than 25 km from any mapped road "
                        "(likely an OSM coverage gap) — straight-line estimate.")

    try:
        path = nx.shortest_path(bundle.G_main, o_snap["node"], d_snap["node"], weight=weight_key)
    except (nx.NetworkXNoPath, nx.NodeNotFound) as exc:
        return fallback(f"No road path found between these facilities ({exc.__class__.__name__}) "
                        "— they are probably on disconnected components of the national "
                        "graph. Straight-line estimate.")

    dist_km = 0.0
    hours = 0.0
    surface: dict[str, float] = {}
    for u, v in zip(path[:-1], path[1:]):
        d = bundle.G_main[u][v]
        km = float(d.get("length_km", 0.0))
        dist_km += km
        hours += float(d.get("travel_time_hr", 0.0))
        surface[str(d.get("fclass", "unknown"))] = surface.get(str(d.get("fclass", "unknown")), 0.0) + km

    # Add the unmapped hops from each facility to its snapped node.
    approach_km = o_snap["distance_km"] + d_snap["distance_km"]
    dist_km += approach_km
    hours += approach_km / 40.0  # slow local approach

    return RouteLeg(
        origin_id=origin.facility_id, destination_id=destination.facility_id,
        origin_name=origin.name, destination_name=destination.name,
        distance_km=round(dist_km, 2), drive_hours=round(hours, 3),
        path_nodes=path, method="road", weighting=weighting, estimated=False,
        surface_profile={k: round(v, 2) for k, v in
                         sorted(surface.items(), key=lambda kv: -kv[1])},
        note=f"{approach_km:.1f} km of unmapped local approach included."
             if approach_km > 0.5 else "",
    )


def compare_weightings(bundle, origin, destination, snapped=None) -> dict:
    """Score the spoilage-optimal path against the time-optimal path.

    Reports the difference rather than assuming one. The original project's
    validation measured 0.4% on long-haul South African pairs; this function is
    how that claim stays honest instead of becoming folklore.
    """
    spoil = route_between(bundle, origin, destination, snapped, "spoilage")
    time_ = route_between(bundle, origin, destination, snapped, "time")
    same = spoil.path_nodes == time_.path_nodes
    delta_h = time_.drive_hours - spoil.drive_hours
    return {
        "spoilage_optimal": spoil.as_dict(),
        "time_optimal": time_.as_dict(),
        "same_path": same,
        "extra_minutes_for_spoilage_route": round(-delta_h * 60.0, 1),
        "verdict": (
            "Identical path — on this pair the safest road is also the fastest."
            if same else
            f"Different paths. The spoilage-weighted route costs "
            f"{abs(delta_h) * 60:.0f} extra minutes."
        ),
    }


# ---------------------------------------------------------------------------
# Thermal evaluation along a route
# ---------------------------------------------------------------------------
def _van_equilibrium(ambient_c: float, moving: bool) -> float:
    if moving:
        return VAN_SETPOINT_C + max(0.0, ambient_c - VAN_DERATE_ONSET_C) * VAN_DERATE_SLOPE
    return VAN_SETPOINT_C + max(0.0, ambient_c - VAN_IDLE_ONSET_C) * VAN_IDLE_SLOPE


def evaluate_route(
    leg: RouteLeg,
    product: ProductProfile,
    ambient_c: float,
    idle_hours: float = 0.0,
    start_temp_c: float | None = None,
    prior_exposure: ExposureState | None = None,
    dt_hours: float = 0.05,
    active_cooling: bool = True,
    trace_points: int = 0,
) -> dict:
    """Model cargo temperature along the leg and return a potency disposition.

    `prior_exposure` is the consignment's accumulated history. Pass it and the
    leg's damage is *added* to it — which is the whole point: the depot leg is not
    forgotten when the van arrives.

    `active_cooling=False` models a passive cooler box for the last mile, which
    holds on latent heat and then climbs.
    """
    state = prior_exposure or ExposureState(product=product)
    temp = VAN_SETPOINT_C if start_temp_c is None else start_temp_c
    peak = temp
    trough = temp

    latent_left = COOLER_BOX_LATENT_HOURS if not active_cooling else 0.0

    drive_hours = max(0.0, leg.drive_hours)
    # A sampled cargo-temperature profile along the leg, for the map and the
    # chart. Sampled from the same integration the disposition comes from —
    # never recomputed separately, so the picture and the verdict cannot
    # disagree.
    trace: list[dict] = []
    trace_every = None
    if trace_points > 0:
        total_steps = max(1, int((drive_hours + max(0.0, idle_hours)) / dt_hours))
        trace_every = max(1, total_steps // max(1, trace_points))
        trace.append({"hours": 0.0, "temp_c": round(temp, 3),
                      "fraction_of_drive": 0.0, "moving": True})

    elapsed = 0.0
    step_index = 0
    for phase_hours, moving in ((drive_hours, True), (max(0.0, idle_hours), False)):
        eq = _van_equilibrium(ambient_c, moving) if active_cooling else ambient_c
        k = (VAN_K_DRIVE_PER_HOUR if moving else VAN_K_IDLE_PER_HOUR) if active_cooling else 0.55
        steps = int(phase_hours / dt_hours)
        for _ in range(steps):
            if latent_left > 0.0:
                latent_left -= dt_hours
            else:
                temp = eq + (temp - eq) * math.exp(-k * dt_hours)
            peak = max(peak, temp)
            trough = min(trough, temp)
            state.observe(temp, dt_hours)
            elapsed += dt_hours
            step_index += 1
            if trace_every and step_index % trace_every == 0:
                trace.append({
                    "hours": round(elapsed, 4),
                    "temp_c": round(temp, 3),
                    # Where the van is along the ROAD. During the stop it has
                    # arrived, so the fraction stays at 1.0 and the marker waits
                    # there rather than sliding off the end of the route.
                    "fraction_of_drive": round(min(elapsed / drive_hours, 1.0), 5)
                    if drive_hours > 0 else 1.0,
                    "moving": moving,
                })
    if trace_every and (not trace or trace[-1]["hours"] < elapsed):
        trace.append({"hours": round(elapsed, 4), "temp_c": round(temp, 3),
                      "fraction_of_drive": 1.0, "moving": False})

    verdict = state.verdict()
    return {
        "trace": trace,
        "leg": leg.as_dict(),
        "ambient_c": ambient_c,
        "idle_hours": idle_hours,
        "active_cooling": active_cooling,
        "arrival_temp_c": round(temp, 2),
        "peak_temp_c": round(peak, 2),
        "min_temp_c": round(trough, 2),
        "exposure": state.as_dict(),
        "disposition": verdict["status"],
        "reason": verdict["reason"],
        "detail": verdict["detail"],
        "in_spec_on_arrival": product.target_min_c <= temp <= product.target_max_c,
    }


# ---------------------------------------------------------------------------
# The decision that actually matters: when to dispatch
# ---------------------------------------------------------------------------
def compare_departure_windows(
    leg: RouteLeg,
    product: ProductProfile,
    ambient_by_hour: Callable[[datetime], float],
    start: datetime | None = None,
    windows: int = 8,
    window_hours: float = 3.0,
    idle_hours: float = 0.5,
) -> list[dict]:
    """Score candidate departure slots and rank them.

    This is the transport contribution that survives scrutiny. Route choice gains
    0.4%; departure timing routinely changes the peak cargo temperature by several
    degrees, because a van leaving at 05:00 and one leaving at 13:00 drive through
    completely different thermal days.

    `ambient_by_hour(dt) -> degC` is supplied by the caller so this stays testable
    — pass a forecast lookup in production, a closure in tests.
    """
    start = start or datetime.now(timezone.utc)
    results = []
    for i in range(windows):
        depart = start + timedelta(hours=i * window_hours)
        # Sample ambient across the drive rather than at departure only.
        samples = max(2, int(leg.drive_hours) + 1)
        temps = [ambient_by_hour(depart + timedelta(hours=h * leg.drive_hours / (samples - 1)))
                 for h in range(samples)]
        mean_ambient = sum(temps) / len(temps)
        peak_ambient = max(temps)

        ev = evaluate_route(leg, product, ambient_c=mean_ambient, idle_hours=idle_hours,
                            prior_exposure=ExposureState(product=product))
        results.append({
            "departure_iso": depart.isoformat(),
            "departure_local_hour": depart.hour,
            "mean_ambient_c": round(mean_ambient, 1),
            "peak_ambient_c": round(peak_ambient, 1),
            "arrival_temp_c": ev["arrival_temp_c"],
            "peak_cargo_temp_c": ev["peak_temp_c"],
            "vvm_budget_used_pct": round(
                (ev["exposure"]["vvm_budget_used_fraction"] or 0.0) * 100, 3),
            "disposition": ev["disposition"],
            "in_spec_on_arrival": ev["in_spec_on_arrival"],
        })

    results.sort(key=lambda r: (r["vvm_budget_used_pct"], r["peak_cargo_temp_c"]))
    for rank, r in enumerate(results, start=1):
        r["rank"] = rank
    best, worst = results[0], results[-1]
    for r in results:
        r["recommended"] = r is best
    logger.info("[ROUTING] Best departure %s (peak cargo %.1f degC) vs worst %s (%.1f degC) "
                "— a %.1f degC difference from timing alone.",
                best["departure_iso"], best["peak_cargo_temp_c"],
                worst["departure_iso"], worst["peak_cargo_temp_c"],
                worst["peak_cargo_temp_c"] - best["peak_cargo_temp_c"])
    return results


def nearest_reachable_facilities(
    bundle, registry, origin, snapped: dict | None = None,
    kind: str | None = None, limit: int = 5,
) -> list[dict]:
    """Rank candidate drop points by actual road time from an origin.

    Shortlists on great-circle distance (cheap) then routes the shortlist
    (expensive), so a national registry does not mean a national Dijkstra sweep.
    """
    shortlist = registry.nearest(origin.lon, origin.lat, kind=kind, limit=limit * 4)
    out = []
    for facility, straight_km in shortlist:
        if facility.facility_id == origin.facility_id:
            continue
        leg = route_between(bundle, origin, facility, snapped, "spoilage")
        out.append({
            "facility": facility.as_dict(),
            "straight_line_km": round(straight_km, 1),
            "road_km": leg.distance_km,
            "drive_hours": leg.drive_hours,
            "estimated": leg.estimated,
        })
    out.sort(key=lambda r: r["drive_hours"])
    return out[:limit]
