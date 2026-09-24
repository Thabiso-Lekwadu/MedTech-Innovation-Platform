# Simulation disclosure

**Written against Q6 of the Challenge Q&A**, which asks a TRL 4 applicant using
simulated device readings to state exactly what is simulated and what is not.
Every heading below is one of the six points that question asks us to explain.

The Q&A confirms a simulated device reading is acceptable at TRL 4 "provided
that it is clearly identified and accurately represented within the
application". This document is that identification. None of it is a concession.
We enforce the same labelling in the running code, and our system reports on
itself in these same terms.

---

## 1. Which elements of the demonstration are simulated

### Simulated

| Element | What is simulated | How we label it |
|---|---|---|
| Fridge temperature readings | A built-in live simulated estate runs each registered appliance in real time on **its own** thermal model, with its own compressor cycle, door traffic and luck with the grid, seeded from its asset id so a demonstration is repeatable. A scripted single-appliance feed also exists. | Every reading is stored with `probe_origin = "local_sim"` and is reported everywhere as a simulated feed, never as hardware. No processing step can change it. |
| Vial packaging lag | The time constant from fridge air to the vial contents is an indicative engineering estimate per packaging type (0 h buffered probe, 0.25 h loose vials, 0.75 h carton, 2 h closed box), not a measurement | Flagged `tau_is_indicative` in every batch response, and the verdict is always the **worse** of the probe-based and vial-based figures, so the lag can never make stock look better than the probe says it is |
| Fridge thermal constants | How fast each fridge warms starts from published indicative figures, not from a measured unit | Each fridge model reports `calibration_status: synthetic_only` and `is_field_calibrated: false` until a real measurement arrives |
| Vehicle position, in the demonstration | A phone posting positions, or replayed fixes | Marked with its source. A stale fix is labelled "last known position", never "live" |
| Ambient temperature when offline | A day and night curve we use when no weather service is reachable | Labelled `climatology` in every row, and the report says "NOT A FORECAST" |

### Not simulated

| Element | What is real |
|---|---|
| The degradation science | Published Arrhenius kinetics, mean kinetic temperature per ICH Q1A and USP chapter 1079 at the conventional 83.1 kJ/mol, and WHO vaccine vial monitor categories. The heat budget uses each VVM category's own two-point rate from WHO/PQS/E006/IN05.4 Table 1a (VVM30: 30 days at 37 degC and 193 days at 25 degC; VVM2: 2 days at 37 degC and 225 days at 5 degC). Standard published methods, applied conventionally. |
| Stock history | Each delivery is its own batch with its own clock. Exposure is rebuilt from the stored readings, never stored, so what the system claims about a batch is always recomputable from the evidence |
| Product constants | Storage windows, freeze sensitivity, vial monitor category and presentation for each vaccine, from manufacturer labels and WHO prequalification data |
| The facility register | 1,831 real South African health facilities from the Humanitarian Data Exchange export |
| The road network | A real OpenStreetMap extract of South Africa, built into a routable graph of roughly 1.6 million nodes, with real road names |
| The national boundary | The OpenStreetMap national relation, including Lesotho as an interior ring and Eswatini as a notch |
| Weather | Live forecasts from OpenWeatherMap and Open-Meteo when a network is available |
| Every calculation | The risk engine, the fridge learning, the routing, the departure planner, the custody record and the cryptography are all real and tested |

**The short version:** our *inputs from hardware* are simulated. Everything that
turns an input into a decision is real, tested, and would behave identically on
a real reading. We built it so that swapping a simulated feed for a real sensor
takes no code change, only a different `probe_origin` label on the incoming
data.

---

## 2. Which elements we have already developed and validated

**Developed and tested:** 777 automated tests across 36 modules, covering the
degradation science, the fridge learning, stock batches and the fridge-to-vial
link, sensor capability, the durable record, the routing cost model, the custody
record, the weather providers, the registration lifecycle, the vehicle tracking
and the forecast scoring, and, since 24 September, the platform's sign-in, role
checks, action request approvals and audit trail. They include 32 physics and
maths reference tests, 30 Monte Carlo tests checked against closed-form
statistics, and every platform page checked for every role.

**Validated internally:** a 20-check evidence suite that reports its own
failures and skips. With the national road graph loaded it reads 19 PASS, 0
FAIL and 1 SKIPPED. The skipped check is forecast error against real
observations, and it needs real hardware: no forecast has yet been scored
against a physical probe. On a machine without the road graph a second check,
road graph scale, also reports SKIPPED. The report states plainly that a skip is
not a pass.

**Not yet validated:** our predictions against a physical fridge. We write down
every prediction before the outcome and score it afterwards, so the machinery
for that validation is built and running. Right now it is scoring predictions
about simulated fridges, which shows the loop works and proves nothing about a
real appliance.

We enforce that distinction in code. A fridge model fed only simulated data is
permanently marked `synthetic_only` and is **never allowed to lengthen a safety
margin**. Simulated evidence can make us more cautious. It cannot make us less.

---

## 3. The devices we intend to integrate with

**Temperature and humidity probes.** We already model the capability of seven
sensor families and hold each one to its datasheet, so a sensor cannot certify
something it physically cannot measure. A DHT11 cannot report a negative
temperature, so we will not let it certify that a freeze-sensitive vaccine did
not freeze, and we downgrade that verdict and say why. Our target hardware is a
TMP117 (accuracy plus or minus 0.1 degrees) or an SHT4x on an ESP32
microcontroller, a device costing a few hundred rand. Firmware and a wiring
diagram are in the repository.

