"""POPIA: the notice, what is processed and why, and each person's choices.

Two grounds, kept apart on purpose:

* REQUIRED processing (account, role, sign-in and audit records, signatures,
  training confirmations, action requests) rests on the responsible party's
  legitimate interest and legal duties for vaccine accountability (POPIA
  section 11(1)(c) and (f)). Nobody can use the platform without it, so it is
  not presented as consent: presenting it as consent would be misleading,
  because refusing is not a real option. People are told about it (section 18)
  and confirm they read the notice.
* OPTIONAL processing (email address, staff number) rests on consent alone
  (section 11(1)(a)). It is off unless the person turns it on, it is collected
  from the person directly (section 12), and withdrawing it deletes the value
  at once (section 11(2)(b) and (3)).

Whoever deploys the platform is the responsible party and must confirm these
grounds with their Information Officer. See docs/POPIA.md.
"""
from __future__ import annotations

import re

from django.conf import settings

NOTICE_VERSION = "2026-09-24"

#: What is processed, why, on what ground, and for how long. Shown on the
#: notice and on "My information", and documented in docs/POPIA.md.
REGISTER = [
    {"what": "Username, first and last name, role",
     "why": "To know who may sign in and what they may do; names appear on signatures and training records",
     "ground": "Required: legitimate interest and legal duties (s11(1)(c), (f))",
     "kept": "While the account exists; names can be erased after the account is closed and the retention period ends"},
    {"what": "Password (as a one-way hash) and authenticator secret (encrypted)",
     "why": "To keep the account secure",
     "ground": "Required: security safeguards (s19)",
     "kept": "Until the account is closed"},
    {"what": "Audit trail: what you did, when, from which computer address and browser",
     "why": "Accountability for decisions about vaccine stock; detecting misuse",
     "ground": "Required: legitimate interest and legal duties (s11(1)(c), (f))",
     "kept": "For the retention period your organisation sets (see docs/POPIA.md); it cannot be edited"},
    {"what": "Training confirmations, action requests, signed decisions",
     "why": "To show who was trained, who asked for what and who approved it",
     "ground": "Required: legitimate interest and legal duties (s11(1)(c), (f))",
     "kept": "With the cold chain records they belong to"},
    {"what": "Staff number on certificates (handler, received by), stored scrambled",
     "why": "To tie a delivery to a person without storing a name",
     "ground": "Required: legitimate interest (s11(1)(f)); pseudonymised",
     "kept": "With the certificate"},
    {"what": "Email address",
     "why": "To contact you about your account",
     "ground": "Optional: your consent (s11(1)(a))",
     "kept": "Until you withdraw consent or the account is closed"},
    {"what": "Staff number on your account, stored only as a scrambled value",
     "why": "To match your account to your employer's records",
     "ground": "Optional: your consent (s11(1)(a))",
     "kept": "Until you withdraw consent or the account is closed"},
]

NOT_COLLECTED = ("No patient information is collected. Do not type patient names, ID numbers or "
                 "anyone's health information into any box on the platform.")


def officer() -> dict:
    return {"org": settings.COLDPROOF_ORG_NAME, "name": settings.COLDPROOF_INFO_OFFICER_NAME,
            "email": settings.COLDPROOF_INFO_OFFICER_EMAIL, "phone": settings.COLDPROOF_INFO_OFFICER_PHONE}


def latest(user):
    from .models import PrivacyDecision
    return PrivacyDecision.objects.filter(user=user).first()


def needs_notice(user) -> bool:
    d = latest(user)
    return d is None or not d.acknowledged or d.notice_version != NOTICE_VERSION


# --- guarding free text -------------------------------------------------------------------
_ID = re.compile(r"(?<!\d)(\d{13})(?!\d)")


def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def contains_id_number(text: str) -> bool:
    """A South African ID number (13 digits, valid check digit) in free text."""
    return any(_luhn_ok(m) for m in _ID.findall(text or ""))


ID_MESSAGE = ("This looks like a South African ID number. Do not type ID numbers, patient names or "
              "health information here: the platform does not need them and must not keep them.")
