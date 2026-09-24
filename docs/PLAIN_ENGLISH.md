# ColdProof SA in plain English

If you read one document about our system, read this one. No jargon, and we
explain every term we cannot avoid.

---

## The problem we set out to solve

Vaccines are fragile. Most of the ones South Africa gives children have to stay
between 2 and 8 degrees Celsius from the factory to the child's arm. Too warm
and they lose potency. Too cold and they are ruined outright.

What makes this hard is that you cannot see it. A spoiled vial looks exactly
like a good one. A child who gets one appears to be vaccinated and is not
protected, and nobody finds out.

The weak point is not the truck. A vaccine spends a few hours in transit and
then weeks or months in a clinic refrigerator. That refrigerator holds almost
all of the risk, and in a lot of clinics nobody learns it failed until somebody
opens the door.

---

## What our system does

### It tells you which fridge to deal with first

A small sensor in each fridge reports every few minutes. We do not just log the
numbers. We work out what they mean:

- how long you have before this fridge goes out of range if the power fails now
- how much of the vaccine's usable life has already been spent
- whether the stock inside is still good, needs review, or has to be thrown out

Then we put every fridge in the order you should deal with them, ranked by how
much time you have left. A fridge twelve minutes from ruining 120 doses comes
before one that is warmer but holding and full of something tougher.

### It tracks each delivery separately

A fridge is not one lump of stock. Deliveries arrive on different days, and what
arrived last month has been through more than what arrived on Tuesday.

So we record each delivery as its own batch: what product, how many vials, the
lot number, the expiry, how it is packed, the day it went in, and the day and the
reason it came out. A temperature reading only counts against the batches that
were actually in the fridge at that moment.

That sounds obvious and it is, but the version before this one pooled everything
into one history per fridge. The effect was ugly: a nurse who threw out damaged
vials and put a fresh delivery in got told the fresh stock was already half
spent, because it had inherited the old stock's heat. Now it does not. Fresh
stock starts fresh, and the old batch keeps its own record of what happened to
it.

One fridge can hold several different products at once, which is what actually
happens in a clinic. When they disagree about what is safe, the strictest one
governs, because the fridge cannot be kind to one shelf and hard on another.

### It learns each fridge

Two fridges of the same model in the same room behave differently. One has a
worn door seal and a compressor working hard, the other is fine. A textbook
figure for how fast a fridge warms up is wrong for both of them.

So we measure instead. Every power cut, every door left open, every defrost
cycle shows us how fast that particular fridge warms, and we update our model of
it. You do not have to run a test or unplug anything. The failures that happen
anyway are our measurements.

We also tell you how confident we are. A fridge we have watched through six
power cuts gets a tighter answer than one we have never seen fail, and we say
which is which.

### It plans deliveries around temperature

When stock has to move, we pick the route and the departure time.

Departure time is where the value is. The road you take moves the cargo
temperature by a fraction of a degree. The hour you leave moves it by several.
Leaving at six in the morning instead of one in the afternoon can decide whether
stock arrives fine or arrives spoiled.

We also check the load properly. A van does not carry one vaccine. Four products
in one cool box ride at the same temperature and cope with it very differently.
Oral polio vaccine hits its heat limit about fifteen times faster than a
hepatitis B vaccine. We check each one and name the weakest, so you know what to
repack instead of being told the load is at risk.

### It produces proof

When a delivery arrives we can issue a certificate: a signed document recording
what was carried, where it went, what temperatures it saw and what the verdict
was. Nobody can quietly edit it afterwards. Change one entry and the whole thing
stops matching, and says so.

That matters because "this stock has to be discarded" is currently one person's
word against another's. A certificate makes it a decision somebody can check.
[CERTIFICATE.md](CERTIFICATE.md) covers what it proves and how to issue one.

### It will not guess

This is the part we would defend hardest.

Every reading carries a label saying where it came from. Real sensor readings
are marked real. Readings from our own simulator are marked simulated,
permanently, and nothing we do downstream can turn one into the other. A fridge
model trained only on simulated data is stamped "synthetic only" and is never
allowed to lengthen a safety margin.

When we cannot reach the weather service, we do not invent a temperature. We say
we are using a fallback curve and that the curve is not a forecast. When no road
map is loaded, we draw the route as a dashed line and say it is a straight-line
estimate, not a road anyone can drive. When a check cannot be run, our report
says SKIPPED, never PASSED.

Our output helps somebody decide whether to throw away vaccine or give it to a
child. A confident number that is really a guess is worse than no number,
because somebody will act on it.

---

## Who it is for

**A nurse or pharmacy assistant at a clinic.** Opens the monitor in the morning,
sees which fridge needs attention, does what it says.

**A district or provincial pharmacist.** Sees every facility at once, decides
where stock should go and when a van should leave.

**A cold chain manager.** Uses the certificates to answer "can you prove this
batch stayed cold", and our accuracy figures to judge how much to trust our
predictions.

Everyone signs in, and each person sees only what their role needs. A nurse can
act at once to protect stock, for example by moving it to a cooler box, but a
decision such as throwing stock away needs a manager's signed approval first.
Every sign-in and every change is written to a record that shows if anyone has
tampered with it.

---

## What it runs on

Ordinary equipment, deliberately:

- a temperature sensor in each fridge, a few hundred rand each
- any computer that can run the software, including a cheap laptop
- a phone with a free app, if you want to send a vehicle's position to the system
- no internet needed, since it works offline and catches up later

That last point is not a nice-to-have. A rural clinic is where the network is
worst and the fridge is most at risk. A system that needs a connection is the
wrong shape for the places that need it most.

---

## What it is not

It is not a medical device and it makes no clinical decisions about patients.

It is not in a clinic yet. It is a working prototype at the stage the Challenge
calls TRL 4: the science is built and tested, and it has never been deployed in
a healthcare facility.

Most of the readings in our demonstration come from simulated sensors, and every
one of them is labelled on screen. The physics, the maths, the predictions and
the record keeping are real and tested. What has not happened is a real fridge
in a real clinic reporting long enough for us to check our predictions against
reality. That is our most valuable next step and it takes one afternoon and one
logger.

[SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md) sets out exactly which
parts are simulated and which are not.
