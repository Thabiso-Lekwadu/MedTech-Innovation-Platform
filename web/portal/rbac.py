"""The role matrix. One table, read by everything that enforces access.

The groups and their permissions in the database are rebuilt from this file on
every `migrate` (see portal/signals.py). Nothing else grants a permission, so
this file is the whole answer to "who can see what", and a permission somebody
added by hand is taken away again and the change is written to the audit trail.

Enforcement is on the server, on every route (portal/decorators.py). The
navigation only hides links a role cannot use; a hidden link whose route still
answered would not be access control, and tests/test_rbac.py fails if any
route in the project is not covered.
"""
from __future__ import annotations

from dataclasses import dataclass, field

CLINICAL = "Clinical User"
MANAGER = "Manager"
ADMINISTRATOR = "Administrator"
ROLES: tuple[str, ...] = (CLINICAL, MANAGER, ADMINISTRATOR)

#: codename -> what holding it allows.
PERMISSIONS: dict[str, str] = {
    "view_monitor": "See the cold chain monitor, live readings and each appliance's record",
    "record_stock": "Record stock going into and out of an appliance",
    "use_advisory": "See guidance on what to do, and a plain-language explanation of the monitor",
    "request_action": "Submit an action request or record a protective action taken",
    "approve_action": "Approve, reject or review action requests (signed with the authenticator)",
    "manage_appliances": "Register, update, decommission and restore appliances",
    "purge_appliances": "Permanently destroy an appliance's record",
    "control_simulator": "Start and stop the simulated feed and inject events",
    "view_simulation": "Run interruption (power-cut) simulations",
    "view_weather": "See weather, warnings and ambient exposure",
    "view_dispatch": "Evaluate trips and rank departure slots",
    "manage_consignments": "Raise, append to, seal and confirm consignments",
    "view_twin": "See digital twin calibration and forecasts",
    "calibrate_twin": "Recalibrate a twin from recorded readings",
    "view_validation": "Run the validation suite and read forecast accuracy",
    "view_audit": "Read and export the audit trail",
    "view_system": "See which keys and settings the system has loaded, and test them",
    "manage_users": "Create users, assign roles, unlock and deactivate accounts",
    "configure_deployment": "Set the deployment's reference place (the city this installation serves)",
    "view_breakdown": "See predicted appliance breakdowns and ask the model for a prediction",
    "record_breakdown": "Log an appliance breakdown and its repair (the model's labels)",
    "manage_ml_model": "Retrain, roll back and monitor the breakdown prediction model",
}

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    CLINICAL: frozenset({"view_monitor", "record_stock", "use_advisory", "request_action"}),
    MANAGER: frozenset({"view_monitor", "record_stock", "use_advisory", "request_action", "approve_action",
                        "manage_appliances", "view_simulation", "view_weather",
                        "view_dispatch", "manage_consignments", "view_breakdown",
                        "record_breakdown"}),
    ADMINISTRATOR: frozenset(PERMISSIONS),
}


@dataclass(frozen=True)
class Area:
    """One tab of the platform."""

    key: str
    label: str
    url_name: str
    permission: str
    #: "live" is built on this platform; "roadmap" is a named, not-yet-migrated
    #: area whose route exists, is permission-checked and says so.
    status: str
    #: Service endpoints this area calls. Documented in docs/PLATFORM.md.
    endpoints: tuple[str, ...] = field(default_factory=tuple)
    #: Areas that need a recorded training acknowledgement first.
    needs_training: bool = False


