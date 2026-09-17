# Simulation disclosure

**Written against Q6 of the Challenge Q&A**, which asks a TRL 4 applicant using
simulated device readings to state exactly what is simulated and what is not.
Every heading below is one of the six points that question asks applicants to
explain.

The Q&A confirms a simulated device reading is acceptable at TRL 4 "provided
that it is clearly identified and accurately represented within the
application". This document is that identification. Nothing here is a
concession: the same labelling is enforced in the running code, and the system
reports on itself in the same terms.

---

## 1. Which elements of the demonstration are simulated

### Simulated

| Element | What is simulated | How it is labelled in the system |
|---|---|---|
| Fridge temperature readings | A software probe generates realistic curves for steady storage, a power cut, a freezing incident and a road journey | Every reading is stored with `probe_origin = "local_sim"`. The interface shows "SIMULATED FALLBACK FEED". No processing step can change it. |
| Fridge thermal constants | How fast each fridge warms starts from published indicative figures, not from a measured unit | Each fridge model reports `calibration_status: synthetic_only` and `is_field_calibrated: false` until a real measurement arrives |
| Vehicle position, in the demonstration | A phone posting positions, or replayed fixes | Marked with its source; a stale fix is labelled "last known position", never "live" |
| Ambient temperature when offline | A day/night curve used when no weather service is reachable | Labelled `climatology` in every row, and the report states "NOT A FORECAST" |

### Not simulated

| Element | What is real |
|---|---|
| The degradation science | Published Arrhenius kinetics, mean kinetic temperature per ICH Q1A and USP chapter 1079, and WHO vaccine vial monitor categories. Standard published methods, applied conventionally. |
| Product constants | Storage windows, freeze sensitivity, vial monitor category and presentation for each vaccine, taken from manufacturer labels and WHO prequalification data |
| The facility register | 1,831 real South African health facilities from the Humanitarian Data Exchange export |
| The road network | A real OpenStreetMap extract of South Africa, built into a routable graph of roughly 1.6 million nodes, with real road names |
| The national boundary | The OpenStreetMap national relation, including Lesotho as an interior ring and Eswatini as a notch |
| Weather | Live forecasts from OpenWeatherMap and Open-Meteo when a network is available |
| Every calculation | The risk engine, the fridge learning, the routing, the departure planner, the custody record and the cryptography are all real and tested |

**The honest summary:** the *inputs from hardware* are simulated. Everything
that turns an input into a decision is real, tested, and would behave
identically on a real reading. The system has been built so that swapping a
simulated feed for a real sensor requires no code change, only a different
`probe_origin` label on the incoming data.

---

## 2. Which elements have already been developed and validated

**Developed and tested:** 400 automated tests across 14 modules, covering the
degradation science, the fridge learning, sensor capability, the durable record,
the routing cost model, the custody record, the weather providers, the
registration lifecycle and the vehicle tracking. A separate harness executes the
entire operator interface across seven scenarios with every button pressed.

**Validated internally:** an 18-check evidence suite that reports its own
failures and skips. Two checks currently report SKIPPED rather than PASSED, and
the report states plainly that a skip is not a pass. Those two are the ones that
need real hardware.

**Not yet validated:** the predictions against a physical fridge. The system
writes down every prediction before the outcome and scores it afterwards, so the
machinery for that validation is built and running. It is currently scoring
predictions about simulated fridges, which demonstrates the loop works and
proves nothing about a real appliance.

This distinction is enforced in code: a fridge model fed only simulated data is
permanently marked `synthetic_only` and is **never permitted to lengthen a
safety margin**. Simulated evidence can make the system more cautious. It cannot
make it less.

---

## 3. The devices the platform is intended to integrate with

**Temperature and humidity probes.** The system already models the capability of
seven sensor families and holds each one to its datasheet. It refuses to let a
sensor certify something it physically cannot measure: a DHT11 cannot report a
negative temperature, so it cannot be used to certify that a freeze-sensitive
vaccine did not freeze, and the system downgrades that verdict and says why.
Target hardware is a TMP117 (accuracy plus or minus 0.1 degrees) or SHT4x on an
ESP32 microcontroller, which is a device costing a few hundred rand. Firmware
and a wiring diagram are in the repository.

**Existing WHO PQS-listed monitoring devices.** Continuous temperature loggers
of the kind already deployed in provincial cold chains, integrated by reading
their export files or their APIs.

