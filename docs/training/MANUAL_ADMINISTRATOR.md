# ColdProof SA user manual: Administrator

Version 2026-09-24. For the person who runs the installation: accounts, keys,
audit and data. Read the Manager manual first. About 45 minutes.

## What an Administrator can do

Everything a Manager can, and also:

- **Digital Twins**: see each appliance's learned thermal model and recalibrate
  it from recorded readings;
- **Validation**: run the validation suite and read the system's own forecast
  accuracy;
- **Audit Trail**: read, filter, check and export every recorded action;
- **System**: see which keys and settings were loaded, and test them;
- **Data**: browse the data models and every stored record, read-only;
- **Users**: create accounts, set roles, unlock, reset authenticators;
- approve and review **Action Requests** like a Manager (including a Manager's
  own requests, which another Manager or you must sign);
- start and stop the demonstration feed, and permanently purge an appliance.

## Setting up the installation

Follow `docs/RUN_ORDER.md`. In short, from the project folder:

1. `uv sync --extra app --extra web`
2. `uv run python web/init_platform.py` writes the platform keys into `.env`.
3. `uv run python web/manage.py migrate`
4. `uv run python web/manage.py create_platform_user <name> --role Administrator`
5. Start the service and the platform in two terminals.

After every update: `uv sync`, then `migrate`, then restart both terminals.

Every key and setting lives in `.env` (see `docs/CONFIGURATION.md`). Change a
setting, restart both terminals, then check the **System** tab.

## Setting the reference place (System tab)

Each installation monitors **one** hospital, clinic or depot: the one whose
stock it looks after. Before Managers and Clinical Users can open the Cold
Chain Monitor, Dispatch & Routing, Weather and the other stock tabs, you set
it:

1. Open **System**, then **Set the reference place**.
2. Search for the hospital, clinic or depot and choose it.
3. Optionally, a **Name shown** and the **SAWS warning areas**: the
   municipality and town it is in, as the South African Weather Service
   writes them, for example `Sol Plaatje, Kimberley`. Names already known for
   the facility are added for you.
4. Press **Save reference place**.

From then on everyone, you included, sees only that facility's fridges,
stock, digital twins and consignments (those leaving from it or arriving at
it), and the vehicles carrying them. Appliances can be registered only at
that facility. Every facility in the country can still be chosen as a
destination, so stock can be sent anywhere.

Changing it takes effect at once: the simulated feed stops, every screen
forgets the previous facility, and none of its stock is shown again. Nothing
is deleted. Every change is in the audit trail, and the earlier choices are
listed under the form.

The Validation, Audit Trail and Data tabs are administrator tools and are
**not** limited to the monitored facility.

## Managing users (Users tab)

**Add a user**: username, role, first and last name. Press **Create account**.
Email and staff number are not entered by you: under POPIA they are optional,
kept only with the person's own consent, and the person adds them on **My
information** after signing in. Choose usernames that are not names (for
example initials plus a number), so the audit trail stays a pseudonym if the
person's details are later erased. The
screen shows a one-time password once; give it to the person privately. They
change it at first sign-in.

For each existing user you can:

- **Set role**: Clinical User, Manager or Administrator. Give the lowest role
  that lets the person do their job.
- **Set home facility**: the facility a Manager runs, any registered
  facility (type its id or pick it from the list). Only the Manager whose
  home facility is a consignment's destination can sign for its delivery. A
  Manager of another hospital who receives your stock needs an account here,
  with their hospital as home facility.
- **New temporary password**: when someone never received their first
  password, or has forgotten theirs. A new one-time password is shown to you
  once; give it to the person privately. They must choose their own at their
  next sign-in, so you never know the password they go on to use. (It also
  unlocks the account. Use **Change password** for your own account.)
- **Unlock**: after five failed sign-ins the account locks for 15 minutes.
- **Reset authenticator**: when a Manager or Administrator loses their phone.
- **Deactivate** / **Reactivate**: when someone leaves or returns. Deactivate
  rather than delete, so their history stays attributable.

Every change here is written to the audit trail.

## Training records

Managers confirm training on screen before first use of the Interruption
Simulator and Dispatch & Routing. The platform records who confirmed, when,
and the statement version (table `accounts_trainingacknowledgement` on the Data
tab). It cannot check that training happened, so keep the signed
**Training record and sign-off** form for each person as well. The forms are on
the Help & training page and in `docs/training/forms/`.

