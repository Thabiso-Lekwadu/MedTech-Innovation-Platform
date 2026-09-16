# ColdProof SA

**Predictive cold-chain integrity for vaccines and perishable medicines, nationally.**

A Kedro project. Refactor of **EcoTransit NC** (fish/seafood cold chain, MICT SETA
Hackathon) for the 2026 South Africa MedTech Innovation Challenge.
**Category A · TRL 4 · Track 2 primary.** Closes 25 September 2026.

---

## Quick start

Everything runs through [uv](https://docs.astral.sh/uv/).

```bash
uv sync                       # core: the pipeline and the domain library
uv run kedro run              # full run, offline, ~10 seconds
uv run pytest                 # 152 tests
```

That first run completes **with no network and no downloads**, and tells you
exactly what it could not do:

```
WARNING | [REPORTING] This run is DEGRADED in 4 way(s):
WARNING |   - No national road graph: every route is a flagged straight-line estimate.
WARNING |   - Facility registry is the bundled seed set only (35 facilities).
WARNING |   - 6 of 6 routed legs are straight-line estimates.
WARNING |   - Validation SKIPPED 1 check(s): Road graph scale. A SKIP is not a PASS.
```

To make it national:

```bash
uv sync --extra geo                   # geopandas/GDAL, only needed for this
uv run coldproof-build --all          # HDX facilities + SA boundary + ~300 MB of roads
uv run kedro run                      # now with real national coverage
```

To run the service and the dashboard:

```bash
uv sync --extra app
uv run uvicorn app.backend:app --port 8000
uv run streamlit run app/dashboard.py            # http://localhost:8501
uv run python -m app.local_probe_feed --asset JOZ-FRIDGE-03 --scenario freeze
```

To check every credential — one real call per provider, no secret printed:

```bash
uv run coldproof-build --check-keys
```

Field hardware (ESP32 probe over MQTT; Traccar Client for vehicle positions) is
in [`hardware/README.md`](hardware/README.md). Nothing in this repository ships
an API key.

Optional local LLM (`uv sync --extra ai`). Without it the advisory layer uses a
deterministic briefing and the system is fully functional — which is the point.

---

## Read first

| Document | What it is |
|---|---|
| **[`Application_Dossier.md`](Application_Dossier.md)** | The application. **Part 0 lists seven gaps and overclaims — start there.** |
| **[`DATA_DICTIONARY.md`](DATA_DICTIONARY.md)** | Every number the system uses, where it came from, and whether anyone has checked it against reality. **Read §1 and §6.** |
| **[`Codebase_Audit.md`](Codebase_Audit.md)** | Module-by-module map of the EcoTransit codebase against the Challenge specs. |
| [`hardware/README.md`](hardware/README.md) | Probe firmware, sensor choice, Traccar setup. |
| `data/09_reporting/validation_report.md` | Generated evidence. Failures and skips included. |

---

## Layout

```
conf/base/           parameters.yml, catalog.yml, logging.yml, credentials.yml
conf/local/          real credentials (git-ignored)
data/01_raw … 09_reporting
src/coldproof_sa/
├── lib/             the domain science — pure Python, no framework
├── pipelines/       thin Kedro wrappers over lib/
├── hooks.py         stage banners, lineage, credential injection
├── pipeline_registry.py
├── settings.py
└── cli.py           `coldproof-build` — the network-touching stages
app/                 FastAPI service, Streamlit dashboard + route map, MQTT bridge,
                     Traccar client, probe feed
hardware/            ESP32 probe firmware, Wokwi diagram, wiring notes
tests/               152 tests: domain library, digital twin, sensors
                     & telematics, pipeline contracts
```

**`lib/` holds no Kedro import.** The science stays runnable in a notebook, a
test, or the FastAPI service without dragging a pipeline runtime along. The
pipelines are wrappers; if a node is doing arithmetic, it is in the wrong place.

### Pipelines

| Pipeline | Produces |
|---|---|
| `facilities` | National registry from the HDX export, or the bundled seed set; coverage report |
| `road_network` | SA boundary, national OSM extract, routable graph, facility snap, graph metrics |
| `data_audit` | Quality gates on the registry and the graph, with published thresholds |
| `digital_twin` | Per-appliance self-calibrating models: ingest telemetry, fold in every warming episode, report drift |
| `storage_risk` | Asset register, interruption Monte-Carlo, triage order — using each twin's learned constants |
| `routing` | OD legs scored for potency, departure-window ranking |
| `reporting` | Validation suite, system status |

Useful slices:

```bash
uv run kedro run --pipeline calibrate    # ingest new telemetry, update the twins (the loop you run most)
uv run kedro run --pipeline analysis     # re-score risk/routing on an existing graph
uv run kedro run --pipeline geography    # rebuild registry + graph + audit
uv run kedro run --pipeline validation   # the evidence suite alone
uv run kedro run --node storage_risk_triage
```

---

## The digital twin

Each appliance has a persistent model of itself that gets better the longer it is
installed. Three properties make it a twin rather than a model of a fridge:

**Persistent identity.** `data/06_models/asset_twins.json` carries every
appliance's parameters, its uncertainty, and every calibration it has ever had —
accepted and rejected, with reasons, so *"why has this fridge not calibrated in
six weeks"* is answerable.

**Continuous calibration from ordinary operation.** No holdover test, no
technician, no scheduled downtime. `detect_warming_episodes` finds the natural
experiments already in the telemetry — every power cut, every long door-open,
every defrost is a free measurement of that appliance's decay constant — and
folds each one in as a **scalar Kalman update on log k**, treating the true
constant as a slowly-drifting random walk:

```
predict:   P ← P + Q·Δt        uncertainty grows between measurements
gain:      K = P / (P + R)     R is this measurement's own variance
update:    x ← x + K·(z − x)
           P ← (1 − K)·P       uncertainty shrinks with evidence
```

Two things follow that a refit cannot give you. Uncertainty is first-class, so a
new appliance's margin is visibly a guess and a well-measured one's is worth
acting on. And genuine drift separates from noise: `Q` states how fast a fridge
can plausibly change on its own, so a rise larger than `Q` explains is a physical
change — a perishing door seal, lost thermal mass, a failing compressor — and
`drift_report` names it, months before it costs a batch.

**Confrontation with reality.** The twin predicts, the next reading arrives, and
the residual is scored. A twin whose residuals drift systematically says so
rather than quietly being wrong.

```bash
uv run kedro run --pipeline calibrate     # ingest telemetry, update every twin
curl localhost:8000/v1/twins              # what each one knows, and how well
curl "localhost:8000/v1/twins/JOZ-ILR-01/forecast?hours=6&ambient_c=32"
```

Three guards exist because the loop was tested against its own live path rather
than only in theory, and each one caught a real failure:

| Guard | The failure it caught |
|---|---|
| Sampling interval must be 5 s – 3 h | A bridge replaying a buffer after reconnect delivered 40 readings in milliseconds. R² = 0.999, answer `k = 82/h`. |
| Fitted `k` must be 0.02 – 6 /h | Anything outside is a clock, sensor or labelling fault, not a property of a fridge. |
| Leading plateau trimmed from an episode | Two hours at setpoint before an outage dragged a textbook curve to R² = 0.74, below the gate. Noisy loggers escaped it by accident. |

---

## What the routing does, and what it is worth

It does pick a road, and it picks it on a spoilage-weighted cost:

1. A graph is built from OpenStreetMap freight-relevant classes (motorway →
   unclassified; farm tracks excluded, because a refrigerated van does not use
   one).
2. Each facility snaps to its nearest road node within 25 km. Further than that
   is reported as an OSM coverage gap, not guessed at.
3. Dijkstra runs on a cost that is travel time **plus** a thermal/roughness
   penalty, so the chosen road is the one that minimises predicted potency loss
   rather than minutes.
4. Cargo temperature is integrated along that leg and returned as a potency
   verdict: arrival temperature, peak, VVM budget consumed, usable / review /
   discard.

**And here is the part worth stating plainly, because the project's own
validation says it:** on long-haul South African pairs the spoilage-optimal path
and the time-optimal path are usually *the same road*, and the gain is **0.4%**
against a 5% target. The trunk network is good enough that the safest road is
normally the fastest one. `/v1/trip/compare-weightings` exists so that claim
keeps being tested rather than repeated, and it reports the difference whatever
it turns out to be.

So route selection is a working feature, not the differentiator. The two
decisions that do pay:

- **When to leave.** Departure-window ranking moves peak cargo temperature by
  degrees, not fractions of a percent.
- **Which appliance breaches first, and in how many minutes.** The storage leg,
  where vaccines spend more than 99% of their life, through each appliance's own
  digital twin.

The dashboard draws the chosen road on an OpenStreetMap basemap, coloured by the
cargo temperature predicted at each point, with the vehicle running along it —
from the same integration that produced the disposition, so the picture and the
verdict cannot disagree. A leg with no road path is drawn dashed and red with a
banner saying it is an estimate, because a straight line rendered like a route is
how an estimate starts being read as a measurement.

---

## The instrument decides what a verdict may claim

A DHT11 operates from **0 to +50 °C**. It cannot report a negative temperature —
not inaccurately, *at all*. Freezing destroys aluminium-adjuvanted vaccines
irreversibly and a vaccine vial monitor shows nothing, so a DHT11 is blind to
precisely the failure this system exists to catch: a batch frozen at −3 °C for
four hours produces a log that looks like a clean run.

`lib/sensors.py` therefore holds a probe capability registry, every reading
carries its sensor model, and **a probe that cannot read below zero is not
permitted to support a "no freeze excursion" claim.** A clean run on a
freeze-sensitive product measured by a freeze-blind probe comes back as `review`
with reason `freeze_detection_unavailable` — *unverified*, not passed.
Qualification only ever holds a verdict back; it can never upgrade one.

| Part | Range | Accuracy | Verdict |
|---|---|---|---|
| DHT11 | 0…50 °C | ±2 °C | Unusable — blind to freezing, and ±2 °C cannot police 8 °C either |
| DHT22 / AM2302 | **−40…80 °C** | ±0.5 °C | Covers freezing. Meets PQS with no drift margin; verify before certifying |
| **TMP117** | −55…150 °C | **±0.1 °C** | **The right part.** I²C, a few hundred rand |
| SHT4x | −40…125 °C | ±0.2 °C | Good second choice, keeps humidity |
| DS18B20 | −55…125 °C | ±0.5 °C | Covers freezing, just meets PQS |

**A correction worth recording.** Earlier revisions of this project listed the
DHT22 as a 0–50 °C part and marked it freeze-blind. That is the DHT11's range.
The [AM2302/DHT22 datasheet](https://cdn.sparkfun.com/assets/f/7/d/9/c/DHT22.pdf)
specifies **−40 to +80 °C, ±0.5 °C, 0.1 °C resolution**, so the DHT22 *can*
evidence a freeze excursion and the fitted node is not blind. The two parts look
alike and are sold interchangeably, which is how the error survived; it mattered
because it wrongly downgraded every DHT22-fed appliance to `review`.

`GET /v1/sensors/assess?sensor=dht22` gives the judgement before deployment.
Wiring and firmware are in [`hardware/README.md`](hardware/README.md).

---

## Live vehicles — Traccar

A dot on a map is not an answer. `POST /v1/fleet/progress` projects a fix onto
the planned polyline and returns progress along the plan, deviation from it, an
ETA from **observed** speed, and the gap between the cargo temperature the plan
predicted for this point and what the probe reports — available hours before
arrival rather than at the door.

Two ways in, alternatives rather than a primary and a fallback:

```
A phone:   Traccar Client → Server URL <backend>/v1/telematics/incoming
                            Identifier  the asset id
A server:  python -m app.traccar_client --server https://traccar.example.org
```

Details that are easy to get wrong and are handled: OsmAnd speed arrives in
**knots** (treating them as km/h overstates every speed by 85% and makes a late
consignment look on time); an **unmapped device is never attached to a vehicle**,
because a position on the wrong consignment looks like an answer; and a vehicle
more than 2 km off route is **flagged, not snapped onto the plan** — a silently
snapped marker reports smooth progress while the van drives somewhere else.

---

## Credentials

```bash
uv run coldproof-build --check-keys        # one real call per provider
```

Nothing in this repository contains a key, and `.env.example` is empty by
design. A key is reported as `…6789 (32 chars)` — enough to tell two apart, not
enough to use one.

| Credential | Required? | Without it |
|---|---|---|
| OpenWeatherMap | No | Open-Meteo, keyless, works normally |
| MQTT broker | Only for the bridge | The bridge refuses public test brokers anyway |
| Traccar | Only for the *polling* mode | A phone posting direct needs nothing |
| `COLDPROOF_SIGNING_KEY` | **Yes, before anyone relies on a record** | Custody records are sealed with the demo key that ships in the source — anyone can forge a seal, and the credential check says so |

A key placed in `conf/local/credentials.yml` now works for the **API as well as
the pipeline**. It previously worked only for `kedro run`, because the Kedro
hook that injects it never runs in the FastAPI service — so a correctly-placed
key was silently ignored and the system fell back to Open-Meteo without telling
anyone.

---

## Design rules this project actually enforces

**Nothing operational is hard-coded in a node.** Every threshold, seed, path,
bbox, product constant and appliance lives in `conf/base/parameters.yml`. The
predecessor ended up clipping to one province in three separate places because
the bbox was written down three times; here it is written once.

**A degraded run says so.** No road graph means every route is returned as a
flagged straight-line estimate with its reason attached — never as a road route.
`graph_metrics.available` and `system_status.degraded` carry it, the API reports
it, and the dashboard shows it. Set `runtime.strict: true` to turn every
degradation into a hard failure instead.

**A SKIP is never a PASS.** The validation suite reports skipped checks
separately and states, for each check, what it does *not* demonstrate.

**Simulated data can never pass as real.** Every reading carries `probe_origin`,
and the API labels it — `GENUINE HARDWARE PROBE`, `SIMULATED FALLBACK FEED`,
`SIMULATED DEVICE (Wokwi) — not physical hardware`. For a system informing a
discard decision that is a safety property, not housekeeping. It is enforced
downstream too: a twin fed nothing but simulated telemetry reports
`calibration_status: synthetic_only` and `is_field_calibrated: false`
permanently, a mixed stream is split into contiguous same-source runs so one
simulated segment cannot promote a twin, and an unlabelled reading is `unknown`
rather than assumed real.

**One artefact, one path.** `conf/base/catalog.yml` is the only place a path is
written. The FastAPI service reads the same files the pipeline writes, so the two
cannot drift onto different graphs. Two catalog entries pointing at one file was
tried, for the twin registry, and rejected: the harness wrote the stale input
last and silently discarded a run's accumulated calibration.

**A model of an appliance improves, or it is not a twin.** Learned parameters
live in `data/06_models/asset_twins.json`, are read at the start of every run and
written at the end, and are never reset from configuration. `parameters.yml`
carries the **prior**; the appliance carries the truth. Once a twin has field
evidence, editing `k_per_hour` in configuration cannot overwrite it.

**Uncertainty travels with every number.** A margin is reported with the interval
its parameter implies, and the conservative margin uses the fast end of that
interval — being told you have less time than you do costs a cooler box, being
told you have more costs a batch of vaccine.

**The boundary is the real one.** `lib/data/sa_boundary.json` is the OSM national
relation simplified to ~111 m: 4,746 vertices, Lesotho as an interior ring,
Eswatini as a notch, and the Prince Edward Islands included because they are
South Africa. The hand-drawn 60-point outline it replaced silently dropped every
beachfront hospital in the country, and the coastal-tolerance patch written to
compensate readmitted Gaborone. A point on Marion Island is now correctly *in
South Africa* and correctly *not routable*, and `classify_point` says both rather
than conflating them.

**The network is opt-in.** `kedro run` makes no network calls. Downloads live in
`coldproof-build`, so a pipeline run is reproducible and a test suite that
reaches the internet fails loudly (`conftest.py` blocks it).

---

## Verification status

**Tested and passing here:** 152 tests — 63 on the domain library, 39 on the
digital twin, 28 on sensor capability and telematics, and 22 contract tests that execute every pipeline node in
dependency order against the real `parameters.yml` and check each output actually
serialises as its catalog entry declares. That last check is what catches the
tuple-keys-in-JSON class of bug, which otherwise only surfaces at save time after
the expensive stages have run.

Also verified end to end, in a separate process each time: the twin registry
**accumulates** across runs (6 → 12 observations over two runs rather than being
reset), and a probe reading posted to the API is written to the telemetry file,
picked up by the next `calibrate` run, and folded into that appliance's twin —
promoting it from `synthetic_only` to `field_calibrated` with the true `k` inside
the reported interval.

**Not executed here:** `kedro run` itself, FastAPI and Streamlit. PyPI was
unreachable from the environment this was authored in, so those three could not
be installed. Everything is byte-compiled and every cross-module import is
resolved statically, and the contract tests run the node functions directly — but
run `uv run kedro run` and `uv run pytest` locally before relying on it.

The test suite runs with or without Kedro installed: `tests/conftest.py` installs
a minimal faithful stub of the three Kedro APIs this project uses when the real
package is absent, and steps aside when it is present.

---

## Honest status

**TRL 4.** Proof of concept in a defined laboratory configuration. No clinical
investigation, no regulatory review, no deployment in a healthcare facility.

**Simulated, and labelled as such:** every thermal constant is indicative, not
measured from a clinic appliance. The twins in this repository have calibrated
themselves 24 times over — entirely from synthesised telemetry, which is why they
all report `synthetic_only`. Departure-window ambient is a synthetic diurnal
curve, not a forecast feed. Probe scenarios are synthetic.

**Missing, and decisive:** field calibration. The machinery to consume it is
built, tested and closed-loop — but every twin in this repository reports
`calibration_status: synthetic_only` and `is_field_calibrated: false`, because
no reading has ever come from a physical appliance. One real fridge holdover
test — unplug an appliance with a logger inside, POST the curve to
`/v1/assets/fit`, and watch the twin move — is worth more than any other
evidence available before the deadline.

**Security:** the predecessor repository's `files/.env.example` contained what
appears to be a live OpenWeatherMap key. Anything committed to a repository must
be treated as disclosed — **rotate it.** No key ships here, and the MQTT bridge
refuses public test brokers by default.
