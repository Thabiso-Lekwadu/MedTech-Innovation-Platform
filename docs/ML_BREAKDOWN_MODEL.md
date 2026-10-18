# Breakdown prediction model

**What it does.** For each powered cold-chain appliance at the monitored
facility, the model gives:
- the probability of a breakdown within 7, 30 and 90 days
- the median time to breakdown, when it falls within 90 days
- the expected number of working days out of the next 90

It ranks the facility's appliances by 30-day risk, so maintenance, spare parts
and replacements can be planned before a failure costs stock.

**What it does not do.** It does not decide whether stock is usable. That
stays with the deterministic potency model. It does not change the digital
twin's thermal model either: the twin's Kalman calibration, holdover forecasts
and drift report are unchanged. The breakdown forecast sits beside them and
answers the one question the thermal model can't: is the appliance itself
about to fail, and when?

| | |
|---|---|
| Code | `src/coldproof_sa/lib/breakdown/` |
| Kedro pipeline | `breakdown_model` (also part of `__default__`) |
| API | `/v1/ml/*`, `/v1/maintenance/breakdowns` |
| CLI | `uv run coldproof-ml …` |
| Tests | `tests/test_breakdown_model.py`, `tests/test_breakdown_api.py`, `tests/test_pipeline_contract.py` |
| Replaces | The transformer language model (`ai_advisor.py`, Qwen2.5-1.5B), removed in October 2026 |

---

## 1. Model card

### 1.1 Intended use

The model ranks this installation's refrigerators by how likely they are to
break down, with an estimated time to breakdown, so the facility can plan
maintenance and replacement. It is meant for a facility manager or an
administrator planning work. A nurse deciding what to do with stock right now
needs the Guidance tab and the potency verdict instead.

### 1.2 Covered appliances

The model covers these kinds: ice-lined refrigerators, domestic
refrigerators, blood-bank refrigerators, freezers and solar direct-drive
refrigerators.

Passive cooler boxes and cargo boxes are reported as `not_applicable`. They
have no compressor, controls or mechanism to break down: they run out of ice,
and the storage-risk engine already models that.

### 1.3 Algorithm

The model is a **discrete-time survival model with landmarking**
(van Houwelingen, 2007; Tutz and Schmid, 2016). Gradient-boosted trees
(scikit-learn `HistGradientBoostingClassifier`) learn a hazard for each time
bin.

- **Landmarks.** At the end of each day (the *landmark*), a working appliance
  has a feature vector built from its readings up to that moment.
- **Bins.** The time after a landmark is split into bins: 0–7, 7–14, 14–30,
  30–60 and 60–90 days.
- **Training rows.** Each landmark contributes one row per bin it was still at
  risk in. The row is labelled 1 in the bin where the breakdown happened and
  0 in the bins it survived.
- **Hazard.** The classifier learns h_b(x), the probability of a breakdown in
  bin *b* given that the appliance survived to the start of *b*.
- **Survival curve.** S(t) is the product of (1 − h_b) over the bins up to t.
  The probability of a breakdown within t is 1 − S(t).
- **Median time.** The median is read off S, assuming a constant hazard within
  each bin.
- **Expected working days.** The restricted mean survival time (RMST) is the
  integral of S up to 90 days.

Why this formulation:

* **Censoring is handled correctly.** Most appliances haven't broken down by
  the end of the data, and simply dropping them would bias every estimate
  towards early failure. Here an appliance that is still working contributes
  the bins it was observed through.
* **One model answers both questions.** *Which* appliance comes from ranking
  by probability, and *when* comes from the same survival curve.
- **Gradient boosting handles missing values natively.** A probe without
  humidity, or a day too sparse for a trend, needs no imputation. It also
  models interactions without hand-written terms, and retrains in seconds on
  a clinic computer.
* **No class reweighting.** Reweighting would distort the predicted
  probabilities, and correct probabilities matter more here than a slightly
  higher recall at some threshold.

