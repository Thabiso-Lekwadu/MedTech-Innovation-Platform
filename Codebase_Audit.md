# Codebase audit — `nc_coldchain_kedro/` and `files/`

**Module-by-module, mapped against the MedTech Challenge requirements.**
Companion to `Application_Dossier.md`. 14 September 2026.

---

## Coverage

**Read in full or in structure this pass:** `README.md` (19.9k), `catalog.yml`,
`parameters.yml`, `pipeline_registry.py`, `hooks.py`, `_common.py`, all eight
pipeline node modules, `preprocessing/graph_build.py`, `app/backend/main.py` and
its `api`/`schemas`/`services` subtrees, `app/frontend/streamlit_app.py`
(structure), `app/live_backend.py` (structure + targeted reads),
`mqtt_bridge.py`, `local_probe_feed.py`, `fast_nc_roads.py`, the four test
modules, `DATA_DICTIONARY.md`, `metrics_explained.md`, `validation_report.md`,
`Spoilage.md`, `ReadMe.md`, `vrp_simulation_generator.py` (structure + thermal
model), the hardware photographs, and `Feed.png`.

**Not read:** `nc_road_network_improved.py` (36k) and `nc_road_network.py` (36k)
beyond their public interface, `live_frontend.py` (103k) beyond structure, the two
notebooks, `Report.tex`/`Report.Rmd`. None of them change the conclusions below —
they are graph construction, an older UI, and report sources.

---

## Two corrections to my first pass

### Correction 1 — I under-rated your Track 2 case. There is a real LLM.

I flagged "a judge may ask where the AI is" as the main weakness of the Track 2
claim. I had not read `live_backend.py` closely enough. It runs
**Qwen2.5-1.5B-Instruct locally, in-process, via `transformers`, CPU-only, loaded
lazily with a deterministic fallback memo** when the dependency is absent
(`HF_STRATEGY_MODEL`, line 432; `hf_pipeline("text-generation", ...)`, line 537).

That is not a bolt-on. It is a **genuinely offline, edge-resident language model**,
which matches Track 2's own wording — *"Technologies designed for
resource-constrained environments, including offline or edge-based AI
capabilities, are particularly encouraged"* — almost word for word. Very few
applicants will have that. Lead with it.

**One safety condition, and it is not optional in a health context.** Today the
Qwen layer writes a business-strategy memo. In a vaccine application the same
prose sits next to a clinical-adjacent instruction, and a panel will ask what
stops it inventing one. Draw the boundary explicitly, in the application and in
the code:

> The deterministic risk engine makes every disposition and triage decision. The
> language model only renders an explanation of a decision already made, from
> figures it is passed and never re-derives. It cannot alter a disposition, and
> the system operates fully without it.

That last clause is already true — the fallback memo exists. Say so. It converts
the LLM from a liability into evidence of safe AI design.

### Correction 2 — the hardware is a bigger problem than I said. Please confirm what physically exists.

I told you to swap the DHT22. Looking at the actual evidence, the question is
prior to that: **is there a physical node at all?**

| Evidence | What it shows |
|---|---|
| `README.md` §12b | The provenance tag is **`wokwi_hardware`** vs `local_sim`. Wokwi is a **browser-based ESP32 simulator**, not a device. |
| `mqtt_bridge.py` docstring | "Subscribes to the temp/humidity topics the **Wokwi ESP32** publishes to on test.mosquitto.org" |
| `Feed.png` | Bridge forwarding `15.4C / 57.5%` **identically, ~25 times in a row**. Real DHT sensors jitter every reading; a Wokwi slider does not. |
| `connection.jpeg` | An **Arduino Uno-form-factor board** (USB-B, DC barrel jack, "ANALOG IN"/"DIGITAL PWM" silkscreen) — not an ESP32 — with a **blue DHT11** and a second module lying **unconnected** beside it. |
| `metrics_explained.md` §7 | "a stand-in for what a real cargo-interior sensor would show **once hardware is wired up, since without one**, ambient weather is used" |
| `local_probe_feed.py` | A scripted 180-second loop fabricating a −18 °C → +10 °C → recovery story. |

Two things follow.

