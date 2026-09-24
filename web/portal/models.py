"""The platform's permissions live on this table-less model so Django can
attach them to a content type. The rows are created from portal/rbac.py."""
from django.db import models

from .rbac import PERMISSIONS


class Access(models.Model):
    class Meta:
        managed = False
        default_permissions = ()
        permissions = sorted(PERMISSIONS.items())


# ---------------------------------------------------------------------------
# Action requests: the paper trail between a recommendation and what was done.
# ---------------------------------------------------------------------------
class ActionRequest(models.Model):
    """One request to act on an appliance or its stock, with its sign-off.

    Two kinds, set by the action chosen (portal/actions_policy.py):

    * protective: done at once to protect the stock (move it to a cooler box,
      quarantine it). Never waits for approval; recorded, then reviewed and
      signed by a Manager afterwards.
    * executive: a decision about the stock or the appliance (discard,
      release, transfer, return, take out of service). Needs a Manager's
      signed approval BEFORE it is carried out.

    The request's content is hashed when it is submitted, and each signature
    covers that hash, so a request cannot be changed after it was signed.
    """

    STATUS = [
        ("submitted", "Awaiting approval"),
        ("approved", "Approved, not yet carried out"),
        ("rejected", "Rejected"),
        ("completed", "Carried out"),
        ("done_pending_review", "Done, awaiting review"),
        ("reviewed", "Done and reviewed"),
        ("cancelled", "Cancelled"),
    ]

    ref = models.CharField(max_length=20, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    requested_by = models.ForeignKey("auth.User", on_delete=models.PROTECT, related_name="+")
    asset_id = models.CharField(max_length=64)
    facility_id = models.CharField(max_length=64, blank=True)
    batch_id = models.CharField(max_length=64, blank=True)
    action = models.CharField(max_length=40)
    kind = models.CharField(max_length=12)            # protective | executive
    doses = models.PositiveIntegerField(null=True, blank=True)
    destination = models.CharField(max_length=120, blank=True)
    urgency = models.CharField(max_length=12, default="routine")
    engine_recommendation = models.TextField(blank=True)
    observations = models.TextField()
    snapshot = models.JSONField(default=dict)          # what the monitor showed at submission
    content_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=24, choices=STATUS)

    decided_by = models.ForeignKey("auth.User", on_delete=models.PROTECT, null=True,
                                   blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(blank=True)
    decision_signature = models.CharField(max_length=64, blank=True)

    completed_by = models.ForeignKey("auth.User", on_delete=models.PROTECT, null=True,
                                     blank=True, related_name="+")
    completed_at = models.DateTimeField(null=True, blank=True)
    outcome_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        default_permissions = ()

    def __str__(self) -> str:
        return self.ref
