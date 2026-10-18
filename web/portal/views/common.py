"""Helpers every tab uses, and the pages that belong to no single tab."""
from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from accounts.models import TrainingAcknowledgement
from audit.service import record

from .. import backend
from ..context import service_health
from ..decorators import is_partial, signed_in_only
from ..rbac import (ADMINISTRATOR, AREAS_BY_KEY, CLINICAL, MANAGER, TRAINING_STATEMENT_VERSION,
                    areas_for, can, primary_role, roles_of)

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


#: The training library, all in docs/training/ so the printed copy and the
#: on-screen copy are the same file. slug -> (file, title, roles it is for).
TRAINING_DIR = "docs/training"
TRAINING_DOCS = {
    "manual-clinical-user": ("MANUAL_CLINICAL_USER.md", "User manual: Clinical User",
                             (CLINICAL, MANAGER, ADMINISTRATOR)),
    "manual-manager": ("MANUAL_MANAGER.md", "User manual: Manager", (MANAGER, ADMINISTRATOR)),
    "manual-administrator": ("MANUAL_ADMINISTRATOR.md", "User manual: Administrator", (ADMINISTRATOR,)),
    "training-interruption-simulator": ("TRAINING_INTERRUPTION_SIMULATOR.md",
                                        "Training: Interruption Simulator", (MANAGER, ADMINISTRATOR)),
    "training-dispatch-and-routing": ("TRAINING_DISPATCH_AND_ROUTING.md",
                                      "Training: Dispatch & Routing", (MANAGER, ADMINISTRATOR)),
    "guide-consignment-and-signing": ("GUIDE_CONSIGNMENT_AND_SIGNING.md",
                                      "Guide: sending a consignment and signing for it",
                                      (MANAGER, ADMINISTRATOR)),
}
#: The guide behind each training gate.
TRAINING_GUIDES = {"simulation": "training-interruption-simulator",
                   "dispatch": "training-dispatch-and-routing"}
#: Printable forms, served by exact name only.
TRAINING_FORMS = [
    ("ColdProof_SA_Training_Record_and_Signoff", "Training record and sign-off",
     "One per person: material completed, practice runs, knowledge check, signatures."),
    ("ColdProof_SA_Competency_Checklist", "Competency checklist",
     "The assessor watches each task being done on the platform, per role."),
    ("ColdProof_SA_Training_Attendance_Register", "Training attendance register",
     "One per session; everyone present signs."),
    ("ColdProof_SA_Action_Request_Form", "Action request form (paper)",
     "Only when the platform is down. Protect the stock first, then fill it in; enter it on the platform later."),
]


@signed_in_only
@require_GET
def help_index(request):
    role = primary_role(request.user)
    docs = [{"slug": k, "title": t, "file": f"{TRAINING_DIR}/{f}", "mine": role in roles}
            for k, (f, t, roles) in TRAINING_DOCS.items()]
    return render(request, "portal/help.html", {
        "mine": [d for d in docs if d["mine"]], "other": [d for d in docs if not d["mine"]],
        "forms": TRAINING_FORMS, "role": role})


@signed_in_only
@require_GET
def help_doc(request, slug: str):
    from ..render import briefing_html

    entry = TRAINING_DOCS.get(slug)
    if entry is None:
        raise Http404
    name, title, _roles = entry
    text = (settings.ROOT / TRAINING_DIR / name).read_text(encoding="utf-8")
    body = "\n".join(text.splitlines()[1:])
    return render(request, "portal/training_guide.html",
                  {"title": title, "guide": briefing_html(body), "file": f"{TRAINING_DIR}/{name}"})


@signed_in_only
@require_GET
def help_form(request, name: str, ext: str):
    if ext not in ("docx", "pdf") or name not in {f[0] for f in TRAINING_FORMS}:
        raise Http404
    path = settings.ROOT / TRAINING_DIR / "forms" / f"{name}.{ext}"
    if not path.exists():
        raise Http404
    record("export", request=request, target_type="training_form", target_id=f"{name}.{ext}")
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name)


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
                                                    "guide_slug": TRAINING_GUIDES.get(spec.key)})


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
