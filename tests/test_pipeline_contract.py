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

import json
import re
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
                "__default__"}
    assert expected <= set(registry)


def test_default_pipeline_contains_every_stage(registry):
    default_nodes = {n.name for n in registry["__default__"].nodes}
    for name in ("facilities", "road_network", "data_audit", "storage_risk",
                 "routing", "reporting"):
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


@pytest.fixture(scope="module")
def run_store(registry, parameters):
    """One full offline run, shared by the assertions below."""
    return _run_pipeline(registry, parameters)


def test_full_pipeline_runs_offline(run_store):
    """The acceptance test: every stage completes with no network and no graph."""
    for dataset in ("facility_registry", "facility_coverage_report",
                    "road_graph_bundle", "graph_metrics", "facility_snap",
                    "data_quality_report", "asset_register", "storage_risk_results",
                    "storage_triage", "routing_od_pairs", "route_evaluations",
                    "departure_windows", "validation_report", "system_status"):
        assert dataset in run_store, f"{dataset} was never produced"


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


def test_graph_absence_is_declared_not_hidden(run_store):
    """With no extract the graph must be reported unavailable, never faked."""
    metrics = run_store["graph_metrics"]
    assert metrics["available"] is False
    assert metrics["edges_main"] == 0
    assert run_store["facility_snap"]["available"] is False


def test_routes_without_a_graph_are_flagged_estimates(run_store):
    routes = run_store["route_evaluations"]
    assert routes["evaluations"], "no legs evaluated"
    assert routes["estimated_legs"] == len(routes["evaluations"])
    for evaluation in routes["evaluations"]:
        assert evaluation["leg"]["estimated"] is True
        assert evaluation["leg"]["note"], "an estimate must carry its reason"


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


def test_worst_appliance_is_flagged_for_evacuation(run_store):
    """JOZ-FRIDGE-03 (k=1.35, no reserve) must rank first and be urgent."""
    entries = run_store["storage_triage"]["by_window"]["evening_load_reduction"]
    assert entries[0]["asset_id"] == "JOZ-FRIDGE-03"
    assert entries[0]["recommended_action"] == "evacuate_stock_now"


def test_ice_lined_appliance_survives_the_short_window(run_store):
    entries = {e["asset_id"]: e for e in
               run_store["storage_triage"]["by_window"]["evening_load_reduction"]}
    assert entries["JOZ-ILR-01"]["recommended_action"] == "monitor"


def test_system_status_declares_every_degradation(run_store):
    status = run_store["system_status"]
    assert status["fully_national"] is False
    joined = " ".join(status["degraded"]).lower()
    assert "road graph" in joined
    assert "seed set" in joined
    assert status["validation"], "validation headline missing"


def test_validation_skips_the_graph_check_rather_than_passing_it(run_store):
    """Selected by exact metric name.

    Matching loosely on "graph" picks up "Graceful degradation when the graph is
    absent", which is a genuine PASS — it asserts that routing degrades visibly.
    Two different checks, opposite expected statuses.
    """
    report = run_store["validation_report"]
    checks = {c["metric"]: c for c in report["checks"]}

    assert checks["Road graph scale"]["status"] == "SKIP"
    assert checks["Graceful degradation when the graph is absent"]["status"] == "PASS"
    assert report["tally"]["FAIL"] == 0
    assert report["tally"]["SKIP"] == 1, "only the graph check should skip"


def test_audit_reports_the_seed_only_registry(run_store):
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
