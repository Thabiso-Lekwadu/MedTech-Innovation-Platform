# TRL, Category and Track

> **Update, October 2026.** The transformer language model described in earlier versions of this document has been removed, and a machine-learning breakdown-prediction model has been added beside the digital twin (`docs/ML_BREAKDOWN_MODEL.md`). Where this document still mentions the language model, read it as historical.


Written against sections 2.1 and 3 of the Pre-Application Guidelines.

---

## Category A, TRL 4

**TRL 4:** "Proof of concept and safety of candidate devices, systems or
therapeutics demonstrated in a defined laboratory or animal models."

### Why we say TRL 4 and not higher

| TRL | Requirement | Where we are |
|---|---|---|
| 5 | Regulatory review to determine that clinical investigation may begin | Not sought. No SAHPRA engagement yet. |
| 6 | Data from initial clinical investigation | None. Not deployed in any healthcare facility. |
| 7 | Substantial equivalence and safe use in an operational environment | Not demonstrated. |

What we have is a complete, tested, working prototype. It has never run in a
clinic. Our thermal constants are indicative and not measured from a real
appliance, and our demonstration's sensor readings are simulated and labelled as
such throughout.

The Challenge Q&A confirms that is acceptable at TRL 4 (Q6), provided the
simulation is clearly identified. See
[SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md).

### Why not Category B

Category B needs market readiness or operational deployment. We have no
commercialisation, no adoption by intended users in operational settings, and no
market traction as the Q&A defines those terms (Q5). Claiming Category B would
be inaccurate.

---

## Track 3: Secure Workflow and Referral Systems

### Why Track 3 is our primary track

The Guidelines ask for one primary track reflecting "the principal value
proposition", and the Q&A adds four tests (Q12): the primary problem addressed,
the main capability demonstrated, the primary source of innovation and value
creation, and the objectives of the relevant track.

**The primary problem.** Not that temperature is unmeasured. Loggers exist. The
problem is that the information never becomes a defensible decision. A
temperature reading is data. "Discard this batch and here is the signed evidence
why" is a workflow output. The gap between those two is where vaccine is lost
and where accountability disappears.

**The main capability.** A tamper-evident, attributable custody record, produced
offline, that a provincial system can consume as a stock disposition event with
its evidence attached.

**The primary source of innovation.** The custody chain and the honesty
architecture around it, meaning the provenance labelling that makes a
certificate mean anything at all. A signed record whose underlying readings
could have been simulated without anybody knowing would be worthless.

**Track 3's stated objectives.** "Secure, POPIA-compliant information exchange
and referral management" and "low-bandwidth and offline-first environments". Our
custody record is exactly that kind of exchange: we store handler identity as a
salted one-way hash and never as a name, so a leaked record cannot be
re-identified without that facility's own secret. Offline first is not bolted
on. We build and sign the chain locally with no network, and verify later when
a connection exists.

### How we address the other two tracks

The Guidelines ask for system-level integration across all three components
whatever the primary track, and the Q&A (Q12) asks us to explain how the parts
work together.

**Track 1, device capability.** A LoRaWAN probe node (ESP32-S3 with a LoRa
radio) with a TMP117 or SHT4x probe and an alarm at the fridge that works with
no network, with firmware, wiring and the network-server set-up in the
repository. More to the point, we model the
*capability* of seven sensor families and hold each to its datasheet. A
freeze-blind sensor cannot certify that a freeze-sensitive product did not
freeze, so we downgrade the verdict and state the reason. That turns a passive
logger into a device whose limits are part of the clinical reasoning.

**Track 2, AI-enabled care and decision support.** Self-calibrating digital
twins that learn each appliance from its own operating history, Monte Carlo risk
simulation whose distribution shape depends on the cause of the interruption,
and an offline language model that explains decisions it does not make. Track 2
specifically encourages "offline or edge-based AI capabilities", which is what
our local model and on-device learning are.

**How they combine.** The device gives us a reading whose trustworthiness we
know. The AI turns it into a prediction with an honest uncertainty interval. The
secure workflow turns that prediction into a signed, auditable decision a
provincial system can act on. Take any one away and the other two lose their
point: a reading nobody acts on, a prediction nobody can check, or a certificate
over data nobody can trust.

---

## Evidence for each evaluation criterion

Section 7 of the Guidelines lists six criteria.

| Criterion | Where the evidence is |
|---|---|
| Innovation and value addition | [INNOVATION.md](INNOVATION.md) |
| Clinical utility and usability | [PRODUCT_DESCRIPTION.md](PRODUCT_DESCRIPTION.md) sections 5 and 6; [PLAIN_ENGLISH.md](PLAIN_ENGLISH.md) |
| Technical support and security robustness | [SECURITY_AND_COMPLIANCE.md](SECURITY_AND_COMPLIANCE.md); [CERTIFICATE.md](CERTIFICATE.md) |
| Scalability and health system integration | [IMPACT_AND_READINESS.md](IMPACT_AND_READINESS.md) |
| Team capability | To be completed by the applicant |
| Overall quality, clarity and completeness | This documentation set, our 786-test suite, and a validation report that publishes its own skips |
