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
   constants, which are configuration and not code.
2. Blood services. We already have a product profile for whole blood and red
   cells in the catalogue.
3. Private pharmacy chains and wholesalers, who have a commercial incentive as
   well as a public health one and can pay more.
4. SADC neighbours with similar infrastructure and similar constraints.

We are not chasing the global cold chain logistics market. Well-capitalised
incumbents already serve it, selling to organisations with reliable power and
connectivity, which is the opposite of the case we designed for.

---

## Anticipated impact

Stated as what we would have to measure, not as claims we have already proved.

### Health outcomes

The mechanism is direct: fewer doses lost, and fewer children given stock that
looks fine and is not. The second one matters clinically and nobody currently
measures it, because a child who received a spoiled dose presents as vaccinated.

**What we would measure in a pilot:** doses discarded per facility per quarter
before and after; how many excursions were caught before stock was lost against
how many after; and how many freeze events were detected at all, since freezing
is close to invisible today.

### Access

We designed this to work where monitoring currently does not: facilities with
unreliable power, unreliable connectivity and no technical support. Those are
the facilities with the highest wastage and the least visibility. Improving cold
chain integrity there improves the immunisation service the surrounding
community actually receives.

### Cost

Per appliance, the probe dominates, at roughly R400 to R800. There is no
per-seat licence, no cloud subscription and no proprietary hardware. A district
of fifty appliances is a hardware cost around R40,000 plus one ordinary
computer.

Against that: one ice-lined refrigerator's worth of spoiled vaccine usually
costs more than instrumenting the whole facility. Our economic case does not
rest on an optimistic wastage reduction figure, which is why we are not quoting
one.

### System-level benefits

- Stock decisions become auditable, which changes what a provincial office can
  ask for and what a clinic can demonstrate.
- Maintenance becomes predictive. We flag an appliance whose warming rate is
  drifting before it fails.
- Stock redistribution can be planned on evidence instead of a phone call.

### Social impact in resource-limited settings

Our design bias is consistent and deliberate: cheap hardware, offline operation,
one file for a database, and an interface a busy nurse can read in thirty
seconds. Every one of those choices costs us something in sophistication and
buys something in the facilities that need it most.

---

## Operational and implementation readiness

The Guidelines note that for Category A the focus is technical feasibility,
validation progress and future development plans. We answer in those terms.

### Technical feasibility

Demonstrated. The system runs end to end: ingest, prediction, learning,
planning, custody record and self-validation, behind a signed-in, role-based
web platform, with 777 automated tests that include every platform page for
every role. Our architecture is deliberately boring, and that is itself a
feasibility argument: SQLite and not a database server, two local processes on
one computer and not a cluster, HTTP and MQTT and not a proprietary protocol.

### Validation progress

See [SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md) for the full position.
In short: the science and the software are tested, the thermal model has not
been validated against a physical appliance, and the machinery to do that
validation is built, running, and currently scoring predictions about simulated
appliances.

### Development plan

Our four-step roadmap is in
[SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md) section 6, including the
condition under which we would stop and rebuild the model instead of pressing
on.

### Scaling

| Scale | Deployment | Status |
|---|---|---|
| One facility, 1 to 5 appliances | One computer, SQLite | Runs today |
| One district, 10 to 50 appliances | One computer, SQLite. Roughly 14,400 readings a day, which SQLite handles without noticing. | Runs today |
| One province, hundreds of appliances | Same schema on PostgreSQL, clinics syncing when connected | Schema supports it. Not run at this volume. |
| National, roughly 385 million readings a year | PostgreSQL with monthly partitioning or TimescaleDB | Designed for. Not built. |

Our scaling story is credible because the data model is plain SQL with no
extensions. It is the same schema at every level, not a rewrite at each step.

### Health system integration

Our custody record already emits a stock disposition event shaped as a generic
stock adjustment message, with the evidence hash attached, ready to map to the
Stock Visibility System or RxSolution. That mapping is specified and not
implemented, because implementing it needs access to a provincial instance.

### Partnerships required

Stated as gaps, not as arrangements.

- A provincial Department of Health willing to host a district pilot. Not yet
  secured. This is our critical path item.
- A hardware assembly partner for the probe nodes at district volume.
- A regulatory opinion on whether SAHPRA classifies this as a medical device
  accessory. We make no clinical decision about a patient, which suggests not,
  but we need an opinion and not an assumption.

### Commercialisation

No revenue, no customers, no letters of intent. We intend a per-site support and
maintenance agreement with a province, not a per-seat licence, because a
per-seat licence in a clinic is a barrier to the exact adoption we need.

Where this honestly sits: a working prototype looking for a pilot site, not a
product looking for customers.

---

## Sustainability

Our running costs are close to zero by design. No cloud, no subscriptions, no
per-message fees. That matters because the failure mode for health technology in
resource-limited settings is usually not the initial deployment. It is the
second year, when a subscription lapses or a funded pilot ends and the system
quietly stops working.

A deployment of ours that loses its funding keeps running. We built that in on
purpose.
