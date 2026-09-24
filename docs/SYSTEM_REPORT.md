# ColdProof SA: System Report

**Knowing how many minutes the vaccine has left, and proving it stayed cold.**

| | |
|---|---|
| Product | ColdProof SA, a predictive cold-chain integrity system for vaccines and temperature-sensitive medicines |
| Competition | 2026 South Africa MedTech Innovation Challenge (Department of Science, Technology and Innovation / Innovation Bridge), closing 25 September 2026, 23:59 SAST |
| Entry | **Category A, TRL 4. Primary track: Track 3, Secure Workflow and Referral Systems**, with Track 1 (device capability) and Track 2 (AI decision support) integrated |
| Status | Working, tested prototype. 777 automated tests passing. Sensor readings in the demonstration are simulated and labelled as such everywhere. **Not deployed at any site**; no customers or revenue |
| Applicant | Thabiso Lekwadu, founder, Tech Trail Digital Solutions (Johannesburg). Self-funded. Incubation and mentorship: mLab Northern Cape |
| Report date | 18 September 2026, updated 24 September 2026 (stock batches, the live estate, the second audit, team, partners, funding, pricing and growth plan) |
| Purpose | The presentation source document. Section 19 is a slide-by-slide outline built from it. Companion documents: the Technical Architecture Report (Part B holds the deployment, compliance and growth specifications), the Application Form Responses and the Comprehensive Application Report |

---

## Contents

1. The one-minute version
2. The problem
3. Why existing tools do not solve it
4. What ColdProof SA does
5. Who it is for
6. How it works, screen by screen
7. The science, simply
8. The certificate: proof of cold
9. What makes it different
10. Honesty by design: what is real and what is simulated
11. The demonstration scenario and its results
12. Evidence: testing, validation and the pre-deployment audit
13. Category, TRL and track alignment
14. Market, impact and cost
15. Security, privacy and regulation
16. Risks and how we handle them
17. Team, partners and funding
18. Growth plan and what is needed next
19. Suggested slide deck
20. Anticipated questions and answers
21. Key numbers at a glance

---

## 1. The one-minute version

Vaccines are destroyed by heat slowly and by freezing instantly, and the damage
is invisible: a spoiled vial looks exactly like a good one. Most of a vaccine's
life is spent in a clinic refrigerator, and today nobody knows how long a
particular fridge will hold when the power goes, which one to empty first, or
whether a delivered consignment really stayed cold.

**ColdProof SA answers those three questions.** It watches every appliance,
learns how each individual fridge behaves from the power cuts it already
suffers, predicts **how many minutes** each one has before its stock is at
risk, ranks the whole estate by what to deal with first, plans stock movements
around temperature and time of day, and issues a **two-signature, tamper-evident
certificate** that turns "this stock must be discarded" from one person's word
into an auditable decision.

It runs offline, on one ordinary computer, with probes costing R400 to R800 per
appliance, across all 1,831 facilities in the national register and the full
national road network.

---

## 2. The problem

### Vaccines fail in two different ways

- **Too hot is a budget.** Heat damage accumulates with time and temperature and
  never reverses. An hour at 20 °C and a week at 10 °C do comparable harm.
- **Too cold is a cliff.** Aluminium-adjuvanted vaccines (hexavalent, hepatitis B,
  pneumococcal, HPV, Td) are destroyed by a single freeze. Thawing does not help.

### Nobody can see it

The vaccine vial monitor on the label responds to **heat only**. A vial that has
frozen and thawed looks untouched. A child who receives it appears vaccinated
and is not protected.

### It is common

- A systematic review found **14% to 35%** of refrigerators or shipments exposed
  vaccine to freezing, and **75% to 100%** of shipments followed end to end were
  exposed at least once (Matthias et al., *Vaccine*, 2007).
- Ten years later it had not improved: freezing exposure during storage of
  **37.1%** in lower-income countries (Hanson et al., *Vaccine*, 2017).
- In **KwaZulu-Natal**, cold-chain failure caused **47%** of private-sector and
  **38%** of public-sector Janssen COVID-19 vaccine wastage (Manickum and
  Mathibe, *International Health*, 2025; indicative, modest sample sizes).

### The power problem has changed, not ended

National load shedding has not been implemented since 16 May 2025 (441
consecutive days to 31 July 2026). What remains: **load reduction** still affects
about 7% of Eskom's 7.2 million customers, in KwaZulu-Natal, Gauteng and the
Eastern Cape; municipal maintenance and distribution faults, which are
unplanned and overrun; and appliances simply failing. So ColdProof SA models
**any interruption of cooling**, and treats the cause as information about how
long it will last. That framing survives the grid improving.

### Where the risk actually sits

A vaccine spends hours in a vehicle and weeks or months in a clinic fridge. The
stationary leg is where the risk concentrates, and where monitoring is weakest.

---

## 3. Why existing tools do not solve it

| Existing approach | Limitation | What ColdProof SA does |
|---|---|---|
| Vaccine vial monitors | Heat only, blind to freezing, read at the point of use | Tracks heat and freezing separately and continuously, and predicts |
| Loggers with alarms | Report the present; an alarm at 8.1 °C says nothing about how long you have | Predicts time to breach from the appliance's own learned behaviour |
| Twice-daily manual charts | Two readings a day; a night-time outage is invisible | Continuous, and uses the outage itself as a measurement |
| Fleet tracking | Where the van is, nothing about the cargo | Compares cargo temperature against the prediction for that point, hours before arrival |
| Paper cold-chain forms | Cannot be checked afterwards | Signed, tamper-evident, independently verifiable |

---

## 4. What ColdProof SA does

Six capabilities, one system.

1. **Watches.** Collects temperature readings from probes in fridges and cooler
   boxes and records every one permanently, with where it came from.
2. **Learns.** Works out each appliance's individual warming rate from its own
   history, automatically, with no test and no technician.
3. **Predicts.** Says how long each appliance has, with an honest range around
   the answer, reported from the cautious end.
4. **Ranks.** Puts the estate in the order to deal with it, and says why.
5. **Plans.** For stock that has to move, chooses the road by vaccine damage and,
   more valuably, the day and hour to leave.
6. **Proves and checks itself.** Issues signed certificates, and writes down
   every prediction before the outcome so its own accuracy can be measured.

---

## 5. Who it is for

| User | Their question | Where they find the answer |
|---|---|---|
| Nurse or pharmacy assistant at the fridge | "Which fridge do I empty first, and how long do I have?" | Cold Chain Monitor |
| District or provincial pharmacist | "What moves where, by which road, and when should the van leave?" | Dispatch & Routing |
| Cold-chain or quality manager, auditor | "Can you prove this batch stayed cold?" | Proof of cold certificate |
| Programme manager | "How accurate are these predictions?" | Validation |
| Provincial stock system (SVS / RxSolution) | "What is the disposition, and on what evidence?" | Stock disposition event with the evidence hash |

