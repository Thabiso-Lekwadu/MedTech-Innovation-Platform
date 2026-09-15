# ColdProof SA — System Validation Report

**Generated:** 2026-09-15T09:24:00.979416+00:00
**Result:** 16 PASS | 0 WARN | 0 FAIL | 0 SKIP of 16

> Failures and skips are reported, not suppressed. A SKIP is not a PASS.

| Suite | Check | Result | Tolerance | Status |
|---|---|---|---|---|
| Potency model | MKT identity on an isothermal trace | 0.00e+00 degC error | < 1e-9 degC | ✅ **PASS** |
| Potency model | MKT vs arithmetic mean under excursion | MKT 7.89 degC vs mean 4.67 degC | MKT > mean | ✅ **PASS** |
| Potency model | VVM budget calibration at the 37 degC endpoint | max error 0.00e+00 | < 1e-6 | ✅ **PASS** |
| Potency model | Two-sided failure: freeze-sensitive vs freeze-tolerant | hexavalent=discard, measles=usable | hexavalent discard, measles usable | ✅ **PASS** |
| Potency model | Freeze damage is irreversible after recovery to range | after 72 h back in spec: discard | remains discard | ✅ **PASS** |
| Storage risk | Thermal decay constant recovered from a noisy trace | 2.1% error (fitted 1.322 vs true 1.350 /h, R^2=0.9924) | <= 10% error | ✅ **PASS** |
| Storage risk | Latent-heat reserve extends holdover | plain 18 min vs ice-lined 2090 min | ice-lined > plain | ✅ **PASS** |
| Storage risk | Closed-form time-to-breach vs forward model | 0.00e+00 degC error at the predicted crossing | < 1e-6 degC | ✅ **PASS** |
| Storage risk | Triage ranks by remaining margin | order: tired > domestic > ilr | tired first, ilr last | ✅ **PASS** |
| Reproducibility | Seeded Monte-Carlo determinism | identical | identical across runs | ✅ **PASS** |
| Custody record | Tamper detection on a silently edited entry | clean=True, detected_at_seq=1 | clean valid, tamper detected at seq 1 | ✅ **PASS** |
| Custody record | Seal verifies under the correct key only | correct=True, wrong_key=False, altered_head=False | True / False / False | ✅ **PASS** |
| National coverage | Boundary containment incl. enclaves | 10/10 correct | all correct | ✅ **PASS** |
| Routing | Departure-window sensitivity of peak cargo temperature | 2.02 degC spread across 8 windows (best 00:00) | >= 1.0 degC spread | ✅ **PASS** |
| Routing | Graceful degradation when the graph is absent | method=estimated, estimated=True, note present=True | flagged estimate with a reason | ✅ **PASS** |
| National coverage | Road graph scale and connectivity | 1,656,058 edges, 0.86% stranded | > 200,000 edges, < 5% stranded | ✅ **PASS** |

## What each check does and does not demonstrate

- **MKT identity on an isothermal trace** — Confirms the Arrhenius integration reduces correctly; it does not validate the activation energy against any real product.
- **MKT vs arithmetic mean under excursion** — This is the property that makes MKT worth computing: two fridges with the same average temperature are not equally damaged.
- **VVM budget calibration at the 37 degC endpoint** — Anchors the heat-dose index to the published WHO VVM categories. It is a normalisation check, NOT a substitute for manufacturer stability data.
- **Two-sided failure: freeze-sensitive vs freeze-tolerant** — The differentiating behaviour: a WHO vaccine vial monitor detects heat only and would show nothing on either vial after this excursion.
- **Freeze damage is irreversible after recovery to range** — Guards against a record that can un-fail itself, which is the failure mode that would make the audit trail worthless.
- **Thermal decay constant recovered from a noisy trace** — Synthetic trace with 0.15 degC RMS sensor noise. Demonstrates the estimator, NOT agreement with any real appliance — that requires the field holdover test (see Open items).
- **Latent-heat reserve extends holdover** — A single exponential underestimates WHO PQS ice-lined holdover by an order of magnitude. The reserve term is first-order and itself needs field calibration.
- **Closed-form time-to-breach vs forward model** — The closed form is what makes per-asset recomputation cheap enough to run for every fridge in a province on every telemetry tick.
- **Triage ranks by remaining margin** — The Track 2 output proper: a district pharmacist with one cooler box needs an order, not forty readings.
- **Seeded Monte-Carlo determinism** — Required for any result quoted in a submission to be re-derivable by a reviewer.
- **Tamper detection on a silently edited entry** — Detects alteration. It does not prevent it, and HMAC is symmetric — an inter-organisation deployment should move to Ed25519.
- **Seal verifies under the correct key only** — Signing keys sit with the provincial depot, not the reporting facility — that is what makes the record attributable rather than merely hashed.
- **Boundary containment incl. enclaves** — Lesotho and Eswatini are separate countries with their own EPI programmes; a naive outer-ring polygon includes both and would route consignments across an international border.
- **Departure-window sensitivity of peak cargo temperature** — Uses a synthetic diurnal ambient curve, not a forecast. Establishes that dispatch timing carries a real decision — which is the transport contribution this system claims, rather than road choice.
- **Graceful degradation when the graph is absent** — Rural OSM coverage is sparsest exactly where the target clinics are, so an unroutable pair must degrade visibly rather than fail silently.
- **Road graph scale and connectivity** — National scale with acceptable connectivity.

## Open items

- **No field calibration.** Every thermal constant is synthetic or indicative. The decisive missing evidence is one real fridge holdover test: unplug an appliance with a logger inside, fit `k` from the observed curve, and plot fitted against observed.
- **No clinical investigation and no regulatory review.** This is a TRL 4 prototype and is described as one.
- **Custody sealing is symmetric (HMAC).** Fine for depot-verifies-clinic; an inter-organisation deployment needs Ed25519.
- **Province assignment is approximate** for facilities whose source supplied none (nearest centroid; demonstrably wrong for Kimberley). Exact assignment needs a spatial join against admin polygons.