**Existing WHO PQS-listed monitoring devices.** Continuous temperature loggers
of the kind already deployed in provincial cold chains, integrated by reading
their export files or their APIs.

**Vehicle tracking.** Any device speaking the OsmAnd protocol, which includes
the free Traccar Client app on an ordinary phone, or an existing Traccar server
a province already runs.

**Provincial stock systems.** Our custody record produces a stock disposition
event shaped as a generic stock adjustment message, ready to map to the Stock
Visibility System or RxSolution at integration time.

---

## 4. Hardware, connectivity and interoperability requirements

**Hardware per fridge:** one microcontroller and one probe, roughly R400 to R800
depending on the sensor. Power from the clinic supply with a small battery so it
keeps reporting through an outage, which is exactly the event that matters most.

**Connectivity:** deliberately minimal. Readings are a few hundred bytes. The
node buffers when the network is down and delivers when it returns, and we
recognise repeated deliveries and do not double count them. A site with no
connectivity at all still works, because the record is built locally and
synchronises when it can.

**Hosting:** the whole system runs on one ordinary computer. The database is a
single file using SQLite, which needs no server, no credentials and no
container. Our schema is plain SQL with no extensions, so a provincial instance
can run the identical schema on PostgreSQL without a second codebase.

**Interoperability:** an HTTP interface for every function, the OsmAnd protocol
for vehicle tracking, MQTT for sensor ingest, and the stock disposition message
above.

---

## 5. Risks that remain

Stated as risks, not as solved problems.

| Risk | Status and mitigation |
|---|---|
| **The thermal model is unvalidated against a real fridge** | Our highest risk. Every constant is indicative. One holdover test on one real fridge, one afternoon, converts the whole model from principled to validated. The machinery to score it is already running. |
| **The packaging lag constants are unmeasured** | The time constant from air to vial is an engineering estimate per packaging type, not a measurement on a real carton of vials. We contain it by always taking the worse of the probe-based and vial-based verdicts, and by judging freezing on both, so the lag explains and forecasts and never softens a verdict. Measuring it needs a logger inside a carton alongside the probe, which is the same afternoon as the holdover test above. |
| **Sensor accuracy in the field** | Cheap sensors drift. We already model each sensor's stated accuracy and hold back verdicts a sensor cannot support. A reference check per unit at commissioning is planned and not done. |
| **Signing keys** | We currently seal with a demonstration key published in our own source, and say so on every certificate. Key generation is built. Distributing keys to provincial depots is an operational task we have not performed. |
| **Sensor ingest security** | Readings arrive over HTTP, and a probe needs an ingest token that opens the ingest routes and nothing else, but that token is shared, not per device. MQTT over TLS with per-device credentials is supported and our bridge refuses public brokers, but a full device identity scheme is designed and not implemented. |
| **Regulatory pathway** | We do not yet know whether SAHPRA would classify this as a medical device accessory. It makes no clinical decision about a patient, which suggests not, but we need a formal opinion. |
| **Scale** | Tested at district scale. National scale, roughly 385 million readings a year, would need the PostgreSQL deployment above. The schema supports it. We have not run it at that volume. |
| **Adoption** | Our most under-tested risk. We designed this for a nurse with thirty seconds, not a data analyst, but we have not tested that with real users in a real clinic. |

---

## 6. Our roadmap from simulation to deployment

**Step 1, one afternoon: one fridge, one logger.** Put a logger in a real clinic
fridge, unplug it, record for three hours, submit the curve. This converts our
thermal model from indicative to measured, and the continuous feed that follows
it turns the SKIPPED forecast-accuracy check into a real result. The highest
value per hour of any work we have left.

**Step 2, two weeks: one node, one clinic.** One microcontroller and probe
reporting continuously from one real fridge. Gives us real predictions scored
against real outcomes, which is the difference between "our model is principled"
and "our model is accurate to within X degrees".

**Step 3, three months: one district.** Ten to twenty fridges across several
facilities, with the provincial depot holding the signing keys. Tests the parts
simulation cannot: whether staff use it, whether our priority ordering matches
what an experienced pharmacist would do, whether the certificates are accepted
as evidence.

**Step 4: provincial.** The PostgreSQL deployment, integration with the
provincial stock system, and a formal regulatory position.

**What would make us stop or change course:** if the measured decay constants
from step 1 differ from the indicative ones by more than about a factor of two,
the margins we report are not usable and the model needs rebuilding before
anything is deployed. That is a real possibility and it is why step 1 comes
first.

---

## How to check these claims yourself

Everything above can be checked against the running system.

```powershell
uv run coldproof-build --report provenance
```

Shows how many readings came from hardware and how many from simulation. On the
demonstration instance all of them are simulated, and the report says so.

```powershell
uv run coldproof-build --check-keys
```

Reports which credentials are configured, whether they work, and warns that the
custody signing key is the demonstration one.

The Digital Twins tab shows each fridge model's calibration status. On the
demonstration instance none reads `field_calibrated`: a unit the live simulated
feed has driven through an outage reads `synthetic_only`, and one that has not
had a warming episode yet reads `uncalibrated`.

Note that a fresh install has **no appliances at all** until somebody registers
them or presses **Load demonstration estate**. An empty monitor is the system
telling the truth about what it has been told, and not a fault.

The validation report at `data/09_reporting/validation_report.md` lists every
check with its result, including the one that is SKIPPED and what it does not
demonstrate.