**Context:** the South African Expanded Programme on Immunisation, about 3,500
public health facilities. Designed for the facilities with the least reliable
power, connectivity and technical support, because that is where the risk and
the wastage are highest.

---

## 6. How it works, screen by screen

People use ColdProof SA through a signed-in web platform with twelve tabs, shown
by role. A Clinical User sees the Cold Chain Monitor, AI Advisory and Action
Requests. A Manager also approves action requests and sees the Interruption
Simulator, Dispatch & Routing and Weather & Ambient. An Administrator sees
everything, including Digital Twins, Validation, Audit Trail, System, Data and
Users.

### 6.1 🌡️ Cold Chain Monitor: what is happening now

- A banner names the single appliance to go to first, or says nothing needs
  action.
- Appliances listed **in the order to deal with them**, refreshing every five
  seconds without flicker.
- Four tiers: 🛑 **Act now** (damaged, or under 30 minutes from a limit),
  ⚠️ **At risk** (outside a limit, or under 90 minutes), ◐ **Watch** (stale feed,
  no probe, or a verdict the sensor cannot fully support), ✔ **Nominal**.
- Ordered by tier, then least time left, then doses. Deliberately **not** a
  weighted score, which would let 6,000 comfortable doses outrank 120 doses
  twelve minutes from a limit. Every card says why it sits where it does.
- An appliance with no probe is never shown as healthy.
- **Two buttons to get going.** The estate starts empty, because an estate that
  appears by itself is configuration pretending to be data. **Load demonstration
  estate** registers seven example appliances across five facilities, holding no
  stock. **Start live feed** then runs each of them on its own registered
  thermal model in real time: its decay constant, its ice reserve, its
  compressor cycle, its own door traffic and its own luck with the grid. Buttons
  cut the power, restore it or open a door on one unit. Every reading is tagged
  as simulated and can never count as evidence about a physical appliance.
- **Registering a fridge and filling it are two different acts.** Registration
  describes the unit: where it is, which products it may hold (several, because
  a clinic fridge does), what it alarms at, how it behaves when the power goes.
  It asks for no dose count. Stock goes in and out under **Stock in and out**.
- **Stock by batch.** Each delivery into a fridge is recorded as its own batch
  (product, quantity, lot, expiry, packaging, when it went in). Each batch only
  counts the readings from its own time in the fridge, so fresh vials put in
  after damaged ones are taken out start clean. The card lists every batch with
  its estimated vial temperature, how fast it is ageing, its heat budget used and
  its status, and shows what a power cut now would cost each batch. The
  appliance's status is its worst batch. Putting the same product and lot in
  again increases that batch; taking stock out decreases it, with a reason kept
  beside the temperature history that justifies it.
- Register, decommission (reversible, deletes nothing), restore and purge
  (confirmed, reports exactly what it destroyed).

### 6.2 ⚡ Interruption Simulator: what would happen if

Choose how long, what caused it, and conditions (for example a 40 °C heatwave or
a busy clinic). The cause changes the **shape** of the duration: a published
load-reduction window lasts its stated length; a distribution fault has a long
tail; a compressor failure is longer still and cooling does not come back with
the power. A Monte Carlo simulation plays the interruption out thousands of
times and shows **likelihood beside severity**, with the planning horizon set at
the 95th percentile of duration. Tick **Apply SAWS weather warnings** and a heat
or cold warning naming an appliance's municipality raises or lowers that
facility's ambient for the share of the outage it covers; a storm warning is
flagged as making an unplanned distribution fault more likely.

### 6.3 🧬 Digital Twins: what we have learned

Each appliance's learned warming rate, **how uncertain it is**, every calibration
it has had (accepted or rejected, with the reason), and whether it is drifting.
A rising warming rate means a failing seal or compressor, found before it costs
a batch.

### 6.4 🚚 Dispatch & Routing: moving vaccine

- Appliances holding stock that should move appear with **Plan a move**, which
  fills in the origin, product and doses. Any appliance can start a routine move.
- **Mixed loads**: each product is judged at the shared temperatures and the
  consignment is only as safe as its weakest product, which is named.
- **The road is chosen for the vaccine**: the cost is the heat damage the cargo
  would take on each road, priced against that product's own heat budget.
- **Departure planning**: ranks departure slots across a 16-day hourly forecast,
  under conditions from "as forecast" to "worst case". This is where the value
  is: timing moves peak cargo temperature by degrees.
- **SAWS warnings, slot by slot**: every official warning that names a stop on
  the route, or a road it uses, is applied only to the departure slots whose
  hours it overlaps. A heat wave warms those hours; orange or red rain,
  flooding or snow makes a slot **not advised**, so a clean slot is always
  recommended first when one exists. Each slot says which warning touched it.
- A map coloured by the predicted cargo temperature, with a hover readout of the
  road name and temperature at that point.
- **Directions for the driver**: the route one road at a time in travel order,
  with distances, and a printable page. The live vehicle panel was removed on
  request, because hospitals track vehicles with their own systems; the service
  still accepts position fixes for an integration.
- **Proof of cold**: raise a consignment, record events, seal at dispatch,
  confirm on delivery, verify, download (section 8).

### 6.5 🌤️ Weather & Ambient

Current conditions and a route profile, always naming the provider that actually
answered: OpenWeatherMap, then Open-Meteo, then a labelled climatology curve.
Above them, the **official SAWS severe-weather warnings** for the chosen
facility: event, impact level and colour band (yellow, orange, red), area, the
reason it applies, and the public instruction. Warnings are never invented.
Until the SAWS key arrives they can be demonstrated from a file of simulated
warnings, and every screen then says SIMULATED.

### 6.6 🤖 AI Advisory and action requests

**What to do now**: numbered steps built by the deterministic engine from its
own verdict on the appliance, the same with or without a language model. Below
them, an optional plain-language briefing for a report or a message. **The
deterministic engine makes every decision; the language model only explains a
decision already made, from figures it is given.** It runs locally on a CPU with
no cloud, and if it is not installed the same briefing is written from
templates.

**Action requests.** Protective actions (move to a cooler box, quarantine,
backup cooling, report a fault) are done at once and reviewed by a Manager
afterwards. Executive decisions (discard, release REVIEW stock, transfer, return
to the depot, take an appliance out of service) need a Manager's signed
approval, given with an authenticator code, before they happen. A Clinical User
cannot record stock as discarded, transferred or returned without an approved
request number.

### 6.7 🧪 Validation

