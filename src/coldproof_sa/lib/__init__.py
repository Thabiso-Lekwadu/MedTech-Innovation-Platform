"""Domain library — pure Python, no Kedro, no framework.

Every module here is importable and testable on its own. The Kedro pipelines in
`coldproof_sa.pipelines` are thin wrappers over these functions, which is
deliberate: the science stays runnable in a notebook, a test, or the FastAPI
service without dragging a pipeline runtime along with it.

Only `road_network` pulls a heavy optional dependency (geopandas), and only on
the build path, so it is NOT imported here.
"""
from . import (  # noqa: F401
    ai_advisor,
    data_sources,
    custody_record,
    facilities,
    potency,
    routing,
    sa_boundary,
    storage_risk,
    validation,
    weather_engine,
)
from .custody_record import CustodyChain, pseudonymise, to_epi_stock_event
from .facilities import Facility, FacilityRegistry, province_of
from .potency import (
    EPI_PRODUCTS,
    ExposureState,
    ProductProfile,
    mean_kinetic_temperature_c,
)
from .routing import (
    compare_departure_windows,
    compare_weightings,
    evaluate_route,
    route_between,
)
from .sa_boundary import SA_BBOX, classify_point, point_in_south_africa
from .storage_risk import (
    FridgeThermalProfile,
    INTERRUPTION_CAUSES,
    InterruptionCause,
    InterruptionWindow,
    cause_profile,
    simulate_storage_interruption,
    triage_assets,
)
from .validation import run_suite, to_markdown

__all__ = [
    "ai_advisor", "data_sources", "custody_record", "facilities", "potency", "routing",
    "sa_boundary", "storage_risk", "validation", "weather_engine",
    "EPI_PRODUCTS", "ExposureState", "ProductProfile", "mean_kinetic_temperature_c",
    "FridgeThermalProfile", "InterruptionWindow", "InterruptionCause",
    "INTERRUPTION_CAUSES", "cause_profile", "simulate_storage_interruption",
    "triage_assets", "CustodyChain", "pseudonymise", "to_epi_stock_event",
    "SA_BBOX", "classify_point", "point_in_south_africa",
    "Facility", "FacilityRegistry", "province_of",
    "route_between", "evaluate_route", "compare_departure_windows",
    "compare_weightings", "run_suite", "to_markdown",
]

# The durable record. Imported lazily by callers that need it; re-exported here
# so `from coldproof_sa.lib import store` works like the rest of the library.
from .store import ColdProofStore, store  # noqa: E402,F401

__all__ = list(__all__) + ["ColdProofStore", "store"]
