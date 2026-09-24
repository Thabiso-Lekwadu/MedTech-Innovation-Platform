"""The "My information" copy, as a PDF a person can read (POPIA s23).

A data subject asked for a copy of what is held about them should get
something they can open and understand, not a JSON file. This uses the
project's own dependency-free PDF writer (src/coldproof_sa/lib/pdf.py), the
same one that prints custody certificates, so it works on a clinic computer
with nothing extra installed.
"""

from __future__ import annotations

from datetime import datetime

from django.utils import timezone

from coldproof_sa.lib.pdf import Document, Layout

RECENT_AUDIT = 200

_CONSENT = {True: "Yes, given", False: "No"}


def _when(value) -> str:
    if not value:
        return "never"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.strftime("%d %b %Y, %H:%M")


def build(data: dict, org: str, officer: dict, events: list) -> bytes:
    """`data` is views._my_data(user); `events` are (when, sentence, outcome)
    for the most recent audit entries, already written out as sentences."""
    acct = data["account"]
    doc = Document(title=f"My information: {acct['username']}")

    def head(lay: Layout) -> None:
        lay.page.text(lay.margin, lay.doc.size[1] - 34,
                      "ColdProof SA  |  Personal information held about "
                      + acct["username"], "Helvetica", 7.5, 0.45)
        lay.page.text_right(lay.right, lay.doc.size[1] - 34,
                            "Page %d" % len(lay.doc.pages), "Helvetica", 7.5, 0.45)

    lay = Layout(doc, on_new_page=head)
    lay.gap(6)
    lay.y -= 18
    lay.page.text(lay.margin, lay.y, "My information", "Helvetica-Bold", 18)
    lay.gap(6)
    lay.para(f"A copy of the personal information the ColdProof SA platform keeps "
             f"about you, produced {_when(timezone.now())} on request under "
             f"section 23 of the Protection of Personal Information Act.",
             grey=0.25)
    lay.field("Responsible party", org or "not configured")
    lay.field("Information Officer", ", ".join(
        v for v in (officer.get("name"), officer.get("email"), officer.get("phone")) if v)
        or "not configured")

    lay.heading("Your account")
    name = f"{acct.get('first_name', '')} {acct.get('last_name', '')}".strip()
    lay.field("Username", acct["username"])
    lay.field("Name", name or "not given")
    lay.field("Role", ", ".join(acct.get("roles") or []) or "none")
    lay.field("Email", acct.get("email") or "none kept")
    lay.field("Staff number", acct.get("staff_number_stored", "no"))
    lay.field("Authenticator app", "set up" if acct.get("authenticator_set_up") else "not set up")
    lay.field("Account active", "yes" if acct.get("active") else "no")
    lay.field("Account created", _when(acct.get("date_joined")))
    lay.field("Last sign-in", _when(acct.get("last_login")))

    lay.heading("Your privacy choices")
    decisions = data.get("privacy_decisions") or []
    if not decisions:
        lay.para("None recorded.")
    else:
        widths = [110, 70, 92, 92, lay.width - 364]
        lay.row(["When", "Notice", "Email kept", "Staff no. kept", "Notice confirmed"],
                widths, font="Helvetica-Bold", shade=True)
        for d in decisions:
            lay.row([_when(d["decided_at"]), d["notice_version"],
                     _CONSENT[bool(d["consent_email"])],
                     _CONSENT[bool(d["consent_staff_number"])],
                     "yes" if d["acknowledged"] else "no"], widths)

    lay.heading("Training you confirmed")
    training = data.get("training_confirmations") or []
    if not training:
        lay.para("None recorded.")
    for t in training:
        lay.field(_when(t["at"]), f"{t['area']} (statement {t['statement_version']})")

    lay.heading("Action requests")
    made = data.get("action_requests_made") or []
    signed = data.get("action_requests_signed") or []
    if not made and not signed:
        lay.para("You have not made or signed any.")
    for r in made:
        lay.field(r["ref"], f"You asked for: {r['action']}. Status: {r['status']}. "
                            f"Made {_when(r['created_at'])}.")
    for r in signed:
        lay.field(r["ref"], f"You signed this request: {r['decision']}, {_when(r['at'])}.")

    audit = data.get("audit_trail") or {}
    lay.heading("What the audit trail records about you")
    lay.para(f"{audit.get('entries', 0)} entries name you. The most recent "
             f"{min(RECENT_AUDIT, len(events))} are listed below, newest first. "
             f"Entries cannot be edited or deleted by anyone; they are how the "
             f"organisation shows who did what.", grey=0.25)
    lay.gap(4)
    if events:
        widths = [100, lay.width - 160, 60]
        lay.row(["When", "What happened", "Outcome"], widths,
                font="Helvetica-Bold", shade=True)
        for when, sentence, outcome in events[:RECENT_AUDIT]:
            lay.row([_when(when), sentence, outcome], widths)

    lay.notice("Your rights",
               "You may ask for anything here to be corrected or, once the "
               "organisation no longer needs it, deleted (POPIA s24). Optional "
               "consents can be withdrawn at any time on the My information page. "
               "Questions or complaints go first to the Information Officer "
               "named above, and then to the Information Regulator "
               "(inforegulator.org.za).")
    return doc.render()
