"""National road graph nodes.

The stage that used to clip everything to the Northern Cape. Three things it
must never do, each of which the predecessor could:

  1. **Silently reuse a province-scoped extract under a national request.**
     `lib.road_network.extract_national_roads` records the bbox and class filter
     it built with and refuses a cache whose signature differs.
  2. **Ship a synthetic or empty graph as if it were real.** `graph_metrics`
     always carries `available`, and `roads.require_graph` turns a missing graph
     into a hard failure for any environment whose output someone acts on.
  3. **Drop a facility without saying so.** A facility too far from any mapped
     road is flagged, not deleted — rural OSM coverage is sparsest exactly where
     the target clinics are.
"""
from __future__ import annotations

import json
import logging
import pickle
from pathlib import Path

import networkx as nx

from coldproof_sa.lib.facilities import Facility

logger = logging.getLogger("coldproof_sa")

# An empty/degraded bundle pickles to a few hundred bytes; a real national
# bundle is >100 MB. Any file above this line is a real graph, so the
# "am I about to destroy something?" check costs one stat() — no unpickling of
# several hundred MB, and no RAM spike, just to make a safety decision.
EMPTY_BUNDLE_MAX_BYTES = 64 * 1024


def _cache_key_sidecar(bundle_path: Path) -> Path:
    """Where the node records what the bundle was built from.

    Kedro's PickleDataset writes only the pickle, so `GraphBundle.save`'s
    `.meta.json` does not exist for a bundle the pipeline wrote. This tiny file
    makes a cache decision cost one small read instead of unpickling several
    hundred MB only to find the key does not match.
    """
    return bundle_path.with_suffix(bundle_path.suffix + ".cache.json")


def _read_recorded_cache_key(bundle_path: Path) -> dict | None:
    """The key beside the bundle: the node's sidecar, or the CLI's meta.json."""
    for candidate in (_cache_key_sidecar(bundle_path),
                      bundle_path.with_suffix(".meta.json")):
        try:
            if candidate.exists():
                payload = json.loads(candidate.read_text(encoding="utf-8"))
                key = payload.get("cache_key")
                if key:
                    return key
        except Exception:
            continue
    return None


def _load_cached_bundle(bundle_path: Path, expected: dict) -> dict | None:
    """Return the bundle on disk iff it provably matches `expected`.

    Checked twice on purpose: the cheap sidecar first, then the key inside the
    unpickled bundle. The sidecar can be right while the pickle beside it has
    been replaced by hand, and reusing a graph that does not match its own
    provenance record is the failure this whole mechanism exists to prevent.
    """
    if not bundle_path.exists():
        return None
    if _read_recorded_cache_key(bundle_path) != expected:
        return None

    try:
        with bundle_path.open("rb") as fh:
            bundle = pickle.load(fh)
    except Exception as exc:
        logger.warning("[ROAD NETWORK] Could not read the cached bundle at %s "
                       "(%s); rebuilding.", bundle_path, exc)
        return None

    if not isinstance(bundle, dict) or "G_main" not in bundle:
        return None
    meta = bundle.get("meta") or {}
    if meta.get("cache_key") != expected:
        logger.warning("[ROAD NETWORK] %s has a provenance sidecar that matches but "
                       "an internal cache_key that does not. The pickle was "
                       "replaced independently of its sidecar; rebuilding.",
                       bundle_path)
        return None
    if not meta.get("available"):
        return None
    return bundle


