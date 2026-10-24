"""Audit trail and user management: the two tabs the Streamlit console never had."""
from __future__ import annotations

import csv
import datetime
import json

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.http import StreamingHttpResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import Profile
from accounts.security import generate_temporary_password
from audit.models import AuditEvent
from audit.describe import describe
from audit.service import record, verify_chain

from ..decorators import area, record_personal_access
from ..rbac import ROLES, primary_role


# --- Audit trail --------------------------------------------------------------------------------
PAGE = 100


#: Entries the platform wrote before it stopped recording page navigation.
#: They stay in the chain (it is append-only, and removing them would break
#: it) but are hidden unless asked for: they are not evidence of anything.
NAVIGATION_ACTIONS = ("view",)


def _filtered(request):
    qs = AuditEvent.objects.all()
    f = {"action": request.GET.get("action", ""), "user": request.GET.get("user", "")[:150],
         "outcome": request.GET.get("outcome", ""), "since": request.GET.get("since", ""),
         "until": request.GET.get("until", ""), "q": request.GET.get("q", "")[:100],
         "nav": "1" if request.GET.get("nav") == "1" else ""}
    if f["action"]:
        qs = qs.filter(action=f["action"])
    elif not f["nav"]:
        qs = qs.exclude(action__in=NAVIGATION_ACTIONS)
    if f["user"]:
        qs = qs.filter(actor_username=f["user"])
    if f["outcome"] in ("success", "failure", "denied"):
        qs = qs.filter(outcome=f["outcome"])
    if f["q"]:
        qs = qs.filter(target_id__icontains=f["q"])
    for key, op in (("since", "ts__date__gte"), ("until", "ts__date__lte")):
        try:
            if f[key]:
                qs = qs.filter(**{op: datetime.date.fromisoformat(f[key])})
        except ValueError:
            f[key] = ""
    return qs, f


