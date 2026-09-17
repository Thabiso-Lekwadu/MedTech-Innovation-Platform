# TRL, Category and Track

Written against sections 2.1 and 3 of the Pre-Application Guidelines.

---

## Category A, TRL 4

**TRL 4:** "Proof of concept and safety of candidate devices, systems or
therapeutics demonstrated in a defined laboratory or animal models."

### Why TRL 4 and not higher

| TRL | Requirement | Our position |
|---|---|---|
| 5 | Regulatory review to determine that clinical investigation may begin | Not sought. No SAHPRA engagement yet. |
| 6 | Data from initial clinical investigation | None. Not deployed in any healthcare facility. |
| 7 | Substantial equivalence and safe use in an operational environment | Not demonstrated. |

The system is a complete, tested, working prototype. It has never run in a
clinic. Its thermal constants are indicative rather than measured from a real
appliance, and the demonstration's sensor readings are simulated and labelled as
such throughout.

The Challenge Q&A confirms this is acceptable at TRL 4 (Q6), provided the
simulation is clearly identified. See
[SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md).

### Why not Category B

Category B requires market readiness or operational deployment. We have no
commercialisation, no adoption by intended users in operational settings, and no
market traction as the Q&A defines those terms (Q5). Claiming Category B would
be inaccurate.

---

## Track 3: Secure Workflow and Referral Systems

### Why Track 3 is the primary track

The Guidelines require one primary track reflecting "the principal value
proposition", and the Q&A adds four tests (Q12): the primary problem addressed,
the main capability demonstrated, the primary source of innovation and value
creation, and the objectives of the relevant track.

Applying those four tests:

**The primary problem.** Not that temperature is unmeasured. Loggers exist. The
problem is that the information does not become a defensible decision. A
temperature reading is data; "discard this batch and here is the signed evidence
why" is a workflow output. The gap between those two is where vaccine is lost
and where accountability disappears.

**The main capability.** A tamper-evident, attributable custody record, produced
offline, that a provincial system can consume as a stock disposition event with
its evidence attached.

**The primary source of innovation.** The custody chain and the honesty
architecture around it, meaning the provenance labelling that makes a
certificate mean something. A signed record whose underlying readings could have
been simulated without anybody knowing would be worthless.

**Track 3's stated objectives.** "Secure, POPIA-compliant information exchange
and referral management" and "low-bandwidth and offline-first environments". The
custody record is exactly POPIA-compliant secure information exchange: handler
identity is stored as a salted one-way hash rather than a name, so a leaked
record cannot be re-identified without that facility's own secret. Offline-first
is not a feature bolted on; the chain is built and signed locally with no
network, and verified later when a connection exists.

### How the other two tracks are addressed

The Guidelines require system-level integration across all three components
regardless of the primary track, and the Q&A (Q12) asks applicants to explain
how the parts work together.

**Track 1, device capability.** An ESP32 with a TMP117 or SHT4x probe, with
firmware and wiring in the repository. More significantly, the system models the
*capability* of seven sensor families and holds each to its datasheet: a
freeze-blind sensor cannot certify that a freeze-sensitive product did not
freeze, and the verdict is downgraded with the reason stated. This turns a
passive logger into a device whose limits are part of the clinical reasoning.

**Track 2, AI-enabled care and decision support.** Self-calibrating digital
twins that learn each appliance from its own operating history; Monte Carlo risk
simulation whose distribution shape depends on the cause of the interruption;
and an offline language model that explains decisions it does not make. The
Track 2 description specifically encourages "offline or edge-based AI
capabilities", which is what the local model and the on-device learning are.

**How they combine.** The device provides a reading whose trustworthiness is
known. The AI turns it into a prediction with an honest uncertainty interval.
The secure workflow turns that prediction into a signed, auditable decision a
provincial system can act on. Remove any one and the other two lose their point:
a reading nobody acts on, a prediction nobody can check, or a certificate over
data nobody can trust.

---

## Evidence available for each evaluation criterion

Section 7 of the Guidelines lists six criteria.

| Criterion | Where the evidence is |
|---|---|
| Innovation and value addition | [INNOVATION.md](INNOVATION.md) |
| Clinical utility and usability | [PRODUCT_DESCRIPTION.md](PRODUCT_DESCRIPTION.md) sections 5 and 6; [PLAIN_ENGLISH.md](PLAIN_ENGLISH.md) |
| Technical support and security robustness | [SECURITY_AND_COMPLIANCE.md](SECURITY_AND_COMPLIANCE.md); [CERTIFICATE.md](CERTIFICATE.md) |
| Scalability and health system integration | [IMPACT_AND_READINESS.md](IMPACT_AND_READINESS.md) |
| Team capability | To be completed by the applicant |
| Overall quality, clarity and completeness | This documentation set, the 415-test suite, and the validation report that publishes its own skips |
