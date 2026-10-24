# The ColdProof SA platform

**Written 24 September 2026.** This document covers the signed-in, role-based
web platform in `web/`, which replaces the Streamlit console as the way people
use ColdProof SA. It states what was built for this submission, what was not,
and why each choice was made. It follows the rule the rest of our documentation
follows: if something is planned, we say it is planned.

---

## 1. What changed, in one paragraph

Before this build, anyone who could reach the service's port could read and
change everything, browsers could call it from any website, and the Streamlit
console showed every screen to everyone with no sign-in. Now people sign in to a
Django platform. Managers and Administrators also use an authenticator app. What
each person can open depends on their role, and that check runs on the server
for every page. Every sign-in, page view, export and account change goes into an
append-only audit trail. Each entry is chained to the one before it and signed.
The FastAPI service is still there with all of its tested logic unchanged, but
it now answers only callers holding a service token, and it takes no calls from
browsers. The domain code was not rewritten: the change is in how the system is
exposed and secured.

**Every screen of the Streamlit console is on the platform** (section 3a lists
them one by one), so the console has been **retired from this copy** (24
September 2026). It remains in the original `MedTech-Innovation` folder. The
monitor refreshes itself every five seconds, re-ranks the appliances as
conditions change, and draws each appliance's live probe trace. Refreshes are
silent: the page is morphed in place (idiomorph, served from the platform), so
charts keep their canvas, zoom and hover, expanders stay as the user left them,
and a field someone is typing in is never overwritten. Forms answer in place,
without reloading the page.

**October 2026:** the transformer language model was removed. The tab formerly
called AI Advisory is now **Guidance**; its steps and briefing are written by the
deterministic engine only (section 8). Breakdown prediction has its own tab,
**Breakdown Risk** (Managers and Administrators), over the service's `/v1/ml/*`
API (`docs/ML_BREAKDOWN_MODEL.md`, section 3.1). A new migration,
`portal 0007`, adds its three permissions: run `uv run python web/manage.py migrate`.

**Removed on request (24 September):** the live vehicle panel. The AI Advisory
tab was removed and then **brought back the same day in a new form** (section 8):
it now says what to do, and decisions go through signed action requests. **Added:** the Data tab (the data models and every stored record,
read-only, Administrator only), the System tab, and an on-screen training guide
behind the Interruption Simulator's training gate.

---

## 2. Stack decision

**Chosen: Django 5.2 LTS for the platform, in front of the existing Python
service.**

| Constraint | Why Django meets it |
|---|---|
| Keep 600 tests of domain logic | The platform calls the existing service. Nothing in `src/coldproof_sa/lib/` changed, and all 599 of the earlier tests still pass. A rewrite in another language would throw that evidence away. |
| RBAC and audit weight | Django ships authentication, groups and permissions, CSRF protection, secure sessions, password validation and Argon2 hashing. We built the role matrix and the audit chain on top of those parts, not beside them. |
| Low-bandwidth field use | Pages are rendered on the server. Live updates use htmx (51 KB, served from the platform), which asks the server for just the changed piece of a page. Charts are drawn in the browser by uPlot (about 50 KB, served from the platform, MIT licence) from numbers the server writes into the page: hover for every series' value, drag to zoom, double-click to reset, click a legend entry to hide a series. The route map uses Leaflet, also served from the platform. No web fonts and no CDN. Streamlit needs a JavaScript bundle of several megabytes and a live WebSocket. |
| "Deliberately boring" architecture | Django is 20 years old. The 5.2 line gets security fixes until April 2028. It runs in one process and serves through Waitress, a plain WSGI server that runs the same on Windows and Linux. |
| Solo builder under a deadline | The whole platform is about 3,200 lines of Python, templates and tests. It was built and tested in one working day because the framework already covered sessions, CSRF, password hashing and migrations. |
| Government review | Django's security release process, its defaults (CSRF, clickjacking and XSS escaping) and its deployment checklist are well known to reviewers. |

**Considered and not chosen now: ASP.NET Core.** It would fit a department whose
servers are Windows and IIS. But it means rewriting the risk engine, the twin,
the routing and the custody cryptography in C#, and re-earning the test
evidence. The hosting environment is unknown (see section 9), so paying for
that rewrite now would be a bet on a guess. The platform runs on Windows
through Waitress without IIS, and it can sit behind IIS as a reverse proxy
later if a department requires IIS.

**Not introduced: a workflow tool such as n8n.** Weather refresh, forecast
scoring and auto-calibration already run as scheduled work inside the service.
A second web-facing tool with its own credential store would add attack surface
and give us nothing we need.

**Dependencies added** (pinned in `pyproject.toml`, extra `web`): Django 5.2,
argon2-cffi (Argon2id password hashing), cryptography (Fernet encryption at
rest), whitenoise (static files), waitress (WSGI server), segno (QR code for
authenticator set-up, pure Python). Dev: pytest-django. Two browser files are
kept in the repository rather than fetched from a CDN: htmx 2.0.4
(`web/static/portal/htmx.min.js`, Zero-Clause BSD) and Leaflet 1.9.4
(`web/static/vendor/leaflet/`, BSD-2-Clause). The route map is the console's own
map builder, `app/route_map.py`, used unchanged. The platform only points it at
the local copy of Leaflet, so the map works without internet apart from the
map tiles.

