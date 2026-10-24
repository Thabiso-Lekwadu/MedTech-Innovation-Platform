# ColdProof SA: Technical Architecture Report

> **Update, October 2026.** The transformer language model described in earlier versions of this document has been removed, and a machine-learning breakdown-prediction model has been added beside the digital twin (`docs/ML_BREAKDOWN_MODEL.md`). Where this document still mentions the language model, read it as historical.

**Predictive cold-chain integrity for vaccines and perishable medicines, nationally.**

| | |
|---|---|
| Product | ColdProof SA |
| Competition | 2026 South Africa MedTech Innovation Challenge (DSTI / Innovation Bridge) |
| Entry | Category A, TRL 4, **Track 3 primary** (Secure Workflow and Referral Systems), with Track 1 (device) and Track 2 (AI) integrated |
| Report date | 18 September 2026 (Part B added 20 September; stock batches, the live estate and the second audit added 24 September 2026) |
| Code base | `MedTech-Innovation` (Kedro project `coldproof_sa`, version 0.1.0) |
| Verification state | 786 automated tests across 36 modules passing (24 September 2026); validation suite 19 PASS, 0 FAIL, 1 SKIP of 20; `kedro run --pipeline analysis` 15 of 15 nodes; the service's HTTP endpoints exercised with no server errors. The Streamlit dashboard and its render harness have since been retired |
| Audience | Technical judges, engineering reviewers, deployment partners |

---

## Contents

1. Executive technical summary
2. System context
3. Architectural principles
4. Logical architecture
5. Deployment architecture
6. Repository structure and code metrics
7. The domain library, module by module
8. The data pipeline (Kedro)
9. The service layer (FastAPI)
10. The operator interface (web platform)
11. Field and edge components
12. Data architecture
13. Key runtime flows
14. Security architecture
15. Quality engineering and verification
16. Pre-deployment audit: defects found and fixed
17. Configuration reference
18. Known limitations and technical debt
19. Technical roadmap
20. Appendix: glossary and key constants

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

---

## 1. Executive technical summary

ColdProof SA watches the refrigerators, cooler boxes and vans that hold vaccines,
learns how each individual appliance behaves, predicts how many minutes each one
has before the stock inside it is at risk, plans stock movements around
temperature, and issues a two-party, tamper-evident certificate proving a
consignment stayed cold.

Architecturally it is a **layered, offline-first Python system** built around a
framework-free domain library:

| Layer | Technology | Role |
|---|---|---|
| Edge | LoRaWAN probe node and room sensor (ESP32-S3 + SX1262 + TMP117, local alarm); Wi-Fi ESP32 for development; Traccar Client on a phone | Produce temperature readings and vehicle positions, each with its provenance |
| Ingest | LoRaWAN gateway → ChirpStack v4 (on the server, EU868) → LoRaWAN bridge; MQTT bridge (TLS, per-device credentials) for Wi-Fi development nodes; OsmAnd HTTP endpoint | Carry readings and positions into the service |
| Service | FastAPI (71 endpoints, token required on every route but `/health`) | Real-time state, prediction, learning, planning, custody, verification |
| Domain library | Pure Python on NumPy, pandas, NetworkX (24 modules, about 14,000 lines) | All the science: potency, storage risk, digital twins, routing, custody, validation |
| Batch pipeline | Kedro 0.19.15 (7 pipelines, 27 nodes) | Reproducible national data layer and offline analysis |
| Persistence | SQLite in WAL mode (schema v5, 12 tables) plus Kedro catalog artefacts | Durable record of readings, forecasts, calibrations, custody chains |
| Presentation | Django 5.2 web platform (12 tabs shown by role, served by Waitress on 127.0.0.1:8080) with a hand-built Leaflet route map | Signed-in, role-based operator interface with an audit trail |
| Explanation | Deterministic briefing template (`lib/briefing.py`) | Restates decisions the engine has made |
| Breakdown prediction | scikit-learn gradient-boosted discrete-time survival model, continuously retrained (`lib/breakdown/`) | Which appliance is likely to break down, and when |

Scale of the real data it runs on:

| Dataset | Size |
|---|---|
| Health facilities | 1,831 (1,796 from the HDX / HOT OSM export, 35 verified seed facilities), all 9 provinces |
| National road graph | 1,621,795 nodes and 1,668,899 edges; main component 1,607,796 nodes and 1,656,058 edges; 271,549 km of road; 0.86% stranded |
| National boundary | OSM relation simplified to 4,746 vertices at about 111 m, Lesotho as an interior ring |
| Product catalogue | 10 products (9 EPI vaccines plus whole blood / red cells) |
| Demonstration estate | 7 configured appliances across 5 facilities in 3 provinces |

Three properties define the architecture more than any single component:

1. **The deterministic engine decides; everything else explains or records.**
   Every disposition (`usable`, `review`, `discard`) comes from explicit
   published physics. The language model is fenced out of the decision path.
2. **Provenance is a safety property.** Every reading carries its origin to disk.
   Simulated evidence can make the system more cautious and can never make it
   less cautious.
3. **The system fails loud and degrades honestly.** No graph means flagged
   straight-line estimates. No weather means labelled climatology. A skipped
   validation check is reported as SKIPPED, never as PASS.

---

## 2. System context

```mermaid
flowchart LR
    subgraph Field
        P[Probe node<br/>ESP32 + sensor]
        V[Vehicle phone<br/>Traccar Client]
        TS[Existing Traccar server]
    end
    subgraph External data
        HDX[HDX health facilities]
        GF[Geofabrik OSM roads]
        NOM[Nominatim boundary]
        OWM[OpenWeatherMap]
        OM[Open-Meteo]
        SAWS[SAWS weather warnings<br/>via AfriGIS]
    end
    subgraph ColdProof SA
        CS[ChirpStack<br/>LoRaWAN network server]
        LB[LoRaWAN bridge]
        API[FastAPI service]
        DB[(SQLite record)]
        K[Kedro pipeline]
        UI[Web platform<br/>Django, sign-in and roles]
    end
    subgraph Consumers
        NURSE[Nurse / pharmacy assistant]
        DP[District pharmacist]
        QM[Quality manager / auditor]
        SVS[Provincial stock system<br/>SVS / RxSolution]
    end
    P -- LoRa 868 MHz via gateway --> CS -- MQTT on localhost --> LB --> API
    V -- OsmAnd HTTP --> API
    TS -- REST poll --> API
    HDX & GF & NOM -. coldproof-build .-> K
    OWM & OM & SAWS --> API
    K -- catalog artefacts --> API
    API <--> DB
    UI <--> API
    NURSE & DP & QM --> UI
    API -- disposition event + evidence hash --> SVS
```

| Actor | What they need from the system |
|---|---|
| Nurse or pharmacy assistant | One screen saying which appliance to deal with first, and how long they have |
| District or provincial pharmacist | What stock to move, where, by which road, and at what hour |
| Cold-chain or quality manager, auditor | Proof that a consignment stayed cold, checkable independently |
| Programme manager | How accurate the predictions have actually been |
| Provincial stock system | A disposition event carrying the evidence hash that justifies it |

---

## 3. Architectural principles

These are enforced in code and in tests, not stated as intentions.

| Principle | How it is enforced |
|---|---|
| Nothing operational is hard-coded in a node | Every threshold, seed, path, bbox, product constant and appliance lives in `conf/base/parameters.yml`. The bbox is written once. |
| One artefact, one path | `conf/base/catalog.yml` is the single place a path is written. The service reads the same files the pipeline writes. |
| The domain library holds no framework import | `coldproof_sa.lib` imports no Kedro and no FastAPI. The science runs in a notebook, a test or the service unchanged. Pipelines are thin wrappers. |
| A degraded run says so | `graph_metrics.available`, `system_status.degraded` and `/health.degraded` carry every degradation. `runtime.strict: true` turns any degradation into a hard failure. |
| A SKIP is never a PASS | The validation suite reports skips separately with what each check does not demonstrate. |
| Simulated data can never pass as real | `probe_origin` on every reading; twins fed only simulation report `synthetic_only` permanently; the accuracy metrics exclude simulated observations by default. |
| A sensor cannot certify what it cannot measure | A capability registry qualifies every verdict. A freeze-blind probe on a freeze-sensitive product yields `review / freeze_detection_unavailable`. Qualification can only hold a verdict back. |
| Uncertainty travels with every number | Margins are computed from the fast end of the decay-constant interval. |
| The network is opt-in | `kedro run` makes no network call. Downloads live in `coldproof-build`. `tests/conftest.py` blocks network access in the test suite. |
| Providers fail closed | Each weather provider returns a whole reading or nothing. Warnings cannot be estimated into existence. |
| Removal destroys nothing by default | `DELETE /v1/assets/{id}` decommissions; purge is a separate, confirmed, reported act. |
| The custody record is a record | Chains live in the database, verification recomputes from rows on disk, a broken chain is shown and never discarded. |

---

## 4. Logical architecture

```mermaid
flowchart TB
    subgraph Presentation
        D[web/ platform<br/>12 tabs, by role]
        RM[route_map.py<br/>Leaflet]
    end
    subgraph Service["Service (app/backend.py)"]
        R[REST endpoints]
        ST[In-memory state<br/>AssetState, CHAINS, TRACKS]
        AC[Auto-calibration loop]
        FC[Forecast and score loop]
    end
    subgraph Library["Domain library (coldproof_sa.lib)"]
        POT[potency]
        SR[storage_risk]
        DT[digital_twin]
        PR[priority]
        RT[routing + road_names]
        TP[trip_planner]
        TM[telematics]
        SE[sensors]
        WE[weather_engine + saws]
        CR[custody_record + certificate_pdf + pdf]
        STO[store]
        VAL[validation]
        BR[briefing]
        ML[breakdown: survival model + MLOps]
        FAC[facilities + sa_boundary]
    end
    subgraph Pipeline["Kedro pipelines"]
        PF[facilities] --> PRN[road_network]
        PF --> PDA[data_audit]
        PRN --> PRT[routing]
        PDT[digital_twin] --> PSR[storage_risk]
        PSR & PRT --> PREP[reporting]
    end
    D --> R
    R --> ST
    R --> Library
    Pipeline --> Library
    Library --> STO
```

The dependency direction is strict: presentation depends on the service, the
service and the pipeline depend on the library, and the library depends on
nothing in the project above it. `road_network` alone pulls the optional
geospatial stack, and only on the graph-build path.

---

## 5. Deployment architecture

### 5.1 Reference deployment: one machine

The whole system runs on one ordinary computer, which is the point for a clinic
or district office with unreliable power and connectivity.

| Process | Command | Port |
|---|---|---|
| Service | `uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000` | 8000 |
| Web platform | `uv run python web/serve.py` (Waitress) | 8080 |
| Probe feed (demo) | `uv run python -m app.local_probe_feed --all` | none |
| LoRaWAN bridge (hospitals) | `uv run python -m app.lorawan_bridge` | reads ChirpStack's broker on 127.0.0.1:1883 |
| ChirpStack (hospitals) | `docker compose --env-file lorawan.env up -d` in `deploy/lorawan/` | gateway UDP 1700; console 127.0.0.1:8081 |
| MQTT bridge (Wi-Fi development nodes) | `uv run python -m app.mqtt_bridge` | broker 8883 (TLS) |
| Traccar poller (optional) | `uv run python -m app.traccar_client --server <url>` | none |

Environment: Python 3.11 managed by `uv` (`requires-python >=3.10,<3.14`).
Install with `uv sync --extra app --extra web` for the service and platform,
`--extra geo` to build the road graph. A bare
`uv sync` removes the extras, which is a documented trap (section 16).

### 5.2 Container deployment

`Dockerfile` (multi-stage, `ghcr.io/astral-sh/uv:python3.11-bookworm-slim`, GDAL
for the geo extra) and `docker-compose.yml`:

| Service | Purpose | Notes |
|---|---|---|
| `pipeline` | One `kedro run` | Mounts `./data`, `./conf/local` read-only, `./logs` |
| `backend` | FastAPI on 8000 | Health check on `/health`; mounts `./data` **read-write** (corrected in the audit) and `./conf/local` read-only |
| `lorawan-bridge` | LoRaWAN profile | `docker compose --profile lorawan up`; host networking (Linux) to reach ChirpStack's broker and the service on loopback |
| `mqtt-bridge` | Telemetry profile | `docker compose --profile telemetry up` |

The LoRaWAN network server is its own stack, `deploy/lorawan/docker-compose.yml`
(ChirpStack v4, gateway bridge, PostgreSQL, Redis, Mosquitto), adapted from
chirpstack-docker (MIT): EU868 only, secrets from `lorawan.env`, only the
gateway ports open to the network.

### 5.3 Scaling path

| Scale | Deployment | Status |
|---|---|---|
| One facility, 1 to 5 appliances | One computer, SQLite | Runs today |
| One district, 10 to 50 appliances (about 14,400 readings a day) | One computer, SQLite | Runs today |
| One province, hundreds of appliances | Same schema on PostgreSQL, clinics syncing when connected | Schema supports it, not run at this volume |
| National, about 385 million readings a year | PostgreSQL with monthly partitioning or TimescaleDB | Designed for, not built |

The schema is plain SQL with no SQLite-specific types, so each step is a change
of engine and not a rewrite.

---

## 6. Repository structure and code metrics