### 1.4 Features

All features are computed per appliance and day by `features.py`, from
readings cleaned and resampled onto a 30-minute grid. The same function
builds both the training set and the features scored in the service, so
training and serving can't drift apart.

| Group | Features |
|---|---|
| Level and spread | `temp_mean_1d`, `temp_mean_7d`, `temp_mean_30d`, `temp_std_7d`, `temp_std_30d` |
| Tails and extremes | `temp_p95_7d`, `temp_p05_7d`, `temp_max_7d`, `temp_min_7d` |
| Holding off its setpoint | `setpoint_dev_7d`, `mean_shift_7_30` |
| Out of range | `frac_above_7d`, `frac_above_30d`, `frac_below_7d`, `frac_below_30d` |
| Excursions | `excursions_7d`, `excursions_30d`, `longest_excursion_h_30d` |
| Compressor cycling | `cycling_7d`, `cycling_ratio`, `daily_range_7d` |
| Trends (°C/day) | `trend_mean_14d`, `trend_std_30d` |
| Data quality | `coverage_7d` |
| Door-seal symptom | `humidity_mean_7d` |
| Appliance and history | `kind_code` (categorical), `days_since_repair`, `prior_breakdowns` |

Three rules keep the features honest:

1. **No look-ahead.** A day's features use only readings up to the end of that
   day. A property test rebuilds the features at 300 random cut-off days with
   all later data removed, and checks that they are identical. That test found
   and fixed one real leak during development: an excursion still running at
   midnight had been counting slots from the next day.
2. **Readings taken while an appliance was broken are excluded.** They describe
   a failure that has already happened, not the appliance's condition.
3. **Windows restart at each repair.** A rebuilt compressor shouldn't inherit
   the warm, sluggish trace of the one it replaced. The appliance's history is
   carried instead by `prior_breakdowns` and `days_since_repair`.

The deterministic twin's parameters (k, drift) are deliberately **not**
features. Otherwise a model trained on the simulated fleet would depend on a
twin calibration that only the live service has, which is a training-serving
skew.

### 1.5 Training data and provenance

**This is the most important limitation to understand.** The model learns
from recorded breakdowns, and a fresh installation has none: every reading in
the shipped store is from the simulated estate, and no breakdown has ever been
logged. So the training data is chosen by a fixed, recorded rule
(`pipeline.assemble_training_data`):

| Real breakdowns recorded at this installation | Training data | Provenance label |
|---|---|---|
| fewer than 5 | Simulated run-to-failure fleet only | `simulated` |
| 5 to 29 | This installation's readings and breakdown log, plus the simulated fleet | `mixed` |
| 30 or more | This installation's data only | `field` |

The thresholds are `min_field_breakdowns` and `field_only_after_breakdowns`
in `parameters.yml`.

The label is written into the model card. Every prediction response carries
`provenance_note`, and `/v1/ml/status` reports `trained_on_simulated_data`. A
simulation-trained model is never presented as field-validated. This is the
same rule the digital twin follows for simulated calibrations.

**The simulated fleet** (`simulate.py`) uses the project's own appliance
physics:
- a compressor duty cycle around the setpoint
- door openings during clinic hours
- grid outages, with an ice reserve and Newtonian warming
- recovery to setpoint when power returns

On top of that, each appliance wears out. Its hidden health falls as a gamma
process, faster under heat and after outages. When health reaches zero it
breaks down; after a repair of 1–6 days it comes back with a newly drawn
failure mode. There are four modes:

| Mode | Signature in the data |
|---|---|
| compressor | Warmer mean, wider and slower cycles, slower recovery |
| door_seal | Faster warming, bigger door-opening steps, higher humidity |
| thermostat | Setpoint drifts, usually towards freezing |
| electrical | **None.** A sudden fault with no precursor, included on purpose |

The fleet also has raw-data faults injected at low rates (offline periods,
stuck probes, spikes, fault codes, replayed readings), so training data goes
through the same cleaning as real data.

