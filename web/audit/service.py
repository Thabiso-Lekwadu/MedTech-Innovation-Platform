"""Writing to and verifying the audit trail."""
from __future__ import annotations

import hashlib
import hmac
import logging
import threading
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from coldproof_sa.lib.custody_record import GENESIS, _digest

from .models import AuditEvent

logger = logging.getLogger("coldproof.audit")
_append_lock = threading.Lock()
_current = threading.local()


class CurrentRequestMiddleware:
    """Remembers the request being served on this thread, so events written
    from model signals (a user created, a role changed) name the person who
    did it instead of appearing as done by nobody."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        _current.request = request
        try:
            return self.get_response(request)
        finally:
            _current.request = None

#: Actions the platform records. A fixed vocabulary keeps the trail searchable
#: and stops free text drifting into it.
ACTIONS = frozenset({
    "login", "login_failed", "logout", "account_locked", "session_expired",
    "mfa_enrolled", "mfa_verified", "mfa_failed", "mfa_reset",
    "password_changed", "password_reset", "access_denied", "training_acknowledged",
    # Opening a page that shows other people's personal information. Ordinary
    # navigation is not recorded; "view" is kept only so entries written
    # before that change still read back.
    "personal_data_accessed", "view",
    "advisory_requested", "export", "user_created", "user_updated",
    "role_changed", "user_unlocked", "user_deactivated", "user_reactivated",
    "config_changed", "chain_verified", "reference_place_set", "home_facility_set",
    # Actions on the cold chain itself, one per thing a person can change.
    "appliance_registered", "appliance_decommissioned", "appliance_purged",
    "appliance_restored", "demo_estate_loaded", "stock_in", "stock_out",
    "room_sensor_registered",
    "simulator_started", "simulator_stopped", "simulator_event",
    "simulation_run", "twin_calibrated", "trip_evaluated", "departure_plan_ranked",
    "consignment_created", "consignment_event", "consignment_sealed",
    "consignment_confirmed", "consignment_verified", "validation_run",
    "consignment_vehicle_assigned", "consignment_risk_recorded",
    # The breakdown prediction model and its labels.
    "breakdown_recorded", "breakdown_restored", "breakdown_predicted",
    "ml_retrain_requested", "ml_model_promoted",
    # Action requests: recommendation -> request -> signed decision -> done.
    "action_requested", "action_recorded", "action_approved", "action_rejected",
    "action_reviewed", "action_completed", "action_cancelled", "action_signature_failed",
    # POPIA: notice, consent, access and erasure.
    "privacy_acknowledged", "consent_given", "consent_withdrawn", "personal_data_exported",
    "personal_data_erased",
})


def _mac(entry_hash: str) -> str:
    key = settings.COLDPROOF_AUDIT_KEY.encode("utf-8")
    return hmac.new(key, entry_hash.encode("ascii"), hashlib.sha256).hexdigest()


def client_ip(request) -> str | None:
    if request is None:
        return None
    if getattr(settings, "COLDPROOF_TRUST_PROXY", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            # The proxy appends the address it saw; anything to the left of
            # that was written by the client and can be anything.
            return forwarded.split(",")[-1].strip() or None
    return request.META.get("REMOTE_ADDR") or None


def _clean_detail(detail: dict | None) -> dict:
    """Detail is for identifiers and small facts. Anything that looks like a
    credential is dropped rather than trusted to the caller."""
    out: dict[str, Any] = {}
    for key, value in (detail or {}).items():
        if any(s in key.lower() for s in ("password", "secret", "token", "code", "key")):
            continue
        if isinstance(value, (str, int, bool)) or value is None:
            out[str(key)] = value if not isinstance(value, str) else value[:300]
        elif isinstance(value, float):
            out[str(key)] = round(value, 6)
        elif isinstance(value, (list, tuple)):
            out[str(key)] = [str(v)[:100] for v in value][:50]
        else:
            out[str(key)] = str(value)[:300]
    return out


def record(action: str, *, request=None, user=None, outcome: str = "success",
           target_type: str = "", target_id: str = "", detail: dict | None = None,
           username: str | None = None) -> AuditEvent:
    """Append one event. Never silently drops: a failure to write raises.

    A platform that carries on serving when it cannot record who did what has
    lost the accountability POPIA asks for, so the request fails instead.
    """
    if action not in ACTIONS:
        raise ValueError(f"Unknown audit action {action!r}")
    from portal.rbac import primary_role

    if request is None and user is None:
        request = getattr(_current, "request", None)
    if user is None and request is not None:
        user = getattr(request, "user", None)
    authenticated = bool(user is not None and getattr(user, "is_authenticated", False))
    fields = dict(
        actor_id=user.pk if authenticated else None,
        actor_username=(user.get_username() if authenticated else (username or ""))[:150],
        actor_role=primary_role(user) if authenticated else "",
        action=action,
        outcome=outcome,
        target_type=target_type[:40],
        target_id=str(target_id)[:128],
        ip=client_ip(request),
        user_agent=(request.META.get("HTTP_USER_AGENT", "") if request is not None else "")[:200],
        detail=_clean_detail(detail),
    )
    for attempt in range(5):
        try:
            with _append_lock, transaction.atomic():
                head = AuditEvent.objects.order_by("-seq").only("seq", "entry_hash").first()
                event = AuditEvent(seq=(head.seq + 1) if head else 1, ts=timezone.now(),
                                   prev_hash=head.entry_hash if head else GENESIS, **fields)
                event.entry_hash = _digest(event.prev_hash, event.payload())
                event.entry_mac = _mac(event.entry_hash)
                event.save()
            break
        except IntegrityError:
            # Another process took the same sequence number first. Re-read the
            # head and chain onto it.
            if attempt == 4:
                raise
    logger.info("audit", extra={"audit": {"seq": event.seq, "action": action,
                                          "outcome": outcome, "actor": fields["actor_username"],
                                          "target": f"{target_type}:{target_id}"}})
    return event


def verify_chain() -> dict:
    """Walk the whole trail and report the first place it does not hold.

    Checks, per entry: the sequence has no gap (a deleted row), the entry points
    at its predecessor's hash (a reordered or inserted row), its hash matches its
    content (an edited row), and its MAC matches its hash (a rebuilt chain).
    """
    expected_prev = GENESIS
    expected_seq = 1
    count = 0
    for event in AuditEvent.objects.order_by("seq").iterator():
        problem = None
        if event.seq != expected_seq:
            problem = f"sequence jumps from {expected_seq - 1} to {event.seq} (row(s) removed)"
        elif event.prev_hash != expected_prev:
            problem = "does not point at the previous entry"
        elif _digest(event.prev_hash, event.payload()) != event.entry_hash:
            problem = "content does not match its hash (edited)"
        elif not hmac.compare_digest(_mac(event.entry_hash), event.entry_mac):
            problem = "signature does not match (chain rebuilt without the key)"
        if problem:
            return {"ok": False, "entries": count, "first_bad_seq": event.seq,
                    "reason": problem, "head_hash": expected_prev}
        expected_prev = event.entry_hash
        expected_seq += 1
        count += 1
    return {"ok": True, "entries": count, "first_bad_seq": None, "reason": None,
            "head_hash": expected_prev}
