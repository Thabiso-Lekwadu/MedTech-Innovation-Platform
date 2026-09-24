"""Erase a person's personal information when it may no longer be kept.

    uv run python web/manage.py erase_personal_data <username> --reason "left 2026-03; retention ended"

POPIA s14 (retention) and s24 (deletion). What it does:

* deactivates the account, so nobody can sign in with it;
* blanks first name, last name and email, removes the scrambled staff number,
  the authenticator secret and the password;
* records the erasure in the audit trail, and writes a closing privacy
  decision with every consent withdrawn.

What it keeps, and why: the username stays as a pseudonym, because the audit
trail, signed action requests and training confirmations refer to it. Those
records are append-only evidence the organisation must keep for accountability
(s14(1)(b)); after the erasure they no longer carry a name, only the username.
Choose usernames that are not names (for example staff initials plus a number)
if you want that pseudonym to reveal nothing on its own.
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import PrivacyDecision, Profile
from accounts.privacy import NOTICE_VERSION
from audit.service import record


class Command(BaseCommand):
    help = "Erase a person's personal information (names, email, staff number, secrets) and deactivate the account."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--reason", required=True, help="Why, for the audit trail.")
        parser.add_argument("--yes", action="store_true", help="Do not ask for confirmation.")

    def handle(self, *args, **opts):
        User = get_user_model()
        try:
            user = User.objects.get(username=opts["username"])
        except User.DoesNotExist:
            raise CommandError(f"No user '{opts['username']}'.")
        if not opts["yes"]:
            answer = input(f"Erase the personal information of {user.username}? This cannot be undone. Type yes: ")
            if answer.strip().lower() != "yes":
                raise CommandError("Not erased.")
        with transaction.atomic():
            user.first_name = user.last_name = user.email = ""
            user.is_active = False
            user.set_unusable_password()
            user.save()
            profile, _ = Profile.objects.get_or_create(user=user)
            profile.staff_ref_hash = ""
            profile.totp_secret_enc = ""
            profile.totp_confirmed = False
            profile.save()
            PrivacyDecision.objects.create(user=user, notice_version=NOTICE_VERSION, acknowledged=False,
                                           consent_email=False, consent_staff_number=False)
        record("personal_data_erased", target_type="user", target_id=user.pk,
               detail={"username": user.username, "reason": opts["reason"][:200]})
        self.stdout.write(self.style.SUCCESS(
            f"Erased the personal information of {user.username}. The account is deactivated; "
            "the username remains in the audit trail as a pseudonym."))