A 20-check evidence suite that publishes its own failures and skips, and
"predict, then check": mean absolute error, bias and 95% interval coverage,
counting real instruments only.

### 6.8 Running the platform

**Audit Trail**: every sign-in, page opened and change, as plain sentences,
hash-chained and HMAC-signed, with a chain check and CSV export. **System**:
which keys and settings were actually loaded. **Data**: both databases,
read-only. **Users**: accounts and roles. Role manuals, training guides and
printable forms (training record and sign-off, competency checklist, attendance
register, action request form) are in `docs/training/`.

---

## 7. The science, simply

| Idea | Plain version | Why it matters |
|---|---|---|
| Newton's law of cooling | A fridge warms quickly at first, then more slowly, at a rate set by one number, **k** | k is a property of *this* appliance: its insulation, how full it is, its door seal |
| Latent heat | Ice holds temperature while it melts, so ice-lined fridges and cooler boxes hold before they warm | Without it, holdover is underestimated about tenfold |
| Learning from outages | Every power cut and long door-opening is a free measurement of k | Folded in with a Kalman filter, so one odd afternoon cannot throw the estimate |
| Arrhenius kinetics | Heat damage speeds up with temperature in a known way | Gives Mean Kinetic Temperature and a **heat budget** calibrated to WHO VVM categories |
| Freezing | A threshold, not a budget: 15 minutes at or below −0.5 °C destroys a freeze-sensitive product | Tracked separately, never reset |
| Vials lag the air | Vials in a carton warm and cool more slowly than the air the probe measures | Shown as an estimated vial temperature; the verdict is always the worse of the probe-based and vial-based figures |

### How the fridge model and the vial model connect

The fridge model and the vial model answer different questions, and the system
keeps them separate on purpose:

1. **The fridge model** (its learned warming rate and ice reserve) says what the
   **air** inside will do: how fast it warms in an outage and when it crosses
   8 °C.
2. **The vials** follow the air with a delay that depends on packaging.
3. **Arrhenius kinetics** turns each vial temperature into a speed of ageing.
   At 12 °C a vaccine ages about 2.4 times as fast as at 5 °C; above 8 °C that
   ageing is taken from its heat budget, and at 37 °C oral polio vaccine spends
   about 2% of its budget every hour.
4. **Each batch** is aged along the fridge's curve **from where it already
   stands**. So in the same fridge and the same outage, a fresh batch may come
   through untouched while a batch that has already used 45% of its budget
   reaches review a few hours after the air breach. The system ranks batches so
   the one to move first is at the top.

Crossing the limit is when to act. It is not the moment the stock is lost.

**Why mixed loads are hard:** oral polio vaccine is VVM2 (endpoint after 2 days
at 37 °C); hepatitis B is VVM30. The same trip costs polio vaccine about fifteen
times as much of its budget.

**There is no single "spoiling temperature."** 8 °C is a label limit, not a
destruction point, and the system never pretends otherwise.

**Typical warming rates**

| Appliance | Typical k per hour | Holds for |
|---|---|---|
| Ice-lined refrigerator, full, sealed | 0.10 to 0.25 | Many hours |
| Domestic fridge, full, good seal | 0.40 to 0.90 | A couple of hours |
| Domestic fridge, near-empty or bad seal | 1.20 to 2.50 | Minutes |
| Cooler box with the ice used up | 3.0 and above | Essentially unprotected |

---

## 8. The certificate: proof of cold

### What it proves

1. **The record has not been altered.** Every event is chained to the previous
   one with a cryptographic fingerprint. Change any page of the logbook and
   every later page stops matching.
2. **The depot closed the record.** The chain is signed at dispatch with a key
   held by the provincial depot.
3. **The receiving clinic agrees it arrived.** The clinic countersigns on
   delivery with its own key, over the depot's signature.

### Two states

| State | Meaning | The document shows |
|---|---|---|
| **Provisional** | Sealed at the depot; nobody has confirmed receipt | Journey, temperatures, events. **Verdict withheld.** |
| **Final** | The receiving facility countersigned | Everything, including the verdict: SAFE TO USE, CHECK BEFORE USE or DO NOT USE |

The verdict is withheld, not shown with a caveat, because people act on the
verdict and skip the caveat.

### Why signed and not encrypted

An audit record that becomes unreadable when a key is lost is worse than one
anybody can read and nobody can forge; and a clinic holding the only key could
refuse to open it.

### Safeguards (all verified through the running service on 18 September 2026)

- Only the facility the stock was sent to can confirm it.
- A wrong key is refused, nothing is stored, and the real clinic can still
  confirm.
- A clinic with its own key configured must enter it.
- A consignment is sealed once and confirmed once.
- A copy of a certificate with edited contents fails verification.

### Two downloads

The **JSON** is the evidence the signatures cover. The **PDF** is the same record
for a pharmacist or auditor: a plain-language first half (verdict, what was
delivered, the journey, the temperatures, events as sentences) and a checking
half (signatures, fingerprints, the SHA-256 of the JSON). It says on its face
that it is a rendering, and warns at the top of page one if the demonstration key
was used.

### Workflow integration

Sealing emits a **stock disposition event** (usable / review / discard, reason,
Mean Kinetic Temperature, heat budget used, freeze flag, evidence hash), shaped
for the Stock Visibility System or RxSolution. The mapping is specified and
needs a provincial instance to implement.

---

## 9. What makes it different

1. **A prediction with an honest interval, not an alarm.** "43 minutes from a
   limit that will cost 120 doses", reported from the cautious end, because being
   told you have less time costs a cooler box and being told you have more costs
   a batch.
2. **Appliances that calibrate themselves** from failures that happen anyway, and
   report drift as a maintenance finding.
3. **A route cost that is about vaccines.** The routing engine inherited a
   seafood cost (travel time times road roughness: a rough road bruises fish).
   A vaccine does not bruise. The cost is now heat damage, priced per product.
   The honest finding: for a refrigerated van the road barely matters; timing
   does.
4. **A custody record that is evidence, not a receipt**, with two signatures from
   two parties.
5. **An architecture that refuses to launder a guess into a fact** (section 10).

**What is not novel, stated plainly:** Arrhenius kinetics, MKT and VVM categories
are standard; Dijkstra routing is textbook; hash chains and HMAC are standard
cryptography. The contribution is the system design and the engineering
decisions, not a new algorithm. This is deliberately not a blockchain: the trust
requirement is an append-only log and a key the clinic does not hold.

---

## 10. Honesty by design: what is real and what is simulated

### Real

- The degradation science (published methods, applied conventionally).
- Product constants from labels and WHO prequalification.
- **1,831 real health facilities**, all nine provinces.
- **The national road network**: 1.6 million nodes, 1.66 million edges, real
  road names.