def _existing_graph_bundle(bundle_path: str | None) -> dict:
    """Describe an already-built bundle on disk, without loading it.

    Returns {"present": bool, "path": Path|None, "nodes": int|None,
             "edges": int|None}. Counts come from the `.meta.json` sidecar that
    `GraphBundle.save` writes, when it is there; they are cosmetic (for the
    error message) and never gate the decision.
    """
    if not bundle_path:
        return {"present": False, "path": None, "nodes": None, "edges": None}

    path = Path(bundle_path)
    absent = {"present": False, "path": path, "nodes": None, "edges": None}
    try:
        if not path.exists():
            return absent
        # Size is a heuristic: the empty placeholder is ~340 bytes, a national
        # bundle >100 MB, and deciding by stat() avoids unpickling hundreds of
        # MB just to answer "am I about to destroy something?". But a
        # legitimately small graph (a dev-scale extract) would slip under it, so
        # a provenance record counts as evidence too — nothing writes one of
        # those unless a real graph was built.
        big_enough = path.stat().st_size > EMPTY_BUNDLE_MAX_BYTES
        if not big_enough and _read_recorded_cache_key(path) is None:
            return absent
    except OSError:
        return absent

    nodes = edges = None
    sidecar = path.with_suffix(".meta.json")
    try:
        if sidecar.exists():
            meta = json.loads(sidecar.read_text(encoding="utf-8"))
            nodes = meta.get("nodes_main", meta.get("nodes_total"))
            edges = meta.get("edges_main", meta.get("edges_total"))
    except Exception:
        pass
    return {"present": True, "path": path, "nodes": nodes, "edges": edges}


def fetch_boundary(boundary_params: dict) -> dict:
    """Make the authoritative national boundary available, if allowed.

    With it, containment is exact. Without it the built-in simplified outline
    is used together with a coastline-only tolerance band — which is what stops
    Durban's beachfront hospitals being dropped as "outside South Africa".
    """
    target = Path(boundary_params["path"])
    if target.exists():
        logger.info("[ROAD NETWORK] Authoritative boundary present at %s.", target)
        return {"path": str(target), "available": True, "source": "existing_file"}

    if not boundary_params.get("download", False):
        logger.info("[ROAD NETWORK] No boundary file and boundary.download=false. "
                    "Using the built-in simplified outline with its coastal "
                    "tolerance band (Lesotho and Eswatini remain excluded).")
        return {"path": str(target), "available": False,
                "source": "builtin_simplified"}

    from coldproof_sa.lib.data_sources import download_boundary

    local = download_boundary(target, boundary_params.get("nominatim_url"))
    return {"path": str(target), "available": local is not None,
            "source": "nominatim" if local else "builtin_simplified"}


def fetch_road_extract(road_params: dict, runtime_params: dict) -> dict:
    """Produce the filtered national road extract, or say why there is none."""
    target = Path(road_params["extract_path"])
    strict = bool(runtime_params.get("strict", False)) or bool(
        road_params.get("require_graph", False))

    try:
        from coldproof_sa.lib.road_network import extract_national_roads

        result = extract_national_roads(
            target_path=target,
            bbox=list(road_params["bbox"]),
            download_url=road_params["download_url"],
            fclasses=frozenset(road_params["road_classes"]),
            allow_download=bool(road_params.get("download", False)),
        )
        return {"available": True, **result}
    except ImportError as exc:
        message = (f"geopandas/pyogrio are required to build the road extract "
                   f"({exc}). Install the 'geo' extra: uv sync --extra geo")
    except FileNotFoundError as exc:
        message = str(exc)
    except Exception as exc:
        message = f"{exc.__class__.__name__}: {exc}"

    if strict:
        raise RuntimeError(
            f"No national road extract and strict mode is on. {message}")
    logger.warning("[ROAD NETWORK] No road extract: %s", message)
    logger.warning("[ROAD NETWORK] Continuing WITHOUT a road graph. Every route "
                   "will be returned as a clearly flagged straight-line estimate, "
                   "never as a road route.")
    return {"available": False, "path": str(target), "reason": message}


