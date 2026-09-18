# Innovation and differentiation

Written against section 4.3 of the Pre-Application Guidelines.

---

## The five things we think are genuinely new

### 1. A prediction with an honest uncertainty interval, not an alarm

Every cold chain monitor on the market reports the present. A temperature
crosses a threshold and an alarm sounds. By then the decision has been made for
you.

We answer a different question: **how long have I got, and how sure are you?**
We report that a particular appliance is 43 minutes from a limit that will cost
120 doses, with an interval around that figure, and that a warmer one beside it
has nine hours of margin.

The interval is the innovative half. We deliberately report the fast end of the
uncertainty band, because the two errors are not symmetric. Being told you have
less time than you do costs a cooler box. Being told you have more costs a batch
of vaccine.

### 2. Appliances that calibrate themselves from failures that happen anyway

Two identical refrigerators in one room behave differently. One has a perished
seal. A published figure for "how fast a fridge warms" is wrong for both.

The usual answer is a commissioning test: unplug the unit, record the curve,
enter the number. That needs a technician, scheduled downtime and a deliberate
outage, so in practice it happens once or never.

We do it continuously and for free. Every power cut, long door opening and
defrost cycle already sitting in the appliance's telemetry is a measurement of
that appliance's thermal behaviour. We detect each one automatically and fold it
in as evidence, weighted by how well we already know the unit. The failures the
clinic suffers anyway become our calibration data.

We also detect drift. An appliance whose warming rate climbs over months has a
failing seal or compressor, and we report that as a maintenance finding before
it becomes a stock loss.

### 3. A route cost that is actually about vaccines

We took the routing engine from a seafood cold chain project, where the cost of
a road is travel time scaled by surface roughness. For fish that is right: a
rough road bruises a carcass.

A vaccine does not bruise. Potency is lost to a chemical reaction whose rate
depends on temperature and whose damage accumulates with time. Road surface has
no causal path to it. So a roughness term was biasing every national route we
planned, and biasing it in one particular direction: away from the unclassified
roads that are often the only mapped access to a rural clinic. We replaced it.

Our cost is now the heat the cargo actually takes on: time on each road times
the reaction rate at the temperature that road's ambient implies, priced against
that product's own heat budget. Oral polio vaccine reaches its heat endpoint
about fifteen times faster than a VVM30 product, so the same hot road is worth a
detour for one and not the other. A single roughness constant cannot express
that and does not try.

The consequence is a finding in itself. For a properly refrigerated van the
cargo stays in specification on every road at any realistic South African
ambient, so road choice cannot affect potency and our cost correctly collapses
to travel time. Route choice starts to matter for a passive cooler box, and only
once its ice reserve is spent. That explains a measurement the earlier project
had recorded and could not account for.

### 4. A custody record that is evidence, not a receipt

Hash-chained, append-only, and signed with a key held by the provincial depot
instead of the reporting clinic, so the party writing the record cannot sign it.
We verify from what is stored on disk, and a chain that fails verification is
reported as broken, never discarded.

[CERTIFICATE.md](CERTIFICATE.md) sets out what it proves, why the key sits where
it does, and how to issue one.

### 5. An architecture that refuses to launder a guess into a fact

This is the differentiator we would defend hardest, because it is structural and
not a feature.

- Every reading carries its provenance permanently. A simulated reading cannot
  be processed into looking real.
- An appliance model fed only simulated data is marked synthetic and is **never
  allowed to lengthen a safety margin**. Simulated evidence can make us more
  cautious. It cannot make us less.
- A sensor cannot certify what it physically cannot measure. A DHT11 cannot
  report a negative temperature, so it cannot certify that a freeze-sensitive
  vaccine did not freeze, and we downgrade the verdict and say why.
- When the weather service is unreachable we say we are using a climatology
  curve and that the curve is not a forecast.
- When there is no road graph we draw the route dashed and label it an estimate.
- When a validation check cannot run, our report says SKIPPED and states what
  the skip does not demonstrate.

Every one of these costs us something. We added each because the alternative was
a confident-looking number nobody could audit. For a system whose output feeds a
decision about whether to give a child a dose, that trade is not close.

---

## What is not novel, stated plainly

- **The degradation science.** Arrhenius kinetics, mean kinetic temperature and
  WHO vaccine vial monitor categories are published, standard, and we apply them
  conventionally. What is new is applying them continuously to a stationary
  appliance instead of to a shipment after the fact.
- **Routing.** Dijkstra on a road graph is textbook. Our contribution is the
  cost function, not the algorithm.
- **Hash chains and HMAC.** Both are standard cryptography, deliberately. The
  choice we would defend is what we did *not* use. This is not a blockchain,
  because the trust requirement is that a provincial manager can prove to an
  auditor that a clinic's record was not edited after the fact. That needs an
  append-only log and a key the clinic does not hold, not a distributed
  consensus network. Ours solves the problem at zero cost and zero
  connectivity.

---

## Intellectual property

We have filed no patent. Our contribution is in the system design and the
specific engineering decisions above, not in a novel algorithm, and our
assessment is that trade secret and first-mover implementation protect it better
than a patent would.

Our earlier project, EcoTransit NC, was built for the MICT SETA hackathon. Who
owns that work and how it relates to this one needs settling before any
commercial deployment, and we list it as an outstanding item.

---

## An upgrade path we have named instead of claimed

The custody record uses HMAC-SHA256, which is symmetric: the verifier has to
hold the same key as the signer. Moving to Ed25519, where anybody can verify and
only the signer can sign, is about a thirty-line change and is the right thing
to do before any deployment spanning two organisations. We have not done it, and
we say so here so nobody mistakes it for a current capability.
