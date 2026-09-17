# ColdProof SA documentation

Start here.

---

## If you have five minutes

**[PLAIN_ENGLISH.md](PLAIN_ENGLISH.md)** explains what the system does and why,
with no jargon. Written for somebody who has never seen the project.

## If you are evaluating this submission

Read in this order:

| Document | What it covers | Guideline section |
|---|---|---|
| [PRODUCT_DESCRIPTION.md](PRODUCT_DESCRIPTION.md) | What it is, how it functions, the technologies used, evidence of validation, intended users, and how it improves on existing approaches | 4.2 |
| [SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md) | Exactly what is simulated and what is real, the remaining risks, and the roadmap to deployment | Q&A Q6 |
| [INNOVATION.md](INNOVATION.md) | What is genuinely new, and what is not | 4.3 |
| [IMPACT_AND_READINESS.md](IMPACT_AND_READINESS.md) | Market, impact, scaling and implementation readiness | 4.4, 6 |
| [TRL_AND_TRACK.md](TRL_AND_TRACK.md) | Why TRL 4, why Category A, why Track 3, and how the other tracks are addressed | 2.1, 3 |
| [SECURITY_AND_COMPLIANCE.md](SECURITY_AND_COMPLIANCE.md) | POPIA position, record integrity, credential handling, gaps | 7 |

**If you read one thing to judge whether to trust the rest**, read
[SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md). It states what the system
cannot yet demonstrate, in the same terms the system uses to report on itself.

## If you are operating the system

| Document | What it covers |
|---|---|
| [RUN_ORDER.md](RUN_ORDER.md) | Every command in order, with what each should show |
| [CERTIFICATE.md](CERTIFICATE.md) | What the certificate proves, and how to issue one |
| [DATABASE.md](DATABASE.md) | Reading the stored data, with and without SQL |
| [HOW_IT_WORKS.md](HOW_IT_WORKS.md) | The full technical walkthrough, tab by tab |

## If you are working on the code

The repository root holds `README.md` for the architecture and design rules, and
`DATA_DICTIONARY.md` for what every number is and where it came from.

---

## The short version

ColdProof SA predicts which vaccine refrigerator will fail and when, plans stock
movements around temperature rather than distance, and produces a signed,
tamper-evident certificate proving a consignment stayed cold.

It is a working prototype at TRL 4. Its sensor readings in demonstration are
simulated and labelled as such everywhere they appear. The science, the
software, the cryptography and the self-validation are real and tested across
400 automated tests.

The single most valuable next step is one afternoon with one real refrigerator
and one logger, which converts the thermal model from principled to measured.