---

## 3. Role matrix

Three roles. The single source is `web/portal/rbac.py`. On every `migrate` the
database groups are rebuilt from that file, so a permission granted by hand is
taken away again and the correction is audited.

Two levels. A role opens a **tab**; some **actions inside a tab** need a
further permission. Both are checked on the server for every request.

| Tab | Clinical User | Manager | Administrator | Service endpoints behind it |
|---|:-:|:-:|:-:|---|
| Cold Chain Monitor | yes | yes | yes | `/v1/assets…`, `/v1/simulator…`, `/v1/demo/estate`, `/v1/facilities`, `/v1/products` |
| Guidance | yes | yes | yes | `GET /v1/assets`, `POST /v1/briefing` |
| Action Requests | yes (own requests) | yes (all, signs) | yes (all, signs) | none (platform database) |
| Interruption Simulator | no | yes (training gate) | yes | `GET /v1/storage/causes`, `POST /v1/storage/simulate` |
| Digital Twins | no | no | yes | `GET /v1/twins`, `GET /v1/twins/{id}`, `GET /v1/twins/{id}/forecast`, `POST /v1/twins/calibrate` |
| Dispatch & Routing | no | yes (training gate) | yes | `/v1/dispatch/candidates`, `/v1/trip/evaluate`, `/v1/trip/conditions`, `/v1/trip/plan`, `/v1/facilities/nearest`, `/v1/consignments…` |
| Weather & Ambient | no | yes | yes | `/v1/weather/warnings`, `/v1/weather/facility/{id}`, `/v1/weather/route` |
| Validation | no | no | yes | `/v1/validation/run`, `/v1/validation/markdown`, `/v1/validation/forecasts` |
| Audit Trail | no | no | yes | none (platform database) |
| System | no | no | yes | `GET /health`, `GET /v1/system/credentials` |
| Data | no | no | yes | none: reads both database files directly, read-only |
| Users | no | no | yes | none (platform database) |

**The sidebar follows the role too.** A Clinical User sees only whether the
service is online, with a line saying to tell the facility manager if it goes
offline. Managers see the estate counts, the road graph and the digital twins.
Only Administrators see the facility sources and the list of degraded modes.

| Action | Clinical User | Manager | Administrator |
|---|:-:|:-:|:-:|
| Record stock in and out (`record_stock`) | yes | yes | yes |
| Submit an action request or record a protective action (`request_action`) | yes | yes | yes |
| Approve, reject or review action requests, signed with the authenticator (`approve_action`) | no | yes | yes |
| Register, update, decommission, restore an appliance; register a room sensor (`manage_appliances`) | no | yes | yes |
| Purge an appliance's record permanently (`purge_appliances`) | no | no | yes |
| Start or stop the simulated feed, cut power, open a door (`control_simulator`) | no | no | yes |
| Raise, append to, seal and confirm a consignment (`manage_consignments`) | no | yes | yes |
| Recalibrate a twin (`calibrate_twin`) | no | no | yes |

The platform's own routes (`web/portal/urls.py`) map one to one onto these: each
is wrapped in `@area(tab, permission=action)`. A form a role cannot use is not
drawn, and its route refuses the request and records the refusal, whether or
not the form was drawn.

Pages every signed-in user reaches: `/` (sends you to your first permitted
area), `/training/<area>/`, and the account pages (sign-out, second factor,
password change). Sign-in is the only page open without an account.

**How it is enforced.**

* Every portal view is wrapped in `@area(<key>)`. The wrapper checks the
  permission on the server **before** the view runs. On refusal it answers 403,
  calls nothing on the service, and writes an `access_denied` audit entry.
* `LoginRequiredMiddleware` (Django 5.1+) makes every route need a signed-in
  user unless it is explicitly marked otherwise. Only sign-in is marked.
* `web/tests/test_web_rbac.py` walks the whole URL configuration and fails if
  any route has neither a role check nor a place on the short, explicit list
  above. It also requests every area as every role and checks for 200 or 403.
* Superuser accounts are refused. Django lets a superuser bypass every check,
  which would put an account outside the matrix, so the platform does not
  recognise them. Administrators are ordinary accounts in the Administrator role.
* The navigation hides tabs a role cannot use. That is a convenience only; the
  check above is what controls access.
* The Django admin site is not installed. It would allow group permissions to
  be edited around the matrix, and a second management surface is one more
  thing to secure.

**What the audit trail records, and what it does not.** It records what an
auditor needs: sign-ins, sign-outs and failures; refused access
(`access_denied`); every change to accounts, roles, permissions and settings;
every action on the cold chain (`stock_in`, `stock_out`, `appliance_registered`,
`appliance_purged`, `simulator_started`, `simulation_run`, `trip_evaluated`,
`consignment_sealed` and so on); every signed decision; every download
(`export`); and every time someone opens **other people's personal
information** (`personal_data_accessed`): the Users page, the Audit Trail
itself, and the accounts, privacy, training, action-request and audit tables in
the Data browser (POPIA sections 14 and 19). One look counts once: a reload or a
page turn within 30 minutes is not a new access, a new search of the trail is.