- The real national boundary, with Lesotho and Eswatini handled correctly.
- Live weather when a network is available.
- Every calculation, the learning, the routing, the planner, the certificate and
  the cryptography.

### Simulated, and labelled everywhere

- Fridge readings in the demonstration (`local_sim`, shown as SIMULATED FALLBACK
  FEED).
- Fridge thermal constants start from published indicative figures.
- Wokwi circuit builds (`wokwi`).
- Ambient when offline (labelled climatology, NOT A FORECAST).

### The rules that keep them apart

- Every reading carries its origin to disk; nothing can change it.
- A model fed only simulation is permanently `synthetic_only` and can **never
  lengthen a safety margin**.
- A sensor cannot certify what it cannot measure: a DHT11 (0 to 50 °C) cannot
  support "no freeze excursion", so the verdict becomes `review`.
- No road graph means a dashed red line labelled an estimate.
- A skipped check is reported as SKIPPED.
- `/health` reports how many stored readings came from real instruments. On the
  demonstration instance: none, and it says so.

---

## 11. The demonstration scenario and its results

### The estate

| Appliance | Facility | Type | Product | Stock | Probe |
|---|---|---|---|---|---|
| JOZ-ILR-01 | Jozini Clinic, uMkhanyakude (KZN) | WHO PQS ice-lined refrigerator | Hexavalent | 600 doses | DHT22 |
| JOZ-FRIDGE-02 | Jozini Clinic | Domestic upright, water bottles in the empty space | PCV13 | 400 doses | DHT22 |
| JOZ-FRIDGE-03 | Jozini Clinic | Domestic bar fridge, perished door seal | OPV | 30 vials (600 doses) | DHT22 |
| MAN-ILR-01 | Manguzi Hospital Clinic (KZN) | Ice-lined refrigerator | Measles-rubella | 40 vials (400 doses) | TMP117 |
| GIY-FRIDGE-01 | Giyani Health Centre (Limpopo) | Domestic upright | Rotavirus | 320 doses | DHT22 |
| SPR-FRIDGE-01 | Springbok Clinic, Namakwa (NC) | Domestic upright | BCG | 15 vials (300 doses) | DS18B20 |
| NC-COOLER-01 | Northern Cape Provincial Depot, Kimberley | Passive cooler box | Hexavalent | 180 doses | TMP117 |

**Three appliances in one room at Jozini, same outage, opposite advice.** That is
the story in one sentence.

### Storage triage from the pipeline run

Evening load reduction, 1.5 hours stated (planning horizon 109 minutes at p95):

| Rank | Appliance | Product | Minutes available | Breach probability | Action |
|---|---|---|---|---|---|
| 1 | JOZ-FRIDGE-03 | OPV | 6.5 | 100% | Evacuate stock now |
| 2 | SPR-FRIDGE-01 | BCG | 9.3 | 100% | Evacuate stock now |
| 3 | GIY-FRIDGE-01 | Rotavirus | 59.2 | 97% | Stage backup cooling |
| 4 | JOZ-FRIDGE-02 | PCV13 | 160.4 | 3% | Monitor |
| 5 | NC-COOLER-01 | Hexavalent | 615.2 | 0% | No action |
| 6 | MAN-ILR-01 | Measles-rubella | 1,894.8 | 0.1% | Monitor |
| 7 | JOZ-ILR-01 | Hexavalent | 2,080.3 | 0.1% | Monitor |

For an unplanned distribution fault of the same stated four hours, the
horizon is 686 minutes and JOZ-FRIDGE-02 moves from "monitor" to "prepare
contingency" (73% breach probability). For a compressor failure (1,673 minutes)
the cooler box moves to "prepare contingency" too. **The margin belongs to the
appliance; the cause decides what it is judged against.**

These margins come from thermal constants that are indicative and, for four
appliances, learned from simulated readings. They demonstrate the method, not a
measurement of a real fridge.

### Routing and departure timing

| Leg | Road distance | Departure-time spread in peak cargo temperature |
|---|---|---|
| KZN depot (Mkondeni) → Jozini Clinic | 357.6 km | 2.01 °C |
| KZN depot → Manguzi Hospital Clinic | 426.5 km | 2.05 °C |
| Limpopo depot (Polokwane) → Giyani Health Centre | 183.1 km | 2.10 °C |
| Eastern Cape depot (Mthatha) → Lusikisiki Village Clinic | 115.9 km | 2.12 °C |
| Northern Cape depot (Kimberley) → Springbok Clinic | 765.8 km | 1.87 °C |
| Western Cape depot (Milnerton) → Beaufort West Clinic | 426.1 km | 2.03 °C |

Choosing when to leave moves the peak cargo temperature by about **2 °C** on every
leg; choosing the road for a refrigerated van moves it by a fraction of a degree
(earlier measurement: 0.4% against a 5% target). The system reports this finding
openly and puts its weight on timing.

Auckland Park (Gauteng depot) to Manguzi: **581.7 km** by road against a 480.5 km
straight line. An earlier graph returned an impossible 446 km; the system's own
straight-line check caught it, and the graph was rebuilt.

### Weather warnings in the plan (simulated warnings, until the key arrives)

Run against the fixture of simulated SAWS warnings in the exact AfriGIS format
(a level-4 heat wave at Jozini and Manguzi from 20 hours ahead, a level-5
orange disruptive-rain warning over Pietermaritzburg for the next 6 to 18
hours naming the N3 and N2, and level-4 snow at Mount Frere from 36 hours), on
the national road graph, three days ahead in three-hour slots:

| Trip | Warnings matched, and why | Slots touched | Not advised | Recommended |
|---|---|---|---|---|
| KZN depot (Mkondeni) → Jozini Clinic | Rain: origin area (Msunduzi). Heat: destination area (Jozini) | 22 of 24 | 5 | A night slot after the rain; the heat wave still covers it, but night ambient keeps peak cargo at 5.9 °C; spread 2.7 °C |
| Gauteng depot → Manguzi Hospital Clinic | Rain: the route uses a road the warning names. Heat: destination area | 23 of 24 | 6 | A night slot after the rain, peak cargo 6.0 °C; spread 3.3 °C |
| Eastern Cape depot (Mthatha) → Mount Frere Clinic | Snow: destination area. Rain: named road on the route | 12 of 24 | 12 | A slot before the snow; spread 5.7 °C |

In the Interruption Simulator, a 30-hour interruption with warnings applied ran
the Jozini and Manguzi appliances 3.4 °C warmer (the heat wave covers a third of
the outage) and left every other facility unchanged. These runs used simulated
warnings and, in the test environment, a climatology ambient in place of a live
forecast; they demonstrate the mechanism, not a real week.

---

## 12. Evidence: testing, validation and the pre-deployment audit