**(a) The DHT11 cannot do this job at all.** Its range is **0–50 °C** and its
accuracy **±2 °C**. It physically cannot read below zero — so it cannot detect the
freeze excursion that is now your single best differentiator (Dossier §3.3) — and
±2 °C across a 6 °C-wide window is not a measurement. This is worse than the DHT22
I flagged. The TMP117 recommendation stands and is now urgent.

**(b) Your TRL 4 claim rests on "a working hardware node."** If the only node that
has ever produced a reading is a Wokwi simulation, then the honest Track 1 status
is *"architecture and ingestion path demonstrated against a simulated device;
physical node in build."* That is still Category A — §11.3 accepts a
"prototype, proof-of-concept, or validated technology" — but it must be stated
that way. **Only you know what is on your desk.** If a wired physical node has
produced real readings, say so and photograph it wired and running; if not, do not
let the word "hardware" carry an implication the bench cannot support.

**Credit where it is due:** the codebase is more honest than the report was. It
tags every reading's provenance and the dashboard states plainly whether a
temperature is a genuine probe or a simulated fallback. That discipline is an
asset — see §4(c) below.

---

## Module map — `nc_coldchain_kedro/`

Verdict key: **KEEP** as-is · **ADAPT** small change · **REWORK** substantial ·
**REPLACE** · **CUT**

### Pipeline core

| Module | What it does | Challenge relevance | Verdict | Effort |
|---|---|---|---|---|
| `pipeline_registry.py` | Assembles 8 pipelines into a DAG; exposes a `rebuild` slice | Evidence of a connected data product, §4.2 | **ADAPT** — add `storage_risk` pipeline | 30 min |
| `conf/base/parameters.yml` | Every operational constant, nothing hard-coded in nodes | **Strong §7 "technical robustness" evidence.** Also the single biggest domain-pivot surface | **REWORK** — `breach_threshold_c: -18.0` → 2–8 °C window; `shipment_value_rand` → dose counts; towns → facilities; add interruption windows | 2 h |
| `conf/base/catalog.yml` | Every dataset declared with a layer; no hard-coded paths | Data governance evidence | **ADAPT** — add potency/storage/certificate datasets | 45 min |
| `hooks.py` | `CredentialsToEnvHook`, `PipelineTimerHook`, **`LineageHook`** appending every dataset save to `data_lineage.log` | **Under-used.** This is an audit trail — see §4(b) | **KEEP** | — |
| `_common.py` | Geodesic distance, spoilage edge cost, point-in-polygon, graph build/reweight, Dijkstra | Generic utilities | **ADAPT** — `point_in_boundary` needs a national polygon | 30 min |
| `settings.py`, `__main__.py` | Kedro wiring | — | **KEEP** | — |

### Pipelines

| Pipeline | What it does | Challenge relevance | Verdict | Effort |
|---|---|---|---|---|
| `data_extraction` | Town registry, boundary, **full-SA Geofabrik download then bbox clip**, live weather (gated), synthetic driver reports | Going national is mostly a **config change** — see Dossier §6 item 7 | **ADAPT** — new bbox, new `osm_road_path`, HDX facility loader | 3 h |
| `synthetic_data` | Generates Streams A/B/C through the real generator, lands them in `01_raw`, flows them through the same path as real data | **Excellent §4.2 framing:** synthetic data is a first-class, audited citizen, not a shortcut | **ADAPT** — generate fridge traces and interruption windows instead of road/weather | 3 h |
| `preprocessing` | Cleaning, tiered imputation, graph build (OSM or synthetic) | Core | **ADAPT** | 2 h |
| `data_audit` | Range checks, outliers, duplicates, missingness; **`rebuild_triggers`** (any node delta, or >5% mean edge-weight shift, forces a rebuild) | **Under-used.** This is change control — see §4(b) | **KEEP** + reframe | — |
| `graph` | `validate_graph` **raises** on structural problems; publishes metrics | Fail-loud posture, §7 | **KEEP** | — |
| `graph_optimization` | Searches candidate thermal/mech weight blends; SHA-1 config fingerprint; versioned publish | Reusable for tuning the potency model's weights | **ADAPT** | 1 h |
| `monte_carlo` | Resolves OD pairs, integrates Newton cooling, breach probability + VaR | **The engine to generalise.** Integrator is domain-neutral | **REWORK** — swap `_spoilage_loss_fraction` for `potency.ExposureState`; add the stationary branch | 3 h |
| `reporting` | `simulation_report`, `system_status`, `graph_change_report` | Operator-facing summaries | **ADAPT** | 1 h |

