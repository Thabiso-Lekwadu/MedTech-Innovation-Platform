"""The platform audit trail: append-only and hash-chained.

It uses the same construction as the consignment custody record
(src/coldproof_sa/lib/custody_record.py), and the same digest function, so the
project has one integrity mechanism rather than two:

    entry_hash = SHA-256(prev_hash || canonical_json(payload))

Two things are added for a log that people, not devices, write to:

* every entry also carries an HMAC-SHA256 of its hash under COLDPROOF_AUDIT_KEY.
  A chain alone proves order and completeness, but someone able to write to the
  database could edit a row and recompute every hash after it. They cannot
  recompute the MACs without the key, which is not stored in the database.
* rows cannot be updated or deleted: the model refuses, and database triggers
  (migration 0002) refuse again for anything that bypasses the model.

What this does not do, stated so it is not mistaken for a stronger claim: a
person holding both the database and the audit key can still rewrite history.
Anchoring the head hash somewhere they cannot reach (a printed daily digest, a
second system) is the next step and is named in docs/PLATFORM.md.
"""
from __future__ import annotations

from django.db import models


class AppendOnlyError(RuntimeError):
    pass


class AuditQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("The audit trail is append-only; rows cannot be updated.")

    def delete(self):
        raise AppendOnlyError("The audit trail is append-only; rows cannot be deleted.")


class AuditEvent(models.Model):
    OUTCOMES = [("success", "success"), ("failure", "failure"), ("denied", "denied")]

    seq = models.PositiveBigIntegerField(unique=True)
    ts = models.DateTimeField(db_index=True)
    actor_id = models.BigIntegerField(null=True, blank=True)
    actor_username = models.CharField(max_length=150, blank=True)
    actor_role = models.CharField(max_length=40, blank=True)
    action = models.CharField(max_length=64, db_index=True)
    outcome = models.CharField(max_length=16, choices=OUTCOMES, default="success")
    target_type = models.CharField(max_length=40, blank=True)
    target_id = models.CharField(max_length=128, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=200, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    prev_hash = models.CharField(max_length=64)
    entry_hash = models.CharField(max_length=64, unique=True)
    entry_mac = models.CharField(max_length=64)

    objects = AuditQuerySet.as_manager()

    class Meta:
        ordering = ["-seq"]

    def save(self, *args, **kwargs):
        if self.pk is not None and not self._state.adding:
            raise AppendOnlyError("The audit trail is append-only; rows cannot be updated.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("The audit trail is append-only; rows cannot be deleted.")

    def payload(self) -> dict:
        """Exactly the fields the hash covers, in a stable, JSON-safe form."""
        return {
            "seq": int(self.seq),
            "ts": self.ts.isoformat(),
            "actor_id": self.actor_id,
            "actor_username": self.actor_username,
            "actor_role": self.actor_role,
            "action": self.action,
            "outcome": self.outcome,
            "target_type": self.target_type,
            "target_id": self.target_id,
            "ip": self.ip,
            "user_agent": self.user_agent,
            "detail": self.detail or {},
        }

    def __str__(self) -> str:  # pragma: no cover - display only
        return f"#{self.seq} {self.action} {self.actor_username} {self.outcome}"