```
conf/base/            parameters.yml, catalog.yml, logging.yml, credentials.yml
conf/local/           real credentials (git-ignored)
data/01_raw … 09_reporting, coldproof.sqlite3
src/coldproof_sa/
  lib/                the domain science (24 modules), no framework imports
  pipelines/          7 Kedro pipelines, thin wrappers over lib/
  cli.py              coldproof-build: every network-touching stage, reports, keygen
  hooks.py            stage banners, lineage log, credential injection
  pipeline_registry.py, settings.py
app/                  backend.py, route_map.py, lorawan_bridge.py,
                      mqtt_bridge.py, traccar_client.py, local_probe_feed.py
deploy/lorawan/       ChirpStack stack (docker-compose.yml, configuration/),
                      the console codec
web/                  the Django platform: accounts, audit, portal (one view
                      module per tab), serve.py, manage.py
hardware/             lorawan_node/ (production firmware), esp32_coldproof/
                      (Wi-Fi development firmware, Wokwi diagram), wiring notes
tests/, web/tests/    36 test modules (28 and 8)
docs/                 submission documents, including this report and the
                      system report; docs/training/ holds role manuals and
                      printable forms
```

| Area | Lines of Python |
|---|---|
| Domain library (`src/coldproof_sa/lib`) | about 14,200 |
| Pipelines, CLI, hooks, settings | about 3,050 |
| Service and field apps (`app/`) | about 7,400 (backend about 6,000) |
| Web platform (`web/`, excluding tests and migrations) | about 6,200 |
| Tests (`tests/`, `web/tests/`) | about 10,750 |
| Firmware (`.ino`) | 415 |

---

## 7. The domain library, module by module

### 7.1 `potency.py`: the pharmaceutical model

The disposition engine. Replaces the fish model's one-sided peak-temperature
ramp with a two-sided, cumulative model for 2 to 8 °C biologicals.

- **Heat is a budget.** Each dwell interval above the product's accrual threshold
  adds an Arrhenius-weighted dose in *equivalent hours at 37 °C*:
  `dose += hours × exp(Ea/R × (1/T37 − 1/T))`. The dose is divided by the
  product's WHO VVM budget (`vvm_days_at_37c × 24`) to give
  `vvm_budget_used_fraction`.
- **Two activation energies, and the difference matters.** The budget uses the
  rate the VVM category itself defines. WHO/PQS/E006/IN05.4 Table 1a states each
  category at two temperatures (VVM30: 30 days at 37 °C and 193 days at 25 °C;
  VVM2: 2 days at 37 °C and 225 days at 5 °C), and two points fix an Arrhenius
  rate: about 119 kJ/mol for VVM30/14/11/7 and about 106 kJ/mol for VVM2. The
  MKT convention of 83,144.63 J/mol (ΔH/R = 10,000 K) is kept for **mean kinetic
  temperature**, where it is the standard. Until the second audit the budget
  used the MKT convention too, which put a VVM30 product at its end point after
  110 days at 25 °C against the specification's 193: the figure was not the
  quantity the dot on the vial integrates, which is exactly what it claimed to
  be. `budget_activation_energy_override` takes a product's own stability data
  where a manufacturer supplies it.
- **Mean Kinetic Temperature** per ICH Q1A(R2) / USP <1079>, accumulated
  incrementally so a long history never needs re-reading.
- **Freezing is a threshold.** For a freeze-sensitive product, 15 minutes at or
  below −0.5 °C **in an unbroken run** trips `freeze_event`, which never resets.
  The run matters: totalling minutes over a lifetime meant three isolated
  noise samples months apart added up to a discard, which is the opposite of
  what the dwell was there for.
- **Verdict rules**, in order: freeze event → `discard / freeze_excursion`;
  budget ≥ 100% → `discard / heat_budget_exhausted`; budget ≥ 50% →
  `review / heat_budget_half_consumed`; otherwise `usable`. For products with
  no VVM (blood) a time rule applies: any time above the window → `review`,
  more than `max_hours_above_window` (30 minutes) → `discard` (added in the
  audit, section 16).
- **Catalogue**: hexavalent (VVM7), hepatitis B, PCV13, HPV, Td (VVM30,
  freeze-sensitive), rotavirus (VVM14, freeze-sensitive, corrected from an
  earlier unsafe `False`), measles-rubella (VVM14, freeze-tolerant), BCG
  (VVM30, freeze-tolerant), OPV (VVM2), whole blood / red cells (2 to 6 °C, no
  VVM). Each carries doses per vial, presentation, schedule, storage note and a
  stability source.

### 7.2 `storage_risk.py`: will this appliance breach?

- **Thermal model** (`FridgeThermalProfile`): a latent-heat hold first, then
  Newton's law, `T(t) = Ta + (T0 − Ta)·exp(−k·t)`. The latent reserve scales
  with the temperature gradient (quoted at a 43 °C reference ambient), so a
  cooler box lasts longer in a cool store than in a hot one.
- **Closed-form time to breach**, cheap enough for every appliance on every tick.
- **Effective limits**: the tighter of the product label and the appliance's own
  commissioned alarm band, with the source of each bound reported.
- **Interruption causes** select the *shape* of the duration distribution:

| Cause | Shape | Dispersion | Cooling returns |
|---|---|---|---|
| Eskom load reduction (published window) | normal | σ = 0.20 h | yes |
| Planned municipal maintenance | lognormal about the median | σ = 0.30 | yes |
| Unplanned distribution fault | lognormal | σ = 0.65 | yes |
| Appliance / compressor failure | lognormal | σ = 0.95 | **no** |
| Unspecified | lognormal | σ = 0.50 | yes |

- **Monte Carlo** (`simulate_storage_interruption`): per trial it samples
  ambient (normal, σ 2.5 °C), a starting temperature *uniformly* across the
  compressor swing, the duration, and Poisson door openings (each a +0.8 °C step
  and 15 minutes of reserve lost). It integrates at 3-minute steps and reports
  breach probability, freeze probability, never-breached fraction, time-to-breach
  percentiles, p95 and p99 peak temperature, and mean and p95 VVM budget used.
  Seeded, so results are reproducible.
- **Triage**: ranks by deterministic margin, then worst case, then probability,
  and judges the margin against the **p95 of the sampled duration**. Actions:
  margin ≤ 30 min → `evacuate_stock_now`; ≤ 90 → `stage_backup_cooling`;
  otherwise `prepare_contingency`; survives the window or breach probability
  below 0.15 → `monitor` or `no_action`.

### 7.3 `digital_twin.py`: a persistent, self-calibrating model per appliance

- **State**: `k` held in log space as a `ParameterEstimate` (value and log
  variance), a latent reserve, a calibration history (accepted and rejected,
  with reasons), residual statistics and drift report.
- **Learning**: a scalar Kalman update on `log k` treating the true value as a
  slow random walk. Predict: `P ← P + Q·Δt` (Q = 0.0008 per day). Gain:
  `K = P / (P + R)` where R is the episode's own variance plus 0.006. Update:
  `x ← x + K(z − x)`, `P ← (1 − K)P`. Prior log-SD 0.35.
- **Episode detection** (`detect_warming_episodes`) finds natural experiments
  in the telemetry (power cuts, long door openings, defrosts): at least 6
  samples and 2 °C of rise, leading plateau trimmed, saturated tail trimmed at
  95% of the observed climb, asymptote fitted from the curve itself by
  golden-section search on R².
- **Plausibility guards**, each added after a real failure: sampling interval
  5 s to 3 h (a replayed buffer produced `k = 82/h` at R² 0.999); fitted `k`
  0.02 to 6 per hour; R² ≥ 0.90; fitted asymptote within 20 °C of the reported
  ambient.
- **Provenance gate**: only `field`, `hardware`, `holdover_test` and
  `physical_probe` episodes make a twin `field_calibrated`. A twin fed
  simulation stays `synthetic_only`. Verified end to end: a true `k` of 0.62
  recovered as 0.6395 (±7.9%) from a wrong prior of 1.20.
- **Registry** persisted to `data/06_models/asset_twins.json`, shared by the
  pipeline and the service. Configuration carries the prior; the appliance
  carries the truth. A learned constant is never reset from configuration.

### 7.4 `priority.py`: which appliance first

Lexicographic, deliberately not a weighted score: tier first (`act_now` < 30
minutes or already damaged; `at_risk` < 90 minutes or outside a limit; `watch`
for a stale feed over 30 minutes, no probe or a qualified verdict; `nominal`),
then least remaining time, then most doses. Every entry carries its reasons. An
unmonitored appliance sorts into `watch`, never `nominal`.

### 7.5 `routing.py` and `road_names.py`: moving stock

- **Graph**: NetworkX over the national OSM extract (motorway to unclassified;
  farm tracks excluded). Facilities snap to the nearest node within 25 km;
  beyond that is reported as a coverage gap.
- **Cost function** (`thermal`, the default everywhere since the audit):
  `cost(edge) = travel_time + detour_hours_per_pct_budget × 100 × heat_dose /
  product_VVM_budget`, with the ambient at each edge interpolated by
  inverse-distance weighting between sampled points (`AmbientField`), computed
  at query time as a callable weight. Below the accrual threshold the thermal
  term is zero and the route is exactly the time-optimal one. `time` and the
  legacy `spoilage` (roughness) cost remain for comparison through
  `/v1/trip/compare-weightings`.
- **Cargo model along the leg**: refrigerated van (setpoint 5 °C, derating above
  30 °C ambient when driving and above 18 °C when idle) or passive cooler box
  (6 h reserve at 43 °C, k 2.4/h). Exposure is *added* to what the consignment
  already carried.
- **Honesty checks**: no graph or no path returns a flagged straight-line
  estimate (×1.30 detour, 70 km/h) drawn dashed and red; every leg is checked
  against its straight-line distance (`distance_is_impossible`).
- **Departure windows** (`compare_departure_windows`) rank slots by peak cargo
  temperature using hourly forecast ambient.
- **Road names** live in a separate `road_names.npz` index (about 1.1 MB)
  matched to route segments, so the 350 MB graph never needs rebuilding to name
  a road.
- A 64-entry route cache makes repeat queries immediate.

### 7.6 `road_network.py`, `sa_boundary.py`, `facilities.py`: national geography

- `road_network` builds the graph from the Geofabrik extract, clusters segment
  endpoints on a 150 m grid, carries the true road distance across each cell
  (builder version 2), and records a cache key (bbox, road classes, source URL,
  snap tolerance, weights, boundary) so a province-scoped or stale extract can
  never be silently reused. It refuses to overwrite a built graph with an empty
  one.
- `sa_boundary` bundles the real national boundary (4,746 vertices; zero
  disagreements against the full polygon on 20,000 probes) and distinguishes
  *inside South Africa* from *routable* (Marion Island is the first and not the
  second).
- `facilities` loads the HDX export, merges the 35-facility seed set, and
  assigns provinces (by nearest centroid until a province boundary file is
  supplied, which is reported as approximate).

### 7.7 `trip_planner.py`: consignments that have not left yet

- **Mixed loads**: each product is evaluated separately at the same temperatures;
  the consignment's verdict is the worst, and the limiting product is named.
- **Conditions** for stress testing: as forecast, +5 °C, +10 °C heatwave, −8 °C
  cold snap, refrigeration fails, three-hour delay, worst case (+10 °C, no
  cooling, 3 h delay).
- **Departure planning** over up to 16 days, in 1 to 12 hour slots, inside an
  optional working window.
- **SAWS warnings per slot**: `plan_departures(warnings=...)` scores each slot
  against the warnings matched to the route whose window overlaps that slot's
  drive and wait (section 7.10a). A plan with no warnings is identical to one
  made without them.

### 7.8 `telematics.py`: vehicles against the plan

Projects a GPS fix onto the planned polyline and returns progress, deviation,
an ETA from **observed** speed, and the gap between predicted and measured cargo
temperature. More than 2 km off route is flagged, never snapped; a fix older than
15 minutes is "last known position", never live; an off-route or stale vehicle
gets no ETA. OsmAnd speed is converted from knots. Unmapped devices are never
attached to a vehicle.

### 7.9 `sensors.py`: instrument capability

| Part | Range | Accuracy | Freeze detection | Meets PQS ±0.5 °C |
|---|---|---|---|---|
| DHT11 | 0 to 50 °C | ±2.0 | blind | no |
| DHT22 / AM2302 | −40 to 80 °C | ±0.5 | covered | exactly, no drift margin |
| TMP117 | −55 to 150 °C | ±0.1 | covered | yes (recommended) |
| SHT4x | −40 to 125 °C | ±0.2 | covered | yes |
| DS18B20 | −55 to 125 °C | ±0.5 | covered | just |
| PT100 class A | −200 to 600 °C | ±0.15 | covered | yes |
| Simulated | n/a | n/a | simulated | never evidence |

### 7.10 `weather_engine.py` and `saws.py`: ambient

Provider chain **SAWS → OpenWeatherMap → Open-Meteo → labelled climatology**.
Every reading names the provider that actually served it. Horizon decides the
forecast provider: OpenWeatherMap within 5 days (3-hourly points interpolated to
hourly and labelled as interpolated; rain not interpolated), Open-Meteo to 16
days. 5-minute current and 30-minute forecast caches, 5 s timeouts. Vaccine
thresholds: extreme heat 35 °C, elevated 28 °C, freeze risk 4 °C. A logging
filter redacts `appid`, `api_key`, `x-api-key` and bearer values from every
weather and SAWS log line (a failed request used to log the OpenWeatherMap key).

