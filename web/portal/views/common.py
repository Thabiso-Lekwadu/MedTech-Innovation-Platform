"""Helpers every tab uses, and the pages that belong to no single tab."""
from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from accounts.models import TrainingAcknowledgement
from audit.service import record

from .. import backend
from ..context import service_health
from ..decorators import is_partial, signed_in_only
from ..rbac import AREAS_BY_KEY, MANAGER, TRAINING_STATEMENT_VERSION, areas_for, can, roles_of

SERVICE_ERRORS = (backend.BackendUnavailable, backend.BackendError)


def respond(request, full: str, part: str | None, ctx: dict, status: int = 200, trigger: str | None = None):
    """The whole page for a normal request, only the changed piece for one the
    page made itself. `trigger` names an event other live panels listen for,
    so recording stock refreshes the monitor at once, not five seconds later."""
    template = part if (part and is_partial(request)) else full
    resp = render(request, template, ctx, status=status)
    if trigger:
        resp["HX-Trigger"] = trigger
    return resp


def error_text(exc: Exception) -> str:
    if isinstance(exc, backend.BackendError):
        return str(exc.detail)
    return str(exc)


def perms(request, *names) -> dict:
    """{name: bool} for the template, so a form a role cannot use is not drawn.
    The route behind each form checks again; this is presentation only."""
    return {n: can(request.user, n) for n in names}


# ---------------------------------------------------------------------------
@signed_in_only
def home(request):
    allowed = areas_for(request.user)
    if not allowed:
        return render(request, "portal/no_role.html", status=403)
    return redirect(allowed[0].url_name)


@signed_in_only
def status(request):
    """The sidebar, refreshed every 30 seconds. Service-level counts only, the
    same for every role, nothing about any single appliance."""
    return render(request, "portal/_sidebar.html", {"health": service_health()})


#: The training material behind each training gate, kept in docs/ so the
#: printed copy and the on-screen copy are the same file.
TRAINING_GUIDES = {"simulation": "TRAINING_INTERRUPTION_SIMULATOR.md"}


@signed_in_only
def training_guide(request, area_key: str):
    from ..render import briefing_html

    name = TRAINING_GUIDES.get(area_key)
    spec = AREAS_BY_KEY.get(area_key)
    if not name or spec is None:
        raise Http404
    text = (settings.ROOT / "docs" / name).read_text(encoding="utf-8")
    title = text.splitlines()[0].lstrip("# ").strip()
    body = "\n".join(text.splitlines()[1:])
    return render(request, "portal/training_guide.html",
                  {"area": spec, "title": title, "guide": briefing_html(body), "file": f"docs/{name}"})


@signed_in_only
@require_http_methods(["GET", "POST"])
def training(request, area_key: str):
    spec = AREAS_BY_KEY.get(area_key)
    if spec is None or not spec.needs_training:
        raise Http404
    if MANAGER not in roles_of(request.user):
        return redirect(spec.url_name)
    if request.method == "POST":
        if request.POST.get("confirm") != "yes":
            messages.error(request, "Tick the box to confirm, or go back.")
        else:
            TrainingAcknowledgement.objects.get_or_create(
                user=request.user, area=spec.key, statement_version=TRAINING_STATEMENT_VERSION)
            record("training_acknowledged", request=request, target_type="area",
                   target_id=spec.key, detail={"statement_version": TRAINING_STATEMENT_VERSION})
            return redirect(spec.url_name)
    return render(request, "portal/training.html", {"area": spec,
                                                    "version": TRAINING_STATEMENT_VERSION,
                                                    "has_guide": spec.key in TRAINING_GUIDES})


def products() -> dict:
    """The product catalogue from the engine, as the console's picker uses it.
    It changes only when the code does, so one read serves five minutes."""
    try:
        return backend.shared_get("/v1/products", ttl=300) or {}
    except SERVICE_ERRORS:
        return {}


def estate() -> dict:
    """/v1/assets, shared between every panel that needs it in the same few
    seconds. Raises on failure: a panel must say the service did not answer,
    never show an empty estate that is not empty."""
    return backend.shared_get("/v1/assets", ttl=3) or {}