### Application layer

| Module | What it does | Challenge relevance | Verdict | Effort |
|---|---|---|---|---|
| `app/live_backend.py` (154k) | **The real product.** 17 endpoints; Q10 thermal risk; 2 s recompute; Traccar GPS; **Qwen LLM**; sensor ground-truth override | Everything. Also 154k lines in one file | **REWORK, surgically** — do *not* refactor it before the deadline | 6 h |
| ↳ `/v1/simulation/compare-slots` + "Executive Departure-Slot Recommendation Matrix" | Scores departure windows against forecast conditions | **You already built the transport story the pivot needs.** See §4(h) | **ADAPT** — relabel to vaccine dispatch windows | 1 h |
| ↳ Qwen strategy layer (l.426–560, 2450+) | Offline CPU LLM writing an advisory memo, fail-soft | **The strongest Track 2 evidence in the repo** — with the boundary in Correction 1 | **ADAPT** — new prompts, explicit "explains, never decides" | 2 h |
| ↳ `SENSOR_STALE_SECONDS = 30` ground-truth override | A fresh probe reading suppresses the model; model resumes when readings stop | Sensor-fusion arbitration — reuse **unchanged** for fridges | **KEEP** | — |
| `app/backend/main.py` + `api/`, `schemas/`, `services/` | Artifact-serving API. **The three subdirectories are empty `__init__.py` stubs** | The "clean architecture" backend is a skeleton; do not present it as an implemented layer | **KEEP** (small, correct) | — |
| `app/frontend/streamlit_app.py` (91k) | 5 tabs: Tracker, Reporting Desk, Prediction, AI Report, Weather | Demo surface; screenshots come from here | **REWORK** — fridge grid, triage panel, custody timeline | 5 h |
| `app/live_frontend.py` (103k) + `.bak` + `.rej` | Older/parallel UI, with a **failed patch artifact** (`.rej`) committed | A `.rej` file in a submitted repo looks careless | **CUT** — archive | 10 min |
| `app/mqtt_bridge.py` | Wokwi → MQTT → FastAPI bridge on **`test.mosquitto.org`, port 1883, no auth, no TLS** | **Security problem** — see §3 | **REWORK** | 2 h |
| `app/local_probe_feed.py` | Scripted demo curve, self-tags `local_sim` | Honest provenance; useful demo fallback | **ADAPT** — retarget to 2–8 °C | 30 min |
| `app/vrp_simulation_generator.py` / `legacy/` | Thermal model, MC solver, validation suite, synthetic streams | The physics core | **ADAPT** — constants and loss function | 2 h |
| `docker-compose.yml`, `Dockerfile`, `docker/` | pipeline → live-backend → live-frontend | Deployment evidence, §6 | **KEEP** | — |

### Tests

| Module | What it does | Verdict |
|---|---|---|
| `tests/integration/test_end_to_end_logic.py` | Runs **every node function in dependency order without the Kedro runtime**, from the real `parameters.yml` — CI-able acceptance test | **KEEP.** Submittable evidence of engineering maturity |
| `tests/pipelines/test_graph_and_optimization.py`, `test_preprocessing.py`, `tests/app/test_backend_contract.py` | Unit and contract tests | **ADAPT** |

### `docs/`

**Empty.** The README carries everything. Fine, but do not list a docs folder as a
deliverable.

---

## Module map — `files/`

This folder is **prototype archaeology**: earlier standalone scripts, later
vendored into `nc_coldchain_kedro/src/nc_coldchain/legacy/`.

