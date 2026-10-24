# ColdProof SA

**Predictive cold-chain integrity for vaccines and perishable medicines, nationally.**

A Kedro project. Refactor of **EcoTransit NC** (fish/seafood cold chain, MICT SETA
Hackathon) for the 2026 South Africa MedTech Innovation Challenge.
**Category A · TRL 4 · Track 3 primary (Secure Workflow), with Track 1 and Track 2 integrated.** Closes 25 September 2026. The reasoning is in [`docs/TRL_AND_TRACK.md`](docs/TRL_AND_TRACK.md).

---

## Quick start

Everything runs through [uv](https://docs.astral.sh/uv/).

```bash
uv sync --extra app --extra web   # the pipeline, the service and the platform
uv run kedro run              # full run, offline, ~10 seconds on a clean checkout
uv run pytest                 # 961 tests
```

Setting it up for a real hospital, with real sensors, is a separate walk-through:
[`docs/HOSPITAL_DEPLOYMENT_GUIDE.md`](docs/HOSPITAL_DEPLOYMENT_GUIDE.md).

**The platform (24 September 2026).** People now use ColdProof SA through a
signed-in, role-based web platform in `web/` (Django 5.2 LTS). It sits in front
of the unchanged service and adds sign-in, an authenticator-app second factor
for Managers and Administrators, server-side role checks on every route, and a
hash-chained audit trail. Setup, the role matrix, what is not built yet, and
our offline-first decision are in [`docs/PLATFORM.md`](docs/PLATFORM.md).

```bash
uv run python web/init_platform.py        # once: writes the platform keys into .env
uv run python web/manage.py migrate
uv run python web/manage.py create_platform_user <name> --role Administrator
uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000   # terminal 1
uv run python web/serve.py                                     # terminal 2, http://127.0.0.1:8080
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

To run the service and the signed-in web platform (full steps in
`docs/RUN_ORDER.md`):

```bash
uv sync --extra app --extra web
uv run python web/manage.py migrate
uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000   # terminal 1
uv run python web/serve.py                                    # terminal 2, http://127.0.0.1:8080
```

The Streamlit console that used to be the interface was retired from this copy
on 24 September 2026; the platform in `web/` carries every one of its screens.

The service refuses every request without a token. Once `init_platform.py` has
written `COLDPROOF_SERVICE_TOKEN` to `.env`, the `curl` examples further down
need `-H "Authorization: Bearer <token>"`; probes use the narrower
`COLDPROOF_INGEST_TOKEN`, which opens the ingest routes only. With no token set
at all the service answers only if `COLDPROOF_ALLOW_OPEN_SERVICE=1`, which is for
a closed development machine.

To check every credential, one real call per provider, no secret printed:

```bash
uv run coldproof-build --check-keys
```

Field hardware (LoRaWAN probe nodes and room sensors through a ChirpStack
network server; Traccar Client for vehicle positions) is in
[`hardware/README.md`](hardware/README.md), and setting up the LoRaWAN network in
[`docs/LORAWAN_SETUP.md`](docs/LORAWAN_SETUP.md). Nothing in this repository ships
an API key.

**Breakdown prediction.** A machine-learning model predicts which appliance is
likely to break down and when (probability within 7, 30 and 90 days, and the
expected time to breakdown), retrained automatically as sensor data and the
breakdown log grow. It sits beside the deterministic models and decides nothing
about stock. See [`docs/ML_BREAKDOWN_MODEL.md`](docs/ML_BREAKDOWN_MODEL.md) for
the model card, the pipelines and MLOps, and the `/v1/ml/*` API. The earlier
transformer language model has been removed.

---

## Read first

| Document | What it is |
|---|---|
| **[`docs/SYSTEM_REPORT.md`](docs/SYSTEM_REPORT.md)** | The comprehensive system report for the evaluation panel: everything about the system in one document. Also as `docs/ColdProof_SA_Comprehensive_System_Report.docx` and `.pdf`. The slide outline is in `docs/SLIDE_OUTLINE.md`. |
| **[`docs/TECHNICAL_ARCHITECTURE_REPORT_1.md`](docs/TECHNICAL_ARCHITECTURE_REPORT_1.md)** | The architecture, module by module, and Part B: the deployment, compliance and growth specifications. |
| **[`docs/ML_BREAKDOWN_MODEL.md`](docs/ML_BREAKDOWN_MODEL.md)** | The breakdown prediction model: model card, validation, pipelines and MLOps, drift monitoring, and the `/v1/ml/*` API. |
| **[`docs/HOSPITAL_DEPLOYMENT_GUIDE.md`](docs/HOSPITAL_DEPLOYMENT_GUIDE.md)** | Setting the system up at a hospital, start to finish: sensors and how to build and connect them, the server and the LoRaWAN network server, configuration, commissioning, maintenance and monitoring, and the route to verification and certification. |
| **[`docs/LORAWAN_SETUP.md`](docs/LORAWAN_SETUP.md)** | The sensor network: parts, wiring, ChirpStack, the gateway, flashing a node, the LoRaWAN bridge, end-to-end tests, radio regulations and troubleshooting. |
| **[`docs/DIGITAL_TWIN_AND_SIMULATION_VERIFICATION.md`](docs/DIGITAL_TWIN_AND_SIMULATION_VERIFICATION.md)** | Verification of the digital twin against the literature (VVUQ), and of the Interruption Simulator's random numbers: fresh per run, repeatable by seed, distributions tested. |
| **[`DATA_DICTIONARY.md`](DATA_DICTIONARY.md)** | Every number the system uses, where it came from, and whether anyone has checked it against reality. **Read §1 and §6.** |
| [`hardware/README.md`](hardware/README.md) | Probe firmware (LoRaWAN for hospitals, Wi-Fi for development), sensor choice, Traccar setup. |
| `data/09_reporting/validation_report.md` | Generated evidence. Failures and skips included. |

---

## Layout

```
conf/base/           parameters.yml, catalog.yml, logging.yml, credentials.yml
conf/local/          real credentials (git-ignored)
data/01_raw … 09_reporting
src/coldproof_sa/
├── lib/             the domain science, pure Python, no framework
├── pipelines/       thin Kedro wrappers over lib/
├── hooks.py         stage banners, lineage, credential injection
├── pipeline_registry.py
├── settings.py
└── cli.py           `coldproof-build`, the network-touching stages
app/                 FastAPI service, route map, LoRaWAN bridge (production),
                     MQTT bridge (Wi-Fi development nodes), Traccar client,
                     probe feed
deploy/lorawan/      ChirpStack LoRaWAN network server (Docker Compose), codec
web/                 the signed-in platform (Django): accounts, roles, audit
                     trail, and one module per tab under web/portal/views/
hardware/            LoRaWAN node firmware (lorawan_node/), Wi-Fi development
                     firmware and Wokwi diagram (esp32_coldproof/), wiring notes
tests/               28 test modules: domain library, stock batches, digital
                     twin, sensors & telematics, durable store, registration
                     lifecycle, route cost model, custody persistence, weather
                     providers, pipeline contracts, the estate simulator,
                     physics and Monte Carlo references, service auth
web/tests/           8 test modules for the platform: accounts, roles, audit
                     trail, action requests, privacy, hardening
                     (961 tests across the 52 modules in total, including the
                     breakdown model's tests/test_breakdown_*.py and the
                     LoRaWAN payload, bridge and deployment tests)
```

**`lib/` holds no Kedro import.** The science stays runnable in a notebook, a
test, or the FastAPI service without dragging a pipeline runtime along. The
pipelines are wrappers; if a node is doing arithmetic, it is in the wrong place.

**There is one copy of the science.** The pre-Kedro `src/coldchain_med/` tree
was a drifted duplicate of ten modules, reached only by one build script and one
test module, and it is gone: the build script it served was superseded by the
`coldproof-build` CLI, and carrying two copies of a potency model in a system
whose claim is a defensible verdict was the wrong kind of debt to keep.

### Pipelines

| Pipeline | Produces |
|---|---|
| `facilities` | National registry from the HDX export, or the bundled seed set; coverage report |
| `road_network` | SA boundary, national OSM extract, routable graph, facility snap, graph metrics |
| `data_audit` | Quality gates on the registry and the graph, with published thresholds |
| `digital_twin` | Per-appliance self-calibrating models: ingest telemetry, fold in every warming episode, report drift |
| `storage_risk` | Asset register, interruption Monte-Carlo, triage order, using each twin's learned constants |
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
appliance's parameters, its uncertainty, and every calibration it has ever had, accepted and rejected, with reasons, so *"why has this fridge not calibrated in
six weeks"* is answerable.

**Continuous calibration from ordinary operation.** No holdover test, no
technician, no scheduled downtime. `detect_warming_episodes` finds the natural
experiments already in the telemetry, every power cut, every long door-open,
every defrost is a free measurement of that appliance's decay constant, and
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
change, a perishing door seal, lost thermal mass, a failing compressor, and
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

## The estate, and how to get data flowing

The service starts with **no appliances**. An estate that appears by itself is
configuration pretending to be data, and on a judged system it is the first
thing that makes a reviewer wonder what else was pre-filled. Two buttons on the
Cold Chain Monitor fill that gap honestly:

* **Load demonstration estate** registers seven example appliances across five
  real facilities, including three in one room with three different thermal
  models. They hold no stock until a delivery is recorded. The same thing over
  HTTP is `POST /v1/demo/estate`.
* **Start live feed** runs those appliances in **real time**. Each one advances
  its own registered thermal model: its decay constant, its ice reserve, its
  compressor cycle, its own door traffic and its own luck with the grid, seeded
  from its asset id so a demonstration repeats. Buttons cut the power, restore
  it, or open a door on one unit. Every reading goes in through the ordinary
  ingest path tagged `local_sim`, so it is reported as a simulated feed and can
  never count as evidence about a physical appliance.

```bash
curl -X POST localhost:8000/v1/demo/estate
curl -X POST localhost:8000/v1/simulator/start \
     -H 'content-type: application/json' \
     -d '{"interval_s": 5, "outage_mean_hours": 12}'
curl -X POST localhost:8000/v1/simulator/event \
     -H 'content-type: application/json' \
     -d '{"asset_id": "JOZ-FRIDGE-03", "event": "outage"}'
curl -X POST localhost:8000/v1/simulator/stop
```

The feed runs in real time on purpose. Every other part of the system reasons in
wall-clock time (how stale a feed is, when a batch went into a fridge, whether a
reading is dated in the future), so a feed on its own faster clock quietly
disagreed with all of it. A fridge with a perished seal warms fast enough to
watch, and for an outage played out over hours the Interruption Simulator
predicts it without pretending to live it. `app/local_probe_feed.py` is still
there for a scripted single-appliance scenario.

`conf/base/parameters.yml: assets.register` is example data for the offline
pipeline, not the live estate. Set `COLDPROOF_LOAD_REGISTER=1` if you want the
service to adopt it at start-up.

---

## Registering an appliance, and putting stock in it

These are two different acts and the interface now says so. **Register or update
an appliance** describes the unit: where it is, what it may hold (several
products, because a clinic fridge does), what it alarms at, how it behaves when
the power goes. It takes no dose count. **Stock in and out** records deliveries
and removals, batch by batch, each with its lot, expiry and packaging. Putting
the same product and lot in again increases that batch; taking stock out
decreases it or takes the batch out of the fridge, with a reason kept beside the
temperature history that justifies it.

---

## Stock batches: what is in the fridge, and how the fridge ages it

An appliance used to hold one pooled exposure, so fresh vials put in after
damaged ones were taken out inherited the old heat dose, and a restart rebuilt
the pooled history. Stock is now recorded batch by batch
(`src/coldproof_sa/lib/stock.py`):

```bash
# stock in (the first batch also turns any pooled stock into its own batch)
curl -X POST localhost:8000/v1/assets/JOZ-FRIDGE-03/stock \
     -H 'content-type: application/json' \
     -d '{"vials": 10, "packaging": "carton", "lot": "L42"}'
# what is in the fridge, and what a power cut now would cost each batch
curl localhost:8000/v1/assets/JOZ-FRIDGE-03/stock
# stock out, all or part
curl -X POST localhost:8000/v1/assets/JOZ-FRIDGE-03/stock/<batch_id>/remove \
     -H 'content-type: application/json' -d '{"reason": "discarded"}'
# what the packaging options mean, and how fast a product ages at a temperature
curl localhost:8000/v1/stock/options
curl "localhost:8000/v1/stock/ageing?product=opv&temp_c=14"
```

Sealing a consignment takes an optional `batch_id`, so the certificate carries
that batch's own history instead of the whole appliance's.

How the two models connect: the fridge model gives the **air** curve (learned
`k`, ice reserve); vials follow the air with a packaging lag; Arrhenius kinetics
turns vial temperature into ageing speed and budget burn; and every batch is
aged along the fridge's outage curve from its own current state. The verdict is
always the worse of the probe-based and vial-based figures, so the lag can never
make stock look better than the probe says. Each batch's exposure is rebuilt at
start-up from the readings taken while it was in the fridge.

---

## What the routing does, and what it is worth

It does pick a road, and since this revision it picks it on a cost that has
something to do with vaccines.

### The cost function was wrong, and this is what it was

The router minimised a cost inherited almost unchanged from EcoTransit NC, a
**fish and seafood** cold chain:

```
spoilage_cost_edge = travel_time_hr × (0.5 + 0.5 × roughness)
```

`roughness` was a per-road-class constant, 1.0 on a motorway, 2.1 on an
unclassified road, and the project's own data dictionary correctly describes it
as a modelling assumption rather than a fitted value. For fish it is defensible:
a rough road bruises a carcass, and bruising is how that cargo loses value.

**A vaccine does not bruise.** Potency is lost to an Arrhenius reaction whose
rate depends on temperature and whose damage accumulates with time. There is no
mechanism by which road surface degrades a vial's antigen, so every national
route was being biased by a quantity with no causal link to the outcome the
system claims to protect, and the bias was not neutral. It systematically
preferred motorways over the unclassified roads that are frequently the only
mapped access to a rural clinic.

(Vibration is not entirely irrelevant to vaccines: agitation can aggregate an
adjuvanted product. But that is a packing and handling failure, with a different
mechanism, a different remedy and no representation anywhere in this model.
Claiming the roughness term stood in for it would be a rationalisation after the
fact.)

### What replaces it

The same physics that produces the disposition:

```
heat dose on an edge = time on the edge × Arrhenius rate at the cargo
                       temperature that edge's AMBIENT implies

cost(edge) = travel_time_hr
             + detour_hours_per_pct_budget × 100 × (heat dose ÷ this
               product's VVM heat budget)
```

Four properties, each of which was a defect before:

- **It is the product's own budget.** OPV is VVM2, 48 equivalent hours at
  37 °C, against 720 for a VVM30 product. The same hot road is worth detouring
  around for one and not the other, and a single roughness constant could not
  express that and did not try.
- **The exchange rate is a policy, and it is named.** `detour_hours_per_pct_budget`
  says how many extra hours of driving you accept to save one percent of the
  heat budget. Default 1.0. An EPI manager can disagree with that and change it.
  Nobody could disagree with `mech_weight = 0.5`, because it did not mean
  anything.
- **With nothing accruing, it *is* the time-optimal path.** Below the product's
  heat-accrual threshold the Arrhenius term is exactly zero and the cost
  collapses to travel time. If no road is damaging this cargo, take the fastest
  one.
- **It is computed at query time, not baked into the graph.** Ambient is not a
  property of a road: it depends on where the road is, what day it is and what
  hour the van leaves. The national graph takes ~40 minutes to build, so a cost
  welded in at build time could never respond to any of that. A callable weight
  costs a little speed per query and answers the question that was asked.

### And the honest result it produces

For an **actively refrigerated van**, the thermal term is zero on every road at
every realistic South African ambient, the unit holds the cargo in
specification until roughly 55 °C outside, so the cost correctly collapses to
travel time and route choice cannot affect potency. That is a mechanism for the
project's own measurement that spoilage-weighted and time-optimal routes are
almost always the same road, which until now was an unexplained coincidence.

Route choice starts to matter for a **passive cooler box**, and only after its
ice reserve is spent. On a twelve-hour run through a 44 °C inland corridor with
a 20 °C coastal alternative, OPV takes the cooler road at a cost of 96 extra
minutes and BCG does not, same road, same ambient, different heat budget.
`/v1/trip/compare-weightings` returns all three paths (potency, time, and the
legacy roughness cost) so the replacement is measured on real pairs rather than
asserted.

The old cost is still computed and stored on the graph edges, purely so that
comparison works on an existing 668 MB graph without a rebuild. Nothing routes
on it by default, and `weight`, the cost networkx uses when a caller names
none, is travel time now, because an unnamed default must be the neutral choice
rather than a silent opinion about road surface.

The rest of what the routing does:

1. A graph is built from OpenStreetMap freight-relevant classes (motorway →
   unclassified; farm tracks excluded, because a refrigerated van does not use
   one).
2. Each facility snaps to its nearest road node within 25 km. Further than that
   is reported as an OSM coverage gap, not guessed at.
3. Dijkstra runs on the potency cost above, so the chosen road is the one that
   minimises predicted potency loss rather than minutes, and is the fastest
   road whenever no road on the network is damaging this cargo.
4. Cargo temperature is integrated along that leg and returned as a potency
   verdict: arrival temperature, peak, VVM budget consumed, usable / review /
   discard.

**And here is the part worth stating plainly, because the project's own
validation says it:** on long-haul South African pairs the potency-optimal path
and the time-optimal path are usually *the same road*. The old measurement put
the gain at **0.4%** against a 5% target; the new cost function explains why,
which the old one could not, for an actively cooled load the thermal term is
zero on every road, so the two costs are the same cost.
`/v1/trip/compare-weightings` exists so that claim keeps being tested rather
than repeated, and it reports the difference whatever it turns out to be.

So route selection is a working feature, not the differentiator. The two
decisions that do pay:

- **When to leave.** Departure-window ranking moves peak cargo temperature by
  degrees, not fractions of a percent.
- **Which appliance breaches first, and in how many minutes.** The storage leg,
  where vaccines spend more than 99% of their life, through each appliance's own
  digital twin.

The platform's Dispatch and Routing tab draws the chosen road on an OpenStreetMap basemap, coloured by the
cargo temperature predicted at each point, with the vehicle running along it, from the same integration that produced the disposition, so the picture and the
verdict cannot disagree. A leg with no road path is drawn dashed and red with a
banner saying it is an estimate, because a straight line rendered like a route is
how an estimate starts being read as a measurement.

The map carries **no permanent overlays**. It used to pin a numbered itinerary of
every road on the route over one corner and a colour key over another, both for
the whole session. Each was answering a question nobody was asking at that
moment, in the one place on the screen where the answer costs you the map. The
road an operator wants is the one under the cursor, so hovering the line gives
its name, the predicted cargo temperature there, which side of the product window
that falls on, and how far along the route it is. The ordered itinerary, the
thing you hand to a driver, is still there, in a collapsed panel beneath the map.

### Raising a trip from an appliance

Dispatch is not an alarm queue. The red panel is fed by the monitor's act-now and
at-risk tiers and pre-fills the whole screen from one click, facility, product
and dose count carried across, so nobody retypes a failing fridge's contents into
another tab. Beneath it, **the same ranking read all the way down** lets a move be
raised from *any* registered appliance, because most real vaccine movements have
nothing to do with a failing unit: routine distribution from a depot, campaign
supply, emptying an appliance before a service visit, redistributing before
expiry. `GET /v1/dispatch/candidates?max_tier=3` is the whole estate; the default
`max_tier=1` is the urgent subset. Same order, same explanations, two depths.

The origin picker offers **every facility in the registry**, not only depots.
That was a real defect rather than a preference: origins were filtered to ids
beginning `DEP-` or `HOSP-`, so pressing *Plan a move* on a failing clinic fridge
set an origin the picker could not display and silently kept whatever was
selected before, a banner saying the screen had been filled from a fridge in
KwaZulu-Natal, above a route starting at a depot in the Eastern Cape.

---

## Weather: SAWS first, and warnings that cannot be faked

The provider chain is **SAWS → OpenWeatherMap → Open-Meteo → labelled
climatology**, and every reading names the provider that *actually served it*
rather than the one this build would have preferred. Those differ whenever a
configured provider is unreachable or its credentials have expired, and
reporting the intended one as though it had answered is the single thing this
project cannot do.

**Which provider serves a forecast is decided by HORIZON, not preference.**
Within 5 days a configured OpenWeatherMap key is used, and its 3-hourly points
are interpolated to the hourly resolution the departure planner ranks at, with
every filled hour labelled `openweathermap (interpolated)`, because an
interpolated hour is an estimate of a smooth curve and not a forecast for that
hour. Rain is *not* interpolated: 6 mm in a three-hour window does not mean 2 mm
an hour, so each hour carries its enclosing window's figure and nothing is
invented between them. Beyond 5 days the request falls through to Open-Meteo
rather than being truncated, a planner that silently shortens its own window to
a third of what was asked for is worse than one that changes provider and says
so.

SAWS (the South African Weather Service, reached through the AfriGIS gateway on
OAuth2 client credentials) goes first for three reasons:

- **Accuracy where it is hardest.** Global reanalysis is good over open terrain
  and weak exactly where South Africa is difficult, the escarpment, the Karoo's
  diurnal range, coastal fog lines. SAWS runs the observation network those
  models are validated against. For a system whose whole output is a function of
  ambient, a 3 °C error moves a predicted holdover margin by tens of minutes.
- **Warnings are not derivable.** A heat-wave warning is a meteorologist's
  judgement about a synoptic situation, not a threshold crossed by a temperature
  series. Fourteen event types are published, from Extreme Heat to Sand Dust
  Storms, and no forecast feed can be made to yield them.
- **Provenance.** A disposition that contributed to discarding vaccine should be
  traceable to the national authority's data, not to whichever free API
  answered.

Warnings are split by **what they actually change**. Extreme Heat, Heat Wave,
Extreme Cold, High Discomfort and Fire Danger change the thermal problem, appliances warm faster, cooler boxes hold for less time, departure windows move.
Flooding, Heavy Rain, Snow and the rest do not change the thermal problem at
all; they change whether the van arrives, which the planner already models as a
delay. One undifferentiated "severe weather" signal would either over-react to
the second or under-react to the first.

### SAWS weather warnings: scored per slot, per place

The deployment's AfriGIS account covers the **weather-warnings** product
(`/v1/feed`, `/v1/history`), and that is what the system uses SAWS for.
`SAWS_PRODUCTS=warnings` (the default) means no forecast request is ever sent to
AfriGIS; ambient forecasts stay on OpenWeatherMap and Open-Meteo.

What happens to a warning, step by step:

1. **Fetched and kept.** The feed is read every five minutes, incrementally
   with `timeLastRequest` after the first read, and every message is written to
   the `weather_warning` table, because the feed only reaches back to midnight
   UTC yesterday and a warning that shaped a decision must be producible later.
2. **Reduced to what is in force.** The latest message per warning id wins, a
   `Cancel` removes the warning, and anything past `expires` is inactive.
3. **Classified by what it changes.** Impact-based names are matched by
   keyword, so "Disruptive Rain" and "Damaging Winds" count as road warnings,
   "Heat Wave" and "Extreme Heat" as hot, "Extreme Cold" as cold, "High Seas" as
   marine. The impact level is parsed from `alertType` ("Warning Level 5") into
   SAWS's colour bands (yellow 1 to 4, orange 5 to 8, red 9 to 10). An event this
   build cannot classify is shown and flagged, never dropped.
4. **Matched to places, with the basis stated.** A warning names
   municipalities, not coordinates. `weather_warnings.facility_areas` in
   `parameters.yml` names the municipality and town of every seed facility. A
   warning applies at `area` level when it names that area, or a place in the
   facility's own name; at `road` level when its text names a road the route
   uses (the published example names the N3, N1 and N12); and at `province`
   level only when asked, because a warning for one municipality says little
   about a clinic 300 km away in the same province.
5. **Applied to the hours it covers, and nothing else.**
   - In the **departure planner** each slot is scored against the warnings
     active during its own drive and wait. Heat and cold warnings shift the
     ambient for those hours by this system's own stress offsets (+10 °C heat,
     +5 °C high discomfort or fire danger, −8 °C cold). Road warnings add a
     three-hour delay and, at orange or red level or for flooding or snow, mark
     the slot **not advised**, which ranks it after every advised slot.
   - In the **interruption simulator** ("Apply SAWS weather warnings") heat and
     cold warnings naming an appliance's facility shift that facility's ambient
     for the share of the outage they overlap. Storm-type warnings are reported
     as suggesting an unplanned distribution fault; the cause you chose is kept.
   - In **Conditions**, a facility's own warnings choose which named stress
     case to suggest, and warnings elsewhere in the country do not.

**Testing before the key arrives.** `SAWS_WARNINGS_FIXTURE` points at a file of
simulated warnings in the exact AfriGIS response shape;
`data/01_raw/weather/saws_warnings_sample.json` holds eight messages (a heat
wave at Jozini and Manguzi with an update, orange disruptive rain over
Pietermaritzburg naming the N3 and N2, snow at Mount Frere, wind and high seas in
Cape Town, and a cancelled thunderstorm warning in Johannesburg), timed relative
to now so the demonstration stays current. Every record from it is marked
SIMULATED on every screen and in every response, and the file is ignored once
live credentials are set.

**Status.** The OAuth2 flow, token cache and headers match AfriGIS's
published authentication documentation (Basic auth to
`auth.afrigis.services/oauth2/token`, one-hour tokens, `Authorization: Bearer`
plus `x-api-key`). The warnings adapter is written to the published OpenAPI
schema and reports `warnings_adapter_verified: false` until it has read one live
response. `uv run coldproof-build --check-keys` makes a real feed call and says
which of the token, the feed or the payload failed.

---

## The instrument decides what a verdict may claim

A DHT11 operates from **0 to +50 °C**. It cannot report a negative temperature, not inaccurately, *at all*. Freezing destroys aluminium-adjuvanted vaccines
irreversibly and a vaccine vial monitor shows nothing, so a DHT11 is blind to
precisely the failure this system exists to catch: a batch frozen at −3 °C for
four hours produces a log that looks like a clean run.

`lib/sensors.py` therefore holds a probe capability registry, every reading
carries its sensor model, and **a probe that cannot read below zero is not
permitted to support a "no freeze excursion" claim.** A clean run on a
freeze-sensitive product measured by a freeze-blind probe comes back as `review`
with reason `freeze_detection_unavailable`, *unverified*, not passed.
Qualification only ever holds a verdict back; it can never upgrade one.

| Part | Range | Accuracy | Verdict |
|---|---|---|---|
| DHT11 | 0…50 °C | ±2 °C | Unusable, blind to freezing, and ±2 °C cannot police 8 °C either |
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

## Live vehicles, Traccar

> **The web platform no longer shows live vehicles** (removed 24 September 2026
> on request: hospitals use their own trackers). Dispatch and Routing now gives
> the driver road-by-road directions instead. The service routes below remain
> for integrations with a hospital's own tracker.

A dot on a map is not an answer. `POST /v1/fleet/progress` projects a fix onto
the planned polyline and returns progress along the plan, deviation from it, an
ETA from **observed** speed, and the gap between the cargo temperature the plan
predicted for this point and what the probe reports, available hours before
arrival rather than at the door.

Two ways in, alternatives rather than a primary and a fallback:

```
A phone:   Traccar Client → Server URL <backend>/v1/telematics/incoming?token=<ingest token>
                            Identifier  the asset id
A server:  python -m app.traccar_client --server https://traccar.example.org
```

Details that are easy to get wrong and are handled: OsmAnd speed arrives in
**knots** (treating them as km/h overstates every speed by 85% and makes a late
consignment look on time); an **unmapped device is never attached to a vehicle**,
because a position on the wrong consignment looks like an answer; and a vehicle
more than 2 km off route is **flagged, not snapped onto the plan**, a silently
snapped marker reports smooth progress while the van drives somewhere else.

---

## Credentials

```bash
uv run coldproof-build --check-keys        # one real call per provider
```

Nothing in this repository contains a key: `.env.template` is empty by design
(copy it to `.env`), each LoRaWAN node's keys live in a git-ignored
`hardware/lorawan_node/secrets.h` (the Wi-Fi development node's passwords in
`hardware/esp32_coldproof/secrets.h`), and the network server's secrets in a
git-ignored `deploy/lorawan/lorawan.env`. A key is reported as `…6789 (32 chars)`, enough to tell two apart, not
enough to use one.

| Credential | Required? | Without it |
|---|---|---|
| OpenWeatherMap | No | Open-Meteo, keyless, works normally |
| LoRaWAN node keys | Per node, made in ChirpStack | The node cannot join; it still samples and alarms locally |
| `deploy/lorawan/lorawan.env` | Only for the LoRaWAN network server | The ChirpStack stack refuses to start |
| MQTT broker | Only for the Wi-Fi development bridge | The bridge refuses public test brokers anyway |
| Traccar | Only for the *polling* mode | A phone posting direct needs nothing |
| `COLDPROOF_SIGNING_KEY` | **Yes, before anyone relies on a record** | Custody records are sealed with the demo key that ships in the source, anyone can forge a seal, and the credential check says so |

A key placed in `conf/local/credentials.yml` now works for the **API as well as
the pipeline**. It previously worked only for `kedro run`, because the Kedro
hook that injects it never runs in the FastAPI service, so a correctly-placed
key was silently ignored and the system fell back to Open-Meteo without telling
anyone.

---

## Design rules this project actually enforces

**Nothing operational is hard-coded in a node.** Every threshold, seed, path,
bbox, product constant and appliance lives in `conf/base/parameters.yml`. The
predecessor ended up clipping to one province in three separate places because
the bbox was written down three times; here it is written once.

**A degraded run says so.** No road graph means every route is returned as a
flagged straight-line estimate with its reason attached, never as a road route.
`graph_metrics.available` and `system_status.degraded` carry it, the API reports
it, and the platform shows it. Set `runtime.strict: true` to turn every
degradation into a hard failure instead.

**A SKIP is never a PASS.** The validation suite reports skipped checks
separately and states, for each check, what it does *not* demonstrate.

**Simulated data can never pass as real.** Every reading carries `probe_origin`,
and the API labels it, `GENUINE HARDWARE PROBE`, `SIMULATED FALLBACK FEED`,
`SIMULATED DEVICE (Wokwi), not physical hardware`. For a system informing a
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
interval, being told you have less time than you do costs a cooler box, being
told you have more costs a batch of vaccine.

**The boundary is the real one.** `lib/data/sa_boundary.json` is the OSM national
relation simplified to ~111 m: 4,746 vertices, Lesotho as an interior ring,
Eswatini as a notch, and the Prince Edward Islands included because they are
South Africa. The hand-drawn 60-point outline it replaced silently dropped every
beachfront hospital in the country, and the coastal-tolerance patch written to
compensate readmitted Gaborone. A point on Marion Island is now correctly *in
South Africa* and correctly *not routable*, and `classify_point` says both rather
than conflating them.

**An appliance can leave the estate, and leaving destroys nothing.** The
register could create and update and never remove, so the estate only ever grew:
units that had been sold, scrapped, moved out of coverage or typed in wrong kept
a card, kept a place in the priority ranking and kept offering stock to the
dispatch panel, until the screen whose job is to say what to deal with next was
mostly appliances that do not exist. Removal is two verbs, deliberately.
`DELETE /v1/assets/{id}` **decommissions** by default: the appliance leaves the
live estate at once and every reading, position, calibration and forecast it ever
produced stays, so the custody record of a batch that sat in that fridge is still
answerable years later. It is reversible with `POST /v1/assets/{id}/restore`,
which replays the stored readings through `observe` so the accumulated exposure
and heat budget come back too, a restored appliance that forgot what it had
already spent would silently re-certify stock. `?mode=purge` destroys the record,
exists for the mistyped registration rather than for a unit that has been in
service, requires `confirm=<asset_id>`, cannot be undone, and reports the row
counts it destroyed. A purge still leaves an `appliance_purged` event behind,
because a destroyed record and one that never existed must not look identical.

**The store is the register, not a copy of it.** Startup used to seed `STATE`
from `conf/base/parameters.yml` alone and never read the appliance table back,
which quietly broke both ends of the lifecycle: an appliance registered through
the dashboard (since retired) was written to the database and vanished on the next restart, and a
deleted one would have come back. Configuration is now the base layer, the store
is overlaid on top of it, and anything the store marks decommissioned is not
loaded at all.

**The custody record is a record, or it is nothing.** Chains and certificates
live in the durable store and are rehydrated on start. Before this they were two
dictionaries in the API process, so a deploy, or a crash between sealing a
consignment and showing the certificate to an auditor, destroyed every custody
record the service had produced, silently. "Tamper-evident" is not a meaningful
property of a record that does not survive the afternoon. Verification
recomputes every digest from **the rows on disk**, not from the copy the process
is holding, so a record altered in the database reports itself broken rather
than being trusted because it came out of our own table. A chain that fails
verification is loaded and shown as broken, never discarded: a record that fails
verification is itself evidence. And every certificate carries its key status, until `COLDPROOF_SIGNING_KEY` is set, the seal uses a demo key published in this
source, anyone can forge it, and the interface says so on the certificate rather
than in a footnote.

**A weather provider fails closed.** Ambient is the input every downstream
number depends on, so a provider that returns a plausible figure when it could
not actually answer does more damage than one that is switched off, the
invention propagates into a holdover margin, a route and a disposition carrying
none of the doubt that produced it. Each provider in the chain (SAWS →
OpenWeatherMap → Open-Meteo → labelled climatology) returns a reading or returns
nothing; none of them partially fills one or substitutes a default for a field
it could not find. Warnings are stronger still: a warning cannot be estimated
into existence, so with no SAWS credentials the endpoint returns an empty list
and says the feature is unavailable rather than simulating one that would then
be acted on.

**The network is opt-in.** `kedro run` makes no network calls. Downloads live in
`coldproof-build`, so a pipeline run is reproducible and a test suite that
reaches the internet fails loudly (`conftest.py` blocks it).

---

## Verification status

**Tested and passing, 24 October 2026:** 961 tests across 52 modules, including
the LoRaWAN path (the payload format checked across the Python, firmware C and
console JavaScript implementations; the bridge's timing, de-duplication and
outage handling; a whole power cut sent as LoRaWAN uplinks teaching the twin;
the network server's configuration), and
the breakdown model (cleaning, features, survival model, metrics, drift,
registry, promotion gate, continuous training and its API). They
cover the domain library, SAWS weather warnings, the pipeline contracts, the
digital twin, the readable certificate, sensor capability and telematics,
planning, the first and second audit regressions (the VVM kinetics, the freeze
run, the vial curve, the restart paths), stock batches, the weather providers,
the durable store, the FastAPI service and its service token, road names, road
distance and route speed, forecast scoring, vehicle tracking, the route cost
model, the estate simulator and the live feed, the registration lifecycle and
custody persistence. They include 32 physics and maths reference tests
(`tests/test_physics_reference.py`), 30 Monte Carlo tests checked against
closed-form statistics (`tests/test_simulation_reference.py`) and 5 real-data
validation-loop tests. The platform's own tests in `web/tests/` cover sign-in,
the second factor, lockout, sessions, the role matrix on every route, the audit
trail chain, action request approvals, the privacy features, and a hardening
suite (`web/tests/test_web_hardening.py`). The pipeline contract tests execute every node in dependency
order against the real `parameters.yml` and check each output actually
serialises as its catalog entry declares, which catches the tuple-keys-in-JSON
class of bug before the expensive stages run.

Also run for real on that date: `kedro run --pipeline analysis` (15 of 15
nodes, 26 seconds), every one of the service's endpoints through a smoke script
(no 5xx responses, nothing slower than 3 seconds), and the dashboard harness,
since retired with the dashboard (eight scenarios including simulated SAWS
warnings, and 32 structural checks on the rendered page). The validation suite
reads 19 PASS, 0 FAIL and 1 SKIP of 20; the skip is forecast accuracy against a
real probe, because there is no real probe data yet.

Verified end to end in earlier passes, in a separate process each time: the twin
registry **accumulates** across runs (6 → 12 observations over two runs, never
reset), and a probe reading posted to the API is written to the telemetry file,
picked up by the next `calibrate` run and folded into that appliance's twin,
promoting it from `synthetic_only` to `field_calibrated` with the true `k`
inside the reported interval.

**Not executed on Windows:** the platform was driven in a headless browser on
Linux. Click through it once before a demonstration. A full `uv run kedro run` also includes the road-network stage,
which rebuilds the national graph from the extract (about forty minutes).

The test suite runs with or without Kedro installed: `tests/conftest.py` installs
a minimal faithful stub of the three Kedro APIs this project uses when the real
package is absent, and steps aside when it is present. The FastAPI tests skip
themselves when FastAPI is not installed.

---

## Honest status

**TRL 4.** Proof of concept in a defined laboratory configuration. No clinical
investigation, no regulatory review, no deployment in a healthcare facility.

**Simulated, and labelled as such:** every thermal constant is indicative, not
measured from a clinic appliance. The twins in this repository have calibrated
themselves 24 times over, entirely from synthesised telemetry, which is why they
all report `synthetic_only`. Departure-window ambient is a synthetic diurnal
curve, not a forecast feed. Probe scenarios are synthetic.

**Missing, and decisive:** field calibration. The machinery to consume it is
built, tested and closed-loop, but every twin in this repository reports
`calibration_status: synthetic_only` and `is_field_calibrated: false`, because
no reading has ever come from a physical appliance. One real fridge holdover
test, unplug an appliance with a logger inside, POST the curve to
`/v1/assets/fit`, and watch the twin move, is worth more than any other
evidence available before the deadline.

**Security:** the predecessor repository's `files/.env.example` contained what
appears to be a live OpenWeatherMap key. Anything committed to a repository must
be treated as disclosed, **rotate it.** No key ships here, and the MQTT bridge
refuses public test brokers by default.
