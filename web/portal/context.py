from django.core.cache import cache

from . import backend
from .rbac import areas_for, primary_role


def service_health() -> dict | None:
    """/health, cached for a few seconds: every full page shows it in the
    sidebar, and it must not cost one service call per page."""
    data = cache.get("cp:health")
    if data is None:
        data = backend.try_get("/health")
        cache.set("cp:health", data or {}, 5)
    return data or None


def navigation(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated or not request.session.get("cp_mfa_ok"):
        return {"nav_areas": [], "user_role": ""}
    match = getattr(request, "resolver_match", None)
    current = getattr(match, "view_name", "") if match else ""
    current_area = getattr(getattr(match, "func", None), "cp_area", "") if match else ""
    pending = 0
    from .rbac import can
    if can(user, "approve_action"):
        from .models import ActionRequest
        pending = ActionRequest.objects.filter(status__in=("submitted", "done_pending_review")).count()
    return {"nav_areas": areas_for(user), "user_role": primary_role(user), "pending_actions": pending,
            "current_view": current, "current_area": current_area,
            "health": service_health() if not request.headers.get("HX-Request") else None}
