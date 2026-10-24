# ColdProof SA documentation

Start here.

---

## If you have five minutes

**[PLAIN_ENGLISH.md](PLAIN_ENGLISH.md)** explains what we built and why, with no
jargon. Written for somebody who has never seen the project.

## If you are evaluating this submission

**Start with [SYSTEM_REPORT.md](SYSTEM_REPORT.md)** (also as `ColdProof_SA_Comprehensive_System_Report.pdf` and `.docx`): the complete description of the system in one document. The documents below go deeper on single topics.

Read in this order:

| Document | What it covers | Guideline section |
|---|---|---|
| [PRODUCT_DESCRIPTION.md](PRODUCT_DESCRIPTION.md) | What it is, how it functions, the technologies we use, evidence of validation, intended users, and how we improve on existing approaches | 4.2 |
| [SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md) | Exactly what is simulated and what is real, the risks that remain, and our roadmap to deployment | Q&A Q6 |
| [INNOVATION.md](INNOVATION.md) | What is genuinely new, and what is not | 4.3 |
| [IMPACT_AND_READINESS.md](IMPACT_AND_READINESS.md) | Market, impact, scaling and implementation readiness | 4.4, 6 |
| [TRL_AND_TRACK.md](TRL_AND_TRACK.md) | Why TRL 4, why Category A, why Track 3, and how we address the other tracks | 2.1, 3 |
| [SECURITY_AND_COMPLIANCE.md](SECURITY_AND_COMPLIANCE.md) | POPIA position, record integrity, credential handling, gaps | 7 |
| [PLATFORM.md](PLATFORM.md) | The signed-in, role-based platform: stack choice, role matrix, audit trail, offline decision, what is not built yet | 7, Track 3 |
| [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) | The final check: tests, physics and simulation checks, the security review and its fixes, and what still blocks a real deployment | 7 |

**If you read one thing to decide whether to trust the rest**, read
[SIMULATION_DISCLOSURE.md](SIMULATION_DISCLOSURE.md). It states what we cannot
yet demonstrate, in the same terms the system uses to report on itself.

## If you are operating the system

| Document | What it covers |
|---|---|
| **[HOSPITAL_DEPLOYMENT_GUIDE.md](HOSPITAL_DEPLOYMENT_GUIDE.md)** | **Setting the system up at a hospital, start to finish:** which sensors to buy, building and connecting the probe nodes and room sensors, the server and the LoRaWAN network server, configuring it for one hospital, commissioning tests, maintenance and monitoring, and the route to verification and certification (SAHPRA, WHO PQS, ICASA, NRCS, SANAS) |
| **[LORAWAN_SETUP.md](LORAWAN_SETUP.md)** | **The sensor network:** parts, wiring the Heltec V3 node, installing ChirpStack, connecting the gateway, registering and flashing nodes, the LoRaWAN bridge, the nine-step end-to-end test, radio regulations (ICASA, EU868) and troubleshooting |
| [PLATFORM.md](PLATFORM.md), section 12 | Setting up and running the platform |
| [RUN_ORDER.md](RUN_ORDER.md) | Every command in order, with what each should show |
| [CONFIGURATION.md](CONFIGURATION.md) | Where every key and setting goes, and how to check it was picked up |
| [CERTIFICATE.md](CERTIFICATE.md) | What the certificate proves, and a plain-English quick start for issuing one |
| [DATABASE.md](DATABASE.md) | The two databases, their schema, and reading them with and without SQL |
| [training/](training/README.md) | Role manuals (Clinical User, Manager, Administrator), training guides for the Interruption Simulator and Dispatch & Routing, and printable training forms. Also on screen under **Help & training** |
| [POPIA.md](POPIA.md) | Personal information: what is kept, on what ground, for how long, and what the organisation must do |
| [SYSTEM_CHECK.md](SYSTEM_CHECK.md) and [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) | What was tested, what was fixed, and the steps before the first real site |
| `ColdProof_SA_Application_Form_Responses.docx`, `ColdProof_SA_Comprehensive_Application_Report.docx` | The application answers and the supporting report, updated to this build |
| [SYSTEM_CHECK.md](SYSTEM_CHECK.md) | What was tested on this build, what was fixed, and the risks that remain |
| [HOW_IT_WORKS.md](HOW_IT_WORKS.md) | The full technical walkthrough, tab by tab |
| [DIGITAL_TWIN_AND_SIMULATION_VERIFICATION.md](DIGITAL_TWIN_AND_SIMULATION_VERIFICATION.md) | Verification of the digital twin (including the room temperature and the learned latent reserve) and of the Simulator's random numbers |
| [ML_BREAKDOWN_MODEL.md](ML_BREAKDOWN_MODEL.md) | The breakdown prediction model: how it works, how to use the tab, its validation and explanations |

## If you are working on the code

The repository root holds `README.md` for the architecture and design rules, and
`DATA_DICTIONARY.md` for what every number is and where it came from.

---

## The short version

ColdProof SA predicts which vaccine refrigerator will fail and when, plans stock
movements around temperature instead of distance, and produces a signed,
tamper-evident certificate proving a consignment stayed cold.

It is a working prototype at TRL 4. Our sensor readings in the demonstration are
simulated and labelled as such everywhere they appear. The science, the
software, the cryptography and the self-validation are real and tested across
786 automated tests.

The single most valuable next step is one afternoon with one real refrigerator
and one logger, which turns our thermal model from principled into measured.
