"""Per-user security state that Django's User does not carry."""
from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="coldproof_profile")
    #: Salted one-way handle of a staff number, the same pseudonymisation the
    #: custody record uses for handlers. The staff number itself is never kept.
    staff_ref_hash = models.CharField(max_length=32, blank=True)
    failed_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    #: Second-factor secret, Fernet-encrypted with COLDPROOF_FIELD_KEY.
    totp_secret_enc = models.TextField(blank=True)
    totp_confirmed = models.BooleanField(default=False)
    #: Last accepted time step, so one code cannot be used twice.
    totp_last_step = models.BigIntegerField(default=0)
    must_change_password = models.BooleanField(default=True)
    #: The facility this person manages, set by an Administrator. A Manager
    #: whose home facility is a consignment's destination is "the receiving
    #: facility manager" and is the only person who can sign its delivery.
    #: Blank for everyone else. Must be inside the configured city.
    home_facility_id = models.CharField(max_length=64, blank=True, default="")

    def is_locked(self) -> bool:
        return bool(self.locked_until and self.locked_until > timezone.now())

    def __str__(self) -> str:  # pragma: no cover - display only
        return f"Profile({self.user_id})"


class TrainingAcknowledgement(models.Model):
    """A Manager's recorded confirmation that they are trained for an area.

    The platform cannot know whether training happened. What it can do is make
    the user state it, once per statement version, and keep that statement
    with a timestamp, so the question "was this person cleared to plan a
    dispatch" has a recorded answer instead of an assumption.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                             related_name="training_acknowledgements")
    area = models.CharField(max_length=32)
    statement_version = models.CharField(max_length=32)
    acknowledged_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["user", "area", "statement_version"], name="one_ack_per_version")]


class PrivacyDecision(models.Model):
    """One entry in a person's privacy history, never edited.

    POPIA asks that a responsible party can show the data subject was told
    (section 18) and, where consent is the ground, that consent was given
    voluntarily and can be withdrawn (sections 11(1)(a) and 11(2)(b)). Each
    time someone reads the notice or changes an optional consent, a new row is
    written, so the history answers "what had this person agreed to on that
    date" without trusting anyone's memory.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                             related_name="privacy_decisions")
    notice_version = models.CharField(max_length=32)
    #: The person confirmed they read the notice for the required processing.
    acknowledged = models.BooleanField(default=False)
    #: Optional processing, each on consent alone.
    consent_email = models.BooleanField(default=False)
    consent_staff_number = models.BooleanField(default=False)
    decided_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-decided_at", "-id"]
