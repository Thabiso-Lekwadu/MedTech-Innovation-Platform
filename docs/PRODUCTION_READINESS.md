# Production readiness, 24 September 2026

The final check before the build is handed over: what was tested, what was
found and fixed, and what still stands between this build and a real
deployment. Written so that the person deciding can see the whole picture on
one page.

## The short answer

The software is ready for a **supervised pilot on one computer, with a named
administrator, on a closed network**. Every automated test passes, the physics
and the simulation agree with independent calculations, and a security review
found no way in for someone without an account. The problems the review did
find are fixed and each has a test.

It is **not yet ready for unsupervised production use across sites**. Nine
items block that (section 5). Four are about hosting (TLS, backups, where the
databases live, key storage), which depend on a hosting decision that has not
been made. Three are about evidence (no real fridge has been measured, no real
probe has fed the forecasts, no independent security test). Two are
organisational (Information Officer registration, SAHPRA opinion). None of
them can be closed by writing more code in this repository alone.

## 1. What was run

| Check | Result |
|---|---|
| Automated tests | **777 passed, 0 failed** (36 modules) |
| Physics against independent references (`tests/test_physics_reference.py`) | 32 of 32 agree |
| Simulation against closed-form statistics (`tests/test_simulation_reference.py`) | 30 of 30 agree (new) |
| Real data through the validation loop | 5 of 5 |
| Security fixes (`web/tests/test_web_hardening.py`) | 25 of 25 (new) |
| Validation suite | 19 PASS, 0 FAIL, 1 SKIP of 20. The SKIP is forecast accuracy against a real probe |
| `manage.py check --deploy` with HTTPS on | One advisory: HSTS preload, which applies only once there is a public domain |
| `makemigrations --check` | No changes |
| Static check (pyflakes) | No undefined names. The only remaining warnings are deliberate re-exports in two `__init__.py` files and one unused variable in a test |
| Independent security review of every view, template, export and service route | 17 findings, 0 giving access without an account; fixes below |
| Browser walk of the changed pages | Password page, My information and its PDF, background refresh headers: all as intended |

## 2. The mathematics and physics

`tests/test_physics_reference.py` (32 tests, unchanged in this round) writes
each formula out again, independently of the engine, and compares: mean
kinetic temperature against ICH Q1A(R2) worked by hand; the Arrhenius
activation energies of the WHO vial monitor categories from their published
points; the heat budget reaching exactly 100% at the published time; Newton's
law of cooling against a 200,000-step brute-force integration; the time to a
limit as the exact inverse of the temperature curve; the 15-minute unbroken
freeze rule.

**New: the Interruption Simulator** (`tests/test_simulation_reference.py`, 30
tests). A Monte Carlo result can be wrong in three ways, and each is tested:

1. **The random inputs.** For every cause of an outage, the sampled durations
   have the stated median, the stated spread, the mean `m·e^(σ²/2)` and the
   95th percentile `m·e^(1.645σ)` a lognormal must have, to within 1 to 2% over
   200,000 draws. Published load-reduction windows are normal and never
   negative. The fridge's starting temperature is uniform across its duty
   cycle, as documented.
2. **The estimate itself.** With the room and the start temperature held
   fixed, the chance of a breach has an exact answer: the chance that the
   outage lasts longer than the time to the limit. For four causes, with the
   outage length chosen so the true answer is 15%, 30%, 50% and 70%, the
   simulation agrees within four standard errors (in practice within one
   percentage point). Across 40 seeds the spread of the estimate matches the
   binomial standard error, which shows the trials are independent. Halving the
   time step changes nothing that matters.
3. **Physical sense.** The time of each breach equals the closed-form crossing
   time to within one step; an ice lining delays it by exactly its reserve; the
   load never gets warmer than the room without a door opening; a room below
   the limit never breaches it; a freezing room is a freeze event after 15
   minutes below the point and not after 12; risk rises with a hotter room, a
   faster-warming fridge, a longer outage and more door openings; no heat
   budget is spent inside the label window.

The triage thresholds are tested at their edges: 30 minutes of margin is
"move stock now" and 30.1 is "prepare backup cooling"; 90 and 90.1 likewise;
margin equal to the planning horizon is "monitor"; breaches below 15%
probability and empty appliances ask for nothing.

