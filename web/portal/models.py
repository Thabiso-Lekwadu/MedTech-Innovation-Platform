"""The platform's permissions live on this table-less model so Django can
attach them to a content type. The rows are created from portal/rbac.py."""
from django.db import models

from .rbac import PERMISSIONS


class Access(models.Model):
    class Meta:
        managed = False
        default_permissions = ()
        permissions = sorted(PERMISSIONS.items())
