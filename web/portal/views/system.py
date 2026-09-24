"""System: what the platform and the service have actually loaded.

Answers "did my key get picked up?" without anyone opening a terminal. No
secret is ever shown: the service reports a key by its last four characters
and length, and the platform only says whether each of its own keys is set.
"""
from __future__ import annotations

import os

from django.conf import settings
from django.shortcuts import render
from django.views.decorators.http import require_GET

from audit.service import record

from .. import backend
from ..decorators import area
from .common import SERVICE_ERRORS, error_text

PLATFORM_KEYS = [
    ("COLDPROOF_WEB_SECRET_KEY", "Signs sessions and form tokens"),
    ("COLDPROOF_SERVICE_TOKEN", "Lets the platform (and tools) call the service"),
    ("COLDPROOF_INGEST_TOKEN", "Lets probes and the MQTT bridge post readings"),
    ("COLDPROOF_AUDIT_KEY", "Signs every audit-trail entry"),
    ("COLDPROOF_FIELD_KEY", "Encrypts authenticator secrets in the database"),
    ("COLDPROOF_SIGNING_KEY", "Seals custody certificates at the depot (read by the service)"),
]


@area("system")
@require_GET
def system(request):
    probe = request.GET.get("probe") == "1"
    ctx: dict = {"probe": probe}
    try:
        ctx["health"] = backend.get("/health")
        ctx["creds"] = backend.get("/v1/system/credentials", probe=probe)
    except SERVICE_ERRORS as exc:
        ctx["service_error"] = error_text(exc)
    if probe:
        record("config_changed", request=request, target_type="system", target_id="credentials",
               detail={"checked": "provider keys tested with one real call each"})
    ctx["platform_keys"] = [(n, why, bool(os.environ.get(n, "").strip())) for n, why in PLATFORM_KEYS]
    ctx["receiver_keys"] = sorted(k[len("COLDPROOF_RECEIVER_KEY_"):] for k in os.environ
                                  if k.startswith("COLDPROOF_RECEIVER_KEY_") and os.environ[k].strip())
    db = settings.DATABASES["default"]
    ctx["platform"] = {
        "env_file": str(settings.ROOT / ".env"),
        "credentials_file": str(settings.ROOT / "conf" / "local" / "credentials.yml"),
        "db": f"{db['ENGINE'].rsplit('.', 1)[-1]}: {db['NAME']}",
        "backend": settings.COLDPROOF_BACKEND_URL, "hosts": ", ".join(settings.ALLOWED_HOSTS),
        "https": settings.HTTPS, "idle": settings.SESSION_COOKIE_AGE // 60,
        "absolute": settings.COLDPROOF_SESSION_ABSOLUTE_S // 3600,
        "lockout": f"{settings.COLDPROOF_LOCKOUT_THRESHOLD} failures, {settings.COLDPROOF_LOCKOUT_MINUTES} min",
        "rate": f"{settings.COLDPROOF_LOGIN_RATE} attempts per {settings.COLDPROOF_LOGIN_RATE_WINDOW_S // 60} min",
    }
    return render(request, "portal/system.html", ctx)
