"""ColdProof SA — vaccine and perishable-medicine cold-chain integrity.

Refactored from EcoTransit NC for the 2026 South Africa MedTech Innovation
Challenge. See ../../Application_Dossier.md.

Layers:
    potency         pharmaceutical degradation (MKT, Arrhenius, two-sided failure)
    storage_risk    stationary appliance interruption risk + triage
    custody_record  tamper-evident proof-of-cold chain
    sa_boundary     national boundary (Lesotho and Eswatini excluded)
    facilities      national health-facility registry (HDX + Nominatim + seed)
    road_network    national OSM road extract and graph
    routing         facility-to-facility routing and departure-window selection
    weather_engine  ambient, three-tier provider chain
    ai_advisor      offline edge LLM that explains decisions it does not make
    validation      the evidence suite, failures included
"""
from . import (  # noqa: F401  (re-exported as namespaces)
    ai_advisor,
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
    InterruptionWindow,
    simulate_storage_interruption,
    triage_assets,
)
from .validation import run_suite, to_markdown

# road_network is NOT imported here: it pulls in geopandas, which is only needed
# on the national build path. `from coldchain_med import road_network` still works.

__version__ = "0.1.0"

__all__ = [
    # namespaces
    "ai_advisor", "custody_record", "facilities", "potency", "routing",
    "sa_boundary", "storage_risk", "validation", "weather_engine",
    # potency
    "EPI_PRODUCTS", "ExposureState", "ProductProfile", "mean_kinetic_temperature_c",
    # storage
    "FridgeThermalProfile", "InterruptionWindow", "simulate_storage_interruption",
    "triage_assets",
    # custody
    "CustodyChain", "pseudonymise", "to_epi_stock_event",
    # geography
    "SA_BBOX", "classify_point", "point_in_south_africa",
    "Facility", "FacilityRegistry", "province_of",
    # routing
    "route_between", "evaluate_route", "compare_departure_windows", "compare_weightings",
    # validation
    "run_suite", "to_markdown",
]
