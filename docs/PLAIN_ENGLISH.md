# ColdProof SA, in plain English

No jargon, no acronyms left unexplained. If you read only one document about
this system, read this one.

---

## The problem, in one paragraph

Vaccines are fragile. Most of the ones South Africa gives children must stay
between 2 and 8 degrees Celsius, from the factory to the child's arm. Too warm
and they lose potency. Too cold and they are destroyed outright. The damage is
invisible: a spoiled vial looks exactly like a good one, and a child who gets a
spoiled dose appears to be vaccinated but is not protected.

The weak point is not the truck. A vaccine spends a few hours in transit and
then weeks or months sitting in a fridge at a clinic. That fridge is where
almost all the risk lives, and in a lot of clinics nobody finds out it failed
until somebody opens the door.

---

## What this system does

Five things, in the order they matter.

### 1. It watches the fridges and tells you which one to deal with first

A small temperature sensor in each fridge reports every few minutes. The system
does not just record the numbers, it works out what they mean:

- How long until this fridge goes out of range, if the power fails right now
- How much of the vaccine's usable life has already been spent
- Whether the stock inside is still good, needs review, or must be thrown away

Then it puts every fridge in the order you should deal with them. Not by how hot
they are, but by **how much time you have left**. A fridge that is twelve
minutes from ruining 120 doses is more urgent than one that is warm but holding
and full of something tougher.

### 2. It learns each fridge instead of assuming

Two fridges of the same model in the same room behave differently. One has a
perished door seal and a compressor that works hard, the other is fine. A
textbook figure for "how fast a fridge warms up" is wrong for both.

So the system measures. Every time the power cuts, every time a door is left
open, every defrost cycle, it watches how fast that particular fridge warmed and
updates its own model of that fridge. Nobody has to run a test or unplug
anything. The failures that happen anyway are the measurements.

It also says how confident it is. A fridge it has watched through six power cuts
gets a tighter answer than one it has never seen fail, and it tells you which.

### 3. It plans deliveries around temperature, not just distance

When you need to move stock, the system picks the route and, more importantly,
the **departure time**.

Departure time is the part that pays. Which road you take moves the cargo
temperature by a fraction of a degree. What time of day you leave moves it by
several degrees. Leaving at six in the morning instead of one in the afternoon
can be the difference between stock arriving fine and stock arriving spoiled.

It also checks the load properly. A van does not carry one vaccine. Four
products in one cool box ride at the same temperature and cope with it very
differently. Oral polio vaccine reaches its heat limit about fifteen times
faster than a hepatitis B vaccine. The system checks each one and tells you
which is the weakest link, so you know what to repack rather than just being
told the load is at risk.

### 4. It produces proof

When a delivery arrives, the system can issue a certificate: a signed document
saying what was carried, where it went, what temperatures it saw, and what the
verdict was. That certificate cannot be quietly edited afterwards. If somebody
changes one entry, the whole thing stops matching and says so.

This matters because "discard this stock" currently means somebody's word
against somebody else's. With a certificate it is an auditable decision with
evidence attached. See [CERTIFICATE.md](CERTIFICATE.md) for what it is and how
to issue one.

### 5. It refuses to guess

This is the part that is easy to skip over and is arguably the most important.

Every temperature reading carries a label saying where it came from. A reading
from a real sensor is marked as real. A reading from the built-in simulator is
marked as simulated, permanently, and no amount of processing can launder it
into looking real. A fridge model trained only on simulated data is stamped
"synthetic only" and is never allowed to lengthen a safety margin.

When the weather service cannot be reached, the system does not invent a
temperature. It says it is using a fallback curve and that the fallback is not a
forecast. When there is no road map loaded, it draws the route as a dashed line
and says plainly that it is a straight-line estimate, not a road anyone can
drive.

When a check cannot be run, the report says SKIPPED, not PASSED.

The reason is simple. This system's output helps somebody decide whether to
throw away vaccine or give it to a child. A number that looks confident and is
actually a guess is worse than no number at all, because somebody will act on
it.

---

## Who uses it

**A nurse or pharmacy assistant at a clinic.** Opens the monitor in the morning,
sees which fridge needs attention, follows what it says.

**A district or provincial pharmacist.** Sees every facility at once, decides
where stock should move and when a van should leave.

**A cold chain manager.** Uses the certificates to answer "can you prove this
batch stayed cold", and the accuracy figures to know how much to trust the
system's predictions.

---

## What it runs on

Deliberately ordinary equipment:

- A temperature sensor in each fridge, costing a few hundred rand
- Any computer that can run the software, including a low-end laptop
- A phone running a free app, if you want to track a vehicle
- No internet required. It works offline and catches up when a connection
  returns.

The last point is not an optimisation. A clinic in a rural district is exactly
where the network is least reliable and the fridge is most at risk. A system
that needs a connection to work is the wrong shape for the place that needs it
most.

---

## What it is not

It is not a medical device, and it does not make clinical decisions about
patients.

It is not yet in a clinic. It is a working prototype at the stage the
competition calls TRL 4: the science is built and tested, and it has not been
deployed in a healthcare facility.

Most of the numbers in the demonstration come from simulated sensors, and every
one of them is labelled as such on screen. The physics, the maths, the
predictions and the record-keeping are all real and tested. What has not
happened yet is a real fridge in a real clinic reporting for long enough to
check the predictions against reality. That is the single most valuable next
step, and it takes one afternoon and one logger.

See [SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md) for exactly which parts
are simulated and which are real.
