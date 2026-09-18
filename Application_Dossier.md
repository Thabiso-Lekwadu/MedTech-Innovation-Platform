# ColdProof SA — 2026 South Africa MedTech Innovation Challenge

**Working application dossier · Category A · Track 3 primary (decided 18 September 2026; this dossier originally argued Track 2)**
Prepared 14 September 2026 · Closing date 25 September 2026, 23:59 SAST (11 days)

> **Superseded on the primary track.** This dossier was written arguing Track 2
> (Part 5.2). The final decision, taken on 18 September 2026, is **Track 3,
> Secure Workflow and Referral Systems**, with Tracks 1 and 2 shown as
> integrated components. The justification to use on the form is in
> `docs/TRL_AND_TRACK.md`, and `docs/PRODUCT_DESCRIPTION.md` matches it. Part
> 5.2 below is kept as the record of the earlier argument; the Track 2 material
> in it remains valid as the description of the AI component. Where this
> dossier and the `docs/` set disagree on anything else, the `docs/` set is
> the current one.

Refactored from *EcoTransit NC* (MICT SETA National Skills Challenge Hackathon 2026).

> **Read `Codebase_Audit.md` alongside this.** A full module-by-module pass over
> `nc_coldchain_kedro/` and `files/` changed two conclusions below:
> - **Track 2 is stronger than stated here.** `live_backend.py` runs
>   **Qwen2.5-1.5B-Instruct locally on CPU, fail-soft** — a genuinely offline edge
>   LLM, matching Track 2's wording almost exactly. Part 5.2's "where is the AI"
>   warning is over-cautious; use the boundary condition in that document instead.
> - **The hardware is a bigger problem than Part 0.2(f) says.** The sensor may be a
>   **Wokwi simulation**, and the photographed bench part is a **DHT11**, which
>   cannot read below 0 °C at all — so it cannot detect the freeze excursion that
>   is now the headline differentiator. See that document's Correction 2.
>
> It also found that **departure-window scoring already exists**
> (`/v1/simulation/compare-slots`), and that the MQTT path runs unauthenticated
> over a public test broker.

---

# PART 0 — Straight talk before you write a word

You asked me to be direct about gaps and overclaims. There are seven, and three of
them would cause you real trouble at screening or in front of a technical judge.
Fix these first; everything after Part 0 assumes they are fixed.

## 0.1 Three things that could sink the application

### (a) The load-shedding framing is out of date — this is the big one

Your problem statement is built on scheduled load shedding. **National load
shedding has not been implemented in South Africa since 16 May 2025**, and Eskom
reported **441 consecutive days without it as at 31 July 2026**. By the 25
September closing date that streak is close to 500 days. A South African
health-sector judging panel lives here. An application whose central risk driver
is load shedding will read as written in 2023, and the credibility hit lands
before anyone looks at your engine.

> **Do not "correct" this in the other direction.** It is tempting to soften the
> claim to "load shedding is reduced but still happening". That is contradicted
> by Eskom, gov.za and SAnews independently, and a judge who checks will find
> the project disagreeing with the government's own published statements. The
> streak is real. The honest reframe is *load reduction*, which is a different
> thing and is still in force.

This is fixable and the fix makes the application *better*, because the honest
version is more precise **and lands in exactly the province the demonstration is
set in**:

- **Load reduction is not load shedding, and it is still running.** Eskom
  continues targeted throttling of overloaded distribution networks because of
  illegal connections and meter tampering. As at 17 July 2026 it affected
  **approximately 7% of Eskom's 7.2 million customers, down from a peak of
  23.5%**, and **KwaZulu-Natal, Gauteng and the Eastern Cape are the only three
  provinces where it remains in force** — six provinces have been declared
  load-reduction-free. Jozini Clinic, the facility this demonstration is built
  around, is in KwaZulu-Natal. That is a far stronger and more current argument
  than load shedding, and it is geographically on point.
- **Unplanned distribution faults and planned municipal maintenance** are now the
  dominant interruption modes at rural facilities, and they are *not* in any
  national schedule.
- **Equipment failure is a first-class cause, not a footnote.** A compressor that
  dies, or a door seal that has perished, produces the same outcome as an outage
  and is far more common in a clinic than a national generation shortfall.

So: generalise the driver from "load shedding" to **"any interruption of cooling,
from any cause"**, and let the scheduled-outage feed be one input among several.
The engine does not care why the fridge stopped cooling. Say so explicitly — it
makes the product durable against exactly the kind of policy change that has just
happened to you.

Keep EskomSePush as a *data source* if you like, but do not make it the premise.

### (b) The 12% / 2019 NDoH cold chain audit figure does not verify

I could not find this figure or that audit. Not on the NDoH knowledge hub, not in
the peer-reviewed literature, not in the trade press. It may exist in a document
that is not indexed, but **I cannot confirm it and neither, probably, can a judge.**

Section 10 of the Guidelines makes "reviewed for accuracy" a checklist item, and
Section 8 says moderation may include verification. An unverifiable
government-audit citation, used as the headline statistic in a health-sector
application, is a poor risk to take for a number you do not need — because the
verifiable numbers are *stronger*. Use these instead (full citations in Part 4):

| Instead of | Use |
|---|---|
| "12% of facilities had a cold chain break (2019 NDoH audit)" | **Between 14% and 35% of refrigerators or transport shipments have exposed vaccine to freezing temperatures; in studies covering entire distribution chains, 75–100% of shipments were exposed at least once** (Matthias et al., *Vaccine*, 2007) |
| — | **The problem has not improved in the decade since.** Exposure to below-recommended temperatures during storage was **33% in higher-income and 37.1% in lower-income countries**, and during shipment **38% and 19.3%** (Hanson et al., *Vaccine*, 2017 — the formal update to Matthias) |
| — | **In KwaZulu-Natal specifically: cold chain failure accounted for 47% of private-sector and 38% of public-sector Janssen vaccine wastage, and 15% of private-sector Pfizer wastage** (Manickum & Mathibe, *International Health*, 2025) |
| — | **270,991 zero-dose children in South Africa in 2024, 24.0% of the target population**; measles 1st dose coverage **75.5%**; only **18 districts and 4 provinces** reached the 80% target (NDoH, 2025) |

The KwaZulu-Natal figures are the ones to lead with: same province as the
demonstration, peer-reviewed, and about cold chain failure specifically rather
than about temperature exposure in general.

**Two cautions on that source, so nobody is caught out.** First, the paper's own
*aggregate* wastage percentages ("about 2% and 1%") do not reconcile with its
denominators — 7,210 / 709,605 is 1.02%, not 2%. Cite the cold-chain
*proportions of wastage* above, which do reconcile, and never the headline
aggregate. Second, the sample is modest (Pfizer data from 84 of 275 public
facilities; the 47% figure rests on 72 vials from nine private facilities) and a
published correspondence letter makes the self-report-bias point. Present it as
indicative, give the denominators, and pre-empt the challenge rather than
waiting for it.

If you do have the source for the 12% figure, cite it precisely — document title,
year, page. If you cannot produce it on demand, cut it. **It has been removed
from the codebase.**

### (c) Your own validation report says the routing differentiator does not work

`files/validation_report.md`, dated 2026-08-23, reports:

> **Cold-Chain Optimizer — FAIL.** Across 20 long-haul O/D pairs (mean separation
> 369 km, all ≥ 50 km apart), the spoilage-optimized router only beats the
> time-only router by 0.4% on average (range 0.0–2.2%), against a 5% target. This
> is a real shortfall, not a sampling artifact.

Your prompt asks me to lead the Innovation section with "predictive vs reactive"
routing. **Do not lead with route selection.** If a technical judge asks for your
validation evidence — and Section 11.5 invites exactly that — you hand them a
document that says your headline feature fails its own test.

Read the 0.4% honestly: it is not a bug, it is a finding. South Africa's national
road network is good enough that the spoilage-optimal path and the time-optimal
path are usually **the same path**. That is a true and interesting result. It means
the value was never in *which road* — it is in:

