"""Keep the database roles identical to portal/rbac.py, and audit changes to
accounts and roles however they are made."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db.models.signals import m2m_changed, post_migrate, post_save
from django.dispatch import receiver

from .rbac import PERMISSIONS, ROLE_PERMISSIONS


def sync_roles(**_kwargs) -> dict:
    """Create the three roles and set their permissions exactly. Returns what
    changed, which is written to the audit trail when anything did."""
    from django.contrib.contenttypes.models import ContentType

    from .models import Access

    ct = ContentType.objects.get_for_model(Access, for_concrete_model=False)
    perms = {}
    for codename, name in PERMISSIONS.items():
        perm, _ = Permission.objects.get_or_create(content_type=ct, codename=codename,
                                                   defaults={"name": name})
        perms[codename] = perm
    changes = {}
    for role, wanted in ROLE_PERMISSIONS.items():
        group, created = Group.objects.get_or_create(name=role)
        current = set(group.permissions.values_list("id", flat=True))
        target = {perms[c].id for c in wanted}
        if created or current != target:
            group.permissions.set(target)
            changes[role] = sorted(wanted)
    if changes:
        from audit.service import record
        record("config_changed", target_type="roles", target_id="rbac",
               detail={"roles_resynced": sorted(changes)})
    return changes


@receiver(post_migrate)
def _after_migrate(sender, **kwargs):
    if getattr(sender, "name", "") == "portal":
        sync_roles()


@receiver(m2m_changed, sender=get_user_model().groups.through)
def _role_membership_changed(sender, instance, action, pk_set, **kwargs):
    if action not in {"post_add", "post_remove", "post_clear"}:
        return
    from audit.service import record
    names = sorted(Group.objects.filter(pk__in=pk_set or []).values_list("name", flat=True))
    record("role_changed", target_type="user", target_id=getattr(instance, "pk", ""),
           detail={"change": action.replace("post_", ""), "roles": names,
                   "username": getattr(instance, "username", "")})


@receiver(m2m_changed, sender=Group.permissions.through)
def _group_permissions_changed(sender, instance, action, **kwargs):
    if action in {"post_add", "post_remove", "post_clear"}:
        from audit.service import record
        record("config_changed", target_type="role", target_id=getattr(instance, "name", ""),
               detail={"permissions": action.replace("post_", "")})


@receiver(post_save, sender=get_user_model())
def _user_saved(sender, instance, created, update_fields=None, **kwargs):
    # last_login is touched on every sign-in and is already covered by "login".
    if update_fields and set(update_fields) <= {"last_login"}:
        return
    from audit.service import record
    record("user_created" if created else "user_updated", target_type="user",
           target_id=instance.pk, detail={"username": instance.username,
                                          "is_active": instance.is_active})
