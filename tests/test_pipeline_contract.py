"""Contract tests: the pipelines, the catalog and the parameters must agree.

These run the project's NODE FUNCTIONS in dependency order using the real
`conf/base/parameters.yml`, without the Kedro runtime. That is deliberate and
carried over from the predecessor's best test: it proves the connected data
product actually produces its artefacts, in CI, with no Docker and no session.

What it catches that a smoke test does not:

  * a node input no upstream node produces (the usual Kedro breakage),
  * an output with no catalog entry, so the run dies at save time,
  * an output that cannot be serialised by the dataset type the catalog
    declares — the tuple-keys-in-JSON class of bug, which only shows up on
    write and therefore only after the expensive stages have already run,
  * a `params:` reference to a key that does not exist.

Kedro itself is not imported. `conftest.py` installs a minimal faithful stub of
the two APIs the pipeline modules use, so this suite runs in any environment.
"""
from __future__ import annotations

import copy
import json
import math
import re
import types
from pathlib import Path

import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CONF = ROOT / "conf" / "base"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def parameters() -> dict:
    return yaml.safe_load((CONF / "parameters.yml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def catalog() -> dict:
    return yaml.safe_load((CONF / "catalog.yml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def registry():
    from coldproof_sa.pipeline_registry import register_pipelines

    return register_pipelines()


# ---------------------------------------------------------------------------
# Structural contracts
# ---------------------------------------------------------------------------
def test_every_pipeline_registers(registry):
    expected = {"facilities", "road_network", "data_audit", "storage_risk",
                "routing", "reporting", "analysis", "geography", "validation",
                "breakdown_model", "__default__"}
    assert expected <= set(registry)


def test_default_pipeline_contains_every_stage(registry):
    default_nodes = {n.name for n in registry["__default__"].nodes}
    for name in ("facilities", "road_network", "data_audit", "storage_risk",
                 "routing", "reporting", "breakdown_model"):
        stage_nodes = {n.name for n in registry[name].nodes}
        assert stage_nodes <= default_nodes, f"{name} missing from __default__"


def test_node_names_are_unique(registry):
    names = [n.name for n in registry["__default__"].nodes]
    assert len(names) == len(set(names)), "duplicate node names"


def test_every_param_reference_exists(registry, parameters):
    """A `params:foo` pointing at a key that does not exist fails at run time."""
    missing = []
    for node in registry["__default__"].nodes:
        for inp in node.inputs:
            if inp.startswith("params:"):
                key = inp.split(":", 1)[1]
                cursor = parameters
                for part in key.split("."):
                    if not isinstance(cursor, dict) or part not in cursor:
                        missing.append((node.name, inp))
                        break
                    cursor = cursor[part]
    assert not missing, f"params references with no parameter: {missing}"


def test_every_dataset_is_produced_or_catalogued(registry, catalog):
    """No node may consume something nothing produces and the catalog lacks."""
    produced = set()
    for node in registry["__default__"].nodes:
        produced.update(node.outputs)

    unresolved = []
    for node in registry["__default__"].nodes:
        for inp in node.inputs:
            if inp.startswith("params:") or inp == "parameters":
                continue
            if inp not in produced and inp not in catalog:
                unresolved.append((node.name, inp))
    assert not unresolved, f"inputs nothing produces and the catalog lacks: {unresolved}"


def test_every_output_has_a_catalog_entry(registry, catalog):
    """A persisted output with no catalog entry becomes a silent MemoryDataset.

    For this project that is always a mistake: every output here is an artefact
    the API or the dashboard reads back.
    """
    missing = []
    for node in registry["__default__"].nodes:
        for out in node.outputs:
            if out not in catalog:
                missing.append((node.name, out))
    assert not missing, f"outputs with no catalog entry: {missing}"


def test_catalog_has_no_orphans(registry, catalog):
    """Every catalog entry must be used by some node."""
    used = set()
    for node in registry["__default__"].nodes:
        used.update(node.inputs)
        used.update(node.outputs)
    orphans = sorted(set(catalog) - used)
    assert not orphans, f"catalog entries no node touches: {orphans}"


def test_catalog_paths_are_relative_and_layered(catalog):
    layer_pattern = re.compile(r"^data/0[1-9]_[a-z_]+/")
    for name, spec in catalog.items():
        path = spec.get("filepath", "")
        assert not Path(path).is_absolute(), f"{name} has an absolute path"
        assert layer_pattern.match(path), f"{name} is not in a numbered layer: {path}"


def test_no_catalog_path_collisions(catalog):
    seen: dict[str, str] = {}
    for name, spec in catalog.items():
        path = spec["filepath"]
        assert path not in seen, f"{name} and {seen[path]} both write {path}"
        seen[path] = name


def test_graph_bundle_path_matches_the_catalog(parameters, catalog):
    """`graph.bundle_path` duplicates a catalog path; keep the copies equal.

    A node cannot read the catalog, so the graph node needs its own copy of the
    bundle path to know whether it is about to replace a real graph with an
    empty one. A stale second copy of a path is exactly the shape of bug 5, so
    the duplication is allowed only with this assertion holding it in place.
    """
    assert parameters["graph"]["bundle_path"] == catalog["road_graph_bundle"]["filepath"]


# ---------------------------------------------------------------------------
# The degraded graph path must not be destructive
# ---------------------------------------------------------------------------
def _graph_node_params(parameters, tmp_bundle: Path) -> tuple[dict, dict]:
    road_params = dict(parameters["roads"])
    graph_params = dict(parameters["graph"])
    graph_params["bundle_path"] = str(tmp_bundle)
    return road_params, graph_params


def test_degraded_run_publishes_an_empty_bundle_when_no_graph_exists(parameters, tmp_path):
    """A fresh checkout with no graph still degrades quietly — available=false."""
    from coldproof_sa.pipelines.road_network.nodes import build_road_graph

    road_params, graph_params = _graph_node_params(parameters, tmp_path / "absent.pkl")
    bundle = build_road_graph({"available": False, "reason": "no extract"},
                              road_params, graph_params, {})

    assert bundle["meta"]["available"] is False
    assert bundle["G_main"].number_of_edges() == 0


def test_degraded_run_refuses_to_destroy_an_existing_graph(parameters, tmp_path):
    """The regression: `kedro run` replaced a real bundle with a 340-byte stub.

    A real national bundle is >100 MB; the empty one is a few hundred bytes. The
    node decides by size so it never has to unpickle hundreds of MB to find out
    whether it is about to destroy something.
    """
    from coldproof_sa.pipelines.road_network.nodes import (
        EMPTY_BUNDLE_MAX_BYTES,
        build_road_graph,
    )

    existing = tmp_path / "road_graph_bundle.pkl"
    existing.write_bytes(b"\0" * (EMPTY_BUNDLE_MAX_BYTES + 1))
    existing.with_suffix(".meta.json").write_text(
        json.dumps({"nodes_main": 1587253, "edges_main": 1635294}), encoding="utf-8")

    road_params, graph_params = _graph_node_params(parameters, existing)

    with pytest.raises(RuntimeError) as err:
        build_road_graph({"available": False, "reason": "bbox signature differs"},
                         road_params, graph_params, {})

    message = str(err.value)
    assert "Refusing to replace" in message
    # The message has to carry the fix and the reason, or it just moves the
    # confusion somewhere else.
    assert "coldproof-build --roads --graph" in message
    assert "bbox signature differs" in message
    assert "1635294" in message
    # And nothing was written.
    assert existing.stat().st_size == EMPTY_BUNDLE_MAX_BYTES + 1


def test_existing_graph_can_be_discarded_deliberately(parameters, tmp_path):
    """The override exists so the guard is a safety catch, not a dead end."""
    from coldproof_sa.pipelines.road_network.nodes import (
        EMPTY_BUNDLE_MAX_BYTES,
        build_road_graph,
    )

    existing = tmp_path / "road_graph_bundle.pkl"
    existing.write_bytes(b"\0" * (EMPTY_BUNDLE_MAX_BYTES + 1))

    road_params, graph_params = _graph_node_params(parameters, existing)
    graph_params["overwrite_existing_graph"] = True

    bundle = build_road_graph({"available": False, "reason": "no extract"},
                              road_params, graph_params, {})
    assert bundle["meta"]["available"] is False


# ---------------------------------------------------------------------------
# The graph bundle cache
#
# Building the national graph is ~40 minutes and the pipeline used to redo it on
# every run. Reuse is gated on a provenance key; these tests exist because a
# silently stale national graph is far worse than a slow one, so every way the
# key can differ must force a rebuild.
# ---------------------------------------------------------------------------
_SIGNATURE = {
    "bbox": [16.0, -35.1, 33.2, -22.0],
    "fclasses": ["motorway", "trunk"],
    "url": "https://download.geofabrik.de/africa/south-africa-latest-free.shp.zip",
}


@pytest.fixture
def graph_scene(parameters, tmp_path, monkeypatch):
    """An extract with a signature, plus a stubbed builder that records calls."""
    import pickle as _pickle

    from coldproof_sa.lib import road_network as rn
    from coldproof_sa.pipelines.road_network import nodes as rn_nodes

    extract = tmp_path / "south_africa_roads.gpkg"
    extract.write_bytes(b"gpkg")

    def write_signature(signature=_SIGNATURE):
        extract.with_suffix(extract.suffix + ".build.json").write_text(
            json.dumps({"signature": signature}), encoding="utf-8")

    write_signature()
    bundle_path = tmp_path / "road_graph_bundle.pkl"
    builds: list[dict] = []

    class _Built:
        def __init__(self, key):
            import networkx as nx
            self.G_main = nx.Graph()
            self.cluster_coord = {}
            self.main_nodes = set()
            self.meta = {"nodes_main": 1587253, "edges_main": 1635294,
                         "cache_key": key}

    def fake_build_graph(**kwargs):
        builds.append(kwargs)
        return _Built(rn.graph_cache_key(**kwargs))

    monkeypatch.setattr(rn, "build_graph", fake_build_graph)

    def key_for(**overrides):
        args = dict(extract_path=str(extract),
                    snap_tolerance_m=float(parameters["roads"]["snap_tolerance_m"]),
                    thermal_weight=float(parameters["graph"]["thermal_weight"]),
                    mech_weight=float(parameters["graph"]["mech_weight"]),
                    roughness_exponent=float(parameters["graph"]["roughness_exponent"]))
        args.update(overrides)
        return rn.graph_cache_key(**args)

    def place_bundle(key, available=True):
        import networkx as nx
        payload = {"G_main": nx.Graph(), "cluster_coord": {}, "main_nodes": set(),
                   "meta": {"available": available, "nodes_main": 1587253,
                            "edges_main": 1635294, "cache_key": key}}
        with bundle_path.open("wb") as fh:
            _pickle.dump(payload, fh)
        with bundle_path.open("ab") as fh:      # past the bug-18 size threshold
            fh.write(b"\0" * (rn_nodes.EMPTY_BUNDLE_MAX_BYTES + 1))
        rn_nodes._cache_key_sidecar(bundle_path).write_text(
            json.dumps({"cache_key": key}), encoding="utf-8")

    def run(**overrides):
        road_params = dict(parameters["roads"])
        graph_params = dict(parameters["graph"], bundle_path=str(bundle_path))
        # snap tolerance lives under `roads`, the cost weights under `graph`.
        if "snap_tolerance_m" in overrides:
            road_params["snap_tolerance_m"] = overrides.pop("snap_tolerance_m")
        graph_params.update(overrides)
        return rn_nodes.build_road_graph(
            {"available": True, "path": str(extract), "signature": _SIGNATURE},
            road_params, graph_params, {})

    return types.SimpleNamespace(extract=extract, bundle_path=bundle_path,
                                 builds=builds, key_for=key_for,
                                 place_bundle=place_bundle, run=run,
                                 write_signature=write_signature)


def test_matching_bundle_is_reused_not_rebuilt(graph_scene):
    """The whole point: ~40 minutes becomes a read."""
    graph_scene.place_bundle(graph_scene.key_for())
    out = graph_scene.run()
    assert graph_scene.builds == [], "rebuilt a bundle whose provenance matched"
    assert out["meta"]["nodes_main"] == 1587253


@pytest.mark.parametrize("what,signature,overrides", [
    ("bbox", {**_SIGNATURE, "bbox": [16.0, -35.0, 33.0, -22.0]}, {}),
    ("road classes", {**_SIGNATURE, "fclasses": ["motorway"]}, {}),
    ("snap tolerance", None, {"snap_tolerance_m": 200.0}),
    ("thermal weight", None, {"thermal_weight": 0.7}),
    ("mech weight", None, {"mech_weight": 0.9}),
    ("roughness exponent", None, {"roughness_exponent": 1.4}),
    ("reuse disabled", None, {"reuse_existing_bundle": False}),
])
def test_changing_any_graph_input_forces_a_rebuild(graph_scene, what, signature,
                                                   overrides):
    graph_scene.place_bundle(graph_scene.key_for())
    if signature is not None:
        graph_scene.write_signature(signature)
    graph_scene.run(**overrides)
    assert len(graph_scene.builds) == 1, f"reused a stale graph after {what} changed"


def test_pickle_swapped_under_a_matching_sidecar_is_not_reused(graph_scene):
    """The sidecar is cheap but forgeable; the bundle's own key is the backstop."""
    from coldproof_sa.pipelines.road_network import nodes as rn_nodes

    key = graph_scene.key_for()
    graph_scene.place_bundle({"schema": 999, "extract_signature": "something else"})
    rn_nodes._cache_key_sidecar(graph_scene.bundle_path).write_text(
        json.dumps({"cache_key": key}), encoding="utf-8")
    graph_scene.run()
    assert len(graph_scene.builds) == 1


def test_bundle_marked_unavailable_is_not_reused(graph_scene):
    graph_scene.place_bundle(graph_scene.key_for(), available=False)
    graph_scene.run()
    assert len(graph_scene.builds) == 1


def test_missing_extract_signature_can_never_authorise_reuse(graph_scene):
    """No sidecar on the extract means we cannot prove what the graph is."""
    graph_scene.place_bundle(graph_scene.key_for())
    graph_scene.extract.with_suffix(graph_scene.extract.suffix + ".build.json").unlink()
    graph_scene.run()
    assert len(graph_scene.builds) == 1


def test_unreadable_bundle_rebuilds_instead_of_raising(graph_scene):
    from coldproof_sa.pipelines.road_network import nodes as rn_nodes

    key = graph_scene.key_for()
    graph_scene.bundle_path.write_bytes(
        b"\0" * (rn_nodes.EMPTY_BUNDLE_MAX_BYTES + 1))          # not a pickle
    rn_nodes._cache_key_sidecar(graph_scene.bundle_path).write_text(
        json.dumps({"cache_key": key}), encoding="utf-8")
    graph_scene.run()
    assert len(graph_scene.builds) == 1


def test_cold_build_writes_provenance_so_the_next_run_is_fast(graph_scene):
    """End to end: build once, then reuse — the behaviour users actually feel."""
    import pickle as _pickle

    from coldproof_sa.pipelines.road_network import nodes as rn_nodes

    out = graph_scene.run()
    assert len(graph_scene.builds) == 1, "cold run did not build"
    assert rn_nodes._cache_key_sidecar(graph_scene.bundle_path).exists()

    # Kedro's catalog saves whatever the node returned; simulate that.
    with graph_scene.bundle_path.open("wb") as fh:
        _pickle.dump(out, fh)
    with graph_scene.bundle_path.open("ab") as fh:
        fh.write(b"\0" * (rn_nodes.EMPTY_BUNDLE_MAX_BYTES + 1))

    graph_scene.builds.clear()
    again = graph_scene.run()
    assert graph_scene.builds == [], "warm run rebuilt instead of reusing"
    assert again["meta"]["cache_key"] == out["meta"]["cache_key"]


def test_cache_key_excludes_the_boundary_file_path(parameters, tmp_path):
    """The key must not change between a laptop and a container.

    It includes the boundary's fingerprint, because that decides which vertices
    are dropped as outside South Africa — but not its absolute path.
    """
    from coldproof_sa.lib.road_network import graph_cache_key

    extract = tmp_path / "e.gpkg"
    extract.write_bytes(b"x")
    extract.with_suffix(extract.suffix + ".build.json").write_text(
        json.dumps({"signature": _SIGNATURE}), encoding="utf-8")

    key = graph_cache_key(extract_path=str(extract))
    flattened = json.dumps(key)
    assert "boundary" in key and key["boundary"]["vertices"] > 0
    assert str(tmp_path) not in json.dumps(key["boundary"])
    assert "sa_boundary.json" not in flattened


def test_require_graph_still_fails_before_the_overwrite_guard(parameters, tmp_path):
    """strict mode is the stronger statement and must win."""
    from coldproof_sa.pipelines.road_network.nodes import build_road_graph

    road_params, graph_params = _graph_node_params(parameters, tmp_path / "absent.pkl")
    road_params["require_graph"] = True

    with pytest.raises(RuntimeError, match="strict mode"):
        build_road_graph({"available": False, "reason": "no extract"},
                         road_params, graph_params, {})


# ---------------------------------------------------------------------------
# The end-to-end run
# ---------------------------------------------------------------------------
def _run_pipeline(registry, parameters, pipeline_name: str = "__default__") -> dict:
    """Execute node functions in dependency order. Returns the data store."""
    nodes = list(registry[pipeline_name].nodes)
    store: dict[str, object] = {}

    def resolve(name: str):
        if name == "parameters":
            return parameters
        if name.startswith("params:"):
            cursor = parameters
            for part in name.split(":", 1)[1].split("."):
                cursor = cursor[part]
            return cursor
        return store[name]

    remaining = nodes[:]
    guard = 0
    while remaining:
        guard += 1
        assert guard <= len(nodes) + 2, "dependency cycle or unsatisfiable input"
        progressed = False
        for node in remaining[:]:
            if not all(i.startswith("params:") or i == "parameters" or i in store
                       for i in node.inputs):
                continue
            result = node.func(*[resolve(i) for i in node.inputs])
            outputs = node.outputs
            if len(outputs) == 1:
                store[outputs[0]] = result
            else:
                for name, value in zip(outputs, result):
                    store[name] = value
            remaining.remove(node)
            progressed = True
        assert progressed, (
            "no node could run; unsatisfied inputs: "
            f"{ {n.name: [i for i in n.inputs if i not in store and not i.startswith('params:')] for n in remaining} }"
        )
    return store


def _isolated_parameters(parameters: dict, root) -> dict:
    """The real parameters, with every on-disk artefact pointed into `root`.

    The acceptance run is defined as "no network and no graph". Left on the
    real relative paths it was only that on a clean checkout: on a machine
    that has built the national data it either found the 137 MB road extract
    and started a 40-minute graph build inside the test suite, or found the
    built graph and (correctly) refused to overwrite it, failing 14 tests.
    The run must not depend on, or touch, whatever the working copy holds.
    """
    import copy

    isolated = copy.deepcopy(parameters)
    isolated["roads"]["extract_path"] = str(root / "absent_roads.gpkg")
    isolated["graph"]["bundle_path"] = str(root / "absent_bundle.pkl")
    if "digital_twin" in isolated:
        twin = isolated["digital_twin"]
        if "registry_path" in twin:
            twin["registry_path"] = str(root / "asset_twins.json")
        if "telemetry_path" in twin:
            twin["telemetry_path"] = str(root / "telemetry_readings.json")
    if "breakdown_model" in isolated:
        # Never the working copy's store or model registry. And a smaller
        # simulated fleet: this run proves the wiring; the model's quality is
        # tested in tests/test_breakdown_model.py.
        ml = isolated["breakdown_model"]
        ml["store_path"] = str(root / "absent_store.sqlite3")
        ml["registry_path"] = str(root / "breakdown_registry")
        ml["config"] = dict(ml.get("config") or {}, sim_appliances=30, sim_days=400,
                            max_iter=150, min_train_events=12)
    return isolated


@pytest.fixture(scope="module")
def run_store(registry, parameters, tmp_path_factory):
    """One full offline run, shared by the assertions below."""
    root = tmp_path_factory.mktemp("offline_run")
    return _run_pipeline(registry, _isolated_parameters(parameters, root))


def test_full_pipeline_runs_offline(run_store):
    """The acceptance test: every stage completes with no network and no graph."""
    for dataset in ("facility_registry", "facility_coverage_report",
                    "road_graph_bundle", "graph_metrics", "facility_snap",
                    "data_quality_report", "asset_register", "storage_risk_results",
                    "storage_triage", "routing_od_pairs", "route_evaluations",
                    "departure_windows", "validation_report", "system_status",
                    "breakdown_model_input", "breakdown_data_quality",
                    "breakdown_training_result", "breakdown_predictions",
                    "breakdown_drift_report"):
        assert dataset in run_store, f"{dataset} was never produced"


def test_breakdown_pipeline_trains_and_promotes_a_model_offline(run_store):
    result = run_store["breakdown_training_result"]
    assert result["status"] == "promoted", result
    assert result["provenance"] == "simulated"          # no store, so no field data
    assert run_store["breakdown_data_quality"]["provenance"]["simulated_fleet_used"]
    drift = run_store["breakdown_drift_report"]
    assert drift["model_version"] == result["version"]


def test_outputs_match_their_declared_dataset_type(run_store, catalog):
    """Serialise every output the way its catalog entry says it will be stored.

    This is the check that catches non-string dict keys destined for a
    JSONDataset — a failure that otherwise appears only at save time, after the
    expensive stages have run.
    """
    failures = []
    for name, value in run_store.items():
        spec = catalog.get(name)
        if spec is None:
            continue
        kind = spec["type"]
        try:
            if kind.startswith("json."):
                json.dumps(value)
            elif kind.startswith("pandas.CSV"):
                assert isinstance(value, pd.DataFrame), f"{name} is not a DataFrame"
                value.to_csv(index=False)
            elif kind.startswith("text."):
                assert isinstance(value, str), f"{name} is not a str"
            elif kind.startswith("pickle."):
                import pickle

                pickle.dumps(value)
        except Exception as exc:
            failures.append(f"{name} ({kind}): {exc.__class__.__name__}: {exc}")
    assert not failures, "outputs that cannot be saved as declared:\n" + "\n".join(failures)


# ---------------------------------------------------------------------------
# Behavioural contracts on the run's output
# ---------------------------------------------------------------------------
def test_registry_covers_all_nine_provinces(run_store):
    coverage = run_store["facility_coverage_report"]
    assert coverage["provinces_represented"] == 9, coverage["provinces_missing"]


def test_graph_availability_is_declared_never_faked(run_store):
    """`available` must match reality in BOTH directions and never be implied.

    Was `assert metrics["available"] is False` plus `edges_main == 0` — which
    encoded "this machine has no graph yet" rather than the property. It failed
    the moment a real national graph existed: bug 21's pattern, the success case
    failing the suite. The claim worth keeping is that availability is explicit
    and consistent with the numbers beside it.
    """
    metrics = run_store["graph_metrics"]
    snap = run_store["facility_snap"]
    assert isinstance(metrics["available"], bool), "availability must be explicit"

    if metrics["available"]:
        assert metrics["edges_main"] > 0 and metrics["nodes_main"] > 0, (
            "a graph cannot be available with no nodes or edges")
        assert snap["available"] is True
        assert snap["snapped"], "a usable graph must snap facilities onto it"
    else:
        assert metrics["edges_main"] == 0 and metrics["nodes_main"] == 0
        assert metrics.get("reason"), "an unavailable graph must say why"
        assert snap["available"] is False
        assert snap.get("reason"), "an unsnapped registry must say why"


def test_estimated_legs_are_always_flagged_and_counted(run_store):
    """An estimate must be visible as one, and the count must match the flags.

    Was `estimated_legs == len(evaluations)`, true only with no graph. With the
    national graph built, 0 of 6 legs are estimates — which is the whole point
    of building it. The invariant that matters is that a straight-line estimate
    is never silently presented as a road route.
    """
    routes = run_store["route_evaluations"]
    evaluations = routes["evaluations"]
    assert evaluations, "no legs evaluated"

    flagged = [e for e in evaluations if e["leg"].get("estimated")]
    assert routes["estimated_legs"] == len(flagged), (
        "the estimated_legs count disagrees with the per-leg flags")
    for evaluation in flagged:
        assert evaluation["leg"].get("note"), "an estimate must carry its reason"

    if not run_store["graph_metrics"]["available"]:
        assert len(flagged) == len(evaluations), (
            "with no graph every leg must be a flagged estimate")


def test_departure_timing_moves_peak_temperature(run_store):
    """The transport claim that survives scrutiny, asserted on real output."""
    legs = run_store["departure_windows"]["legs"]
    assert legs
    assert max(leg["peak_temp_spread_c"] for leg in legs) >= 1.0
    for leg in legs:
        recommended = [w for w in leg["windows"] if w["recommended"]]
        assert len(recommended) == 1


def test_triage_orders_by_remaining_margin(run_store):
    by_window = run_store["storage_triage"]["by_window"]
    assert by_window
    for window_name, entries in by_window.items():
        margins = [e["minutes_available"] for e in entries
                   if e["minutes_available"] is not None]
        assert margins == sorted(margins), f"{window_name} is not ordered by margin"
        assert [e["rank"] for e in entries] == list(range(1, len(entries) + 1))


def test_triage_action_follows_the_published_margin_thresholds(run_store):
    """The action must follow from the margin, not from a hardcoded k.

    Was: `JOZ-FRIDGE-03 -> evacuate_stock_now`, resting on the register's
    k=1.35. `twin_calibrate` has since learned k=0.178 from the simulated probe
    feed, the margin rose past 30 minutes, and the action correctly softened to
    stage_backup_cooling. The assertion encoded a twin state that the pipeline
    itself is designed to mutate — so it was guaranteed to break, and it broke
    on a correct calibration.

    What is worth pinning is the published mapping in `triage_assets`: a
    silent change to those thresholds would change field advice.
    """
    for window_name, entries in run_store["storage_triage"]["by_window"].items():
        for entry in entries:
            margin = entry["minutes_available"]
            prob = entry["prob_breach"]
            window_minutes = entry["window_minutes"]
            action = entry["recommended_action"]
            where = f"{window_name}/{entry['asset_id']}"

            if margin is None or prob < 0.15:
                assert action in {"monitor", "no_action"}, where
            elif margin >= window_minutes:
                assert action == "monitor", f"{where} survives the window"
            elif margin <= 30:
                assert action == "evacuate_stock_now", where
            elif margin <= 90:
                assert action == "stage_backup_cooling", where
            else:
                assert action == "prepare_contingency", where


# ---------------------------------------------------------------------------
# Simulated telemetry must never lengthen a margin
# ---------------------------------------------------------------------------
_SIM_TWIN = {
    "twins": {
        "AST-01": {
            "asset_id": "AST-01",
            "setpoint_c": 5.0,
            "latent_reserve_hours": 0.0,
            "latent_reference_ambient_c": 43.0,
            "k": {"log_value": math.log(0.18), "log_variance": 0.003,
                  "observations": 9},
            # Field order mirrors a real entry in asset_twins.json; k_before
            # and k_after are required by CalibrationEvent.
            "calibration_history": [
                {"timestamp": "2026-09-15T06:00:00+00:00", "source": "local_sim",
                 "samples": 24, "ambient_c": 28.0, "k_measured": 0.19,
                 "r_squared": 0.99, "k_before": 0.22, "k_after": 0.18,
                 "accepted": True, "reason": "accepted (local_sim)"},
            ],
        }
    }
}
_ASSET = {"asset_id": "AST-01", "k_per_hour": 1.35, "setpoint_c": 5.0,
          "latent_reserve_hours": 0.0, "latent_reference_ambient_c": 43.0}


def test_simulated_calibration_cannot_lengthen_a_margin():
    """The demo feed must not soften field advice.

    `local_probe_feed` taught JOZ-FRIDGE-03 k=0.18/h against a configured
    k=1.35/h, the margin grew to 49 minutes and the recommendation dropped from
    `evacuate_stock_now` to `stage_backup_cooling`. Status and warnings were
    correct throughout — a simulator had still moved the advice, and in the
    direction that says you have more time than you do.
    """
    from coldproof_sa.pipelines.storage_risk.nodes import _profile_for

    profile, prov = _profile_for(_ASSET, _SIM_TWIN)
    assert profile.k_per_hour == pytest.approx(1.35), (
        "a simulated, slower k must not replace the configured value")
    assert prov["conservative_bound_applied"] is True
    assert prov["k_learned_per_hour"] == pytest.approx(0.18, abs=1e-3), (
        "the learned value must still be reported, not hidden")
    assert prov["calibration_status"] == "synthetic_only"
    assert "must not lengthen" in prov["confidence_note"]


def test_simulated_calibration_may_tighten_a_margin():
    """Pessimistic simulated data is safe, and therefore allowed through."""
    from coldproof_sa.pipelines.storage_risk.nodes import _profile_for

    twin = copy.deepcopy(_SIM_TWIN)
    twin["twins"]["AST-01"]["k"]["log_value"] = math.log(2.5)

    profile, prov = _profile_for(_ASSET, twin)
    assert profile.k_per_hour == pytest.approx(2.5)
    assert prov["conservative_bound_applied"] is False


def test_field_calibration_wins_outright_in_either_direction():
    """Real hardware data is evidence; it is not second-guessed."""
    from coldproof_sa.pipelines.storage_risk.nodes import _profile_for

    twin = copy.deepcopy(_SIM_TWIN)
    for entry in twin["twins"]["AST-01"]["calibration_history"]:
        entry["source"] = "hardware"

    profile, prov = _profile_for(_ASSET, twin)
    assert profile.k_per_hour == pytest.approx(0.18, abs=1e-3), (
        "a field-calibrated slower k must be trusted")
    assert prov["field_calibrated"] is True
    assert prov["conservative_bound_applied"] is False


def test_every_risk_result_reports_the_k_it_actually_used(run_store):
    """The published k must be the k the simulation actually ran on.

    With the conservative bound in place, the number used can differ from the
    number the twin learned — so a result that reports only one of them is
    ambiguous exactly where it matters.
    """
    for window_name, rows in run_store["storage_risk_results"]["by_window"].items():
        for row in rows:
            where = f"{window_name}/{row['asset_id']}"
            calibration = row["calibration"]
            assert calibration.get("k_used_per_hour") is not None, where
            assert row["k_per_hour"] == pytest.approx(
                calibration["k_used_per_hour"], rel=1e-3), (
                f"{where}: reported k_per_hour={row['k_per_hour']} but the "
                f"simulation used {calibration['k_used_per_hour']}")
            if calibration.get("conservative_bound_applied"):
                assert calibration["k_used_per_hour"] >= calibration[
                    "k_learned_per_hour"], f"{where}: bound went the wrong way"


def test_no_reserve_appliance_outranks_the_ice_lined_one(run_store):
    """The domain claim that survives calibration, because it is physics.

    A domestic refrigerator with zero latent reserve must be triaged ahead of
    an ice-lined refrigerator in the same window, whatever either twin has
    learned about its decay constant.
    """
    entries = run_store["storage_triage"]["by_window"]["evening_load_reduction"]
    ranks = {e["asset_id"]: e["rank"] for e in entries}
    assert ranks["JOZ-FRIDGE-03"] < ranks["JOZ-ILR-01"], (
        "a no-reserve domestic fridge must rank ahead of an ice-lined one")


def test_ice_lined_appliance_survives_the_short_window(run_store):
    entries = {e["asset_id"]: e for e in
               run_store["storage_triage"]["by_window"]["evening_load_reduction"]}
    assert entries["JOZ-ILR-01"]["recommended_action"] == "monitor"


def test_system_status_declares_every_degradation(run_store):
    """Every degradation is declared exactly when the thing is degraded.

    This used to assert `fully_national is False`, `"road graph" in joined` and
    `"seed set" in joined` unconditionally — i.e. it pinned one machine's
    `data/` directory rather than the property under test. It broke the first
    time a real national facility registry was built, because the run stopped
    being seed-only: the success case failed the test. Assert the
    correspondence, not the snapshot.
    """
    status = run_store["system_status"]
    joined = " ".join(status["degraded"]).lower()

    # `fully_national` is *defined* as "nothing degraded". Pin the relationship.
    assert status["fully_national"] == (not status["degraded"])

    if not status["road_graph"]["available"]:
        assert "no national road graph" in joined, (
            "the graph is missing and the run did not say so")

    # Both directions here: the phrase is unique to the facilities line, so a
    # seed-only registry must declare it AND a national one must not claim it.
    by_source = status["facilities"]["by_source"]
    if set(by_source) <= {"seed"}:
        assert "seed set" in joined, (
            "registry is seed-only and the run did not say so")
    else:
        assert "seed set" not in joined, (
            f"registry is {by_source} but the run still reports it as the "
            f"bundled seed set only")

    assert status["validation"], "validation headline missing"


def test_graph_check_reports_a_verdict_and_never_a_silent_pass(run_store):
    """Selected by exact metric name.

    Matching loosely on "graph" picks up "Graceful degradation when the graph is
    absent", which is a genuine PASS — it asserts that routing degrades visibly.
    Two different checks, different expected statuses.

    Renamed from `test_validation_skips_the_graph_check_rather_than_passing_it`:
    with the national graph built the check no longer skips, it PASSes on
    1,656,058 edges, so the old name asserted the opposite of what is now
    correct. The enduring claim is that the check is always reported — skipped
    when it cannot run, with a real verdict when it can, and never absent.
    """
    from coldproof_sa.lib.validation import GRAPH_CHECK_METRIC

    report = run_store["validation_report"]
    checks = {c["metric"]: c for c in report["checks"]}

    # The check must be present under ONE name in both states. It used to be
    # named "Road graph scale" when skipped and "...scale and connectivity"
    # when it ran, so this lookup raised KeyError the moment the graph existed.
    assert GRAPH_CHECK_METRIC in checks, (
        f"the graph check is missing; names present: {sorted(checks)}")
    graph_check = checks[GRAPH_CHECK_METRIC]

    if run_store["graph_metrics"]["available"]:
        # It ran, so it must state a real verdict — never a silent skip.
        assert graph_check["status"] in {"PASS", "WARN", "FAIL"}
    else:
        assert graph_check["status"] == "SKIP"
    # This one is a PASS in both states: it asserts routing degrades *visibly*.
    assert checks["Graceful degradation when the graph is absent"]["status"] == "PASS"
    assert report["tally"]["FAIL"] == 0

    # Every SKIP must be an ALLOWED skip, named. Counting the total was
    # brittle: adding `check_forecast_accuracy` — which correctly skips until a
    # real probe has produced a scored forecast — broke this test while nothing
    # had regressed. The enduring claim is not "there is exactly one skip", it
    # is "nothing skips except the checks that genuinely cannot run yet, and
    # each one says why".
    ALLOWED_SKIPS = {
        GRAPH_CHECK_METRIC,                              # no national graph
        "Forecast error against real observations",      # nothing scored yet
    }
    skipped = {name for name, check in checks.items() if check["status"] == "SKIP"}
    assert skipped <= ALLOWED_SKIPS, (
        f"unexpected SKIP(s): {sorted(skipped - ALLOWED_SKIPS)}. A SKIP is not "
        f"a PASS, so a new one has to be justified here deliberately.")
    if run_store["graph_metrics"]["available"]:
        assert GRAPH_CHECK_METRIC not in skipped, (
            "the graph is built, so its check must state a verdict")
    for name in skipped:
        assert checks[name]["notes"], (
            f"{name} skipped without saying why — an unexplained skip reads as "
            f"a pass to anyone scanning the report")


def test_audit_records_no_failures(run_store):
    """Renamed from `test_audit_reports_the_seed_only_registry`.

    It never asserted anything about the seed set — it checks the audit has no
    FAILs — and the old name implied the suite only passes on a seed-only
    registry, which is the misreading that made the test above wrong.
    """
    report = run_store["data_quality_report"]
    assert report["tally"]["FAIL"] == 0
    assert "OK" in report["headline"]


# ---------------------------------------------------------------------------
# Slices
# ---------------------------------------------------------------------------
def test_analysis_slice_needs_only_upstream_artefacts(registry, catalog):
    """`kedro run --pipeline analysis` must be runnable against saved artefacts."""
    produced = {o for n in registry["analysis"].nodes for o in n.outputs}
    external = set()
    for node in registry["analysis"].nodes:
        for inp in node.inputs:
            if inp.startswith("params:") or inp in produced:
                continue
            external.add(inp)
    assert external <= set(catalog), (
        f"analysis slice needs datasets the catalog lacks: {external - set(catalog)}")
