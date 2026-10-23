# POPIA: personal information in ColdProof SA

The Protection of Personal Information Act 4 of 2013 applies to everything
this platform keeps about the people who use it. This document says what is
kept, on what ground, for how long, and how each of the Act's eight conditions
is met. It separates what the **software** does from what the **organisation
that runs it** must do. The software cannot register an Information Officer or
sign an operator agreement.

This is a prototype's compliance design, not legal advice. The responsible
party must have its Information Officer, or a lawyer, confirm the grounds and
the retention periods before the platform is used with real staff.

## 1. What is and is not processed

**No patient information.** The platform is about fridges, stock and the staff
who handle them. It never asks for a patient's name, ID number or health
information, and it refuses free text that contains a South African ID number
(13 digits with a valid check digit). The forms say not to write patient
details. The check cannot catch a name typed in a note, so this also depends on
training.

**Staff information, the register of processing:**

| What | Where | Why | Ground (s11) | Kept for |
|---|---|---|---|---|
| Username, first and last name, role | Platform database, `auth_user`, `auth_user_groups` | Who may sign in and do what; names on signatures and training records | Required: legitimate interest and legal duties, s11(1)(c), (f) | While the account exists; erasable after closure and retention |
| Password hash, authenticator secret (encrypted), lockout state | `auth_user`, `accounts_profile` | Account security | Required: security safeguards, s19 | Until the account is closed |
| Audit trail: action, time, IP address, browser | `audit_auditevent` | Accountability for decisions on vaccine stock; detecting misuse | Required: s11(1)(c), (f) | The organisation's retention period (below); append-only |
| Privacy history: notice read, consents given and withdrawn | `accounts_privacydecision` | Proof the person was told and what they agreed to | Required: s18, s11(2)(a) | With the account |
| Training confirmations | `accounts_trainingacknowledgement` | Who confirmed training for a tab | Required: s11(1)(f) | With the account |
| Action requests and signed decisions | `portal_actionrequest` | Who asked for what, who approved it | Required: s11(1)(c), (f) | With the cold chain records |
| Handler and receiver staff numbers on certificates | Service store, custody records, **scrambled** | Tie a delivery to a person without a name | Required: s11(1)(f); pseudonymised | With the certificate |
| Email address | `auth_user.email` | Contact about the account | **Optional: consent**, s11(1)(a) | Until withdrawn or account closed |
| Staff number on the account | `accounts_profile.staff_ref_hash`, **scrambled** | Match the account to employer records | **Optional: consent**, s11(1)(a) | Until withdrawn or account closed |
| Breakdown log: who reported a breakdown, and a note | Service store, `breakdown.reported_by`, `breakdown.note` | Who reported an appliance fault, for follow-up and accountability | Required: s11(1)(f) | With the appliance's records. **Never an input to the breakdown model** |
| Paper forms: names and signatures | Facility training file | Evidence of training and approvals | Required: s11(1)(f) | The organisation's retention period |

**Why most of this is not consent.** Consent must be voluntary and can be
withdrawn at any time (s11(2)(b)). A nurse cannot really refuse the audit trail
and still do their job, and if they withdrew consent their signatures would
have to disappear from the record. So the required items rest on the
organisation's legitimate interest and legal duties, and people are **told**
about them clearly (s18). Consent is used only where refusing is a real
option: email and staff number. That is the honest split, and it is what the
platform enforces.

## 2. What the software does

**Notice before use (s18).** Everyone reads the privacy notice at first sign-in,
after the second factor and any password change, and confirms it. Nothing else
opens until they do. When the notice changes (`NOTICE_VERSION` in
`web/accounts/privacy.py`), everyone is asked again. The notice is also public
at `/account/privacy/`, linked from the sign-in page, so people can read it
before they sign in.

**Optional data on consent only (s11(1)(a), s12).**
- Administrators can no longer type anyone's email or staff number. People add
  their own, on **My information**, with a tick-box consent.
- Unticking deletes the value at once (s11(2)(b), s11(3)).
- Accounts created before this change kept an administrator-entered email or
  staff number. At the first confirmation that value is deleted unless the
  person ticks to keep it.

**A history of choices (accountability, s8).** Every confirmation and consent
change adds a row to `accounts_privacydecision`, never edited, and an entry in
the audit trail. The Users tab shows whether each person has read the current
notice and what they consented to.