def build_road_graph(marker: dict, road_params: dict, graph_params: dict,
                     runtime_params: dict) -> dict:
    """Build the routable national graph bundle.

    Returns the bundle as a plain dict so the catalog can pickle it and the
    FastAPI service can load the identical artefact — one graph, no drift.
    """
    strict = bool(runtime_params.get("strict", False)) or bool(
        road_params.get("require_graph", False))

    if not marker.get("available"):
        if strict:
            raise RuntimeError("Road extract unavailable and strict mode is on.")

        # Degrade honestly, but NOT destructively. Kedro saves whatever this node
        # returns, so returning the empty bundle here overwrites
        # road_graph_bundle.pkl. That is how a real 1.6-million-edge bundle
        # became a 340-byte placeholder in one `kedro run` — while the
        # `.meta.json` sidecar next to it went on describing the graph that no
        # longer existed, so nothing in the outputs showed the loss. Rebuilding
        # it costs a shapefile re-read at best and a 1.16 GB download at worst.
        #
        # Publishing available=false is the right behaviour on a machine that
        # never had a graph. Deleting one that took an hour to build is not, and
        # the two cases are distinguishable: look on disk first.
        existing = _existing_graph_bundle(graph_params.get("bundle_path"))
        overwrite_allowed = bool(graph_params.get("overwrite_existing_graph", False))
        if existing["present"] and not overwrite_allowed:
            size = existing["nodes"], existing["edges"]
            built = (f" ({size[0]} nodes / {size[1]} edges)"
                     if size[0] is not None else "")
            raise RuntimeError(
                f"Refusing to replace the existing road graph at "
                f"{existing['path']}{built} with an empty bundle.\n"
                f"  This run has no usable road extract: "
                f"{marker.get('reason', 'unknown')}\n"
                f"  Fix:      uv run coldproof-build --roads --graph\n"
                f"  Override: set graph.overwrite_existing_graph: true in "
                f"conf/base/parameters.yml to accept losing the built graph.\n"
                f"  (roads.require_graph: true turns this into a failure even "
                f"when no graph exists yet.)"
            )

        if existing["present"] and overwrite_allowed:
            logger.warning("[ROAD NETWORK] Overwriting the existing graph bundle at "
                           "%s with an empty one because "
                           "graph.overwrite_existing_graph is true.",
                           existing["path"])

        logger.warning("[ROAD NETWORK] Publishing an EMPTY graph bundle. This is a "
                       "degraded state, recorded as available=false — it is never "
                       "presented as a real network.")
        return {"G_main": nx.Graph(), "cluster_coord": {}, "main_nodes": set(),
                "meta": {"available": False, "reason": marker.get("reason", "no extract"),
                         "nodes_main": 0, "edges_main": 0}}

    from coldproof_sa.lib.road_network import (
        build_graph,
        graph_cache_key,
        graph_cache_key_is_reusable,
    )

    build_args = dict(
        extract_path=marker["path"],
        snap_tolerance_m=float(road_params["snap_tolerance_m"]),
        thermal_weight=float(graph_params["thermal_weight"]),
        mech_weight=float(graph_params["mech_weight"]),
        roughness_exponent=float(graph_params["roughness_exponent"]),
    )
    expected_key = graph_cache_key(**build_args)
    bundle_path = Path(graph_params["bundle_path"])

    # Reuse before rebuild. Building the national graph is ~40 minutes and the
    # pipeline did it on every run, which made `kedro run` unusable for
    # iteration once a real extract existed. Reuse is gated on the full
    # provenance key (extract signature + snap tolerance + cost weights +
    # boundary fingerprint), so anything that would change the graph forces a
    # rebuild — a stale national graph is worse than a slow one.
    if (bool(graph_params.get("reuse_existing_bundle", True))
            and graph_cache_key_is_reusable(expected_key)):
        cached = _load_cached_bundle(bundle_path, expected_key)
        if cached is not None:
            meta = cached.get("meta") or {}
            logger.info("[ROAD NETWORK] Reusing the graph bundle at %s "
                        "(%s nodes / %s edges) — provenance matches, so it was "
                        "built from this exact extract and these exact weights. "
                        "Delete the file or change a parameter to force a "
                        "rebuild.", bundle_path,
                        meta.get("nodes_main"), meta.get("edges_main"))
            return cached
        logger.info("[ROAD NETWORK] No reusable bundle at %s; building "
                    "(expect tens of minutes at national scale).", bundle_path)

    bundle = build_graph(**build_args)
    meta = {**bundle.meta, "available": True}

    # Record the provenance beside the bundle. Kedro writes the pickle itself,
    # so without this the next run has no cheap way to know what it holds.
    try:
        bundle_path.parent.mkdir(parents=True, exist_ok=True)
        _cache_key_sidecar(bundle_path).write_text(
            json.dumps({"cache_key": meta.get("cache_key"),
                        "nodes_main": meta.get("nodes_main"),
                        "edges_main": meta.get("edges_main")}, indent=2),
            encoding="utf-8")
    except OSError as exc:
        # Losing the sidecar costs a rebuild next run; it is never a reason to
        # throw away a graph that just took 40 minutes.
        logger.warning("[ROAD NETWORK] Could not write the provenance sidecar "
                       "(%s). The graph is fine; the next run will rebuild it.", exc)

    return {"G_main": bundle.G_main, "cluster_coord": bundle.cluster_coord,
            "main_nodes": bundle.main_nodes, "meta": meta}