1. **Whether and when to dispatch at all** (departure-window selection against the
   day's thermal profile), and
2. **The stationary storage leg**, where vaccines spend more than 99% of their life
   and where no routing decision exists to be made.

Lead with storage. It is the larger problem, it is where your engine has an
uncontested claim, and it converts a failed test into a deliberate scope decision.

## 0.2 Four more corrections, less fatal but worth making

### (d) The proof-of-cold certificate does not exist in your codebase

The EcoTransit report describes "a tamper-evident proof-of-cold certificate" as a
delivered feature. A grep of the repository finds the phrase exactly once, in an
advisory string in `live_backend.py` line 2436. There is no certificate generation,
no hashing of records, no signing, nothing. The two `hashlib` calls that do exist
are a deterministic RNG seed and a config fingerprint — unrelated.

This matters more than it looks, because the certificate **is your entire Track 3
claim**. I have built it (`src/coldchain_med/custody_record.py`, ~200 lines,
working, with a tamper test). Use that. Do not describe it as pre-existing.

### (e) "Q10/Arrhenius" overstates what is implemented

Your prompt says to "keep the underlying Q10/Arrhenius math family". What actually
exists:

- The **Kedro Monte-Carlo engine** uses Newton's law of cooling plus a
  *piecewise-linear* loss ramp from −18 °C to −8 °C. No Q10, no Arrhenius.
- The **live dashboard** has a genuine Q10 rate multiplier (`THERMAL_Q10 = 2.0`,
  `live_backend.py` line 150) over a 24-hour thermal budget.

So Q10 is real but lives in one component, and Arrhenius and MKT were never there.
Saying you are "keeping" them overstates the starting point. The good news: adding
proper Arrhenius/MKT is a genuine upgrade you can legitimately claim as new work,
and it is done — `src/coldchain_med/potency.py`.

### (f) Your sensor is not adequate for a 2–8 °C pharmaceutical application

**Fix this before you submit. It is cheap and it is the most likely thing to be
spotted by this specific panel.**

> **Updated after the full codebase pass — it is worse than this.** The part in
> `connection.jpeg` is a **blue DHT11**, not a DHT22: range **0–50 °C**, accuracy
> **±2 °C**. It physically cannot read below zero, so it cannot detect a freeze at
> all. And the provenance tag in `README.md` §12b is `wokwi_hardware` — a browser
> simulator. See `Codebase_Audit.md`, Correction 2, and confirm what is actually
> on your desk before writing anything about hardware.

> **CORRECTION, and it runs the other way.** An earlier version of this dossier
> — and the codebase with it — stated that a DHT22 operates from 0 to +50 °C and
> is therefore blind to freezing. **That is the DHT11's range.** The
> [AM2302/DHT22 datasheet](https://cdn.sparkfun.com/assets/f/7/d/9/c/DHT22.pdf)
> specifies **−40 to +80 °C, ±0.5 °C, 0.1 °C resolution**. A DHT22 *can*
> represent a sub-zero reading and *can* evidence a freeze excursion. The two
> parts look similar and are sold interchangeably, which is how the error
> survived; it mattered because it wrongly downgraded every DHT22-fed appliance
> to `review` and because the firmware printed a warning teaching the operator
> to distrust exactly the readings the product exists to catch. Fixed, with a
> regression test pinning the datasheet numbers.

The remaining case for upgrading is narrower but still real. The DHT22 is a
polymer humidity sensor with a temperature side-channel, not a metrology part.
Its ±0.5 °C sits **exactly on** the WHO PQS E006 bar with nothing in hand for
ageing, it has no traceable calibration path, and the entire vaccine storage
window is only **six degrees wide**. That is the honest argument: not "it cannot
see freezing", which is false, but "it clears the bar with zero margin and
cannot be calibrated against a reference".

Look at who is convening this Challenge: UCT MedTech, the **Western Cape Medical
Devices Cluster**, **SAMED**, **MDMSA**, SALDA. There are working device engineers
on that panel. They will know what a DHT22 is.

Swap it. A **TI TMP117** is ±0.1 °C over the relevant range, is I²C, costs a few
hundred rand, and is a drop-in for your ESP32. A **Sensirion SHT4x** (±0.2 °C) is
the alternative if you want humidity back. Either one moves you from "hobby sensor"
to "defensible instrument" for the price of an afternoon. Then state your
calibration method — a two-point check against a reference in an ice bath and a
controlled 8 °C bath, documented — and you have Section 4.2's "evidence of testing
and validation" in a form a device engineer respects.

### (g) Gavi is not a customer or funder for South Africa

Your prompt lists "NGOs (GAVI/UNICEF cold chain programs)" as target customers.
**South Africa is a Gavi donor, not a Gavi-eligible recipient** — Gavi eligibility
is set by a GNI-per-capita threshold that South Africa is far above, and Gavi's own
site carries South Africa under donor profiles. Listing Gavi as a funder for a
South African deployment signals you have not checked.

UNICEF South Africa does support vaccine cold chain domestically and is a fair
name to use. Gavi becomes relevant only for **regional expansion into Gavi-eligible
neighbours** — frame it that way, in the roadmap, not the customer list.

---

# PART 1 — TRL justification

## The honest answer: TRL 4. Category A.

Not 5, not 6, not 7. Here is the reasoning against the Guidelines' own definitions
(Section 2.1), which are written in clinical-device language and are stricter than
generic engineering TRL ladders:

| TRL | Guideline definition | Do you meet it? |
|---|---|---|
| **4** | "Proof of concept and safety... demonstrated in a defined laboratory or animal model" | **Yes.** End-to-end system runs; bench hardware node; risk engine validated against a defined test suite in a controlled configuration. |
| 5 | "**Review by the regulatory body** to determine that the clinical investigation may begin" | **No.** You have had no contact with SAHPRA. This is a gate you cannot pass by 25 September and should not claim. |
| 6 | "Data from the **initial clinical investigation**" | **No.** No clinical investigation exists. |
| 7 | "Substantial equivalence to a predicate... and safe use in an **operational environment**" | **No.** Not deployed in any clinic. |

TRL 5 turns on a *regulator having acted*, not on how good your prototype is. There
is no argument that gets you there in eleven days. Claiming it invites the
Section 2.1 instruction — "Applicants must ensure that their selected TRL
accurately reflects the maturity of their product... and is supported by
appropriate evidence" — to be used against you.

**TRL 4 is not a weak claim.** Section 11.3 says Category A needs "a prototype,
proof-of-concept, or validated technology" and only excludes "pure idea-stage
concepts". You are comfortably inside. Claiming 4 and over-evidencing it reads as
disciplined; claiming 6 and under-evidencing it reads as either careless or
dishonest, and Section 8 exists to catch that.

## Evidence you can put behind the TRL 4 claim

**Already true, documented, and checkable:**

1. **Working end-to-end system**, Dockerised — ESP32/DHT22 edge node → MQTT →
   FastAPI ingestion → Kedro pipeline → Streamlit operations dashboard, with
   Traccar GPS. Not slideware; it runs.
2. **Real road network at province scale** — 63,346 nodes and 68,974 edges built
   from an OpenStreetMap extract, not a synthetic abstraction.
3. **A documented validation suite with published failures** —
   `files/validation_report.md`, 3 PASS / 1 WARN / 2 FAIL across six checks, with
   the failures analysed rather than hidden. *Submit this document.* An applicant
   who shows a failing test and its root-cause analysis is more credible than one
   who shows only green ticks, and Section 11.5 explicitly accepts "technical
   assessments" as evidence.
4. **Data provenance discipline** — the pipeline distinguishes genuine from
   simulated data and audits it (`data_audit` pipeline, `data_quality_report.json`).
   This is the single most transferable thing you built, and it is what a health
   panel means by governance.
5. **Reproducibility** — seeded runs, parameterised configuration, zero operational
   constants hard-coded in node code.

**Add before 25 September (all achievable, see Part 6):**

6. **Sensor calibration record** — two-point calibration of the new TMP117 against
   a reference, ice bath and 8 °C bath, with the residuals tabulated.
7. **A real holdover measurement** — unplug one fridge with a logger inside, record
   the warming curve, fit `k` from it, and show the fitted curve against the
   observed one. This is your single most persuasive piece of evidence and it costs
   one afternoon and one fridge you are allowed to unplug.
8. **Bench freeze-detection test** — demonstrate the system flags a freeze
   excursion that a VVM would not.

## Language to use, verbatim

> This submission is Category A at **TRL 4**. Proof of concept has been
> demonstrated in a defined laboratory configuration: a working instrumented
> hardware node, an end-to-end data pipeline, and a risk engine validated against a
> documented test suite whose results — including two failed checks and their
> root-cause analysis — are submitted as evidence. No clinical investigation has
> been conducted, no regulatory review has been sought, and the system has not been
> deployed in an operational healthcare environment. Simulation results are
> identified as such throughout.

That last sentence will do you more good than any claim you could make in its place.

---

# PART 2 — Product / Technology Description (Guidelines §4.2)

*Written to §4.2's six required elements, in order.*

## 2.1 What it is

**ColdProof SA** is a predictive cold-chain integrity system for temperature-
sensitive medicines. It combines a low-cost instrumented sensor node, a
physics-based risk engine, and a tamper-evident custody record to answer a
question no existing tool answers: **not "has this fridge gone out of range?" but
"how long does this particular fridge have before it does, and what should the
person standing in front of it do about it?"**

It covers both legs of the chain with one engine:

- **In-facility storage** — vaccine refrigerators at clinics, district pharmacies
  and provincial depots.
- **Transport** — depot-to-clinic distribution runs.

## 2.2 How it functions

Four stages.

**1. Sense.** A battery-powered node (ESP32 + precision digital temperature sensor)
is placed with the load, not on the appliance wall. It reads continuously and
publishes over MQTT, buffering locally when the network drops. Because it carries
its own power, it keeps recording through exactly the events it exists to measure.

**2. Model potency, not temperature.** Readings are folded into a pharmaceutical
degradation model rather than compared to a threshold:

- **Mean Kinetic Temperature** (ICH Q1A(R2) / USP <1079>) — the single isothermal
  temperature that would do the same cumulative damage as the observed varying
  profile. MKT is higher than the arithmetic mean whenever there are excursions,
  which is the point: a fridge averaging 5 °C that spikes to 23 °C each afternoon
  is not a 5 °C fridge, and MKT is the number that says so. In our own trace test,
  two profiles with the same arithmetic mean separate at **5.00 °C vs 7.89 °C MKT**.
- **An Arrhenius heat-dose budget anchored to the product's WHO VVM category** —
  expressed as a percentage of the VVM30/14/7/2 endpoint, so the figure a nurse
  sees is the same quantity the colour dot on the vial is trying to convey, but
  computed continuously and *before* the dot changes.
- **Two-sided failure.** Heat accrues gradually; **freezing is instantaneous and
  irreversible** for aluminium-adjuvanted products (hexavalent, HepB, PCV, HPV).
  The model treats these as different physics, because they are.

**3. Predict, from a twin that keeps learning.** Each appliance carries a
persistent digital twin: a model of *that* refrigerator, not of refrigerators.
It holds the appliance's own thermal decay constant `k` **with its uncertainty**,
and recalibrates itself from ordinary operation — no holdover test, no scheduled
downtime. Every power cut, every long door-open and every defrost cycle already
in the telemetry is a free measurement of that appliance's decay constant, and
each one is folded in as a scalar Kalman update on `log k`, treating the true
constant as a slowly-drifting random walk.

Two consequences matter operationally. **Uncertainty is first-class**: a newly
installed appliance returns a visibly wide margin and the system says so, while
one with a dozen real episodes behind it returns a margin worth acting on. And
**drift separates from noise**: the process-noise term states how fast a
refrigerator's thermal behaviour can plausibly change on its own, so a rise
larger than that is a physical change — a perishing door seal, lost thermal mass,
a failing compressor — reported with a significance, months before it costs a
batch.

The calibrated twin then integrates forward through an expected interruption
window under Monte-Carlo uncertainty in ambient temperature, outage duration,
starting temperature and door openings. It returns a breach probability, a
distribution of time-to-breach, and — the operationally useful output —
**minutes of safe margin remaining**, per appliance, computed against the fast
end of the parameter's own confidence interval. That asymmetry is deliberate:
being told you have less time than you do costs a precautionary cooler box;
being told you have more costs a batch of vaccine.

For phase-change appliances (ice-lined refrigerators, packed cooler boxes) the
model carries an explicit latent-heat reserve term, because a single exponential
underestimates PQS holdover by an order of magnitude. This distinction is in the
code, not the prose.

**4. Prove.** Every dispatch, leg, receipt, excursion and disposition is appended to
a per-consignment **hash-chained custody record**. Each entry embeds the digest of
its predecessor, so altering any historical entry invalidates every entry after it.
The chain head is signed with HMAC-SHA256 under a key held by the provincial depot,
not the clinic. On sync, a disposition message — usable / review / discard, with
the MKT, the budget consumed, the reason code and the evidence hash — is projected
into the provincial stock system.

## 2.3 Technologies used

| Layer | Technology | Status |
|---|---|---|
| Edge | ESP32 microcontroller; TI TMP117 (±0.1 °C) or Sensirion SHT4x (±0.2 °C) digital sensor; battery powered | Firmware complete (NTP-stamped readings, local buffering, last-will, declared sensor model); **running on DHT22, sensor upgrade is the open hardware item** |
| Sensor governance | Probe capability registry; a sensor that cannot read below 0 °C is barred in code from supporting a "no freeze excursion" claim | **New for this submission**; 14 unit tests |
| Transport | MQTT with store-and-forward buffering | Working |
| Telematics | Traccar — OsmAnd-protocol ingest from the Traccar Client app, or polling an existing Traccar server; positions reconciled against the planned route | **Rebuilt for this submission**; 14 unit tests |
| Ingestion | FastAPI service | Working |
| Data pipeline | Kedro — versioned, parameterised, with a data-quality audit stage | Working |
| Risk engine | Arrhenius/MKT potency model; Newton-cooling + latent-heat thermal model; Monte-Carlo simulation | **New for this submission**; unit-tested |
| Digital twin | Per-appliance persistent parameter model; automatic warming-episode detection; scalar Kalman update on log k with random-walk process noise; drift detection and residual scoring | **New for this submission**; 39 unit tests; calibration loop verified end to end on simulated telemetry |
| Routing | OpenStreetMap road graph (osmnx/NetworkX), spoilage-weighted shortest path | Working at province scale; national rebuild scoped |
| Record | SHA-256 hash chain, HMAC-SHA256 seal, salted pseudonymisation of handler IDs | **New for this submission**; tamper test passing |
| Interface | Streamlit operations dashboard (7 tabs) with an OpenStreetMap route map: the chosen road coloured by predicted cargo temperature, live vehicle position, deviation from plan | Working |
| Deployment | Docker / docker-compose | Working |

## 2.4 Evidence of testing and validation

State this section plainly and completely. It is where Category A applications are
won or lost.

**What is measured and real:**
- End-to-end system operation with live sensor ingestion, demonstrable.
- Road graph built from real OSM data: 63,346 nodes / 68,974 edges.
- Documented validation suite, 6 checks, 3 PASS / 1 WARN / 2 FAIL, with root-cause
  analysis of both failures and three fixes applied and re-tested.
- Parameter-estimation accuracy: on a synthetic warming trace with 0.15 °C RMS
  sensor noise, the decay-constant fit recovers a true `k` of 1.350 /h as
  **1.322 /h (R² = 0.9924)** from 36 samples at 5-minute intervals.
- Calibration loop, verified end to end in separate processes: a probe reading
  posted to the API is written to the telemetry store, detected as a warming
  episode by the next calibration run, and folded into that appliance's twin —
  moving the estimate toward the true `k` with the true value inside the reported
  95% interval. Calibration **accumulates** across runs (6 → 12 observations over
  two runs) rather than restarting from configuration.
- Twin robustness, 39 unit tests, including three guards written after the loop
  was tested against its own live path: a replayed sensor buffer (40 readings
  delivered in milliseconds) is refused rather than fitted, a physically
  impossible decay constant is refused, and quiet running before an outage is
  trimmed so a textbook curve is not rejected for a flat prefix.
- Custody chain: tamper test confirms a single silently edited historical field
  invalidates the chain and is localised to the exact entry.

**What is simulated, and labelled as such:**
- Weather, road-condition and cold-sensor data streams are synthetically generated
  (deterministically, seeded) where live feeds are absent.
- Interruption-window risk figures are Monte-Carlo outputs, not field observations.
- Thermal decay constants used in demonstrations are indicative, not measured from
  a clinic asset. **Every digital twin in the repository reports
  `calibration_status: synthetic_only` and `is_field_calibrated: false`**, because
  no reading has ever come from a physical appliance. That distinction is enforced
  in code, not by convention: a source that is not on the field-source list can
  never promote a twin, a stream mixing simulated and hardware readings is split
  so one simulated segment cannot promote it, and an unlabelled reading is
  `unknown` rather than assumed real.

**The instrument limit, stated plainly:**
- The probe currently fitted is a DHT22, rated **−40 to +80 °C at ±0.5 °C**. It
  *can* measure below zero and therefore *can* evidence the freeze excursion
  that is this system's central differentiator. (An earlier revision recorded it
  as a 0–50 °C part — that is the DHT11's range, and the error is corrected
  above.) What it cannot do is clear the WHO PQS ±0.5 °C bar with any margin, or
  be calibrated against a traceable reference. The capability registry models
  this explicitly: a probe that genuinely cannot read below zero — a DHT11, or
  any unrecognised part — is barred from supporting a "no freeze excursion"
  claim, and a clean run on a freeze-sensitive product is returned as `review` /
  `freeze_detection_unavailable` rather than `usable`. Fitting a TMP117
  (−55…150 °C, ±0.1 °C) buys accuracy margin and traceability, not a capability
  the current part lacks.

**What does not exist:**
- No clinical investigation. No deployment in a healthcare facility. No regulatory
  review. No patient data of any kind has been processed.
- No probe in this installation has been verified against a reference
  thermometer. Datasheet accuracy is a promise, not a measurement, and the
  sensor registry records `calibration_verified_here: false` for every part.

## 2.5 Intended users and healthcare context

| User | What they get |
|---|---|
| **Clinic professional nurse / pharmacy assistant** | "This fridge has 41 minutes. Move the hexavalent to the cooler box now." One instruction, not a graph. |
| **Sub-district / district pharmacist** | A ranked triage list across all assets in their area during an interruption, so one generator and one cooler box go where they matter. |
| **Provincial EPI / cold-chain manager** | Per-asset degradation trends — a rising `k` is a failing door seal months before it is a spoiled batch — and defensible discard decisions. |
| **Depot dispatch** | Departure-window scoring and an accumulated-exposure budget that travels with each consignment. |

Context: South African public-sector primary healthcare, including rural facilities
with intermittent connectivity and unreliable grid supply. The system is designed
offline-first: the node buffers, the risk engine runs on-device or on a local
machine without a cloud round trip, and the custody chain is built locally and
verified on sync.

## 2.6 Problem and value proposition

**The problem.** A vaccine that crosses its temperature limits loses potency
irreversibly. It looks, pours and injects identically. A child receives it, is
recorded as immunised, and is not. The dose is gone, the visit is wasted, and the
coverage statistic is now wrong in the one direction that matters — it overstates
protection.

The existing toolset is structurally reactive:

- **Vaccine vial monitors** confirm accumulated heat damage after it has occurred,
  and — critically — **do not detect freezing at all**, which is the more common
  failure. Freeze indicators, where present, are separate, binary, and equally
  retrospective.
- **IoT temperature loggers** raise an alarm once the threshold has already been
  crossed. The alarm arrives after the event it was supposed to prevent.
- **Manual twice-daily paper temperature charts** miss everything in between and
  are not independently verifiable.

None of them tells anyone *how long they have*.

**The value proposition.** ColdProof SA converts cold-chain management from
after-the-fact detection into a decision with a clock on it. Three specific gains:

1. **Lead time.** A per-asset time-to-breach estimate, available before the
   excursion, creates a window in which stock can actually be moved.
2. **Blind-spot coverage.** Continuous two-sided monitoring catches freeze damage
   that the installed base of VVMs cannot see, in a chain where **21.9% of storage
   devices and 35.3% of transport shipments in developing countries have been shown
   to expose vaccines to freezing**.
3. **Defensible disposition.** A signed, tamper-evident record turns "discard" from
   an unverifiable judgement call into an auditable decision with evidence attached
   — which protects both the stock that should be discarded and the stock that
   should not.

**Improvement over existing approaches**, per §4.2's closing requirement:

- *Accessibility:* runs on hardware costing a few hundred rand per appliance, in
  facilities with no reliable connectivity.
- *Affordability:* preventing one spoiled hexavalent batch pays for the hardware on
  several fridges.
- *Clinical effectiveness:* prevents administration of sub-potent vaccine — the
  outcome that produces apparently-immunised, actually-susceptible children.
- *Operational efficiency:* directs scarce intervention capacity by triage rather
  than by whoever phones first.
- *Health-system impact:* produces per-asset equipment-degradation intelligence
  that no current system generates, enabling replacement planning instead of
  replacement-after-failure.

---

# PART 3 — Innovation and Differentiation (Guidelines §4.3)

*Leading with the two claims that survive scrutiny. Note the deliberate demotion of
route optimisation — see Part 0.1(c).*

## 3.1 Predictive, not reactive: a clock instead of an alarm

Every deployed cold-chain monitoring tool in South African primary healthcare
reports **state**: the temperature now, or the damage already done. ColdProof SA
reports **trajectory**: how long this specific appliance, in this specific room, at
today's ambient, with today's load, can survive a loss of cooling before the stock
inside it is compromised.

The mechanism is a **per-appliance digital twin**. The thermal decay constant `k`
is not assumed from a datasheet — it is fitted from the appliance's own recorded
warming curves, so it reflects the actual door seal, the actual thermal mass, the
actual installation. Our fit recovers a known `k` to within 2% at realistic sensor
noise (R² = 0.9924).

The twin is what makes that durable rather than a one-off measurement. It
persists between runs, carries its own uncertainty, and recalibrates from ordinary
operation rather than from a scheduled holdover test — the natural experiments are
already in the telemetry, and nobody was collecting them. A newly installed
appliance therefore returns a visibly wide margin, and one with a dozen real
episodes behind it returns a tight one; the operator can see which they have been
given, which is the difference between a number that can be acted on and a number
that is merely believed.

The operational consequence, from our own simulation of three appliances in one
room during one 90-minute interruption at 27 °C ambient:

| Appliance | Fitted k (/h) | Latent reserve | Safe margin | Recommended action |
|---|---|---|---|---|
| Ice-lined refrigerator, full | 0.35 | 20 h @ 43 °C | > 24 h | Monitor |
| Domestic fridge, well packed | 0.55 | 1.5 h | 171 min | Monitor |
| Domestic fridge, perished seal | 1.35 | none | **6 min** | **Evacuate stock now** |

Same room, same outage, same reading on every thermometer at the moment the power
drops — and three different correct actions. A threshold alarm cannot produce that
table, because the answer is a property of the **asset**, not of the reading.

This is also a preventive-maintenance product hiding inside a monitoring product: a
`k` that rises month over month is a door seal failing, visible long before it
causes a loss. The twin tests that explicitly — early calibrations against recent
ones, in log space, against the spread of the measurements themselves — and
reports `degrading`, `stable` or `improving` with a significance, so a maintenance
call is triggered by evidence rather than by a technician's impression.

## 3.2 Dual coverage: one engine for transit and for storage

The risk engine integrates a thermal state equation under Monte-Carlo uncertainty.
That equation is indifferent to whether the load is moving. Substituting a
power-interruption window for a route turns a transport risk model into a storage
risk model with no change to the mathematics — which is why one codebase, one
validation suite and one maintenance burden cover both legs.

This matters because **the two legs are currently served by different, unconnected
products**, and the join between them is where accountability disappears. A
consignment's accumulated heat budget travels with it in our model: two hours at
20 °C on the road is added to what the vial already spent in the depot last month
and to what it will spend in the clinic fridge next week. No competing tool carries
exposure across custody boundaries, because no competing tool spans both.

Scope note, stated deliberately: our own validation shows spoilage-weighted route
selection beats time-optimal routing by only 0.4% on long-haul South African pairs.
We report that result rather than suppress it, and we have accordingly scoped the
transport contribution to **departure-window selection and cumulative exposure
accounting**, not road choice. On a national network of this quality, the
spoilage-optimal road and the fastest road are usually the same road.

## 3.3 Two-sided potency modelling — covering the blind spot in the installed base

The WHO vaccine vial monitor is the global standard for heat exposure and is
genuinely good at what it does. It is also, by construction, **blind to freezing** —
and freezing is the more common and more destructive failure. Matthias et al.
(2007) found 35.3% of transport shipments and 21.9% of storage devices in
developing countries exposed vaccines to freezing, and in studies covering entire
distribution chains, 75–100% of shipments were exposed at least once. A single
freeze destroys an aluminium-adjuvanted vaccine irreversibly, and nothing on the
vial shows it.

ColdProof SA models both directions with the physics each one actually follows:
heat as a cumulative Arrhenius integral against a VVM-anchored budget, freezing as
an irreversible event with a dwell threshold to reject sensor noise. Our test case:
one hour at −2 °C **destroys** a hexavalent dose and **leaves a measles dose
untouched** — a distinction no VVM, and no single-threshold logger, can make.

## 3.4 Proof that survives a dispute

A hash-chained, HMAC-sealed custody record makes the temperature history of a
consignment independently verifiable. Signing keys sit with the provincial depot,
not the reporting facility, so the record is attributable as well as tamper-evident.
It is built offline and verified on sync, which suits the connectivity actually
available at rural facilities.

## 3.5 Designed for the constraint, not adapted to it

Offline-first, battery-independent, low-bandwidth, and cheap enough to instrument
every appliance rather than a sampled few. §3.2 of the Guidelines explicitly
encourages technologies "designed for resource-constrained environments, including
offline or edge-based AI capabilities". The risk computation is a closed-form
evaluation plus a bounded Monte-Carlo run — it executes on a local machine in
milliseconds with no cloud dependency and no inference service.

## 3.6 Intellectual property

No patents filed or pending. The differentiation is in the modelling approach, the
per-asset calibration method and the integrated architecture. State this plainly —
§4.3 lists IP as one of several possible innovation bases, not a requirement, and
claiming protection you do not hold is an unforced error.

---

# PART 4 — Market and Impact (Guidelines §4.4)

> **Verification status is marked on every figure.** ✅ = verified against a named
> primary or reputable source this week. ⚠️ = plausible but unconfirmed, verify
> before submission. ❌ = could not verify, do not use.

## 4.1 The problem, in South African numbers

✅ **Immunisation coverage is below target and falling short across most of the
country.** South African EPI figures for 2024: hexavalent 1st dose **75.8%**,
BCG **74.0%**, measles 1st dose **75.5%**, PCV 3rd dose **81.7%**, measles 2nd dose
**82.1%**. Only **18 districts** and **4 provinces** reached the 80% target.
*(National Department of Health, EPI presentation, African Vaccination Week
webinar, 29 April 2025 — NDoH Knowledge Hub.)*

✅ **270,991 children were zero-dose in 2024 — 24.0% of the target population** —
with 1,007,974 unvaccinated children identified across 2019–2024. *(Same source.)*

✅ **Vaccine-preventable disease outbreaks have been running since late 2022**,
including measles, rubella and diphtheria, with polio importation risk from
neighbouring countries. *(Same source.)*

✅ **Freezing is pervasive across the cold chain.** 35.3% of vaccine transport
shipments and 21.9% of storage devices in developing countries have been shown to
expose vaccines to freezing; in six studies covering entire distribution chains,
75–100% of shipments were exposed to freezing at least once. *(Matthias DM,
Robertson J, Garrison MM, Newland S, Nelson C. "Freezing temperatures in the
vaccine cold chain: A systematic literature review." Vaccine. 2007;25(22):3980–3986.)*

✅ **Grid interruption has changed shape, not disappeared.** Eskom recorded 300
consecutive days without load shedding at midnight on 12 March 2026 (EAF 65.85% for
the financial year to date; unplanned outages down 53%), but **continues to
implement load reduction in high-risk areas** because of illegal connections and
meter tampering. *(Eskom / South African Government media statement, 13 March 2026.)*

⚠️ **651,828 customers were removed from load reduction schedules by late June
2026**, with load reduction typically applied 05:00–09:00 and 17:00–22:00 on
weekdays. *(Secondary source; verify against Eskom directly before citing.)*

❌ **"12% of public health facilities had at least one cold chain break in the
preceding 12 months (2019 NDoH cold chain audit)."** Could not be verified, and
is now **deleted**. Worth recording that it never appeared in the codebase at
all — only here, as a criticism of a claim in the earlier application text. See
Part 0.1(b) for the three verifiable citations that replace it, of which the
KwaZulu-Natal wastage study is both the strongest and the most on-point.

⚠️ **Number of public health facilities in South Africa (~3,500 PHC clinics plus
~400 public hospitals).** Widely quoted but I did not confirm it against a primary
source. Verify against the latest **District Health Barometer** (Health Systems
Trust) or the NDoH master facility list before using it in any sizing calculation.

## 4.2 Target market and end users

This is a **B2G and development-partner** play, not a commercial insurance product.
Delete every trace of the fish-market framing — the shipper/exporter/insurer
segmentation and the USD 2.3bn cold-chain-logistics TAM belong to a different
business and a health panel will notice the seam.

**Primary buyers**
1. **Provincial Departments of Health** — nine of them, each running an EPI
   programme and a cold-chain budget. This is the real unit of sale: a province, not
   a clinic.
2. **The National Department of Health EPI unit** — standards, specification and
   the route to multi-province adoption.
3. **District and sub-district pharmaceutical services** — the operational owners
   of depot and clinic cold-chain assets.

**Partners and funders**
- **UNICEF South Africa** — active in domestic vaccine cold-chain capacity.
- **Health Systems Trust / SAMRC / university public-health departments** — the
  credible route to an evaluation study, which is what converts TRL 4 into TRL 6.
- **Provincial blood services (SANBS)** — adjacent, same physics, separate sale.
- **Gavi — only for regional expansion into Gavi-eligible neighbouring countries.**
  Not for South Africa. See Part 0.2(g).

**Sizing: build it bottom-up, not top-down.** A health-sector panel will trust
`(number of appliances) × (hardware + annual subscription)` far more than a
market-research TAM. Structure it as: cost per instrumented appliance, appliances
per facility, facilities per district, one pilot district → one province → national.
Fill in your own unit costs, and use a verified facility count (see ⚠️ above).

## 4.3 Anticipated impact, against §4.4's six categories

**Health outcomes.** The direct mechanism is preventing administration of
sub-potent vaccine. This is not a wastage argument — it is a *false-coverage*
argument, and it is much stronger: a child given a freeze-damaged hexavalent dose
is recorded as immunised and is not protected. Against 2024 coverage of 75.5%
(measles 1st dose) and 270,991 zero-dose children, the margin for silently
ineffective doses is nil. Every compromised dose administered widens the gap
between recorded and actual coverage — and district-level herd immunity depends on
actual.

**Healthcare access.** Rural and peri-urban facilities carry the worst combination
of ambient heat, older appliances, unreliable supply and longest distance from
replacement stock. A system that is cheap and works offline reaches exactly those
facilities; the current alternative — periodic manual audit — reaches them least
often.

**Cost efficiency.** Three streams: stock not discarded, stock correctly discarded
instead of silently administered, and equipment replaced on evidence of degradation
rather than after failure. The third is the largest and is not currently measurable
by anyone.

**System-level benefits.** Per-asset thermal-degradation data across a province is
a cold-chain equipment asset register with condition monitoring attached —
infrastructure planning intelligence that does not presently exist.

**Economic benefits.** Locally designed, locally assembled hardware; skills in
embedded systems, data engineering and health informatics; import substitution
against foreign monitoring equipment.

**Social impact in resource-limited settings.** The facilities that benefit most are
the ones with the least. Offline-first and battery-independent are not features
here, they are the entry conditions.

## 4.4 Regulatory and policy positioning

**POPIA.** The system monitors assets and products, not people. Handler identifiers
are stored as salted one-way hashes, not names. No patient data is processed at
all. Say this explicitly — a small, defensible data footprint is an asset in front
of a health panel, and §3.3 makes POPIA compliance an explicit Track 3 criterion.

**Health Technology Assessment.** §4.2 opens by framing the Challenge around HTA's
dimensions — clinical, economic, ethical, legal, social, cultural, organisational and
environmental. Address them by name. South Africa's **draft HTA Methods Guide**
(NDoH, v1.2, June 2021) and the institutionalisation of HTA under National Health
Insurance are the relevant policy frame; cite them.

**SAHPRA — handle with care, this is a genuine judgement call.**

Do not simply assert "future SAHPRA registration as a roadmap item". The prior
question is whether this is a medical device at all. The system monitors the storage
conditions of medicines; it does not diagnose, treat, or make a claim about a
patient. A reasonable reading is that it is **pharmaceutical quality-management and
logistics software, not a medical device** — which would put it outside SAHPRA
device registration entirely and inside Good Distribution Practice and NDoH
cold-chain policy instead.

⚠️ Countervailing consideration: SAHPRA operates a Class A–D risk classification,
an establishment licence regime, and a phased ISO 13485 requirement, and
third-party regulatory summaries report a September 2025 SAHPRA communication that
**AI/ML-enabled devices require authorisation before marketing**. I could not verify
that communication against SAHPRA's own site.

**Recommended wording** — commits to nothing you cannot support and shows you have
thought about it, which is what a judge is actually testing:

> The regulatory classification of this system has not yet been determined. Its
> function is monitoring the storage conditions of medicinal products rather than
> diagnosis or treatment, which may place it outside the SAHPRA medical-device
> framework and within Good Distribution Practice and NDoH cold-chain policy.
> We will seek a formal classification determination from SAHPRA before any
> deployment beyond a controlled evaluation, and will not make regulatory claims
> in advance of it.

Then **actually email SAHPRA before you submit.** Even an unanswered enquiry with a
date is evidence of a regulatory pathway, and it is free.

---

# PART 5 — Integration mapping and track selection

## 5.1 The three required components (Guidelines §2, §10 item 7)

Section 2 requires system-level integration across hardware, AI-enabled
functionality, and secure workflow. Section 3 allows Category A to demonstrate this
"through prototypes, system architecture, development plans, or partnership
arrangements". Present it as a table like this one — it maps directly onto the
checklist a screener works through.

| Component | What exists | Status | Evidence |
|---|---|---|---|
| **1. Hardware / device capability** (Track 1) | Battery-powered ESP32 node with precision digital temperature sensor, placed with the load; MQTT telemetry with store-and-forward buffering; grid-independent so it records through the events it measures | Working bench prototype; **sensor upgrade DHT22 → TMP117 in progress**; calibration record pending | Photographs of the node; calibration residuals; live ingestion demonstration |
| **2. AI-enabled functionality and decision support** (Track 2 — **primary**) | Arrhenius/MKT potency model; per-asset thermal parameter estimation by least-squares fit; Monte-Carlo interruption risk; time-to-breach prediction; multi-asset triage ranking; runs offline at the edge | Implemented and unit-tested; validated on synthetic traces; not yet calibrated on clinic assets | Parameter recovery: true k 1.350 → fitted 1.322, R² 0.9924; triage output; validation suite |
| **3. Secure workflow integration** (Track 3) | SHA-256 hash-chained custody record; HMAC-SHA256 seal under depot-held keys; salted pseudonymisation of handler IDs; offline chain construction with verification on sync; disposition message projected into provincial stock systems | Implemented with passing tamper test; **stock-system field mapping not yet done** — needs the province's actual schema | Tamper test output; certificate structure; POPIA data-minimisation design |

**The integration claim itself** — say this, because it is the part that is genuinely
hard and the part the Challenge is actually asking for:

> The three components are not three products sold together. The sensor exists to
> feed the model; the model's per-asset parameter is estimated from the sensor's own
> history, so the device gets more accurate the longer it is installed; and the
> model's output is what the secure record attests to — the certificate carries the
> potency verdict and its reason code, not merely a temperature log. Removing any
> one component degrades the other two: without the device there is no calibration
> data, without the model the record certifies nothing a nurse can act on, and
> without the record the model's disposition decisions are unauditable.

## 5.2 Why Track 2 is the primary track

**Recommended one-paragraph justification, for the application form:**

> The core value proposition of ColdProof SA is a decision, not a measurement. The
> hardware is deliberately commodity and the secure record is deliberately
> conventional; what is novel is the layer between them — a physics-based risk model
> that estimates each refrigerator's own thermal parameters from its own recorded
> behaviour and converts a continuous temperature stream into a prospective clinical
> decision: how many minutes of viable storage remain, which assets to intervene on
> first, and whether a given consignment is still potent. That is risk scoring and
> triage applied to pharmaceutical stock rather than to patients, which places it
> squarely within Track 2's remit of "clinical decision support, triage, risk
> scoring, pattern recognition, or similar healthcare functions". It also meets
> Track 2's stated preference for resource-constrained deployment: the entire
> inference path is closed-form evaluation plus a bounded Monte-Carlo run, executing
> at the edge in milliseconds with no connectivity and no cloud inference service.
> The device (Track 1) and the secure referral-grade record (Track 3) are integral
> to the system and are described in the integration mapping, but each exists to
> serve the decision layer rather than to stand alone.

> **Superseded by the codebase audit — this warning was over-cautious.**
> `live_backend.py` already runs **Qwen2.5-1.5B-Instruct locally, in-process, on
> CPU, loaded lazily with a deterministic fallback**. That is a real offline edge
> LLM and it answers the question below directly. Lead with it — but state the
> boundary: *the deterministic engine makes every decision; the model only explains
> a decision already made, and the system works fully without it.* Full reasoning
> in `Codebase_Audit.md`, Correction 1. The three responses below remain useful as
> backup if a judge presses further.

**The weakness in this case, and how to handle it.** A judge may reasonably ask
where the *AI* is — Monte Carlo and Newton's law of cooling are simulation and
physics, not machine learning. Three responses, in order of strength:

1. **Track 2's own wording does not say "machine learning."** It says "clinical
   decision support, triage, risk scoring, pattern recognition, or similar". Risk
   scoring and triage are named explicitly, and that is precisely what the system
   does. Use their language, not the word "AI".
2. **There is genuine learning from data.** Per-asset decay-constant estimation is
   parameter fitting from observation — the model's behaviour for a given fridge is
   learned from that fridge's history, not configured. Detecting drift in the fitted
   parameter over time is a real pattern-recognition task.
3. **If you have time, add one small, honest supervised component** — anomaly
   detection on the compressor duty-cycle trace to flag impending equipment failure.
   Scoped, justifiable, and it closes the question. See Part 6, item 9. Do not
   bolt on a neural network for appearances; a panel that includes device engineers
   will see through it and it will cost you more than the label gains.

**Why not the other tracks.** Track 1 would put your weakest component — commodity
hardware — in the spotlight. Track 3 would lead with a capability that was written
this month. Track 2 leads with the part that is genuinely yours.

**Note Section 11.4: one primary track only.** Do not hedge in the form.

---

# PART 6 — Engineering punch list

Eleven days, one builder. Ordered by **marginal credibility per hour**. Items 1–6
are the submission; items 7–11 are upside; items 12–13 are explicitly deferred and
should be named as roadmap items rather than attempted.

> New modules are already written and tested in `MedTech-Innovation/src/coldchain_med/`.
> `demo_pivot.py` exercises all of them end to end and its output is submittable
> evidence. Items 1, 2 and 4 below are therefore substantially done.

### MUST — do these or do not submit

**1. ✅ Swap the spoilage model for the pharmaceutical potency model.** *(module written)*
`src/coldchain_med/potency.py`. MKT (ICH Q1A/USP <1079>), Arrhenius heat dose
normalised to WHO VVM category, two-sided failure with irreversible freeze events,
per-product profiles for the EPI schedule. Remaining work: wire it into the Kedro
`monte_carlo` pipeline in place of `_spoilage_loss_fraction`, and replace
`breach_threshold_c: -18.0` in `conf/base/parameters.yml` with the 2–8 °C window.
**~3 hours.**

**2. ✅ Build the stationary-storage risk engine.** *(module written)*
`src/coldchain_med/storage_risk.py`. Per-asset thermal profile with fitted decay
constant, explicit latent-heat reserve for ice-lined appliances, Monte-Carlo over
interruption windows, time-to-breach, multi-asset triage. Remaining work: a Kedro
`storage_risk` pipeline and a catalogue entry. **~4 hours.**

**3. ⬜ Replace the DHT22.** Order a TMP117 (or SHT4x) today — delivery is the
critical path, not the code. I²C, drop-in for the ESP32, a few hundred rand.
Then do a **two-point calibration**: ice bath (0 °C) and a controlled 8 °C bath
against a reference thermometer, ten readings each, tabulate the residuals.
**~2 hours once the part arrives.** *This is the highest-value item on the list.*
See Part 0.2(f).

**4. ✅ Build the proof-of-cold record.** *(module written)*
`src/coldchain_med/custody_record.py`. Hash chain, HMAC seal, POPIA
pseudonymisation, EPI stock disposition message, passing tamper test. Remaining
work: a FastAPI endpoint (`POST /v1/consignment/{id}/seal`) and a dashboard panel
that shows the certificate and its verification state. **~3 hours.**

**5. ⬜ Run one real holdover test.** Put a logger in a real fridge, unplug it,
record the warming curve for two hours, fit `k` with
`FridgeThermalProfile.fit_decay_constant`, and plot fitted against observed. One
afternoon, one fridge, one chart. **This single chart is worth more than any other
evidence you can produce in eleven days** — it is the difference between a model
and a validated model. **~3 hours.**

**6. ⬜ Rewrite the parameter file and purge the fish domain.** `conf/base/parameters.yml`
still carries `breach_threshold_c: -18.0`, `shipment_value_rand: 450000`, seven
Northern Cape towns and two border posts. Replace with the vaccine window, product
profiles, facility coordinates and interruption-window parameters. Grep the repo for
`fish`, `seafood`, `reefer`, `spoilage`, `catch`, `Port_Nolloth`, `shipment_value`
and fix every hit. **A single stale "fish" string in a submitted screenshot is an
own goal.** **~2 hours.**

### SHOULD — real gains if time allows

**7. ⬜ Go national on the road graph — cheaper than you feared.** You suspected the
OSM graph was NC-only and would need rebuilding. It is, but the fix is mostly
configuration: `data_extraction/nodes.py` already downloads the **full South Africa**
Geofabrik extract and then slices it with `roads.cx[...]` against
`network.osm_bbox` in `parameters.yml`. So:
- Change `osm_bbox` to `[16.0, -35.0, 33.0, -22.0]`.
- **Change `osm_road_path` to a new filename** — `extract_osm_roads` is idempotent
  and will silently reuse the existing NC `.gpkg` otherwise. This is the trap.
- Replace `northern_cape_boundary.geojson` with a national boundary, and
  `point_in_northern_cape` with a national check.
- Filter to `fclass in {motorway, trunk, primary, secondary, tertiary}` before
  building, or the graph will be unmanageable.
- Expect a large jump from the current 63k nodes / 69k edges. Watch
  `build_clean_network`'s spatial-KNN stitching — that is where it will bog down,
  not Dijkstra.
- **Check for disconnected components** and add a flagged straight-line fallback
  marked `"estimated"` rather than failing silently. Rural OSM tagging is sparse
  exactly where your clinics are. **~5 hours, with real risk of overrun.**

**8. ⬜ Load the HDX health-facility dataset.** `hotosm_zaf_health_facilities` via
`hdx-python-api` (`Configuration.create(hdx_read_only=True)`,
`Dataset.read_from_hdx(...)`, `.get_resources()`, `.download()`) as a Kedro node,
scheduled monthly. Gives you name → coordinates for every tagged clinic, hospital
and pharmacy nationally, free and keyless. Add a Nominatim/geopy fallback for
anything missing. **~3 hours.**

**9. ⬜ Add the one honest ML component.** Anomaly detection on the compressor
duty-cycle / temperature trace to flag impending equipment failure — an isolation
forest or a simple residual-based detector over the fitted thermal model. Closes
the "where is the AI" question with something defensible. **Only if items 1–6 are
done.** **~4 hours.**

**10. ⬜ Dashboard pivot.** Replace the truck-centric Streamlit views with: a
facility fridge grid showing minutes-of-margin per asset; a triage panel; a
consignment custody timeline with certificate verification; a per-asset `k`-trend
chart. **~5 hours.** Screenshots from this are what go in the application.

**11. ⬜ Re-run the validation suite** on the new models and publish the results —
including failures. Add the freeze-detection bench test. **~2 hours.**

### DEFER — name these as roadmap, do not build them

**12. ❌ OSRM / GraphHopper migration.** You flagged this as a judgement call. The
call is: **don't**, not before 25 September. Standing up a routing engine, tuning
contraction hierarchies and rewriting the routing layer is a multi-day job that
strengthens a component you have deliberately demoted (Part 3.2). If the national
osmnx graph is too slow, cache precomputed depot→clinic routes instead — there are
only so many real distribution pairs, and they change rarely. Name OSRM as a
scaling item in the roadmap.

**13. ❌ Region-level queries via Nominatim admin polygons + GeoPandas spatial
join.** Genuinely useful, not needed for the application. Roadmap.

### Added by the codebase audit — see `Codebase_Audit.md` for detail

**14. ⬜ Archive `files/` and delete `live_frontend.py.rej`. DO THIS FIRST.** There
are two divergent copies of the 150k-line backend (`files/live_backend.py` is 148k,
`nc_coldchain_kedro/app/live_backend.py` is 154k). Until that is resolved, an edit
can land in the copy that is not running. Also excludes 110 MB of NC-scoped geodata
from the submission bundle. **~30 min.**

**15. ⬜ Secure the MQTT path.** It currently runs on **`test.mosquitto.org`, port
1883, no auth, no TLS**, with plaintext topics anyone can subscribe to. §7 scores
"technical support & security robustness" and §3.3 makes POPIA-compliant exchange a
Track 3 criterion. Move to a private broker with TLS and per-device credentials.
If time runs out, document it as a known limitation with the mitigation named —
naming your own security gap scores better than shipping it silently. **~2 h.**

**16. ⬜ Rewrite two README sections.** "Where is the AI?" undersells a genuinely
offline edge LLM, and "Known limitations" still says the graph may be the ~30-node
synthetic one when `validation_report.md` shows 63,346 nodes. Both read worse than
the truth. **~45 min.**

**17. ⬜ Resolve the temperature-domain inconsistency.** The Kedro Monte-Carlo
breaches at **−18 °C** while the live dashboard simulator runs **3.0 → 4.5 °C with
a 10.6 °C spike**. Two different cold chains in one system. Resolve to 2–8 °C
everywhere. *The dashboard is already near the vaccine band, so its demo curve
needs retuning rather than rewriting.* **~1 h.**

**18. ✅ Departure-window scoring — already built.** `/v1/simulation/compare-slots`
and the "Executive Departure-Slot Recommendation Matrix" already score departure
windows against forecast conditions. This is the transport contribution Part 3.2
argues for, and it is a **relabel**, not a build. **~1 h**, down from the ~5 h a
new capability would have cost.

## Suggested schedule

| Days | Work |
|---|---|
| **1** | Order the TMP117 **first thing**. Then item 14 (archive `files/`, so later edits land in the tree that runs), item 6 (purge the fish domain) and item 1 (wire in the potency model). |
| **2–3** | Items 2 and 4 — storage pipeline and certificate endpoint. |
| **4** | Item 5 — the real holdover test. Do not skip this. |
| **5–6** | Item 10 — dashboard pivot and screenshots. |
| **7** | Item 3 — sensor swap and calibration, once the part has arrived. |
| **8** | Item 11 — re-run validation; item 7 if the schedule has held. |
| **9–10** | Write the application. Email SAHPRA. Verify every ⚠️ figure in Part 4. |
| **11** | Buffer. Something will go wrong. Submit with a day in hand, not an hour. |

---

# PART 7 — Pre-submission checklist (Guidelines §10)

| # | Guideline requirement | Status |
|---|---|---|
| 1 | Product aligns with the Challenge problem statement | ✅ once the load-shedding framing is generalised (Part 0.1(a)) |
| 2 | Correct TRL selected | **TRL 4** — Part 1 |
| 3 | Only one category selected | **Category A** |
| 4 | Only one primary track selected | **Track 3** (decided 18 Sep 2026). See `docs/TRL_AND_TRACK.md`; Part 5.2 is the superseded Track 2 argument. Do not hedge. |
| 5 | All form sections complete | — |
| 6 | Supporting documentation uploaded | Validation report, calibration record, holdover chart, demo output, node photographs, architecture diagram |
| 7 | Integration across device / AI / workflow demonstrated | ✅ Part 5.1 table |
| 8 | Reviewed for accuracy, completeness, clarity | **Every ⚠️ in Part 4 resolved; the ❌ removed** |

**Final accuracy sweep before you submit:**
- [x] The 12% cold-chain audit figure is deleted. It never appeared in the
      codebase — only in this dossier, as a criticism of it — and the
      replacement citations (Matthias 2007, Hanson 2017, Manickum & Mathibe
      2025) are stronger and verifiable
- [ ] The load-shedding framing is replaced by **load reduction**, with the
      KwaZulu-Natal detail. Do NOT soften it to "load shedding is still
      happening" — that contradicts Eskom, gov.za and SAnews
- [ ] The DHT22 is described as a **−40 to +80 °C** part, not 0–50 °C
- [ ] No claim of clinical validation, deployment, or regulatory approval anywhere
- [ ] Gavi appears only under regional expansion, never as a South African funder
- [ ] Every simulated result is labelled as simulated
- [ ] The proof-of-cold certificate is described as new work, not existing
- [ ] No "fish", "seafood", "reefer" or "Northern Cape" strings in any screenshot,
      filename, chart axis or code sample
- [ ] Facility count verified against the District Health Barometer
- [ ] Team section complete — §4.1 rewards multidisciplinary teams, and a solo
      technical builder should name clinical and implementation advisors explicitly

---

## Sources

- [Pre-Application Guidelines, 2026 South Africa MedTech Innovation Challenge, v1.0, 11 August 2026](#) *(supplied PDF)*
- [Expanded Programme on Immunisation in South Africa — NDoH, African Vaccination Week webinar, 29 April 2025](https://knowledgehub.health.gov.za/system/files/2025-05/AVW%20Webinar_29%20April%202025.pdf)
- [Matthias DM et al. "Freezing temperatures in the vaccine cold chain: A systematic literature review." Vaccine. 2007;25(22):3980–3986](https://pubmed.ncbi.nlm.nih.gov/17382434/)
- [Eskom marks 300 days without loadshedding — South African Government, 13 March 2026](https://www.gov.za/news/media-statements/eskom-marks-300-days-without-loadshedding-13-mar-2026)
- [Eskom reports 441 days without load shedding — SAnews, 4 August 2026](https://www.sanews.gov.za/south-africa/eskom-reports-441-days-without-load-shedding) — the current figure; supersedes the 300-day statement above
- [Eskom media statement on load reduction, 17 July 2026](https://www.eskom.co.za/eskom-maintains-stronger-system-performance-with-eaf-at-65-46-up-6-52-year-on-year-and-load-reduction-lowered-and-impacting-7-of-customers-with-the-sixth-province-declared-load-reduction-free-bene/) — load reduction at ~7% of 7.2m customers, down from 23.5%; KwaZulu-Natal, Gauteng and Eastern Cape the only provinces still affected
- [Hanson CM et al. "Is freezing in the vaccine cold chain an ongoing issue? A literature review." Vaccine. 2017;35(17):2127–2133](https://www.sciencedirect.com/science/article/pii/S0264410X16309471) — the formal 2017 update to Matthias 2007; storage exposure 33% / 37.1%, shipment 38% / 19.3%
- [Manickum VK, Mathibe LJ. "COVID-19 vaccine wastage in private and public healthcare facilities in KwaZulu-Natal, South Africa." International Health. 2025;17(2):229–231](https://academic.oup.com/inthealth/article/17/2/229/7761305) — cold chain failure as 47% / 38% of Janssen wastage and 15% of private Pfizer wastage in KZN. **Cite the cold-chain proportions, never the paper's aggregate 2%/1%, which does not reconcile with its own denominators.**
- [Kleebayoon A, Wiwanitkit V. Comment on the above. International Health. 2025;17(6):1048](https://academic.oup.com/inthealth/article/17/6/1048/7993308) — a one-page correspondence letter raising self-report bias. It disputes no figure; mention it to pre-empt the challenge rather than waiting for it
- [AM2302 / DHT22 datasheet (SparkFun mirror)](https://cdn.sparkfun.com/assets/f/7/d/9/c/DHT22.pdf) — **−40 to +80 °C, ±0.5 °C, 0.1 °C resolution.** The part is NOT a 0–50 °C device; that is the DHT11
- [Load Reduction Schedule 2026 — EnergyBee](https://energybee.co.za/news/load-reduction-schedule-south-africa-2026) *(secondary; verify)*
- [Draft Health Technology Assessment Methods Guide v1.2, NDoH, June 2021](https://health.gov.za/wp-content/uploads/2021/07/DRAFT_HTA-Methods-Guide_v1.2_14Jun21-1.pdf)
- [Institutionalizing Health Technology Assessment in South Africa — An Opportunity in National Health Insurance](https://www.tandfonline.com/doi/full/10.1080/23288604.2024.2327098)
- [SAHPRA — Medical Devices](https://www.sahpra.org.za/medical-devices/)
- [South Africa SAHPRA Medical Device Registration Guide 2026 — MedDeviceGuide](https://meddeviceguide.com/blog/south-africa-sahpra-medical-device-registration-guide) *(secondary; verify the AI/ML authorisation claim with SAHPRA directly)*
- [Vaccine vial monitor — overview of VVM30/14/7/2 categories](https://en.wikipedia.org/wiki/Vaccine_vial_monitor)
- [WHO — Getting started with vaccine vial monitors](https://iris.who.int/)
- [Gavi — South Africa donor profile](https://www.gavi.org/investing-gavi/funding/donor-profiles/south-africa)
- [Vaccine stock-outs: A preventable health facility obstacle contributing to missed vaccinations in South African children — Vaccine, 2024](https://www.sciencedirect.com/science/article/pii/S0264410X24012659)