### Automated testing

**777 tests across 36 modules, all passing**, run for real on 24 September 2026.
Covered: the degradation science, the fridge learning, sensor capability, the
durable record, the route cost model, the custody record and certificate, the
weather providers, the appliance lifecycle, vehicle tracking, forecast scoring,
every pipeline node, and the service itself through HTTP, including its service
token. They include 32 physics and maths reference tests, 30 Monte Carlo tests
checked against closed-form statistics, and 5 real-data validation-loop tests.

### The platform tests

Every platform page is requested as every role, and every route must either
check the role or be on a short, explicit public list. Further tests cover
sign-in, the second factor, lockout, the rate limit, session limits, action
request approvals, the audit trail chain, the privacy features and a hardening
suite. The earlier interface harness for the Streamlit dashboard (eight
scenarios, 32 structural checks) was retired with the dashboard.

### The validation suite

**20 checks: 19 PASS, 0 FAIL, 1 SKIP.** The skip is forecast accuracy against a
real probe, which needs hardware. Highlights: the fitter recovers a known warming
rate to 2.1% from a noisy curve; an ice-lined fridge holds 2,090 minutes against
18 for a plain one; tampering is detected at the exact entry; departure timing
moves peak temperature by 2.02 °C; the interruption cause changes the p95
duration from 4.3 to 18.5 hours.

### Also verified end to end

- A warming episode with a deliberately wrong starting estimate (k 1.20)
  recalibrated the twin to 0.6395 against a true 0.62, promoting it to
  `field_calibrated`; the same curve labelled simulated left it `synthetic_only`.
- The twin registry accumulates across runs and is never reset.
- A custody chain survives a restart and a row edited in the database is
  detected.

### The pre-deployment audits (18 and 24 September 2026)

The system has been audited twice, end to end. The first audit found and fixed
**22 issues**; the second, after stock batches were added, found and fixed **29
more**, in the science as well as the service. Every one is now covered by a
test. The most important:

| Issue found | Why it mattered | Now |
|---|---|---|
| A wrong clinic key was accepted on Confirm delivery | The certificate became final and invalid, and the real clinic could never confirm | Refused, nothing stored |
| Any facility could confirm another's delivery | A confirmation that proves nothing | Only the destination can confirm |
| A second seal replaced an issued certificate | A confirmed delivery's countersignature could be wiped | Sealed once |
| Edited certificate contents kept a valid seal | A forged copy could look genuine | Detected |
| Register changes never reached the running service | Three fridges were judged against the wrong vaccine | Configuration applies unless an operator edited the unit |
| Blood held warm for a day was "usable" | No vial monitor meant no rule fired | 30-minute rule: review, then discard |
| A mistyped probe id created a phantom fridge | False entries in the priority list | Reading kept, not invented into an appliance |

From the second audit:

| Issue found | Why it mattered | Now |
|---|---|---|
| The heat budget used the mean-kinetic-temperature convention | A VVM30 product reached its end point after 110 days at 25 °C against the WHO specification's 193, so the percentage shown was not the quantity the dot on the vial integrates | Each VVM category's own two-point rate from WHO PQS E006 |
| Freeze minutes were added up over a lifetime | Three isolated noise samples months apart became a discard | An unbroken run of 15 minutes trips it |
| A restart rebuilt only the last 2,000 readings | A fridge forgot older heat exposure at every restart | Everything since the last deliberate reset |
| A back-dated removal kept counting exposure | Stock taken out on Monday kept ageing until the next restart | Rebuilt at the moment of removal |
| The appliance's own product governed a mixed fridge | Red cells (2 to 6 °C) judged against a vaccine's 8 °C limit | The tightest window among what is actually inside |
| An emptied fridge still demanded action | "Evacuate stock now" with no stock in it | Capped at watch, and skipped by dispatch and triage |
| A consignment could be received into stock twice | Doses counted twice | Refused, and a freeze recorded in any entry now carries in |
| The pipeline still routed on the fish-era road-roughness cost | Pipeline and service could disagree | Both route on vaccine heat damage |
| Real keys in the example configuration file | Keys must be treated as disclosed | Removed; rotation required |
| A failed weather request logged the OpenWeatherMap key | Anyone with the log had the key | Keys redacted from every weather log line |
| Any SAWS warning in the country would have driven every facility's plan | A Potchefstroom flood changing a Jozini trip | Warnings matched by municipality, road or province |
| The warnings client used parameter names the API does not accept | It would have failed on the first live call | Rewritten to the published specification |

Documentation claims were corrected in the same pass (test counts, validation
totals, primary track, graph status).

---

## 13. Category, TRL and track alignment

### Category A, TRL 4

A complete, tested, working prototype that has never run in a clinic. TRL 5
needs a regulatory review, TRL 6 clinical-investigation data, TRL 7 safe use in
an operational environment; none has happened. The Challenge Q&A (Q6) confirms
simulated device readings are acceptable at TRL 4 when clearly identified.
Category B needs market readiness, which does not exist.

### Primary track: Track 3, Secure Workflow and Referral Systems

- **The primary problem** is not unmeasured temperature; loggers exist. It is
  that information never becomes a defensible decision.
- **The main capability** is a tamper-evident, attributable, two-party custody
  record, produced offline, that a provincial system consumes as a stock
  disposition event.
- **Track 3's objectives**: secure, POPIA-compliant information exchange, and
  low-bandwidth, offline-first operation. Handler identity is a salted one-way
  hash; the chain is built and signed with no network and verified later.

### How the three tracks combine

| Track | Component | Contribution |
|---|---|---|
| Track 1, device | ESP32 with TMP117 / SHT4x / DHT22 probe, capability registry for seven sensor families | A reading whose trustworthiness is known |
| Track 2, AI | Self-calibrating digital twins, cause-shaped Monte Carlo risk, offline explanatory language model | A prediction with an honest interval |
| **Track 3, workflow (primary)** | Hash-chained, two-signature certificate and stock disposition event | A signed, auditable decision a province can act on |

Take any one away and the others lose their point: a reading nobody acts on, a
prediction nobody can check, or a certificate over data nobody can trust.

### Evaluation criteria

| Criterion | Evidence |
|---|---|
| Innovation and value addition | Section 9; `docs/INNOVATION.md` |
| Clinical utility and usability | Sections 5 and 6; `docs/PRODUCT_DESCRIPTION.md`, `docs/PLAIN_ENGLISH.md` |
| Technical support and security robustness | Sections 8, 12 and 15; `docs/SECURITY_AND_COMPLIANCE.md`, `docs/CERTIFICATE.md`; the Technical Architecture Report |
| Scalability and health system integration | Sections 14 and 18; `docs/IMPACT_AND_READINESS.md`; Technical Architecture Report, sections 26 to 28 |
| Team capability | Section 17; the Comprehensive Application Report, section 27 |
| Overall quality, clarity and completeness | The documentation set, 777 tests, and a validation report that publishes its own skip |

