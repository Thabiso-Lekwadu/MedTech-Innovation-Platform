"""Append Part B (sections 21 to 30) to TECHNICAL_ARCHITECTURE_REPORT.md.

Re-runnable: anything after the Part B marker is replaced. Tables come from
growth_data.py so they match the Word report exactly.
"""
from pathlib import Path

import growth_data as g

T = g.md_table
MD = Path(__file__).resolve().parents[1] / "TECHNICAL_ARCHITECTURE_REPORT.md"
MARK = "<!-- PART B -->"

part_b = f"""{MARK}

# Part B: Specifications for deployment, operation and growth

Part A (sections 1 to 20) describes the system as it is built today. Part B
adds the specifications a funder, a province or a regulator asks for: the
hardware, reliability, risk, support, compliance, integration, deployment,
manufacturing, measurement and growth plan. Part B was added on 20 September
2026.

> **Status rule for Part B.** ColdProof SA is not deployed anywhere. Every
> table below marks each item as in place, built, planned or an estimate.
> Nothing planned is described as done. Measured figures come from the test
> environment described in section 15.

---

## 21. Hardware specification and bill of materials

### 21.1 Probe node specification

| Item | Prototype (today) | Field unit (planned) |
|---|---|---|
| Microcontroller | ESP32 (Wi-Fi) | ESP32 (Wi-Fi) |
| Sensor | DHT22 | TMP117 (plus or minus 0.1 °C class) or SHT4x |
| Range needed | 2 to 8 °C storage, freeze detection below −0.5 °C | Same; the sensor must read below 0 °C or it cannot certify freeze-free stock |
| Reading interval | Configurable, a few minutes | Same |
| Transport | MQTT, TLS switch in firmware | MQTT over TLS, per-device credentials |
| Offline behaviour | Buffer and replay with original timestamps and sequence numbers | Same, plus battery backup |
| Power | USB supply | USB supply and Li-ion cell with charge module |
| Enclosure | Bench | Sealed enclosure, probe lead through the door seal |
| Identity | `asset_id` in firmware | Serial number and calibration record in the store |

The sensor capability rules in `sensors.py` (section 7.9) decide what a given
sensor is allowed to certify. The DHT22 reads down to −40 °C and its
plus or minus 0.5 °C accuracy only just meets the WHO PQS bar, with no margin for
drift and no traceable calibration, so it is used to develop and demonstrate,
not to certify a batch. The TMP117 (plus or minus 0.1 °C, traceable) is the
field choice.

### 21.2 Bill of materials (per node, indicative)

{T(g.BOM)}

### 21.3 Vehicle tracking

No custom hardware. Drivers run the free Traccar Client app, which posts to
`/v1/telematics/incoming`, or an existing Traccar server is polled (section 11).

---

## 22. Reliability and performance specification

### 22.1 Measured in the test environment

{T(g.MEASURED)}

### 22.2 Pilot service levels (targets)

{T(g.PILOT_TARGETS)}

### 22.3 Mechanisms behind the targets

- **No lost readings**: node buffer with sequence numbers; idempotent ingest
  (a repeated delivery is recognised, section 9.3).
- **Survives power loss**: SQLite in WAL mode (section 12.1).
- **Degrades visibly**: stale feeds raise priority; weather fallback is
  labelled; a validation check that cannot run is a SKIP, never a PASS.
- **Measurable**: `/health` and the system tab expose state; forecast scoring
  (section 7.3) produces the prediction-error KPIs automatically once real
  readings exist.

---

## 23. Risk management and incident response

### 23.1 Risk register (current version)

{T(g.RISKS)}

### 23.2 Incident severity

{T(g.SEVERITY)}

### 23.3 Response procedure

1. **Detect** through health checks, stale-feed alerts and user reports.
2. **Classify** with the severity table.
3. **Contain and communicate.** Severity 1: facility and district pharmacist
   told within one hour; fall back to the paper temperature chart.
4. **Recover and verify.** Restore, then re-run custody verification
   (`/v1/consignments/{{consignment_id}}/verify`) and the validation suite.
5. **Review** within five working days, adding an automated test for the cause
   (the same rule used for the 22 audit fixes in section 16).

A breach of personal information is reported to the Information Regulator and
affected people under POPIA section 22. The procedure is written and has not
yet been run in the field.

---

## 24. Maintenance, support and release specification

### 24.1 Support levels (planned)

{T(g.SUPPORT_LEVELS)}

### 24.2 Maintenance schedule (planned)

{T(g.MAINTENANCE)}

### 24.3 Release process

1. Change made on a branch; full test suite (599 tests) and dashboard harness
   (8 scenarios, 32 structural checks) must pass.
2. `kedro run --pipeline analysis` and the validation suite re-run.
3. Installed at one site first; watched for one working day.
4. Rolled out; the previous build is kept for rollback.

### 24.4 Tools already in place

`--check-keys` credential check, `/health`, the stale-feed and fallback flags,
appliance retire and restore without losing history, and a single-file
database that can be copied as a backup.

---

## 25. Regulatory and POPIA compliance matrix

### 25.1 Requirements

{T(g.COMPLIANCE)}

### 25.2 POPIA conditions

{T(g.POPIA_CONDITIONS)}

### 25.3 Personal information held

| Data | Personal? | Handling |
|---|---|---|
| Patient data | Not held | No fields exist |
| Staff who dispatch or receive | Pseudonymised | Salted one-way hash of the staff number |
| Vehicle positions | Linked to a driver indirectly | Tied to an asset id; retention limit planned |
| Facility and appliance data | No | Public register and configuration |

### 25.4 Medical device position

The system assesses stored stock and makes no decision about a patient. Our
reading is that it is not a medical device. That is our view only; a SAHPRA
opinion will be requested before deployment. If it is classified as a device,
the path is SAHPRA's classification guidance, its 2025 guidance on AI and
machine-learning enabled devices, an ISO 13485 quality system and a section
22C establishment licence. The separation in section 7.14 (the language model
explains, the deterministic engine decides) is the key design fact for that
discussion.

---

## 26. Health-system integration specification

### 26.1 Interfaces

{T(g.INTERFACES)}

### 26.2 Stock disposition message

Built by `to_epi_stock_event` in `custody_record.py` (section 7.11) from a
sealed certificate. It carries the consignment, product and facility, the
disposition (usable, review or discard) with its reason code and detail, the
mean kinetic temperature, the share of the VVM budget used, whether a freeze
event occurred, the evidence head hash and signature, and the seal time. Field
names follow a generic stock-adjustment message and have to be mapped to
whichever system the province runs (Stock Visibility System or RxSolution)
when a provincial test instance is available.

### 26.3 Planned standards work

- National Health Normative Standards Framework for Interoperability as the
  governing profile.
- HL7 FHIR: `Device` (probe and appliance), `Observation` (temperature
  reading), `SupplyDelivery` (consignment with verdict).
- Monthly district indicators: excursions, freeze events, doses at risk,
  reading completeness.

### 26.4 Workflow integration

{T(g.WORKFLOW_CHANGE)}

---

## 27. Deployment and operational requirements

### 27.1 Infrastructure

{T(g.INFRA)}

### 27.2 Staffing

{T(g.STAFFING)}

### 27.3 Current deployment status

Not deployed at any site. Demonstration data is simulated (`local_sim`) and
attached to real register entries such as Jozini Clinic, Manguzi Hospital
Clinic and the Northern Cape Provincial Depot. None of these facilities has
equipment installed or is involved.

### 27.4 Staged rollout

{T(g.ROLLOUT)}

### 27.5 Pre-pilot hardening checklist

- [ ] Rotate both disclosed keys (section 19).
- [ ] User login and role-based access on the service.
- [ ] Restrict CORS to the district network.
- [ ] HTTPS reverse proxy for HTTP ingest and telematics.
- [ ] Ed25519 signatures for certificates.
- [ ] Vehicle position retention period and pruning job.
- [ ] Information Officer registered with the Information Regulator.
- [ ] SAWS warnings adapter verified against the live feed.

---

## 28. Manufacturing and production plan

### 28.1 Production stages

{T(g.PRODUCTION)}

### 28.2 Per-unit quality steps

""" + "\n".join(f"{i}. {s}" for i, s in enumerate(g.QC_STEPS, 1)) + f"""

### 28.3 Cost and pricing

{T(g.UNIT_ECONOMICS)}

Prices are a proposal for the pilot and have not been agreed with a customer.

### 28.4 Indicative pilot budget

{T(g.PILOT_BUDGET)}

---

## 29. KPIs and measurement

{T(g.KPIS)}

### 29.1 Studies done and planned

{T(g.STUDIES)}

---

## 30. Growth plan and organisation

### 30.1 Timeline

{T(g.ROADMAP)}

### 30.2 Partners

{T(g.PARTNERS)}

### 30.3 Governance and team

Today: one founder (Thabiso Lekwadu, Tech Trail Digital Solutions) with
incubation and mentorship from mLab Northern Cape. Every change passes the
test suite and harness; thresholds are version-controlled; open risks are
listed in section 18.

{T(g.ADVISORY)}

{T(g.HIRING)}

### 30.4 Not yet done

""" + "\n".join(f"- {s}" for s in g.GAPS) + "\n"

text = MD.read_text(encoding="utf-8")
if MARK in text:
    text = text[: text.index(MARK)].rstrip() + "\n\n"
else:
    text = text.rstrip() + "\n\n---\n\n"

contents_old = "20. Appendix: glossary and key constants\n"
contents_new = contents_old + """
**Part B: specifications for deployment, operation and growth**

21. Hardware specification and bill of materials
22. Reliability and performance specification
23. Risk management and incident response
24. Maintenance, support and release specification
25. Regulatory and POPIA compliance matrix
26. Health-system integration specification
27. Deployment and operational requirements
28. Manufacturing and production plan
29. KPIs and measurement
30. Growth plan and organisation
"""
if "**Part B:" not in text:
    assert contents_old in text
    text = text.replace(contents_old, contents_new, 1)
    text = text.replace("| Report date | 18 September 2026 |",
                        "| Report date | 18 September 2026 (Part B added 20 September 2026) |", 1)

MD.write_text(text + part_b, encoding="utf-8")
print("written", MD, len((text + part_b).splitlines()), "lines")
