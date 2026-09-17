# Product and technology description

Written against section 4.2 of the Pre-Application Guidelines. Each heading is
one of the items that section asks applicants to provide.

**Product:** ColdProof SA
**Category:** A (TRL 4 to 7). Self-assessed at **TRL 4**.
**Primary track:** Track 3, Secure Workflow and Referral Systems. See
[TRL_AND_TRACK.md](TRL_AND_TRACK.md) for why.

---

## 1. A clear description of the product

ColdProof SA is a predictive cold chain integrity system for vaccines and other
temperature-sensitive medicines.

It watches the refrigerators that hold vaccine stock, predicts which one will
breach its temperature limits and in how many minutes, plans the movement of
stock between facilities around temperature rather than distance, and produces a
tamper-evident, cryptographically signed certificate proving that a consignment
stayed within its required range.

It is built for South African conditions: offline-first, running on ordinary
hardware, covering all 1,831 health facilities in the national register and the
national road network.

### The problem

Vaccines lose potency when they get too warm and are destroyed outright when
they freeze. The damage is invisible: a spoiled vial is indistinguishable from a
good one, and a child who receives one appears vaccinated and is not protected.

The dominant risk is not transport. A vaccine spends hours in a vehicle and
weeks or months in a clinic refrigerator. That refrigerator is where the risk
concentrates, and in many facilities a failure is discovered only when somebody
opens the door.

For scale: cold chain failure accounted for 47 percent of private sector Janssen
vaccine wastage in KwaZulu-Natal (Manickum and Mathibe, 2025). Load reduction
still affects roughly 7 percent of Eskom's 7.2 million customers, and
KwaZulu-Natal is one of only three provinces still affected, the same province
as our demonstration facilities.

### The value proposition

Three things existing monitoring does not do:

1. **It predicts rather than reports.** An alarm tells you a fridge is warm. This
   tells you that a specific fridge is 43 minutes from a limit that will cost 120
   doses, and that another one is warmer but has nine hours of margin. That
   difference is the difference between a stock loss and a stock save.
2. **It learns each appliance.** Two identical fridges in one room behave
   differently. The system measures each one from the outages that happen anyway
   and improves continuously, with no test, no downtime and no technician.
3. **It produces evidence.** A signed custody record turns "this stock must be
   discarded" from one person's word into an auditable decision with its
   evidence attached.

---

## 2. How the product functions

### Watching

A probe in each appliance reports temperature and humidity every few minutes,
over MQTT or HTTP. Every reading is written to a durable record with its
provenance attached, and the appliance's accumulated thermal exposure is updated.

### Deciding

Three engines run on every reading.

**The potency engine** integrates the reading into an accumulated heat dose
using Arrhenius kinetics, normalised to the reference rate at 37 degrees so the
result is directly comparable to a WHO vaccine vial monitor category. It tracks
mean kinetic temperature per ICH Q1A, and it tracks freezing separately, because
freezing is irreversible and a vial monitor does not detect it.

**The risk engine** predicts how long until this appliance breaches the limits
that actually govern it, which is the tighter of the product's label and the
appliance's own commissioned alarm band. It uses that appliance's learned
warming rate and its phase change reserve, and reports a conservative margin
taken from the fast end of the uncertainty interval, because being told you have
less time than you do costs a cooler box and being told you have more costs a
batch of vaccine.

**The priority ranking** orders the whole estate by what to deal with first.
Deliberately lexicographic by action tier, then by least remaining time, then by
doses. Not a weighted score, because a weighted sum lets 6,000 comfortable doses
outrank 120 doses twelve minutes from a limit.

### Learning

Every warming episode in an appliance's own telemetry, meaning every power cut,
long door opening and defrost cycle, is detected automatically and folded into
that appliance's model as evidence. The update is a Kalman filter step on the
logarithm of the decay constant, so one noisy curve moves the estimate in
proportion to how well the model already knows the appliance rather than
replacing it.

The model reports how confident it is, and a model fed only simulated data is
permanently marked as synthetic and can never lengthen a safety margin.

### Acting

When stock must move, the system plans the trip. It evaluates each product in
the load separately at the same temperatures and names the one that copes least
well. It chooses the road by predicted potency loss, priced against that
product's own heat budget. Above all it ranks departure windows across a
sixteen-day forecast, because departure timing moves peak cargo temperature by
several degrees where route choice moves it by a fraction of one.

### Proving

A consignment can carry an append-only custody chain: each entry is hashed
together with the previous entry's hash, so altering or removing any historical
entry invalidates everything after it. On arrival the chain is closed and its
head signed with a key held by the provincial depot rather than the reporting
clinic, which is what makes the record attributable rather than merely
consistent. See [CERTIFICATE.md](CERTIFICATE.md).

### Validating itself

Every prediction is written down before the outcome, with its horizon and
uncertainty band. When the appliance has lived through that horizon, the real
reading is matched to it and the error recorded. This produces mean absolute
error, bias, and interval coverage: the share of outcomes that fell inside the
95 percent band. That last figure validates the uncertainty rather than the
estimate, and is the one that distinguishes a model that knows what it does not
know from one that merely produces confident-looking bands.