**Vehicle tracking.** Any device speaking the OsmAnd protocol, which includes
the free Traccar Client app on an ordinary phone, or an existing Traccar server
that a province already runs.

**Provincial stock systems.** The custody record produces a stock disposition
event shaped for a generic stock adjustment message, intended for mapping to the
Stock Visibility System or RxSolution at integration time.

---

## 4. Hardware, connectivity and interoperability requirements for deployment

**Hardware per fridge:** one microcontroller and one probe, roughly R400 to R800
depending on the sensor. Power from the clinic supply with a small battery to
keep reporting through an outage, which is precisely the event that matters
most.

**Connectivity:** deliberately minimal. Readings are a few hundred bytes. The
node buffers when the network is down and delivers when it returns, and repeated
deliveries are recognised and not double counted. A site with no connectivity at
all still works: the record is built locally and synchronises when it can.

**Hosting:** the whole system runs on one ordinary computer. The database is a
single file using SQLite, which needs no server, no credentials and no
container. The same database schema is plain SQL with no extensions, so a
provincial instance can run the identical schema on PostgreSQL without a second
codebase.

**Interoperability:** an HTTP interface for every function, the OsmAnd protocol
for vehicle tracking, MQTT for sensor ingest, and the stock disposition message
described above.

---

## 5. Risks that remain

Stated as risks, not as solved problems.

| Risk | Status and mitigation |
|---|---|
| **The thermal model is unvalidated against a real fridge** | The highest one. Every constant is indicative. Mitigation: one holdover test on one real fridge, one afternoon, converts the entire model from principled to validated. The machinery to score it is already running. |
| **Sensor accuracy in the field** | Cheap sensors drift. Mitigation: the system already models each sensor's stated accuracy and holds back verdicts a sensor cannot support. A reference check per unit at commissioning is planned and not done. |
| **Signing keys** | The system currently seals with a demonstration key published in its own source, and says so on every certificate. Mitigation: key generation is built; distributing keys to provincial depots is an operational task not yet performed. |
| **Sensor ingest security** | Readings arrive over HTTP. Mitigation: MQTT over TLS with per-device credentials is supported and the bridge refuses public brokers, but a full device identity scheme is designed and not implemented. |
| **Regulatory pathway** | Not yet determined whether this is classified as a medical device accessory by SAHPRA. It makes no clinical decision about a patient, which suggests it is not, but this needs a formal opinion. |
| **Scale** | Tested at district scale. National scale, roughly 385 million readings a year, would need the PostgreSQL deployment described above. The schema supports it; it has not been run at that volume. |
| **Adoption** | The most under-tested risk. The system is designed for a nurse with thirty seconds, not a data analyst, but that has not been tested with real users in a real clinic. |

---

## 6. The roadmap from simulation to real deployment

**Step 1, one afternoon: one fridge, one logger.** Put a logger in a real clinic
fridge, unplug it, record for three hours, submit the curve. This converts the
thermal model from indicative to measured and turns two SKIPPED validation
checks into real results. Highest value per hour of any remaining work.

**Step 2, two weeks: one node, one clinic.** One microcontroller and probe
reporting continuously from one real fridge. Produces real predictions scored
against real outcomes, which is the difference between "our model is principled"
and "our model is measurably accurate to within X degrees".

**Step 3, three months: one district.** Ten to twenty fridges across several
facilities, with the provincial depot holding the signing keys. Tests the parts
simulation cannot: whether staff use it, whether the priority ordering matches
what an experienced pharmacist would do, whether the certificates are accepted
as evidence.

**Step 4: provincial.** The PostgreSQL deployment, integration with the
provincial stock system, and a formal regulatory position.

**What would make us stop or change course:** if the measured decay constants
from step 1 differ from the indicative ones by more than roughly a factor of
two, the margins this system reports are not usable and the model needs
rebuilding before anything is deployed. That is a real possibility and it is why
step 1 comes first.

---

## How to verify these claims yourself

Every statement above can be checked against the running system.

```powershell
uv run coldproof-build --report provenance
```

Shows how many readings came from hardware and how many from simulation. On the
demonstration instance, all of them are simulated, and the report says so.

```powershell
uv run coldproof-build --check-keys
```

Reports which credentials are configured, whether they work, and warns that the
custody signing key is the demonstration one.

The Digital Twins tab shows each fridge model's calibration status. On the
demonstration instance every one reads `synthetic_only`.

The validation report at `data/09_reporting/validation_report.md` lists every
check with its result, including the two that are SKIPPED and what each of them
does not demonstrate.