---

## 14. Market, impact and cost

### Market

- **Immediate:** the South African EPI, about 3,500 public facilities plus
  provincial and district depots and the vehicles between them.
- **Buyer:** a provincial Department of Health cold-chain or pharmaceutical
  services unit (not the clinic, which has no procurement budget for this).
- **Adjacent:** other temperature-sensitive medicines (insulin, oxytocin), blood
  services (a blood profile already exists), private pharmacy chains and
  wholesalers, SADC neighbours.

### Impact to be measured in a pilot

Doses discarded per facility per quarter before and after; excursions caught
before stock was lost; freeze events detected at all. Health outcome: fewer
children given stock that looks fine and is not.

### Cost

| Item | Cost |
|---|---|
| Probe node components per appliance | about R400 to R800 |
| District of fifty appliances | about R40,000 of hardware plus one ordinary computer |
| Licences, cloud, per-message fees | none |

**Proposed pilot pricing** (not yet agreed with any customer):

| Item | Price |
|---|---|
| Once-off per monitored fridge (probe, assembly, calibration, installation) | R1,500 |
| Monthly per fridge (software, support, updates) | R150 |
| Licence fee during the pilot | none |
| Five-year cost per fridge | R10,500 |

**Indicative pilot budget:** about R233,200 for a three-month district pilot
(50 calibrated nodes, reference logger, district computer, routers and data,
travel and training, regulatory advice, an independent security review, legal
review and 10% contingency). These are planning figures, not quotes; the line
items are in the Comprehensive Application Report, section 11.

One ice-lined refrigerator's worth of spoiled vaccine usually costs more than
instrumenting the whole facility. The case does not rest on an optimistic
wastage-reduction figure, so none is quoted.

### Sustainability

Running costs are close to zero by design. A deployment that loses its funding
keeps running, because the usual failure of health technology in
resource-limited settings is the second year, when a subscription lapses.

### Commercial position

No revenue, customers, contracts or letters of intent, and no deployments.
Intended model: a once-off fee per monitored fridge plus a monthly support
agreement per fridge, sold to a province, with no per-user licence. Channels
as the product grows: direct to provincial Departments of Health, then
cold-chain equipment suppliers and integrators, NGOs and donor programmes,
private pharmacy groups and SADC neighbours. Today it is a working prototype
looking for a pilot site.

---

## 15. Security, privacy and regulation

### Personal information

Almost none, by design. No patient data at all. Handler identity is never stored:
a salted one-way hash of a staff number instead. Vehicle positions are held
against an asset, not a person (a retention limit is still to be set).

The platform holds staff accounts, and the POPIA features for them are built: a
privacy notice confirmed at first sign-in; email and staff number only on the
person's own withdrawable consent; a "My information" page where a person sees
their information and downloads it as a PDF; South African ID numbers refused in
free-text notes; an erasure command (`manage.py erase_personal_data`); and POPIA
notices on the paper forms. Details are in `docs/POPIA.md`.

### Integrity

Hash-chained, append-only custody records; two signatures under two keys held by
two parties; verification from what is stored on disk; a broken chain shown, never
discarded; every reading's provenance permanent; SQLite in write-ahead logging
mode survives a power cut mid-write; repeated deliveries never double-count.

### Transport and credentials

MQTT over TLS with per-device credentials; public test brokers refused. Credential
checks report fingerprints, never keys.

**In place since 24 September 2026:** sign-in with role-based access; Argon2
password hashing; an authenticator-app second factor for Managers and
Administrators; lockout after 5 failures and a per-address sign-in rate limit;
15-minute idle and 8-hour absolute sessions; a hash-chained, HMAC-signed audit
trail of every sign-in, page and change, with a chain check and CSV export. The
service needs a token on every route and refuses to answer without one unless
`COLDPROOF_ALLOW_OPEN_SERVICE=1` is set; probes get a narrower ingest token.
CORS is off by default, the service listens on 127.0.0.1, and every page carries
security headers and a content security policy.

**Gaps stated:** no TLS/HTTPS hosting yet (a reverse proxy is needed; today
both processes listen only on the local machine); custody seals use HMAC-SHA256,
and Ed25519 public-key signatures are not built; no independent security review
or penetration test; PostgreSQL for production is written but untested; no
automated backups; probes share one ingest token rather than one per device; the
signing key is the published demonstration key until one is set, and the
certificate says so.

### Regulation

Not yet determined. The system makes no clinical decision about a patient; it
assesses stored medicine and recommends a disposition, which suggests quality
infrastructure and not a medical device, but a formal **SAHPRA opinion** is
needed. The deterministic engine is fully separable and auditable, and the
language model is architecturally excluded from every decision, which would be
the basis of any submission. If it is classified as a device, the path is
SAHPRA's classification guidance and its 2025 guidance on AI and
machine-learning enabled devices, an ISO 13485 quality system and a section 22C
establishment licence. SAHPRA registration is a roadmap item, not a claim.

### POPIA and other standards

The founder will act as Information Officer and register with the Information
Regulator before the first pilot. A breach would be reported under section 22.
The system also works to WHO PQS temperature-monitoring accuracy (plus or minus
0.5 °C), ICH Q1A and USP chapter 1079 for mean kinetic temperature, the ECT Act
for signed electronic records, and, for integration, the National Health
Normative Standards Framework for Interoperability. The full compliance matrix
is in the Technical Architecture Report, section 25.

---

## 16. Risks and how we handle them

| Risk | Mitigation |
|---|---|
| The thermal model is not validated against a real fridge (highest risk) | One holdover test on one fridge, one afternoon; the scoring machinery is already running |
| Cheap sensors drift | Each sensor's stated accuracy is modelled and verdicts it cannot support are held back; commissioning reference check planned |
| Signing keys | Demonstration key flagged on every certificate; key generation built; distribution to depots is an operational step not yet done |
| Ingest security | TLS supported, public brokers refused; device identity scheme designed |
| Regulatory pathway | Formal SAHPRA opinion sought before deployment |
| Scale | District scale runs today on SQLite; the same schema runs on PostgreSQL for provincial scale |
| Adoption | Designed for a nurse with thirty seconds; not yet tested with real users in a clinic |
| Single-founder team | Documentation, tests and run order written so another engineer can take over; advisory board and early hires in the growth plan |
| No pilot site yet | Approach several districts in parallel through the mLab Northern Cape network |

