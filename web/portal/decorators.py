"""Route-level access control. Every portal view is wrapped in `area()`.

The check runs on the server before the view body, records a refusal in the
audit trail, and answers 403 with no data when the role does not hold the
permission. tests/test_web_rbac.py walks every URL in the project and
fails if one is reachable without this wrapper (or is not on the short,
explicit list of pages every signed-in user needs).

Two levels: the AREA (a tab) and, optionally, an ACTION inside it. A Clinical
User may open the Cold Chain Monitor and record stock, but may not register or
purge an appliance; that second check is `permission=` on the action's route.
"""
from __future__ import annotations

import hashlib
import time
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


#: How long one look at a page of personal information counts as one access.
#: The Users page reloads after every account change and the Audit Trail after
#: every page turn; recording each reload would bury the access itself.
ACCESS_WINDOW_SECONDS = 30 * 60
_ACCESS_SESSION_KEY = "cp_personal_access"


def record_personal_access(request, area_key: str, what: str, *, target_id: str = "",
                           detail: dict | None = None, fingerprint: str = "") -> bool:
    """Record that a person opened a page showing OTHER people's personal
    information (POPIA s14 and s19: who accessed personal information, when).

    Navigation is not audited: opening the Cold Chain Monitor or a fridge's page
    shows no one's personal information and proves nothing an auditor needs.
    Pages that do show it are audited once per person, page and `fingerprint`
    (for example a different search) per ACCESS_WINDOW_SECONDS.
    Returns True when an entry was written.
    """
    if request.method != "GET" or is_partial(request):
        return False
    key = hashlib.sha256(f"{area_key}|{target_id}|{fingerprint}".encode()).hexdigest()[:16]
    now = time.time()
    seen = dict(request.session.get(_ACCESS_SESSION_KEY) or {})
    if now - float(seen.get(key, 0)) < ACCESS_WINDOW_SECONDS:
        return False
    record("personal_data_accessed", request=request, target_type=area_key,
           target_id=target_id, detail={"what": what, "path": request.path, **(detail or {})})
    seen = {k: t for k, t in seen.items() if now - float(t) < ACCESS_WINDOW_SECONDS}
    seen[key] = now
    request.session[_ACCESS_SESSION_KEY] = seen
    return True


def area(key: str, *, permission: str | None = None, personal_data: str | None = None):
    """`personal_data` names the other people's personal information the page
    shows (for example "staff accounts"); opening such a page is audited as
    `personal_data_accessed`. Other pages are not audited when opened: what a
    person DOES on them is, as its own action."""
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
            if personal_data:
                record_personal_access(request, key, personal_data, target_id=str(target))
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
