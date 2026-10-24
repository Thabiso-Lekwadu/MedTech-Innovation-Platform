**ColdProof SA**

> **Update, October 2026.** The transformer language model described in earlier versions of this document has been removed, and a machine-learning breakdown-prediction model has been added beside the digital twin (`docs/ML_BREAKDOWN_MODEL.md`). Where this document still mentions the language model, read it as historical.


Comprehensive System Report

**Product:** ColdProof SA, a predictive cold-chain integrity system for vaccines, blood and other temperature-sensitive medicines

**Competition:** 2026 South Africa MedTech Innovation Challenge (DSTI / Innovation Bridge). Category A, TRL 4. Primary track: Track 3, Secure Workflow and Referral Systems, with Tracks 1 and 2 integrated

**Applicant:** Thabiso Lekwadu, founder, Tech Trail Digital Solutions (Johannesburg). Self-funded. Incubation and mentorship: mLab Northern Cape

**Status:** Working, tested prototype. 786 automated tests passing. Not deployed at any site; no customers or revenue. Demonstration sensor readings are simulated and labelled as such everywhere

**Date:** 24 September 2026 (final pre-submission edition)

# About this report

This is the single document that describes ColdProof SA completely: the
problem, what the system does, how every part of it works, the science behind
its numbers, how it is secured, how personal information is handled, what has
been tested and what those tests showed, what is real and what is simulated,
what still stands between the prototype and a real deployment, and the plan to
get there. It is written for the evaluation panel. It assumes no technical
background in the first parts and gives the technical detail in the later ones.

> **Where we are, in one paragraph.** ColdProof SA is a complete, working,
> tested prototype at technology readiness level 4. It has never run in a
> clinic. It has no customers, contracts or revenue, and it has not been
> clinically or field validated. The fridge readings in the demonstration come
> from a built-in simulator and are marked SIMULATED on every screen. The
> facilities, the national road network, the weather and the science are real.
> Wherever this report describes something that is planned rather than built,
> it says so.

**How the report is organised**

| Part | Sections | For the reader who wants to know |
|---|---|---|
| A. The case | 1 to 5 | What problem this solves, for whom, and why current tools do not |
| B. The system | 6 to 14 | How it is built and how each screen, model and record works |
| C. Trust | 15 to 18 | What is real, how it is secured, how personal information is handled, how it is regulated |
| D. Evidence | 19 to 21 | The demonstration results, every test and review, and production readiness |
| E. Operation | 22 to 23 | How it is installed, run, supported and trained on, and the risks |
| F. The venture | 24 to 27 | Track alignment, market and cost, team and funding, the growth plan |
| Appendices | A to E | Questions the panel may ask, key numbers, glossary, document map, sources |

The companion documents (Application Form Responses, Comprehensive Application
Report, Technical Architecture Report, Production Readiness report, POPIA guide,
certificate guide, user manuals) go deeper on single topics. Appendix D lists
them.

# Part A. The case

## 1. The one-minute version

Vaccines are destroyed by heat slowly and by freezing instantly, and the damage
is invisible: a spoiled vial looks exactly like a good one. Most of a vaccine's
life is spent in a clinic refrigerator, and today nobody knows how long a
particular fridge will hold when the power goes, which one to empty first, or
whether a delivered consignment really stayed cold.

**ColdProof SA answers those three questions.** It watches every appliance,
learns how each individual fridge behaves from the power cuts it already
suffers, predicts **how many minutes** each one has before its stock is at
risk, ranks the whole estate by what to deal with first, tells the nurse what to
do now, requires a manager's signed approval before stock is discarded or
moved, plans stock movements around temperature and time of day, and issues a
**two-signature, tamper-evident certificate** that turns "this stock must be
discarded" from one person's word into an auditable decision.

It runs offline on one ordinary computer, with probes costing R400 to R800 per
appliance, across all 1,831 facilities in the national register and the full
national road network. Staff sign in with a role, and every action is written
to a signed audit trail.

## 2. The problem

### 2.1 Vaccines fail in two different ways

- **Too hot is a budget.** Heat damage accumulates with time and temperature and
  never reverses. An hour at 20 °C and a week at 10 °C do comparable harm.
- **Too cold is a cliff.** Aluminium-adjuvanted vaccines (hexavalent, hepatitis B,
  pneumococcal, HPV, Td) are destroyed by a single freeze. Thawing does not help.

Blood is different again: red cells have no gradual potency to lose, but a unit
may only spend a short time above its storage window, must never exceed 10 °C,
and is destroyed by freezing (section 9.3).

### 2.2 Nobody can see it

The vaccine vial monitor on the label responds to **heat only**. A vial that has
frozen and thawed looks untouched. A child who receives it appears vaccinated
and is not protected. A blood bag has no indicator at all; its temperature
record is the only evidence.

### 2.3 It is common

- A systematic review found **14% to 35%** of refrigerators or shipments exposed
  vaccine to freezing, and **75% to 100%** of shipments followed end to end were
  exposed at least once (Matthias et al., *Vaccine*, 2007).
- Ten years later it had not improved: freezing exposure during storage of
  **37.1%** in lower-income countries (Hanson et al., *Vaccine*, 2017).
- In **KwaZulu-Natal**, cold-chain failure caused **47%** of private-sector and
  **38%** of public-sector Janssen COVID-19 vaccine wastage (Manickum and
  Mathibe, *International Health*, 2025; indicative, modest sample sizes).

### 2.4 The power problem has changed, not ended

National load shedding has not been implemented since 16 May 2025. What remains:
**load reduction** still affects about 7% of Eskom's customers in KwaZulu-Natal,
Gauteng and the Eastern Cape; municipal maintenance and distribution faults,
which are unplanned and overrun; and appliances simply failing. So ColdProof SA
models **any interruption of cooling**, and treats the cause as information
about how long it will last. That framing survives the grid improving.

### 2.5 Where the risk sits

A vaccine spends hours in a vehicle and weeks or months in a clinic fridge. The
stationary leg is where the risk concentrates, and where monitoring is weakest.
And when a decision is made, to discard, to move, to use, it is usually one
person's note on a form that nobody can check afterwards.

## 3. Why existing tools do not solve it

| Existing approach | Limitation | What ColdProof SA does |
|---|---|---|
| Vaccine vial monitors | Heat only, blind to freezing, read at the point of use | Tracks heat and freezing separately and continuously, and predicts |
| Loggers with alarms | Report the present; an alarm at 8.1 °C says nothing about how long you have or what to do | Predicts time to breach from the appliance's own learned behaviour and gives the steps to take |
| Twice-daily manual charts | Two readings a day; a night-time outage is invisible | Continuous, and uses the outage itself as a measurement |
| Fleet tracking | Where the van is, nothing about the cargo | Predicts cargo temperature along the route and ranks departure times |
| Paper cold-chain and discard forms | Cannot be checked afterwards; approval is informal | Signed approvals and certificates that are tamper-evident and independently verifiable |

## 4. What ColdProof SA does

Eight capabilities, one system.

1. **Watches.** Collects temperature readings from probes in fridges and cooler
   boxes and records every one permanently, with where it came from.
2. **Learns.** Works out each appliance's individual warming rate from its own
   history, automatically, with no test and no technician.
3. **Predicts.** Says how long each appliance has, with an honest range around
   the answer, reported from the cautious end.
4. **Ranks.** Puts the estate in the order to deal with it, and says why.
5. **Guides.** Tells the person at the fridge what to do now, in numbered steps
   taken from the engine's own verdict.
6. **Controls decisions.** Protective steps happen at once and are reviewed
   afterwards; decisions to discard, release or move stock need a manager's
   signed approval first, and the system will not record them without it.
7. **Plans.** For stock that has to move, chooses the road by vaccine damage
   and, more valuably, the day and hour to leave, with official weather
   warnings applied hour by hour.
8. **Proves and checks itself.** Issues signed certificates, keeps a signed
   audit trail of every action, and writes down every prediction before the
   outcome so its own accuracy can be measured.

## 5. Who it is for

| User | Their question | Where they find the answer |
|---|---|---|
| Nurse or pharmacy assistant at the fridge (Clinical User) | "Which fridge do I empty first, how long do I have, and what do I do?" | Cold Chain Monitor, AI Advisory, Action Requests |
| Facility manager or district pharmacist (Manager) | "Do I approve this discard? What moves where, and when should the van leave?" | Action Requests, Interruption Simulator, Dispatch & Routing |
| System administrator (Administrator) | "Who did what? Are the keys set? Is the data intact?" | Audit Trail, System, Data, Users |
| Cold-chain or quality manager, auditor | "Can you prove this batch stayed cold, and who decided to discard it?" | Certificate, signed action requests, audit trail |
| Programme manager | "How accurate are these predictions?" | Validation |
| Provincial stock system (SVS / RxSolution) | "What is the disposition, and on what evidence?" | Stock disposition event with the evidence hash |

**Context:** the South African Expanded Programme on Immunisation, about 3,500
public health facilities, plus blood held in hospital blood fridges. Designed
for the facilities with the least reliable power, connectivity and technical
support, because that is where the risk and the wastage are highest.

# Part B. The system

## 6. Architecture

### 6.1 Three parts

| Part | What it is | Where it runs |
|---|---|---|
| Device | A probe node per fridge or cooler box and a room sensor per room: ESP32-S3 with a LoRa radio and a TMP117 sensor, sending readings over LoRaWAN to one gateway, buffering 24 hours through outages, and sounding a local alarm | At the appliance |
| Service | The prediction and records engine: a FastAPI service with 71 endpoints over a domain library of 24 modules, and a durable store | The district or depot computer, 127.0.0.1:8000 |
| Platform | The web application people use: Django, served by Waitress, with sign-in, roles, 12 tabs and its own database for accounts, approvals and the audit trail | The same computer, 127.0.0.1:8080 |

A Kedro data pipeline (7 pipelines, 27 nodes) builds the national facility
register and road graph and runs the offline analyses (twins, storage risk,
routing, validation). A command-line tool, `coldproof-build`, handles every
step that touches the network, key generation and plain-language database
reports.

### 6.2 How the layers depend on each other

The dependency direction is strict: the platform calls the service; the service
and the pipeline call the domain library; the library depends on nothing above
it. The platform never computes a verdict itself, so there is exactly one place
where each number is worked out.