Moving between ordinary pages is **not** recorded. Opening the Cold Chain
Monitor or a fridge's page shows no one's personal information and proves
nothing, and until October 2026 those `view` entries were over half of the
trail, burying the entries that matter. Entries written before that change stay
in the chain (it is append-only; removing them would break it). The Audit Trail
hides them unless *Include old page-opening entries* is ticked.

**Manager training gate.** The first time a Manager opens Interruption
Simulation or Dispatch, they must confirm they have been trained on it. The
confirmation is stored with the user, the area, the time and the statement
version, and it is audited. The platform cannot check that training happened.
It records that the Manager stated it, so "was this person cleared for
dispatch?" has a recorded answer. When the statement changes, raising
`TRAINING_STATEMENT_VERSION` asks every Manager to confirm again.

---

## 3a. Parity with the Streamlit console

Every panel of the retired Streamlit console (`app/dashboard.py`, removed on
24 September 2026), and where it lives on the platform. Nothing was dropped.

| Console (tab: panel) | Platform |
|---|---|
| Sidebar: service status, facilities, assets, road graph, twins, AI mode, weather provider, facility sources | Sidebar, refreshed every 30 s, plus the service's list of degraded modes |
| Monitor: live feed (demo estate, start/stop, interval, outage rate, per-appliance table, cut power, restore, open door) | Monitor: Live feed panel (refreshes every 5 s while running) |
| Monitor: live panel (headline, five metrics, order by priority or facility, appliance cards) | Monitor: live panel, refreshes every 5 s and re-sorts itself |
| Monitor: appliance card (tier, temperature, MKT, heat budget, disposition, provenance, k, reserve, limits, min/max, device alarm, probe warnings, freeze excursion) | Same card; the margin if cooling stops is promoted to a figure |
| Monitor: stock panel per appliance (batches, where the numbers come from, worst batch, if cooling stops now) | Same, in an expander that stays open across refreshes |
| Monitor: probe trace chart against the governing limits; "start a feed" help | Same. Hover shows every value, drag zooms, and the zoom survives the 5-second refresh |
| Monitor: stock in and out | Same form, both directions |
| Monitor: register or update (facility search, products, product facts, alarm band, thermal model, probe) | Same form |
| Monitor: decommission, purge (type the id), out of service list, restore | Same |
| Interruption Simulator: every input, cause guidance, stale-result warning, duration figures, triage, likelihood/severity table, margin chart, calibration warnings | Same |
| Digital Twins: summary figures, per-twin card, drift, history table and chart, forecast, calibrate | Same, history loaded when opened |
| Dispatch: urgent candidates, move from any appliance, pre-fill and clear | Same |
| Dispatch: origin/destination, consignment, trip evaluation, per-product table, route map, roads, cargo trace, cost model | Same; the map is the console's own map page. The roads list and the driver directions that replaced it were removed on request (24 September 2026); the route map, road classes and hover readout remain |
| Dispatch: proof of cold (raise, append, seal, confirm, verify, JSON and PDF) | Same |
| Dispatch: plan a future trip (conditions, SAWS, forecast provenance, slots, chart, CSV, hourly forecast, every condition) | Same |
| Dispatch: nearest drop points | Same |
| Dispatch: live vehicle (Traccar) | **Removed on request.** Hospitals track vehicles with their own systems. The service still accepts fixes on its fleet routes, so nothing downstream broke |
| Weather: warnings, ambient, alert, route profile | Same |
| AI Advisory: mode, boundary, force deterministic, briefing, download | Same briefing and download, plus a deterministic **What to do now** panel and links to action requests (section 8) |
| Validation: run, tally, table, notes, report download, predict-then-check (filters, integrity warning, metrics, regimes, expired, horizons, every forecast, CSV, scatter) | Same |
| (none) | Sign-in, second factor, roles, audit trail in plain English, users, and a System tab showing which settings and keys were loaded (see `docs/CONFIGURATION.md`) |

---

## 4. Authentication

