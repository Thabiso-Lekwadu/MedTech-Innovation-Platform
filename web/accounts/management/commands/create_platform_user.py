"""Create a platform account from the command line (the first Administrator).

    uv run python web/manage.py create_platform_user thabiso --role Administrator

Prints a temporary password once. The person must change it at first sign-in,
and Managers and Administrators set up an authenticator app then as well.
Refuses to make superusers: the platform does not recognise them.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import Profile
from accounts.security import generate_temporary_password
from audit.service import record
from portal.rbac import ROLES
from portal.signals import sync_roles


class Command(BaseCommand):
    help = "Create a ColdProof SA platform user with a role and a one-time password."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--role", required=True, choices=ROLES)
        parser.add_argument("--first-name", default="")
        parser.add_argument("--last-name", default="")

    def handle(self, *args, **opts):
        User = get_user_model()
        if User.objects.filter(username__iexact=opts["username"]).exists():
            raise CommandError("That username already exists.")
        sync_roles()
        temp = generate_temporary_password()
        with transaction.atomic():
            user = User.objects.create_user(username=opts["username"], password=temp,
                                            first_name=opts["first_name"],
                                            last_name=opts["last_name"])
            Profile.objects.create(user=user, must_change_password=True)
            user.groups.set([Group.objects.get(name=opts["role"])])
            record("config_changed", target_type="user", target_id=user.pk,
                   detail={"via": "command line", "username": user.username,
                           "role": opts["role"]})
        self.stdout.write(f"Created {user.username} ({opts['role']}).")
        self.stdout.write(f"Temporary password (shown once): {temp}")
        self.stdout.write("It must be changed at first sign-in.")