| File | Status | Verdict |
|---|---|---|
| `DATA_DICTIONARY.md` | 43,424 segments documented column by column, with provenance and honest limitations | **KEEP — submit it.** See §4(a) |
| `metrics_explained.md` | Every dashboard metric, its formula, and the constants behind it | **ADAPT — submit it.** Model transparency evidence |
| `validation_report.md` | 6 checks, 3 PASS / 1 WARN / **2 FAIL**, with root-cause analysis | **KEEP — submit it.** See Dossier §0.1(c) |
| `Spoilage.md` | Fish CCVI framework + pitch script; contains a stray CJK character (`固定`) | **CUT** — wholly fish-domain; superseded by `potency.py` |
| `fisheries_coldchain_optimizer.py` | Early prototype; `SHIPMENT_VALUE_RAND = 450_000  # rock lobster` | **CUT** — archive |
| `network_route_optimizer.py` | Early prototype, incl. an unused `integrate_ml_risk` hook | **CUT** — archive |
| `nc_road_network.py` (36k) | Superseded by `legacy/nc_road_network_improved.py` | **CUT** — archive |
| `fast_nc_roads.py` | Standalone NC extractor; **ported into `data_extraction/nodes.py`** | **CUT** — archive |
| `live_backend.py`, `live_frontend.py`, `live_pipeline.py`, `mqtt_bridge.py`, `local_probe_feed.py`, `vrp_simulation_generator.py`, `weather_engine.py`, `nc_boundary.py` | Duplicates of the `nc_coldchain_kedro/` copies, at **different sizes** (e.g. `live_backend.py` 148k here vs 154k there) | **CUT** — two divergent copies of a 150k-line backend is a real hazard. Keep the Kedro one |
| `system_validation_test.py` (35k) | Produces `validation_report.md` | **ADAPT** — re-run on the new models |
| `Data_Audit.ipynb`, `Visualization_Simulation.ipynb` (7.4 MB) | Audit methodology and visuals | **KEEP** — export figures; do not ship the 7.4 MB notebook |
| `northern_cape_roads.gpkg` (52 MB), `extracted_full_roads.parquet` (33 MB), `nc_road_graph.pkl` (25 MB) | NC-scoped artifacts | **CUT from the submission** — regenerate nationally. Do not upload 110 MB of province-scoped geodata |
| `synthetic_*.csv` | Seeded demo streams | **ADAPT** |

> **The duplication is the headline risk in `files/`.** Two divergent copies of a
> 150k-line backend, and a `.rej` patch artifact in the other tree, mean an edit
> can land in the copy that is not running. Pick `nc_coldchain_kedro/` as the one
> true tree and move `files/` to `_archive/` before you touch anything else.

---

## What you are under-using

Seven things already in the repo that are strong Challenge evidence and are
currently framed as engineering housekeeping. **Reframing these costs nothing and
is worth more than most of the new code on the punch list.**

**(a) `DATA_DICTIONARY.md` is the best single artefact you have.** It discloses
that only **3.0% of road segments carry a real speed limit** and that the other
97% are imputed through a documented 5-tier fallback with an auditable
`speed_source` column on every row. And it says this, in your own words:

> "A documented, **not statistically fitted**, relative vibration/surface-damage
> risk multiplier... This is a modelling assumption stated explicitly as such — if
> asked by a judge, say so plainly rather than presenting it as measured."

That is exactly the epistemic discipline Health Technology Assessment rewards and
exactly what §7's "technical robustness" criterion is probing. Submit it.

**(b) Your audit + rebuild-trigger + versioning loop is a quality management
system, and you are calling it MLOps.** `data_audit` with `rebuild_triggers`
(any node delta, or >5% mean edge-weight shift, forces a rebuild) + `LineageHook`
appending every dataset save to `data_lineage.log` + SHA-1 config fingerprinting +
`graph_version` in `optimal_graph_metadata` + `graph_change_report.json` =
**change control, configuration management and a traceable audit trail.**

In a medical context that vocabulary is the backbone of ISO 13485 §4.2.5 and of
any future SAHPRA quality-system conversation (Dossier §4.4). Rename the section,
not the code. This is the cheapest credibility in the entire repo.

**(c) Provenance tagging is a patient-safety property.** `probe_origin`
(`wokwi_hardware` / `local_sim`), surfaced in the dashboard's Data Feed Source
line, means the system will not let a simulated reading masquerade as a real one.
For a device informing a discard decision, "the system knows which readings it can
trust and says so" is a safety argument. State it as one.

**(d) Fail-loud is a design posture worth naming.** `allow_synthetic_fallback:
false` so a synthetic graph can never ship by accident; `validate_graph` raises
rather than warns; `app/backend/main.py` returns **503 rather than fabricating**
("the frontend must never show a graph the pipeline has not produced"). That
sentence belongs in your application verbatim.

**(e) The sensor ground-truth override is reusable as-is.** A fresh probe reading
within `SENSOR_STALE_SECONDS` **is** the truth and suppresses the model; the model
resumes only when readings stop. That arbitration policy transfers to a fridge
without modification, and it is a better answer than most commercial loggers give.

