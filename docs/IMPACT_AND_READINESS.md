# Market, impact and implementation readiness

Written against sections 4.4 and 6 of the Pre-Application Guidelines.

---

## Target market and end users

**Immediate market:** the South African Expanded Programme on Immunisation.
Roughly 3,500 public health facilities, each holding one or more vaccine
refrigerators, plus provincial and district depots and the vehicles between
them.

**Buyer:** a provincial Department of Health cold chain or pharmaceutical
services unit. Not the individual clinic, which has no procurement budget for
this.

**Users:** as set out in [PRODUCT_DESCRIPTION.md](PRODUCT_DESCRIPTION.md)
section 5. The nurse at the fridge, the district pharmacist moving stock, the
quality manager who needs proof.

**Adjacent markets, in rough order of closeness:**

1. Other temperature-sensitive medicines in the same facilities: insulin,
   oxytocin, some antibiotics. Same hardware, same system, different product
   constants, which are configuration rather than code.
2. Blood services. A product profile for whole blood and red cells is already
   in the catalogue.
3. Private pharmacy chains and wholesalers, who have a commercial rather than a
   public health incentive and can pay more.
4. SADC neighbours with similar infrastructure and similar constraints.

We are not pursuing the global cold chain logistics market. That market is
served by well-capitalised incumbents selling to organisations with reliable
power and connectivity, which is the opposite of the case this is designed for.

---

## Anticipated impact

Stated as what would need to be measured, not as claims we have already proved.

### Health outcomes

The mechanism is direct: fewer doses lost, and fewer children given stock that
looks fine and is not. The second is the one that matters clinically and the one
nobody currently measures, because a child who received a spoiled dose presents
as vaccinated.

**What we would measure in a pilot:** doses discarded per facility per quarter
before and after; the number of excursions detected before stock was lost versus
after; and the number of freeze events detected at all, since freezing is
currently close to invisible.

### Access

The system is designed to work where monitoring currently does not: facilities
with unreliable power, unreliable connectivity and no technical support. Those
are the facilities with the highest wastage and the least visibility. Improving
cold chain integrity there improves the reliability of the immunisation service
the surrounding community actually receives.

### Cost

Per appliance, the dominant cost is the probe, roughly R400 to R800. There is no
per-seat licence, no cloud subscription and no proprietary hardware. A district
of fifty appliances is a hardware cost in the order of R40,000 plus one ordinary
computer.

Against that: a single ice-lined refrigerator's worth of spoiled vaccine
typically exceeds the cost of instrumenting the entire facility. The economic
case does not depend on an optimistic wastage reduction figure, which is why we
are not quoting one.

### System-level benefits

- Stock decisions become auditable, which changes what a provincial office can
  ask for and what a clinic can demonstrate.
- Maintenance becomes predictive: an appliance whose warming rate is drifting is
  flagged before it fails.
- Stock redistribution can be planned on evidence rather than on a phone call.

### Social impact in resource-limited settings

The design bias is consistent and deliberate: cheap hardware, offline
operation, one file for a database, and an interface a busy nurse can read in
thirty seconds. Every one of those choices costs something in sophistication and
buys something in the facilities that need it most.

---

## Operational and implementation readiness

The Guidelines note that for Category A the focus is technical feasibility,
validation progress and future development plans. We answer in those terms.

### Technical feasibility

Demonstrated. The system runs end to end: ingest, prediction, learning,
planning, custody record and self-validation, with 400 automated tests and an
interface harness that exercises every control. The architecture is deliberately
boring, which is a feasibility argument: SQLite rather than a database server,
one process rather than a cluster, HTTP and MQTT rather than a proprietary
protocol.

### Validation progress

See [SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md) for the full position.
In summary: the science and the software are tested; the thermal model has not
been validated against a physical appliance; and the machinery to do that
validation is built, running, and currently scoring predictions about simulated
appliances.

### Development plan

The four-step roadmap is in
[SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md) section 6, with a stated
condition under which we would stop and rebuild the model rather than proceed.

### Scaling

| Scale | Deployment | Status |
|---|---|---|
| One facility, 1 to 5 appliances | One computer, SQLite | Runs today |
| One district, 10 to 50 appliances | One computer, SQLite. Roughly 14,400 readings a day, which SQLite handles without noticing. | Runs today |
| One province, hundreds of appliances | Same schema on PostgreSQL, clinics syncing when connected | Schema supports it. Not run at this volume. |
| National, roughly 385 million readings a year | PostgreSQL with monthly partitioning or TimescaleDB | Designed for. Not built. |

The scaling story is credible specifically because the data model is plain SQL
with no extensions, so it is the same schema at every level rather than a
rewrite at each step.

### Health system integration

The custody record already emits a stock disposition event shaped as a generic
stock adjustment message, with the evidence hash attached, intended for mapping
to the Stock Visibility System or RxSolution at integration time. That mapping
is specified and not implemented, because it requires access to a provincial
instance.

### Partnerships required

Stated as gaps rather than as arrangements.

- A provincial Department of Health willing to host a district pilot. Not yet
  secured. This is the critical path item.
- A hardware assembly partner for the probe nodes at district volume.
- A regulatory opinion on whether SAHPRA classifies this as a medical device
  accessory. The system makes no clinical decision about a patient, which
  suggests not, but an opinion is needed rather than an assumption.

### Commercialisation

No revenue, no customers, no letters of intent. The intended model is a per-site
support and maintenance agreement with a province rather than a per-seat
licence, because a per-seat licence in a clinic is a barrier to the exact
adoption the system needs.

The honest statement of where this is: it is a working prototype seeking a pilot
site, not a product seeking customers.

---

## Sustainability

The system's running costs are close to zero by design: no cloud, no
subscriptions, no per-message fees. That matters because the failure mode for
health technology in resource-limited settings is not usually the initial
deployment, it is the second year, when a subscription lapses or a funded pilot
ends and the system quietly stops working.

A deployment of this system that loses its funding keeps running. That is a
deliberate property, not an accident of being early.
