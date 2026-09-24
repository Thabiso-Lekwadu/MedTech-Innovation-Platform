# ColdProof SA: suggested slide outline

Moved out of the System Report on 24 September 2026, so the report reads as a document for the panel. Numbers match the report.

| # | Slide | Key message | Visual |
|---|---|---|---|
| 1 | Title | ColdProof SA: how many minutes the vaccine has left, and proof it stayed cold | Product name, Category A, TRL 4, Track 3 |
| 2 | The invisible failure | Heat is a budget, freezing is a cliff, and the vial monitor only sees heat | Two icons: fuel gauge and cliff edge |
| 3 | The scale | 14 to 35% of fridges expose vaccine to freezing; 47% of KZN private Janssen wastage from cold-chain failure | Three statistics |
| 4 | What changed | Load shedding ended; load reduction, faults and failing appliances did not | Timeline |
| 5 | The gap | Alarms report the present; nobody knows which fridge to empty first | Existing-tools table (section 3) |
| 6 | The solution | Watch, learn, predict, rank, plan, prove | Six-step strip |
| 7 | One room, three answers | Same outage at Jozini: 6.5 minutes, 160 minutes, 2,080 minutes | Three fridge cards |
| 8 | The science, simply | Newton, latent heat, Arrhenius, freezing threshold | Warming curve with hold then decay |
| 9 | Self-calibration | Every outage is a free measurement; uncertainty shrinks with evidence | Before and after: 1.20 → 0.64 (true 0.62) |
| 10 | Triage | Evacuate, stage backup, monitor, in order, with reasons | Triage table (section 11) |
| 11 | The cause matters | Same four hours, different tails; p95 4.3 to 18.5 h | Four duration curves |
| 12 | Moving stock | Mixed loads judged by the weakest product; route priced in vaccine damage | Route map coloured by cargo temperature |
| 13 | Timing beats routing | About 2 °C from departure time; a fraction of a degree from road choice | Departure-window bars |
| 13b | Official warnings, hour by hour | SAWS warnings for the route change only the slots they overlap; orange rain makes a slot not advised | Slot table with the SAWS warnings and Advised columns |
| 14 | Proof of cold | Chain, depot seal, clinic countersignature; provisional to final | Two-state certificate |
| 15 | Safeguards | Wrong key, wrong clinic, second seal, edited copy: all refused | Checklist |
| 16 | Honesty by design | Real vs simulated, and the rules that keep them apart | Two-column table |
| 17 | Three tracks, one system | Device → AI → secure workflow | Integration diagram |
| 18 | Architecture | Offline-first, one computer, SQLite, FastAPI, Kedro, Django web platform | Layer diagram (Technical Architecture Report, section 4) |
| 19 | Evidence | 786 tests, 19 of 20 checks pass with 1 honest skip, more than 70 defects found and fixed | Numbers panel |
| 20 | Security and POPIA | No patient data, hashed handlers, sign-in with roles and a second factor, signed audit trail, gaps stated (no HTTPS hosting, no independent review yet) | Icons |
| 21 | Impact and cost | R400 to R800 per appliance, no licences, keeps running unfunded | Cost table |
| 21b | Pricing | R1,500 once-off plus R150 a month per fridge (proposed); five-year cost R10,500 | Price card |
| 22 | Growth plan | Afternoon → two weeks → three months → province, with a stop condition; dated timeline to 2029 | Four-step path and timeline |
| 22b | Team and partners | Solo founder, mLab Northern Cape incubation, planned advisory board and hires | Team card and partner list |
| 23 | The ask | Funding for field validation (about R233,200 pilot estimate), a provincial pilot district, a hardware partner, a SAHPRA opinion | Four asks |

Demonstration flow for a live session (about seven minutes): Cold Chain Monitor
with the feed running → start an outage on JOZ-FRIDGE-03 and watch it climb the
ranking → Interruption Simulator, switch the cause → Digital Twins → Plan a move
from the red panel → evaluate a mixed load, show the map and departure windows
(with SAWS warnings: the not-advised slots and the warmed ones) →
raise, seal, download the provisional PDF, confirm delivery, download the final
PDF, verify → Validation tab.

---
