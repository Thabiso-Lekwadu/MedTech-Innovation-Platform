# Reading the data

There are two database files, and they hold different things.

| File | Written by | Holds |
|---|---|---|
| `data/coldproof.sqlite3` (or `COLDPROOF_DB`) | The service | Appliances, every reading, stock batches, calibrations, forecasts, custody chains, certificates |
| `data/platform.sqlite3` (or `COLDPROOF_WEB_DB`) | The web platform | User accounts, roles, sessions, authenticator secrets (encrypted), privacy decisions, training acknowledgements, action requests, and the audit trail |

**You do not need to write SQL.** There are four ways in, in increasing order
of effort.

## 0a. In the platform, with a mouse

Sign in as an Administrator and open the **Data** tab. Every table in both
databases is listed with its row count. Pick one to see its data model
(columns, types, which are required, primary keys and links to other tables)
and its rows, newest first, 50 at a time. Filter any column by text, and
download the table or the filtered rows as CSV. It is read-only: the service's
file is opened in SQLite's read-only mode. Password hashes, authenticator
secrets and session contents are never shown.

### Should the data be shown inside the platform?

Yes, as it is now: read-only, Administrator only, every export audited. It is
the quickest way to answer "is that reading really stored?" in front of an
auditor, and it needs no database skills or extra software. It is not the tool
for heavy analysis, and it does not replace direct database access.

When ColdProof SA is hosted centrally on **PostgreSQL**, the database
administrator should also have a **read-only database account** and work with
the database directly: pgAdmin or SQL scripts for extracts, and a reporting tool
such as Metabase, Superset or Power BI for dashboards across sites. Give the
reporting tool the read-only account, never the platform's own.

**Prometheus is not a place for this data.** It stores numeric time series for
monitoring the system itself (is the service up, how fast are requests, how
full is the disk), with alerts on top, usually shown in Grafana. It is a good
addition for operations once the system is hosted. It cannot hold appliance
records, stock batches, custody chains or an audit trail, and it should not.

Two things to change before hosting. The service store is written with
portable SQL, but today it connects to SQLite only; it needs a PostgreSQL
connection added. And the Data tab reads the service store as a SQLite file, so
its service section needs the same change. The platform database already runs
on either.

## 0. See the schema of both at once

```powershell
uv run python web/manage.py show_schema
```

Prints every table in both files with its columns, types and row count. It
opens the service's file read-only, so it is safe while the service runs.

---

## 1. Named reports, no SQL

```powershell
uv run coldproof-build --report list
```

Shows what is available. Then pick one:

```powershell
uv run coldproof-build --report provenance
```

| Report | Answers |
|---|---|
| `appliances` | What is in the estate, where, and how much each has recorded |
| `readings` | Reading counts per appliance, first and last timestamp, range |
| `provenance` | How many readings came from hardware and how many from simulation |
| `excursions` | Readings outside 2 to 8 degrees, per appliance |
| `consignments` | Custody chains, how many entries, sealed or open |
| `certificates` | Issued certificates and their signatures |
| `accuracy` | Forecasts scored against what actually happened |
| `retired` | Appliances that left service, and what we still hold on them |
| `events` | The audit log: registrations, retirements, purges |

Add `--limit 100` for more rows.

**Run `provenance` first.** It tells you whether the numbers you are looking at
came from a real sensor or a simulator, which decides what the rest is worth.

## 2. The whole picture

```powershell
uv run coldproof-build --db
```

Table counts, disk usage, reading provenance, and a sample of the appliance
register and the custody chains.

Any single table:

```powershell
uv run coldproof-build --db --table reading --limit 5
uv run coldproof-build --db --table forecast --limit 5
```

## 3. From the running service, no database client at all

| Endpoint | Gives you |
|---|---|
| `GET /v1/store` | The same summary as `--db` |
| `GET /v1/assets` | Every appliance with its current state and priority |
| `GET /v1/assets/{id}/history` | One appliance's readings |
| `GET /v1/assets/{id}/stock` | Every batch in one appliance, with its own verdict |
| `GET /v1/stock/ageing` | How fast stock is ageing right now, across the estate |
| `GET /v1/consignments` | Custody chains and which are sealed |
| `GET /v1/consignments/{id}/verify` | Chain and seal, checked against disk |
| `GET /v1/validation/forecasts` | Predictions against what happened |

The service now requires its token on every route except `/health`, so a plain
browser tab gets "A valid service token is required". The platform pages show
all of this for you. To call the service directly from PowerShell:

```powershell
$t = (Select-String -Path .env -Pattern '^COLDPROOF_SERVICE_TOKEN=(.+)$').Matches[0].Groups[1].Value
Invoke-RestMethod http://127.0.0.1:8000/v1/store -Headers @{Authorization="Bearer $t"}
```

---

## If you do want SQL

### A graphical tool

