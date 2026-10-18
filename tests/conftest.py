"""Shared test setup.

Installs a minimal, faithful stub of the small Kedro surface this project uses
WHEN Kedro is not installed, so the contract tests run anywhere — CI without the
geospatial stack, a fresh clone before `uv sync`, a reviewer's laptop.

When Kedro IS installed the stub is skipped entirely and the real package is
used, so these tests exercise the genuine `Pipeline`/`node` objects. The stub
mirrors only what the project touches:

    kedro.pipeline           Pipeline, node, pipeline
    kedro.framework.hooks    hook_impl
    kedro.config             OmegaConfigLoader

If the project ever reaches for more of Kedro than this, the stub will fail
loudly on the missing attribute rather than quietly diverging.
"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest
import yaml

# Tests never read the workstation's `.env`: a real service token or signing
# key there would make the contract tests fail with 401 or sign with a real key.
import os  # noqa: E402

os.environ["COLDPROOF_NO_DOTENV"] = "1"
# Most service tests run without a token, which a real service refuses.
os.environ.setdefault("COLDPROOF_ALLOW_OPEN_SERVICE", "1")
# The breakdown model's continuous-training worker would start a training run
# in the background of every service test. Tests that need it drive it directly.
os.environ.setdefault("COLDPROOF_ML_AUTO", "0")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


KEDRO_AVAILABLE = importlib.util.find_spec("kedro") is not None


def _install_kedro_stub() -> None:
    """A faithful minimum: enough to build and inspect a pipeline."""

    class _Node:
        def __init__(self, func, inputs, outputs, name=None, **_kw):
            self.func = func
            self.inputs = _as_list(inputs)
            self.outputs = _as_list(outputs)
            self.name = name or getattr(func, "__name__", "node")

        def __repr__(self) -> str:  # pragma: no cover - debugging aid
            return f"Node({self.name})"

    def _as_list(value) -> list:
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        if isinstance(value, dict):
            return list(value.values())
        return list(value)

    class _Pipeline:
        def __init__(self, nodes=()):
            flat: list[_Node] = []
            for item in nodes:
                if isinstance(item, _Pipeline):
                    flat.extend(item.nodes)
                else:
                    flat.append(item)
            self.nodes = flat

        def __add__(self, other):
            return _Pipeline(self.nodes + list(other.nodes))

        def __len__(self) -> int:
            return len(self.nodes)

    def _pipeline(nodes=(), **_kw):
        return _Pipeline(nodes)

    def _node(func, inputs=None, outputs=None, name=None, **kw):
        return _Node(func, inputs, outputs, name, **kw)

    kedro = types.ModuleType("kedro")
    kedro.__version__ = "stub"

    pipeline_mod = types.ModuleType("kedro.pipeline")
    pipeline_mod.Pipeline = _Pipeline
    pipeline_mod.node = _node
    pipeline_mod.pipeline = _pipeline

    framework = types.ModuleType("kedro.framework")
    hooks_mod = types.ModuleType("kedro.framework.hooks")
    hooks_mod.hook_impl = lambda fn: fn

    config_mod = types.ModuleType("kedro.config")

    class _OmegaConfigLoader:  # pragma: no cover - never instantiated in tests
        def __init__(self, *a, **kw):
            raise RuntimeError("Kedro is not installed; this is the test stub.")

    config_mod.OmegaConfigLoader = _OmegaConfigLoader

    kedro.pipeline = pipeline_mod
    kedro.framework = framework
    kedro.config = config_mod
    framework.hooks = hooks_mod

    for name, module in {
        "kedro": kedro,
        "kedro.pipeline": pipeline_mod,
        "kedro.framework": framework,
        "kedro.framework.hooks": hooks_mod,
        "kedro.config": config_mod,
    }.items():
        sys.modules.setdefault(name, module)


if not KEDRO_AVAILABLE:
    _install_kedro_stub()


@pytest.fixture(scope="session")
def project_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def base_parameters() -> dict:
    return yaml.safe_load(
        (ROOT / "conf" / "base" / "parameters.yml").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def base_catalog() -> dict:
    return yaml.safe_load(
        (ROOT / "conf" / "base" / "catalog.yml").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _no_network(monkeypatch, request):
    """Fail loudly if a test reaches the network without asking.

    Marked tests (`@pytest.mark.network`) are exempt. Everything else must be
    deterministic and offline: a suite that quietly depends on the internet is
    a suite that passes on your laptop and fails in CI.
    """
    if request.node.get_closest_marker("network"):
        return

    import requests

    def _blocked(*a, **kw):
        raise AssertionError(
            "This test attempted a network call. Mark it @pytest.mark.network, "
            "or make it offline — the default suite must be deterministic.")

    monkeypatch.setattr(requests, "get", _blocked)
    monkeypatch.setattr(requests, "post", _blocked)
    monkeypatch.setattr(requests.Session, "get", _blocked)
    monkeypatch.setattr(requests.Session, "post", _blocked)


@pytest.fixture(autouse=True)
def _no_service_token_by_default(monkeypatch):
    """The service reads COLDPROOF_SERVICE_TOKEN per request, and importing the
    backend loads `.env`. Once a workstation's `.env` holds a token, every
    existing contract test would get 401. Tests run open unless they set a
    token themselves (see tests/test_service_auth.py)."""
    monkeypatch.delenv("COLDPROOF_SERVICE_TOKEN", raising=False)
    monkeypatch.delenv("COLDPROOF_INGEST_TOKEN", raising=False)
