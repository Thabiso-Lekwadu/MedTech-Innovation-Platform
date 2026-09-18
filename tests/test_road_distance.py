"""Road distances that can be true.

Three defects lived together here and produced one visible symptom: a national
leg reported 446 km while the line drawn for it measured 612 km, and the
straight line between the two facilities is 482 km. A road cannot be shorter
than the straight line between its own endpoints, so the 446 km was not a
rounding wobble, it was impossible.

  * The graph builder measured an edge from the LAST vertex inside one cluster
    cell to the FIRST vertex inside the next, which charges a 150 m cell
    crossing at the width of the gap between two adjacent map vertices. On a
    densely-drawn road that is a few metres, so the road covered inside each
    cell was discarded. The loss is one-sided and worst on winding roads, which
    is exactly where a rural clinic sits, so the router was preferring those
    roads for a reason that was not real.

  * Each cell's coordinate was the first map vertex that happened to reach it,
    chosen by whichever way got there first, so it could sit most of a cell
    diagonal off the road. A line drawn through those points wanders, and a
    wandering line measures longer than the road under it. That is the 612 km.

  * Nothing checked the result against the one bound that needs no reference
    data at all.

These tests pin all three.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

import networkx as nx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.potency import EPI_PRODUCTS                      # noqa: E402
from coldproof_sa.lib.road_network import (                            # noqa: E402
    GRAPH_BUILDER_VERSION,
    SNAP_TOLERANCE_M,
    cell_centre,
)
from coldproof_sa.lib.routing import haversine_km, route_between       # noqa: E402


# ---------------------------------------------------------------------------
# Building the graph
# ---------------------------------------------------------------------------
class _Row:
    """One row of the extract, shaped like the namedtuple `itertuples` yields."""

    def __init__(self, coords, fclass="trunk", maxspeed=100.0):
        self.geometry = types.SimpleNamespace(
            geom_type="LineString", coords=coords, is_empty=False)
        self.fclass = fclass
        self.maxspeed = maxspeed


class _Frame:
    def __init__(self, rows):
        self._rows = rows

    def itertuples(self):
        return iter(self._rows)


def _build(rows, monkeypatch, snap_m=SNAP_TOLERANCE_M):
    """Run the real builder over a synthetic extract.

    geopandas is imported inside `build_graph` and is an optional extra, so a
    stub stands in for it. Everything under test — the cell grid, the running
    distance, the node coordinates — is the real code.
    """
    fake_gpd = types.ModuleType("geopandas")
    fake_gpd.read_parquet = lambda path: _Frame(rows)
    fake_gpd.read_file = lambda path, engine=None: _Frame(rows)
    monkeypatch.setitem(sys.modules, "geopandas", fake_gpd)

    from coldproof_sa.lib import road_network
    monkeypatch.setattr(road_network, "point_in_south_africa",
                        lambda lon, lat: True)
    monkeypatch.setattr(road_network, "graph_cache_key",
                        lambda *a, **k: {"extract_signature": "test"})
    return road_network.build_graph("extract.parquet", snap_tolerance_m=snap_m)


def _dense_line(lon0, lat0, lon1, lat1, points):
    """A straight road drawn with many vertices, the way OSM draws a road that
    follows terrain. The vertex spacing is what the old builder charged for."""
    return [(lon0 + (lon1 - lon0) * i / (points - 1),
             lat0 + (lat1 - lat0) * i / (points - 1))
            for i in range(points)]


def test_edge_length_survives_a_densely_drawn_road(monkeypatch):
    """The sum of the edges must equal the road, not the gaps between cells.

    This is the whole defect in one assertion. The road below is 20 km drawn
    with a vertex every 40 m, well inside the 150 m grid, so the old builder
    recorded roughly a quarter of it.
    """
    lon0, lat0 = 25.0, -29.0
    lon1, lat1 = 25.0, -28.82                       # due north, about 20 km
    true_km = haversine_km(lon0, lat0, lon1, lat1)
    bundle = _build([_Row(_dense_line(lon0, lat0, lon1, lat1, 501))], monkeypatch)

    total = sum(d["length_km"] for _, _, d in bundle.G_main.edges(data=True))
    assert total == pytest.approx(true_km, rel=0.02), (
        "the graph measures %.2f km of a %.2f km road" % (total, true_km))


def test_vertex_density_does_not_change_the_measured_length(monkeypatch):
    """Two drawings of the same road must measure the same.

    The old builder's answer depended on how finely the way had been traced,
    which is a property of the mapping and not of the road. That is what made
    the error worst on winding rural roads and invisible on motorways.
    """
    ends = (25.0, -29.0, 25.0, -28.82)
    sparse = _build([_Row(_dense_line(*ends, 9))], monkeypatch)
    dense = _build([_Row(_dense_line(*ends, 801))], monkeypatch)

    def total(bundle):
        return sum(d["length_km"] for _, _, d in bundle.G_main.edges(data=True))

    assert total(dense) == pytest.approx(total(sparse), rel=0.03)


def test_nodes_sit_on_the_cell_centre_not_on_whoever_arrived_first(monkeypatch):
    """A node's coordinate must be a property of the cell, not of the order the
    extract happened to be in."""
    grid = SNAP_TOLERANCE_M / 111_320.0
    # Two ways crossing the same cells, the second offset within each cell.
    a = _dense_line(25.0, -29.0, 25.0, -28.95, 200)
    b = [(lon + grid * 0.4, lat + grid * 0.4) for lon, lat in a]
    first = _build([_Row(a), _Row(b)], monkeypatch)
    reversed_order = _build([_Row(b), _Row(a)], monkeypatch)

    assert first.cluster_coord == reversed_order.cluster_coord
    for key, point in first.cluster_coord.items():
        assert point == cell_centre(key, SNAP_TOLERANCE_M)


def test_the_bundle_says_which_builder_made_it(monkeypatch):
    """A bundle pickled before the fix has to be recognisable, because it
    returns different numbers and cannot simply be trusted."""
    bundle = _build([_Row(_dense_line(25.0, -29.0, 25.0, -28.9, 60))], monkeypatch)
    assert bundle.meta["builder_version"] == GRAPH_BUILDER_VERSION
    assert GRAPH_BUILDER_VERSION >= 2


# ---------------------------------------------------------------------------
# Recovering a cell's centre from its id
# ---------------------------------------------------------------------------
def test_cell_centre_is_recoverable_from_the_node_id():
    """The fix for the drawn line has to work on a graph built months ago, so
    the centre has to come out of the id rather than out of the bundle."""
    grid = SNAP_TOLERANCE_M / 111_320.0
    lon, lat = 28.0473, -26.2041
    key = (int(round(lon / grid)), int(round(lat / grid)))
    centre = cell_centre(key, SNAP_TOLERANCE_M)
    assert centre is not None
    # Inside half a cell of the point that produced the key, in both axes.
    assert abs(centre[0] - lon) <= grid / 2 + 1e-9
    assert abs(centre[1] - lat) <= grid / 2 + 1e-9


def test_cell_centre_declines_an_id_that_is_not_a_cell():
    """So a caller can fall back instead of inventing a coordinate."""
    assert cell_centre("junction-17") is None
    assert cell_centre(("a", "b")) is None
    assert cell_centre((1, 2, 3)) is None


def test_a_route_drawn_through_centres_does_not_outrun_the_road():
    """The drawn line has to be shorter than the road, because a polyline
    through points on the path cuts corners. The old representatives made it
    LONGER, which is how a 446 km leg came with a 612 km picture."""
    grid = SNAP_TOLERANCE_M / 111_320.0
    keys = [(int(1000 + i), int(-1000)) for i in range(400)]
    centres = [cell_centre(k, SNAP_TOLERANCE_M) for k in keys]
    drawn = sum(haversine_km(a[0], a[1], b[0], b[1])
                for a, b in zip(centres[:-1], centres[1:]))

    # The same cells, but each represented by an arbitrary point inside it,
    # which is what a bundle built before the fix holds.
    import random
    rng = random.Random(7)
    scattered = [(c[0] + rng.uniform(-grid / 2, grid / 2),
                  c[1] + rng.uniform(-grid / 2, grid / 2)) for c in centres]
    wandering = sum(haversine_km(a[0], a[1], b[0], b[1])
                    for a, b in zip(scattered[:-1], scattered[1:]))

    # A few per cent here, because the offsets are drawn inside the cell. On
    # the national leg that surfaced this, the drawn line came out 37% longer
    # than the road figure, because the representatives are set by whichever
    # way reached each cell and are not politely close to the one being drawn.
    assert wandering > drawn * 1.05, (
        "arbitrary per-cell points should measurably inflate the drawn line")


# ---------------------------------------------------------------------------
# The invariant
# ---------------------------------------------------------------------------
class _Bundle:
    def __init__(self, graph, meta=None):
        self.G_main = graph
        self.meta = meta or {"snap_tolerance_m": SNAP_TOLERANCE_M}


class _Facility:
    def __init__(self, facility_id, name, lon, lat):
        self.facility_id, self.name = facility_id, name
        self.lon, self.lat = lon, lat


def _leg_between(edge_km: float):
    """Route between two facilities 482 km apart over a graph that claims the
    road between them is `edge_km` long."""
    origin = _Facility("DEP-GP-01", "Auckland Park depot", 27.99, -26.18)
    dest = _Facility("CLIN-KZN-01", "Manguzi", 32.75, -26.98)
    graph = nx.Graph()
    graph.add_node("o", lon=origin.lon, lat=origin.lat)
    graph.add_node("d", lon=dest.lon, lat=dest.lat)
    graph.add_edge("o", "d", length_km=edge_km, travel_time_hr=edge_km / 90.0,
                   travel_time=edge_km / 90.0, roughness=1.0, fclass="trunk",
                   spoilage_cost_edge=edge_km / 90.0, weight=edge_km / 90.0)
    snapped = {origin.facility_id: {"node": "o", "distance_km": 0.0,
                                    "reachable": True},
               dest.facility_id: {"node": "d", "distance_km": 0.0,
                                  "reachable": True}}
    return route_between(_Bundle(graph), origin, dest, snapped=snapped,
                         product=EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"],
                         ambient=24.0)


def test_a_leg_shorter_than_its_own_straight_line_is_flagged():
    """The one check on a road distance that needs no reference data."""
    leg = _leg_between(446.0)
    assert leg.distance_is_impossible is True
    assert leg.straight_line_km > leg.distance_km
    assert "cannot be right" in leg.note
    assert "--roads --graph" in leg.note, "the note has to say how to fix it"


def test_a_plausible_leg_is_not_flagged():
    """A real road is longer than the straight line, and nothing is said."""
    leg = _leg_between(612.0)
    assert leg.distance_is_impossible is False
    assert leg.straight_line_km < leg.distance_km
    assert "cannot be right" not in leg.note


def test_the_straight_line_is_reported_either_way():
    """The reader needs the number the check was made against, not just the
    verdict, or the warning is something to be taken on trust."""
    for km in (446.0, 612.0):
        leg = _leg_between(km)
        assert leg.straight_line_km == pytest.approx(482, abs=12)
        assert "straight_line_km" in leg.as_dict()
        assert "distance_is_impossible" in leg.as_dict()