@area("audit")
def audit(request):
    qs, f = _filtered(request)
    # The trail names people, their addresses and what they did, so reading it
    # is itself an access to personal information. A new search is a new
    # access; turning a page of the same search is not.
    searched = {k: v for k, v in f.items() if v}
    record_personal_access(request, "audit", "the audit trail: people, their actions and addresses",
                           detail=searched, fingerprint=repr(sorted(searched.items())))
    verification = None
    if request.GET.get("verify") == "1":
        verification = verify_chain()
        record("chain_verified", request=request, outcome="success" if verification["ok"]
               else "failure", detail={"entries": verification["entries"],
                                       "first_bad_seq": verification["first_bad_seq"]})
    try:
        page = max(1, int(request.GET.get("page", "1")[:9]))
    except ValueError:
        page = 1
    total = qs.count()
    page = min(page, max(1, -(-total // PAGE)))
    events = list(qs[(page - 1) * PAGE: page * PAGE])
    rows = [{"e": e, "sentence": describe(e)} for e in events]
    since_day = timezone.now() - datetime.timedelta(days=1)
    return render(request, "portal/audit.html", {
        "rows": rows, "verification": verification, "f": f, "page": page, "total": total,
        "has_next": page * PAGE < total, "has_prev": page > 1,
        "users": sorted(AuditEvent.objects.exclude(actor_username="").values_list(
            "actor_username", flat=True).distinct()),
        "actions": sorted(AuditEvent.objects.values_list("action", flat=True).distinct()),
        "last_24h": AuditEvent.objects.filter(ts__gte=since_day).count(),
        "refused_24h": AuditEvent.objects.filter(ts__gte=since_day, outcome__in=["denied", "failure"]).count(),
        "entries": AuditEvent.objects.count(),
        "navigation_hidden": 0 if (f["nav"] or f["action"]) else
        AuditEvent.objects.filter(action__in=NAVIGATION_ACTIONS).count(),
    })


class _Echo:
    def write(self, value):
        return value


@area("audit")
def audit_export(request):
    qs, f = _filtered(request)
    record("export", request=request, target_type="audit", target_id="csv",
           detail={k: v for k, v in f.items() if v})
    writer = csv.writer(_Echo())
    fields = ["seq", "ts", "actor_username", "actor_role", "action", "outcome",
              "target_type", "target_id", "ip", "user_agent", "prev_hash", "entry_hash", "entry_mac"]

    def rows():
        yield writer.writerow(["what_happened"] + fields + ["detail_json"])
        for e in qs.order_by("seq").iterator():
            yield writer.writerow([_csv_safe(describe(e))] + [_csv_safe(getattr(e, x)) for x in fields]
                                  + [_csv_safe(json.dumps(e.detail or {}, sort_keys=True))])

    stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    resp = StreamingHttpResponse(rows(), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="coldproof-audit-{stamp}.csv"'
    return resp


def _csv_safe(value):
    """Stop a spreadsheet treating a cell as a formula (CSV injection)."""
    from ..csvsafe import csv_safe
    return csv_safe(value)


# --- User management ---------------------------------------------------------------------------
class NewUserForm(forms.Form):
    username = forms.RegexField(regex=r"^[A-Za-z0-9_.\-]{3,150}$", max_length=150,
                                help_text="Letters, digits, dot, dash and underscore.")
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)
    role = forms.ChoiceField(choices=[(r, r) for r in ROLES])
    # No email or staff number here: they are optional, on consent, and POPIA
    # s12 asks that they come from the person directly. Each user adds them
    # on "My information" if they choose to.

    def clean_username(self):
        name = self.cleaned_data["username"]
        if get_user_model().objects.filter(username__iexact=name).exists():
            raise forms.ValidationError("That username is taken.")
        return name


@area("users", personal_data="staff accounts: names, roles, home facilities, "
                             "privacy decisions and sign-in status")
@require_http_methods(["GET", "POST"])
def users(request):
    User = get_user_model()
    form = NewUserForm(request.POST or None)
    issued = None
    if request.method == "POST" and form.is_valid():
        temp = generate_temporary_password()
        with transaction.atomic():
            u = User.objects.create_user(
                username=form.cleaned_data["username"], password=temp,
                first_name=form.cleaned_data["first_name"],
                last_name=form.cleaned_data["last_name"])
            Profile.objects.create(user=u, must_change_password=True)
            u.groups.set([Group.objects.get(name=form.cleaned_data["role"])])
        issued = {"username": u.username, "password": temp}
        form = NewUserForm()
    if issued is None:
        # Shown once: popped from the session the first time the page renders.
        issued = request.session.pop("cp_issued_password", None)
    people = []
    for u in User.objects.order_by("username").prefetch_related("groups"):
        prof = Profile.objects.filter(user=u).first()
        pd = u.privacy_decisions.first()
        people.append({"u": u, "role": primary_role(u) or "(none)", "privacy": pd,
                       "home": (prof.home_facility_id if prof else ""),
                       "locked": bool(prof and prof.is_locked()),
                       "mfa": bool(prof and prof.totp_confirmed), "superuser": u.is_superuser})
    from .dispatch import _facility_list
    return render(request, "portal/users.html", {"form": form, "people": people,
                                                 "issued": issued, "roles": ROLES,
                                                 "all_facilities": _facility_list()})


@area("users")
@require_POST
def user_action(request, user_id: int):
    User = get_user_model()
    target = get_object_or_404(User, pk=user_id)
    op = request.POST.get("op", "")
    if target.pk == request.user.pk and op in {"deactivate", "role", "new_password"}:
        messages.error(request, "You cannot deactivate, change the role of, or issue a temporary "
                                "password for your own account. Use Change password instead.")
        return redirect("portal:users")
    profile, _ = Profile.objects.get_or_create(user=target)
    if op == "role":
        role = request.POST.get("role", "")
        if role not in ROLES:
            messages.error(request, "Unknown role.")
        else:
            target.groups.set([Group.objects.get(name=role)])
            messages.success(request, f"{target.username} is now {role}.")
    elif op == "new_password":
        # A new temporary password, shown once to the administrator, that the
        # person must change at their next sign-in. The administrator never
        # learns the password the person goes on to use.
        temp = generate_temporary_password()
        target.set_password(temp)
        target.save(update_fields=["password"])
        profile.must_change_password = True
        profile.failed_attempts = 0
        profile.locked_until = None
        profile.save(update_fields=["must_change_password", "failed_attempts", "locked_until"])
        record("password_reset", request=request, target_type="user", target_id=target.pk,
               detail={"username": target.username})
        request.session["cp_issued_password"] = {"username": target.username, "password": temp,
                                                  "reset": True}
    elif op == "unlock":
        profile.failed_attempts = 0
        profile.locked_until = None
        profile.save(update_fields=["failed_attempts", "locked_until"])
        record("user_unlocked", request=request, target_type="user", target_id=target.pk)
        messages.success(request, f"{target.username} unlocked.")
    elif op == "reset_mfa":
        profile.totp_secret_enc = ""
        profile.totp_confirmed = False
        profile.totp_last_step = 0
        profile.save(update_fields=["totp_secret_enc", "totp_confirmed", "totp_last_step"])
        record("mfa_reset", request=request, target_type="user", target_id=target.pk)
        messages.success(request, f"{target.username} will set up a new authenticator at next sign-in.")
    elif op == "home_facility":
        # Which facility this person manages: any registered facility. A
        # Manager of another hospital who signs for deliveries sent from here
        # has an account here with that hospital as their home facility.
        fid = request.POST.get("home_facility_id", "").strip()
        from .dispatch import FAC_ID, _facility_list
        known = {f["facility_id"] for f in _facility_list()}
        if fid and (not FAC_ID.match(fid) or fid not in known):
            messages.error(request, "Choose a registered facility (type its id or pick it from the list).")
        else:
            before = profile.home_facility_id
            profile.home_facility_id = fid
            profile.save(update_fields=["home_facility_id"])
            record("home_facility_set", request=request, target_type="user", target_id=target.pk,
                   detail={"username": target.username, "facility": fid or "(none)",
                           "previous": before or "(none)"})
            messages.success(request, f"{target.username} now manages {fid}." if fid
                             else f"{target.username} no longer has a home facility.")
    elif op in {"deactivate", "reactivate"}:
        target.is_active = op == "reactivate"
        target.save(update_fields=["is_active"])
        record("user_deactivated" if op == "deactivate" else "user_reactivated",
               request=request, target_type="user", target_id=target.pk)
        messages.success(request, f"{target.username} {op}d.")
    else:
        messages.error(request, "Unknown action.")
    return redirect("portal:users")