**Access and correction (s23, s24).** **My information** (top right) shows
everything the platform database holds about the person: account, roles,
consents, training confirmations, action requests made and signed, and their
audit trail. They can download it as a PDF they can read and print; the download is itself audited.
They change their own email and staff number there; an Administrator corrects
names.

**Minimality (s10).** Staff numbers are stored only as salted one-way hashes.
No ID numbers are collected, and they are refused in free text. The Data tab
hides password hashes, authenticator secrets and session contents.

**Security (s19).** Argon2 password hashing, an encrypted authenticator secret,
a second factor for Managers and Administrators, lockout, session limits,
role-based access checked on every request, a signed append-only audit trail,
and a service that answers only the platform. See
`docs/SECURITY_AND_COMPLIANCE.md`.

**Erasure at the end of retention (s14, s24).**

```powershell
uv run python web/manage.py erase_personal_data <username> --reason "left 2026-03; retention ended"
```

This blanks the names and email, removes the staff number, authenticator
secret and password, deactivates the account, and records the erasure. The
username stays, because the audit trail and signed decisions refer to it; after
erasure it is a pseudonym. Choose usernames that are not names (for example
initials plus a number) if the pseudonym should reveal nothing.

### The breakdown prediction model

The machine-learning model on the Breakdown Risk tab predicts appliance
breakdowns from appliance readings only. Its inputs are temperature and
humidity, the kind of appliance, and breakdown and repair dates. It uses **no
personal information**. The breakdown log's *reported by* and *note* fields
are stored with the record, but are never an input, and the note refuses ID
numbers like every other free-text field.

It makes **no decision about a person**, so section 71 (automated
decision-making) is not engaged. People decide what to repair or replace, and
stock decisions stay with the deterministic potency model.

Every prediction is explained to the user, and is recorded with its
explanation and model version (`ml_prediction`), which supports the
accountability and openness conditions.

Because some inputs partly reflect how staff use a fridge (door openings),
**the model must not be used to assess staff**. That would be further
processing incompatible with its purpose (s13, s15).

Full detail: `docs/ML_BREAKDOWN_MODEL.md`, sections 1.9 and 1.10.

## 3. What the organisation must do

The software supports these; only the responsible party can do them.

1. **Register an Information Officer** with the Information Regulator (s55,
   s56) and put their details in `.env`:
   `COLDPROOF_ORG_NAME`, `COLDPROOF_INFO_OFFICER_NAME`,
   `COLDPROOF_INFO_OFFICER_EMAIL`, `COLDPROOF_INFO_OFFICER_PHONE`. They then
   appear on the notice. Until they are set, the notice says so.
2. **Confirm the grounds** in section 1 and adjust the notice if any differ.
3. **Set retention periods** for the audit trail, action requests, training
   records and paper forms, in line with the provincial records policy and
   health record rules. Write them into the notice (`REGISTER` in
   `web/accounts/privacy.py`) and run the erasure command when they end.
4. **Tell staff before rollout** (s18), for example in the training session,
   and keep the signed training record, which now carries a POPIA notice.
5. **Operator agreement before hosting** (s20, s21). Whoever hosts the platform
   processes personal information on your behalf and must sign a written
   agreement to keep it secure and confidential. If it is hosted outside South
   Africa, section 72 on cross-border transfers applies as well.
6. **Security compromise procedure** (s22). If personal information may have
   been accessed by someone unauthorised, notify the Information Regulator and
   the people affected as soon as reasonably possible. The audit trail and
   **Check the chain** are the starting point for finding out what happened.
7. **PAIA manual** (Promotion of Access to Information Act, s51 for private
   bodies, s14 for public bodies). The organisation's manual should list this
   system.
8. **Answer requests** that come to the Information Officer: access, correction,
   objection and deletion. Most can be answered from **My information** and the
   Data tab.

## 4. Known limits

- The ID-number check catches ID numbers, not names or other health details
  typed into a note. Training and the on-form reminders carry the rest.
- The audit trail is append-only on purpose. It cannot be erased entry by entry
  for one person. At the end of its retention period it is archived or deleted
  as a whole, a decision for the Information Officer.
- Handler and receiver staff numbers on certificates are pseudonymised with a
  salt (`COLDPROOF_SALT`). Anyone holding the salt and a staff number can
  confirm a match, so the salt must be kept as secret as a key.
- Paper forms are outside the software. Their retention and safe keeping are
  the facility's responsibility.