| Layer | Main components |
|---|---|
| Presentation | Django platform (accounts, audit, portal apps; one view module per tab); htmx for live panels; uPlot charts; Leaflet trip map |
| Service | REST endpoints; in-memory appliance state; auto-calibration loop; forecast-and-score loop |
| Domain library | potency, storage_risk, digital_twin, priority, stock, routing, road_names, trip_planner, telematics, sensors, weather_engine, saws, weather_warnings, custody_record, certificate_pdf, pdf, store, validation, ai_advisor, facilities, sa_boundary, estate_sim, data_sources, road_network |
| Data | Service store (SQLite, schema v5, 12 tables); platform database (SQLite, accounts, roles, action requests, privacy decisions, audit trail); road graph bundle; facility registry |

### 6.3 Deployment

Everything runs on one ordinary computer, which is the point for a clinic or
district office with unreliable power and connectivity.

| Process | Command | Port |
|---|---|---|
| Service | `uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000` | 8000 |
| Web platform | `uv run python web/serve.py` (Waitress) | 8080 |
| Probe feed (demonstration) | Start live feed button, or `uv run python -m app.local_probe_feed --all` | none |
| ChirpStack LoRaWAN network server (hospitals) | `docker compose --env-file lorawan.env up -d` in `deploy/lorawan/` | gateway UDP 1700; console 127.0.0.1:8081 |
| LoRaWAN bridge (hospitals) | `uv run python -m app.lorawan_bridge` | ChirpStack's broker on 127.0.0.1:1883 |
| MQTT bridge (Wi-Fi development nodes) | `uv run python -m app.mqtt_bridge` | broker 8883 (TLS) |

Both processes listen only on the local machine. A container build
(`Dockerfile`, `docker-compose.yml`) exists for the service and pipeline, with
secrets kept out of the image.

| Scale | Deployment | Status |
|---|---|---|
| One facility, 1 to 5 appliances | One computer, SQLite | Runs today |
| One district, 10 to 50 appliances (about 14,400 readings a day) | One computer, SQLite | Runs today |
| One province, hundreds of appliances | Same schema on PostgreSQL | Written for, not run at this volume |
| National, about 385 million readings a year | PostgreSQL with partitioning | Designed for, not built |

### 6.4 Size of the build

| Area | Lines of Python (approximate) |
|---|---|
| Domain library | 14,200 |
| Pipelines, CLI, hooks | 3,050 |
| Service and field apps | 7,400 |
| Web platform (excluding tests and migrations) | 6,200 |
| Tests | 11,000 |
| Probe firmware | 415 lines of C++ |

## 7. The platform: sign-in, roles and tabs

### 7.1 Roles

Every page needs an account. Each account has one of three roles, and every
route checks the role on the server; hiding a link is never the control. The
role matrix is one file (`web/portal/rbac.py`), rebuilt into the database on
every update, so a permission added by hand is taken away again and the change
is audited.

| Permission | Clinical User | Manager | Administrator |
|---|---|---|---|
| See the Cold Chain Monitor and each appliance's record | Yes | Yes | Yes |
| Record stock going in and out (used) | Yes | Yes | Yes |
| See guidance and plain-language explanations (AI Advisory) | Yes | Yes | Yes |
| Submit action requests, record protective actions | Yes | Yes | Yes |
| Approve, reject or review action requests (signed) | | Yes | Yes |
| Record discards, transfers, returns and corrections without a request | | Yes | Yes |
| Register, update, decommission and restore appliances | | Yes | Yes |
| Run interruption simulations | | Yes | Yes |
| Weather and warnings; dispatch and routing | | Yes | Yes |
| Raise, seal and confirm consignments | | Yes | Yes |
| Digital twins and recalibration | | | Yes |
| Validation suite and forecast accuracy | | | Yes |
| Audit trail: read, check, export | | | Yes |
| System settings and key tests; Data browser | | | Yes |
| Users: create, set role, unlock, reset authenticator, deactivate | | | Yes |
| Start the demonstration feed; purge an appliance | | | Yes |

### 7.2 The twelve tabs

| Tab | Role | Purpose |
|---|---|---|
| Cold Chain Monitor | All | The estate in priority order, live; stock in and out; register and retire appliances |
| AI Advisory | All | What to do now for one appliance, the actions to record or request, and a plain-language explanation |
| Action Requests | All | Protective actions recorded and executive decisions requested, approved, rejected, carried out and printed |
| Interruption Simulator | Manager and above | What would happen if cooling stopped for a given time and cause |
| Digital Twins | Administrator | Each appliance's learned warming rate, its uncertainty and its calibration history |
| Dispatch & Routing | Manager and above | Plan a move, evaluate a mixed load, rank departure times, custody certificates |
| Weather & Ambient | Manager and above | Conditions, forecasts and official SAWS warnings for a facility or route |
| Validation | Administrator | The 20-check validation suite and the system's own forecast accuracy |
| Audit Trail | Administrator | Every recorded action as a sentence, filtered, chain-checked and exported |
| System | Administrator | Which settings and keys are loaded, and a live test of each provider |
| Data | Administrator | Read-only browser of both databases and their data models, with CSV export |
| Users | Administrator | Accounts, roles, lockouts, authenticators, privacy status |

Every page also offers **Help & training** (manuals, guides and printable
forms), **My information** (section 17) and **Change password**.

### 7.3 Behaviour that matters in a clinic

- **Live panels refresh silently.** The monitor refreshes every few seconds by
  updating the page in place: no blink, the scroll position is kept, an open
  panel stays open, and anything typed into a form is never wiped by a refresh.
  If a refresh fails (a slow or busy service), the last good picture stays and
  is marked stale rather than being replaced by an error.
- **Automatic refreshes do not keep a session alive**, so a screen left open on
  a shared computer still signs out after 15 minutes without a person using it.
- **Training gates.** A Manager must confirm the training guide on screen before
  the Interruption Simulator or Dispatch & Routing opens. The platform records
  who confirmed, when and which version.
- **Failure is shown, not hidden.** "Service offline" in the sidebar, a clear
  message when a key is missing, and every server error written with its cause
  to `logs/platform-errors.log` for the administrator.
## 8. How it works, screen by screen

### 8.1 Cold Chain Monitor: what is happening now

- A banner names the single appliance to go to first, or says nothing needs
  action, with a count of doses exposed.
- Appliances are listed **in the order to deal with them**. Four tiers: **Act
  now** (damaged, or under 30 minutes from a limit), **At risk** (outside a
  limit, or under 90 minutes), **Watch** (stale feed, no probe, or a verdict the
  sensor cannot fully support) and **Nominal**.
- The order is tier, then least time left, then doses. It is deliberately
  **not** a weighted score, which would let 6,000 comfortable doses outrank 120
  doses twelve minutes from a limit. Every card says why it sits where it does.
- Each card shows the current temperature against the limits that govern it,
  the mean kinetic temperature, the heat budget used (for blood, the time
  allowance used), the **margin if cooling stops** (to the upper limit, or to
  the lower limit when the room is colder than the fridge), the learned warming
  rate and how it was obtained, a chart of the probe trace with its limits, the
  verdict (USABLE, REVIEW, DISCARD), the probe's capability, and a **What should
  I do?** button.
- An appliance with no probe is never shown as healthy.
- **Stock by batch.** Each delivery is recorded as its own batch (product,
  quantity, lot, expiry, packaging, arrival temperature, consignment number,
  heat already used). Each batch counts only the readings from its own time in
  the fridge, so fresh vials put in after damaged ones are taken out start
  clean. The card lists every batch with its estimated vial temperature, how
  fast it is ageing, its budget used and its status, and shows what a power cut
  now would cost each batch. The appliance's status is its worst batch.
- **Taking stock out** asks why: used, discarded, transferred, returned or
  correction. Discarded, transferred and returned need an approved action
  request number from a Clinical User (section 8.3); corrections are recorded
  by Managers only.
- **Registering a fridge and filling it are two different acts.** Registration
  describes the unit (facility, the products it may hold, its alarm band, how it
  behaves when the power goes); stock goes in separately.
- Register, decommission (reversible, deletes nothing), restore, and purge
  (confirmed, reports exactly what it destroyed).
- **Demonstration controls.** The estate starts empty, because an estate that
  appears by itself is configuration pretending to be data. **Load
  demonstration estate** registers eight example appliances across five
  facilities (section 19.1). **Start live feed** runs each of them on its own
  thermal model in real time, and buttons cut the power, restore it or open a
  door on one unit. Every simulated reading is marked SIMULATED and can never
  count as evidence.

### 8.2 AI Advisory: what to do now

For the chosen appliance the tab shows three things, kept apart:

1. **What to do now.** Numbered steps built by the deterministic engine from its
   own verdict: a freeze excursion, a DISCARD verdict, an Act-now or At-risk
   tier, a REVIEW verdict, a cold room. The steps are the same for every role and
   never depend on a language model. They protect the stock and tell the
   facility manager; they never give a nurse a manager's decision.
2. **Record it or ask for a decision.** The actions that fit the situation, each
   marked **do now, review after** (protective) or **needs approval first**
   (executive), with a button that opens the request already filled in.
