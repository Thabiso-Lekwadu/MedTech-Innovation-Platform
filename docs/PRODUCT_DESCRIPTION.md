# Product and technology description

Written against section 4.2 of the Pre-Application Guidelines. Each heading is
one of the items that section asks us to provide.

**Product:** ColdProof SA
**Category:** A (TRL 4 to 7). We assess ourselves at **TRL 4**.
**Primary track:** Track 3, Secure Workflow and Referral Systems. See
[TRL_AND_TRACK.md](TRL_AND_TRACK.md) for why.

---

## 1. A clear description of the product

ColdProof SA is a predictive cold chain integrity system for vaccines and other
temperature-sensitive medicines.

We watch the refrigerators that hold vaccine stock, predict which one will
breach its temperature limits and in how many minutes, plan the movement of
stock between facilities around temperature instead of distance, and produce a
tamper-evident, cryptographically signed certificate proving a consignment
stayed inside its required range.

We built it for South African conditions: offline first, running on ordinary
hardware, covering all 1,831 health facilities in the national register and the
national road network.

### The problem

Vaccines lose potency when they get too warm and are destroyed outright when
they freeze. The damage is invisible. A spoiled vial looks exactly like a good
one, and a child who receives it appears vaccinated and is not protected.

The dominant risk is not transport. A vaccine spends hours in a vehicle and
weeks or months in a clinic refrigerator. That refrigerator is where the risk
concentrates, and in many facilities nobody discovers a failure until somebody
opens the door.

For scale: cold chain failure accounted for 47 percent of private sector Janssen
vaccine wastage in KwaZulu-Natal (Manickum and Mathibe, 2025). Load reduction
still affects roughly 7 percent of Eskom's 7.2 million customers, and
KwaZulu-Natal is one of only three provinces still affected. It is also where
our demonstration facilities are.

### The value proposition

Three things existing monitoring does not do:

1. **We predict instead of reporting.** An alarm tells you a fridge is warm. We
   tell you a particular fridge is 43 minutes from a limit that will cost 120
   doses, and that another one is warmer but has nine hours of margin. That
   difference is the difference between a stock loss and a stock save.
2. **We learn each appliance.** Two identical fridges in one room behave
   differently. We measure each one from the outages that happen anyway and
   improve continuously, with no test, no downtime and no technician.
3. **We produce evidence.** A signed custody record turns "this stock has to be
   discarded" from one person's word into an auditable decision with the
   evidence attached.

---

## 2. How the product functions

### Watching

A probe in each appliance reports temperature and humidity every few minutes,
over MQTT or HTTP. We write every reading to a durable record with its
provenance attached, and age every stock batch that was in that appliance at that
moment.

### Deciding, per batch and not per fridge

A verdict belongs to stock, not to a refrigerator. Each delivery into an
appliance is its own batch with its own product, quantity, lot, expiry,
packaging, the time it went in and the time and reason it came out. A reading
counts only for the batches that were in the fridge when it was taken, so fresh
stock never inherits an old batch's heat dose. The appliance's own verdict is the
worst active batch in it.

That matters because the alternative is wrong in a way nobody can see. Pooling
everything into one exposure per appliance told a nurse who had just thrown out
damaged vials that her fresh delivery was already half spent.

Three engines run on every reading.

**The potency engine** integrates the reading into an accumulated heat dose
using Arrhenius kinetics, normalised to the reference rate at 37 degrees so the
result is directly comparable to a WHO vaccine vial monitor category. The budget
uses each VVM category's **own** two-point Arrhenius rate from the WHO PQS
specification (WHO/PQS/E006/IN05.4, Table 1a), because that specification gives
two end points per category and two points fix a rate. Mean kinetic temperature
keeps the ICH / USP convention of 83.1 kJ/mol, which is a convention and is meant
to be computed the same way by everyone. Freezing is tracked separately, on an
unbroken run below the freeze point, because freezing is irreversible, it is a
threshold and not a budget, and a vial monitor does not detect it.

**The fridge-to-vial link** is explicit and separately inspectable. The appliance
model gives the air curve from its learned decay constant and its ice reserve;
the vials lag the air by a first-order time constant chosen by packaging; the
Arrhenius kinetics turn vial temperature into ageing speed and budget burn; and
every batch is aged along the fridge's outage curve from its own current state.
The packaging lag constants are indicative estimates and are labelled as such, so
the verdict is always the **worse** of the probe-based and vial-based figures and
freezing is judged on both. The lag is allowed to explain and to forecast, never
to make stock look better than the probe says it is.

