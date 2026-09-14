"""Kedro pipelines.

Each is a thin wrapper over `coldproof_sa.lib`. Submodules are imported here
explicitly so the registry's imports are a declared contract rather than
relying on Python's implicit submodule fallback.
"""
from . import (  # noqa: F401
    data_audit,
    digital_twin,
    facilities,
    reporting,
    road_network,
    routing,
    storage_risk,
)

__all__ = [
    "data_audit", "digital_twin", "facilities", "reporting",
    "road_network", "routing", "storage_risk",
]
