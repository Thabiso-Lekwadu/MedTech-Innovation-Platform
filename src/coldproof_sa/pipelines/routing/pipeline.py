"""routing: OD pairs -> leg evaluation -> departure-window ranking."""
from __future__ import annotations

from kedro.pipeline import Pipeline, node, pipeline

from .nodes import evaluate_legs, rank_departure_windows, resolve_od_pairs


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(resolve_od_pairs, ["facility_registry", "params:routing"],
             "routing_od_pairs", name="routing_resolve_od_pairs"),
        node(evaluate_legs,
             ["routing_od_pairs", "road_graph_bundle", "facility_snap",
              "facility_registry", "params:routing", "params:products"],
             "route_evaluations", name="routing_evaluate_legs"),
        node(rank_departure_windows,
             ["routing_od_pairs", "road_graph_bundle", "facility_snap",
              "facility_registry", "params:routing", "params:products"],
             "departure_windows", name="routing_departure_windows"),
    ])