#: The platform's tabs, in the order they appear.
AREAS: tuple[Area, ...] = (
    Area("monitor", "Cold Chain Monitor", "portal:monitor", "view_monitor", "live",
         ("GET /v1/assets", "GET /v1/assets/{id}", "GET /v1/assets/{id}/history",
          "GET /v1/assets/{id}/stock", "POST /v1/assets/{id}/stock",
          "POST /v1/assets/{id}/stock/{batch}/remove", "POST /v1/assets",
          "DELETE /v1/assets/{id}", "GET /v1/assets/decommissioned",
          "POST /v1/assets/{id}/restore", "GET /v1/simulator",
          "POST /v1/simulator/start|stop|event", "POST /v1/demo/estate",
          "GET /v1/facilities", "GET /v1/products")),
    Area("advisory", "Guidance", "portal:advisory", "use_advisory", "live",
         ("GET /v1/assets", "POST /v1/briefing")),
    Area("actions", "Action Requests", "portal:actions", "request_action", "live",
         ("GET /v1/assets",)),
    Area("simulation", "Interruption Simulator", "portal:simulation", "view_simulation",
         "live", ("GET /v1/storage/causes", "POST /v1/storage/simulate"),
         needs_training=True),
    Area("twin", "Digital Twins", "portal:twin", "view_twin", "live",
         ("GET /v1/twins", "GET /v1/twins/{id}", "GET /v1/twins/{id}/forecast",
          "POST /v1/twins/calibrate")),
    Area("breakdown", "Breakdown Risk", "portal:breakdown", "view_breakdown", "live",
         ("GET /v1/ml/status", "GET /v1/ml/predictions", "GET /v1/ml/predictions/{id}",
          "POST /v1/ml/predict", "GET|POST /v1/maintenance/breakdowns",
          "POST /v1/maintenance/breakdowns/{id}/restore", "GET /v1/ml/model",
          "GET /v1/ml/models", "POST /v1/ml/models/{v}/promote", "POST /v1/ml/retrain",
          "GET /v1/ml/runs", "GET /v1/ml/drift")),
    Area("dispatch", "Dispatch & Routing", "portal:dispatch", "view_dispatch", "live",
         ("GET /v1/dispatch/candidates", "POST /v1/trip/evaluate", "GET /v1/trip/conditions",
          "POST /v1/trip/plan", "GET /v1/facilities/nearest",
          "GET|POST /v1/consignments...",
          "GET /v1/consignments/{id}/certificate.pdf"), needs_training=True),
    Area("weather", "Weather & Ambient", "portal:weather", "view_weather", "live",
         ("GET /v1/weather/warnings", "GET /v1/weather/facility/{id}",
          "GET /v1/weather/route")),
    Area("validation", "Validation", "portal:validation", "view_validation", "live",
         ("GET /v1/validation/run", "GET /v1/validation/markdown",
          "GET /v1/validation/forecasts")),
    Area("audit", "Audit Trail", "portal:audit", "view_audit", "live", ()),
    Area("system", "System", "portal:system", "view_system", "live",
         ("GET /health", "GET /v1/system/credentials")),
    Area("data", "Data", "portal:data", "view_system", "live", ()),
    Area("users", "Users", "portal:users", "manage_users", "live", ()),
)
AREAS_BY_KEY = {a.key: a for a in AREAS}

#: Version of the Manager training statement. Raising it makes every Manager
#: acknowledge the new wording before their next use of a gated area.
TRAINING_STATEMENT_VERSION = "2026-10-06"


def roles_of(user) -> list[str]:
    if not getattr(user, "is_authenticated", False):
        return []
    return [g for g in user.groups.values_list("name", flat=True) if g in ROLES]


def primary_role(user) -> str:
    held = roles_of(user)
    for role in reversed(ROLES):
        if role in held:
            return role
    return ""


def permissions_of(user) -> frozenset[str]:
    """The permissions a user holds, from the database groups.

    Superusers get nothing here. Django lets a superuser bypass every check,
    which would put an account outside the role matrix entirely, so the
    platform does not recognise them; administrators are ordinary accounts in
    the Administrator role.
    """
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return frozenset()
    if user.is_superuser:
        return frozenset()
    return frozenset(
        p.split(".", 1)[1] for p in user.get_group_permissions()
        if p.startswith("portal.") and p.split(".", 1)[1] in PERMISSIONS)


def can(user, permission: str) -> bool:
    return permission in permissions_of(user)


def areas_for(user) -> list[Area]:
    held = permissions_of(user)
    return [a for a in AREAS if a.permission in held]


def requires_second_factor(user) -> bool:
    from accounts.models import Profile
    if any(r in ROLES_REQUIRING_MFA for r in roles_of(user)):
        return True
    profile = Profile.objects.filter(user=user).first()
    return bool(profile and profile.totp_confirmed)


ROLES_REQUIRING_MFA = (MANAGER, ADMINISTRATOR)