Incidents are graded in four levels (stock at risk, service down, degraded,
minor). For the most serious, the facility and district pharmacist are told
within one hour and fall back to the paper chart; every incident ends with a
written review and a new test. The full risk register and procedure are in the
Technical Architecture Report, section 23.

---

## 17. Team, partners and funding

### Team

**Thabiso Lekwadu**, founder and CEO of Tech Trail Digital Solutions, a
Johannesburg technology company offering data and AI solutions, web
development, business intelligence, compliance and business systems work to
South African small businesses and organisations. He designed and built the
whole of ColdProof SA: sensor firmware, data pipeline, prediction models,
web platform, routing and custody records. ColdProof SA grew out of EcoTransit NC,
his cold-chain platform for the MICT SETA hackathon. Earlier data science work
includes a crime hotspot prediction system built with the same pipeline tools.

It is a single-founder team. Nothing has yet been scaled to many sites and no
investment has been raised.

### Planned governance and hires

| Planned | Purpose |
|---|---|
| Advisory board: clinical pharmacist, cold-chain logistics specialist, regulatory and quality adviser, information security adviser | Clinical safety sign-off, operational fit, SAHPRA and ISO 13485, security and POPIA |
| Field support technician | Installation, probe swaps, support during the district pilot |
| Hardware and quality lead | Contract manufacturer and calibration records |
| Part-time clinical pharmacist | Clinical input |
| Software engineer | Reduce single-founder dependency at provincial scale |

### Partners

| Organisation | Relationship |
|---|---|
| mLab Northern Cape (Galeshewe, Kimberley) | **Current**: incubation and mentorship |
| South African Weather Service via AfriGIS | Supplier: official warnings (access being set up) |
| OpenStreetMap, Humanitarian Data Exchange, OpenWeatherMap, Open-Meteo, Traccar | Open data and software the system builds on |
| Provincial Department of Health, university research group, electronics contract manufacturer, regulatory adviser | Sought |

Only mLab Northern Cape is a confirmed collaboration.

### Funding

Self-funded to date through the founder's time and Tech Trail Digital
Solutions. No grants, prizes, loans or equity, and no investors. The ask is
funding for field validation: the holdover study, a pilot batch of calibrated
probes and a three-month district pilot.

---

## 18. Growth plan and what is needed next

| Step | Duration | What it proves |
|---|---|---|
| 1. One fridge, one logger | One afternoon | Turns the thermal model from indicative to measured |
| 2. One node, one clinic | Two weeks | Real predictions scored against real outcomes; the SKIP becomes a result |
| 3. One district, 10 to 20 fridges | Three months | Whether staff use it, whether the ranking matches expert judgement, whether certificates are accepted |
| 4. Provincial | After the pilot | PostgreSQL, stock-system integration, formal regulatory position |

**Stop condition:** if measured warming rates from step 1 differ from the
indicative ones by more than about a factor of two, the margins are not usable
and the model is rebuilt before anything is deployed.

### Timeline

| When | Milestones |
|---|---|
| Q4 2026 | Verify SAWS warnings on the live feed; rotate disclosed keys; step 1 holdover test; register Information Officer; approach pilot districts through mLab Northern Cape |
| Q1 2027 | Step 2 single clinic; HTTPS hosting and Ed25519; request SAHPRA opinion; form advisory board; build pilot batch |
| Q2 to Q3 2027 | Step 3 district pilot (preferred: Northern Cape); usability study; independent security review; first hire |
| Q4 2027 | Publish pilot results and cost-effectiveness analysis; first paid support agreement; custom circuit board; select contract manufacturer |
| 2028 | Provincial rollout; PostgreSQL; SVS / RxSolution connection; FHIR and district indicators; blood and other medicines |
| 2029 onward | Further provinces; private sector; SADC neighbours |

### Support and operations once deployed (planned)

Three support levels: a trained facility champion, the district pharmacist,
then Tech Trail by phone, email and remote session with a four-hour response
for critical issues in working hours. Daily automatic backups, monthly updates
tested at one site first, quarterly probe checks against a reference
thermometer, a district spare-probe pool, and a monthly service report. Pilot
targets: at least 99.5% availability, at least 98% of readings received, a
silent probe flagged within 30 minutes. Staff time: about five minutes twice a
day for a nurse, about 30 minutes a day for the district pharmacist; training
takes 45 minutes for facility staff and half a day for district and depot staff.

### Before deployment (action list)

1. Rotate the OpenWeatherMap key ending `a947` and delete the old one from the
   account.
2. Generate a real depot signing key (`uv run coldproof-build --keygen`) and
   receiver keys per clinic; treat the value that was in `.env.example` as
   disclosed.
3. Install with `uv sync --extra app --extra web` (a bare `uv sync` removes the
   service and platform packages).
4. After the first restart, check each appliance card shows its configured
   product.
5. Sign in to the platform and walk through every tab once, as each of the three
   roles.
6. When the SAWS key arrives: set `SAWS_CLIENT_ID`, `SAWS_CLIENT_SECRET` and
   `SAWS_API_KEY`, keep `SAWS_PRODUCTS=warnings`, run
   `uv run coldproof-build --check-keys` (it makes one real feed call and says
   which stage failed if any), then mark the warnings adapter verified.
7. Secure a provincial pilot partner (critical path), a hardware assembly
   partner, and a SAHPRA opinion.
8. Register the Information Officer with the Information Regulator and set the
   vehicle position retention period with the pilot province.

---

## 19. Suggested slide deck