| Control | Implementation |
|---|---|
| Password hashing | Argon2id (Django's `Argon2PasswordHasher`). Scrypt is the fallback if the argon2 package is missing, and PBKDF2 remains only so older hashes can still be read. |
| Password rules | At least 12 characters; not a common password; not all digits; not similar to the username. |
| First sign-in | Accounts are created with a one-time password shown once to the administrator. The user must change it before anything else opens. |
| Second factor | TOTP (RFC 6238) is required for Manager and Administrator, and for any Clinical User who sets one up. It is written in about 30 lines of standard-library code and tested against the RFC's own vectors. A code cannot be used twice. The secret is Fernet-encrypted in the database. |
| Lockout | 5 failures (password, sign-in code, or the code used to sign an action request) lock the account for 15 minutes. A locked account gets the same answer as a wrong password, so a lock does not reveal that a username exists. An administrator can unlock it early. Both numbers are configurable. |
| Rate limit | 20 sign-in attempts per client address per 5 minutes, whatever the account. This slows password spraying, which per-account lockout cannot see. |
| Sessions | 15 minutes idle, 8 hours absolute, ended when the browser closes. The automatic refreshes carry an `X-CP-Background` header and do not count as activity, so a monitor left open still signs out. HttpOnly, SameSite=Strict. The session key changes at sign-in and again after the second factor, and nothing from an earlier sign-in in the same browser (second factor, privacy confirmation) carries over. Sign-out is POST only. |
| Messages | A failed sign-in gets one generic message, whatever the cause. Unknown usernames are recorded without the text typed, because people type passwords into the username box. |

---

## 5. Audit trail

**Schema** (`web/audit/models.py`, table `audit_auditevent`):

| Column | Type | Meaning |
|---|---|---|
| `seq` | bigint, unique | Position in the chain, 1, 2, 3 and so on with no gaps |
| `ts` | timestamp (UTC) | When it happened |
| `actor_id`, `actor_username`, `actor_role` | | Who. Empty for anonymous events such as a failed sign-in with an unknown name |
| `action` | text, fixed list | `login`, `login_failed`, `logout`, `account_locked`, `session_expired`, `mfa_enrolled`, `mfa_verified`, `mfa_failed`, `mfa_reset`, `password_changed`, `access_denied`, `personal_data_accessed`, `training_acknowledged`, `advisory_requested`, `export`, `user_created`, `user_updated`, `role_changed`, `user_unlocked`, `user_deactivated`, `user_reactivated`, `config_changed`, `chain_verified`, and one per cold-chain, decision and privacy action (the full list is `ACTIONS` in `web/audit/service.py`). `view` (a page opened) appears only in entries written before October 2026 |
| `outcome` | `success`, `failure`, `denied` | |
| `target_type`, `target_id` | | What was acted on, for example `monitor` and `JOZ-FRIDGE-03` |
| `ip`, `user_agent` | | From where. The client address is taken from the connection, not from `X-Forwarded-For`, unless `COLDPROOF_WEB_TRUST_PROXY=1` is set behind a proxy that writes it |
| `detail` | JSON | Small facts. Keys that look like credentials (`password`, `secret`, `token`, `code`, `key`) are dropped before writing |
| `prev_hash` | hex | `entry_hash` of the entry before |
| `entry_hash` | hex | SHA-256 over `prev_hash` and the canonical JSON of the row |
| `entry_mac` | hex | HMAC-SHA256 of `entry_hash` under `COLDPROOF_AUDIT_KEY` |

**Read as sentences.** The Audit Trail tab writes each entry out in plain
English (`web/audit/describe.py`): "mgr recorded 200 doses of Hexavalent (lot
AB12) going into JOZ-FRIDGE-03, batch B-7", "The system reset the permissions
of Manager to the role matrix". Each sentence carries its outcome, role,
address and entry number, and the stored fields are one click away. Filters by
person, kind of event, outcome, date range and appliance or user. The CSV
export respects the filters and carries a `what_happened` column beside the raw
fields. The sentence is generated when read; only the structured row is stored
and hashed. Cold-chain actions (stock, registration, simulations, trips,
consignments, calibrations, validation runs) are recorded as well as sign-ins.

**Same construction as the custody record.** The hash uses the same `_digest`
function from `src/coldproof_sa/lib/custody_record.py`, so the project has one
integrity mechanism, not two. The MAC is added because this log is written by
people. With a chain alone, someone who can write to the database could edit a
row and recompute every hash after it. Without the key, they cannot recompute
the MACs.

**Append-only in two places.** The model refuses updates and deletes, and so
does its queryset. Database triggers (migration `audit/0002`, SQLite and
PostgreSQL variants) also refuse `UPDATE`, `DELETE` and, on PostgreSQL,
`TRUNCATE`, so a script or database browser that goes around the model is
refused too.

**Verification.** Open Audit Trail, then Check the chain, or run
`uv run python web/manage.py verify_audit` (exit status 1 if the chain is
broken). Each check finds a different kind of tampering, and the tests show
each one:

| Tampering | Found by |
|---|---|
| A row edited | its hash no longer matches its content |
| A row deleted | a gap in `seq` |
| A row inserted or reordered | `prev_hash` does not match |
| A row edited and every later hash recomputed | the MAC does not match |

**Fails closed.** If an audit entry cannot be written, the request fails. A
platform that keeps serving while it cannot record who did what has lost the
accountability that POPIA section 19 asks for.

**What it does not do.** Someone holding both the database and the audit key
can rewrite history. The next step is to anchor the head hash somewhere they
cannot reach, such as a daily digest sent to the provincial office or a second
system. That is not built.

**Export.** Audit Trail, then Export all as CSV. The export itself is audited.
Cells starting with `=`, `+`, `-` or `@` are prefixed so a spreadsheet does not
run them as formulas.

---

## 6. AAA and the CIA triad