**The risk engine** predicts how long until this appliance breaches the limits
that actually govern it, which is the tightest storage window among the stock
actually inside it, against the appliance's own commissioned alarm band. An
appliance may hold several products at once, which is what a clinic fridge
actually does, and an empty unit falls back to the products it is commissioned
for. It uses that appliance's learned
warming rate and its phase change reserve, and reports a conservative margin
from the fast end of the uncertainty interval. Being told you have less time
than you do costs a cooler box. Being told you have more costs a batch of
vaccine.

**The priority ranking** orders the whole estate by what to deal with first.
Deliberately lexicographic: by action tier, then by least remaining time, then
by doses. We avoided a weighted score because a weighted sum lets 6,000
comfortable doses outrank 120 doses twelve minutes from a limit.

### Learning

Every warming episode in an appliance's own telemetry, meaning every power cut,
long door opening and defrost cycle, we detect automatically and fold into that
appliance's model as evidence. The update is a Kalman filter step on the
logarithm of the decay constant, so one noisy curve moves the estimate in
proportion to how well we already know the appliance instead of replacing what
we know.

The model reports how confident it is, and a model fed only simulated data is
permanently marked synthetic and can never lengthen a safety margin.

### Acting

When stock has to move, we plan the trip. We evaluate each product in the load
separately at the same temperatures and name the one that copes least well. We
choose the road by predicted potency loss, priced against that product's own
heat budget ([INNOVATION.md](INNOVATION.md) explains why that cost model matters
and what it replaced).

Above all we rank departure windows across a sixteen-day forecast. Departure
timing moves peak cargo temperature by several degrees. Route choice moves it by
a fraction of one. That is where the value is, and it is the part most systems
do not offer at all.

### Proving

A consignment can carry an append-only custody chain. The provincial depot
closes and signs it at dispatch with its own key, and the receiving facility
countersigns it on delivery with a second key, which is when the certificate
becomes final and shows its verdict.

Sealing can name the **batch** the consignment is about, so the certificate
carries that batch's own history and not that of other stock sharing the fridge.
Without a batch the worst batch in the appliance is used, which is the
conservative default, and an appliance holding no stock is refused, because a
certificate about nothing is worse than no certificate.
[CERTIFICATE.md](CERTIFICATE.md) covers what it proves and how to issue one.

### Validating ourselves

We write every prediction down before the outcome, with its horizon and
uncertainty band. Once the appliance has lived through that horizon, we match
the real reading to it and record the error. That gives us mean absolute error,
bias, and interval coverage, which is the share of outcomes that fell inside the
95 percent band. Coverage validates the uncertainty, not the estimate, and it is
what separates a model that knows what it does not know from one that just
produces confident-looking bands.

---

## 3. The technologies we use

### Hardware