def publish_graph_metrics(bundle: dict) -> dict:
    """Structural metrics, always including `available`."""
    meta = dict(bundle.get("meta", {}))
    graph = bundle.get("G_main")
    meta.setdefault("available", False)
    meta["nodes_main"] = graph.number_of_nodes() if graph is not None else 0
    meta["edges_main"] = graph.number_of_edges() if graph is not None else 0
    if not meta["available"]:
        meta.setdefault("note", "No road graph. Routing degrades to flagged "
                                "straight-line estimates.")
    logger.info("[ROAD NETWORK] Metrics: available=%s, %d nodes / %d edges.",
                meta["available"], meta["nodes_main"], meta["edges_main"])
    return meta


def snap_facilities_to_graph(bundle: dict, registry_rows: list[dict],
                             road_params: dict) -> dict:
    """Map each facility onto its nearest graph node.

    JSON-safe by construction: graph node keys are `(int, int)` grid cells, which
    cannot be JSON object keys, so `node` is emitted as a list. Forgetting this
    is how the stage fails at save time rather than at compute time.
    """
    graph = bundle.get("G_main")
    if graph is None or graph.number_of_nodes() == 0:
        logger.info("[ROAD NETWORK] No graph to snap %d facilities onto — skipping.",
                    len(registry_rows))
        return {"available": False, "snapped": {},
                "reason": "no road graph", "unreachable": []}

    from coldproof_sa.lib.road_network import GraphBundle, snap_facilities

    facilities = [Facility(**{k: v for k, v in row.items()
                             if k in Facility.__dataclass_fields__})
                  for row in registry_rows]
    graph_bundle = GraphBundle(G_main=graph, cluster_coord=bundle["cluster_coord"],
                               main_nodes=bundle.get("main_nodes", set()),
                               meta=bundle.get("meta", {}))
    snapped = snap_facilities(graph_bundle, facilities)

    max_km = float(road_params.get("facility_snap_max_km", 25.0))
    payload = {}
    unreachable = []
    for facility_id, record in snapped.items():
        reachable = float(record["distance_km"]) <= max_km
        payload[facility_id] = {
            "node": list(record["node"]),
            "distance_km": record["distance_km"],
            "reachable": reachable,
        }
        if not reachable:
            unreachable.append(facility_id)

    logger.info("[ROAD NETWORK] Snapped %d facilities; %d are further than %.0f km "
                "from any mapped road (flagged, not dropped).",
                len(payload), len(unreachable), max_km)
    return {"available": True, "snapped": payload, "unreachable": unreachable,
            "max_km": max_km}