| | What is in place | What is not |
|---|---|---|
| **Authentication** | Section 4 | No single sign-on with a departmental directory (roadmap). |
| **Authorisation** | Section 3, on the server for every route. **Per-facility scope (6 October 2026):** the installation shows only the stock of the facility it monitors (its reference place), enforced in the service on every route (section 14) | The Validation, Audit Trail and Data tabs are not scoped. A receiving Manager at another hospital needs an account on the sending installation until a central layer exists. |
| **Accounting** | Section 5 | No external anchoring of the head hash yet. |
| **Confidentiality** | Service token between platform and service. No cross-origin access to the service. Second-factor secrets encrypted at rest. Staff numbers kept only as the salted hash the custody record already uses. The platform holds no patient data. | **No TLS on this computer.** Both processes listen only on 127.0.0.1, so traffic never leaves the machine. The platform refuses to start for any other host name unless `COLDPROOF_WEB_HTTPS=1`, which also turns on HSTS, secure cookies and the HTTPS redirect. The TLS proxy itself is not set up (section 10). Keys live in `.env` on the same disk as the database, which is right for a laptop and wrong for a deployment. |
| **Integrity** | Hash-chained, MAC-signed, trigger-protected audit trail. All database access through the Django ORM (the service uses parameterised SQLite). Every form and path parameter is validated; appliance ids must match `^[A-Za-z0-9_.-]{1,64}$` before they reach the service. CSRF on every POST. Briefing text is escaped before it is marked up. | |
| **Availability** | The service's existing offline behaviour is unchanged. The platform shows a plain "service not available" page if the service is down, and changes nothing. | See section 9. |

**Headers on every response:** `Content-Security-Policy` (`default-src 'self'`,
no inline script or style, `frame-ancestors 'none'`), `X-Frame-Options: DENY`,
`X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`,
`Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy:
same-origin`, `Permissions-Policy` (camera, microphone, geolocation, payment and
USB all off), `Cache-Control: no-store` on signed-in pages, and HSTS when HTTPS
is on. The pages use no JavaScript at all, so the CSP costs nothing.

---

## 7. The service lock-down

| Setting | Effect |
|---|---|
| `COLDPROOF_SERVICE_TOKEN` | Once set, every route except `/health` needs `Authorization: Bearer <token>`. Written by `web/init_platform.py`. The platform, the LoRaWAN and MQTT bridges and the local probe feed all read it from `.env`. |
| `COLDPROOF_INGEST_TOKEN` | Accepted on `/v1/telemetry/incoming`, `/v1/telemetry/room`, `/v1/fleet/position`, `/v1/fleet/progress` and `/v1/telematics/incoming` only. A probe or phone never holds the token that reads the whole estate. A phone tracker using the OsmAnd protocol cannot send a header, so on `/v1/telematics/incoming` alone the ingest token may be given as `?token=` in the server URL set in the phone app. A query string can end up in proxy logs, which is why only the narrow ingest token is accepted there. |
| `COLDPROOF_CORS_ORIGINS` | Comma-separated allow-list. Empty by default, meaning no cross-origin access. It was `*`. |
| Unset token | The service refuses every request except `/health` with HTTP 503 and says how to fix it. Open mode needs `COLDPROOF_ALLOW_OPEN_SERVICE=1` as well, set on purpose, and `/health` then reports it under `degraded`. |
| Listening address | `127.0.0.1` by default, also when started as `python app/backend.py`. The Docker compose file publishes the port on 127.0.0.1 only, and `.dockerignore` keeps `.env`, `conf/local/`, `data/` and `logs/` out of the image. |
| Identifiers | Appliance ids on ingest and registration must match `[A-Za-z0-9_.-]{1,64}`, the same rule the platform uses. |

**Vehicle tracking.** The platform no longer shows a live vehicle; hospitals
use their own trackers. The service's fleet routes remain for integrations, and
because the service listens only on 127.0.0.1, a phone could not reach it
directly anyway until it sits behind TLS.

Tests: `tests/test_service_auth.py`. The token is read on every request, so it
can be rotated without restarting code paths that cached it.

---

## 8. Guidance (formerly AI Advisory) and action requests

**Why it came back.** A Clinical User facing a sudden alarm needs to know what
to do, not only what the numbers are. The tab now has two parts, kept apart:

* **What to do now** (`web/portal/actions_policy.py`). Numbered steps built
  from the engine's own verdicts on the appliance: a freeze excursion, a
  DISCARD verdict, an Act-now or At-risk tier, a REVIEW verdict, a cold room.
  Deterministic and covered by tests.
* **Explain it in plain language.** A fixed template
  (`src/coldproof_sa/lib/briefing.py`, `POST /v1/briefing`) over figures the
  engine has already calculated. The platform sends only the appliance id.
  (Until October 2026 a local transformer model could write this part; it was
  removed as a poor fit.) The briefing ends with **What to do**, written by the system
  from the engine's verdict and the same for every role: protect the stock,
  record it, tell the facility manager. Decisions such as discarding, inventory
  reviews or staff training are never phrased as instructions to a nurse; they
  belong to the manager, through a signed action request.

Every appliance card on the monitor has a **What should I do?** button that
opens the tab for that appliance.

**Action requests: executive decisions signed.**
Each suggested action is one of two kinds:

| Kind | Actions | Rule |
|---|---|---|
| Protective | Move stock to a cooler box, quarantine it, prepare backup cooling, report a faulty appliance | Done at once. Recorded, then **reviewed and signed** by a Manager afterwards. Never waits for approval, because a fridge with four minutes of margin cannot wait for a signature |
| Executive | Discard stock, release REVIEW stock, transfer it, return it to the depot, take an appliance out of service | **Approved and signed** by a Manager before it is carried out |

How it is enforced:

* A request stores who asked, why, and a snapshot of the monitor at that
  moment (temperature, limits, verdict, priority, margin, MKT, heat budget,
  freeze flag, reading source). Its content is hashed (SHA-256) on submission.
* A Manager signs by typing the current code from their authenticator app, the
  same second factor as sign-in, with replay protection. The signature is an
  HMAC over the content hash, the decision, the signer and the time, under the
  audit key. If the stored request is edited afterwards, the page and the
  printable form say the signature no longer verifies.
* Nobody signs their own request. A rejection needs a reason. A wrong code
  signs nothing, is audited, and counts towards the lockout; a code already
  used cannot be used again, even by two requests sent at once.
* **The stock gate.** A Clinical User cannot record stock as discarded,
  transferred or returned without quoting an approved, unused request for that
  appliance and that action. The approval covers the batch named on the request
  and no more doses than it states, and only the requester (or a Manager) can
  quote it. It is claimed with a conditional update before the service is
  called, so two removals sent at the same moment cannot both use it, and it is
  given back if the service refuses the removal. The removal marks the request
  as carried out and carries its number into the batch's note. A stock
  correction is recorded by a Manager only. Managers act on their own
  authority, audited.