---

## 3. The technologies used

### Hardware

ESP32 microcontroller with a TMP117 or SHT4x probe, roughly R400 to R800 per
appliance. Firmware and wiring diagram included. Vehicle tracking through any
OsmAnd-protocol device, including the free Traccar Client app on an ordinary
phone.

### Software

Python throughout. A Kedro pipeline for the reproducible data layer, FastAPI for
the service, Streamlit for the operator interface, NetworkX for routing over the
road graph, SQLite in write-ahead logging mode for the durable record, with the
same schema deployable on PostgreSQL for a provincial instance.

### AI and decision support

Three distinct components, and it is worth separating them.

**Self-calibrating digital twins.** A Bayesian state estimator per appliance. It
learns each unit's thermal decay constant from its own operating history,
maintains an uncertainty interval, and detects drift that indicates a failing
seal or compressor. This is the component that makes the predictions specific to
a real appliance rather than a textbook one.

**Probabilistic risk simulation.** Monte Carlo over interruption duration
distributions whose shape depends on the cause. A published municipal
maintenance window is symmetric around its announced duration; an unplanned
distribution fault is lognormal with a long tail, because a crew has to be
dispatched and the fault found. The cause changes the shape, not just a label.

**An offline language model for explanation only.** It turns a decision into
readable operational text. The boundary is stated on screen and enforced in
code: the deterministic engine makes every disposition decision, and the
language model only explains a decision already made, from figures it is passed,
and never re-derives one. It runs locally with no cloud dependency, and if no
model is installed the system writes the same briefing from templates and is
fully functional.

### Secure workflow

Hash-chained custody records with HMAC-SHA256 seals. POPIA data minimisation
through one-way hashing of handler identity. Offline-first operation with
idempotent replay, so a node that buffers through a network outage and delivers
later cannot double count an exposure.

---

## 4. Evidence of testing and validation

| Evidence | Status |
|---|---|
| Automated test suite | 415 tests across 14 modules, all passing |
| Interface harness | Every tab rendered and every control exercised across seven scenarios |
| Internal validation suite | 18 checks: 16 PASS, 2 SKIPPED, 0 FAIL. A skip is reported as a skip. |
| Parameter recovery | The fitter recovers a known decay constant to within 2 percent from a noisy curve |
| Self-calibration loop | Verified end to end in separate processes: a reading posted to the service is folded into the appliance's model on the next run, promoting it from synthetic to field calibrated with the true value inside the reported interval |
| Custody record | Verified that a chain survives a restart, and that a row altered directly in the database is detected and reported as broken |
| Deployment in a healthcare facility | **Not done.** See [SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md) |

The two skipped checks are forecast error against real observations, and road
graph scale against a full national extract. Both need hardware or data not
present on the test instance, and the report states what each does not
demonstrate.

---

## 5. Intended users and healthcare context

**Primary:** the nurse or pharmacy assistant responsible for a clinic's vaccine
fridge. Needs one screen that says what to deal with first.

**Secondary:** district and provincial pharmacists managing stock across
facilities, deciding what moves where and when.

**Tertiary:** cold chain and quality managers who need to answer "can you prove
this batch stayed cold", and programme managers who need to know how much to
trust the predictions.

**Context:** the South African Expanded Programme on Immunisation, across
roughly 3,500 public health facilities. The system is designed for the
facilities where the risk is highest, which are also the facilities with the
least reliable power, the least reliable connectivity and the least technical
support. Every design decision follows from that: offline first, cheap hardware,
one file for a database, and an interface a busy nurse can read in thirty
seconds.

---

## 6. How this improves on existing approaches

| Existing approach | Limitation | What this does |
|---|---|---|
| Vaccine vial monitors | Show cumulative heat only. Cannot detect freezing, which destroys freeze-sensitive product irreversibly. Read at the point of use, too late to act. | Tracks heat and freeze separately and continuously, and predicts before the event |
| Continuous temperature loggers with alarms | Report the present. An alarm at 8.1 degrees gives no information about how long you have. | Predicts time to breach using the appliance's own learned behaviour |
| Manual twice-daily chart readings | Two data points a day. A night-time outage is invisible. | Continuous, with the outage itself used as a free measurement |
| Generic fleet tracking | Shows where a vehicle is. Says nothing about the cargo. | Compares cargo temperature against the prediction for that point on the route, hours before arrival |
| Paper cold chain forms | Not verifiable after the fact | Cryptographically signed, tamper-evident, independently checkable |

**Accessibility:** works with no connectivity, on hardware costing a few hundred
rand per appliance.

**Affordability:** no per-seat licence, no cloud subscription, no proprietary
hardware. The dominant cost is the probe.

**Operational efficiency:** the priority ranking means one person can cover an
estate they could not otherwise monitor.

**Health system impact:** fewer doses discarded, fewer children given stock that
looks fine and is not, and an auditable record where there was previously a
paper form.
