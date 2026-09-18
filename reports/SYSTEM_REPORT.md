# ColdProof SA: System Report

**Knowing how many minutes the vaccine has left, and proving it stayed cold.**

| | |
|---|---|
| Product | ColdProof SA, a predictive cold-chain integrity system for vaccines and temperature-sensitive medicines |
| Competition | 2026 South Africa MedTech Innovation Challenge (Department of Science, Technology and Innovation / Innovation Bridge), closing 25 September 2026, 23:59 SAST |
| Entry | **Category A, TRL 4. Primary track: Track 3, Secure Workflow and Referral Systems**, with Track 1 (device capability) and Track 2 (AI decision support) integrated |
| Status | Working, tested prototype. 594 automated tests passing. Sensor readings in the demonstration are simulated and labelled as such everywhere |
| Report date | 18 September 2026 |
| Purpose | The presentation source document. Section 18 is a slide-by-slide outline built from it |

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
17. Roadmap and what is needed next
18. Suggested slide deck
19. Anticipated questions and answers
20. Key numbers at a glance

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
- **Live vehicle** progress, deviation, ETA from observed speed, and predicted
  against measured cargo temperature.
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

### 6.6 🤖 AI Advisory

Turns a decision into a paragraph for a report or a message. **The deterministic
engine makes every decision; the language model only explains a decision already
made, from figures it is given.** It runs locally on a CPU with no cloud, and if
it is not installed the same briefing is written from templates.

### 6.7 🧪 Validation

A 20-check evidence suite that publishes its own failures and skips, and
"predict, then check": mean absolute error, bias and 95% interval coverage,
counting real instruments only.

---

## 7. The science, simply

| Idea | Plain version | Why it matters |
|---|---|---|
| Newton's law of cooling | A fridge warms quickly at first, then more slowly, at a rate set by one number, **k** | k is a property of *this* appliance: its insulation, how full it is, its door seal |
| Latent heat | Ice holds temperature while it melts, so ice-lined fridges and cooler boxes hold before they warm | Without it, holdover is underestimated about tenfold |
| Learning from outages | Every power cut and long door-opening is a free measurement of k | Folded in with a Kalman filter, so one odd afternoon cannot throw the estimate |
| Arrhenius kinetics | Heat damage speeds up with temperature in a known way | Gives Mean Kinetic Temperature and a **heat budget** calibrated to WHO VVM categories |
| Freezing | A threshold, not a budget: 15 minutes at or below −0.5 °C destroys a freeze-sensitive product | Tracked separately, never reset |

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

**594 tests across 22 modules, all passing**, run for real on 18 September 2026
with the national road graph loaded. Covered: the degradation science, the fridge
learning, sensor capability, the durable record, the route cost model, the
custody record and certificate, the weather providers, the appliance lifecycle,
vehicle tracking, forecast scoring, every pipeline node, and the service itself
through HTTP.

### The interface harness

Executes the entire dashboard with every button pressed across eight scenarios
(healthy, interactive, removal, custody, SAWS warnings, uncalibrated, degraded,
no backend). **13 of 13 checks pass.**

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

### The pre-deployment audit (18 September 2026)

A full test of the system before deployment found and fixed **22 issues**, each
now covered by a test. The most important:

| Issue found | Why it mattered | Now |
|---|---|---|
| A wrong clinic key was accepted on Confirm delivery | The certificate became final and invalid, and the real clinic could never confirm | Refused, nothing stored |
| Any facility could confirm another's delivery | A confirmation that proves nothing | Only the destination can confirm |
| A second seal replaced an issued certificate | A confirmed delivery's countersignature could be wiped | Sealed once |
| Edited certificate contents kept a valid seal | A forged copy could look genuine | Detected |
| Register changes never reached the running service | Three fridges were judged against the wrong vaccine | Configuration applies unless an operator edited the unit |
| Blood held warm for a day was "usable" | No vial monitor meant no rule fired | 30-minute rule: review, then discard |
| A mistyped probe id created a phantom fridge | False entries in the priority list | Reading kept, not invented into an appliance |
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
| Scalability and health system integration | Section 14; `docs/IMPACT_AND_READINESS.md` |
| Team capability | To be completed by the applicant |
| Overall quality, clarity and completeness | The documentation set, 594 tests, and a validation report that publishes its own skip |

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
| Probe node per appliance | about R400 to R800 |
| District of fifty appliances | about R40,000 of hardware plus one ordinary computer |
| Licences, cloud, per-message fees | none |

One ice-lined refrigerator's worth of spoiled vaccine usually costs more than
instrumenting the whole facility. The case does not rest on an optimistic
wastage-reduction figure, so none is quoted.

### Sustainability

Running costs are close to zero by design. A deployment that loses its funding
keeps running, because the usual failure of health technology in
resource-limited settings is the second year, when a subscription lapses.

### Commercial position

No revenue, customers or letters of intent. Intended model: a per-site support
and maintenance agreement with a province. Honestly: a working prototype looking
for a pilot site.

---

## 15. Security, privacy and regulation

### Personal information

Almost none, by design. No patient data at all. Handler identity is never stored:
a salted one-way hash of a staff number instead. Vehicle positions are held
against an asset, not a person (a retention limit is still to be set).