[DB Browser for SQLite](https://sqlitebrowser.org/) is free and opens
`data/coldproof.sqlite3` and `data/platform.sqlite3` directly. Click through tables, sort, filter and export
to CSV without writing anything.

**Open it read-only** while the service is running, or the two compete for the
write lock. There is a read-only option in the open dialog.

### The command line

```powershell
sqlite3 data/coldproof.sqlite3
```

```sql
.tables
.schema custody_entry

-- readings per appliance
SELECT asset_id, COUNT(*), MIN(measured_at), MAX(measured_at)
  FROM reading GROUP BY asset_id;

-- the custody chain for one consignment, in order
SELECT seq, event_type, SUBSTR(entry_hash, 1, 16)
  FROM custody_entry WHERE consignment_id = 'CON-2026-001' ORDER BY seq;

-- how accurate the predictions have been
SELECT COUNT(*), ROUND(AVG(ABS(error_c)), 2), ROUND(AVG(inside_interval) * 100, 1)
  FROM forecast WHERE scored_at IS NOT NULL;
```

---

## Checking the data is sound

Two things can quietly make the accuracy figures meaningless. We report both
instead of leaving you to discover them.

### Readings dated in the future

A measurement cannot have happened yet. A reading dated ahead of now comes from
a device with a wrong clock, or from the compressed demonstration feed left
running until its simulated clock outran real time.

They are not harmless. We score a prediction against the reading nearest its
target time, so a reading stamped at a moment it did not happen satisfies that
match, and the error we record is the difference between a prediction and a
temperature the appliance never had then. The accuracy figures that come out
look like a badly broken model and are really a clock problem.

`--db` reports them at the top under DATA INTEGRITY, and the Validation tab
refuses to present its figures without saying so. To clear them:

```powershell
uv run coldproof-build --purge-future-readings
```

This deletes the offending readings **and resets any forecast score built on
one**, because deleting the readings alone would leave a score in place with its
evidence gone. We keep the prediction itself and put it back in the queue, so if
a real reading ever lands near its target we can score it properly.

The service now refuses future-dated readings at ingest, so you should only need
this once, for data recorded before that guard existed.

### Predictions that expired unscored

We match a forecast to a reading within a few minutes of its target. When
nothing lands in that window it can never be scored, and the reason is almost
always that the appliance was not reporting at the time.

We count these separately from predictions still waiting for their horizon. That
distinction matters: reporting them together gives you a queue that only ever
grows, with a reporting outage hidden inside it. An appliance that keeps
appearing in the expired list has a probe or connectivity fault, which is a
different problem from a bad model.

---

## What is in there

| Table | Holds |
|---|---|
| `appliance` | The register: every appliance, its facility, thermal parameters and alarm band, when it was decommissioned and why, `registered_by` (`config` for a unit mirrored in from the asset register, `operator` for one registered or corrected through the interface; an operator's values always win at start-up, configuration wins otherwise), and `products_allowed`, the JSON list of every product the unit is commissioned to hold. A clinic fridge holds several at once, so one `product_key` was never enough. A row written before that column existed reads as the primary product alone |
| `stock_batch` | One row per delivery of one product into one appliance: product, doses and vials, lot, expiry, packaging, where it came from, what it had already been through when it arrived (`prior`), when it went in and when and why it came out. The exposure itself is **not** here. See below |
| `reading` | Every temperature reading with its provenance and sensor. A reading for an asset id nobody has registered is still kept here (the service answers 202 and does not invent an appliance), and it is attached when that appliance is registered |
| `position` | Vehicle GPS fixes |
| `calibration` | Every time an appliance model was updated, and whether we accepted the evidence |
| `forecast` | Every prediction, and what actually happened |
| `event` | The audit log |
| `consignment` | Custody chains |
| `custody_entry` | Each entry in a chain, with its hash and the previous hash |
| `certificate` | Issued certificates, stored exactly as signed |
| `weather_warning` | Every SAWS warning message received (each update is its own row), with its event, level, window, provinces and areas, and the message as received. Simulated fixture warnings are stored flagged `simulated = 1` and are excluded from history queries by default |

That is 12 tables at schema v5, counting `schema_version` itself. Our schema is
plain SQL with no SQLite-specific types, deliberately, so the same schema runs on
PostgreSQL for a provincial instance. One data model, two deployment targets.

Columns added after v1 are applied as additive `ALTER TABLE` migrations on every
open and ignored when the column is already there, so upgrading an existing
database is a matter of starting the service against the file.

---

## A note on the stock_batch table

There is no exposure column, and that is deliberate. A batch's heat dose, its
mean kinetic temperature and its freeze runs are rebuilt at start-up by replaying
the stored readings taken while that batch was actually in the fridge, starting
from whatever history the batch carried in (`prior`). Storing the exposure as
well would give two records of the same thing that could disagree, and the one
you would trust is the one you could recompute.

The consequence worth knowing: a reading counts only for the batches whose
`added_at` is before it and whose `removed_at` is after it. Fresh stock put into
a fridge that has had a bad week does not inherit that week's heat dose.

`removed_at` and `removal_reason` are how stock leaves. Nothing is deleted, so a
batch that was discarded in March is still readable in June, with the reason it
went.

---

## A note on the certificate table

The `document` column holds the certificate exactly as it was issued, byte for
byte. The other columns are there for querying.

This matters. The signature covers a specific serialisation of specific fields,
so rebuilding a document from the columns and verifying that would only prove
the rebuild was self-consistent, and nothing about what was actually handed
over. We always verify against the stored document.

## A note on the platform database

`data/platform.sqlite3` is Django's database. The tables you are likely to want
are `auth_user` (accounts), `auth_group` (the three roles), `accounts_profile`
(lockout state and the encrypted authenticator secret), `accounts_privacydecision`
(privacy notice and consent), `accounts_trainingacknowledgement`,
`portal_actionrequest` (action requests and their signed approvals), and
`audit_auditevent` (the audit trail).

Do not edit `audit_auditevent` by hand. Triggers refuse any UPDATE or DELETE on
it, and every row is chained to the one before and signed, so a change made
around the triggers shows up the next time anybody presses **Check the chain**
on the Audit Trail tab. Read it on that tab instead: each entry is written out
as a sentence, and **Export these entries (CSV)** gives the sentence and the
stored fields together.

If you update the code, run `uv run python web/manage.py migrate` before
starting the platform. That applies any new tables and resets the three roles'
permissions to the matrix in `web/portal/rbac.py`.