**(f) `test_end_to_end_logic.py` runs the whole DAG without Docker or the Kedro
runtime**, from the real parameters file. That is a CI-able acceptance test for a
data product. Mention it under §11.5 "technical assessments".

**(g) You already built the transport story the pivot needs.**
`/v1/simulation/compare-slots` and the **"Executive Departure-Slot Recommendation
Matrix"** in the Prediction tab score *departure windows* against forecast
conditions. In Dossier §3.2 I argued the transport contribution should be reframed
from road choice (which your own validation shows gains 0.4%) to **departure-window
selection** — and it turns out that feature exists and works. This is a relabel
from "which slot for the fish truck" to "which slot for the vaccine run", not a
build. **~1 hour for what I had scoped as a new capability.**

---

## New problems this pass found

| # | Problem | Why it matters | Fix |
|---|---|---|---|
| 1 | **MQTT on `test.mosquitto.org`, port 1883, no auth, no TLS, plaintext topics** | §7 scores "technical support & **security robustness**"; §3.3 makes POPIA-compliant exchange a Track 3 criterion. A public test broker anyone can subscribe to is indefensible in a health submission | Move to a private broker with TLS + per-device credentials (Mosquitto with certs, or HiveMQ Cloud free tier). **~2 h.** At minimum, document it as a known limitation with the mitigation named |
| 2 | **Two divergent copies of a 150k-line backend** (`files/` vs `nc_coldchain_kedro/app/`), plus a committed `.rej` patch artifact | Edits can land in the copy that is not running | Archive `files/`. **~30 min** |
| 3 | **Internal inconsistency in the temperature domain** — Kedro MC breaches at **−18 °C** (frozen); the live dashboard simulator runs **3.0 → 4.5 °C with a 10.6 °C spike** (chilled) | Two different cold chains in one system. A judge who opens both will ask | Resolve to the 2–8 °C window everywhere. *Silver lining: the dashboard is already near the vaccine band, so its demo curve needs only retuning* |
| 4 | **DHT11 cannot read below 0 °C** (range 0–50 °C, ±2 °C) | Cannot detect the freeze excursion that is your headline differentiator | TMP117. Order today |
| 5 | **110 MB of NC-scoped geodata** in the repo | Province-scoped artifacts contradict a national claim; and never upload them | Regenerate nationally; exclude from the submission bundle |
| 6 | **README "Known limitations"** says the OSM download, `build_clean_network` and the live app were "**not runnable in the authoring sandbox**" and asks the reader to verify the graph is thousands of nodes, not the ~30-node synthetic one | If a judge reads your README, they read this | Verified: `validation_report.md` reports 63,346 nodes / 68,974 edges and `nc_road_graph.pkl` is 25 MB, so the real graph did build. **Update the README** — the caveat is stale and reads worse than the truth |

---

## Revised effort estimate

The audit moved the numbers in both directions.

**Cheaper than the Dossier assumed**
- Departure-window scoring: **already built** (−4 h)
- National graph: config change on an existing full-SA download (−2 h)
- Quality-management framing: reframing, not building (−0 h, high value)

**More expensive than the Dossier assumed**
- MQTT security: not previously scoped (+2 h)
- Archiving `files/` and resolving the duplicate backend (+1 h)
- Resolving the −18 °C / +5 °C inconsistency across both trees (+1 h)
- Hardware: potentially building a first physical node, not swapping a sensor (**+unknown — depends on what is on your desk**)

**Net:** roughly neutral on software, with the hardware question now the critical
path. Order the TMP117 today and tell me what physically exists.

---

## Three additions to the punch list

**14. Archive `files/` to `_archive/` and delete `live_frontend.py.rej`.** Do this
*first* — before any other change — so every subsequent edit lands in the tree
that actually runs. **~30 min.**

**15. Secure the MQTT path.** Private broker, TLS, per-device credentials. If time
runs out, document it as a known limitation with the mitigation named — an
applicant who identifies their own security gap scores better than one who ships a
public test broker silently. **~2 h.**

**16. Rewrite the README's "Where is the AI?" and "Known limitations" sections.**
The first undersells a genuinely offline edge LLM; the second is stale and
self-deprecating about a graph that demonstrably built. **~45 min.**
