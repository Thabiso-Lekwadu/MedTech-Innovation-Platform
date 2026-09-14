"""road_network: national OSM extract -> routable graph -> facility snap."""
from __future__ import annotations

from kedro.pipeline import Pipeline, node, pipeline

from .nodes import (
    build_road_graph,
    fetch_boundary,
    fetch_road_extract,
    publish_graph_metrics,
    snap_facilities_to_graph,
)


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(fetch_boundary, ["params:boundary"], "raw_boundary",
             name="road_network_fetch_boundary"),
        node(fetch_road_extract, ["params:roads", "params:runtime"], "raw_roads",
             name="road_network_fetch_extract"),
        node(build_road_graph,
             ["raw_roads", "params:roads", "params:graph", "params:runtime"],
             "road_graph_bundle", name="road_network_build_graph"),
        node(publish_graph_metrics, ["road_graph_bundle"], "graph_metrics",
             name="road_network_graph_metrics"),
        node(snap_facilities_to_graph,
             ["road_graph_bundle", "facility_registry", "params:roads"],
             "facility_snap", name="road_network_snap_facilities"),
    ])
