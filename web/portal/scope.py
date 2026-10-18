"""The deployment's reference place, as the platform sees it.

The reference place is the hospital, clinic or depot this installation
monitors. The service owns it and enforces it on every route
(`app/backend.py`, `lib/deployment.py`): only that facility's appliances,
stock and consignments are shown; every facility in the country stays
available as a destination. The platform reads it to:

  * show which facility this installation monitors;
  * refuse the stock tabs to everyone but an Administrator until a reference
    place has been set, so nobody works on every facility's stock by accident;
  * drop everything a session remembered about the previous facility (the
    selected trip, the open consignment, cached lists) the moment the
    reference place changes.
"""
from __future__ import annotations

from django.core.cache import cache

from . import backend

#: Tabs whose content is the monitored facility's stock, consignments or warnings.
SCOPED_AREAS = frozenset({"monitor", "advisory", "actions", "simulation", "twin",
                          "breakdown", "dispatch", "weather"})

#: Session keys holding state that belongs to one place.
_PLACE_SESSION_KEYS = ("cp_dispatch", "cp_consignment")
#: Per-session cache entries that belong to one place (see views.dispatch._key).
_PLACE_CACHE_NAMES = ("trip", "plan", "plan_all", "nearest")


def reference() -> dict:
    """{"configured": bool, "reference": {...} | None}. Never raises."""
    data = None
    try:
        data = backend.shared_get("/v1/deployment/reference", ttl=5.0)
    except (backend.BackendUnavailable, backend.BackendError):
        data = None
    answered = data is not None
    data = data or {}
    return {"answered": answered, "configured": bool(data.get("configured")),
            "reference": data.get("reference"),
            "appliances_monitored": data.get("appliances_monitored"),
            "history": data.get("history") or [],
            "default_radius_km": data.get("default_radius_km", 30.0)}


def version() -> int:
    ref = reference().get("reference") or {}
    return int(ref.get("version") or 0)


def cache_key(name: str) -> str:
    """A cache key that cannot outlive the reference place it was made for."""
    return f"cp:v{version()}:{name}"


def sync_session(request) -> bool:
    """Forget the previous place's state when the reference place changed.

    Returns True when something was cleared.
    """
    session = getattr(request, "session", None)
    if session is None:
        return False
    current = version()
    seen = session.get("cp_ref_version")
    if seen == current:
        return False
    cleared = False
    if seen is not None:
        for key in _PLACE_SESSION_KEYS:
            if key in session:
                session.pop(key, None)
                cleared = True
        if session.session_key:
            for name in _PLACE_CACHE_NAMES:
                cache.delete(f"cp:{name}:{session.session_key}")
    session["cp_ref_version"] = current
    return cleared


def forget_everything() -> None:
    """After the Administrator changes the place: drop the shared reads."""
    backend.forget_shared()