3. **Explain it in plain language.** A short written explanation of the numbers.
   It comes from a small local language model when one is installed (offline,
   on the computer's processor) and from a written template otherwise. The model
   is allowed to write only two sections, "Situation" and "What the numbers
   mean"; anything else it writes, such as its own list of recommended actions,
   is removed in code, and the briefing ends with the same general steps the
   engine gave. **The engine decides; the model only explains.** At most two
   explanations are written at once, one per person, so a slow model cannot
   hold up the platform.

### 8.3 Action Requests: protect first, decide with approval

| Kind | Actions | Rule |
|---|---|---|
| Protective | Move stock to a packed cooler box; quarantine stock; prepare backup cooling; report the appliance to maintenance | Done at once and recorded. A Manager reviews and signs afterwards. Never waits for approval, because a fridge with four minutes of margin cannot wait for a signature |
| Executive | Discard stock; release REVIEW stock for use; transfer to another facility; return to the depot; take an appliance out of service | Requested with the reasons, then **approved or rejected by a Manager's signature** before anything happens |

How it is enforced:

- A request records who asked, why, urgency, batch and doses where known, and
  a **snapshot of the monitor at that moment** (temperature, limits, verdict,
  priority, margin, MKT, heat budget, freeze flag, reading source). Its content
  is fingerprinted (SHA-256) on submission, and it gets a number such as
  AR-2026-0001.
- A Manager signs by typing the current code from their authenticator app. The
  signature is an HMAC over the fingerprint, the decision, the signer and the
  time. If the stored request is changed afterwards, the page and the printable
  form say the signature no longer verifies.
- Nobody signs their own request. A rejection needs a reason. A wrong code signs
  nothing, is audited, and counts towards the account lockout.
- **The stock gate.** A Clinical User cannot record stock as discarded,
  transferred or returned without quoting an approved request for that
  appliance and that action. The approval covers only the batch and the number
  of doses on the request, can be quoted only by the requester or a Manager, and
  is used once: it is claimed before the removal is recorded and handed back if
  the removal fails. The removal marks the request "carried out" and carries its
  number into the batch record.
- Managers see a red count on the tab when requests wait for them. Each request
  has a printable form with signature lines and fingerprints, and a paper form
  covers a system outage.

### 8.4 Interruption Simulator: what would happen if

Choose how long, what caused it, and the conditions (for example a 40 °C
heatwave or a busy clinic with many door openings). The cause changes the
**shape** of the duration:

| Cause | Duration model | Spread | Cooling returns with power |
|---|---|---|---|
| Eskom load reduction (published window) | Normal around the stated length | 0.20 h standard deviation | Yes |
| Planned municipal maintenance | Lognormal, stated length is the median | 0.30 (log scale) | Yes |
| Unplanned distribution fault | Lognormal | 0.65 | Yes |
| Appliance or compressor failure | Lognormal | 0.95 | **No** |
| Cause not stated | Lognormal (conservative) | 0.50 | Yes |

A Monte Carlo simulation plays the interruption out up to 20,000 times per
appliance, drawing the duration, the room temperature, the starting point in
the compressor cycle and the door openings, and integrating the fridge's own
thermal model through each. It reports **likelihood beside severity**: the
chance of a breach, the chance of a freeze, time-to-breach percentiles, peak
temperatures and heat budget consumed. Each appliance is then triaged against
the **95th percentile** of the duration, not the stated one:

| Margin against the p95 horizon | Recommended action |
|---|---|
| Breach probability under 15% | Monitor (or no action) |
| Margin reaches the horizon | Monitor: it survives on its own thermal mass |
| 30 minutes or less | Evacuate stock now |
| 30 to 90 minutes | Stage backup cooling |
| More than 90 minutes but short of the horizon | Prepare contingency |
| No stock inside | No stock to protect |

With **Apply SAWS weather warnings** ticked, a heat or cold warning naming an
appliance's municipality raises or lowers that facility's room temperature for
the share of the outage it covers.

### 8.5 Digital Twins: what has been learned

Each appliance's learned warming rate, **how uncertain it is**, every
calibration it has had (accepted or rejected, with the reason), a forecast, and
whether it is drifting. A rising warming rate means a failing seal or
compressor, found before it costs a batch. A twin learned only from simulated
data may shorten a margin but is never allowed to lengthen one.

### 8.6 Dispatch & Routing: moving stock

- Appliances holding stock that should move appear with **Plan a move**, which
  fills in the origin, product and doses.
- **Mixed loads**: each product is judged at the shared temperatures and the
  consignment is only as safe as its weakest product, which is named.
- **The road is chosen for the vaccine**: the cost of a road is the heat damage
  the cargo would take on it, priced against that product's own heat budget.
- **Departure planning**: ranks departure slots across a 16-day hourly
  forecast, under conditions from "as forecast" to "worst case". Timing moves
  peak cargo temperature by about 2 °C in our tests; road choice by a fraction
  of a degree.
- **SAWS warnings, slot by slot**: every official warning that names a stop on
  the route, or a road it uses, is applied only to the slots whose hours it
  overlaps. Orange or red rain, flooding or snow makes a slot **not advised**,
  so a clean slot is recommended first when one exists.
- A map coloured by predicted cargo temperature, with the road name and
  temperature under the pointer.
- **Proof of cold**: raise a consignment, record events, seal at dispatch,
  confirm on delivery, verify, download (section 11).

### 8.7 Weather & Ambient

Current conditions and a route profile, always naming the provider that
answered: OpenWeatherMap, then Open-Meteo, then a labelled climatology curve
marked NOT A FORECAST. Above them, the **official SAWS severe-weather warnings**
for the chosen facility: event, impact level and colour band, area, why it
applies, and the public instruction. Warnings are never invented; until the
SAWS key is live they can be shown from a file of simulated warnings, and every
screen then says SIMULATED.

### 8.8 Validation

The 20-check validation suite, run on demand, which publishes its own failures
and skips; and **predict, then check**: every forecast is written down before
the outcome and scored afterwards (mean absolute error, bias, 95% interval
coverage), counting real instruments only.

### 8.9 Administration: Audit Trail, System, Data, Users

- **Audit Trail.** Every sign-in, page opened, change, approval, export and
  refusal, written as a plain sentence ("mgr approved and signed request
  AR-2026-0001 (Discard stock on JOZ-FRIDGE-03)"), chained to the entry before
  it and signed with a key. Filter by person, kind, outcome, dates and target;
  **Check the chain** recomputes every entry and says where it breaks if it
  does; CSV export of what the filters show. Entries cannot be edited or deleted
  by anyone.
- **System.** Where each setting was read from, which keys are set (never the
  key itself, only its last four characters and length), the weather provider
  in use, degraded modes, and **Test every key now**.
- **Data.** Every table in both databases with its data model and its rows,
  newest first, filterable, with CSV export. Read-only. Password hashes,
  authenticator secrets and session contents are never shown.
- **Users.** Create accounts (a one-time password is shown once), set roles,
  unlock, reset an authenticator, deactivate and reactivate, and see who has
  confirmed the privacy notice.

## 9. What it monitors: products and their rules

### 9.1 The catalogue

| Product | Vial monitor | Storage window | Freeze-sensitive | How its verdict is decided |
|---|---|---|---|---|
| Hexavalent (DTaP-IPV-Hib-HepB) | VVM7 | 2 to 8 °C | Yes | Heat budget; freeze rule |
| Hepatitis B (birth dose) | VVM30 | 2 to 8 °C | Yes | Heat budget; freeze rule |
| Pneumococcal conjugate (PCV13) | VVM30 | 2 to 8 °C | Yes | Heat budget; freeze rule |
| Human papillomavirus (HPV) | VVM30 | 2 to 8 °C | Yes | Heat budget; freeze rule |
| Rotavirus (oral) | VVM14 | 2 to 8 °C | Yes | Heat budget; freeze rule |
| Measles-rubella (MR) | VVM14 | 2 to 8 °C | No | Heat budget |
| BCG | VVM30 | 2 to 8 °C | No | Heat budget |
| Oral polio (bOPV) | VVM2 | 2 to 8 °C | No | Heat budget |
| Tetanus-diphtheria (Td) | VVM30 | 2 to 8 °C | Yes | Heat budget; freeze rule |
| Whole blood / packed red cells | None | 2 to 6 °C | Yes | Time above window; 10 °C ceiling; freeze rule |

Product constants are programme-level defaults from labels and WHO
prequalification, and are to be checked against each product's package insert
before operational use.

### 9.2 How a vaccine verdict is reached

In order, the first rule that applies decides:

1. **Freeze excursion**: 15 unbroken minutes at or below −0.5 °C for a
   freeze-sensitive product. DISCARD. Irreversible, never reset.
2. **Heat budget exhausted**: 100% of the product's VVM heat budget used.
   DISCARD.
3. **Heat budget half used**: 50% or more. REVIEW, use this stock first.
4. Otherwise USABLE, with the MKT and budget reported.

A sensor that cannot measure what the rule needs holds the verdict back: a probe
that cannot read below 0 °C cannot certify "no freeze", so the stock is REVIEW,
not USABLE.

### 9.3 Blood: red cells

Red cells have no vial monitor and no gradual potency loss: a unit either stayed
within the rules or it did not. The rules, checked against published standards
on 24 September 2026:

| Rule | Value | Source |
|---|---|---|
| Storage window | 2 to 6 °C | UK Guidelines for the Blood Transfusion Services; SANBS practice |
| Ceiling | Never above 10 °C, in storage or transport. One reading above it: DISCARD | AABB Standards (1 to 10 °C in transport); UK guidelines |
| Time above 6 °C | Any time: REVIEW (quarantine and refer). More than 30 minutes in total: DISCARD | The common 30-minute rule. A configurable programme default, not a blood-service figure |
| Freezing | 15 unbroken minutes at or below −0.5 °C: DISCARD (haemolysis) | |

For blood the card shows **Time allowance used** (the share of the 30 minutes
already spent above 6 °C) in place of a heat budget, and no "ageing" figure,
because there is no published ageing rate to base one on. The monitoring,
margin, simulation, triage and action requests work exactly as for vaccines,
judged against 6 °C. The demonstration estate includes a blood bank refrigerator
(MAN-BLOOD-01).

**Not covered, and not claimed:** platelets (kept at 20 to 24 °C with agitation,
harmed by cold) and plasma (kept frozen). Each needs its own appliance type and
rules. The rules above must be confirmed against the issuing blood service's
procedures (SANBS or WCBS) before real use.

## 10. The science

### 10.1 In plain words

| Idea | Plain version | Why it matters |
|---|---|---|
| Newton's law of cooling | A fridge without power warms quickly at first, then more slowly, at a rate set by one number, **k** | k is a property of this appliance: its insulation, how full it is, its door seal |
| Latent heat | Ice holds temperature while it melts, so ice-lined fridges and packed cooler boxes hold before they warm | Without it, holdover is underestimated about tenfold |
| Learning from outages | Every power cut and long door opening is a free measurement of k | Folded in with a Kalman filter, so one odd afternoon cannot throw the estimate |
| Arrhenius kinetics | Heat damage speeds up with temperature in a known way | Gives mean kinetic temperature and a **heat budget** calibrated to WHO VVM categories |
| Freezing | A threshold, not a budget | Tracked separately, never reset |
| Vials lag the air | Vials in a carton warm and cool more slowly than the air the probe measures | An estimated vial temperature is shown; the verdict is the worse of the air-based and vial-based figures |

### 10.2 The formulas

- **Newton cooling with an ice reserve.** Without power the load holds at its
  starting temperature for the reserve time *R*, then
  T(t) = T_room + (T_start − T_room) · e^(−k (t − R)). The reserve scales with
  how hard the room pushes: R = R_rated · (T_ref − T_load) / (T_room − T_load),
  capped. The time to reach a limit L is the exact inverse:
  t = R + ln((T_start − T_room) / (L − T_room)) / k, or "never" when the room is
  inside the limit.
- **Mean kinetic temperature** (ICH Q1A(R2), USP chapter 1079):
  MKT = (ΔH/R) / −ln( Σ tᵢ e^(−ΔH/(R Tᵢ)) / Σ tᵢ ), with ΔH/R = 10,000 K, computed
  incrementally so a long history never has to be re-read.
- **Heat budget.** Each WHO vial monitor category publishes two points (days to
  the endpoint at 37 °C and at 25 °C, WHO/PQS/E006/IN05.4). The activation
  energy of each category follows from those two points, and budget used is the
  Arrhenius-weighted exposure above the label limit, divided by the category's
  days at 37 °C. A VVM30 product reaches 100% after 193 days at 25 °C, exactly
  as the specification says.
- **Learning k.** A warming episode is fitted by least squares on the log of the
  temperature gap; the estimate of ln k is updated with a Kalman filter, so each
  new episode narrows the uncertainty in proportion to its quality. Episodes
  from simulated data are recorded but cannot make a twin "field calibrated".
- **Vial lag.** The vial temperature follows the air through a first-order lag
  whose time constant depends on the packaging chosen when the stock went in.

### 10.3 How the fridge model and the vial model connect

1. The **fridge model** says what the air inside will do in an outage.
2. The **vials** follow the air with a delay set by packaging.
3. **Arrhenius kinetics** turns each vial temperature into a speed of ageing. At
   12 °C a vaccine ages about 2.4 times as fast as at 5 °C; above 8 °C that
   ageing is taken from its heat budget, and at 37 °C oral polio vaccine spends
   about 2% of its budget every hour.
4. **Each batch** is aged along the fridge's curve from where it already stands.
   In the same fridge and the same outage, a fresh batch may come through
   untouched while a batch that has used 45% of its budget reaches REVIEW a few
   hours after the air breach. Batches are ranked so the one to move first is at
   the top.

Crossing the limit is when to act, not the moment the stock is lost. **There is
no single "spoiling temperature"**: 8 °C is a label limit, not a destruction
point. Oral polio vaccine (VVM2) and hepatitis B (VVM30) in the same cooler box
spend their budgets about fifteen times apart, which is why a mixed load is
judged by its weakest product.

**Typical warming rates**

| Appliance | Typical k per hour | Holds for |
|---|---|---|
| Ice-lined refrigerator, full, sealed | 0.10 to 0.25 | Many hours |
| Domestic fridge, full, good seal | 0.40 to 0.90 | A couple of hours |
| Domestic fridge, near-empty or bad seal | 1.20 to 2.50 | Minutes |
| Cooler box with the ice used up | 3.0 and above | Essentially unprotected |

## 11. The certificate: proof of cold

### 11.1 What it proves

1. **The record has not been altered.** Every event is chained to the previous
   one with a SHA-256 fingerprint. Change any entry and every later one stops
   matching.
2. **The depot closed the record.** The chain is signed at dispatch with a key
   held by the depot.
3. **The receiving clinic agrees it arrived.** The clinic countersigns on
   delivery with its own key, over the depot's signature.

### 11.2 Two states

| State | Meaning | The document shows |
|---|---|---|
| Provisional | Sealed at the depot; nobody has confirmed receipt | Journey, temperatures, events. **Verdict withheld** |
| Final | The receiving facility countersigned | Everything, including the verdict: SAFE TO USE, CHECK BEFORE USE or DO NOT USE |

The verdict is withheld rather than shown with a caveat, because people act on
the verdict and skip the caveat. The record is signed and not encrypted: an
audit record that becomes unreadable when a key is lost is worse than one
anybody can read and nobody can forge.

### 11.3 Safeguards, each tested

- Only the facility the stock was sent to can confirm it.
- A wrong key is refused and nothing is stored; the real clinic can still
  confirm.
- A clinic with its own key configured must enter it.
- A consignment is sealed once and confirmed once.
- A copy of a certificate with edited contents fails verification.
- Without a configured signing key the service uses a demonstration key and
  every certificate says so on its first page.

### 11.4 Two downloads and one message

The **JSON** is the evidence the signatures cover. The **PDF** is the same
record for a pharmacist or auditor: a plain-language first half (verdict, what
was delivered, the journey, the temperatures, events as sentences) and a
checking half (signatures, fingerprints, the SHA-256 of the JSON). It is
produced by the system's own dependency-free PDF writer, so it works on a clinic
computer with nothing extra installed. Sealing also emits a **stock disposition
event** (usable, review or discard, reason, MKT, heat budget used, freeze flag,
evidence hash) shaped for the Stock Visibility System or RxSolution; connecting
it needs a provincial test instance.

## 12. Hardware and sensors

### 12.1 The probe node

| Item | Prototype (today) | Field unit (planned) |
|---|---|---|
| Microcontroller | ESP32 (Wi-Fi), for development | Heltec WiFi LoRa 32 (V3): ESP32-S3 with SX1262 LoRa radio and LiPo charger |
| Sensor | DHT22 | TMP117 (±0.1 °C class) or SHT4x |
| Transport | MQTT, TLS switch in firmware | LoRaWAN 1.1 (OTAA, EU868) to the hospital's own ChirpStack through one gateway; firmware built (`hardware/lorawan_node/`) |
| Offline behaviour | Buffers and replays readings with their original timestamps and sequence numbers | Confirmed uplinks; 24 hours kept and resent |
| Local alarm | None | Buzzer and light at the appliance, with or without the network |
| Power | USB supply | USB supply plus LiPo cell (charger on the board) |
| Enclosure | Bench | Sealed plastic enclosure outside the cabinet, probe lead through the door seal |

Components cost **R400 to R800** per node at September 2026 supplier list prices
(ESP32 board, sensor board, sealed enclosure, probe lead, battery and charger,
power supply), for the Wi-Fi design. The LoRaWAN design swaps the board for a
Heltec V3 and adds a buzzer, an estimated R670 to R1,200 per node plus one
gateway per site (about R4,000 to R6,000), to be confirmed with supplier quotes
(see the technical architecture report, 21.2). The firmware
(`hardware/lorawan_node/`) is the same on every node; the appliance identity is
a device tag in ChirpStack and each node has its own keys. Why LoRaWAN rather
than Wi-Fi: the node needs no hospital network, one gateway covers a building,
and with the server and gateway on one UPS, readings keep flowing through a
power cut (`docs/LORAWAN_SETUP.md`). A Wokwi circuit
simulation is available, and its readings are tagged so they can never become
evidence. Facilities that already own loggers can feed the system through HTTP
or a CSV export instead.

### 12.2 What a sensor may certify

The system knows each sensor family's range and accuracy and will not let a
reading claim more than the sensor can support.

| Sensor | Range | Accuracy | What it may support |
|---|---|---|---|
| DHT11 | 0 to 50 °C | ±2 °C | Cannot certify "no freeze"; verdicts held at REVIEW |
| DHT22 | −40 to 80 °C | ±0.5 °C | Development and demonstration; just meets the WHO PQS bar with no margin |
| DS18B20 | −55 to 125 °C | ±0.5 °C | As DHT22 |
| SHT4x | −40 to 125 °C | ±0.2 °C | Field use |
| TMP117 | −55 to 150 °C | ±0.1 °C | Field use, the planned choice |
| PT100 | −200 to 600 °C | ±0.15 °C | Reference and freezer use |

WHO PQS asks for ±0.5 °C over 2 to 8 °C.

## 13. Data: what is stored and where

### 13.1 The service store (schema v5)

| Table | Holds |
|---|---|
| appliance | Each registered unit: facility, products, thermal constants, alarm band, sensor, who registered it, decommissioning |
| reading | Every reading with its measured and received time, temperature, humidity, **origin** and sensor. Repeated deliveries cannot be stored twice |
| stock_batch | Each delivery into a fridge and its removal, with reason. Exposure is rebuilt from readings, never stored twice |
| calibration | Every calibration attempt, accepted or not, with the reason |
| forecast | The predict-then-check ledger: prediction, band, outcome, error |
| consignment, custody_entry, certificate | The custody chain, one row per entry, and the certificate byte for byte |
| weather_warning | Every SAWS warning message received, so a warning that shaped a decision can be produced later |
| position, event, schema_version | Vehicle positions, the service's own event log, migrations |

### 13.2 The platform database

Accounts and roles; profiles (lockout state, encrypted authenticator secret,
scrambled staff number where consented); privacy decisions (append-only);
training confirmations; action requests and signed decisions; the audit trail.

### 13.3 Provenance

Every reading carries its origin to disk: `hardware`, `field`, `physical_probe`
and `holdover_test` are real; `local_sim`, `simulator`, `wokwi` are simulated;
`unspecified` is never assumed real. Screens label each (GENUINE HARDWARE PROBE,
SIMULATED FALLBACK FEED, SIMULATED DEVICE, UNDECLARED PROBE), and `/health`
reports the share of stored readings from real instruments. On the
demonstration instance that share is zero, and it says so.

### 13.4 Inspecting and reporting

Administrators browse every table read-only on the Data tab and export CSV. On a
central PostgreSQL deployment a database administrator should report from the
database directly with a read-only account (pgAdmin, SQL, Metabase or Power
BI). `coldproof-build --report <name>` gives plain-language database reports
with no SQL. Every export from the platform is written to the audit trail.

## 14. Integration with the health system

| Interface | Status | Detail |
|---|---|---|
| REST API (JSON) | Built | 71 endpoints for every function, token-protected |
| LoRaWAN sensor ingest | Built | ChirpStack v4 on the server, per-node keys, EU868; bridge to the same ingest endpoints |
| MQTT sensor ingest | Built | Wi-Fi development nodes: per-device topics, TLS, public brokers refused |
| HTTP sensor ingest and logger CSV import | Built | Lets existing loggers feed the system |
| Vehicle positions (Traccar / OsmAnd) | Built | For an integration; the platform leaves live tracking to the fleet's own tracker |
| SAWS warnings (AfriGIS API) | Built, live verification pending | OAuth2; feed and 31-day history |
| Weather forecasts (OpenWeatherMap, Open-Meteo) | Built | With a labelled fallback |
| Stock disposition message for SVS / RxSolution | Message built, not connected | Needs a provincial test instance |
| HL7 FHIR resources (Device, Observation, SupplyDelivery) | Planned | After the pilot, following the National Health Normative Standards Framework |
| District health information system indicators | Planned | Monthly excursions, doses at risk, completeness |

In daily work: the nurse's twice-daily chart becomes a live screen that says
which fridge to deal with first and what to do; the discard decision becomes a
signed request with the readings attached; the depot's dispatch note becomes a
sealed, countersigned certificate.
# Part C. Trust

## 15. Honesty by design: what is real and what is simulated

### 15.1 Real

- The degradation science (published methods, applied conventionally).
- Product constants from labels and WHO prequalification.
- **1,831 real health facilities**, all nine provinces.
- **The national road network**: about 1.6 million nodes and 1.66 million road
  segments, 271,549 km, with real road names.
- The real national boundary, with Lesotho and Eswatini handled correctly.
- Live weather when a network is available.
- Every calculation, the learning, the routing, the planner, the approvals, the
  certificate and the cryptography.

### 15.2 Simulated, and labelled everywhere

- Fridge readings in the demonstration (`local_sim`, shown as SIMULATED).
- Fridge thermal constants start from published indicative figures.
- Wokwi circuit builds (`wokwi`).
- Room temperature when offline (labelled climatology, NOT A FORECAST).
- SAWS warnings until the live key is verified (a file of simulated warnings in
  the exact AfriGIS format, marked SIMULATED).

### 15.3 The rules that keep them apart

- Every reading carries its origin to disk, and nothing can change it.
- A model fed only simulation is permanently `synthetic_only` and can **never
  lengthen a safety margin**.
- A sensor cannot certify what it cannot measure.
- No road graph means a dashed line labelled an estimate, never a route.
- A check that cannot run is reported as SKIPPED, never as passed.
- `/health` states how many stored readings came from real instruments.

## 16. Security

### 16.1 Controls in place

| Area | Control |
|---|---|
| Access | Sign-in on every page; three roles checked on the server for every route; tests request every tab and action as every role |
| Passwords | Argon2 hashing; at least 12 characters, not common, not all digits, not like the username; a one-time password for new accounts that must be changed at first sign-in |
| Second factor | Authenticator app (TOTP, RFC 6238) for Managers and Administrators; a code can be used only once; the secret is encrypted in the database |
| Lockout and rate limit | Five failures (passwords, sign-in codes or approval codes) lock an account for 15 minutes; a locked account answers exactly like a wrong password, so a lock does not reveal a username; 20 sign-in attempts per address per 5 minutes |
| Sessions | 15 minutes idle (automatic refreshes do not count), 8 hours absolute, ended when the browser closes; HTTP-only, SameSite=Strict cookies; the session key changes at sign-in and after the second factor, and nothing carries over from an earlier sign-in |
| Audit | Every sign-in, page, change, approval, export and refusal, hash-chained and HMAC-signed; a chain check; entries cannot be edited or deleted; the person who did it is named even for changes made through system events |
| Decisions | Executive stock decisions need a signed approval tied to batch and doses, usable once; separation of duties enforced (nobody approves their own request) |
| Custody | Hash-chained records, two signatures under two keys held by two parties, seal once, confirm once, destination only |
| Service | Token required on every route except `/health`; the service refuses to answer at all without one unless open mode is chosen on purpose; probes get a narrower token that opens only the ingest routes; appliance identifiers checked; cross-origin access off; listens only on the local machine |
| Web | Content security policy with no inline scripts, clickjacking and MIME protections, CSRF tokens, every name escaped (including road names on the trip map), a guard against spreadsheet formula injection on every CSV export, page numbers clamped |
| Secrets | Keys in a git-ignored `.env`; never shown in full on screen or in logs; kept out of container images; the example file holds no real values |
| Resilience | The model explanation limited to two at once so it cannot tie up the platform; errors logged with their cause |

### 16.2 The security review of 24 September 2026

An independent read-only review covered every view and its permission, CSRF,
escaping, SQL, exports, sign-in and sessions, headers, the service's routes,
secrets in logs and images, download file names and unbounded inputs. It found
17 points. **None gave access to someone without an account.** Every one is
fixed or was already covered, and each fix has a test
(`web/tests/test_web_hardening.py`).

| Finding | Severity | Fix |
|---|---|---|
| One approval could remove a different batch, in full, by anyone | Medium | Approval bound to its batch, dose count and requester; claimed once, atomically |
| "Correction" removed stock without approval | Medium | Corrections are for Managers only |
| The idle sign-out never happened while a page was open | Medium | Automatic refreshes no longer count as activity |
| Without a token the service answered everyone, on all network interfaces | Medium | Refuses without a token; local-only by default |
| The container image could include the weather key | Medium | `.dockerignore` keeps secrets and data out |
| Road names could inject markup into the trip map | Medium (suspected) | Names escaped; page data embedded safely |
| Approval codes could be guessed without limit | Low | Count towards lockout |
| An old second-factor flag could carry over after reactivation | Low | Cleared at every sign-in |
| Spreadsheet formula guard missed some characters and two exports | Low | One shared guard on every export |
| Very large page numbers caused an error | Low | Clamped |
| Locked and wrong-password answers differed | Low | Same answer |
| Proxy address header could be spoofed for the rate limit | Low | The proxy's own entry is used |
| User creation and role changes were audited without the administrator's name | Low | Named |
| Slow model explanations could occupy every platform thread | Low | Limited |
| Probes share one ingest token; identifiers were not checked | Low | Identifiers checked; per-device tokens remain open |
| Certificates can use the published demonstration key | Info | Already flagged on every certificate and on the System tab |
| htmx script evaluation | Info | Already disabled |

### 16.3 Gaps, stated

No HTTPS hosting yet (both processes listen only on the local machine, and a
TLS reverse proxy is needed before any networked use); keys sit in a
configuration file on one computer, which also holds both the depot's and the
clinics' keys; custody seals use HMAC-SHA256, and Ed25519 public-key signatures
are not built; no independent penetration test; PostgreSQL is written for but
untested; no automated backups yet; probes share one ingest token. The weather
key and signing key value that once sat in an example file are treated as
disclosed and must be rotated before use.

## 17. Personal information and POPIA

### 17.1 What is and is not processed

**No patient information at all.** The data model has no patient fields, and
free text containing a South African ID number (13 digits with a valid check
digit) is refused. **Staff information** is limited to what the work needs:

| What | Why | Ground |
|---|---|---|
| Username, name, role | Who may sign in and do what; names on signatures and training records | Legitimate interest and legal duties, s11(1)(c), (f) |
| Password hash, encrypted authenticator secret, lockout state | Account security | Security safeguards, s19 |
| Audit trail (action, time, address, browser) | Accountability for decisions on stock; detecting misuse | s11(1)(c), (f) |
| Privacy history, training confirmations, action requests | Proof of notice, training and decisions | s18, s11(1)(f) |
| Handler and receiver staff numbers on certificates | Tie a delivery to a person without a name | Scrambled (salted one-way hash) |
| Email address | Contact about the account | **Consent only**, s11(1)(a) |
| Staff number on the account | Match to employer records | **Consent only**, scrambled |

Consent is used only where refusing is a real option; the required items rest
on legitimate interest and legal duty, and people are told about them clearly.

### 17.2 What the software does

- **Notice before use (s18).** Everyone confirms the privacy notice at first
  sign-in, and again when it changes. It names the responsible party and the
  Information Officer, and it is readable before sign-in.
- **Optional data on consent only.** Administrators cannot enter anyone's email
  or staff number; people add their own on **My information**, and unticking
  deletes the value at once.
- **A history of choices.** Every confirmation and consent change is recorded,
  never edited, and written to the audit trail.
- **Access and correction (s23, s24).** **My information** shows everything the
  platform holds about the person and downloads it as a **readable PDF**.
- **Minimality (s10).** Staff numbers only scrambled; ID numbers refused; the
  Data tab hides password hashes, secrets and sessions.
- **Erasure at the end of retention (s14).** A command blanks names and email,
  removes the staff number, secret and password, deactivates the account and
  records the erasure; the username stays as a pseudonym in the audit trail.
- **Paper forms** carry a POPIA notice, and staff numbers were removed from them.

### 17.3 What the organisation must do

Register an Information Officer with the Information Regulator and put their
details in the configuration; confirm the grounds; set retention periods; tell
staff before rollout; sign an operator agreement with any host (s20, s21, and
s72 if hosted abroad); keep a security-compromise procedure (s22); list the
system in its PAIA manual; answer requests. The software supports each of
these; only the responsible party can do them.

## 18. Regulation and standards

**Medical device status: not yet determined.** The system makes no clinical
decision about a patient; it assesses stored medicine and recommends a
disposition, which suggests quality infrastructure rather than a medical
device, but that is our reading, not a regulator's. A formal **SAHPRA opinion**
will be requested before deployment. If it is classified as a device, the path
is SAHPRA's classification guidance and its 2025 guidance on AI and
machine-learning enabled devices, an ISO 13485 quality system and a section 22C
establishment licence. The deterministic engine is separable and auditable, the
language model is excluded from every decision, and a person signs every
executive decision; that is the basis of any submission.

| Standard | How ColdProof SA addresses it | Status |
|---|---|---|
| POPIA (Act 4 of 2013) | Section 17 | Built into the software; registration pending |
| WHO PQS temperature monitoring | ±0.5 °C sensor rule; freeze rule; VVM categories from WHO PQS E006 | In software |
| ICH Q1A(R2), USP chapter 1079 | Mean kinetic temperature to these definitions, tested against independent calculations | In software, tested |
| Blood storage rules (UK guidelines, AABB) | Section 9.3 | In software, tested; confirm with SANBS/WCBS |
| ECT Act (Act 25 of 2002) | Signed, hash-chained records and signed approvals designed to stand as evidence | By design; legal review planned |
| National Health Normative Standards Framework; HL7 FHIR | Guides the stock-system and reporting interfaces | Planned |
| ISO 13485 | Only if classified as a device | Depends on SAHPRA |

# Part D. Evidence

## 19. The demonstration scenario and its results

### 19.1 The demonstration estate

| Appliance | Facility | Type | Commissioned for | Probe |
|---|---|---|---|---|
| JOZ-ILR-01 | Jozini Clinic, uMkhanyakude (KZN) | WHO PQS ice-lined refrigerator | Hexavalent, measles-rubella, BCG | DHT22 |
| JOZ-FRIDGE-02 | Jozini Clinic | Domestic upright | PCV13, rotavirus | DHT22 |
| JOZ-FRIDGE-03 | Jozini Clinic | Domestic bar fridge, perished door seal | OPV, Td | DHT22 |
| MAN-ILR-01 | Manguzi Hospital Clinic (KZN) | Ice-lined refrigerator | Measles-rubella, hepatitis B | TMP117 |
| MAN-BLOOD-01 | Manguzi Hospital Clinic | Blood bank refrigerator, 2 to 6 °C | Red cells | TMP117 |
| GIY-FRIDGE-01 | Giyani Health Centre (Limpopo) | Domestic upright | Rotavirus, OPV | DHT22 |
| SPR-FRIDGE-01 | Springbok Clinic, Namakwa (NC) | Domestic upright | BCG, HPV | DS18B20 |
| NC-COOLER-01 | Northern Cape Provincial Depot, Kimberley | Passive cooler box | Hexavalent, red cells | TMP117 |

The facilities are real records from the national register. None has equipment
installed and none is involved in the project; they were chosen to show
behaviour in hot, rural and power-affected places. **Three appliances in one
room at Jozini, one outage, three different answers** is the story in one
sentence.

### 19.2 Storage triage from the analysis pipeline

Evening load reduction, 1.5 hours stated (planning horizon 109 minutes at p95),
with the stock levels used in the pipeline scenario:

| Rank | Appliance | Product | Minutes available | Breach probability | Action |
|---|---|---|---|---|---|
| 1 | JOZ-FRIDGE-03 | OPV | 6.5 | 100% | Evacuate stock now |
| 2 | SPR-FRIDGE-01 | BCG | 9.3 | 100% | Evacuate stock now |
| 3 | GIY-FRIDGE-01 | Rotavirus | 59.2 | 97% | Stage backup cooling |
| 4 | JOZ-FRIDGE-02 | PCV13 | 160.4 | 3% | Monitor |
| 5 | NC-COOLER-01 | Hexavalent | 615.2 | 0% | No action |
| 6 | MAN-ILR-01 | Measles-rubella | 1,894.8 | 0.1% | Monitor |
| 7 | JOZ-ILR-01 | Hexavalent | 2,080.3 | 0.1% | Monitor |

For an unplanned distribution fault of four stated hours the horizon is 686
minutes and JOZ-FRIDGE-02 moves from "monitor" to "prepare contingency" (73%
breach probability); for a compressor failure (1,673 minutes) the cooler box
moves too. **The margin belongs to the appliance; the cause decides what it is
judged against.** These margins come from indicative thermal constants and
demonstrate the method, not a measurement of a real fridge.

### 19.3 Routing and departure timing

| Leg | Road distance | Spread in peak cargo temperature from departure time |
|---|---|---|
| KZN depot (Mkondeni) to Jozini Clinic | 357.6 km | 2.01 °C |
| KZN depot to Manguzi Hospital Clinic | 426.5 km | 2.05 °C |
| Limpopo depot (Polokwane) to Giyani Health Centre | 183.1 km | 2.10 °C |
| Eastern Cape depot (Mthatha) to Lusikisiki Village Clinic | 115.9 km | 2.12 °C |
| Northern Cape depot (Kimberley) to Springbok Clinic | 765.8 km | 1.87 °C |
| Western Cape depot (Milnerton) to Beaufort West Clinic | 426.1 km | 2.03 °C |

Choosing when to leave moves peak cargo temperature by about **2 °C** on every
leg; choosing the road for a refrigerated van moves it by a fraction of a degree
(0.4% in an earlier measurement). The system says so and puts its weight on
timing. Auckland Park to Manguzi is **581.7 km** by road against a 480.5 km
straight line; an earlier graph returned an impossible 446 km, the system's own
straight-line check caught it, and the graph was rebuilt.

### 19.4 Weather warnings in the plan (simulated warnings)

| Trip | Warnings matched, and why | Slots touched | Not advised | Recommended |
|---|---|---|---|---|
| KZN depot to Jozini Clinic | Rain in the origin area; heat at the destination | 22 of 24 | 5 | A night slot after the rain, peak cargo 5.9 °C; spread 2.7 °C |
| Gauteng depot to Manguzi Hospital Clinic | Rain on a named road; heat at the destination | 23 of 24 | 6 | A night slot after the rain, peak 6.0 °C; spread 3.3 °C |
| Eastern Cape depot to Mount Frere Clinic | Snow at the destination; rain on a named road | 12 of 24 | 12 | A slot before the snow; spread 5.7 °C |

In the Interruption Simulator, a 30-hour interruption with warnings applied ran
the Jozini and Manguzi appliances 3.4 °C warmer and left every other facility
unchanged. These runs used simulated warnings and demonstrate the mechanism.

## 20. Testing and verification

### 20.1 Summary

| Check | Result |
|---|---|
| Automated tests | **786 passed, 0 failed**, across 36 test modules (24 September 2026) |
| Physics and mathematics against independent references | 32 of 32 agree |
| Monte Carlo simulation against exact statistics | 30 of 30 agree |
| Blood rules | 12 of 12 |
| Security hardening tests | 25 of 25 |
| Real data through the validation loop | 5 of 5 |
| Validation suite | 19 PASS, 0 FAIL, 1 SKIP of 20 (the skip needs a real probe) |
| Django deployment check with HTTPS on | One advisory (HSTS preload, relevant only with a public domain) |
| Database migrations | Up to date |
| Static code check | No undefined names or defects |
| Independent security review | 17 findings, none unauthenticated; all fixed or already covered |

### 20.2 What the automated tests cover

The degradation science; the fridge learning; sensor capability; stock batches;
the durable store; the route cost model; the custody record and certificate; the
weather providers and SAWS warnings; the appliance lifecycle; forecast scoring;
every pipeline node; the service through HTTP including its token rules; and on
the platform: every page requested as every role, sign-in, the second factor,
lockout, rate limit, session limits, action requests and the stock gate, the
audit chain and its tamper cases, the privacy features, the PDF copy of "My
information", and the hardening suite.

### 20.3 The physics, checked against the textbook

Each formula is written out again, independently of the engine, and compared:
mean kinetic temperature against a two-temperature case worked by hand (5 and
25 °C give 19.70 °C), dwell weighting, the incremental form against the batch
form, and MKT lying between the mean and the maximum for 200 random traces; the
activation energy of each WHO vial monitor category from its two published
points; the heat budget reaching exactly 100% after 193 days at 25 °C for VVM30
and at the matching times for 10, 37 and 42 °C; freezing at 14 minutes (not a
freeze) and 15 (a freeze); Newton cooling against a 200,000-step brute-force
integration; time-to-limit as the exact inverse of the temperature curve for
300 random appliances; exact recovery of the decay constant from a clean trace.
All 32 agree.

### 20.4 The simulation, checked against exact statistics

- **The random inputs.** For every cause, sampled durations have the stated
  median, spread, mean (m·e^(σ²/2)) and 95th percentile (m·e^(1.645σ)) to within
  1 to 2% over 200,000 draws; published windows are normal and never negative;
  the compressor-cycle start is uniform as documented.
- **The estimate.** With room and start temperature fixed, the chance of a
  breach has an exact answer (the chance the outage outlasts the time to the
  limit). For four causes, set so the true answer is 15%, 30%, 50% and 70%, the
  simulation agrees within four standard errors, in practice within one
  percentage point. Across 40 seeds the spread matches the binomial standard
  error. Halving the time step changes nothing that matters.
- **Physical sense.** Breach times equal the closed-form crossing time within
  one step; an ice lining delays the breach by exactly its reserve; the load
  never exceeds the room without a door opening; a room below the limit never
  breaches it; freezing counts after 15 minutes and not 12; risk rises with a
  hotter room, a faster fridge, a longer outage and more door openings.
- **Triage at its edges.** 30 minutes is "evacuate" and 30.1 is "stage backup";
  90 and 90.1 likewise; a margin equal to the horizon is "monitor".

### 20.5 The validation suite

20 checks: 19 PASS, 0 FAIL, 1 SKIP. Highlights: the fitter recovers a known
warming rate to 2.1% from a noisy curve (R² 0.99); an ice-lined fridge holds
2,090 minutes against 18 for a plain one; tampering is detected at the exact
entry; departure timing moves peak temperature by 2.02 °C; the interruption
cause moves the p95 duration from 4.3 to 18.5 hours; the tighter of product
label and appliance alarm governs; a freeze-blind probe downgrades a verdict to
review. The skip is forecast accuracy against a real probe, which stays
unmeasured until one has run longer than a forecast horizon. SKIP is not PASS.

### 20.6 Also verified end to end

- A warming episode with a deliberately wrong starting estimate (1.20 per hour)
  recalibrated the twin to 0.64 against a true 0.62; the same curve labelled
  simulated left it `synthetic_only`.
- Hardware-tagged readings with the probe's own timestamps flowed through
  forecasting and scoring; forecasts made during an outage were exact to
  0.01 °C.
- A custody chain survives a restart, and a row edited in the database is
  detected.
- The whole approval flow in a browser: a nurse submits, a manager signs with an
  authenticator code, the signature verifies, the printable form shows both
  fingerprints.
- Live refreshes under a deliberately slow and failing service: no blink, no
  scroll jump, no lost typing.

### 20.7 Defects found and fixed

Review rounds between 18 and 24 September 2026 found and fixed **more than 70
issues**, each now covered by a test: 22 in the first pre-deployment audit, 29
in the second, 7 in the system check, 15 from the security review, and the
faults reported during demonstration preparation. The most consequential:

| Issue | Why it mattered | Now |
|---|---|---|
| A wrong clinic key was accepted on delivery | The certificate became final and invalid | Refused, nothing stored |
| Any facility could confirm another's delivery | A confirmation that proves nothing | Destination only |
| The heat budget used the MKT convention | A VVM30 product ended after 110 days at 25 °C, not WHO's 193 | Each category's own published rate |
| Freeze minutes added up over a lifetime | Noise samples months apart became a discard | An unbroken 15-minute run |
| Blood held warm for a day was "usable" | No vial monitor meant no rule fired | Time-above-window rule, then the 10 °C ceiling |
| Forecasts anchored to arrival time | Buffered readings scored against the wrong moment | Measured time |
| "Margin if cooling stops" ignored cold rooms | A winter night's freeze risk showed as "never breaches" | Counts to the lower limit in a cold room |
| An approval could be reused on any batch | A discard beyond what was approved | Bound to batch and doses, used once |
| The AI model wrote managerial instructions | A nurse told to make a manager's decision | The model only explains; steps come from the engine |
| Refreshes blinked, jumped and wiped typing | Unusable on a slow computer | Silent in-place updates |
| Keys in an example file and a log line | Keys must be treated as disclosed | Removed and redacted; rotation required |

## 21. Production readiness

**Ready for a supervised pilot on one computer, with a named administrator, on
a closed network.** Every automated test passes, the physics and simulation
agree with independent calculations, and the security review found no way in
for someone without an account.

**Not yet ready for unsupervised production use across sites.** Nine items
block that, none closable by more code in this project alone:

| # | Blocker | What closes it | Who |
|---|---|---|---|
| 1 | Databases and the installed software sit in a cloud-synced (OneDrive) folder on the demonstration computer, which can damage files | Move the project to a local folder; the platform now checks its installation at start | Installer |
| 2 | No TLS | A reverse proxy with a certificate | Hosting partner |
| 3 | No automatic backups | A daily backup to a second disk, with a tested restore | Administrator |
| 4 | Keys in a file on one computer, depot and clinic keys together | A secret store; clinic keys on clinic machines; Ed25519 | Hosting, then development |
| 5 | No field calibration | One holdover test on one real fridge | Project, one afternoon |
| 6 | No real probe has fed the forecasts | Run one physical probe past a forecast horizon | Project |
| 7 | No independent penetration test | External test before multi-site use | External |
| 8 | Information Officer not registered; retention not set | Organisation's POPIA duties | Organisation |
| 9 | No SAHPRA opinion | Request it | Organisation |

Acceptable limits for a pilot: one service process (state is held in memory),
PostgreSQL untested, one shared probe token, the idle sign-out applying to an
untouched wall monitor (configurable), map backgrounds needing the internet.

# Part E. Operation

## 22. Installation, operation, support and training

### 22.1 Installation

```
uv sync --extra app --extra web
uv run python web/init_platform.py          # writes the platform keys into .env
uv run python web/manage.py migrate
uv run python web/manage.py create_platform_user <name> --role Administrator
uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000     # terminal 1
uv run python web/serve.py                                       # terminal 2
```

Then sign in at http://127.0.0.1:8080. After every update: `uv sync`, `migrate`,
restart both. Every setting lives in `.env` (documented in the configuration
guide) and is checked on the System tab.

### 22.2 Staffing and time

| Role | Time | Notes |
|---|---|---|
| Nurse or pharmacy assistant (Clinical User) | About 5 minutes, twice a day | Replaces most paper-chart time |
| Facility manager or district pharmacist (Manager) | About 30 minutes a day | Priority review, signing requests, stock moves |
| Depot staff | A few minutes per consignment | Custody record |
| Administrator | A few hours a month | Accounts, backups, keys, audit review |

Infrastructure: a probe per appliance with power; one LoRaWAN gateway at the
facility, beside the computer on its UPS; one district computer (modern processor, 8 GB memory, 10 GB disk,
Windows or Linux); internet optional (forecasts, warnings, maps, remote
support); a second disk for backups.

### 22.3 Training materials (written and built in)

- **User manuals** for the Clinical User (about 20 minutes to read), the Manager
  and the Administrator (about 45 minutes).
- **Training guides** for the Interruption Simulator and Dispatch & Routing,
  confirmed on screen before first use.
- **Printable forms** (Word and PDF): training record and sign-off, competency
  checklist, training attendance register, and a paper action request form for
  outages. Each carries a POPIA notice.
- All available in the platform under **Help & training**, and in
  `docs/training/`.

Planned programme: 45 minutes at the fridge for Clinical Users with a competency
checklist; half a day for Managers and depot staff; half a day for
Administrators and facility champions; train-the-trainer for later sites. No
training has been delivered yet, because the product is not deployed.

### 22.4 Support and maintenance (planned for the pilot)

Three support levels: a trained facility champion, the district pharmacist,
then Tech Trail by phone, email and remote session with a four-hour response for
critical issues in working hours. Daily backups, monthly updates tested at one
site first and reversible, quarterly probe checks against a reference
thermometer, a district spare-probe pool, and a monthly service report. Pilot
targets: at least 99.5% availability, at least 98% of readings received, a
silent probe flagged within 30 minutes.

## 23. Risks and how they are handled

| Risk | Likelihood | Impact | Control |
|---|---|---|---|
| Thermal constants wrong for real fridges (highest) | Medium | High | Holdover test with a stop condition; twins learn per appliance; uncertainty shown |
| Wrong usable verdict on damaged stock | Low | High | Published science with inputs recorded; model cannot change a verdict; predictions scored |
| Stock discarded or moved without authority | Medium | High | Signed approval tied to batch and doses, used once; audit trail |
| Freeze damage not detected | Medium | High | Separate freeze rule; freeze-blind sensors cannot certify |
| Simulated data mistaken for real | Low | High | Permanent origin tag; excluded from evidence |
| Probe silent or failed | Medium | Medium | Stale feed raises priority; spare probes; paper chart |
| Power or network outage | High | Medium | Node battery and buffer; offline operation |
| Tampered record | Low | High | Hash chains and signatures; tampering shown |
| Unauthorised access | Medium | High | Roles, second factor, lockout, audit; HTTPS before networked use |
| Key disclosure | Medium | High | Never shown; kept out of images; rotation; secret store planned |
| Database lost or damaged | Medium | High | WAL mode; daily backup required; keep out of synced folders |
| Personal information exposed | Low | Medium | Minimal data, consent, ID guard, audited exports; s22 procedure |
| Classified as a medical device | Medium | Medium | SAHPRA opinion; ISO 13485 path prepared |
| Single-founder dependency | High | High | Documentation, manuals and tests so another engineer can take over; hires planned |
| Pilot site not secured | Medium | High | Several districts approached through mLab Northern Cape |

Incidents are graded in four levels (stock at risk or data integrity; service
down; degraded; minor). For the most serious, the facility and district
pharmacist are told within one hour and fall back to the paper chart and paper
action request form; recovery re-runs the audit chain check, custody
verification and validation suite; every incident ends with a written review and
a new test. A breach of personal information is reported under POPIA section 22.
# Part F. The venture

## 24. Category, TRL and track alignment

### 24.1 Category A, TRL 4

A complete, tested, working prototype that has never run in a clinic. TRL 5
needs a regulatory review, TRL 6 clinical-investigation data, TRL 7 safe use in
an operational environment; none has happened. The Challenge Q&A (Q6) confirms
simulated device readings are acceptable at TRL 4 when clearly identified.
Category B needs market readiness, which does not exist.

### 24.2 Primary track: Track 3, Secure Workflow and Referral Systems

- **The primary problem** is not unmeasured temperature; loggers exist. It is
  that information never becomes a defensible decision.
- **The main capability** is a secure, attributable workflow: signed-in roles,
  manager-signed approvals before stock is discarded or moved, a signed audit
  trail, and a tamper-evident two-party custody record that a provincial system
  consumes as a stock disposition event.
- **Track 3's objectives**, secure POPIA-compliant information exchange and
  low-bandwidth offline-first operation, are met by design: no patient data,
  pseudonymised handlers, consent-based optional data, and records built and
  signed with no network and verified later.

### 24.3 How the three tracks combine

| Track | Component | Contribution |
|---|---|---|
| Track 1, device | ESP32 probe with a capability registry for seven sensor families | A reading whose trustworthiness is known |
| Track 2, AI | Self-calibrating digital twins, cause-shaped Monte Carlo risk, an offline explanatory language model | A prediction with an honest interval, explained |
| **Track 3, workflow (primary)** | Roles, signed approvals, audit trail, two-signature certificate, stock disposition event | A signed, auditable decision a province can act on |

Take any one away and the others lose their point: a reading nobody acts on, a
prediction nobody can check, or a certificate over data nobody can trust.

### 24.4 Evaluation criteria and where the evidence is

| Criterion | Evidence in this report |
|---|---|
| Innovation and value addition | Sections 3, 4 and 25.1 |
| Clinical utility and usability | Sections 5, 7, 8, 9 and 22.3 |
| Technical support and security robustness | Sections 11, 16, 20, 21 and 22 |
| Scalability and health-system integration | Sections 6.3, 14 and 27 |
| Team capability | Section 26 |
| Overall quality, clarity and completeness | This report, 786 tests, and a validation suite that publishes its own skip |

## 25. Innovation, market, impact and cost

### 25.1 What is new, and what is not

1. **A prediction with an honest interval, not an alarm**: "43 minutes from a
   limit that will cost 120 doses", reported from the cautious end.
2. **Appliances that calibrate themselves** from failures that happen anyway,
   and report drift as a maintenance finding.
3. **A route cost that is about vaccines**: heat damage priced per product,
   with the honest finding that timing matters more than road.
4. **Decisions that are signed before they happen**: protective steps at once,
   executive decisions only with a manager's authenticator signature, enforced
   on the stock record.
5. **A custody record that is evidence, not a receipt**, with two signatures
   from two parties.
6. **An architecture that refuses to launder a guess into a fact** (section 15).

Not novel, stated plainly: Arrhenius kinetics, MKT and VVM categories are
standard; Dijkstra routing is textbook; hash chains, HMAC and TOTP are standard
cryptography. The contribution is the system design and the engineering
decisions. It is deliberately not a blockchain: the requirement is an
append-only log and keys held by the right parties.

### 25.2 Market

- **Immediate:** the South African EPI, about 3,500 public facilities plus
  depots and vehicles.
- **Buyer:** a provincial Department of Health cold-chain or pharmaceutical
  services unit, through normal procurement.
- **Adjacent:** hospital blood fridges (red cells already covered), insulin and
  oxytocin, private pharmacy chains and wholesalers, NGO and donor programmes,
  SADC neighbours.

### 25.3 Impact to be measured in a pilot

Doses discarded per facility per quarter, before and after; excursions caught
before stock was lost; freeze events detected at all; time from excursion to
action; share of discards carried out with a signed approval; staff time on
temperature recording; System Usability Scale. Health outcome: fewer children
given stock that looks fine and is not.

### 25.4 Cost and pricing

| Item | Cost |
|---|---|
| Probe node components per appliance | R400 to R800 |
| District of fifty appliances | About R40,000 of hardware plus one ordinary computer |
| Licences, cloud, per-message fees | None |
| Proposed once-off per monitored fridge (probe, assembly, calibration, installation) | R1,500 |
| Proposed monthly per fridge (software, support, updates) | R150 |
| Five-year cost per fridge | R10,500 |
| Indicative three-month district pilot budget | About R233,200 (planning figures, not quotes) |

Prices are proposals, not agreed with any customer. One ice-lined refrigerator's
worth of spoiled vaccine usually costs more than instrumenting the whole
facility; the case does not rest on an optimistic wastage figure, so none is
quoted. Running costs are close to zero by design, so a deployment that loses
its funding keeps running.

## 26. Team, partners and funding

**Thabiso Lekwadu**, founder and CEO of Tech Trail Digital Solutions, a
Johannesburg technology company offering data and AI solutions, web development,
business intelligence, compliance and business systems work. He designed and
built all of ColdProof SA: sensor firmware, data pipeline, prediction models,
web platform, routing, approvals and custody records. ColdProof SA grew out of
EcoTransit NC, his cold-chain platform for the MICT SETA hackathon. It is a
single-founder team; nothing has yet been scaled to many sites and no
investment has been raised.

**Governance today:** every change passes the full test suite; separation of
duties and signed approvals are enforced by the software; a signed audit trail
of every action; version-controlled settings; a written list of open risks
(the production-readiness report); the founder will act as Information Officer.

**Planned:** an advisory board (clinical pharmacist, cold-chain logistics
specialist, regulatory and quality adviser, information security adviser);
hires of a field support technician, a hardware and quality lead, a part-time
clinical pharmacist and later a software engineer.

| Organisation | Relationship |
|---|---|
| mLab Northern Cape (Galeshewe, Kimberley) | **Current**: incubation and mentorship |
| South African Weather Service via AfriGIS | Supplier: official warnings (access being set up) |
| OpenStreetMap, Humanitarian Data Exchange, OpenWeatherMap, Open-Meteo, Traccar | Open data and software the system builds on |
| Provincial Department of Health, university research group, electronics contract manufacturer, regulatory adviser | Sought |

**Funding:** self-funded to date. No grants, prizes, loans, equity or investors.
The ask is funding for field validation: the holdover study, a pilot batch of
calibrated probes and a three-month district pilot, then the regulatory opinion
and an independent security test.

## 27. Growth plan

| Step | Duration | What it proves |
|---|---|---|
| 1. One fridge, one logger | One afternoon | Turns the thermal model from indicative to measured |
| 2. One node, one clinic | Two weeks | Real predictions scored against real outcomes; the SKIP becomes a result |
| 3. One district, 10 to 20 fridges | Three months | Whether staff use it, whether the ranking matches expert judgement, whether approvals and certificates are accepted |
| 4. Provincial | After the pilot | PostgreSQL, stock-system integration, formal regulatory position |

**Stop condition:** if measured warming rates from step 1 differ from the
indicative ones by more than about a factor of two, the margins are not usable
and the model is rebuilt before anything is deployed.

| When | Milestones |
|---|---|
| Q4 2026 | Verify SAWS warnings on the live feed; rotate disclosed keys; move the installation out of cloud-synced storage and set up backups; step 1 holdover test; register the Information Officer; approach pilot districts through mLab Northern Cape |
| Q1 2027 | Step 2 single clinic; HTTPS hosting and keys in a secret store; request the SAHPRA opinion; form the advisory board; build the pilot batch |
| Q2 to Q3 2027 | Step 3 district pilot (preferred: Northern Cape) with trained, competency-checked staff; Ed25519 signatures; usability study; independent security test; first hire |
| Q4 2027 | Publish pilot results and cost-effectiveness; first paid support agreement; custom circuit board; select a contract manufacturer |
| 2028 | Provincial rollout; PostgreSQL; SVS / RxSolution connection; FHIR and district indicators; platelets, plasma and other medicines |
| 2029 onward | Further provinces; private sector; SADC neighbours |

# Appendix A. Questions the panel may ask

**Is any of this real data?** The facilities, road network, boundary, weather and
science are real. The fridge readings are simulated and labelled everywhere;
`/health` reports that none of the stored readings came from a real instrument.
The next step is one real fridge.

**Does the AI make clinical decisions?** No. The deterministic engine computes
every verdict and the "what to do now" steps. The language model only explains
figures it is given; anything else it writes is removed in code. Decisions to
discard or move stock are signed by a manager.

**What stops a nurse discarding stock on their own?** The platform will not
record stock as discarded, transferred or returned without an approved request
for that appliance, batch and number of doses, signed by a manager with an
authenticator code, and each approval is used once. Protective steps, such as
moving stock to a cooler box, are never blocked.

**Does it monitor blood?** Packed red cells, yes: 2 to 6 °C, never above 10 °C,
a 30-minute allowance above 6 °C, and a freeze rule, with the same monitoring,
margins and approvals as vaccines. Platelets and plasma are not covered yet.

**What happens when damaged vials are taken out and fresh ones put in?** Each
delivery is its own batch that counts only its own time in the fridge. Fresh
vials start clean; removed ones keep the record of what they went through.

**Does it find the best road?** It finds the road with the least predicted
damage for that product, which for a refrigerated van is usually the fastest.
Departure timing is where the value is, and the system says so.

**Why not a blockchain?** The requirement is an append-only log with keys held
by the right parties. That needs no consensus network and costs nothing
offline.

**What if a clinic loses its key?** Its certificates stay provisional until it
has a new one. Nothing becomes unreadable, which is why the record is signed and
not encrypted.

**What if the sensor is cheap?** The system knows each sensor's range and
accuracy. A sensor that cannot read below zero cannot support a "no freeze"
claim, and the verdict is held at review.

**How do you know the predictions are accurate?** Every prediction is written
down before the outcome and scored afterwards, including whether the stated
band held. Against real hardware that figure does not exist yet, and the report
says SKIPPED until it does. The engine itself is checked against independent
calculations (section 20).

**How is personal information protected?** No patient data; staff numbers only
scrambled and only with consent; a privacy notice; a personal-information PDF
on request; ID numbers refused; erasure at the end of retention (section 17).

**Is it secure enough to deploy?** For a supervised pilot on a closed network,
yes, and an independent review found no way in without an account. Before
networked or multi-site use it needs HTTPS, a secret store, backups and an
external penetration test (section 21).

**Is it a medical device?** Not determined. It makes no decision about a
patient. A formal SAHPRA opinion is on the plan.

**Where is it deployed, and who funds it?** Nowhere yet. Self-funded through
Tech Trail Digital Solutions, with incubation and mentorship from mLab Northern
Cape. There are no investors.

**What does it cost to run?** R400 to R800 of hardware per appliance and one
computer. No licences or subscriptions. Proposed price R1,500 once-off plus
R150 a month per fridge.

# Appendix B. Key numbers

| Number | What it is |
|---|---|
| 1,831 | Health facilities covered, all nine provinces |
| 1.6 million / 1.66 million | Road graph nodes / segments |
| 271,549 km | National road length in the graph |
| 10 | Products modelled (9 vaccines and red cells) |
| 7 | Sensor families in the capability registry |
| 3 / 12 | Roles / platform tabs |
| 71 | Service endpoints |
| 786 | Automated tests across 36 modules, all passing |
| 32 / 30 / 12 / 25 | Physics, simulation, blood and security tests within those |
| 19 / 0 / 1 | Validation checks passed / failed / skipped, of 20 |
| More than 70 | Defects found and fixed across review rounds, each with a test |
| 17 / 0 | Security review findings / findings giving access without an account |
| 2.1% | Error recovering a known warming rate from a noisy curve |
| 18 vs 2,090 min | Holdover of a plain fridge against an ice-lined one |
| 6.5 / 160 / 2,080 min | Margins of three fridges in one Jozini room |
| ~2 °C | Peak cargo temperature moved by departure timing |
| 2 to 6 °C, 10 °C, 30 min | Red cell window, ceiling and time allowance |
| R400 to R800 | Probe node per appliance |
| R1,500 + R150 a month | Proposed pilot price per fridge |
| About R233,200 | Indicative three-month district pilot budget |
| 0 | Sites deployed today |
| TRL 4, Category A, Track 3 | The entry |

# Appendix C. Glossary

| Term | Meaning |
|---|---|
| Action request | A recorded protective action, or a request for an executive decision, signed by a manager |
| Arrhenius kinetics | The rule that chemical damage speeds up with temperature in a known way |
| Audit trail | The signed, chained record of every action on the platform |
| Custody record | The chain of events for one consignment, sealed by the depot and countersigned by the clinic |
| Digital twin | The system's learned model of one appliance's thermal behaviour |
| Heat budget | The share of a vaccine's permitted heat exposure used, calibrated to its WHO vial monitor category |
| HMAC | A keyed fingerprint that proves who sealed a record and that it has not changed |
| k (decay constant) | How fast an unpowered appliance moves towards room temperature |
| MKT | Mean kinetic temperature: the steady temperature that would do the same total damage |
| Monte Carlo | Estimating a probability by playing a situation out thousands of times with varying inputs |
| p95 | The 95th percentile: the value exceeded only 5% of the time |
| TOTP | The six-digit code from an authenticator app |
| TRL | Technology readiness level |
| VVM | Vaccine vial monitor, the heat-sensitive dot on a vial; VVM2 to VVM30 are its categories |

# Appendix D. Document map

| Document | What it covers |
|---|---|
| Application Form Responses | The 27 application answers |
| Comprehensive Application Report | The supporting report, following the form |
| Technical Architecture Report | Module-by-module engineering detail, specifications and compliance matrix |
| Production Readiness | The final check: tests, security review, blockers and who closes them |
| System Check | Every defect found in the checks and how it was fixed |
| Platform guide | Stack, roles, authentication, audit trail, service lock-down, verification |
| POPIA guide | The register of processing, what the software does, what the organisation must do |
| Certificate guide | What the certificate proves, and how to issue and verify one |
| Configuration guide | Every key and setting |
| Database guide | Both databases and how to read them |
| Run order | Every command in order |
| User manuals and training | Clinical User, Manager and Administrator manuals; two training guides; four printable forms |
| Plain-English guide, Simulation disclosure, Innovation, Impact and readiness, TRL and track | Short documents for specific questions |

# Appendix E. Sources

- Matthias D.M. et al. Freezing temperatures in the vaccine cold chain: a
  systematic literature review. *Vaccine*, 2007.
- Hanson C.M. et al. Maintaining the vaccine cold chain: a systematic review of
  freeze exposure. *Vaccine*, 2017.
- Manickum P., Mathibe M. COVID-19 vaccine wastage in KwaZulu-Natal.
  *International Health*, 2025.
- WHO/PQS/E006/IN05.4, vaccine vial monitor specification (VVM categories).
- WHO PQS E006 temperature monitoring devices (±0.5 °C accuracy).
- ICH Q1A(R2); USP chapter 1079 (mean kinetic temperature).
- Guidelines for the Blood Transfusion Services in the UK; AABB Standards for
  Blood Banks and Transfusion Services (red cell storage and transport).
- Protection of Personal Information Act 4 of 2013; Electronic Communications
  and Transactions Act 25 of 2002; Promotion of Access to Information Act.
- SAHPRA medical device classification guidance and 2025 communication on AI and
  machine-learning enabled medical devices.
- National Health Normative Standards Framework for Interoperability in eHealth.
- RFC 6238 (TOTP).
- AfriGIS weather warnings API documentation (SAWS warnings).
- OpenStreetMap; Humanitarian Data Exchange health facility data.
