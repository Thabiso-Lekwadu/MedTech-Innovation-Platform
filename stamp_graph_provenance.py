"""One-off: stamp provenance onto a graph bundle built before the cache existed.

WHY THIS EXISTS
---------------
`build_road_graph` now reuses `data/08_graph/road_graph_bundle.pkl` instead of
spending ~40 minutes rebuilding it on every `kedro run`. Reuse is gated on a
provenance key recorded inside the bundle, and a bundle produced by an older
`coldproof-build --graph` does not carry one — so the first `kedro run` would
rebuild it once, for nothing.

This script writes that key onto an existing bundle, but only after checking
what the bundle itself records against what `parameters.yml` now asks for. It
refuses rather than guessing.

    uv run python stamp_graph_provenance.py

Run it ONLY after `coldproof-build --graph` has fully exited. Then delete this
file — every build from here on stamps its own provenance.

WHAT IS PROVEN vs ASSUMED
-------------------------
Proven from the bundle's own metadata:
  * `extract_path`      — that it was built from this extract
  * `snap_tolerance_m`  — that the junction clustering matches

Assumed from `parameters.yml`:
  * `thermal_weight`, `mech_weight`, `roughness_exponent` — the three cost
    weights baked into `spoilage_cost_edge`. `build_graph` never recorded them,
    so they cannot be verified after the fact. They are printed below: if you
    changed any of them AFTER the graph was built, do not run this — rebuild.
"""
from __future__ import annotations

import json
import pickle
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    import yaml

    from coldproof_sa.lib.road_network import (
        graph_cache_key,
        graph_cache_key_is_reusable,
    )

    params = yaml.safe_load((ROOT / "conf" / "base" / "parameters.yml")
                            .read_text(encoding="utf-8"))
    road, graph = params["roads"], params["graph"]
    bundle_path = ROOT / graph["bundle_path"]
    extract_path = ROOT / road["extract_path"]

    if not bundle_path.exists():
        print(f"No bundle at {bundle_path}. Build one first:\n"
              f"  uv run coldproof-build --roads --graph")
        return 1

    size_mb = bundle_path.stat().st_size / 1e6
    print(f"bundle : {bundle_path}  ({size_mb:.1f} MB)")

    # Deliberately NOT gated on file size. The empty placeholder is ~340 bytes
    # and a national bundle is >100 MB, so a size test looks tempting — but a
    # legitimately small graph (a dev-scale extract) would then be rejected, and
    # after stamping re-pickles the file the size changes anyway. The node count
    # below answers the same question without guessing.
    print("loading the bundle (a national one is a few hundred MB) ...")
    with bundle_path.open("rb") as fh:
        bundle = pickle.load(fh)

    if not isinstance(bundle, dict) or "G_main" not in bundle:
        print("\nREFUSING: this file is not a graph bundle dict.")
        return 1

    meta = bundle.get("meta") or {}
    nodes_main = meta.get("nodes_main")
    edges_main = meta.get("edges_main")
    print(f"graph  : {nodes_main} nodes / {edges_main} edges, "
          f"{meta.get('total_length_km')} km")

    if not nodes_main:
        print("\nREFUSING: the bundle reports 0 nodes — this is the empty "
              "degraded placeholder, not a graph.\n"
              "  Build a real one:  uv run coldproof-build --roads --graph")
        return 1

    # --- the two things the bundle can actually prove -----------------------
    recorded_extract = meta.get("extract_path")
    if recorded_extract and Path(recorded_extract).resolve() != extract_path.resolve():
        print(f"\nREFUSING: built from a different extract.\n"
              f"  bundle records : {recorded_extract}\n"
              f"  parameters.yml : {extract_path}")
        return 1

    recorded_snap = meta.get("snap_tolerance_m")
    wanted_snap = float(road["snap_tolerance_m"])
    if recorded_snap is not None and float(recorded_snap) != wanted_snap:
        print(f"\nREFUSING: snap tolerance differs, so the junction clustering "
              f"does not match.\n"
              f"  bundle records : {recorded_snap} m\n"
              f"  parameters.yml : {wanted_snap} m\n"
              f"  Rebuild:  uv run coldproof-build --roads --graph")
        return 1

    expected = graph_cache_key(
        extract_path=extract_path,
        snap_tolerance_m=wanted_snap,
        thermal_weight=float(graph["thermal_weight"]),
        mech_weight=float(graph["mech_weight"]),
        roughness_exponent=float(graph["roughness_exponent"]),
    )

    if not graph_cache_key_is_reusable(expected):
        print(f"\nREFUSING: no signature sidecar beside the extract "
              f"({extract_path}.build.json), so what the graph covers cannot be "
              f"proven.\n  Rebuild:  uv run coldproof-build --roads --graph")
        return 1

    existing = meta.get("cache_key")
    if existing == expected:
        print("\nAlready stamped and matching — nothing to do.")
        _write_sidecar(bundle_path, expected, nodes_main, edges_main)
        return 0
    if existing:
        print(f"\nREFUSING: this bundle already carries a DIFFERENT provenance "
              f"key, so it was built from other inputs.\n"
              f"  Rebuild:  uv run coldproof-build --roads --graph")
        return 1

    sig = expected["extract_signature"]
    print("\nassumed from parameters.yml (unverifiable after the fact):")
    print(f"  thermal_weight     : {graph['thermal_weight']}")
    print(f"  mech_weight        : {graph['mech_weight']}")
    print(f"  roughness_exponent : {graph['roughness_exponent']}")
    print("\nverified against the bundle's own metadata:")
    print(f"  extract            : {recorded_extract or '(not recorded)'}")
    print(f"  snap_tolerance_m   : {recorded_snap}")
    print(f"  extract bbox       : {sig.get('bbox')}")
    print(f"  road classes       : {len(sig.get('fclasses') or [])}")

    meta["cache_key"] = expected
    meta["available"] = True
    bundle["meta"] = meta

    tmp = bundle_path.with_suffix(bundle_path.suffix + ".stamping")
    with tmp.open("wb") as fh:
        pickle.dump(bundle, fh, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(bundle_path)          # atomic: never a half-written graph
    _write_sidecar(bundle_path, expected, nodes_main, edges_main)

    print(f"\nStamped {bundle_path.name}. `uv run kedro run` will now reuse it "
          f"instead of spending ~40 minutes rebuilding.\n"
          f"You can delete this script.")
    return 0


def _write_sidecar(bundle_path: Path, key: dict, nodes_main, edges_main) -> None:
    sidecar = bundle_path.with_suffix(bundle_path.suffix + ".cache.json")
    sidecar.write_text(json.dumps({"cache_key": key, "nodes_main": nodes_main,
                                   "edges_main": edges_main}, indent=2),
                       encoding="utf-8")
    print(f"wrote  : {sidecar.name}")


if __name__ == "__main__":
    sys.exit(main())