| # | Slide | Key message | Visual |
|---|---|---|---|
| 1 | Title | ColdProof SA: how many minutes the vaccine has left, and proof it stayed cold | Product name, Category A, TRL 4, Track 3 |
| 2 | The invisible failure | Heat is a budget, freezing is a cliff, and the vial monitor only sees heat | Two icons: fuel gauge and cliff edge |
| 3 | The scale | 14 to 35% of fridges expose vaccine to freezing; 47% of KZN private Janssen wastage from cold-chain failure | Three statistics |
| 4 | What changed | Load shedding ended; load reduction, faults and failing appliances did not | Timeline |
| 5 | The gap | Alarms report the present; nobody knows which fridge to empty first | Existing-tools table (section 3) |
| 6 | The solution | Watch, learn, predict, rank, plan, prove | Six-step strip |
| 7 | One room, three answers | Same outage at Jozini: 6.5 minutes, 160 minutes, 2,080 minutes | Three fridge cards |
| 8 | The science, simply | Newton, latent heat, Arrhenius, freezing threshold | Warming curve with hold then decay |
| 9 | Self-calibration | Every outage is a free measurement; uncertainty shrinks with evidence | Before and after: 1.20 → 0.64 (true 0.62) |
| 10 | Triage | Evacuate, stage backup, monitor, in order, with reasons | Triage table (section 11) |
| 11 | The cause matters | Same four hours, different tails; p95 4.3 to 18.5 h | Four duration curves |
| 12 | Moving stock | Mixed loads judged by the weakest product; route priced in vaccine damage | Route map coloured by cargo temperature |
| 13 | Timing beats routing | About 2 °C from departure time; a fraction of a degree from road choice | Departure-window bars |
| 13b | Official warnings, hour by hour | SAWS warnings for the route change only the slots they overlap; orange rain makes a slot not advised | Slot table with the SAWS warnings and Advised columns |
| 14 | Proof of cold | Chain, depot seal, clinic countersignature; provisional to final | Two-state certificate |
| 15 | Safeguards | Wrong key, wrong clinic, second seal, edited copy: all refused | Checklist |
| 16 | Honesty by design | Real vs simulated, and the rules that keep them apart | Two-column table |
| 17 | Three tracks, one system | Device → AI → secure workflow | Integration diagram |
| 18 | Architecture | Offline-first, one computer, SQLite, FastAPI, Kedro, Django web platform | Layer diagram (Technical Architecture Report, section 4) |
| 19 | Evidence | 777 tests, 19 of 20 checks pass with 1 honest skip, 51 audit fixes | Numbers panel |
| 20 | Security and POPIA | No patient data, hashed handlers, sign-in with roles and a second factor, signed audit trail, gaps stated (no HTTPS hosting, no independent review yet) | Icons |
| 21 | Impact and cost | R400 to R800 per appliance, no licences, keeps running unfunded | Cost table |
| 21b | Pricing | R1,500 once-off plus R150 a month per fridge (proposed); five-year cost R10,500 | Price card |
| 22 | Growth plan | Afternoon → two weeks → three months → province, with a stop condition; dated timeline to 2029 | Four-step path and timeline |
| 22b | Team and partners | Solo founder, mLab Northern Cape incubation, planned advisory board and hires | Team card and partner list |
| 23 | The ask | Funding for field validation (about R233,200 pilot estimate), a provincial pilot district, a hardware partner, a SAHPRA opinion | Four asks |

Demonstration flow for a live session (about seven minutes): Cold Chain Monitor
with the feed running → start an outage on JOZ-FRIDGE-03 and watch it climb the
ranking → Interruption Simulator, switch the cause → Digital Twins → Plan a move
from the red panel → evaluate a mixed load, show the map and departure windows
(with SAWS warnings: the not-advised slots and the warmed ones) →
raise, seal, download the provisional PDF, confirm delivery, download the final
PDF, verify → Validation tab.

---

## 20. Anticipated questions and answers

**Is any of this real data?** The facilities, road network, boundary, weather and
science are real. The fridge readings are simulated and labelled as such
everywhere; `/health` reports that none of the stored readings came from a real
instrument. The next step is one real fridge.

**What happens when damaged vials are taken out and fresh ones put in?**
Each delivery is recorded as its own batch, and each batch only counts the
readings from its own time in the fridge. The fresh vials start clean, the
removed ones keep the record of what they went through (so a discard can be
justified later), and a restart rebuilds every batch the same way.

**Does it actually find the best road?** It finds the road with the least
predicted vaccine damage for that product. For a refrigerated van that is the
fastest road, and the system says so. Departure timing is where the value is.

**What stops the language model giving a clinical instruction?** It never holds
the decision. The disposition is computed first and written outside the
generated text, the model is given only figures, and without the model the
system loses nothing.

**Why not a blockchain?** The requirement is an append-only log with keys the
clinic does not hold. That needs no consensus network and costs nothing offline.

**What if the clinic loses its key?** Its certificates stay provisional until it
has a new one. Nothing becomes unreadable, which is why the record is signed and
not encrypted.

**What if the sensor is cheap?** The system knows each sensor's range and
accuracy. A sensor that cannot read below zero cannot support a "no freeze" claim,
and the verdict is held at review.

**How do you know your predictions are accurate?** Every prediction is written
down before the outcome and scored afterwards, including whether the stated
uncertainty band held. Against real hardware that figure does not exist yet, and
the report says SKIPPED until it does.

**Is it a medical device?** Not determined. It makes no decision about a patient.
A formal SAHPRA opinion is on the roadmap.

**Why Track 3?** The unsolved problem is turning a temperature into a defensible,
signed, shareable decision. The device and the AI serve that.

**What happens when SAWS issues a warning?** It is matched to the places it
names, with the basis shown (municipality, a road on the route, or only the
province, which is not applied by default). It then changes only the hours it
covers: a heat wave warms those hours of a trip or an outage, orange or red rain,
flooding or snow makes a departure not advised. The temperature offsets are the
system's own stress cases, because a warning carries a category and not a
temperature; the weather service decides which case applies, where and when.

**What does it cost to run?** Hardware of R400 to R800 per appliance and one
computer. No licences or subscriptions, so it keeps running if funding stops.
The proposed pilot price is R1,500 once-off plus R150 a month per fridge.

**Where is it deployed?** Nowhere yet. The demonstration attaches simulated
readings to real facility records (Jozini, Manguzi, the Northern Cape depot);
none of those facilities has equipment installed or is involved.

**Who is behind it and how is it funded?** Thabiso Lekwadu through Tech Trail
Digital Solutions, self-funded, with incubation and mentorship from mLab
Northern Cape. There are no investors.

**How will you support it in the field?** Three support levels, a district
spare-probe pool and a four-hour response for critical issues, first run in
the pilot. See section 18.

---

## 21. Key numbers at a glance

| Number | What it is |
|---|---|
| 1,831 | Health facilities covered, all nine provinces |
| 1.6 million / 1.66 million | Road graph nodes / edges |
| 271,549 km | National road length in the graph |
| 10 | Products modelled (9 vaccines plus blood) |
| 12 | Platform tabs, shown by role |
| 71 | Service endpoints |
| 777 | Automated tests across 36 modules, all passing |
| 19 / 0 / 1 | Validation checks passed / failed / skipped (of 20) |
| 51 | Issues found and fixed across two audits |
| 2.1% | Error recovering a known warming rate from a noisy curve |
| 18 vs 2,090 min | Holdover of a plain fridge against an ice-lined one |
| 2.4x | How much faster vaccine ages at 12 °C than at 5 °C |
| ~2 °C | Peak cargo temperature moved by departure timing |
| 0.4% | Gain from road choice alone (earlier measurement) |
| 6.5 / 160 / 2,080 min | Margins of three fridges in one Jozini room |
| R400 to R800 | Probe node per appliance |
| R1,500 + R150 a month | Proposed pilot price per fridge |
| about R233,200 | Indicative three-month district pilot budget |
| 0 | Sites deployed today |
| TRL 4, Category A, Track 3 | The entry |