**What these tests do not show.** They show the engine computes what it says
it computes. They do not show that the constants are right for real fridges
(no holdover test yet), or that the outage-duration spreads match South African
outage records (they are stated judgements, marked as such in the code).

## 3. Security review and what was fixed

An independent read-only review covered every view and its permission, CSRF,
output escaping, SQL, exports, sign-in and sessions, headers, the service's
routes, secrets in logs and images, download file names and unbounded inputs.

| # | Found | Severity | Fixed by |
|---|---|---|---|
| 1 | An approval to discard 1 dose from one batch could be quoted to remove a whole different batch, by anyone | Medium | The approval now covers only the batch on the request and no more doses than it states, and only the requester or a Manager can quote it. It is claimed with a conditional update before the service is called, so two removals at once cannot both use it, and handed back if the service refuses |
| 2 | "Correction" removed stock without any approval | Medium | Corrections are recorded by Managers only |
| 3 | The 15-minute idle sign-out never happened while a page was open, because the automatic refreshes counted as activity | Medium | Refreshes carry an `X-CP-Background` header and do not count. Only what a person does keeps the session alive |
| 4 | Without a token the service answered everyone, and `python app/backend.py` listened on all interfaces | Medium | The service refuses every request except `/health` without a token, unless open mode is chosen on purpose (`COLDPROOF_ALLOW_OPEN_SERVICE=1`). Default address 127.0.0.1. Docker publishes on 127.0.0.1 only |
| 5 | `Dockerfile` copied `conf/`, which on a workstation holds the weather API key | Medium | `.dockerignore` keeps `.env`, `conf/local/`, `data/` and `logs/` out of every image |
| 6 | The code that signs an approval could be guessed without limit | Low | Wrong codes count towards the lockout; five lock the account and sign the person out. A code can be used once even by two requests sent together |
| 7 | After an account was reactivated, an old second-factor flag in the same browser could carry over | Low | Sign-in clears everything from an earlier sign-in |
| 8 | The spreadsheet-formula guard missed a leading tab or return, and two exports had no guard | Low | One shared guard (`web/portal/csvsafe.py`) on every export; real negative numbers are left alone |
| 9 | A 40-digit page number gave a server error | Low | Page numbers are clamped |
| 10 | A locked account answered 403, a wrong password 401, so a lock showed that a username exists | Low | Both answer 401 |
| 11 | Behind a proxy, the sign-in rate limit trusted the client-written end of `X-Forwarded-For` | Low | The address the proxy added is used |
| 12 | Creating a user or changing a role was audited without naming the Administrator | Low | Events written from model signals now name the person whose request caused them |
| 13 | Road and facility names were put into the trip map as markup | Medium (suspected) | Names are escaped, and the page data is embedded so that it cannot close its script block |
| 14 | Eight slow model explanations at once could hold every platform thread | Low | At most two explanations are written at once, one per person; the template never waits |
| 15 | Probes share one ingest token and any id was accepted | Low | Ids must match the platform's rule. Per-device tokens remain open (section 5) |
| 16 | Custody certificates can use the published demonstration key | Info | Already flagged on every certificate and on the System tab |
| 17 | htmx script evaluation | Info | Already off in `base.html`; no change needed |

Also fixed in this round: the Change password page's rules overflowed into a
narrow column (they were marked up as a help icon; a test now stops any help
icon holding text), and "My information" downloads a PDF a person can read and
print instead of a JSON file.

## 4. What is solid

- **No access without an account.** Every page needs sign-in, every tab and
  action checks the role on the server, and the tests request every tab and
  action as every role.
- **Records that cannot be changed quietly.** The audit trail and the custody
  records are hash-chained and signed; both have tamper tests.
- **Honest numbers.** Simulated readings are labelled everywhere and never count
  as evidence; a check that cannot run says SKIP, not PASS.
- **Failure is visible.** A service that is down, a key that is missing, a
  weather source that falls back, a refresh that fails: each is shown, not
  hidden.
- **Personal information** is handled as `docs/POPIA.md` sets out.

## 5. What blocks production, and who closes it