SAWS is used for **weather warnings only** (`SAWS_PRODUCTS=warnings`, the
account's subscription), so no forecast request is ever sent to AfriGIS and
ambient stays on OpenWeatherMap and Open-Meteo. Authentication matches AfriGIS's
published OAuth2 documentation: client-credentials grant with Basic auth to
`https://auth.afrigis.services/oauth2/token`, one-hour tokens refreshed two
minutes early, then `Authorization: Bearer` and `x-api-key` on every call, with a
single retry on a 401.

### 7.10a `weather_warnings.py` and the SAWS warnings adapter

Written to the published `weather-warnings` v1.0.0 OpenAPI description:

| Endpoint | Parameters | Used for |
|---|---|---|
| `GET /weather-warnings/v1/feed` | `timeLastRequest` (UTC, filters on `sent`, minimum midnight UTC yesterday) | The live picture, read every 5 minutes, incrementally after the first read |
| `GET /weather-warnings/v1/history` | `startTime`, `endTime` (active window, at most 31 days) | Replaying past conditions |

The adapter reads `id, sent, messageType, event, alertType, certainty, urgency,
description, instruction, startTime, expires, affectedAreas[{province, area}]`
from the `result` list, rejects an error body (`code` ≥ 400), and keeps a few
older spellings so nothing readable is discarded. It reports
`warnings_adapter_verified: false` until a live response has been read.

| Step | Rule |
|---|---|
| Reduce | Latest `sent` per warning `id` wins; `Cancel` removes it; past `expires` is inactive |
| Classify | Keyword classes: road (rain, flood, snow, wind, thunderstorm, dust, cyclonic), hot (heat), warm (high discomfort, fire danger), cold, marine (seas, waves), advisory. Impact-based names such as "Disruptive Rain" classify correctly. Unclassified events are shown and flagged |
| Severity | `alertType` "Warning Level N" parsed to N; colour band yellow 1 to 4, orange 5 to 8, red 9 to 10; no level is `None`, never a guess |
| Provinces | Abbreviations mapped (FS, GP, KZN, LP, MP, NC, NW, WC, EC and variants) |
| Match a facility | `area`: the warning names the facility's configured municipality or town (`weather_warnings.facility_areas`, all 35 seed facilities configured) or a place in its own name or address; `province`: same province only, reported and applied only on request |
| Match a route | `area` at either end or at any registered facility within 5 km of the drawn route; `road` when a road warning's text names an N or R road the route uses (from the road-name index); `province` along the route on request |
| Planner effect per slot | Thermal warnings shift the ambient of the sampled hours they cover (+10 heat, +5 warm, −8 cold); road warnings add 3 h of delay; orange or red road warnings, flooding and snow make the slot `not_advised`, ranked after every advised slot. Marine and advisory warnings are listed with the route and change no slot |
| Storage effect | Thermal warnings shift the facility ambient by offset × share of the outage covered; storm-type warnings suggest `distribution_fault` without changing the chosen cause |
| Keep | Every message written to the `weather_warning` table on receipt |

**Fixture mode.** `SAWS_WARNINGS_FIXTURE` loads a file in the exact AfriGIS shape
(times may be relative, `+20h`), marks every record `simulated: true`,
`source: saws_fixture`, and every screen and response says SIMULATED. It is
ignored once live credentials exist. `data/01_raw/weather/saws_warnings_sample.json`
holds eight messages covering an update, a cancel, orange rain naming the N3 and
N2, a heat wave, snow, wind and high seas.

`coldproof-build --check-keys` makes one real feed call and names the stage that
failed (token, feed, or schema) and any unclassified event names.

### 7.11 `custody_record.py`, `certificate_pdf.py`, `pdf.py`: proof of cold

- **Chain**: append-only; each entry's SHA-256 digest covers the previous digest
  and a canonical JSON body (sorted keys, fixed separators). Altering or removing
  any entry breaks every entry after it.
- **Seal** (depot, at dispatch): HMAC-SHA256 over consignment, product, facility,
  head hash, entry count, time and schema version, under
  `COLDPROOF_SIGNING_KEY`. The certificate is `provisional` and its verdict is
  withheld.
- **Countersignature** (receiving facility, on delivery): HMAC-SHA256 over the
  depot's signature, head hash, receiver and time, under
  `COLDPROOF_RECEIVER_KEY_<FACILITY_ID>`. The certificate becomes `final`.
- **Verification** is three-state for the receipt (`None` not yet confirmed,
  `True`, `False` invalid) and, since the audit, checks that the entries embedded
  in a certificate rebuild the signed head.
- **Signed, not encrypted**, by decision: an audit record that becomes
  unreadable when a key is lost is worse than one anybody can read and nobody can
  forge.
- **Handler identity** is a salted, truncated SHA-256 (POPIA minimisation).
- **EPI stock event** projection for SVS / RxSolution carries disposition,
  reason, MKT, budget used, freeze flag and the evidence hash.
- **PDF**: a zero-dependency, standard-library PDF writer (about 400 lines,
  Base-14 fonts) renders a two-half document: a plain-language first half
  (verdict or AWAITING CONFIRMATION panel, journey, temperatures, events as
  sentences) and a checking half (seal, countersignature, digests, the SHA-256
  of the JSON it was rendered from). The demo-key warning sits at the top of
  page one.

### 7.12 `store.py`: the durable record

SQLite, WAL mode, one connection per thread, schema v5 with additive column
migrations applied on every open. Idempotent replay (`UNIQUE (asset_id,
measured_at, temp_c)`), forecast recording and scoring (nearest reading within
7.5 minutes of the target; only excursion forecasts scored by default; only real
instruments counted), future-dated reading detection and purge, telemetry JSON
import and export, decommission / restore / purge with row counts, custody
entries and certificates stored byte for byte. Details in section 12.

### 7.13 `validation.py`: the evidence suite

Twenty checks across potency, storage risk, reproducibility, custody, national
coverage, routing and predictive accuracy, each with a declared tolerance and a
note on what it does not demonstrate. Current result with the national graph:
**19 PASS, 0 WARN, 0 FAIL, 1 SKIP** (forecast error against real observations,
which needs a physical probe). Full list in section 15.3.

### 7.14 `briefing.py` and `breakdown/`: explanation, and breakdown prediction

`briefing.py` is the deterministic template that the removed language model used
to sit beside: every figure is passed in, the disposition is decided by
`potency.py` and restated unchanged, and the "What to do" steps come from the
verdict. `breakdown/` is the machine-learning breakdown model, its pipelines,
registry and drift monitoring; see `docs/ML_BREAKDOWN_MODEL.md`.

### 7.15 `data_sources.py`: the whole network surface in one file

HDX, Nominatim and Geofabrik, all keyless. Each function takes an explicit
destination, never raises on a network failure, and reuses what is on disk.

### 7.16 `stock.py`: stock batches, and how the fridge ages them

**The problem it fixes.** Each appliance used to hold one pooled
`ExposureState`. Everything that was ever in the fridge was treated as one load
with one history, so fresh vials put in after damaged ones were taken out
inherited the old heat dose. A restart rebuilt that pooled history from the
stored readings, so even a manual reset would not have survived.

**The model.** Each delivery into an appliance is a `StockBatch`: product,
doses or vials, lot, expiry, packaging, the time it went in and (later) the
time it came out and why. A reading is applied to every batch that was in the
appliance at that moment and to none that was not. An interval that straddles
the moment a batch went in or out is split, so only the overlapping part
counts. A batch can carry history in (`prior`): from a sealed consignment's
custody record, from a stated budget fraction, or, for the stock already in the
appliance when batch tracking starts, the appliance's whole pooled record.

**How the fridge model drives the vial model.** Three explicit links:

| Link | Model | Where it comes from |
|---|---|---|
| Air to vial | First-order lag, `dT_vial/dt = (T_air - T_vial) / tau`, exact update per interval | `tau` by packaging: as probe 0 h, loose vials 0.25 h, carton 0.75 h, closed box 2 h. Indicative constants, labelled as such |
| Temperature to rate | Arrhenius factor `exp(Ea/R (1/T_ref - 1/T))` against 5 degC (ageing speed) and 37 degC (VVM budget burn per hour) | The product's BUDGET kinetics: the two-point Arrhenius rate the WHO VVM category itself defines (section 7.1), not the MKT convention |
| Fridge forecast to batch forecast | The appliance's `temp_after` curve (calibrated `k` and latent reserve from the twin) through an outage; every batch integrated along it from its own current state | `project_outage`, reused by the appliance card, the stock endpoint and the storage simulation |

**The conservative rule.** Each batch keeps two exposures, `at_probe` (the
reading as measured, which is what was validated) and `in_vial` (the lagged
estimate). The verdict is the worse of the two, and freezing is judged on
both. The lag is there to explain and to forecast; it can never make stock
look better than the probe says it is.

**What it answers that the fridge alone could not.** The appliance's margin
says when the air crosses its limit. The batch outlook says what that costs
each batch: minutes until it reaches review (half its budget) and discard, and
its budget at the end of the horizon. Crossing a limit is not the same as
losing the stock; a fresh batch can ride out an outage that sends a half-spent
one to review, and the outlook ranks batches so the one to move first is on top.

**Persistence.** `stock_batch` table (schema v5). The exposure is not stored:
it is rebuilt at start-up from `prior` plus the readings measured while the
batch was in the appliance (`_replay_batch`, up to 200,000 readings per batch),
so a restart cannot reset it and cannot double count it. An appliance with no
batches behaves exactly as before (`stock_tracking: pooled`).

### 7.17 `estate_sim.py`: a live estate that behaves like itself

A demonstration needs data arriving, and the honest way to produce it is to run
each appliance's own registered model forward and publish what its probe would
read. `ApplianceSim` does exactly that: a generator seeded from the asset id, so
one fridge behaves the same way on every run while no two fridges look alike; a
compressor duty cycle with that unit's own amplitude and period; door openings
at that site's own rate, each a step of warm air that decays away; power cuts at
that unit's own rate, with durations drawn from the same `InterruptionCause`
profiles the risk engine uses; warming on that unit's own decay constant and ice
reserve when the power is out; a recovery pull when it returns.

It runs in **real time**. A compressed clock was built and removed: every other
part of the system reasons in wall-clock time (feed staleness, when a batch went
into a fridge, whether a reading is dated in the future), so a feed on its own
faster clock disagreed with all of it and the ingest path refused its readings
outright. The service drives it on a background thread (`_EstateFeed`) and
publishes through `telemetry_incoming`, the same path a physical probe uses,
tagged `local_sim`. `POST /v1/simulator/event` cuts power, restores it or opens
a door on one appliance, which is what makes a two-minute demonstration show
something.

---

## 8. The data pipeline (Kedro)

### 8.1 Pipelines and nodes

| Pipeline | Nodes | Produces |
|---|---|---|
| `facilities` | fetch_export, build_registry, registry_table, coverage_report | `facility_registry`, `facility_registry_table`, `facility_coverage_report` |
| `road_network` | fetch_boundary, fetch_extract, build_graph, graph_metrics, snap_facilities | `road_graph_bundle`, `graph_metrics`, `facility_snap` |
| `data_audit` | audit_facilities, audit_graph, audit_combine | `facility_audit`, `graph_audit`, `data_quality_report` |
| `digital_twin` | initialise, load_telemetry, calibrate, status_report, twin_table | `asset_twins`, `twin_calibration_log`, `twin_status_report`, `twin_table` |
| `storage_risk` | asset_register, simulate, triage, triage_table | `asset_register`, `storage_risk_results`, `storage_triage`, `storage_triage_table` |
| `routing` | resolve_od_pairs, evaluate_legs, departure_windows | `routing_od_pairs`, `route_evaluations`, `departure_windows` |
| `reporting` | run_validation, validation_markdown, system_status | `validation_report` (JSON and Markdown), `system_status` |

27 nodes in total. Named slices: `analysis` (twin + storage + routing +
reporting, 15 nodes, 26 to 31 seconds against the national graph), `calibrate`
(twin only), `geography` (facilities + roads + audit), `validation` (reporting
only), and `__default__` (all).

### 8.2 Catalog layers

`01_raw` markers → `02_intermediate` telemetry → `03_primary` facility registry →
`05_model_input` asset register and OD pairs → `06_models` twins → `07_model_output`
risk, triage, routes, windows → `08_graph` road graph bundle, metrics, snap →
`09_reporting` audits, validation, status, lineage. The validation Markdown is
pinned to UTF-8 so a Windows run cannot fail on the PASS / FAIL symbols.

### 8.3 Hooks

`hooks.py` prints readable stage banners with timings, appends to
`data/09_reporting/data_lineage.log`, and injects credentials from
`conf/local/credentials.yml`. Hook methods declare a subset of each spec's
arguments so they survive Kedro upgrades.

### 8.4 Graph build safety

The graph build reuses a cached bundle whenever its recorded cache key matches,
so a routine full `kedro run` does not rebuild the graph. With no extract it
publishes an empty, `available: false` bundle on a machine that never had one,
and **refuses** to overwrite an existing graph with it (a real 1.6-million-edge
bundle was once replaced by a 340-byte placeholder this way).
`graph.overwrite_existing_graph: true` accepts the loss deliberately.

### 8.5 The `coldproof-build` CLI

`--all`, `--boundary`, `--facilities`, `--roads`, `--graph`, `--road-names`,
`--road-classes {freight,core}`, `--check-keys` (a real call to each provider,
fingerprints only), `--keygen --facility <id>`, `--db`, `--table`, `--limit`,
`--report <name>` (plain-language database reports, no SQL),
`--purge-future-readings`.

---

## 9. The service layer (FastAPI)

### 9.1 Endpoint catalogue (71 routes)

| Group | Endpoints |
|---|---|
| System | `GET /`, `GET /health`, `GET /v1/system/credentials`, `GET /v1/store`, `GET /v1/map/centre` |
| Products | `GET /v1/products`, `GET /v1/products/{key}` |
| Facilities and geography | `GET /v1/facilities`, `GET /v1/facilities/geojson`, `GET /v1/facilities/nearest`, `GET /v1/geo/validate` |
| Appliances | `GET /v1/assets`, `GET /v1/assets/priority`, `POST /v1/assets`, `GET /v1/assets/decommissioned`, `GET /v1/assets/{id}`, `GET /v1/assets/{id}/history`, `DELETE /v1/assets/{id}` (decommission or `?mode=purge&confirm=<id>`), `POST /v1/assets/{id}/restore` |
| Estate and live feed | `POST /v1/demo/estate` (register the demonstration estate), `GET /v1/simulator`, `POST /v1/simulator/start`, `POST /v1/simulator/stop`, `POST /v1/simulator/event` (cut power, restore power, open a door on one appliance) |
| Stock batches | `GET /v1/assets/{id}/stock` (batches, summary, outage outlook; `hours`, `ambient_c`, `include_removed`), `POST /v1/assets/{id}/stock` (stock in; adopts existing pooled stock on first use), `POST /v1/assets/{id}/stock/{batch_id}/remove` (all or part; reason used, discarded, transferred, returned, correction), `GET /v1/stock/options`, `GET /v1/stock/ageing` |
| Telemetry | `POST /v1/telemetry/incoming` (optional `ambient_temperature`, `mains_power`) |
| Room sensors | `POST /v1/rooms`, `GET /v1/rooms`, `POST /v1/telemetry/room`: the air around the appliances and mains power (see `hardware/README.md`) |
| Digital twins | `POST /v1/assets/fit`, `GET /v1/twins`, `GET /v1/twins/{id}`, `GET /v1/twins/{id}/forecast`, `POST /v1/twins/calibrate`, `GET /v1/twins/{id}/episodes`, `GET /v1/twins/{id}/autocalibration` |
| Storage risk | `POST /v1/storage/simulate`, `GET /v1/storage/causes`, `GET /v1/storage/triage` |
| Trips and dispatch | `POST /v1/trip/evaluate`, `GET /v1/trip/conditions`, `POST /v1/trip/plan`, `GET /v1/dispatch/candidates`, `GET /v1/trip/compare-weightings`, `POST /v1/trip/departure-windows` |
| Fleet | `GET/POST /v1/telematics/incoming` (OsmAnd), `POST /v1/fleet/position`, `GET /v1/fleet`, `GET /v1/fleet/{id}`, `POST /v1/fleet/progress` |
| Sensors | `GET /v1/sensors`, `GET /v1/sensors/assess` |
| Weather | `GET /v1/weather`, `GET /v1/weather/facility/{id}`, `GET /v1/weather/route`, `GET /v1/weather/forecast`, `GET /v1/weather/warnings` (feed; `facility_id`; `origin_id` + `destination_id`; `start` + `end` history up to 31 days; `since`; `include_province`; `refresh`) |
| Custody | `POST /v1/consignments`, `GET /v1/consignments`, `GET /v1/consignments/{id}`, `POST .../event`, `POST .../seal` (optional `batch_id` seals that batch's own exposure), `GET .../verify`, `POST .../confirm`, `GET .../certificate.pdf` |
| Briefing | `POST /v1/briefing` |
| Breakdown model | `GET /v1/ml/status`, `GET /v1/ml/model`, `GET /v1/ml/models[/{v}]`, `POST /v1/ml/models/{v}/promote`, `GET /v1/ml/predictions[/{id}]`, `POST /v1/ml/predict`, `POST /v1/ml/retrain`, `GET /v1/ml/runs`, `GET|POST /v1/ml/drift[/check]`, `GET|POST /v1/maintenance/breakdowns`, `POST /v1/maintenance/breakdowns/{id}/restore` |
| Validation | `GET /v1/validation/run`, `GET /v1/validation/markdown`, `GET /v1/validation/forecasts` |

### 9.2 Status-code conventions

| Code | Meaning in this service |
|---|---|
| 200 | Done |
| 202 | A reading for an unregistered asset id: kept in the store, not monitored |
| 400 | A request that cannot be meaningful (alarm band inverted, origin equals destination, unknown event type, unknown product) |
| 401 | A facility with a configured receiver key confirmed with a blank key |
| 403 | Delivery confirmed by the wrong facility or with the wrong key |
| 404 | Unknown asset, facility, product or consignment |
| 409 | A conflict with an append-only record: consignment exists, chain already sealed, delivery already confirmed |
| 422 | Validation failure (temperature outside −60 to 80 °C, reading dated in the future beyond the allowed clock drift) |
| 503 | An artefact the pipeline has not produced. The service never fabricates one. |

### 9.3 Behaviours on the ingest path

For every reading: future-dated readings refused; the appliance's exposure
updated (interval from the device clock when present, capped at one hour,
out-of-order delivery books nothing); a riding GPS position stored separately;
the twin's previous prediction scored; the reading written to the durable store
first; auto-calibration scanned every 12 readings (at most every 15 s, over the
last 600 readings); forecasts written every 6 readings at +0.5 h and +2 h; due
forecasts scored; telemetry flushed in batches of 20. A fresh reading *is* the
temperature for 30 seconds (ground-truth override).

### 9.4 Start-up sequence

Facility registry → road graph bundle → asset register (configuration overlaid
by the store's operator edits, decommissioned units excluded) → twins (created
for any appliance without one, metadata synchronised) → Traccar device map →
durable store opened, legacy JSON imported idempotently, readings replayed
through `observe` so exposure and heat budget are rebuilt, custody chains and
certificates rehydrated and re-verified.

---

## 10. The operator interface (web platform)

The operator interface is a Django 5.2 web platform in `web/`, served by
Waitress on 127.0.0.1:8080 (`uv run python web/serve.py`). It replaced the
Streamlit dashboard (`app/dashboard.py`), which has been retired and removed.
The platform calls the service with a service token and holds no cold chain
logic of its own. Each tab is shown only to the roles allowed to use it, and
every route checks the role on the server (`web/portal/rbac.py`).

| Tab | Roles | Question it answers | Key elements |
|---|---|---|---|
| 🌡️ Cold Chain Monitor | All | Which appliance first? | Banner naming the first action; cards in priority order refreshing every 5 s; per-appliance stock panel (batches with vial temperature, ageing speed, budget used, and what an outage now would cost each batch); stock in and out form; register, decommission, restore (Manager) and purge (Administrator) forms |
| 🤖 AI Advisory | All | What do I do now? | Deterministic "What to do now" steps from the engine's verdict; optional plain-language briefing with the boundary stated on screen; links to action requests |
| Action Requests | All (Clinical Users see their own) | Who decided, and was it approved? | Protective actions done at once and reviewed after; executive decisions approved and signed by a Manager with an authenticator code before they happen; printable form |
| ⚡ Interruption Simulator | Manager, Administrator | If cooling stopped now? | Duration, cause, condition presets, optional SAWS warnings per facility; Monte Carlo likelihood beside severity; triage table |
| 🚚 Dispatch & Routing | Manager, Administrator | What to move, where, when? | Act-now / at-risk panel with Plan a move; whole-estate list; mixed consignments; route map coloured by predicted cargo temperature; departure planner with per-slot SAWS warnings (the live vehicle panel and the driver directions were removed on request); Proof of cold panel |
| 🌤️ Weather & Ambient | Manager, Administrator | What is the ambient doing? | Named source, route profile, forecast provenance, SAWS warnings for the facility with level, colour band, match basis and instruction (a SIMULATED banner in fixture mode; unavailable without credentials) |
| 🧬 Digital Twins | Administrator | Do we know this appliance? | Learned `k` with uncertainty, calibration history, auto-detected episodes, drift |
| 🧪 Validation | Administrator | Why believe any of this? | The 20-check suite and predict-then-check accuracy (MAE, bias, 95% interval coverage) |
| Audit Trail | Administrator | Who did what? | Every sign-in, page and change as a sentence; hash-chained, HMAC-signed; chain check; CSV export |
| System | Administrator | What did the system load? | Keys and settings actually loaded, with a test for each |
| Data | Administrator | What is in the databases? | Both database files, read-only, secrets hidden |
| Users | Administrator | Who can sign in? | Create users with a one-time password, assign roles, unlock, deactivate |

`route_map.py` hand-builds the Leaflet map: polyline coloured by the cargo
temperature the risk engine predicted, a vehicle marker with its temperature, a
hover readout (road name, predicted temperature, side of window, distance
along), estimates drawn dashed and red, and no permanent overlays.

---

## 11. Field and edge components

- **LoRaWAN node firmware** (`hardware/lorawan_node/`, 2.0.0), the production
  path: Heltec WiFi LoRa 32 (V3) (ESP32-S3 + SX1262), RadioLib 7.8.1, LoRaWAN
  1.1 OTAA, Class A, EU868. Samples a TMP117 every minute; sends batches of up
  to 5 readings every 5 minutes, at once on a mains-power change or an alarm
  change; confirmed uplinks, 24 hours of unacknowledged batches kept and resent
  within the 1% duty cycle (enforced) and a transmit power held to 16 dBm EIRP.
  A local buzzer-and-light alarm works with no network. Join nonces persisted
  across reboots. Payload v1 (16-byte header, centi-°C samples, mains mask,
  optional outside air; at most 44 bytes): the C encoder, the Python reference
  (`lib/lorawan_payload.py`) and the ChirpStack console codec are checked
  against one another by the test suite. Identity is the device's `asset_id` or
  `room_id` tag in ChirpStack, so one image fits every node.
- **LoRaWAN bridge** (`app/lorawan_bridge.py`): subscribes to ChirpStack's JSON
  `up` events; decodes the payload itself; names the appliance or room from the
  device tags (fPort 1 fridge, fPort 2 room); dates every sample from the
  reception time and the batch age; drops resent samples by (DevEUI, boot id,
  sequence); posts to `/v1/telemetry/incoming` and `/v1/telemetry/room` with the
  ingest token; holds an uplink and retries when the service is down, while the
  broker queues later ones in a persistent session. Refuses a remote broker
  without TLS. Set-up: `docs/LORAWAN_SETUP.md`.
- **Wi-Fi probe firmware** (development and Wokwi;
  `hardware/esp32_coldproof/esp32_coldproof.ino`): ESP32
  with DHTesp, PubSubClient and ArduinoJson. One JSON message per reading on
  `coldproof/<asset_id>/telemetry` with asset id, temperature, humidity, NTP
  epoch timestamp, sensor model, `probe_origin` and sequence number. Buffers
  through outages and replays with the original timestamps; last-will message
  on disconnect; TLS switch (`MQTT_USE_TLS`); `SIMULATED_NODE` tags Wokwi builds
  `wokwi` so they can never become evidence.
- **MQTT bridge** (`app/mqtt_bridge.py`, for the Wi-Fi nodes): TLS by default, credentials from the
  environment, per-device topic namespace, refuses public test brokers unless
  `--insecure-demo` is passed.
- **Traccar**: phones post straight to `/v1/telematics/incoming` (OsmAnd GET or
  urlencoded POST); or `app/traccar_client.py` polls an existing server's REST
  API. Device ids map to assets in `parameters.yml: telematics.devices`.
- **Probe simulator** (`app/local_probe_feed.py`): scenarios hold, outage,
  freeze, transport; compressed (up to 90×) demonstrations with `--cycles 1`, or
  `--all` at real time with wall-clock stamps for the whole estate. Every reading
  is `local_sim`.

---

## 12. Data architecture

### 12.1 The durable store (SQLite schema v5)

| Table | Key columns | Notes |
|---|---|---|
| `schema_version` | version, applied_at | Migration record |
| `appliance` | asset_id PK, facility_id, product_key, k, reserve, setpoint, alarm band, model, sensor, doses, vials, created/updated, decommissioned_at, decommission_reason, **registered_by** | `registered_by` added in the audit: `config` or `operator` |
| `reading` | asset_id, measured_at, received_at, temp_c, humidity, probe_origin, sensor | `UNIQUE(asset_id, measured_at, temp_c)` makes replay idempotent |
| `position` | asset_id, measured_at, lon, lat, speed, bearing, accuracy, battery, source, device | `UNIQUE(asset_id, measured_at, lon, lat)` |
| `calibration` | asset_id, occurred_at, trigger, source, samples, ambient, k_measured, R², k_before, k_after, accepted, reason | Every attempt, accepted or not |
| `forecast` | asset_id, made_at, horizon, target_at, predicted, lower, upper, start, ambient, k_used, field_calibrated, observed, error, inside_interval, scored_at | The predict-then-check ledger |
| `event` | asset_id, occurred_at, kind, detail | Audit log (including `appliance_purged`) |
| `consignment` | consignment_id PK, product, schema, origin, destination, doses | |
| `custody_entry` | (consignment_id, seq) PK, timestamp, event_type, payload, prev_hash, entry_hash | One row per chain entry, so verification walks what was stored |
| `certificate` | consignment_id PK, facility, sealed_at, head_hash, entry_count, algorithm, signature, document | `document` is the certificate byte for byte |
| `stock_batch` | batch_id PK, asset_id, product_key, doses, vials, lot, expiry, packaging, tau_hours, source, consignment_id, prior, initial_temp_c, added_at, removed_at, removal_reason | Added in schema v4. Exposure is rebuilt from readings, never stored, so there is one record of it |
| `weather_warning` | (warning_id, sent, simulated) PK, message_type, event, class, alert_type, level, start_time, expires, provinces, area, received_at, document | Every SAWS warning message received, so a warning that shaped a decision is producible after the feed has moved on |

The live instance on this machine held 8 appliances, 7,573 readings (all
`local_sim`), 10 positions, 29 calibrations, 1,964 forecasts and 3 consignments
at the time of the audit.

### 12.2 Provenance model

`probe_origin` values: `hardware`, `field`, `physical_probe`, `holdover_test`
(real); `local_sim`, `simulator`, `wokwi`, `wokwi_hardware` (simulated);
`unspecified` / `unknown` (never assumed real). The API labels each:
GENUINE HARDWARE PROBE, SIMULATED FALLBACK FEED, SIMULATED DEVICE (Wokwi),
UNDECLARED PROBE. `/health` reports the real fraction of all stored readings.

### 12.3 File artefacts

Road graph bundle (pickle, about 350 MB) with a `.meta.json` and `.cache.json`
sidecar; road-name index (`.npz`); facility registry (JSON and CSV); twin
registry (JSON); telemetry stream (JSON, legacy, imported into the store);
reporting outputs (JSON, CSV, Markdown). Paths are defined once in the catalog
and read by the service through environment-overridable constants.

---

## 13. Key runtime flows

### 13.1 A reading arrives

```mermaid
sequenceDiagram
    participant N as Probe node
    participant C as ChirpStack
    participant B as LoRaWAN bridge
    participant A as API
    participant S as SQLite
    participant T as Twin registry
    N->>C: confirmed uplink, fPort 1, batch of readings (via gateway)
    C-->>N: acknowledgement
    C->>B: application/+/device/<DevEUI>/event/up (JSON)
    B->>A: POST /v1/telemetry/incoming, one per reading, at its measured time
    A->>A: refuse if future-dated; 202 if unregistered
    A->>A: exposure.observe(temp, dt) → appliance environment record
    A->>A: each batch in the fridge at that moment: observe(air, overlap, lagged vial temp)
    A->>A: verdict = worst active batch (or pooled record), qualified by sensor
    A->>T: score previous prediction
    A->>S: record_reading (durable first)
    A->>T: every 12 readings: detect episodes → Kalman update (provenance-gated)
    A->>S: every 6 readings: record forecasts (+0.5 h, +2 h); score due ones
    A-->>B: disposition, feed source, freeze coverage, calibration, forecasts
```

### 13.2 The custody lifecycle

```mermaid
sequenceDiagram
    participant D as Depot operator
    participant A as API
    participant S as SQLite
    participant C as Clinic
    D->>A: POST /v1/consignments (dispatch entry)
    A->>S: consignment + entry 0
    D->>A: POST .../event (leg_summary, excursion, ...)
    A->>S: entry n (hash-chained)
    D->>A: POST .../seal (depot key)
    A->>S: certificate (provisional, verdict withheld)
    Note over A: second seal → 409
    C->>A: POST .../confirm (facility, own key)
    A->>A: destination only (403), right key only (403), key required if configured (401)
    A->>S: certificate (final, countersigned)
    C->>A: GET .../verify
    A->>S: rebuild chain from rows on disk; check seal, embedded entries, receipt
    C->>A: GET .../certificate.pdf
```

### 13.3 The other flows

- **Storage risk and triage**: twin constants → Monte Carlo per appliance per
  window → triage against the p95 duration → ranked actions (pipeline and
  `/v1/storage/*`).
- **Trip evaluation**: facilities → graph path on the thermal cost → cargo
  temperature integrated along the leg per product → consignment verdict and
  limiting product → map geometry and road names.
- **Departure planning**: hourly forecast at both ends averaged → SAWS
  warnings in force matched to the route (area, road, optionally province) →
  every slot evaluated under the chosen condition plus the warnings overlapping
  its own hours → ranked by doses lost, then advised before not advised, then
  review, road-warning level and peak cargo temperature.
- **Appliance lifecycle**: register (twin created on the prior, earlier readings
  attached) → decommission (out of the estate, nothing deleted, twin archived)
  → restore (readings replayed, twin restored) → purge (confirmed, row counts
  reported, audit event left).

---

## 14. Security architecture

### 14.1 Trust model of the certificate

| Key | Held by | Signs | Variable |
|---|---|---|---|
| Signing key | Provincial depot | Chain head at dispatch | `COLDPROOF_SIGNING_KEY` |
| Receiver key | Receiving facility | The depot's signature, on delivery | `COLDPROOF_RECEIVER_KEY_<FACILITY_ID>` |

No single party can produce a final certificate. Without configured keys the
service seals with a demo key published in the source and derives receiver keys
from it, and says so on screen and on the certificate. Symmetric HMAC is a
stated limitation; Ed25519 is the named upgrade (about 30 lines) before any
deployment spanning two organisations.

### 14.2 Controls in place

- Four confirmation checks (destination only, right key only, key required when
  configured, confirmed once) and seal-once, all tested through the running
  service.
- Seal verification includes the embedded entries.
- Handler pseudonymisation with a per-facility salt (`COLDPROOF_SALT`).
- No patient data held at all.
- LoRaWAN 1.1 with per-node keys (AES-128 signing and encryption, frame
  counters against replay); only the gateway port is exposed; the ChirpStack
  stack starts only with its own secrets. Wi-Fi development nodes: MQTT over
  TLS with per-device credentials; public brokers refused.
- Credential status reports fingerprints only (last four characters and
  length); a test forbids the string `api_key` in any serialised status.
- Future-dated readings refused; replay idempotent; readings for unknown ids
  quarantined in the store.
- `/health` publishes file names only, no absolute paths.
- Providers fail closed; warnings never simulated.
- **Platform (since 24 September 2026):** sign-in with role-based access checked
  on the server for every route; Argon2 password hashing; TOTP second factor for
  Managers and Administrators; account lockout after 5 failures and a
  per-address sign-in rate limit; 15-minute idle and 8-hour absolute sessions;
  a hash-chained, HMAC-signed audit trail of every sign-in, page and change,
  with a chain check and CSV export; security headers and a content security
  policy on every response; errors written to `logs/platform-errors.log`.
- **Service lock-down:** a service token is required on every route except
  `/health`, and the service refuses to answer without one unless
  `COLDPROOF_ALLOW_OPEN_SERVICE=1` is set; probes use a narrower ingest token
  that opens the ingest routes only; CORS is off by default; the service listens
  on 127.0.0.1.
- **Action requests:** executive stock decisions (discard, release REVIEW
  stock, transfer, return, take out of service) need a Manager's signed approval
  before they happen, and a Clinical User cannot record stock as discarded,
  transferred or returned without an approved request number.

### 14.3 Gaps, stated

No TLS/HTTPS hosting yet: both processes listen only on 127.0.0.1, and a
reverse proxy is needed before any networked use; sensor-to-service HTTP and
OsmAnd are plain HTTP in the prototype; custody seals use HMAC-SHA256, and
Ed25519 public-key signatures are not built; no independent security review or
penetration test; PostgreSQL for production is written but untested; no
automated backups; probes share one ingest token, not one per device; no
automatic retention limit on position history; device identity and certificate
scheme designed, not implemented; key distribution to depots not performed. The OpenWeatherMap key ending `a947` and the signing key value that
sat in `.env.example` must be treated as disclosed and rotated.

---

## 15. Quality engineering and verification

### 15.1 Test suite: 786 tests, 36 modules, all passing (24 September 2026)

`tests/` holds 28 modules and `web/tests/` holds 8.

| Module | Focus |
|---|---|
| `test_lib.py` | Potency, storage risk, custody, routing, facilities, boundary |
| `test_physics_reference.py` | 32 physics and maths reference tests |
| `test_simulation_reference.py` | 30 Monte Carlo tests checked against closed-form statistics |
| `test_real_data_validation.py` | 5 real-data validation-loop tests |
| `test_pipeline_contract.py` | Every node in dependency order against the real parameters; every output serialises as its catalog type |
| `test_digital_twin.py` | Calibration, uncertainty, drift, provenance, plausibility guards |
| `test_certificate_pdf.py` | Both certificate states, withheld verdict, two-party seal |
| `test_sensors_telematics.py` | Capability gating, position and route reconciliation, credentials |
| `test_planning.py` | Departure ranking, conditions, consignment evaluation |
| `test_weather_providers.py` | Fail-closed providers, warning split |
| `test_store.py` | Persistence, replay idempotence, forecast scoring honesty |
| `test_road_names.py` | Named-segment matching and refusing to guess |
| `test_forecast_scoring.py` | Accuracy arithmetic and the three ways it can lie |
| `test_fleet_progress.py` | Stale or diverted vehicles get no ETA |
| `test_route_speed.py` | Drive time from road class and observed speed |
| `test_stock_batches.py` | Stock batches: lag, Arrhenius link, worse-of rule, time windows, outage outlook, API end to end, rebuild from the store |
| `test_second_audit.py` | Second-audit regressions: WHO VVM budget kinetics, the unbroken freeze run, the integrated vial curve, restart and removal paths, the shared reserve cap, cold-start breaches, drift with a noise floor, empty appliances, seal validation |
| `test_estate_and_feed.py` | The estate starts empty, the demonstration estate loads on request, registration puts no stock in a fridge, stock in and out increments and decrements, the live feed publishes through the ordinary ingest path |
| `test_saws_warnings.py` | SAWS warnings: published payload, request parameters, warnings-only account, fixture labelling, update and cancel, matching, planner and storage effects, key redaction |
| `test_api_contract.py` | The FastAPI service through HTTP, including the warnings path end to end |
| `test_service_auth.py` | Service token, ingest token, open mode refused unless set on purpose |
| `test_route_cost.py` | Potency-weighted routing |
| `test_audit_fixes.py` | Audit regressions (added in the audit) |
| `test_registration_lifecycle.py` | Decommission, restore, purge |
| `test_road_distance.py` | Leg length against the straight line |
| `test_custody_persistence.py` | Chains survive a restart; tampering on disk detected |
| `test_dotenv.py`, `test_route_map_escaping.py` | `.env` reading; escaping in the route map page |
| `web/tests/test_web_accounts.py` | Sign-in, TOTP against the RFC vectors, lockout, rate limit, session limits |
| `web/tests/test_web_rbac.py` | The role matrix; every route either checked or public by design; every area as every role |
| `web/tests/test_web_audit.py` | Audit chain verification; edited, removed and rebuilt rows found; safe CSV export |
| `web/tests/test_web_actions.py` | What to do now, protective and executive actions, signed approvals, the stock gate |
| `web/tests/test_web_portal.py` | Every tab's pages, service errors, security headers, the data browser |
| `web/tests/test_web_privacy.py` | Privacy notice, consent, "My information" PDF, ID numbers refused, erasure |
| `web/tests/test_web_hardening.py` | Hardening suite: approval scope and single use, TOTP replay, session refresh, CSV formulas |

The suite runs with or without Kedro (a faithful stub in `conftest.py`), skips
the FastAPI tests when FastAPI is absent, and blocks network access.

### 15.2 Dashboard render harness (retired)

Kept as a record. The harness was removed with the Streamlit dashboard on
24 September 2026; the platform tests in `web/tests/` replace it.
`tests/harness/run_dashboard.py` executed the whole 3,200-line Streamlit script
against a stubbed widget layer and a fake backend that builds its payloads with
the real library, with every button pressed. Eight scenarios (healthy,
interactive, removal, custody, warnings from the simulated SAWS fixture,
uncalibrated, degraded, no backend), thirteen checks, all passing on
18 September 2026.

### 15.3 Validation suite (20 checks)

| Suite | Check | Result |
|---|---|---|
| Potency | MKT identity on an isothermal trace | PASS (0 error) |
| Potency | MKT exceeds the mean under excursion | PASS (7.89 vs 4.67 °C) |
| Potency | VVM budget calibration at 37 °C | PASS |
| Potency | Two-sided failure: freeze-sensitive vs tolerant | PASS |
| Potency | Freeze damage irreversible after recovery | PASS |
| Potency | Instrument capability qualifies the verdict | PASS |
| Storage risk | Decay constant recovered from a noisy trace | PASS (2.1% error, R² 0.9924) |
| Storage risk | Latent reserve extends holdover | PASS (18 vs 2,090 min) |
| Storage risk | Closed form matches the forward model | PASS |
| Storage risk | Triage ranks by remaining margin | PASS |
| Storage risk | Interruption cause changes the duration model | PASS (p95 4.3 / 6.5 / 11.4 / 18.5 h) |
| Storage risk | Tighter of label and alarm band governs | PASS |
| Reproducibility | Seeded Monte Carlo determinism | PASS |
| Custody | Tamper detection on a silent edit | PASS (detected at seq 1) |
| Custody | Seal verifies under the correct key only | PASS |
| National coverage | Boundary containment incl. enclaves | PASS (10 of 10) |
| National coverage | Road graph scale and connectivity | PASS (1,656,058 edges, 0.86% stranded) |
| Routing | Departure-window sensitivity | PASS (2.02 °C spread) |
| Routing | Graceful degradation without a graph | PASS |
| Predictive accuracy | Forecast error against real observations | **SKIP** (no physical probe yet) |

### 15.4 Verification performed on 18 September 2026

Run for real, with the real pytest 9.1.1, Kedro 0.19.15 and FastAPI 0.141.1,
against a copy of the project folder with the national road graph loaded:

| Check | Result |
|---|---|
| `pytest` | All passed (the suite has since grown to 786 tests, all passing on 24 September 2026) |
| Dashboard harness (since retired) | 13 of 13 |
| `kedro run --pipeline analysis` | 15 of 15 nodes, about 30 s |
| Smoke test of every endpoint (about 70 requests, happy and error paths) | No 5xx, nothing over 3 s |
| Custody flow end to end, including wrong key, wrong facility, second seal | Refused correctly after the fixes |
| Auckland Park to Manguzi | 581.7 km by road against 480.5 km straight line (the old graph returned an impossible 446 km) |

Not run: Streamlit itself (not installable in that environment; covered by the
harness; both since retired), and a full `kedro run` including the graph build stage (the graph is
already built and cached).

---

## 16. Pre-deployment audit: defects found and fixed (22)

| # | Severity | Defect | Root cause | Fix | Test |
|---|---|---|---|---|---|
| 1 | Critical | A wrong receiver key was accepted on Confirm delivery, turning the certificate final and INVALID and locking the real receiver out | The new countersignature was verified against the key that had just produced it | Verify against the facility's receiver key; refuse with 403 and store nothing | `test_api_contract` |
| 2 | Critical | Any facility could confirm a delivery addressed to another | No destination check | Only the dispatch entry's `to_facility` may confirm (403) | `test_api_contract` |
| 3 | High | A blank key silently signed with a configured receiver key | Blank fell back to the configured key | 401 when a key is configured and none is entered | `test_api_contract` |
| 4 | High | Sealing twice replaced the certificate and wiped a countersignature | No seal-once guard | 409 on a second seal | `test_api_contract` |
| 5 | High | A certificate with edited embedded entries still showed a valid seal | The signature covers the head hash, and nothing tied the carried entries to it | `verify_seal` rebuilds the chain from the embedded entries | `test_audit_fixes`, `test_api_contract` |
| 6 | High | Changes to the asset register never reached the running service; 3 appliances on this machine were judged against the wrong product | Start-up let the store's mirrored copy of configuration win | `registered_by` column: configuration wins unless an operator edited the unit | `test_audit_fixes`, live check |
| 7 | High | Blood held at 20 °C for a day was `usable` | No VVM, so no budget rule could fire | Time-above-window rule (review, discard beyond 30 min) | `test_audit_fixes` (5 tests) |
| 8 | Medium | A reading with an unknown asset id created a phantom appliance at facility UNASSIGNED | Auto-registration on first reading | Reading kept in the store, 202 returned, attached on registration; opt-in `COLDPROOF_AUTOREGISTER` | `test_api_contract` |
| 9 | Medium | The pipeline routed on the legacy fish roughness cost while the service used the potency cost | `routing.weighting: spoilage` in parameters and node defaults | Default `thermal` with product and ambient passed through | Pipeline run (6 legs, `thermal`) |
| 10 | Medium | Origin equal to destination was routed and certified as a 1.3 km trip | No check | 400 on evaluate, windows, plan, compare, consignment | `test_api_contract` |
| 11 | Medium | 14 pipeline contract tests failed on any machine with the built graph | The offline acceptance run used the real data paths | The run is isolated in a temporary directory | `test_pipeline_contract` |
| 12 | Medium | Appliances loaded from the store at start-up had no twin; twin metadata could disagree with the monitor | Twins created only on registration | `_ensure_twins` at start-up | Live check |
| 13 | Medium | `docker-compose` mounted `data/` read-only for the backend, so nothing would persist | Configuration error | Read-write mount, plus `conf/local` read-only | Review |
| 14 | Medium | `.env.example` held a real OpenWeatherMap key and a signing key | Committed values | Emptied; both must be rotated | Review |
| 15 | Low | `/health` published absolute Windows paths | Metadata passed through | File names only | `test_api_contract` |
| 16 | Low | A route ambient field of identical fallback samples was reported as a field | `is_constant` checked the count only | Constant when the values do not vary | `test_audit_fixes` |
| 17 | Low | Unknown custody event types, including a second `dispatch`, were accepted | No validation | 400 outside the six allowed types | `test_api_contract` |
| 18 | Low | The dashboard said "Seal on arrival" for a seal made at dispatch | Wording left from the one-signature design | "Seal at dispatch", "Consigned to" | Harness |
| 19 | High | A failed weather request wrote the OpenWeatherMap key to the service log | The exception text carries the URL, and the key rides in it as `appid` | Redacting filter on the weather and SAWS loggers and on probe messages | `test_saws_warnings` |
| 20 | High | Any SAWS warning anywhere in the country would have chosen the scenario for any facility | The feed has no location filter; the code passed `lat`/`lon`, which the API ignores | Warnings matched to facilities and routes by area, road or (on request) province | `test_saws_warnings`, `test_api_contract` |
| 21 | High | The warnings client used parameter names the API does not accept (`since`, `start`, `end`, `lat`, `lon`) and read `area` as a string | Written before the OpenAPI description was available | `timeLastRequest`, `startTime`, `endTime`; `affectedAreas` list; exact schema | `test_saws_warnings` |
| 22 | Medium | A warnings-only AfriGIS account would have been asked for forecasts on every weather lookup | Any SAWS credential enabled the SAWS forecast path | `SAWS_PRODUCTS`, default `warnings` | `test_saws_warnings` |

Items 19 to 22 were found while integrating the SAWS warnings API
specification, before live credentials exist.

Documentation corrected in the same pass: test counts (519 claimed, 511 actual,
594 now), validation totals (18 / 2 claimed, 19 / 1 actual), the primary track
(Track 3 throughout), the road-graph rebuild marked done, the DHT22 scenario in
the data dictionary, the `uv sync --extra app` trap, and the certificate and
security documents.

---

## 17. Configuration reference

### 17.1 Environment variables (service)

| Variable | Default | Purpose |
|---|---|---|
| `COLDPROOF_DATA_DIR` | `data` | Root of all artefacts |
| `COLDPROOF_GRAPH`, `_FACILITIES`, `_SNAP`, `_ASSETS`, `_TWINS`, `_TELEMETRY`, `_DB` | catalog paths | Per-artefact overrides |
| `COLDPROOF_SIGNING_KEY` | demo key | Depot signing key (required before reliance) |
| `COLDPROOF_RECEIVER_KEY_<FACILITY>` | derived | Receiving facility key |
| `COLDPROOF_SALT` | demo salt | Handler pseudonymisation salt |
| `COLDPROOF_SENSOR_STALE_S` | 30 | Ground-truth override window |
| `COLDPROOF_AUTOCAL`, `_AUTOCAL_EVERY`, `_AUTOCAL_MIN_INTERVAL_S`, `_AUTOCAL_SCAN` | on, 12, 15, 600 | Auto-calibration |
| `COLDPROOF_FORECAST`, `_FORECAST_EVERY`, `_FORECAST_HORIZONS` | on, 6, 0.5,2.0 | Predict-then-check |
| `COLDPROOF_AUTOREGISTER` | off | Turn unknown ids into appliances (not recommended) |
| `COLDPROOF_TELEMETRY_FLUSH`, `_TELEMETRY_MAX`, `_REHYDRATE` | 20, 12,000, 2,000 | Stream management |
| `COLDPROOF_ML_AUTO`, `COLDPROOF_ML_REGISTRY`, `COLDPROOF_ML_CONFIG` | 1, `data/06_models/breakdown`, none | Breakdown model: continuous training, registry, overrides |
| `OPENWEATHERMAP_API_KEY` (or `OWM_API_KEY`) | none | Optional; Open-Meteo otherwise |
| `SAWS_CLIENT_ID`, `_CLIENT_SECRET`, `_API_KEY` | none | All three together, or treated as absent |
| `SAWS_PRODUCTS` | warnings | AfriGIS products the account holds; `forecast` is never called unless listed |
| `SAWS_WARNINGS_FIXTURE` (`_FORCE`) | none | File of simulated warnings in the AfriGIS shape, labelled SIMULATED; ignored once credentials exist |
| `COLDPROOF_WARNINGS_REFRESH_S` | 300 | How often the warnings feed is re-read |
| `COLDPROOF_LORAWAN_MQTT_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_CA` | 127.0.0.1, 1883 | LoRaWAN bridge (nothing to set with ChirpStack on the same server) |
| `COLDPROOF_LORAWAN_TOPIC` | `application/+/device/+/event/up` | LoRaWAN bridge |
| `COLDPROOF_MQTT_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_CA` | 8883 | MQTT bridge (Wi-Fi development nodes) |
| `COLDPROOF_SERVICE_TOKEN` | none | Required on every route but `/health`; written by `web/init_platform.py` |
| `COLDPROOF_INGEST_TOKEN` | none | Narrower token for probes; opens the ingest routes only |
| `COLDPROOF_ALLOW_OPEN_SERVICE` | off | With no service token set, the service refuses every request unless this is `1` (closed development machine only) |
| `COLDPROOF_CORS_ORIGINS` | empty | Cross-origin allow-list; empty means none |
| `TRACCAR_URL`, `_USER`, `_PASSWORD`, `_TOKEN` | none | Polling mode only |

### 17.2 Key parameters (`conf/base/parameters.yml`)

Seed 42, deterministic; roads bbox [16.0, −35.1, 33.2, −22.0], snap 150 m,
facility snap 25 km; audit thresholds (≥ 20 facilities, 9 provinces, ≥ 200,000
edges, ≤ 5% stranded, ≤ 10% unreachable facilities); storage risk 1,500 trials,
27 °C ± 2.5, door openings λ 0.5, breach threshold 0.15, four windows (1.5 h
load reduction, 4 h municipal, 4 h distribution fault, 6 h compressor);
routing `thermal`, idle 0.5 h, active cooling, 27 °C, six OD pairs, eight 3-hour
departure windows on a 22 ± 11 °C diurnal curve peaking at 15:00; twin process
noise 0.0008 per day; telematics off-route 2 km, stale 300 s.

---

## 18. Known limitations and technical debt

| Item | Impact | Plan |
|---|---|---|
| No field calibration | Every constant is indicative; no twin is `field_calibrated` | One holdover test on one real fridge, then one node in one clinic |
| No TLS/HTTPS hosting | Both processes listen on 127.0.0.1 only; sign-in, roles, service token and closed CORS are in place | Put a TLS reverse proxy in front before any networked deployment |
| No independent security review or penetration test | The controls are tested by the project's own suite only | Commission one before a pilot |
| PostgreSQL for production written, untested; no automated backups | SQLite on one machine is what has been run | Test PostgreSQL and set up backups before a pilot |
| One shared ingest token for probes | A leaked probe token opens the ingest routes for every device | Per-device probe tokens |
| HMAC (symmetric) signatures | A verifier must hold the key | Ed25519 before any inter-organisation deployment |
| Province by nearest centroid | 98% of HDX facilities have an approximate province | Supply the province boundary file for a spatial join |
| No vehicle-to-consignment binding | Fleet progress compares a fix against whichever route it is given (the platform's live vehicle panel was removed on request) | Bind a device to a consignment at dispatch |
| No position retention limit | POPIA exposure for driver movements | Retention policy and pruning job |
| SAWS warnings adapter unverified against a live response | Written to the published schema; credentials arrive the week of 21 September 2026 | Run `--check-keys`, confirm nothing discarded and every event classified, set `WARNINGS_ADAPTER_VERIFIED = True` |
| Vial lag constants are indicative | `tau` per packaging is an engineering estimate, not a measurement; it affects the vial temperature shown and the outlook, never the verdict (worse-of rule) | Measure with a logger in a vial of water inside each packaging type during the Step 1 holdover test |
| Batch tracking starts when a batch is recorded | Stock already in a fridge is adopted as one batch carrying the whole pooled history, which is conservative but cannot split stock that was really delivered at different times | Record deliveries from the start of a pilot |
| Warning offsets are stress cases | A warning carries a category, not an anomaly, so +10 / +5 / −8 °C are this system's own named cases | Calibrate against observed temperatures during past warnings using the 31-day history |
| Platform not clicked through on Windows | It was driven in a headless browser on Linux | One manual walkthrough as each role before the demonstration |
| Stock-system mapping specified, not implemented | No live SVS / RxSolution integration | Needs a provincial instance |

---

## 19. Technical roadmap

1. **Before the demonstration**: rotate both disclosed keys, set real signing and
   receiver keys, click through the platform once as each role, confirm each appliance
   card shows its configured product after the first restart.
2. **When the SAWS key arrives**: set the three credentials, keep
   `SAWS_PRODUCTS=warnings`, run `--check-keys`, verify the adapter against the
   live feed, and add any municipality spellings SAWS uses to
   `weather_warnings.facility_areas`. Then use the 31-day history to compare
   the stress offsets with observed temperatures during real warnings.
3. **Step 1, one afternoon**: one logger in one real fridge, unplugged for three
   hours, posted to `/v1/assets/fit` or streamed. Stop condition: if measured
   decay constants differ from the indicative ones by more than about a factor
   of two, rebuild the model before deploying anything.
4. **Step 2, two weeks**: one ESP32 + TMP117 node in one clinic; the forecast
   accuracy check turns from SKIP to a result.
5. **Step 3, three months**: one district, 10 to 20 appliances, depot-held keys,
   HTTPS hosting, Ed25519, per-device probe tokens.
6. **Step 4, provincial**: PostgreSQL, stock-system integration, SAHPRA opinion.

---

## 20. Appendix: glossary and key constants

**Adjuvant**: substance that strengthens the immune response; aluminium
adjuvants are destroyed by freezing. **Arrhenius relationship**: temperature
dependence of reaction rate. **Decay constant k**: how fast an unpowered
appliance approaches ambient, per hour. **Digital twin**: persistent model of one
appliance that improves as it is observed. **HMAC**: keyed hash used as a
signature. **Kalman filter**: combines a new measurement with an estimate in
proportion to their uncertainties. **MKT**: the single steady temperature that
causes the same degradation as a varying history. **PQS**: WHO Performance,
Quality and Safety standard. **VVM**: vaccine vial monitor; responds to heat
only.

| Constant | Value |
|---|---|
| ΔH (activation energy) | 83,144.63 J/mol (ΔH/R = 10,000 K) |
| Freeze point / dwell | −0.5 °C / 15 min |
| VVM budgets | VVM30 720 h, VVM14 336 h, VVM7 168 h, VVM2 48 h at 37 °C |
| Review / discard | 50% / 100% of budget |
| Blood excursion limit | 30 min above 6 °C (configurable programme default) |
| Tier boundaries | act now < 30 min, at risk < 90 min, stale feed 30 min |
| Twin guards | k 0.02 to 6 /h, interval 5 s to 3 h, R² ≥ 0.90, ≥ 6 samples, ≥ 2 °C rise |
| Kalman | Q 0.0008 /day, prior log-SD 0.35, episode variance 0.006 |
| Forecast scoring | horizons 0.5 h and 2 h, match within 7.5 min |
| Route fallback | ×1.30 detour, 70 km/h |
| Telematics | off route > 2 km, live fix ≤ 15 min |

---

<!-- PART B -->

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
| Microcontroller | ESP32 (Wi-Fi), for development | Heltec WiFi LoRa 32 (V3): ESP32-S3 with SX1262 LoRa radio and LiPo charger |
| Sensor | DHT22 | TMP117 (plus or minus 0.1 °C class) or SHT4x |
| Range needed | 2 to 8 °C storage, freeze detection below −0.5 °C | Same; the sensor must read below 0 °C or it cannot certify freeze-free stock |
| Reading interval | Configurable, a few minutes | Same |
| Transport | MQTT, TLS switch in firmware | LoRaWAN 1.1 (OTAA, Class A, EU868) to the hospital's own ChirpStack through one gateway on the server's UPS; firmware built (`hardware/lorawan_node/`) |
| Offline behaviour | Buffer and replay with original timestamps and sequence numbers | Confirmed uplinks; 24 hours of batches kept and resent; readings dated by age, so no clock is needed |
| Local alarm | None | Buzzer and light at the appliance, with or without the network |
| Power | USB supply | USB supply and LiPo cell (charger on the board); days on battery with Wi-Fi off |
| Enclosure | Bench | Sealed plastic enclosure outside the cabinet, probe lead through the door seal |
| Identity | `asset_id` in firmware | Per-node DevEUI and keys; `asset_id` / `room_id` tag in ChirpStack; serial number and calibration record in the store |

The sensor capability rules in `sensors.py` (section 7.9) decide what a given
sensor is allowed to certify. The DHT22 reads down to −40 °C and its
plus or minus 0.5 °C accuracy only just meets the WHO PQS bar, with no margin for
drift and no traceable calibration, so it is used to develop and demonstrate,
not to certify a batch. The TMP117 (plus or minus 0.1 °C, traceable) is the
field choice.

### 21.2 Bill of materials (per node, indicative)

| Part | Qty | Indicative cost (R) | Notes |
|---|---|---|---|
| ESP32 development board | 1 | 90 to 160 | Wi-Fi microcontroller |
| TMP117 or SHT4x sensor board | 1 | 120 to 230 | Plus or minus 0.1 to 0.2 °C class; replaces the prototype DHT22 |
| Sealed enclosure and cable gland | 1 | 60 to 120 | Probe lead passes through the fridge seal |
| Probe lead and connectors | 1 | 30 to 60 |  |
| Li-ion cell and charge module | 1 | 60 to 130 | Keeps the node reporting during a power cut |
| USB power supply | 1 | 40 to 100 |  |
| **Total components** |  | **400 to 800** | Supplier list prices, September 2026; not quotes |

**LoRaWAN field unit (October 2026 design).** The board changes and a buzzer is
added; the rest is as above:

| Part | Qty | Indicative cost (R) | Notes |
|---|---|---|---|
| Heltec WiFi LoRa 32 (V3), 868 MHz, with antenna | 1 | 350 to 550 | Replaces the ESP32 board and the charge module (charger on board). Estimate; to be confirmed with supplier quotes |
| TMP117 sensor board | 1 | 120 to 230 |  |
| LiPo cell, 2,000 to 3,000 mAh, JST 1.25 | 1 | 60 to 120 |  |
| 3 V active buzzer | 1 | 10 to 20 | Local alarm |
| Enclosure (plastic, not metal), gland, probe lead, USB supply | 1 | 130 to 280 | As above |
| **Total components** |  | **about 670 to 1,200** | Estimate, not quotes |
| Gateway per site (indoor, 8-channel, EU868, PoE, ICASA approved) | 1 per site | about 4,000 to 6,000 | Shared by every node in the building; replaces Wi-Fi or mobile data routers |

The pricing in section 28 and the pilot budget still use the Wi-Fi bill of
materials above; revise them once supplier quotes for the LoRaWAN parts are in.

### 21.3 Vehicle tracking

No custom hardware. Drivers run the free Traccar Client app, which posts to
`/v1/telematics/incoming`, or an existing Traccar server is polled (section 11).

---

## 22. Reliability and performance specification

### 22.1 Measured in the test environment

| Measure | Result | Date and basis |
|---|---|---|
| Automated test suite | 786 of 786 pass (36 modules) | 24 Sep 2026, test environment |
| Internal validation suite | 19 pass, 0 fail, 1 skip of 20 | 18 Sep 2026; the skip needs a physical probe |
| Platform tests | Every platform page requested as every role; sign-in, roles, audit chain, action requests, privacy, hardening | 24 Sep 2026, part of the 786 (the earlier dashboard harness was retired with the dashboard) |
| Analysis pipeline | 15 of 15 steps in about 26 to 31 s | 18 Sep 2026 |
| Live API smoke test | About 70 calls, 0 server errors, all under 3 s | 18 Sep 2026, normal and error paths |
| Trip plan on the national graph | 1 to 6 s per plan | 18 Sep 2026 |
| Service start-up with national graph | About 16 s, about 2.5 GB memory | 18 Sep 2026 |
| Pre-deployment audit | 22 defects found and fixed; a second audit found and fixed 29 more | 18 to 24 Sep 2026 |
| Field uptime | Not available | Not deployed |

### 22.2 Pilot service levels (targets)

| Metric | Pilot target | How it is measured |
|---|---|---|
| Service availability | At least 99.5% per month | Health endpoint polled every 5 minutes |
| Reading completeness | At least 98% per appliance per day | Readings received against readings expected |
| Reading loss after buffering | Zero | Probe sequence numbers checked for gaps |
| Silent probe detection | Within 30 minutes | Stale-feed flag time against last reading |
| Critical incident restore | Within 4 working hours | Incident log |
| Probe hardware failure rate | Under 5% per year | Failed nodes against installed nodes |
| Prediction error (30 min horizon) | To be set after the Step 1 holdover test | Built-in forecast scoring |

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

| Risk | Likelihood | Impact | Control |
|---|---|---|---|
| Wrong usable verdict on damaged stock | Low | High | Verdicts from published pharmaceutical science with inputs recorded; language model cannot change a verdict; predictions scored against outcomes |
| Freeze damage not detected | Medium | High | Separate freeze rule; sensors that cannot read below 0 °C cannot certify freeze-free stock |
| Thermal model constants wrong for real fridges | Medium | High | Step 1 holdover test with a stop condition; twins learn per appliance; uncertainty shown |
| Simulated data mistaken for real | Low | High | Permanent source tag on every reading; simulated readings excluded from evidence and calibration |
| Probe goes silent or fails | Medium | Medium | Stale feed raises priority; spare-probe pool; paper chart as fallback |
| Power or network outage at facility | High | Medium | Node battery and buffer; offline service; readings replayed later |
| Tampered custody record | Low | High | Hash chain and two signatures; tampering shown, never hidden |
| Key disclosure | Medium | High | Fingerprints only in status; log redaction; rotation procedure; Ed25519 planned |
| Unauthorised access to the service | Medium | Medium | Sign-in with roles, a second factor for Managers and Administrators, lockout and a signed audit trail on the platform; a token on every service route; both processes on 127.0.0.1. HTTPS hosting and an independent security review still to come before a pilot |
| Weather feed unavailable | Medium | Low | Labelled fallback; the system reports the fallback and never invents a value |
| Regulatory classification as a medical device | Medium | Medium | SAHPRA opinion before deployment; ISO 13485 path prepared |
| Single-founder dependency | High | High | Documentation, tests and run order written so another engineer can take over; early hire and advisory board in growth plan |
| Pilot site not secured | Medium | High | mLab Northern Cape network; approach several districts in parallel |

### 23.2 Incident severity

| Level | Definition | Example | Response |
|---|---|---|---|
| 1 | Stock at risk or data integrity in doubt | Wrong verdict suspected; custody chain broken | Facility and district pharmacist told within 1 hour; manual fallback; fix within 4 working hours |
| 2 | Service down | Backend not reachable | Restore within 4 working hours; probes keep buffering |
| 3 | Degraded | Weather fallback in use; one probe silent | Fix within 2 working days |
| 4 | Minor | Display or report issue | Next planned release |

### 23.3 Response procedure

1. **Detect** through health checks, stale-feed alerts and user reports.
2. **Classify** with the severity table.
3. **Contain and communicate.** Severity 1: facility and district pharmacist
   told within one hour; fall back to the paper temperature chart.
4. **Recover and verify.** Restore, then re-run custody verification
   (`/v1/consignments/{consignment_id}/verify`) and the validation suite.
5. **Review** within five working days, adding an automated test for the cause
   (the same rule used for the 22 audit fixes in section 16).

A breach of personal information is reported to the Information Regulator and
affected people under POPIA section 22. The procedure is written and has not
yet been run in the field.

---

## 24. Maintenance, support and release specification

### 24.1 Support levels (planned)

| Level | Who | Role |
|---|---|---|
| 1 | Facility champion (trained staff member) | First questions, probe checks, reboots, reporting a fault |
| 2 | District pharmacist or district IT | Priority list questions, spare-probe swaps, escalation |
| 3 | Tech Trail Digital Solutions | Software faults, data questions, updates; phone, email and remote session; 4-hour response for critical issues in working hours |

### 24.2 Maintenance schedule (planned)

| Task | Frequency | Detail |
|---|---|---|
| Database backup | Daily, automatic | Single-file SQLite copy kept off the machine |
| Health and completeness check | Continuous | Stale feeds, fallbacks and missing readings reported by the service itself |
| Software update | Monthly window | Passes full test suite, tested at one site first, can be rolled back |
| Probe accuracy check | Quarterly | Against a reference thermometer; drift beyond 0.5 °C means recalibrate or replace |
| Credential rotation | Every 6 months or on disclosure | Signing keys, broker credentials and API keys |
| Service report to district | Monthly | Uptime, completeness, incidents, prediction accuracy |
| Risk register review | Monthly (quarterly with advisory board) | New risks, control status, incident causes |

### 24.3 Release process

1. Change made on a branch; the full test suite (786 tests, including the
   platform tests for every role) must pass.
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

| Requirement | How ColdProof SA addresses it | Status | Next step |
|---|---|---|---|
| POPIA (Act 4 of 2013) | Minimal personal information; staff hashed; no patient data; positions tied to assets | By design | Register Information Officer; set retention period |
| POPIA section 22 (breach notification) | Incident process includes notifying the Information Regulator and affected people | Process defined | Test during pilot |
| Medicines and Related Substances Act / SAHPRA device regulation | No patient-level decision; our reading is that it is not a medical device | Our view only | Request SAHPRA opinion; ISO 13485 and s22C licence if classified |
| SAHPRA guidance on AI/ML-enabled devices (2025) | Deterministic engine separated from the language model; model has no decision role | Designed for it | Use in SAHPRA discussion |
| WHO PQS temperature monitoring | Sensor rules enforce plus or minus 0.5 °C accuracy; freeze rule | In software | Field units use TMP117 or SHT4x |
| ICH Q1A, USP chapter 1079 | Mean kinetic temperature computed to these definitions | In software | None |
| National Health Normative Standards Framework for Interoperability | Guides the stock-system and reporting interfaces | Planned | Agree profile with pilot province |
| HL7 FHIR | Device, Observation and SupplyDelivery resources | Planned | Implement after pilot |
| ECT Act (Act 25 of 2002) | Signed, hash-chained electronic records designed to stand as evidence | By design | Legal review in growth plan |
| ISO 13485 quality management | Only needed if classified as a device | Not started | Depends on SAHPRA opinion |

### 25.2 POPIA conditions

| POPIA condition | Application |
|---|---|
| Accountability | Founder acts as Information Officer; registration before the first pilot |
| Processing limitation | Only what cold-chain monitoring needs; no patient data |
| Purpose specification | Stock integrity and custody evidence only; retention period set with the province |
| Further processing limitation | Data not used for any other purpose |
| Information quality | Validation on ingest; source tag on every reading |
| Openness | Privacy notice every platform user confirms at first sign-in; POPIA notices on the paper forms; a plain-language notice for drivers at pilot sites |
| Security safeguards | See security controls table |
| Data subject participation | A "My information" page where a platform user sees their information and downloads it as a PDF; an erasure command (`manage.py erase_personal_data`); drivers can ask what is held about them |

### 25.3 Personal information held

| Data | Personal? | Handling |
|---|---|---|
| Patient data | Not held | No fields exist |
| Staff who dispatch or receive | Pseudonymised | Salted one-way hash of the staff number |
| Platform users | Yes | Username, role, sign-in and audit records; email and staff number only on the person's own withdrawable consent; South African ID numbers refused in free-text notes. See `docs/POPIA.md` |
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

| Interface | Status | Detail |
|---|---|---|
| REST API (JSON) | Built | 71 documented endpoints for every function, behind a service token |
| LoRaWAN sensor ingest | Built | ChirpStack v4 (open source, local), per-node keys, payload v1; bridge to the same ingest endpoints |
| MQTT sensor ingest | Built | Per-device topics, TLS (Wi-Fi development nodes) |
| HTTP sensor ingest and logger CSV import | Built | Lets existing loggers feed the system |
| Traccar vehicle positions | Built | Direct from phones or by polling an existing Traccar server |
| SAWS warnings (AfriGIS API) | Built, live verification pending | OAuth2; feed and 31-day history |
| Weather forecasts (OpenWeatherMap, Open-Meteo) | Built | With labelled fallback |
| Stock disposition message for SVS / RxSolution | Message built, not connected | Needs a provincial test instance |
| HL7 FHIR resources | Planned | Device, Observation, SupplyDelivery |
| District health information system indicators | Planned | Monthly excursions, doses at risk, completeness |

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

| Role | Today | With ColdProof SA |
|---|---|---|
| Facility nurse | Reads the fridge thermometer twice a day and writes it on a paper chart | Checks a screen that says which fridge to deal with first and how long it has |
| District pharmacist | Hears about problems after stock is lost | Plans stock moves from a ranked list, with departure times checked against weather warnings |
| Depot | Paper dispatch note | Seals a signed custody record; the clinic countersigns on arrival |
| Quality manager | Relies on one person's note to justify a discard | Has a verifiable certificate with the full temperature history |

---

## 27. Deployment and operational requirements

### 27.1 Infrastructure

| Where | Requirement | Notes |
|---|---|---|
| Each fridge or cooler | One probe node and a power outlet | Battery keeps it reporting during a power cut |
| Each facility | One LoRaWAN gateway next to the server, both on a UPS | No Wi-Fi or mobile data needed by the nodes; 24 hours buffered on each node if the gateway or server is down |
| District or depot | One computer: modern processor, 8 GB memory or more, 10 GB disk, Windows or Linux | National road map uses about 2.5 GB of memory |
| District or depot | Internet optional | Needed for forecasts, warnings and remote support |
| Province (later) | PostgreSQL server | Same schema; one database for many districts |

### 27.2 Staffing

| Role | Time | Notes |
|---|---|---|
| Facility nurse or pharmacy assistant | About 5 minutes, twice a day | Replaces most paper chart time |
| District pharmacist | About 30 minutes a day | Priority review and stock moves |
| Depot staff | A few minutes per consignment | Create, seal and hand over the custody record |
| Facility champion | As needed | First-line support |
| Tech Trail support technician (growth) | One per 150 to 200 fridges | Installation, swaps, level 3 support |
| Clinical pharmacist adviser (growth) | Part-time | Clinical safety sign-off |

### 27.3 Current deployment status

Not deployed at any site. Demonstration data is simulated (`local_sim`) and
attached to real register entries such as Jozini Clinic, Manguzi Hospital
Clinic and the Northern Cape Provincial Depot. None of these facilities has
equipment installed or is involved.

### 27.4 Staged rollout

| Step | Duration | Scope | Exit condition |
|---|---|---|---|
| 1. Holdover test | One afternoon | One logger in one real fridge, unplugged for three hours | If measured warming rates differ from our starting values by more than about double, rebuild the model before going further |
| 2. Single clinic | Two weeks | One ESP32 + TMP117 node in one clinic | Forecast accuracy check turns from skip to a result; completeness at least 98% |
| 3. District pilot | Three months | 10 to 20 fridges in one district; preferred Northern Cape | Pilot KPIs met; HTTPS hosting and Ed25519 in place; user acceptance measured |
| 4. Provincial rollout | 12 months+ | All facilities in a province | SAHPRA opinion received; stock-system integration live; PostgreSQL |

### 27.5 Pre-pilot hardening checklist

- [ ] Rotate both disclosed keys (section 19).
- [x] User login and role-based access (the web platform, 24 September 2026).
- [x] Service token on every route; CORS closed by default.
- [ ] HTTPS reverse proxy for HTTP ingest and telematics.
- [ ] Ed25519 signatures for certificates.
- [ ] Independent security review or penetration test.
- [ ] PostgreSQL tested for production; automated backups.
- [ ] Per-device probe tokens.
- [ ] Vehicle position retention period and pruning job.
- [ ] Information Officer registered with the Information Regulator.
- [ ] SAWS warnings adapter verified against the live feed.

---

## 28. Manufacturing and production plan

### 28.1 Production stages

| Stage | Volume | Who builds | Notes |
|---|---|---|---|
| Pilot batch | 20 to 50 nodes | In-house | About 8 to 10 nodes per person-day including flashing, two-point calibration and a 24-hour soak test |
| District scale | 100 to 500 nodes | South African contract manufacturer (not yet selected) | Simple custom board to cut wiring and cost |
| Provincial scale | 500+ nodes | Contract manufacturer | Batch quality control, serial numbers, traceable calibration record per node |

### 28.2 Per-unit quality steps

1. Flash firmware and run the built-in self-test.
2. Compare against a reference thermometer at two temperatures (about 5 °C and about 25 °C).
3. Log for 24 hours and check for gaps and drift.
4. Register the unit with its serial number and calibration record in the system.

### 28.3 Cost and pricing

| Item | Amount (R) | Basis |
|---|---|---|
| Once-off per monitored fridge | 1,500 | Proposed pilot price |
| of which components | 400 to 800 | Bill of materials |
| of which assembly, calibration and test | about 250 | Labour estimate |
| of which installation and travel share | about 200 | Estimate for a clustered district |
| Monthly per fridge (software, support, updates) | 150 | Proposed pilot price |
| Licence fee during the pilot | 0 |  |
| **Five-year cost per fridge** | **10,500** | 1,500 + 60 months x 150 |
| Cloud or per-message fees | 0 | Runs on one district computer, offline |

Prices are a proposal for the pilot and have not been agreed with a customer.

### 28.4 Indicative pilot budget

| Item | Estimate (R) | Notes |
|---|---|---|
| 50 calibrated probe nodes (20 installed, spares, test units) | 40,000 | At upper component cost |
| Reference logger and calibration equipment | 15,000 |  |
| District computer | 15,000 | If the district cannot provide one |
| Mobile data routers and three months of data | 22,000 | Where clinic Wi-Fi is not available |
| Travel, installation and on-site training (Northern Cape) | 40,000 |  |
| Regulatory advice for the SAHPRA opinion | 30,000 |  |
| Independent security review | 40,000 |  |
| POPIA and legal review | 10,000 |  |
| Contingency (10%) | 21,200 |  |
| **Total** | **233,200** | Planning estimate, not quotes |

---

## 29. KPIs and measurement

| KPI | Definition | Target | Status |
|---|---|---|---|
| Prediction error | Mean absolute error, predicted against actual, at 30 min and 2 h | Set after Step 1 | Built in, test data only |
| Prediction bias | Average signed error | Close to 0 | Built in, test data only |
| Interval coverage | Share of outcomes inside the stated 95% range | About 95% | Built in, test data only |
| Real-instrument share | Share of readings from real probes | 100% in pilot | Built in |
| Service availability | Monthly uptime | At least 99.5% | Pilot |
| Reading completeness | Received against expected per fridge per day | At least 98% | Pilot |
| Silent probe detection | Time to flag | Under 30 min | Pilot |
| Doses discarded for temperature | Per facility per quarter, against previous year | Reduction | Pilot |
| Excursions caught early | Caught before stock was lost | Increase | Pilot |
| Freeze events detected | Count per quarter | All | Pilot |
| Time to action | Excursion to response | Reduction | Pilot |
| Custody completeness | Movements with a countersigned record | At least 90% | Pilot |
| Staff time on temperature recording | Minutes per week | Reduction | Pilot |
| System Usability Scale | Standard 10-question score | Above 70 | Pilot |

### 29.1 Studies done and planned

| Study | Status | Result |
|---|---|---|
| System validation suite (20 checks) | Done, internal, unpublished | 19 pass, 0 fail, 1 skip (needs a probe) |
| Parameter recovery | Done, internal | 2.1% error, R² 0.99 |
| End-to-end calibration | Done, internal | 1.20 to 0.64 per hour (true 0.62); simulated curve correctly not counted as evidence |
| Departure timing (6 routes, 6 provinces) | Done, internal | About 2 °C spread from timing alone |
| Weather warnings (simulated SAWS feed) | Done, internal | 5 to 12 of 24 slots marked not advised; up to 5.7 °C spread |
| Custody tamper tests | Done, internal | All tampering detected or refused |
| Pre-deployment audit | Done, internal | 22 defects found and fixed |
| Fridge holdover study | Planned | Step 1 of the growth plan |
| Single-clinic study (2 weeks) | Planned | Scores real predictions |
| District pilot (3 months) | Planned | Impact KPIs; ideally led by a university group |
| Usability study | Planned | Nurses and pharmacists; SUS and interviews |
| Cost-effectiveness study | Planned | Cost per dose saved, break-even, five-year comparison |

---

## 30. Growth plan and organisation

### 30.1 Timeline

| When | Milestones |
|---|---|
| Q4 2026 | Verify SAWS warnings against the live feed; rotate disclosed keys; Step 1 holdover test; register Information Officer; approach pilot districts through mLab Northern Cape |
| Q1 2027 | Step 2 single clinic; HTTPS hosting and Ed25519; request SAHPRA opinion; form advisory board; build pilot batch |
| Q2 to Q3 2027 | Step 3 district pilot (10 to 20 fridges, three months); usability study; independent security review; first hire |
| Q4 2027 | Publish pilot results and cost-effectiveness analysis; first paid support agreement; custom circuit board; select contract manufacturer |
| 2028 | Provincial rollout; PostgreSQL; SVS / RxSolution connection; FHIR and district indicators; blood and other medicines |
| 2029 onward | Further provinces; private sector; neighbouring SADC countries |

### 30.2 Partners

| Organisation | Relationship | Role |
|---|---|---|
| mLab Northern Cape (Galeshewe, Kimberley) | Current: incubation and mentorship | Business development mentorship; link to Northern Cape pilot |
| South African Weather Service via AfriGIS | Supplier (data access) | Official severe weather warnings |
| OpenStreetMap, Humanitarian Data Exchange | Open data | National road network, health facility register |
| OpenWeatherMap, Open-Meteo | Supplier (data access) | Weather forecasts |
| Traccar | Open-source software | Vehicle tracking |
| Provincial Department of Health | Sought | Host a district pilot |
| University research group | Sought | Independent validation study |
| Electronics contract manufacturer | Sought | Hardware at district scale |
| Regulatory adviser | Sought | SAHPRA opinion |
| Cold-chain equipment suppliers, NGOs | Sought | Distribution and installation |

### 30.3 Governance and team

Today: one founder (Thabiso Lekwadu, Tech Trail Digital Solutions) with
incubation and mentorship from mLab Northern Cape. Every change passes the
test suite; thresholds are version-controlled; open risks are
listed in section 18.

| Planned role | Purpose |
|---|---|
| Clinical pharmacist (immunisation programme experience) | Clinical safety sign-off for changes that affect a verdict |
| Cold-chain logistics specialist | Operational fit and distribution |
| Regulatory and quality adviser | SAHPRA opinion; ISO 13485 if required |
| Information security adviser | Security review and POPIA |

| Hire | When | Why |
|---|---|---|
| Field support technician | District pilot | Installation, swaps, level 3 support in the field |
| Hardware and quality lead | Before district-scale production | Contract manufacturer management, calibration records |
| Part-time clinical pharmacist | District pilot | Clinical input and sign-off |
| Software engineer | Provincial rollout | Reduce single-founder dependency; integration work |

### 30.4 Not yet done

- Not deployed anywhere; no field uptime or outcome data.
- No customers, contracts, revenue or external funding.
- Thermal constants are indicative until the Step 1 holdover test.
- No HTTPS hosting yet; both processes listen on the local machine only.
- Signatures are symmetric (HMAC); Ed25519 is planned.
- SAWS warnings adapter not yet verified against a live response.
- Stock-system message built but not connected to a live system.
- No regulatory opinion, POPIA registration or independent security review yet.
- Single-founder team.
