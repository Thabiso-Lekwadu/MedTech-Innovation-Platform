# Reading the data

Everything we record lives in one file: `data/coldproof.sqlite3`, or wherever
`COLDPROOF_DB` points.

**You do not need to write SQL.** There are three ways in, in increasing order
of effort.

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
| `GET /v1/consignments` | Custody chains and which are sealed |
| `GET /v1/consignments/{id}/verify` | Chain and seal, checked against disk |
| `GET /v1/validation/forecasts` | Predictions against what happened |

Open any of these in a browser while the service is running.

---

## If you do want SQL

### A graphical tool

[DB Browser for SQLite](https://sqlitebrowser.org/) is free and opens
`data/coldproof.sqlite3` directly. Click through tables, sort, filter and export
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
| `appliance` | The register: every appliance, its facility, product, thermal parameters and alarm band, when it was decommissioned and why, and `registered_by` (`config` for a unit mirrored in from the asset register, `operator` for one registered or corrected through the interface; an operator's values always win at start-up, configuration wins otherwise) |
| `reading` | Every temperature reading with its provenance and sensor. A reading for an asset id nobody has registered is still kept here (the service answers 202 and does not invent an appliance), and it is attached when that appliance is registered |
| `position` | Vehicle GPS fixes |
| `calibration` | Every time an appliance model was updated, and whether we accepted the evidence |
| `forecast` | Every prediction, and what actually happened |
| `event` | The audit log |
| `consignment` | Custody chains |
| `custody_entry` | Each entry in a chain, with its hash and the previous hash |
| `certificate` | Issued certificates, stored exactly as signed |
| `weather_warning` | Every SAWS warning message received (each update is its own row), with its event, level, window, provinces and areas, and the message as received. Simulated fixture warnings are stored flagged `simulated = 1` and are excluded from history queries by default |

Our schema is plain SQL with no SQLite-specific types, deliberately, so the same
schema runs on PostgreSQL for a provincial instance. One data model, two
deployment targets.

---

## A note on the certificate table

The `document` column holds the certificate exactly as it was issued, byte for
byte. The other columns are there for querying.

This matters. The signature covers a specific serialisation of specific fields,
so rebuilding a document from the columns and verifying that would only prove
the rebuild was self-consistent, and nothing about what was actually handed
over. We always verify against the stored document.