## The audit trail

Every sign-in, page opened, change and download is recorded, written out as a
sentence, chained to the entry before it and signed.

- Filter by person, kind of event, outcome, dates and appliance or user.
- **Check the chain** recomputes every entry. Run it before handing the trail
  to an auditor; it says whether the record is intact and where it breaks if
  not.
- **Export these entries (CSV)** exports what the filters show, with the
  sentence and the stored fields.
- Watch the **Refused or failed, last 24 h** figure. A sudden rise can mean
  someone is guessing passwords or trying tabs they should not open.

Entries cannot be edited or deleted, by anyone, including you.

## The System tab

Shows where settings are read from, whether each platform key is set, which
custody keys are configured, the weather provider in use and any degraded
modes. **Test every key now** makes one real call per provider. No key is ever
displayed.

If the custody signing key says **demo key in use**, certificates are not
trustworthy. Set `COLDPROOF_SIGNING_KEY` as described in `docs/CERTIFICATE.md`.

## The Data tab

Lists every table in both databases: the **service store** (appliances,
readings, stock, forecasts, custody records) and the **platform database**
(accounts, roles, audit trail). Pick a table to see its data model and its
rows, newest first. Filter a column by text and download CSV.

It is read-only. Password hashes, authenticator secrets and session contents
are never shown. Use it to answer a question quickly or to hand a table to an
analyst. For regular reporting or large extracts, see "Hosting and the
database administrator" below.

## Digital Twins and Validation

**Digital Twins** shows, per appliance, the decay constant it has learned from
real outages, how confident that is, and a forecast. **Calibrate from recorded
readings** refits it. A twin learned only from simulated data may shorten a
margin but is never allowed to lengthen one.

**Validation** runs the internal checks (**Run the validation suite**) and
shows how accurate the system's own forecasts have been against real probe
readings (**Predict, then check**). Until a physical probe has run for longer
than one forecast horizon, accuracy shows as unmeasured (SKIP). That is
correct, not a fault.

## The demonstration feed

On the Cold Chain Monitor, **Load demonstration estate** registers example
appliances, and **Start live feed** sends simulated readings. **Cut power**,
**Restore power** and **Open door** inject events. Every simulated reading is
labelled SIMULATED everywhere. Stop the feed before real probes are connected.

## Backups

The two database files in `data/` hold the custody records and the audit trail.
Until hosting is decided, copy them daily: stop both processes and copy
`data\coldproof.sqlite3` and `data\platform.sqlite3` to another disk, or use
`sqlite3 data\coldproof.sqlite3 ".backup data\backup\coldproof.sqlite3"` while
running. Keep the `.env` file with the backups, in a separate safe place: the
audit key and field key in it are needed to read them back.

## Hosting and the database administrator

When the system is hosted centrally on PostgreSQL, the database administrator
should work in the database directly, with a read-only database account, using
pgAdmin, SQL scripts or a reporting tool (for example Metabase or Power BI).
That is the right place for scheduled extracts and dashboards across sites.
The Data tab stays useful for quick checks from inside the platform, where
access is controlled by role and every export is written to the audit trail.

## Personal information (POPIA)

Read `docs/POPIA.md`. In short:

- Everyone confirms the privacy notice at first sign-in; the **Privacy notice**
  column on the Users tab shows who has, and what they consented to.
- Put the organisation's name and the Information Officer's details in `.env`
  (`COLDPROOF_ORG_NAME`, `COLDPROOF_INFO_OFFICER_NAME`, `_EMAIL`, `_PHONE`).
- People see and download their own information on **My information**, and
  withdraw consent there; withdrawn values are deleted at once.
- When a person has left and the retention period has ended, run
  `uv run python web/manage.py erase_personal_data <username> --reason "..."`.
- If personal information may have been exposed, the Information Officer must
  notify the Information Regulator and the people affected (POPIA s22).

## Keys: do not lose them

- `COLDPROOF_AUDIT_KEY`: a new one makes existing audit entries fail the chain
  check.
- `COLDPROOF_FIELD_KEY`: a new one makes every authenticator unreadable; every
  Manager and Administrator then needs a reset.
- `COLDPROOF_SIGNING_KEY`: certificates sealed with it can only be checked
  with it. Keep retired keys.
