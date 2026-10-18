"""Route-level access control. Every portal view is wrapped in `area()`.

The check runs on the server before the view body, records the outcome in the
audit trail either way, and answers 403 with no data when the role does not
hold the permission. tests/test_web_rbac.py walks every URL in the project and
fails if one is reachable without this wrapper (or is not on the short,
explicit list of pages every signed-in user needs).

Two levels: the AREA (a tab) and, optionally, an ACTION inside it. A Clinical
User may open the Cold Chain Monitor and record stock, but may not register or
purge an appliance; that second check is `permission=` on the action's route.
"""
from __future__ import annotations

from functools import wraps

from django.shortcuts import redirect, render

from accounts.models import TrainingAcknowledgement
from audit.service import record

from . import scope
from .rbac import (ADMINISTRATOR, AREAS_BY_KEY, MANAGER, PERMISSIONS, TRAINING_STATEMENT_VERSION,
                   can, roles_of)


def is_partial(request) -> bool:
    """True for a request made by the page itself (htmx), which wants a piece
    of a page back rather than a whole one."""
    return request.headers.get("HX-Request") == "true"


def area(key: str, *, permission: str | None = None, audit_view: bool = True):
    spec = AREAS_BY_KEY[key]
    needed = [spec.permission] + ([permission] if permission else [])
    for p in needed:
        if p not in PERMISSIONS:  # a typo here must fail at import, not at runtime
            raise ValueError(f"Unknown permission {p!r}")

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            target = next(iter(kwargs.values()), "") if kwargs else ""
            missing = next((p for p in needed if not can(request.user, p)), None)
            if missing:
                record("access_denied", request=request, outcome="denied",
                       target_type="area", target_id=spec.key,
                       detail={"path": request.path, "permission": missing})
                template = "portal/denied_part.html" if is_partial(request) else "portal/denied.html"
                return render(request, template,
                              {"area": spec, "permission": PERMISSIONS[missing]}, status=403)
            if key in scope.SCOPED_AREAS:
                scope.sync_session(request)
                ref = scope.reference()
                if (ref["answered"] and not ref["configured"]
                        and ADMINISTRATOR not in roles_of(request.user)):
                    template = ("portal/not_configured_part.html" if is_partial(request)
                                else "portal/not_configured.html")
                    return render(request, template, {"area": spec}, status=409)
            if (spec.needs_training and MANAGER in roles_of(request.user)
                    and not TrainingAcknowledgement.objects.filter(
                        user=request.user, area=spec.key,
                        statement_version=TRAINING_STATEMENT_VERSION).exists()):
                return redirect("portal:training", area_key=spec.key)
            if audit_view and request.method == "GET" and not is_partial(request):
                record("view", request=request, target_type=key, target_id=target,
                       detail={"path": request.path})
            return view(request, *args, **kwargs)

        wrapped.cp_area = key
        wrapped.cp_permission = permission
        return wrapped

    return decorator


def signed_in_only(view):
    """For the few pages every signed-in role needs (home, training statement).
    Marked explicitly so the route test can tell them from a forgotten check."""
    view.cp_signed_in_only = True
    return view
