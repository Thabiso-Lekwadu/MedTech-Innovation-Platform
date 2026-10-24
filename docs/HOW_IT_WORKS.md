# ColdProof SA, how it works, and how to use it

> **Note, 24 September 2026.** This walkthrough was first written for the
> Streamlit console, which has since been retired and removed. The same screens
> now live in the signed-in web platform (`docs/PLATFORM.md`, section 3a maps
> each one), with one exception: the live vehicle panel was removed on request.
> The AI Advisory tab is back, with deterministic "What to do now" steps and
> action requests. The science, the numbers and the reasoning below are
> unchanged. To start the system, follow `docs/RUN_ORDER.md` or Part 6 below.
>
> **Note, October 2026.** The transformer language model has been removed. The
> tab described in section 6 is now called **Guidance** and its briefing is
> always the written template. A machine-learning model that predicts which
> appliance will break down, and when, has been added beside the digital twin:
> see `docs/ML_BREAKDOWN_MODEL.md`.

**Written for someone who knows nothing about vaccines, refrigeration or
software.** We assume no prior knowledge. We explain every technical term the
first time it appears, and there is a glossary at the end.

If you read nothing else, read Part 1. It is four pages and it carries the whole
argument.

---

## Contents

1. [The problem, in plain words](#part-1--the-problem-in-plain-words)
2. [What our system actually does](#part-2--what-our-system-actually-does)
3. [The science, without the mathematics](#part-3--the-science-without-the-mathematics)
4. [The screens, one by one](#part-4--the-screens-one-by-one)
5. [Every number on the screen, explained](#part-5--every-number-on-the-screen-explained)
6. [How to run it](#part-6--how-to-run-it)
7. [How the parts fit together](#part-7--how-the-parts-fit-together)
8. [What is real and what is simulated](#part-8--what-is-real-and-what-is-simulated)
9. [What our system does NOT do](#part-9--what-our-system-does-not-do)
10. [Glossary](#part-10--glossary)

---

## Part 1, The problem, in plain words

### Vaccines are fragile in a way that does not look like fragility

A vaccine is a biological product. Most of the ones given to children in South
Africa have to be kept between **2 °C and 8 °C**, roughly the temperature of a
domestic fridge, from the factory to the child's arm. That chain of fridges,
cold boxes and vans is called the **cold chain**.

Two different things can ruin a vaccine, and they are not mirror images of each
other. Understanding the difference is most of what our system is about.

**Too hot is a budget.** Heat damages a vaccine gradually. An hour at 20 °C does
a certain amount of harm; a week at 10 °C does a comparable amount. The damage
accumulates and never reverses, but no single moment destroys the vaccine. You
can think of it as a fuel tank that only ever empties.

**Too cold is a cliff.** Many vaccines, the hexavalent given at six weeks, the
pneumococcal vaccine, hepatitis B, contain an aluminium **adjuvant**, a
substance that makes the immune system respond more strongly. If the vaccine
freezes even once, that adjuvant clumps together and never re-disperses. The
vaccine is destroyed. Not weakened: destroyed. Thawing it does not help.

### Why nobody notices

Most vials carry a **vaccine vial monitor**, a small printed square on the
label that darkens as the vial accumulates heat. It is a genuinely clever,
cheap, battery-free device, and it works.

**It only responds to heat.** A vial that has been frozen solid and thawed
looks exactly like a vial that has never left the fridge. The liquid is clear.
The monitor square is pale. The label is intact. A nurse has no way to know, and
the vaccine is administered to a child who receives no protection from it.

That is the gap we built this to close.

### Is freezing actually common?

Yes, and by a wide margin more common than most people expect.

A systematic review published in *Vaccine* in 2007 found that between **14% and
35%** of refrigerators or transport shipments had exposed vaccine to freezing
temperatures, and that in studies following vaccine through *every* stage of
distribution, **75% to 100% of shipments** were exposed to freezing at least
once.[^matthias]

A follow-up review ten years later found the problem had not improved. Exposure
to below-recommended temperatures during **storage** was **33% in wealthier
countries and 37.1% in lower-income countries**; during **shipment** it was 38%
and 19.3% respectively.[^hanson]

### Is this a real problem in South Africa specifically?

Yes. A study of COVID-19 vaccine wastage across public and private facilities in
KwaZulu-Natal, the province our demonstration is built around, found
that **cold chain failure accounted for 47% of private-sector Janssen vaccine
wastage and 38% of public-sector Janssen wastage**. For the Pfizer vaccine it
was 15% of private-sector wastage and 2% of public-sector wastage.[^manickum]

Those percentages are shares *of wastage*, not of all stock, and they rest on
modest sample sizes, so read the study as indicative and not definitive, a
point its own published commentary makes.[^comment] But the
direction is unambiguous: in this province, cold chain failure is one of the
largest identified causes of vaccine being thrown away.

### What about load shedding?

This is worth being precise about, because the situation has changed and an
out-of-date claim is easy for anyone to check.

**National load shedding has not been implemented in South Africa since 16 May
2025.** Eskom reported 441 consecutive days without it as at 31 July 2026.[^eskom441]
Grid-scale generation shortfall is no longer the main threat to a clinic fridge,
and any project that still frames itself around load shedding is describing a
world that has moved on.

What has *not* gone away:

- **Load reduction.** A different practice: Eskom cuts supply to specific
  overloaded distribution networks, mostly in dense residential areas, to stop
  transformers being destroyed by illegal connections. It still affects roughly
  **7% of Eskom's 7.2 million customers**, down from a peak of 23.5%. **KwaZulu-
  Natal, Gauteng and the Eastern Cape are the only three provinces where it is
  still in force.**[^eskomLR]
- **Municipal maintenance and local distribution faults**, which are unplanned
  and can last far longer than anyone predicts.
- **The appliance simply failing**, a compressor, a door seal, a thermostat.
  No amount of grid stability fixes that.

So we do not model "load shedding". We model **an interruption of cooling**,
from any cause, and we treat the cause as information about how long the
interruption is likely to last. That framing survives the grid improving,
which the load-shedding framing does not.

---

## Part 2, What our system actually does

### The one-sentence version

It watches the fridges that hold vaccines, learns how each individual fridge
behaves, and tells you **how many minutes you have** before the vaccine inside a
particular fridge is at risk, before it happens, not after.

### Why "how many minutes" is the hard part

A temperature alarm tells you the fridge is at 9 °C. That is useful and it is
also too late: the vaccine is already out of specification and the alarm cannot
tell you what to do.

The question a person standing in a clinic during a power cut actually has is
different: *"I have one cool box and three fridges. Which one do I empty
first?"*

Answering that needs a prediction, and a prediction needs to know **how fast
this particular fridge warms up**. And here is the thing that makes the whole
product possible:

> **Two fridges in the same room, on the same power supply, in the same power
> cut, warm up at completely different rates, and nobody currently measures
> it.**

A well-packed ice-lined refrigerator holds for the better part of a day. An
identical-looking domestic fridge, half empty with a perished door seal, is out
of specification in twenty minutes. Same room. Same outage. Opposite advice.

We measure that difference, per appliance, and keep measuring it.

### The five things it does

1. **Watches**, collects temperature readings from probes in fridges and cool
   boxes, and records every one permanently with where it came from.
2. **Learns**, works out each appliance's individual warming rate from its own
   history, automatically, without anyone running a test.
3. **Predicts**, says how long each appliance has, with an honest range around
   the answer instead of a falsely precise number.
4. **Ranks**, puts the whole estate in the order you should deal with it.
5. **Plans**, for vaccines being moved between facilities, works out which day
   and which hour to send the van, using the weather forecast.

And a sixth thing, which is unusual and which matters for credibility:

6. **Checks itself.** We write every prediction down *before* the outcome is
   known, and score it against what actually happened afterwards. So we can
   tell you how accurate we have been instead of asking you to take our word
   for it.

---

## Part 3, The science, without the mathematics

Four ideas. None of them requires mathematics to understand, and each one is
doing real work.

### Idea 1: Things cool and warm at a rate proportional to the difference

Put a cold drink in a warm room. It warms quickly at first, then more slowly as
it approaches room temperature. This is **Newton's law of cooling**, and it has
been understood since 1701.

The rate is captured by a single number, written **k**, in units of "per hour".
A small `k` means slow warming; a large `k` means fast. In our system:

| Appliance | Typical `k` | What it means |
|---|---|---|
| Ice-lined refrigerator, full, sealed | 0.10 – 0.25 | Holds for many hours |
| Domestic fridge, full, good seal | 0.40 – 0.90 | Holds for a couple of hours |
| Domestic fridge, near-empty or bad seal | 1.20 – 2.50 | Minutes, not hours |
| Cool box with the ice used up | 3.00+ | Essentially unprotected |

**`k` is the number this entire product is built on.** It is a property of the
individual physical appliance, its insulation, how full it is, the state of its
door seal, and it changes slowly over time as the appliance ages.

### Idea 2: Ice buys time at no temperature cost

Newton's law alone gets one thing badly wrong. An ice-lined refrigerator, or a
cool box packed with frozen ice packs, does *not* start warming immediately. It
holds nearly constant temperature while the ice melts, because melting ice
absorbs a large amount of heat without getting any warmer itself. This is called
**latent heat**, and the resulting delay is the **holdover time**.

The World Health Organization rates ice-lined refrigerators by holdover time
precisely because of this. A model using Newton's law alone would underestimate
how long such a fridge lasts by roughly a factor of ten.

So we model the holdover first, then the Newtonian warming afterwards. And we
scale the holdover by how hard the outside temperature is pushing: the
same cool box that lasts most of a day in a 15 °C store is exhausted in a few
hours at 40 °C, because ice melts faster when the temperature difference driving
heat inwards is larger.

**How long the ice lasts is learned, not assumed** (since October 2026). A
fridge's temperature looks the same whether its compressor is running or its
ice is quietly melting, so the reserve cannot be read from temperature alone.
A probe node or room sensor with a **mains-power signal** says when cooling
stopped. Every power cut then measures the reserve: the time from power-off to
the moment the load starts to warm. A cut that ends before the warming begins
still counts, as proof that the reserve is *at least* that long. The estimate
carries its own uncertainty, and the conservative margin uses its short end.

> **Why the transport side scales too.** Our transport model used to assume a
> flat six-hour holdover at *every* outside temperature, which made a van whose
> refrigeration failed on the hottest afternoon of the year look no worse off
> than one that failed at dawn. It now scales by the temperature difference,
> the way the fridge model always did.

### Idea 2b: It is the room that matters, not the weather

Everything above depends on the temperature of the air **around** the
appliance. Until October 2026 that came from the outdoor weather at the clinic's
coordinates, and indoors can be 5–10 °C away from outdoors. A **room sensor**
(or a second probe outside the cabinet) now measures it, and every warming
curve is fitted against the room temperature measured while it happened. The
weather is the fallback, and every screen says when it is being used
("outdoor weather, no room sensor").

### Idea 3: The appliance teaches us about itself

You could measure `k` by unplugging a fridge with a data logger inside and
watching it warm up. That is a **holdover test**, and it works.

But nobody has time to do that for every fridge in a district, repeatedly,
forever. And `k` changes, a door seal perishes over months.

So we do something better. **Every power cut, every long door-opening, every
defrost cycle is the appliance measuring its own `k` for free.** Those events
are already in the temperature record and nobody was collecting them. We find
each warming episode automatically and fit `k` to it.

Two properties make this trustworthy and not merely clever:

- **It folds evidence in; it does not overwrite.** One warming curve is a noisy
  look at a quantity that also drifts. A new measurement moves the estimate in
  proportion to how well the appliance was already known, a technique called a
  **Kalman filter**. A single odd afternoon cannot throw the estimate.
- **A rising `k` is itself a product.** An appliance whose fitted `k` climbs
  over months has a degrading door seal. We see that *before* it causes a
  spoiled batch. That is preventive maintenance hiding inside a monitoring
  tool.

### Idea 4: Heat damage is chemistry, and chemistry has a known rate law

How much does an hour at 20 °C actually cost a vaccine? Chemical degradation
speeds up with temperature in a well-characterised way, the **Arrhenius
relationship**, standard in pharmaceutical stability science.

That lets us do two useful things:

- **Mean Kinetic Temperature (MKT)**, a single temperature that would have done
  the same total damage as the whole real temperature history. It is always
  higher than the plain average, because the hot excursions count for more than
  their share of the time. MKT is the standard used in pharmaceutical
  regulation.
- **Heat budget**, how much of this product's total heat tolerance has been
  used up, as a percentage. We calibrate against the WHO vial monitor
  categories: **VVM2** means the monitor reaches its discard point after
  2 days at a constant 37 °C, **VVM30** after 30 days.

That last number explains why a mixed load is difficult. **Oral polio vaccine is
VVM2. Hepatitis B is VVM30.** The same journey costs the polio vaccine roughly
fifteen times as much of its budget. A van carrying both is only as safe as the
polio vaccine in it.

#### The two activation energies, and why they are different

An Arrhenius calculation needs an activation energy, and we now use **two**,
because the two calculations are answering different questions.

**Mean kinetic temperature** keeps the ICH / USP <1079> convention, 83.1 kJ/mol.
That figure is a regulatory convention, not a measurement of any one vaccine, and
the point of MKT is that everyone computes it the same way.

**The heat budget** uses the kinetics of the vial monitor it is modelling. The
WHO PQS specification (WHO/PQS/E006/IN05.4, Table 1a) gives each VVM category
**two** end points, not one, and two points fix an activation energy:

| Category | End point 1 | End point 2 | Implied activation energy |
|---|---|---|---|
| VVM30 | 30 days at 37 °C | 193 days at 25 °C | about 119 kJ/mol |
| VVM2 | 2 days at 37 °C | 225 days at 5 °C | about 106 kJ/mol |

This was a real correction, and it is worth stating what it fixed. Using the MKT
convention for the budget made the budget burn too fast below 37 °C: it reached
the VVM30 discard end point after **110 days at 25 °C** where the specification
says **193**. The system was therefore condemning stock the dot on the vial would
still have called usable, and a system that disagrees with the indicator sitting
on the vial is the one that gets ignored.

MKT keeps the convention because it is a convention. The budget follows the
specification because it is modelling a specific physical object.

### And the asymmetry, once more

For freezing, there is no budget. There is a threshold, it is crossed in one
event, and the damage is total. So we treat the two completely
differently, and says so wherever it reports them.

Freezing trips on an **unbroken run** below the freeze point: fifteen continuous
minutes at or below -0.5 °C. Not fifteen minutes added up over a lifetime. The
freeze point sits slightly below 0 °C because a vaccine formulation is a salt
solution and not pure water, and the dwell is there so a single noisy sample does
not condemn a batch. The run resets the moment the temperature comes back up,
which is the honest reading of the physics: what ruins an adjuvanted vaccine is
actually freezing, and brief dips that never froze anything should not add up
into a verdict.

**There is no single "spoiling temperature" for a vaccine.** Asking for one is
like asking at what speed a car runs out of fuel. The 8 °C upper limit is a
regulatory boundary, not a destruction point.

### Idea 5: The fridge is not the stock, and the stock is not one thing

Everything above answers a question about the **appliance**: how fast does this
unit warm, how long until its air crosses a limit. The verdict a nurse acts on is
about the **vials**. Those are not the same question, and joining them badly is
how a system starts lying quietly.

#### Each delivery is its own batch

A fridge is not one pool of stock. Each delivery into an appliance is its own
**batch** (`src/coldproof_sa/lib/stock.py`), carrying its product, its doses and
vials, its lot, its expiry, its packaging, the moment it went in, and the moment
and the reason it came out. A temperature reading counts **only** for the batches
that were in the fridge at that moment.

That is not a refinement, it is a correction. The version before this held one
pooled exposure per appliance, which treats everything that has ever been in the
fridge as one load with one history. The consequence was indefensible: a nurse
who removed damaged vials and put a fresh delivery in was handed a fresh delivery
that had inherited the old stock's heat dose. Restarting did not help, because
the pooled history was rebuilt from the stored readings, so even a deliberate
manual reset did not survive. Now fresh stock starts fresh, and the batch that
was thrown out keeps its own record of why.

Exposure is **never stored**. It is rebuilt from the readings at start-up,
starting from whatever history the batch carried in with it. Storing it as well
would give two records of the same thing, and the one worth trusting is the one
you can recompute.

#### From the air to the vial, in three explicit links

1. **Air to vial, a thermal lag.** A probe measures air, or a buffered bottle. A
   vial inside a carton warms later and cools later. We model that first order,
   with a time constant chosen by packaging: 0 h for `as_probe` (a buffered
   probe is already reading something close to the product), 0.25 h for loose
   vials in a basket, 0.75 h for vials in their carton, 2 h for a closed box of
   cartons. **These are indicative engineering estimates, not measurements**,
   and they are labelled as such everywhere they appear.
2. **Temperature to rate, Arrhenius.** The vial's temperature becomes an ageing
   speed, quoted against 5 °C so "three times as fast" means three times as fast
   as a fridge doing its job, and a rate of heat-budget burn, quoted against the
   37 °C reference the VVM category is defined at.
3. **Fridge forecast to batch forecast.** The appliance's own thermal model, its
   learned decay constant and its ice reserve, projects the air through an
   outage. Every batch is then aged along that same curve **from its own current
   state**. A fresh batch and a half-spent batch in the same fridge get different
   answers, because the fridge warms them identically and they started from
   different places.

#### The conservative rule

Each batch carries two exposures: one integrated from the probe **as measured**,
one integrated from the lagged vial temperature. **The verdict is always the
worse of the two**, and freezing is judged on both.

That rule exists because of point 1. The lag constants are estimates, so the lag
is allowed to explain and to forecast, and is never allowed to make stock look
better than the probe says it is. During a warm-up the probe reads hotter than
the vials, so the probe governs. During a slow recovery the vials stay warm after
the air has cooled, and the vial figure can govern. A probe dipping below the
freeze point is never argued away by a carton.

#### One fridge, several products

An appliance is commissioned to hold a **list** of products, because a clinic
fridge holds several at once. The **tightest storage window among the stock
actually inside** governs the unit. An empty unit falls back to the products it
is commissioned for, which is the only thing it can do and is stated as such.

---

## Part 4, The screens, one by one

The platform has twelve tabs, and each person sees only the tabs their role
allows:

| Role | Tabs |
|---|---|
| Clinical User | Cold Chain Monitor, Guidance, Action Requests (their own requests) |
| Manager | The above, plus approving action requests, Interruption Simulator, Dispatch & Routing, Weather & Ambient |
| Administrator | Everything, including Digital Twins, Validation, Audit Trail, System, Data and Users |

Some actions inside a tab need more than the tab: for example, only a Manager or
Administrator registers or decommissions an appliance, and only an Administrator
purges one or drives the simulated feed. `docs/PLATFORM.md`, section 3, has the
full matrix. The seven tabs that carry the cold chain work are described below,
followed by the tabs that run the platform itself.

### 1. 🌡️ Cold Chain Monitor, *what is happening now*

**The question it answers:** which appliance should I deal with first?

This is the screen a pharmacist or a cold chain officer leaves open. It updates
by itself every five seconds without the page flickering or losing your place.

At the top is a banner. If anything needs action it is red and names the single
appliance to go to first. If nothing does, it says so.

Below that, **the appliances are listed in the order you should deal with
them**, and the order re-sorts itself as conditions change. Each appliance
carries a coloured tag:

| Tag | Meaning |
|---|---|
| 🛑 **Act now** | Already damaged, or minutes from a limit |
| ⚠️ **At risk** | Outside a limit, or within about 90 minutes of one |
| ◐ **Watch** | Not in trouble, but not trustworthy either, a stale feed, no probe, or a qualified verdict |
| ✔ **Nominal** | In specification, reporting, and modelled |

**Why tiers and not a score.** A weighted score would let a large quantity of
comfortable stock outrank a small quantity in danger, six thousand doses
sitting at 5 °C floating above a hundred doses twelve minutes from a limit. The
ordering is therefore strictly by tier first, then by least time remaining, then
by most doses. Every appliance shows *why* it sits where it does, so you can
argue with the order instead of just obeying it.

You can switch to **order by facility** for a stock-take view.

**An appliance with no probe is not shown as healthy.** It is placed in *Watch*
and labelled "modelled, not measured". Not being able to see something is a
finding, not a clean bill of health.

**The estate starts empty.** On a fresh install nothing is registered until
somebody registers it, and the monitor says so. That is deliberate: an earlier
version silently mirrored the offline pipeline's asset register into the live
estate, which filled the screen with units nobody had installed. Press **Load
demonstration estate** to register seven example appliances across five real
facilities, holding no stock, or register your own.

At the bottom are the panels.

**Live feed** starts and stops the built-in simulated estate, in real time, and
is covered in Part 6.

**Stock in and out** is where stock moves. Pick an appliance, a product it is
commissioned for, a count of vials or doses, a lot, an expiry and how it is
packed, and that delivery becomes a batch. Record the same product and lot again
and that batch grows. Take stock out and it shrinks, or goes, with one of `used`,
`discarded`, `transferred`, `returned` or `correction` attached. Nothing is
deleted, so a batch discarded in March is still readable in June.

**Register or update an appliance** describes **the appliance and nothing else**:
its facility (searched against the real 1,800-facility list instead of accepting
typed text), asset id, description, type, the products it **may** hold as a
multi-select, its own alarm band, setpoint, decay constant, latent reserve and
probe. Re-registering an existing appliance updates it and keeps its reading
history.

It no longer asks for a dose count. Stock is a movement with a date, a reason and
a history of its own, and putting a number on the appliance record made it a
property of the fridge, which it is not.

**Decommission or delete an appliance** is the other half, and it was missing.
An estate you can only ever add to fills up with units that were sold, scrapped,
moved to a facility this instance does not cover, or typed in wrong the first
time, and every one of them keeps a card, keeps a place in the priority
ranking, and keeps offering its stock to Dispatch. The screen whose whole job is
to say what to deal with next fills with appliances that do not exist.

Removal is two things, and keeping them apart matters:

- **Decommission** takes the appliance out of the live estate and **destroys
  nothing**. Every reading, calibration and forecast it ever produced stays, so
  the custody record of a batch that sat in that fridge is still answerable
  years later. It is reversible: restoring it replays the stored readings, so
  its accumulated exposure and heat budget come back with it instead of
  starting from zero. This is the default, and it is what almost every real
  removal actually is.
- **Purge** destroys the record. It is for the mistyped registration with four
  simulated readings, not for a unit that has been in service. It makes you type
  the asset id back, it cannot be undone, and it tells you exactly what it
  destroyed, "288 readings, 1 calibration, 12 scored forecasts" is the sentence
  that makes you check you meant it.

Underneath, an **Out of service** list shows what has been retired, why, when,
and how many readings are still held for each, with a Restore button.

There used to be another form here, **Teach a twin from a holdover test**, and
it has been removed. It asked an operator to unplug an appliance with a logger
inside and paste the warming curve in by hand, which was the only way a twin
learned anything when it was written, and has not been since auto-calibration
was wired up. Every power cut, long door-open and defrost cycle already in an
appliance's telemetry is now detected and folded in automatically, with its
provenance attached. A second, manual path to the same calculation, sitting on
the busiest screen and asking for a deliberate outage, was not worth its space.
(`POST /v1/assets/fit` still exists for seeding a twin that has not yet had an
outage.)

### 2. ⚡ Interruption Simulator, *what would happen if*

**The question it answers:** if cooling stopped now, what happens, and in what
order should I act?

It runs against **the same appliances the monitor is watching**, same register,
same learned parameters, same stock.

You choose:

- **How long** the interruption is expected to last.
- **What caused it**, and this is not a label. The cause determines the *shape*
  of the duration: a published load-reduction window lasts its stated length
  almost exactly, while a distribution fault "expected to take about four hours"
  has a long tail, because a crew has to be dispatched and the fault found. A
  compressor failure is longer-tailed still, and cooling does not resume when
  the power does.
- **Conditions**, a preset such as *Heatwave (40 °C)* or *Busy clinic, door
  opened often*, which fills in the two controls below it. You can override
  them; the preset is a starting point, not a hidden adjustment.

Then it runs a **Monte Carlo simulation**: it plays the interruption out
thousands of times with slightly different durations, room temperatures,
starting temperatures and door-openings, and counts what fraction of those
futures ended badly. That is where the probabilities come from.

**One result will look wrong until it is explained, so it is explained on the
screen.** At the same stated duration, an unplanned fault can be *less likely*
to breach than a published window, and *much worse* when it does. That is not a
defect: half of all faults are restored sooner than the median, so fewer runs
cross the limit at all, but the ones that do run far longer and end far hotter.
Likelihood and severity are shown side by side for exactly this reason.

**The projection is per batch, not per fridge.** The appliance model gives the
air curve through the outage, and then every batch inside is aged along that same
curve from its own current state, giving each one its own minutes to review and
minutes to discard. That is why two batches in one fridge can come back with
different answers, and why crossing 8 °C is not the same as losing the stock:
heat damage is a budget, so a fresh batch can survive a breach that sends a
half-spent one to review.

### 3. 🧬 Digital Twins, *what we have learned*

**The question it answers:** do we actually know this appliance, or are we
guessing?

A **digital twin** here is a persistent model of one physical appliance: its
learned `k`, how uncertain that estimate is, its calibration history, and
whether it is drifting.

The important column is **uncertainty**. An appliance we have never learned
anything about returns a wide band and says so. One that has lived
through several real outages returns a narrow one. A prediction without its
uncertainty is not a prediction anyone should act on.

The tab also shows **what each appliance has taught itself**, the warming
episodes found automatically in its own stream, and whether each was accepted or
rejected (and why). "Why has this fridge not calibrated in six weeks?" is a
question this record can answer.

Each twin also shows its **latent reserve**, with its range, and whether it is
still the configured figure or has been measured from real power cuts.

**Calibrations from simulated data are marked permanently as such**, and can
never lengthen a safety margin. Simulated data may tighten a margin, which is
informative and safe; it may never loosen one.

### 4. 🚚 Dispatch & Routing, *moving vaccine between places*

**The question it answers:** what route, what load, and, most valuably, what
day and hour?

**It is linked to the monitor.** At the top, any appliance holding stock that
should be moved appears in priority order with a **Plan a move** button that
fills in the origin facility, the product and the dose count. No retyping.

**And it is not only an alarm queue.** Beneath that red panel, *Move stock from
any appliance* offers the whole estate in the same worst-first order. Most real
vaccine movements have nothing to do with a failing fridge: a depot pushing
routine stock out to clinics, a campaign that needs doses somewhere, emptying an
appliance before a service visit, redistributing before expiry. Restricting
dispatch to alarmed appliances quietly asserted that the only reason to move
vaccines is that something has gone wrong, and a planned move now costs the same
two clicks as an emergency one.

**Any facility can be the origin**, not only a depot. We used to filter origins
to ids beginning `DEP-` or `HOSP-`, so pressing *Plan a move* on a failing
**clinic** fridge set an origin the picker could not display and silently kept
whatever was selected before. The screen said it had been filled from a fridge
in KwaZulu-Natal, above a route starting at a depot in the Eastern Cape. Stock
moves out of clinics as often as into them, so the filter had to go.

**A consignment can hold several products.** A van does not carry one vaccine.
Four products in one cool box ride at the same temperature and have completely
different tolerances. Each is evaluated separately at those shared temperatures,
and **the consignment's verdict is set by whichever copes least well, named**,
so you know what is limiting the load. If the selected products do not share one
storage window, the screen says so.

**The road is now chosen for the vaccine.** It used to be chosen on a cost
carried over from a fish and seafood cold chain: travel time multiplied by a
per-road-class **surface roughness** figure. That is right for fish, a rough
road bruises a carcass, and meaningless for a vaccine, which loses potency to a
chemical reaction in temperature and time and does not care what the road
surface is like. The practical effect was a router that quietly preferred
motorways over the unclassified roads that are often the only mapped access to a
rural clinic, for a reason that does not exist.

The cost is now the heat the cargo actually accrues: time on each road,
multiplied by the reaction rate at the temperature the ambient there implies,
priced against *that product's own* heat budget. OPV reaches its heat endpoint
about fifteen times faster than a VVM30 product, so the same hot road is worth
detouring around for one and not the other. An expander under the map says what
the route was minimised for, against which budget, and how many samples the
ambient along the corridor was interpolated from.

The honest consequence, stated because it is a real finding: **for a properly
refrigerated van, the road barely matters.** The unit holds the cargo in
specification at any realistic South African ambient, so the safest road is the
fastest road and the cost correctly says so. Road choice starts to matter for a
passive cooler box, and only after its ice is spent. That is why the next
section is the one that pays.

**Two distances, and one check that needs no reference data.** The distance on
screen is the sum of the graph's own edge lengths. The line on the map is drawn
from the path's vertices, and it is thinned to keep the payload small, so the
two are never identical and both are reported. What they must never do is
disagree with arithmetic: a road between two points cannot be shorter than the
straight line between them, and we check every leg against that and say so on
screen when one fails.

It has fired, and the answer was in our own graph builder. It measured an edge
as the hop from the last map vertex inside one 150 m cluster cell to the first
vertex inside the next, which discards the road covered *within* a cell. On a
road drawn with a vertex every few dozen metres that hop is a few metres, so the
error is one-sided and worst on winding roads, which is exactly what a rural
clinic sits at the end of. Auckland Park to Manguzi came back as 446 km for a
leg whose straight line is 482 km. The builder now carries the distance across
each cell, and it puts a node on its cell's centre instead of on whichever map
vertex reached the cell first, which is what had the drawn line wandering and
measuring 612 km for the same leg. A graph built before the fix is recognised
and rebuilt, not trusted.

**Planning a future trip** is the part worth the most. Route choice moves the
peak cargo temperature by a fraction of a degree. **Departure timing moves it by
several.** You choose how many days ahead to consider, how fine the slots
should be, a working window (a 02:00 departure may be thermally perfect and
operationally impossible), and a condition, *as forecast*, *hotter than
forecast*, *refrigeration fails*, *three-hour delay*, *worst case*. We fetch an **hourly
weather forecast** for both ends of the route, average them hour by hour, and
rank every candidate departure slot.

There is a **compare every condition** button. If the recommended departure
changes between conditions, the plan is fragile and the contingency needs
stating before the van leaves, not after.

The map draws the road the optimiser chose, coloured by the cargo temperature
predicted at each point, and it carries **nothing on top of itself** but the
readout for the vehicle and the playback control. **Hover the line** and it tells
you which road you are on, the cargo temperature predicted there, which side of
the product's window that falls on, and how far along the route you are.

That hover replaced two permanent panels: a numbered list of every road on the
route, and a colour key for the temperature scale. Both sat over a national map
for the whole session answering a question nobody was asking at that moment, in
the one place where the answer costs you the view. The ordered itinerary, the
thing you hand to a driver, is still there, in a collapsed panel beneath the
map, with the percentage of the route that matched a named road.

A route with no road path is drawn dashed and red and labelled an estimate, a
straight line drawn like a road is how an estimate starts being read as a
measurement.

**Proof of cold, the custody record.** Under the trip you have just evaluated
is the feature this project is *about*, and until now it could not be reached
from the interface at all: it existed as four API endpoints and nothing else.

A consignment gets an append-only chain. Each entry carries the digest of the
one before it, so altering or removing any historical entry invalidates every
entry after it. Sealing signs the chain head with the depot's key, which is what
makes the record *attributable* as well as tamper-evident, and emits a
stock-disposition event for the provincial system with the evidence hash
attached, so "discard" becomes an auditable decision and not a line on a tally
sheet.

Four things about it are worth knowing:

- **It takes two signatures, not one.** A sealed certificate is `provisional`:
  the depot has signed, nobody has confirmed receiving the stock, and the
  verdict is withheld. The receiving facility countersigns on delivery with its
  own key, over the depot's signature, and the record becomes `final` with the
  verdict shown. We withhold it instead of printing it with a caveat because the
  verdict is what people act on and the caveat is what people skip, and a page
  saying stock is safe to use, produced before anybody received it, could be
  issued without a delivery having happened. Nothing is encrypted: a record that
  becomes unreadable when a key is lost is worse than one anybody can read and
  nobody can forge, and a clinic holding the only key that opens a certificate
  could refuse to open it.

  Only the facility the consignment was addressed to can confirm it, only with
  that facility's key, and only once. A chain is sealed once too, so an issued
  certificate can never be replaced by a second seal. The seal is also checked
  against the entries the certificate carries, so a copy whose visible facts
  were edited cannot keep a valid signature.

- **It survives a restart.** We store chains and certificates in the database.
  They used to live in the API process's memory, which meant a deploy destroyed
  every custody record the service had produced. We recompute the hashes from
  the rows *on disk*, not from the copy the process is holding, because a record
  that verifies only in memory proves the process did not corrupt it, which is
  not the question anyone is asking.
- **The signature is currently worthless, and the screen says so.** Until
  `COLDPROOF_SIGNING_KEY` is set, records are sealed with a demo key published
  in our own source. Anyone with the repository can forge it. We put that
  warning on the certificate itself, not in a footnote.
- **It downloads two ways, and they are not interchangeable.** The JSON is the
  evidence, because the signature covers that exact file. The PDF is the same
  record laid out for a receiving pharmacist, a provincial office or an auditor,
  none of whom is going to open a JSON file. The PDF prints the SHA-256 of the
  JSON it came from, so the two can be tied together, and it says on its own
  face that it is a rendering and that the signature is checked against the file
  and never against the paper. A printed page that looks authoritative and can
  be retyped is exactly the document that gets waved at an auditor and believed.

### 5. 🌤️ Weather & Ambient, *the room and the road*

**The question it answers:** what is the outside temperature doing, and does it
matter here?

For an appliance indoors, the **room sensor** is what counts (Idea 2b); this
tab's outdoor figures are its fallback, and the temperature along a route for
anything in transit.

Outside temperature is the single biggest driver of how fast an unpowered
appliance warms. A fridge that loses power at 35 °C has minutes; the same fridge
at 15 °C has hours.

This tab shows current conditions at a facility, and the ambient profile along a
route. The **source of every reading is named**, because a fallback value that
looks like a measurement is worse than no value at all.

The provider chain is **SAWS → OpenWeatherMap → Open-Meteo → labelled
climatology**, and which one serves a *forecast* is decided by how far ahead you
asked. Within five days a configured OpenWeatherMap key is used, and its
3-hourly points are filled out to hourly so the departure planner, which ranks
slots an hour apart, can see every hour you could actually leave. Each filled
hour is labelled as interpolated, because it is an estimate of a smooth curve
and not a forecast for that hour. Beyond five days the request goes to
Open-Meteo instead of being cut short: a planner that quietly shrinks its own
window to a third of what you asked for is worse than one that changes provider
and tells you.

SAWS, the South African Weather Service, through the AfriGIS gateway, sits at
the front of the chain because it is the national authority for the country this
runs in and runs the observation network the global models are validated
against. It is behind paid tiers, so the client is built and waiting; nothing
else changes when credentials arrive. It is strongest exactly where South Africa is hardest to model: the
escarpment, the Karoo's diurnal range, coastal fog. For a system whose whole
output is a function of ambient, a 3 °C error moves a predicted holdover margin
by tens of minutes.

Each provider either answers or returns nothing. None of them partially fills a
reading or substitutes a default for a field it could not find, because an
invented ambient propagates straight into a holdover margin, a route and a
disposition, carrying none of the doubt that produced it.

**Severe-weather warnings** appear above the conditions when SAWS is
configured. They are the one thing here that cannot be computed: a heat-wave
warning is a meteorologist's judgement about a synoptic situation, not a
threshold crossed by a temperature series. So when SAWS is not configured, this
panel says the feature is unavailable instead of simulating a warning, because
somebody would act on a fabricated one.

Warnings are split by what they actually change. Extreme Heat, Heat Wave,
Extreme Cold, High Discomfort and Fire Danger change the *thermal* problem:
appliances warm faster, cooler boxes hold for less time, departure windows move.
Flooding, Heavy Rain, Snow, thunderstorms and the rest do not change the thermal
problem at all, they change whether the van arrives, which the planner models
as a delay. One undifferentiated "bad weather" badge would over-react to the
second and under-react to the first.

**How a warning reaches a decision.** The feed is national, and a warning
names municipalities, not coordinates. So each warning is matched to a place and
the basis is shown beside it: **area** when it names the facility's municipality
or town (listed per facility in `parameters.yml`), **road** when its text names a
road the route uses (the published example names the N3, N1 and N12), and
**province** only when you ask for it, because a warning for one municipality
says little about a clinic 300 km away in the same province. Each warning's
impact level is shown with SAWS's colour band: yellow for levels 1 to 4, orange
5 to 8, red 9 and 10.

Then it is applied to the hours it covers and nothing else. In the departure
planner every slot is scored against the warnings active during its own drive
and wait: a heat or cold warning shifts the ambient for those hours by this
system's own stress offsets (+10 °C for heat, +5 °C for high discomfort or fire
danger, −8 °C for cold), and a road warning adds three hours of delay and, at
orange or red level or for flooding or snow, marks the slot **not advised**,
which ranks it after every advised slot. In the Interruption Simulator a heat or
cold warning naming an appliance's facility shifts that facility's ambient for
the share of the outage it overlaps, and a storm-type warning is reported as
suggesting an unplanned distribution fault while the cause you chose is kept.

A warning carries a category, not a temperature anomaly, so the offsets stay
this system's own named stress cases; what the weather service decides is which
case applies, where, and for which hours. Every warning message received is kept
in the database, because the feed only reaches back to midnight UTC of the day
before and a warning that shaped a decision has to be producible later.

**Testing without a key.** A fixture file of simulated warnings in the exact
AfriGIS shape can be switched on with `SAWS_WARNINGS_FIXTURE`. Every warning
from it is labelled SIMULATED on every screen, and it is ignored once real
credentials are set.

### 6. Guidance (formerly AI Advisory), *what to do now, and the same numbers in sentences*

**The question it answers:** this fridge is alarming, what do I do, and can I
have it as a paragraph I can send to someone?

The tab has two parts, kept apart. **What to do now** is a list of numbered
steps built by the deterministic engine from its own verdicts on the appliance
(a freeze excursion, a DISCARD verdict, an Act-now or At-risk tier, a REVIEW
verdict). Below it, **Explain it in plain language** turns the disposition into
readable operational text from a fixed template, using only figures the engine
has already calculated:

> **The deterministic engine makes every decision. The briefing only restates a
> decision already made.**

(Until October 2026 an optional local language model could write this text; it
was removed.) This is deliberately a presentation layer, not a decision layer. Every appliance card on the monitor has a **What should I
do?** button that opens this tab for that appliance, and the tab links to an
action request for the steps that need one.

**Action requests.** Protective actions (move stock to a cooler box,
quarantine it, prepare backup cooling, report a faulty appliance) are done at
once and reviewed by a Manager afterwards, because a fridge with four minutes of
margin cannot wait for a signature. Executive decisions (discard stock, release
REVIEW stock, transfer it, return it to the depot, take an appliance out of
service) need a Manager's signed approval, given with an authenticator code,
before they happen. A Clinical User cannot record stock as discarded,
transferred or returned without the number of an approved request. Requests
live on the **Action Requests** tab, where Managers see a count of those
waiting.

### 7. 🧪 Validation, *why you should believe any of this*

**The question it answers:** does it work, and how do you know?

Two different kinds of evidence live here.

**Internal consistency**, twenty automated checks that the model behaves as
claimed: that MKT exceeds the arithmetic mean under excursion, that freeze
damage is irreversible after recovery, that a decay constant is recovered from a
noisy trace, that the interruption cause actually changes the model, that a
tamper-evident record detects a silent edit. Failures and skips are reported,
never suppressed. **A SKIP is not a PASS**, and the report says so.

**Empirical accuracy**, "Predict, then check". Every few readings we write down
what each appliance will be at +30 minutes and +2 hours, with its uncertainty
band. When the appliance has lived through that horizon, we match the real
reading nearest the target time to the prediction and record the error. We
report:

- **Mean absolute error**, how far out the prediction is, in degrees.
- **Bias**, whether predictions run systematically warm or cold. A biased
  predictor is more dangerous than a noisy one, because the errors do not
  cancel.
- **95% interval coverage**, the share of outcomes that landed inside the
  stated band. **This is the number that validates the uncertainty, not the
  estimate.** A well-calibrated 95% band contains the truth about 95% of the
  time. Far below that and the bands are dishonest. At 100% they are too wide to
  act on, and we say so instead of calling it a good score.

Three defaults there are deliberate: only observations from **real probes**
count, only **excursion** forecasts count (predicting a working fridge will
still be 5 °C in half an hour is right almost by default), and coverage is
always shown next to error.

### The tabs that run the platform itself

These are for an Administrator.

- **Audit Trail.** Every sign-in, page opened and change made, written out as a
  plain sentence. The entries are hash-chained and HMAC-signed, a **Check the
  chain** button reports the first entry that does not verify, and the trail
  exports to CSV.
- **System.** Which keys and settings the system has actually loaded, and a
  test for each.
- **Data.** Both database files, read-only, with secrets hidden.
  `docs/DATABASE.md` explains the tables.
- **Users.** Create users with a one-time password, assign roles, unlock and
  deactivate accounts.

---

## Part 5, Every number on the screen, explained

| What you see | What it means | What to do about it |
|---|---|---|
| **Temperature** | The most recent probe reading | Compare it to the limits beside it |
| **Limits (2–8 °C)** | The *tightest* storage window among the stock actually inside, against this appliance's own alarm settings, with the source named. An empty unit falls back to the products it is commissioned for | If the appliance's own setting is tighter, you will be warned earlier than the label requires, deliberately |
| **Batch** | One delivery of one product into this appliance, with its own lot, expiry, packaging and clock | Each batch carries its own verdict. The appliance shows the worst one |
| **Vial temperature** | What the vials are estimated to be at, lagging the air by a time constant set by the packaging | Indicative, not measured. The verdict never rests on it alone |
| **Verdict basis** | Whether `probe` or `vial` gave the worse figure, and therefore governed | Tells you whether the lag changed the answer, so you can argue with it |
| **MKT** | Mean Kinetic Temperature: the single steady temperature that would have done the same total damage as the whole history | Higher than the plain average means there have been excursions |
| **Heat budget used** | Share of this product's WHO vial-monitor heat tolerance consumed. Only ever rises | Approaching 100% means discard |
| **Minutes to a limit** | How long this appliance has if cooling stops right now | Under 30 minutes: move stock. Under 90: prepare |
| **Decay constant `k`** | How fast this appliance warms when unpowered, per hour | Higher is worse. Marked *(assumed)* if never measured |
| **Latent reserve** | Hours of holdover from ice before Newtonian warming begins | Ice-lined fridges 18–24 h; a plain fridge is 0 |
| **P(breach)** | Fraction of simulated futures in which a limit was crossed | Read together with severity, see below |
| **Peak p95 / p99** | How hot it got in the worst 5% / 1% of simulated futures | This is the severity half of the answer |
| **Never breached** | Share of runs that stayed inside limits throughout | Needed to read the worst-case percentiles honestly |
| **Planning horizon** | The 95th percentile of the sampled duration, not the median | Planning against the median means being wrong half the time |
| **Uncertainty (±%)** | How well we know this appliance's `k` | Wide means we are guessing, and we say so |
| **Drift** | Whether `k` is rising over time | Rising means a degrading seal, inspect it |
| **Disposition** | `usable`, `review`, or `discard` | `review` means the instrument cannot support a clean claim, not that the vaccine is bad |
| **Data feed source** | Whether the reading came from real hardware or a simulator | A simulated feed can never become evidence |
| **Interval coverage** | Share of past predictions whose real outcome fell inside the stated band | Near 95% is well calibrated |

---

## Part 6, How to run it

You need two processes running. Open two terminals in the project folder.

**1. Install** (once)

```powershell
uv sync --extra app --extra web --extra geo
```

**2. Build the national data layer** (once, the road graph takes about 25
minutes)

```powershell
uv run coldproof-build --all
uv run coldproof-build --road-names
```

`--road-names` is separate and fast. It reads the road extract you already have
and does **not** rebuild the graph.

**3. Run the analysis pipeline** (whenever the configuration changes)

```powershell
uv run kedro run
```

**4. Start the API**

```powershell
uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000
```

**5. Set up and start the platform**

Once, before the first start (full detail in `docs/RUN_ORDER.md`):

```powershell
uv run python web/init_platform.py
uv run python web/manage.py migrate
uv run python web/manage.py create_platform_user <your-name> --role Administrator
```

Then, in the second terminal:

```powershell
uv run python web/serve.py
```

Open http://127.0.0.1:8080 and sign in. That is the whole system. Restart the
API after `init_platform.py`, because the API reads the service token it wrote
to `.env` and refuses every request without it.

### To see it do something

The estate starts empty and there is no probe attached, so there are two buttons
to press, both on the **Cold Chain Monitor** under **Live feed**. There is no
third terminal and no command to copy: anything a demonstration needs every
single time belongs on a button.

**1. Load demonstration estate** (`POST /v1/demo/estate`) registers seven example
appliances across five real facilities: three in one room with three different
thermal models, an ice-lined unit in another province, and a cooler box at a
depot. They hold **no stock** until you record a delivery under **Stock in and
out**.

**2. Start live feed** (`POST /v1/simulator/start`) runs the estate in **real
time**. Each appliance runs **its own registered thermal model**: its decay
constant, its ice reserve, its own compressor duty cycle, its own door traffic
and its own luck with the grid, all seeded from its asset id so the same fridge
behaves the same way on every run. A demonstration has to be repeatable, and an
estate where every unit behaves identically is one fridge copied seven times,
which shows nothing.

When a unit loses power it warms on its **own** decay constant and its **own**
ice reserve, which is exactly the appliance model the rest of the system uses,
and the outage duration is drawn from the same cause profiles the risk engine
uses. When power returns it pulls back down at a recovery rate, because a fridge
does not teleport back to 5 °C.

`GET /v1/simulator` reports what every unit is doing. `POST /v1/simulator/stop`
stops it. `POST /v1/simulator/event` is the three buttons below the table:

- **Cut power** on one unit. Watch the fridge with the perished door seal bend
  its trace within a minute while the ice-lined unit barely moves.
- **Restore power**, and watch the recovery.
- **Open door**, one step of warm air that then decays away.

Every reading is tagged `local_sim`, is reported everywhere as a simulated feed,
and is **never** reported as hardware. Nothing here compresses hours into
minutes, so nothing it produces can teach a digital twin a decay constant no
refrigerator has. That restraint is the point: a compressed feed anchors its
clock so the newest reading lands at about now, so leaving one running marches
the timestamps into the future, and since warming episodes are ordered by
measurement time, simulated data dated ahead of real time sorts as *newer* than
the first genuine hardware reading and buries the one measurement that turns
verification into validation.

`python -m app.local_probe_feed` still exists for a scripted, single-appliance
scenario. It is no longer how you start a feed.

### To check nothing is broken before a demo

```powershell
uv run pytest
```

786 tests across 36 modules, including every platform page requested as every
role. Then sign in and click through every tab once, as each of the three roles.
That catches the class of error that otherwise appears when somebody clicks a
tab in front of an audience.

---

## Part 7, How the parts fit together

```
   A probe in a fridge  ─┐  LoRa radio
   and a room sensor     ├──► gateway ──► ChirpStack ──► LoRaWAN bridge ─┐
   (ESP32-S3 + TMP117)  ─┘                                               │
   A phone with GPS (Traccar) ─────────────────────────────────┐         │
                                            ┌──────────────────┴─────────┘
                                            ▼
                                    ┌───────────────┐
                                    │  FastAPI      │
                                    │  backend      │
                                    └───────┬───────┘
                                            │
        ┌───────────────────┬───────────────┼───────────────────┐
        ▼                   ▼               ▼                   ▼
  ┌───────────┐     ┌──────────────┐  ┌───────────┐     ┌──────────────┐
  │  SQLite   │     │ Digital twin │  │  Physics  │     │ Road graph   │
  │  record   │     │  registry    │  │  engines  │     │ 1.6M nodes   │
  │ (durable) │     │  (learned k) │  │           │     │  + names     │
  └───────────┘     └──────────────┘  └───────────┘     └──────────────┘
        │                                   │
        │  every prediction, and             │
        │  what actually happened            │
        ▼                                   ▼
  ┌──────────────────────────────────────────────────┐
  │   Web platform (Django), sign-in and roles       │
  │   monitor · advisory · simulate · twins ·        │
  │   dispatch · weather · validation · audit        │
  └──────────────────────────────────────────────────┘
```

The important loops:

- **A reading arrives** → stored permanently → every stock batch that was in that
  appliance at that moment ages, and no others → a warming episode may be
  detected and folded into its twin → a prediction may be written down → an
  earlier prediction may become scoreable.
- **A delivery is recorded** → a new batch with its own clock and its own
  history → it ages only from that moment on, and at a restart its exposure is
  rebuilt from the readings, never read back from a stored number.
- **A twin improves** → every margin, probability and recommendation for that
  appliance is computed from a better `k`, automatically.
- **The monitor finds stock at risk** → it appears in Dispatch with one click →
  a route and a departure slot are planned for it. A planned move that nobody is
  alarmed about starts the same way, from the same ranked list read further down.
- **An appliance leaves service** → it disappears from the monitor, the ranking
  and Dispatch on the next refresh, and stays gone across a restart → but every
  reading it ever produced is still in the record, and it can be put back with
  its accumulated exposure intact.

### Where everything is kept

Readings, positions, calibrations, stock batches and predictions live in a single
**SQLite** file, schema v5, twelve tables. This choice is deliberate:

- **It works offline.** A clinic in uMkhanyakude is exactly where the network is
  least reliable and the fridge is most at risk. A database that needs a server
  to be reachable is the wrong shape.
- **It has no operational cost.** It is part of Python's standard library:
  nothing to install, no service, no port, no credentials, no container.
- **It survives a power cut mid-write** (write-ahead logging), which matters
  when the event most likely to interrupt it is the very event whose readings
  you most need.
- **The volume is nowhere near a limit.** One appliance logging every five
  minutes is 288 readings a day. A fifty-appliance district pilot is about five
  million rows a year, which SQLite handles without noticing.

The same schema is plain SQL and runs on PostgreSQL for a provincial or national
instance, where monthly partitioning becomes worthwhile at around 385 million
rows a year. One data model, two deployment targets.

The web platform keeps its own, separate SQLite file (`data/platform.sqlite3`):
user accounts, roles, sessions, action requests and the audit trail. Its
PostgreSQL settings are written but have not been tested.

---

## Part 8, What is real and what is simulated

We enforce that distinction in code and not by convention, and we report
on itself honestly.

**Genuinely real:**

- **1,831 health facilities** with coordinates, from a public humanitarian data
  export plus a verified seed set.
- **The national road network**, 1.6 million nodes, 1.66 million edges, from
  OpenStreetMap, including road names.
- **The South African boundary**, used to reject coordinates outside the
  country.
- **Live weather**, when a key is configured; the forecast provider needs no key.
- **Any reading from a physical probe**, tagged `hardware`.

**Simulated, and permanently labelled:**

- Readings from the built-in live simulated estate, tagged `local_sim`. Every
  response that carries them says it is a simulated feed, never hardware.
- Readings from the scripted `local_probe_feed`, also tagged `local_sim`.
- Readings from a Wokwi circuit simulation, tagged `wokwi`.
- The **packaging lag constants** (0 h, 0.25 h, 0.75 h, 2 h). These are
  indicative engineering estimates and not measurements, they are labelled
  indicative wherever they appear, and the conservative rule means the verdict
  never rests on the lag alone.

**The rules that keep these apart:**

- Every reading carries its origin, all the way to disk.
- A twin calibrated only from simulated data is marked `synthetic_only`
  permanently, and its learned parameter **cannot lengthen a safety margin**.
- An accuracy figure computed against simulated observations is labelled as
  such, and the honest default excludes them.
- `GET /health` reports how many of the stored readings came from a real
  instrument. One query answers "is any of this real".

---

## Part 9, What our system does NOT do

Stated plainly, because a tool whose limits are unclear gets trusted where it
should not be.

- **It is not a registered medical device.** It is a TRL 4 prototype.
- **Its probe node is not WHO PQS prequalified.** Until it is, it runs alongside
  the WHO-approved temperature recorder and the twice-daily chart the
  Department of Health requires, never instead of them. The route to
  certification is in `docs/HOSPITAL_DEPLOYMENT_GUIDE.md`, Part G.
- **It does not decide whether to administer a vaccine.** It produces evidence
  and a recommendation. A qualified person decides.
- **It cannot detect what its probe cannot measure.** A sensor that cannot read
  below zero cannot support a "no freeze excursion" claim, so we downgrade the
  verdict to `review` instead of passing it.
- **It does not predict when the power will go off.** It answers what happens
  *if* it does.
- **It has not been clinically validated.** The accuracy figures measure
  agreement between predicted and observed *temperatures*, not clinical
  outcomes.
- **Its facility coordinates are approximate** at building level.
- **The breakdown model predicts appliance failures; it decides nothing about
  stock.** Its probabilities come from a model trained on a simulated fleet until
  real breakdowns are logged, and every prediction says so
  (`docs/ML_BREAKDOWN_MODEL.md`).

---

## Part 10, Glossary

**Adjuvant**, a substance added to a vaccine to strengthen the immune response.
Aluminium adjuvants are destroyed by freezing.

**Ambient**, the temperature of the surrounding air.

**Batch (stock batch)**, one delivery of one product into one appliance, with
its own lot, expiry, packaging, time in and time out. It is the thing a verdict
is actually about. A reading ages only the batches that were in the fridge when
it was taken.

**Arrhenius relationship**, the standard chemistry describing how reaction
rates speed up with temperature. Used here to convert a temperature history into
accumulated damage.

**Cold chain**, the unbroken sequence of refrigeration from manufacture to
administration.

**Decay constant (`k`)**, how fast an appliance warms when it stops cooling,
per hour. The central per-appliance parameter.

**Digital twin**, a persistent model of one physical appliance that improves as
that appliance is observed.

**Disposition**, the verdict on a batch: `usable`, `review`, or `discard`.

**EPI**, Expanded Programme on Immunisation, the routine childhood vaccination
schedule.

**Excursion**, a period outside the allowed temperature range.

**Holdover time**, how long an appliance holds temperature with no power,
thanks to ice or thermal mass.

**Kalman filter**, a method for combining a new noisy measurement with an
existing estimate in proportion to how much each is trusted.

**Latent heat**, heat absorbed by melting ice without any temperature rise.
Why ice-lined fridges last so long.

**MKT (Mean Kinetic Temperature)**, the single steady temperature that would
cause the same total degradation as a varying real history.

**Monte Carlo simulation**, running a scenario thousands of times with randomly
varied inputs to see the distribution of outcomes.

**PQS**, the WHO's Performance, Quality and Safety standard for cold chain
equipment. WHO/PQS/E006/IN05.4 is the vial monitor specification our heat budget
kinetics are read from.

**Thermal lag (tau)**, the first-order time constant between the fridge air and
the vial contents, set by packaging. Indicative, not measured.

**TRL**, Technology Readiness Level. TRL 4 means validated in a laboratory
environment.

**VVM (Vaccine Vial Monitor)**, the heat-sensitive square on a vial label.
Responds to heat only; blind to freezing.

---

## References

[^matthias]: Matthias DM, Robertson J, Garrison MM, Newland S, Nelson C.
"Freezing temperatures in the vaccine cold chain: a systematic literature
review." *Vaccine* 2007;25(23):3980–3986. doi:10.1016/j.vaccine.2007.02.052

[^hanson]: Hanson CM, George AM, Sawadogo A, Schreiber B. "Is freezing in the
vaccine cold chain an ongoing issue? A literature review." *Vaccine*
2017;35(17):2127–2133. doi:10.1016/j.vaccine.2016.09.070

[^manickum]: Manickum VK, Mathibe LJ. "COVID-19 vaccine wastage in private and
public healthcare facilities in KwaZulu-Natal, South Africa." *International
Health* 2025;17(2):229–231. doi:10.1093/inthealth/ihae056

[^comment]: Kleebayoon A, Wiwanitkit V. "Comment on 'COVID-19 vaccine wastage in
private and public healthcare facilities in KwaZulu-Natal, South Africa'."
*International Health* 2025;17(6):1048. PMID 39887022

[^eskom441]: SAnews (South African Government News Agency), "Eskom reports 441
days without load shedding", 4 August 2026.

[^eskomLR]: Eskom media statement, 17 July 2026, load reduction affecting
approximately 7% of the 7.2 million customer base, down from a peak of 23.5%;
six provinces declared load-reduction-free.