At default settings the fleet is 48 appliances over 540 days: 1.23 million
readings and 114 breakdowns (53 compressor, 26 door seal, 16 thermostat,
19 electrical).

### 1.6 Validation

Validation is **temporal**. The latest 25% of the landmark timeline is held
out. The model is trained only on landmarks before the cut-off, with every
follow-up censored at the cut-off so that no outcome after it can leak in, and
it is judged on the landmarks after the cut-off. In other words, it is always
tested on the future it would actually have faced.

Metrics (`evaluation.py`), all censoring-aware:

| Metric | Question it answers |
|---|---|
| Concordance (Harrell's C) at 7/30/90 days | Does it rank the appliance that breaks down first above the others? 0.5 is chance |
| Brier score with inverse probability of censoring weighting (Graf et al., 1999), per horizon, and integrated (IBS) | Are the probabilities right? Lower is better |
| Time-dependent AUC at each horizon | Can it separate appliances that break down by *t* from those still working at *t*? |
| Calibration at 30 days (deciles, observed by Kaplan–Meier) and expected calibration error (ECE) | When it says 20%, does it happen about 20% of the time? |

Every candidate is also scored against a **no-skill baseline**: the
life-table hazard per bin, the same for every appliance.

**Results for the bootstrap model** (default settings, simulated fleet,
validation from 10 February 2026 on: 6,162 landmarks, 48 appliances,
32 breakdowns):

| | Model | Life-table baseline |
|---|---|---|
| C-index, 7 days | 0.934 | 0.5 |
| C-index, 30 days | 0.911 | 0.5 |
| C-index, 90 days | 0.834 | 0.5 |
| AUC, 30 days | 0.936 | 0.5 |
| Brier, 30 days | 0.060 | 0.134 |
| Integrated Brier score | 0.084 | 0.173 |
| ECE, 30 days | 0.035 | |

Concordance at 30 days by failure mode, from the same validation run:

| Failure mode | C-index |
|---|---|
| compressor | 0.98 |
| door_seal | 0.92 |
| thermostat | 0.89 |
| electrical | **0.51** |

**How to read these numbers.** They describe how well the model learns the
*simulation*, not how it will perform in a clinic, where the signals will be
weaker and noisier. The electrical result is the honest anchor: a failure
with no thermal precursor can't be predicted from a temperature probe, and
the model doesn't pretend otherwise. Landmarks from the same appliance
overlap in time, so the effective sample size is closer to the breakdown
count than to the landmark count, and every report states both.

### 1.7 Promotion gate

A newly trained model is a *candidate*. It goes into production only if it
passes every check in `pipeline.gate()`. Each check and its result are written
into the model card, whether it passes or fails.

| Check | Default |
|---|---|
| Enough distinct breakdowns to learn from | ≥ 20 (`min_train_events`) |
| Enough distinct breakdowns to judge it on | ≥ 5 (`min_validation_events`) |
| Ranks better than chance | 30-day C-index ≥ 0.60 |
| Beats the life-table baseline | IBS at least 2% lower |
| Not worse than the production model at ranking | C within 0.01 |
| Not worse than the production model at calibration | IBS within 2% |

The last two checks run head-to-head only on validation landmarks that the
production model was *not* trained on. Otherwise the incumbent would be
judged partly in-sample and would win unfairly. When there are too few such
breakdowns, the card says so (`"comparable": false`) and only the absolute
checks apply.

A candidate that fails the gate is registered as `rejected` and the
production model keeps serving. Once a candidate passes, it is **refitted on
all the data** with the same settings before registration, which is standard
practice once a configuration is validated, so the newest data isn't left
out of production. The card records both the validation result and what the
final fit used (`final_fit.trained_through`).

### 1.8 Limitations

* Until real breakdowns are recorded, the model is trained on simulated data
  (section 1.5).
* It only sees what the probe sees. Electrical faults and other failures with
  no thermal precursor can't be predicted beyond the base rate.
* **Its labels are the breakdown log.** A breakdown that isn't recorded
  teaches the model that a failing appliance was healthy. Logging every
  breakdown, with its repair date, is what makes the model improve.
* It needs at least 7 days of readings in the current spell before it scores
  an appliance (`insufficient_history` before that). It flags predictions
  older than 2 days as `stale`.
* The risk tiers (`high` at 30% or more over 30 days, `elevated` at 10% or
  more) are labels for reading the list. The ranking itself is by
  probability. Both thresholds are settings.

---

## 2. Pipelines and MLOps

### 2.1 The pipeline

```
assemble ─► clean ─► features ─► temporal split ─► train ─► validate ─► gate ─► register
                                                                          │
                     score ◄── production model ◄────── promote ◄─────────┘
                       │
                       └─► drift check (data, predictions, performance) ─► retrain?
```

Each step is a plain function in `lib/breakdown/pipeline.py`. There's one
implementation, called from two places:

* **Kedro:** `uv run kedro run --pipeline breakdown_model`. This runs three
  nodes (`ml_prepare_model_input`, `ml_train_validate_register`,
  `ml_score_and_monitor`) and writes `breakdown_data_quality`,
  `breakdown_training_result`, `breakdown_predictions` and
  `breakdown_drift_report` through the catalog. It is part of `__default__`,
  so a full `kedro run` includes it, and it shows in `kedro viz`.
* **The service:** a background worker in the FastAPI process calls the same
  functions when new data arrives (section 2.3).

### 2.2 Why Kedro, and why not only Kedro

Kedro is the right tool for *defining* the pipeline. It is already this
project's pipeline framework, it makes each run reproducible from versioned
configuration, it checks the data contracts between steps, and `kedro viz`
shows the graph. The contract tests run every node offline in CI.

Kedro is **not an orchestrator**. Nothing in Kedro notices that new sensor
readings have arrived, and a scheduler or event trigger is outside its scope.
Heavyweight orchestrators (Airflow, Dagster, Kubeflow) solve that by adding
servers, databases and containers to run. That is the wrong shape for this
system, which is installed one hospital at a time on an ordinary computer
that may be offline, the same reasoning the project already applies to its
SQLite store (`lib/store.py`).

So the **trigger lives in the process that receives the readings**:
`lib/breakdown/service.py`, started with the API. It needs no extra
infrastructure. An installation that prefers an external scheduler can switch
the worker off (`COLDPROOF_ML_AUTO=0`) and run `uv run coldproof-ml run` every
hour from Windows Task Scheduler or cron. The result is identical.

### 2.3 How new sensor data reaches the model

```
probe ─► MQTT bridge / POST /v1/telemetry/incoming ─► store (reading table)
                                                          │
                ┌──────────── worker, every 60 s ◄────────┘
                ▼
   retrain due? ── yes ─► the pipeline (2.1) ─► promoted? ─► score every appliance
        │                                                      │
        no ─► scoring due (hourly)? ─► score ─► drift check ◄──┘
```

The worker retrains when **any** of these holds:

| Trigger | Default |
|---|---|
| `bootstrap` | No production model yet (the first start) |
| `new_readings` | 5,000 readings since the last training run |
| `new_breakdowns` | 1 new breakdown logged |
| `schedule` | 24 hours since the last training run |
| `drift` | The last drift check asked for a retrain |

It never retrains more often than once an hour (`min_hours_between_trainings`),
except for the bootstrap. Scoring runs hourly, straight after every
promotion, and whenever a breakdown is logged or restored.

The worker records every run in the store (`ml_run`) with its trigger and its
outcome (`promoted`, `rejected`, `skipped` or `failed`). After a restart it
picks up its counters from the last run, so restarting the service doesn't
itself trigger a retrain. An error in the worker is logged and recorded; it
never takes the service down.

### 2.4 Preprocessing: what is fixed before the model sees the data

`preprocess.py`. Each problem is counted per appliance in the data-quality
report. Nothing is dropped silently.

| Raw-data problem | Handling |
|---|---|
| Missing or unparseable time or temperature, missing appliance id | Quarantined, with the reason counted |
| Mixed time formats: ISO with or without an offset, epoch seconds or milliseconds | All accepted; a time without an offset is read as South African time |
| Decimal commas (`"4,5"`) | Read as 4.5 |
| Future-dated readings (device clock running ahead) | Quarantined beyond 10 minutes of skew |
| Real-time clock reset (1970, 2000 …) | Quarantined before 2015 |
| Kelvin values | Converted (no cold-chain probe reads 233–333 °C) |
| Fault codes and broken probes (85.0, −127.0, …) | Quarantined outside −40 to 60 °C |
| Exact replays after a reconnect | Dropped |
| Conflicting readings at the same instant | Replaced by their median |
| Out-of-order delivery | Sorted by measurement time |
| Single-sample spikes | Removed only when both neighbours agree with each other; a real excursion lasts longer |
| Stuck sensor (identical value for 6 hours or more) | Blanked |
| Humidity outside 0–100% | Blanked |
| Irregular sampling (5-minute probes, 30-minute loggers) | Median per 30-minute slot; gaps stay gaps, nothing is interpolated |
| Possible Fahrenheit | **Flagged, not converted.** A broken fridge at 35 °C and a working one reporting 41 °F look alike, and converting would hide exactly the failure this model exists to catch |

A property test feeds 2,000 batches of hostile input (junk timestamps,
infinities, fault codes, wrong types, empty batches) through the cleaner. It
checks that the cleaner never raises, and that its output always stays in
range, on the grid and free of duplicates.

### 2.5 Model registry

`registry.py`. This is a file-based registry using MLflow's concepts
(versions, stages, history), kept in files for the same offline-first reason
as above. For a central instance, MLflow can be swapped in as a backend
without changing the process.

```
data/06_models/breakdown/
    registry.json          versions, stages, SHA-256 of each model, history
    v0003/model.joblib     the fitted model
    v0003/card.json        the model card (sections 1.3–1.8, as data)
    v0003/reference.json   drift reference distributions
```

The stages are `candidate`, `production` (exactly one), `archived` and
`rejected`.

**Integrity.** Each model file's SHA-256 is recorded at registration and
checked before every load. Loading a pickle runs code, so an altered file is
refused rather than loaded.

**Rollback.** `POST /v1/ml/models/{version}/promote` with a reason, or
`coldproof-ml promote v0002 --reason "…"`. The reason is kept in the version's
history.

**Retention.** Artefacts for the 30 most recent versions are kept; older
archived or rejected ones are pruned, and their index entries remain.

Model artefacts are git-ignored. A fresh clone trains its own on first start,
which takes about a minute.

### 2.6 Drift monitoring

`drift.py`. The drift check runs after every scoring and on demand
(`POST /v1/ml/drift/check`), and reports are kept in the store (`ml_drift`).

| Kind | Method | Raises a retrain when |
|---|---|---|
| **Data drift** | For each feature, the last 14 days against the training distribution: Population Stability Index (PSI) on the training quantile bins, the two-sample Kolmogorov–Smirnov test, and the change in missing share | 20% or more of features have PSI ≥ 0.25 and KS p < 0.01 |
| **Prediction drift** | PSI of the predicted 30-day risk against validation | PSI ≥ 0.25 |
| **Performance (concept) drift** | 30-day concordance on outcomes that matured *after* training, against validation concordance | Concordance falls by more than 0.05 |

PSI bands follow common model-monitoring practice: below 0.10 is stable,
0.10–0.25 a moderate shift, 0.25 or more significant. With fewer than 30
current rows the check reports `insufficient_data` instead of a false alarm.

Performance drift needs real outcomes. It reports `not_assessable` until at
least 5 breakdowns have been recorded after the model's training data ended.

---

## 3. API

Every route is behind the service token, like the rest of `/v1`.

Predictions are scoped to the monitored facility in the same way as
appliances, so another hospital's appliance answers 404 and is never listed.
Training uses everything in the installation's own store.

| Method and path | What it does |
|---|---|
| `GET /v1/ml/status` | Production version, provenance, worker state, the next trigger and the cooldown, readings since training, last error |
| `GET /v1/ml/model` | The production model card |
| `GET /v1/ml/models` | Every registered version and its stage |
| `GET /v1/ml/models/{version}` | One version's registry entry and card |
| `POST /v1/ml/models/{version}/promote` | Put a version into production; body `{"reason": "…"}` is required |
| `GET /v1/ml/predictions?tier=high&limit=100` | The facility's appliances ranked by 30-day risk |
| `GET /v1/ml/predictions/{asset_id}` | One appliance: probabilities, survival curve, the feature values used, its breakdown log |
| `POST /v1/ml/predict` | Predict from readings supplied in the request, for an appliance this installation does not monitor |
| `POST /v1/ml/retrain?wait=false` | Run the pipeline now (202 and run in the background, or wait for the result) |
| `GET /v1/ml/runs` | Pipeline run history |
| `GET /v1/ml/drift`, `POST /v1/ml/drift/check` | The latest drift report, or run a check now |
| `POST /v1/maintenance/breakdowns` | Log a breakdown: the model's label, and a retrain trigger |
| `GET /v1/maintenance/breakdowns?asset_id=` | The breakdown log |
| `POST /v1/maintenance/breakdowns/{id}/restore` | Record when the appliance was back in service |

`GET /v1/twins/{asset_id}` also returns a `breakdown_forecast` block next to
the unchanged twin. Predictions return 503 until a model is in production.

A prediction:

```json
{
  "asset_id": "JOZ-FRIDGE-03", "kind": "domestic_refrigerator", "status": "ok",
  "p_7d": 0.04, "p_30d": 0.31, "p_90d": 0.72,
  "median_days": 61.5, "rmst_days": 66.8, "tier": "high",
  "as_of": "2026-10-18T10:00:00+00:00", "days_of_history": 42, "coverage_7d": 0.97,
  "model_version": "v0004"
}
```

`status` is one of:

| Status | Meaning |
|---|---|
| `ok` | A current prediction |
| `stale` | Latest data is older than 2 days |
| `insufficient_history` | Fewer than 7 days of readings in the current spell |
| `no_data` | No usable readings yet |
| `under_repair` | A breakdown is logged and not yet restored |
| `not_applicable` | A cooler box or cargo box |

Logging a breakdown:

```json
POST /v1/maintenance/breakdowns
{"asset_id": "JOZ-FRIDGE-03", "occurred_at": "2026-10-17T08:00:00+02:00",
 "failure_mode": "compressor", "reported_by": "Technician 12",
 "note": "Compressor not starting"}
```

The time must carry a UTC offset and can't be in the future. Allowed failure
modes are `compressor`, `door_seal`, `thermostat`, `electrical`,
`refrigerant_leak`, `fan`, `other` and `unknown`. Logging the same
(appliance, time) twice is a no-op.

### 3.1 In the platform: the Breakdown Risk tab

The web platform shows all of this on the **Breakdown Risk** tab. Managers
and Administrators can see it.

| Part | Who | What it does |
|---|---|---|
| Ranked list | Manager, Administrator | Every appliance ranked by 30-day risk, with its 7, 30 and 90-day probabilities and expected time to breakdown. The tab also shows the high and elevated counts, and the **expected number of breakdowns in the next 30 days** (the sum of the probabilities, for planning spares and call-outs) |
| Appliance detail | Manager, Administrator | The risk curve over 90 days, the readings behind the prediction in plain words, and the appliance's breakdown log |
| Log a breakdown or a repair | Manager, Administrator | Times are entered in South African time. This is the model's label, and logging one triggers a retrain |
| Predict from uploaded readings | Manager, Administrator | Upload a CSV of `measured_at,temp_c[,humidity_pct]` for an appliance this installation doesn't monitor |
| The model | Administrator | Validation against the baseline, the promotion gate, versions with "Put in production" (rollback, with a reason), training runs, drift, and **Retrain now** |

There are three permissions: `view_breakdown`, `record_breakdown` and
`manage_ml_model`. Each action is written to the audit trail.

---

## 4. Running it

```powershell
uv sync --extra app --extra web            # adds scikit-learn, scipy, joblib
uv run uvicorn app.backend:app --port 8000 # the worker trains the first model in about a minute
uv run kedro run --pipeline breakdown_model  # or as a batch job
uv run coldproof-ml status                  # or run, models, promote
uv run pytest tests/test_breakdown_model.py tests/test_breakdown_api.py
```

| Setting | Where | Default |
|---|---|---|
| Model and pipeline settings | `conf/base/parameters.yml` → `breakdown_model.config` (read by Kedro and the service alike) | see `lib/breakdown/config.py` |
| Continuous training on or off | `COLDPROOF_ML_AUTO` | `1` (on) |
| Registry folder | `COLDPROOF_ML_REGISTRY` | `data/06_models/breakdown` |
| One-off overrides (JSON) | `COLDPROOF_ML_CONFIG` | none |

An unknown key in `breakdown_model.config` is an error, not something silently
ignored.

---

## 5. What changed

* **Removed:**
  - the transformer language model (`lib/ai_advisor.py`, Qwen2.5-1.5B-Instruct
    through `transformers` and `torch`)
  - its `/v1/ai/status` and `/v1/ai/advisory` routes
  - the `ai` install extra and the `COLDPROOF_AI_*` settings
  - the torch and CUDA stack, which leaves the lock file
* **Kept unchanged:**
  - the deterministic potency model
  - the digital twin's thermal model
  - the "What to do now" steps. These never came from the model; they now live
    in `lib/briefing.py`, served at `POST /v1/briefing`, on the portal tab
    renamed from "AI Advisory" to **Guidance**.
* **Added:**
  - `lib/breakdown/` (config, preprocess, simulate, features, dataset, model,
    evaluation, drift, registry, pipeline, service)
  - `pipelines/breakdown_model/` and the `coldproof-ml` command
  - the `/v1/ml/*` and `/v1/maintenance/*` routes
  - store schema v7 with the `breakdown`, `ml_run` and `ml_drift` tables
  - `scikit-learn`, `scipy` and `joblib` as dependencies

## References

* Graf, E., Schmoor, C., Sauerbrei, W., Schumacher, M. (1999). Assessment and
  comparison of prognostic classification schemes for survival data.
  *Statistics in Medicine* 18, 2529–2545.
* Harrell, F. E., Califf, R. M., Pryor, D. B., Lee, K. L., Rosati, R. A. (1982).
  Evaluating the yield of medical tests. *JAMA* 247, 2543–2546.
* Saxena, A., Goebel, K., Simon, D., Eklund, N. (2008). Damage propagation
  modeling for aircraft engine run-to-failure simulation (C-MAPSS).
  *International Conference on Prognostics and Health Management.*
* Tutz, G., Schmid, M. (2016). *Modeling Discrete Time-to-Event Data.* Springer.
* van Houwelingen, H. C. (2007). Dynamic prediction by landmarking in event
  history analysis. *Scandinavian Journal of Statistics* 34, 70–85.
* van Noortwijk, J. M. (2009). A survey of the application of gamma processes
  in maintenance. *Reliability Engineering & System Safety* 94, 2–21.
* Yurdakul, B. (2018). *Statistical properties of population stability index.*
  Western Michigan University.