### Integrity

Hash-chained, append-only custody records; two signatures under two keys held by
two parties; verification from what is stored on disk; a broken chain shown, never
discarded; every reading's provenance permanent; SQLite in write-ahead logging
mode survives a power cut mid-write; repeated deliveries never double-count.

### Transport and credentials

MQTT over TLS with per-device credentials; public test brokers refused. Credential
checks report fingerprints, never keys. **Gaps stated:** no authentication on the
service yet and plain HTTP in the prototype (local network only); a device
identity scheme is designed, not built; the signing key is the published
demonstration key until one is set, and the certificate says so.

### Regulation

Not yet determined. The system makes no clinical decision about a patient; it
assesses stored medicine and recommends a disposition, which suggests quality
infrastructure and not a medical device, but a formal **SAHPRA opinion** is
needed. The deterministic engine is fully separable and auditable, and the
language model is architecturally excluded from every decision, which would be
the basis of any submission. SAHPRA registration is a roadmap item, not a claim.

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

---

## 17. Roadmap and what is needed next

| Step | Duration | What it proves |
|---|---|---|
| 1. One fridge, one logger | One afternoon | Turns the thermal model from indicative to measured |
| 2. One node, one clinic | Two weeks | Real predictions scored against real outcomes; the SKIP becomes a result |
| 3. One district, 10 to 20 fridges | Three months | Whether staff use it, whether the ranking matches expert judgement, whether certificates are accepted |
| 4. Provincial | After the pilot | PostgreSQL, stock-system integration, formal regulatory position |

**Stop condition:** if measured warming rates from step 1 differ from the
indicative ones by more than about a factor of two, the margins are not usable
and the model is rebuilt before anything is deployed.

### Before deployment (action list)

1. Rotate the OpenWeatherMap key ending `a947` and delete the old one from the
   account.
2. Generate a real depot signing key (`uv run coldproof-build --keygen`) and
   receiver keys per clinic; treat the value that was in `.env.example` as
   disclosed.
3. Install with `uv sync --extra app` (a bare `uv sync` removes Streamlit).
4. After the first restart, check each appliance card shows its configured
   product.
5. Walk through every dashboard tab once in a real Streamlit session.
6. When the SAWS key arrives: set `SAWS_CLIENT_ID`, `SAWS_CLIENT_SECRET` and
   `SAWS_API_KEY`, keep `SAWS_PRODUCTS=warnings`, run
   `uv run coldproof-build --check-keys` (it makes one real feed call and says
   which stage failed if any), then mark the warnings adapter verified.
7. Secure a provincial pilot partner (critical path), a hardware assembly
   partner, and a SAHPRA opinion.

---

## 18. Suggested slide deck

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
| 18 | Architecture | Offline-first, one computer, SQLite, FastAPI, Kedro, Streamlit | Layer diagram (Technical Architecture Report, section 4) |
| 19 | Evidence | 594 tests, 19 of 20 checks pass with 1 honest skip, 22 audit fixes | Numbers panel |
| 20 | Security and POPIA | No patient data, hashed handlers, TLS, gaps stated | Icons |
| 21 | Impact and cost | R400 to R800 per appliance, no licences, keeps running unfunded | Cost table |
| 22 | Roadmap | Afternoon → two weeks → three months → province, with a stop condition | Four-step path |
| 23 | The ask | A provincial pilot district, a hardware partner, a SAHPRA opinion | Three asks |

Demonstration flow for a live session (about seven minutes): Cold Chain Monitor
with the feed running → start an outage on JOZ-FRIDGE-03 and watch it climb the
ranking → Interruption Simulator, switch the cause → Digital Twins → Plan a move
from the red panel → evaluate a mixed load, show the map and departure windows
(with SAWS warnings: the not-advised slots and the warmed ones) →
raise, seal, download the provisional PDF, confirm delivery, download the final
PDF, verify → Validation tab.

---

## 19. Anticipated questions and answers

**Is any of this real data?** The facilities, road network, boundary, weather and
science are real. The fridge readings are simulated and labelled as such
everywhere; `/health` reports that none of the stored readings came from a real
instrument. The next step is one real fridge.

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

---

## 20. Key numbers at a glance

| Number | What it is |
|---|---|
| 1,831 | Health facilities covered, all nine provinces |
| 1.6 million / 1.66 million | Road graph nodes / edges |
| 271,549 km | National road length in the graph |
| 10 | Products modelled (9 vaccines plus blood) |
| 7 | Dashboard screens |
| 61 | Service endpoints |
| 594 | Automated tests, all passing |
| 19 / 0 / 1 | Validation checks passed / failed / skipped (of 20) |
| 13 of 13 | Interface harness checks |
| 22 | Issues found and fixed in the pre-deployment audit |
| 2.1% | Error recovering a known warming rate from a noisy curve |
| 18 vs 2,090 min | Holdover of a plain fridge against an ice-lined one |
| ~2 °C | Peak cargo temperature moved by departure timing |
| 0.4% | Gain from road choice alone (earlier measurement) |
| 6.5 / 160 / 2,080 min | Margins of three fridges in one Jozini room |
| R400 to R800 | Probe node per appliance |
| TRL 4, Category A, Track 3 | The entry |