| # | Blocker | Why it matters | What closes it | Who |
|---|---|---|---|---|
| 1 | **The databases sit in a OneDrive-synced folder** on the demonstration computer | OneDrive can lock or roll back a SQLite file mid-write. That is the most likely cause of the unexplained error seen on 24 September | Move the project, or at least `data/` (`COLDPROOF_DB`, `COLDPROOF_WEB_DB`), to a folder OneDrive does not sync, for example `C:\ColdProof\data` | Installer, 10 minutes |
| 2 | **No TLS** | Passwords and codes cross the network in clear text once anyone connects from another computer | A reverse proxy with a certificate (Caddy or IIS) in front of the platform, then `COLDPROOF_WEB_HTTPS=1` | Hosting partner |
| 3 | **No automatic backups** | The custody records and the audit trail are two files. A disk failure loses both | A daily scheduled `sqlite3 ... ".backup ..."` (commands in the Administrator manual) to another disk, with a restore tested once | Administrator |
| 4 | **Keys live in `.env`** on the same computer, and one computer holds both the depot's and the clinics' custody keys | Whoever copies the folder has every key; two-party signing is shown, not separated | Keys in the operating system's secret store or a vault; each clinic's key on the clinic's machine; later Ed25519 public-key signatures | Hosting partner, then development |
| 5 | **No field calibration** | Every "margin if cooling stops" figure rests on indicative constants | One holdover test: unplug a fridge with a logger inside, fit the constant, compare | Project, one afternoon |
| 6 | **No real probe has fed the forecasts** | Predictive accuracy is unmeasured (the validation SKIP) | Run one physical probe for longer than one forecast horizon | Project |
| 7 | **No independent security test** | This review was thorough but not independent of the builders | An external penetration test before more than one site relies on it | External |
| 8 | **Information Officer not registered; retention periods not set** | POPIA duties of the organisation, not the software | See `docs/POPIA.md` | Organisation |
| 9 | **No SAHPRA opinion** on whether this is a medical device | Decides what quality system is required | Request the opinion | Organisation |

## 6. Known limits that are acceptable for a pilot

- **One service process.** Appliance state is held in memory; run exactly one
  service process (no `--workers`). Fine for one district computer.
- **PostgreSQL** is written for but untested; SQLite in WAL mode is fine for one
  computer.
- **Per-device probe tokens** do not exist; one ingest token serves every probe.
  Acceptable on a closed network; needed before probes connect over the
  internet.
- **The idle sign-out applies to a monitor nobody touches.** For a wall-mounted
  screen, raise `COLDPROOF_SESSION_IDLE_S` for that installation only.
- **The map needs the internet** for its background tiles; routes and
  directions work without it.
- **`uv.lock`** still lists the retired Streamlit package; `uv sync` on the
  Windows machine rewrites it. It could not be regenerated in the build
  environment, which has no access to Kedro.
- **Not run in the build environment:** Windows itself, Argon2 (Scrypt ran),
  PostgreSQL, Kedro (its stub ran), map tiles. Run `uv run pytest` on the
  Windows machine after installing this build.

## 7. Before the first real site, in order

1. Move `data/` out of OneDrive (blocker 1) and set up the daily backup
   (blocker 3). Test a restore.
2. Run `uv sync --extra app --extra web`, `uv run python web/manage.py migrate`
   and `uv run pytest` on the machine that will run it. Expect 777 passed.
3. Set `COLDPROOF_SIGNING_KEY` and each clinic's receiver key (see
   `docs/CERTIFICATE.md`), and the POPIA settings (`docs/CONFIGURATION.md`).
4. Do the holdover test (blocker 5) and connect one real probe (blocker 6).
5. Decide hosting; add TLS and move keys out of `.env` (blockers 2 and 4).
6. External security test, Information Officer registration, SAHPRA opinion
   (blockers 7 to 9).

## Re-running these checks

```powershell
uv run pytest                                             # 777 tests
uv run pytest tests/test_physics_reference.py -v          # the physics
uv run pytest tests/test_simulation_reference.py -v       # the simulation
uv run pytest web/tests/test_web_hardening.py -v          # the security fixes
uv run python -m coldproof_sa.lib.validation              # the validation suite
uv run python web/manage.py check
```