A LoRaWAN probe node (ESP32-S3 with a LoRa radio) with a TMP117 or SHT4x probe
and a local alarm, roughly R400 to R800 per appliance for the components (the
LoRaWAN board's cost is being confirmed), and one LoRaWAN gateway per building.
The nodes need no Wi-Fi or internet. Firmware, wiring and set-up guide included. Vehicle tracking through any
OsmAnd-protocol device, including the free Traccar Client app on an ordinary
phone.

### Software

Python throughout. A Kedro pipeline for the reproducible data layer, FastAPI for
the service, a signed-in Django web platform for the operator interface, NetworkX for routing over the
road graph, SQLite in write-ahead logging mode for the durable record, with the
same schema deployable on PostgreSQL for a provincial instance.

### AI and decision support

Three separate components, and we think it is worth keeping them separate.

**Self-calibrating digital twins.** A Bayesian state estimator per appliance. It
learns each unit's thermal decay constant from its own operating history, keeps
an uncertainty interval, and detects drift that points to a failing seal or
compressor. This is what makes our predictions specific to a real appliance and
not a textbook one.

**Probabilistic risk simulation.** Monte Carlo over interruption duration
distributions whose shape depends on the cause. A published municipal
maintenance window is symmetric around its announced duration. An unplanned
distribution fault is lognormal with a long tail, because a crew has to be
dispatched and the fault found. The cause changes the shape, not just a label.

**Breakdown prediction, machine learning.** A survival model, trained and
validated automatically as sensor data arrives, predicts which appliance is
likely to break down and when (probability within 7, 30 and 90 days). It runs
offline on the installation's own computer, monitors itself for data and model
drift, and decides nothing about stock. Until real breakdowns are logged it is
trained on a simulated fleet, and says so. (The offline language model that
used to write explanations has been removed; explanations come from a fixed
template over the engine's own figures.)

### Secure workflow

Hash-chained custody records with HMAC-SHA256 seals. POPIA data minimisation
through one-way hashing of handler identity. Offline-first operation with
idempotent replay, so a node that buffers through a network outage and delivers
later cannot double count an exposure.

---

## 4. Evidence of testing and validation

| Evidence | Status |
|---|---|
| Automated test suite | 786 tests across 36 modules, all passing (run for real on 24 September 2026). Includes 32 physics and maths reference tests, 30 Monte Carlo tests checked against closed-form statistics, and 5 real-data validation-loop tests |
| Platform tests | Every platform page checked for every role, plus sign-in, second factor, lockout, sessions, action request approvals, the audit trail chain and security headers |
| Internal validation suite | 20 checks: 19 PASS, 1 SKIPPED (forecast accuracy against a physical probe), 0 FAIL, with the national road graph loaded. A skip is reported as a skip. |
| Parameter recovery | Our fitter recovers a known decay constant to within 2 percent from a noisy curve |
| Self-calibration loop | Verified end to end in separate processes: a reading posted to the service is folded into the appliance's model on the next run, promoting it from synthetic to field calibrated with the true value inside the reported interval |
| Custody record | Verified that a chain survives a restart, that a row altered directly in the database is detected and reported as broken, and (through the running service) that a wrong receiver key, a wrong receiving facility and a second seal are all refused |
| Deployment in a healthcare facility | **Not done.** See [SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md) |

The skipped check is forecast error against real observations, which needs a
physical probe. Road graph scale passes on the built national graph (1,656,058
edges, 0.86% stranded) and reports SKIPPED on a machine that has not built it.
The report states what each check does not demonstrate.

---

## 5. Intended users and healthcare context

**Primary:** the nurse or pharmacy assistant responsible for a clinic's vaccine
fridge. Needs one screen that says what to deal with first.

**Secondary:** district and provincial pharmacists managing stock across
facilities, deciding what moves where and when.

**Tertiary:** cold chain and quality managers who have to answer "can you prove
this batch stayed cold", and programme managers who need to know how much to
trust our predictions.

**Context:** the South African Expanded Programme on Immunisation, across
roughly 3,500 public health facilities. We designed for the facilities where the
risk is highest, which are also the ones with the least reliable power, the
least reliable connectivity and the least technical support. Every design
decision follows from that: offline first, cheap hardware, one file for a
database, and an interface a busy nurse can read in thirty seconds.

---

## 6. How we improve on existing approaches

| Existing approach | Limitation | What we do |
|---|---|---|
| Vaccine vial monitors | Show cumulative heat only. Cannot detect freezing, which destroys freeze-sensitive product irreversibly. Read at the point of use, too late to act. | Track heat and freeze separately and continuously, and predict before the event |
| Continuous temperature loggers with alarms | Report the present. An alarm at 8.1 degrees tells you nothing about how long you have. | Predict time to breach from the appliance's own learned behaviour |
| Manual twice-daily chart readings | Two data points a day. A night-time outage is invisible. | Continuous, and we use the outage itself as a free measurement |
| Generic fleet tracking | Shows where a vehicle is. Says nothing about the cargo. | Compare cargo temperature against our prediction for that point on the route, hours before arrival |
| Paper cold chain forms | Not verifiable after the fact | Cryptographically signed, tamper-evident, independently checkable |

**Accessibility:** works with no connectivity, on hardware costing a few hundred
rand per appliance.

**Affordability:** no per-seat licence, no cloud subscription, no proprietary
hardware. The probe is the dominant cost.

**Operational efficiency:** our priority ranking lets one person cover an estate
they could not otherwise monitor.

**Health system impact:** fewer doses discarded, fewer children given stock that
looks fine and is not, and an auditable record where there was a paper form.
