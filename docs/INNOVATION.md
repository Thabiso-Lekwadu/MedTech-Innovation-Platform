# Innovation and differentiation

Written against section 4.3 of the Pre-Application Guidelines.

---

## The five things that are genuinely new

### 1. Prediction with an honest uncertainty interval, not an alarm

Every cold chain monitor on the market reports the present. A temperature
crosses a threshold and an alarm sounds. By then the decision has been made for
you.

This system answers a different question: **how long have I got, and how sure
are you?** It reports that a specific appliance is 43 minutes from a limit that
will cost 120 doses, with an interval around that figure, and that a warmer one
next to it has nine hours of margin.

The interval is the innovative half. The margin reported is deliberately the
fast end of the uncertainty band, because the two errors are not symmetric:
being told you have less time than you do costs a cooler box, and being told you
have more costs a batch of vaccine.

### 2. Appliances that calibrate themselves from failures that happen anyway

Two identical refrigerators in one room behave differently. One has a perished
seal. A published figure for "how fast a fridge warms" is wrong for both.

The usual answer is a commissioning test: unplug the unit, record the curve,
enter the number. That requires a technician, scheduled downtime and a
deliberate outage, so in practice it is done once or never.

This system does it continuously and for free. Every power cut, long door
opening and defrost cycle already in the appliance's telemetry is a measurement
of that appliance's thermal behaviour. Each one is detected automatically and
folded in as evidence, weighted by how well the model already knows the unit.
The failures the clinic suffers anyway become the calibration data.

It also detects drift. An appliance whose warming rate is increasing over months
has a failing seal or compressor, and the system reports that as a maintenance
finding before it becomes a stock loss.

### 3. A route cost that is actually about vaccines

This one is worth stating precisely, because we got it wrong first and fixed it.

The routing engine was inherited from a seafood cold chain project, where the
cost of a road was travel time scaled by surface roughness. For fish that is
correct: a rough road bruises a carcass.

A vaccine does not bruise. Potency is lost to a chemical reaction whose rate
depends on temperature and whose damage accumulates with time. Road surface has
no causal path to it. The inherited cost was biasing every national route, and
biasing it in a specific direction: away from the unclassified roads that are
frequently the only mapped access to a rural clinic.

The cost is now the heat the cargo actually accrues: time on each road times the
reaction rate at the temperature that road's ambient implies, priced against
that product's own heat budget. Oral polio vaccine reaches its heat endpoint
about fifteen times faster than a VVM30 product, so the same hot road is worth a
detour for one and not the other. A single roughness constant could not express
that and did not try.

The honest consequence is itself a finding: for a properly refrigerated van the
cargo stays in specification on every road at any realistic South African
ambient, so road choice cannot affect potency and the cost correctly collapses
to travel time. Route choice begins to matter for a passive cooler box, and only
after its ice reserve is spent. This explains a measurement the predecessor
project had recorded and could not account for.

### 4. A custody record that is evidence rather than a receipt

Hash-chained, append-only, signed with a key held by the provincial depot rather
than the reporting clinic. The separation is the point: if the party writing the
record holds the key that signs it, it can rewrite history and re-sign, and the
signature proves nothing.

The verification recomputes every hash from what is stored **on disk**, not from
the copy the running program holds, because a record that verifies only in
memory proves the program did not corrupt it, which is not the question an
auditor is asking.

A chain that fails verification is loaded and reported as broken, never
discarded. A record that fails verification is itself evidence.

### 5. An architecture that refuses to launder a guess into a fact

This is the differentiator we would defend hardest, because it is structural
rather than a feature.

- Every reading carries its provenance permanently. A simulated reading cannot
  be processed into looking real.
- An appliance model fed only simulated data is marked synthetic and is
  **never permitted to lengthen a safety margin**. Simulated evidence can make
  the system more cautious; it cannot make it less.
- A sensor cannot certify what it physically cannot measure. A DHT11 cannot
  report a negative temperature, so it cannot certify that a freeze-sensitive
  vaccine did not freeze, and the verdict is downgraded with the reason given.
- When the weather service is unreachable the system says it is using a
  climatology curve and that the curve is not a forecast.
- When there is no road graph, the route is drawn dashed and labelled an
  estimate.
- When a validation check cannot be run, the report says SKIPPED, and states
  what the skip does not demonstrate.

Every one of these costs something. Each was added because the alternative was a
confident-looking number that nobody could audit. For a system whose output
contributes to a decision about whether to give a child a dose, that trade is
not close.

---

## What is not novel, stated plainly

- **The degradation science.** Arrhenius kinetics, mean kinetic temperature and
  WHO vaccine vial monitor categories are published, standard, and applied here
  conventionally. The novelty is applying them continuously to a stationary
  appliance, not to a shipment after the fact.
- **Routing.** Dijkstra on a road graph is textbook. The cost function is the
  contribution, not the algorithm.
- **Hash chains and HMAC.** Both are standard cryptography, deliberately. The
  design choice worth defending is what is *not* used: this is not a blockchain,
  because the trust requirement is that a provincial manager can prove to an
  auditor that a clinic's record was not edited after the fact. That needs an
  append-only log and a key the clinic does not hold, not a distributed
  consensus network. It solves the problem at zero cost and zero connectivity.

---

## Intellectual property

No patent has been filed. The contribution is in the system design and the
specific engineering decisions above rather than in a novel algorithm, and the
authors' assessment is that trade secret and first-mover implementation are the
appropriate protection rather than a patent.

The predecessor project, EcoTransit NC, was built for the MICT SETA hackathon.
Ownership of that work and its relationship to this one needs to be settled
before any commercial deployment, and is listed as an outstanding item.

---

## An upgrade path we have named rather than claimed

The custody record uses HMAC-SHA256, which is symmetric: the verifier must hold
the same key as the signer. Moving to Ed25519, where anybody can verify and only
the signer can sign, is roughly a thirty-line change and is the right thing to do
before any deployment spanning two organisations. It is not done, and it is
stated here so it is not mistaken for a current capability.