* Every step is in the audit trail as a sentence ("mgr approved and signed
  request AR-2026-0001 (Discard stock on JOZ-FRIDGE-03)").
* Each request has a **printable form** with signature lines and the
  fingerprints, and there is a paper form for when the platform is down
  (`docs/training/forms/ColdProof_SA_Action_Request_Form`).

Managers see a red count on the Action Requests tab when requests are waiting.
Tests: `web/tests/test_web_actions.py` (guidance, both kinds, signing, own
request refused, wrong code, rejection reason, the stock gate, tamper
detection, visibility).

---

## 9. Offline or centrally hosted: our answer

**Decision: ColdProof SA stays local-first.** The service and the platform run
together on one computer at the site that holds the stock: a clinic, a
pharmacy or a district depot. Clinical users reach it on that computer or over
that site's own local network. **The Cold Chain Monitor does not need the
internet.** A central, provincially hosted platform is a later layer
that receives data from sites. It is not something a nurse needs a live
connection to reach.

We chose this because our core premise is clinics with unreliable power and
connectivity. A login-based platform reached only over a network would fail
exactly where the product is meant to help.

**Consequences, stated plainly:**

| Consequence | What it means now | What closes it |
|---|---|---|
| Accounts are per installation | Each site has its own users and its own administrator. Someone who works at two sites has two accounts. | Central identity (a departmental directory, or accounts pushed from the provincial platform) once hosting is known |
| The audit trail is per installation | Each site's trail verifies on its own. Nobody sees across sites yet. | Periodic export or sync of the trail to the provincial level, with head-hash anchoring |
| No provincial view | A district manager sees one installation at a time | The central layer, which is not built |
| The site computer is a single point of failure | If it is off, the platform is off. The platform does not make it more resilient than the Streamlit console was. Whether the probe firmware buffers readings while the computer is down has not been verified in this build. | A UPS on the site computer, plus confirmed on-device buffering |
| Service and platform must run on the same computer | Their traffic is plain HTTP on the loopback address | TLS between them if they are ever split |

**What "hosted on a government network" would change.** The same two
processes, pointed at a PostgreSQL server (one environment variable,
`COLDPROOF_WEB_DB_ENGINE=postgresql`), behind a TLS proxy, with
`COLDPROOF_WEB_HTTPS=1`. That would be the provincial layer. Sites would still
run their own local installation. **No provincial Department of Health has
agreed to host a pilot.** IMPACT_AND_READINESS.md names this as our critical
path item. We have not designed for hosting details we do not know, and will
not until a partner tells us what their environment is.

---

## 10. Staged migration

| Stage | Contents | State on 24 Sep 2026 |
|---|---|---|
| **0. Secure slice** | Sign-in, second factor, lockout, sessions, server-side role checks, hash-chained audit trail, user management, service token, CORS closed, Manager training gate | **Done** |
| **1. Full parity** | Every tab and panel of the Streamlit console, live, on the platform (section 3a) | **Done** |
| 2. Retire the console | Remove `app/dashboard.py` and its test harness | **Done** (24 Sep 2026) |
| 3. Deployment hardening | TLS proxy (Caddy or IIS), secrets out of `.env`, PostgreSQL, backups, containers, CI pipeline, head-hash anchoring, per-facility scoping | Only once a hosting partner is known. The list with owners is in `docs/PRODUCTION_READINESS.md` |
| 4. Networked explanation | Claude Haiku swap with the fallback in section 8 | When an API key is available |

---

## 11. Visual identity

**Sourcing.** The national reference is the GCIS *Corporate Identity and
Branding Guidelines, Republic of South Africa*
(gcis.gov.za/content/resource-centre/guidelines/corp-id), which covers the
national Coat of Arms and its colours. We were not able to extract exact colour
and type specifications from it or from Department of Health brand assets
during this build. **The tokens below are placeholders** pending those assets.

**Not used, deliberately:** the national Coat of Arms and any departmental
logo. Their use is regulated, and ColdProof SA is not an official government
system. Using them would be the overclaim this project avoids everywhere else.
The footer on every page says "Not an official Department of Health system".

**Tokens (placeholder)** in `web/static/portal/coldproof.css`:

| Token | Value | Source and use |
|---|---|---|
| `--green` | `#007749` | Widely published screen equivalent of the flag green (Pantone 3415 C). Primary buttons, current tab, thin top rule. White text on it: 5.6:1 |
| `--gold` | `#ffb81c` | Flag gold (Pantone 1235 C). Focus ring, "at risk" bar. Never used for text |
| `--red` | `#e03c31` | Flag red (Pantone 179 C). Fills and bars only. Text uses `--red-text` `#a3241c` (7.4:1) |
| `--blue` | `#001489` | Flag blue (Pantone 280 C). Links, "watch" bar |
| `--ink` `--muted` | `#1b1b1b` `#4d4d4d` | Body text 17.2:1, secondary text 8.5:1 (on white) |
| Type | Segoe UI, Arial, Helvetica | System fonts: nothing to download. 13, 16, 20, 25, 31 px (a 1.25 scale) |

**Logo** (`web/static/portal/logo.svg`, also the favicon): a shield for the
proof, a thermometer for the cold, and a snowflake for the cold chain, in the
flag green, gold and blue above. It is our own mark and imitates no government
emblem.

**Rules followed:** no gradients, shadows, icons or web fonts. The layout
follows the Streamlit console (status sidebar, tabs, metric tiles, tinted
callouts, cards, expanders) so nobody relearns where things are. Corners are
lightly rounded to match. The one animation is the "live" dot on the monitor,
and it is switched off for anyone whose system asks for reduced motion. Status
is always a word plus a coloured bar, never colour alone. Tables scroll sideways
on a phone and never crush. There is a visible focus ring, labels on every
field, a skip link, and a print stylesheet.

---

## 12. Running it

From the project root in PowerShell, in the `MedTech-Innovation-Platform`
folder:

```powershell
uv sync --extra app --extra web            # adds Django and the platform packages
uv run python web/init_platform.py         # writes the platform keys into .env (once)
uv run python web/manage.py migrate        # creates data/platform.sqlite3
uv run python web/manage.py create_platform_user <your-name> --role Administrator
```

Then in two terminals:

```powershell
# terminal 1, the service (note 127.0.0.1, not 0.0.0.0)
uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000

# terminal 2, the platform
uv run python web/serve.py
```

Open http://127.0.0.1:8080. Sign in with the one-time password, set up your
authenticator app, and choose your own password. Then create a Clinical User
and a Manager under Users to show the three roles.

Tests: `uv run pytest` runs the earlier suite and the platform suite together.

**After updating the code, run `uv run python web/manage.py migrate` again.**
It is how the role groups pick up a permission added to `rbac.py`. Until then,
a new action stays refused for every role.

**The Streamlit console** is retired from this copy and `streamlit` is no longer
a dependency. The first `uv sync` after this update re-resolves the lock file,
so run it once while online.

---

## 13. Verification on this build

* `pytest`: **786 passed** on 24 September after the production-readiness
  review (`docs/PRODUCTION_READINESS.md`). New since the previous count: 30
  simulation tests against closed-form statistics
  (`tests/test_simulation_reference.py`), 25 tests pinning the security fixes in
  `web/tests/test_web_hardening.py`, the PDF copy of "My information", the
  service's refusal to run open, and the trip map's escaping.
* **Silent refresh under a slow service** (24 September, after a report that
  the page still blinked, jumped to the top and lost typed text on the Windows
  machine). Reproduced by slowing every refresh by 1.5 s and failing every third
  with a 503: the previous version jumped from 6,673 px to 950 px, because a
  failed refresh swapped an error page in. Fixed in `web/static/portal/app.js`:
  a live refresh that fails keeps the last good picture and marks it stale; the
  scroll position is restored after every live refresh; a field the user has
  typed in or changed is never reset by a refresh, focused or not, until its
  form is sent; refreshes pause while the user is in a field of that panel and
  while the tab is hidden; "Working…" labels show only for something the user
  pressed; slow refreshes no longer queue behind each other (`hx-sync`). Same
  test after the fix: scroll unchanged, typed text and choices kept, the panel
  kept refreshing, no full reloads.
* **Silent refresh**, checked in a headless browser: across live refreshes the
  chart's canvas element is the same object (zero canvases removed), an open
  expander stays open, and there are no script errors. Run it with
  the workstation's real `.env` in place: tests no longer read it
  (`COLDPROOF_NO_DOTENV`), which fixed 11 failures a real service token caused.
* **Physics and mathematics against independent references**
  (`tests/test_physics_reference.py`): MKT against the ICH formula written out
  by hand (5 and 25 °C gives 19.70 °C) and against Jensen's inequality over 200
  random traces; the VVM activation energies against WHO PQS E006 Table 1a; the
  heat budget reaching 1.0 at 193 days at 25 °C for VVM30; Newton cooling
  against a 200,000-step brute-force integration; time-to-limit as the exact
  inverse of the temperature curve over 300 random appliances; the 15-minute
  unbroken freeze rule; exact recovery of the decay constant from a clean trace.
  All 32 agree.
* **Real data through the validation loop** (`tests/test_real_data_validation.py`):
  hardware-tagged readings with the probe's own timestamps, an outage, then
  `/v1/validation/forecasts` and `/v1/validation/run`. Forecasts made during the
  outage are exact to 0.01 °C, the store's MAE and bias equal the errors
  averaged by hand, simulated readings never count, and the accuracy check
  reports a measurement (WARN, fewer than 30) instead of SKIP. Two defects this
  found are fixed: see `docs/SYSTEM_CHECK.md`.
* Validation suite (`python -m coldproof_sa.lib.validation`): 19 PASS, 1 SKIP.
  The SKIP is forecast accuracy against real hardware, which stays unmeasured
  until a physical probe has run for longer than one forecast horizon.
  Environment: Python 3.11, Django 5.2.6, FastAPI 0.118. The earlier suite ran
  with the project's own Kedro stub, because Kedro could not be installed in the
  build environment.
* End-to-end run against the real service, both processes up: every form and
  button on every tab, 51 requests. Covered: stock in and out, register,
  decommission, restore, purge, feed events, a simulation, twin forecast and
  calibration, pre-fill, trip evaluation, the map page, a departure plan and its
  CSV, every condition, nearest drop points, the whole custody cycle (raise,
  append, seal, confirm, verify, JSON and PDF), weather, a briefing and its
  download, the validation run, its report and the forecast CSV. All 51 answered
  as expected. The one "failure" in the first run was cutting power while the
  feed was stopped, and the platform reported it correctly.
* Rendered in headless Chromium and checked by eye on every tab. The browser
  console showed no script errors, apart from map tiles the build environment
  could not download.
* Every role requests every tab and every action in the test suite, which checks
  that it gets 200 or 403 as the matrix says, and that a refused action never
  reaches the service.
* Audit tampering: all four cases in section 5 are caught, each by its own test.
* **Not checked in the build environment:** Argon2 hashing (the argon2 package
  could not be installed there, so the Scrypt fallback ran), PostgreSQL (the
  triggers and settings are written but untested), Windows, and the map tiles.
  Run `uv run pytest` on the Windows machine before the demonstration.


---

## 14. Deployment reference place, per-facility scope and sign-off (6 October 2026)

**Reference place.** ColdProof is configured per hospital (or clinic, or
depot). An Administrator picks, on the System tab, the facility this
installation monitors (`POST /v1/deployment/reference`, permission
`configure_deployment`; `src/coldproof_sa/lib/deployment.py`). It is stored,
with its history, in the service table `deployment_reference`.

**What it limits, enforced in the service** (`app/backend.py`), not only the
platform: appliances, their stock, twins and simulations (only the monitored
facility's; registering an appliance elsewhere is refused); consignments
(only those leaving from it or arriving at it; raising one between two other
facilities is refused); vehicles (only those assigned to such a
consignment). An id outside the scope answers 404 with the same words as an
unknown one, in a path or a query parameter. The default warning view is the
monitored facility's.

**What it does not limit:** the facility registry, routes and weather. Stock
can be sent to any facility in the country, a route's warnings come from
every place on it, and a consignment's tracker is shown wherever it goes.

Without a reference place the service behaves as before and `/health` lists
it as a degraded mode; Managers and Clinical Users cannot open the stock tabs
until it is set. Changing it stops the simulated feed, drops its appliances,
clears the ambient, corridor and route caches, and makes every platform
session forget its trip, plan and open consignment (`web/portal/scope.py`).
Nothing is deleted.

**Road quality estimate (from map data)** (`lib/road_quality.py`), with the
SAWS warnings for the day of travel, feeds the journey simulation
(`/v1/trip/evaluate`, `/v1/trip/plan`). Per-product results carry reasons. A
load that leaves its storage window is REVIEW, never USABLE.

**Sign-off.** Sealing requires the evaluated trip for the consignment's own
origin and destination, refuses DISCARD, needs an acknowledgement for REVIEW,
and writes the risk into the chain (`risk_assessment`). The delivery is signed
by the **receiving facility's Manager**: a Manager whose home facility (set on
the Users tab, any registered facility) is the destination, who did not seal
it, with their authenticator code and the facility's receiving key. The
record lives on the sending installation, so a receiver at another hospital
signs there.

New audit actions: `reference_place_set`, `home_facility_set`,
`consignment_vehicle_assigned`, `consignment_risk_recorded`. The Manager
training statement is now version 2026-10-06.
