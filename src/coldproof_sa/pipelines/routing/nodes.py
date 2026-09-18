"""Routing nodes — depot to drop point, and the decision that actually pays.

Scope note, stated here because it governs what these nodes compute: the
predecessor's own validation found spoilage-weighted *route* selection beat
time-optimal routing by 0.4% against a 5% target, across 20 long-haul South
African pairs. That is a finding, not a bug — on this road network the safest
road is usually the fastest road.

So `evaluate_legs` still reports the comparison honestly, and
`rank_departure_windows` carries the weight: departure timing moves peak cargo
temperature by degrees where road choice moves it by fractions.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timezone

import networkx as nx

from coldproof_sa.lib.facilities import Facility
from coldproof_sa.lib.potency import EPI_PRODUCTS
from coldproof_sa.lib.routing import (
    compare_departure_windows,
    compare_weightings,
    evaluate_route,
    route_between,
)

logger = logging.getLogger("coldproof_sa")


def _facility_map(registry_rows: list[dict]) -> dict[str, Facility]:
    fields = Facility.__dataclass_fields__
    return {row["facility_id"]: Facility(**{k: v for k, v in row.items() if k in fields})
            for row in registry_rows}


def _rebuild_bundle(bundle: dict):
    """Reconstitute a GraphBundle, or None when there is no usable graph."""
    graph = bundle.get("G_main")
    if graph is None or graph.number_of_nodes() == 0:
        return None
    from coldproof_sa.lib.road_network import GraphBundle

    return GraphBundle(G_main=graph, cluster_coord=bundle.get("cluster_coord", {}),
                       main_nodes=bundle.get("main_nodes", set()),
                       meta=bundle.get("meta", {}))


def _snapped_map(snap: dict) -> dict:
    """Turn JSON-safe snap records back into graph-node tuples."""
    out = {}
    for facility_id, record in (snap.get("snapped") or {}).items():
        out[facility_id] = {**record, "node": tuple(record["node"])}
    return out


def resolve_od_pairs(registry_rows: list[dict], routing_params: dict) -> list[dict]:
    """Resolve configured origin/destination ids against the registry.

    An unresolvable id is dropped WITH a logged reason. Substituting a nearby
    facility would produce a plausible-looking route to the wrong place, which
    is worse than producing none.
    """
    facilities = _facility_map(registry_rows)
    pairs = []
    for spec in routing_params.get("od_pairs", []):
        origin_id, dest_id = spec.get("origin"), spec.get("destination")
        missing = [i for i in (origin_id, dest_id) if i not in facilities]
        if missing:
            logger.warning("[ROUTING] Skipping %s -> %s: unknown facility id(s) %s.",
                           origin_id, dest_id, ", ".join(missing))
            continue
        pairs.append({
            "origin_id": origin_id, "destination_id": dest_id,
            "origin_name": facilities[origin_id].name,
            "destination_name": facilities[dest_id].name,
        })
    logger.info("[ROUTING] %d of %d configured OD pairs resolved.",
                len(pairs), len(routing_params.get("od_pairs", [])))
    return pairs


def evaluate_legs(od_pairs: list[dict], bundle: dict, snap: dict,
                  registry_rows: list[dict], routing_params: dict,
                  products_params: dict) -> dict:
    """Route each pair and score the leg for potency, not just for time."""
    facilities = _facility_map(registry_rows)
    graph_bundle = _rebuild_bundle(bundle)
    snapped = _snapped_map(snap)
    product_key = products_params.get("default", "hexavalent_dtp_hepb_hib_ipv")
    product = EPI_PRODUCTS[product_key]
    # "thermal" by default, the same potency-priced cost the service routes on.
    # This node defaulted to "spoilage", the roughness cost inherited from the
    # fish cold chain, so the pipeline's route_evaluations were chosen on road
    # surface while the API and the dashboard chose on heat dose, and the two
    # could disagree about the same pair.
    weighting = routing_params.get("weighting", "thermal")
    configured_ambient = routing_params.get("ambient_c")
    active_cooling = bool(routing_params.get("active_cooling", True))

    evaluations = []
    for pair in od_pairs:
        origin = facilities[pair["origin_id"]]
        destination = facilities[pair["destination_id"]]

        ambient = configured_ambient
        if ambient is None:
            ambient = _mean_live_ambient(origin, destination)
        leg = route_between(graph_bundle, origin, destination, snapped, weighting,
                            product=product, ambient=float(ambient),
                            active_cooling=active_cooling)

        evaluation = evaluate_route(
            leg, product, ambient_c=float(ambient),
            idle_hours=float(routing_params.get("idle_hours", 0.5)),
            active_cooling=active_cooling,
        )
        if graph_bundle is not None:
            evaluation["weighting_comparison"] = compare_weightings(
                graph_bundle, origin, destination, snapped)
        evaluations.append(evaluation)

    estimated = sum(1 for e in evaluations if e["leg"]["estimated"])
    if estimated:
        logger.warning("[ROUTING] %d of %d legs are FLAGGED straight-line estimates, "
                       "not road routes.", estimated, len(evaluations))
    return {"generated_at": datetime.now(timezone.utc).isoformat(),
            "product": product_key, "weighting": weighting,
            "ambient_source": "configured" if configured_ambient is not None else "live",
            "estimated_legs": estimated, "evaluations": evaluations}


def _mean_live_ambient(origin: Facility, destination: Facility) -> float:
    try:
        from coldproof_sa.lib.weather_engine import get_current_weather

        a = get_current_weather(origin.lat, origin.lon)["temp_c"]
        b = get_current_weather(destination.lat, destination.lon)["temp_c"]
        return (float(a) + float(b)) / 2.0
    except Exception as exc:
        logger.warning("[ROUTING] Live ambient lookup failed (%s) — using 25.0 degC.", exc)
        return 25.0


def rank_departure_windows(od_pairs: list[dict], bundle: dict, snap: dict,
                           registry_rows: list[dict], routing_params: dict,
                           products_params: dict) -> dict:
    """Rank departure slots per leg.

    Ambient is a synthetic diurnal curve so a run is reproducible without a
    forecast feed. The shape of the call is identical to a real forecast lookup,
    so swapping one in is a one-function change — and the parameters that define
    the curve live in `conf`, not here.
    """
    facilities = _facility_map(registry_rows)
    graph_bundle = _rebuild_bundle(bundle)
    snapped = _snapped_map(snap)
    product_key = products_params.get("default", "hexavalent_dtp_hepb_hib_ipv")
    product = EPI_PRODUCTS[product_key]

    window_params = routing_params.get("departure_windows", {})
    mean_c = float(window_params.get("diurnal_mean_c", 22.0))
    amplitude_c = float(window_params.get("diurnal_amplitude_c", 11.0))
    peak_hour = float(window_params.get("diurnal_peak_hour", 15.0))

    def ambient(moment: datetime) -> float:
        hour = moment.hour + moment.minute / 60.0
        return mean_c + amplitude_c * math.cos((hour - peak_hour) / 24.0 * 2 * math.pi)

    # A fixed anchor keeps the ranking reproducible; a live run passes `now`.
    start = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)

    per_leg = []
    for pair in od_pairs:
        origin = facilities[pair["origin_id"]]
        destination = facilities[pair["destination_id"]]
        leg = route_between(graph_bundle, origin, destination, snapped,
                            routing_params.get("weighting", "thermal"),
                            product=product, ambient=float(mean_c),
                            active_cooling=bool(routing_params.get("active_cooling", True)))
        windows = compare_departure_windows(
            leg, product, ambient, start=start,
            windows=int(window_params.get("count", 8)),
            window_hours=float(window_params.get("window_hours", 3.0)),
            idle_hours=float(routing_params.get("idle_hours", 0.5)),
        )
        peaks = [w["peak_cargo_temp_c"] for w in windows]
        per_leg.append({
            "origin_id": pair["origin_id"], "destination_id": pair["destination_id"],
            "origin_name": pair["origin_name"], "destination_name": pair["destination_name"],
            "estimated_leg": leg.estimated,
            "recommended": next((w for w in windows if w["recommended"]), None),
            "peak_temp_spread_c": round(max(peaks) - min(peaks), 3),
            "windows": windows,
        })

    if per_leg:
        best = max(per_leg, key=lambda r: r["peak_temp_spread_c"])
        logger.info("[ROUTING] Departure timing changes peak cargo temperature by up "
                    "to %.2f degC (%s -> %s). Route choice, by contrast, gains 0.4%%.",
                    best["peak_temp_spread_c"], best["origin_name"],
                    best["destination_name"])
    return {"generated_at": datetime.now(timezone.utc).isoformat(),
            "product": product_key, "anchor": start.isoformat(), "legs": per_leg}
