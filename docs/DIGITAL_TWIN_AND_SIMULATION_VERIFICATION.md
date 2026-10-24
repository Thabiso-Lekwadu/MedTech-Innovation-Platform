# Verification: the digital twin, and the Interruption Simulator's random numbers

24 October 2026. This report answers two questions:

1. Does the digital twin work, and does it do what the literature says a
   digital twin should do?
2. Are the Interruption Simulator's random numbers generated well? Do they
   follow the statistical properties of real data, are they verified, and is
   each run new?

Each section gives what was checked, how, the result, and what was fixed.
Every number here is reproduced by the tests named next to it:
`tests/test_digital_twin_verification.py` and
`tests/test_simulation_randomness.py`.

---

## Part 1. The digital twin

### 1.1 What the literature asks of a digital twin

There is no single standard definition. Three sources are widely used, and
they agree on the essentials:

* **Grieves and Vickers (2017).** A twin has three parts: a physical entity,
  a virtual model of it, and the data connections between them.
* **Kritzinger et al. (2018).** This review classifies the data flow:
  - a *digital model* has manual data flow both ways;
  - a *digital shadow* has automatic flow from the physical asset to the model;
  - a *digital twin* has automatic flow both ways.
* **US National Academies, *Foundational Research Gaps and Future Directions
  for Digital Twins* (2023).** A digital twin is a virtual representation of a
  specific physical asset that is dynamically updated with data from it, has
  predictive capability, and informs decisions that realise value.
  - The update and decision flow is **bidirectional**, and the return path may
    run through a human decision-maker.
  - Verification, validation and uncertainty quantification (**VVUQ**) are
    integral to the twin, not optional extras.

### 1.2 How ColdProof's twin measures up

| Requirement | What the twin does | Evidence | Verdict |
|---|---|---|---|
| One physical asset, persistently | One twin per appliance, saved to `data/06_models/asset_twins.json`. It survives restarts with its parameters, uncertainty, full calibration history and validation record | `test_the_twin_and_its_validation_survive_a_restart` | ✓ |
| Updated automatically from that asset's data | Every reading from the probe passes through ingest. Warming episodes (power cuts, long door openings) are detected in the stream and folded in with no one pressing anything | `test_a_real_outage_in_the_stream_calibrates_and_validates_the_twin` | ✓ |
| Estimates its parameters with honest uncertainty (UQ) | The decay constant *k* is estimated by a scalar Kalman filter in log space; since 24 October so is the latent reserve, from power cuts (§1.5). Uncertainty grows while the appliance goes unmeasured and shrinks with evidence. Curves that can't be measurements are rejected | §1.3 below | ✓ |
| Predicts | Warming forecasts with 95% bands, and minutes of margin before the limit, computed from the conservative bound | `predict_with_uncertainty`, `minutes_to_threshold` | ✓ |
| Validated against reality (V) | **Fixed in this review** (§1.4). Every real warming episode is predicted *before* the twin learns from it, then scored | `test_each_episode_is_predicted_before_the_twin_learns_from_it` | ✓ (after fix) |
| Detects change in the asset | Drift test on *k* (a perishing seal or a failing compressor shows as faster warming), plus a structural check that the model still fits | §1.3, §1.4 | ✓ |
| Informs decisions | The twin's learned *k* drives the Interruption Simulator, the triage ranking and the minutes of margin. Simulated-only calibration may tighten a margin but never loosen it | `_profile_for` in `app/backend.py`; end-to-end test | ✓ |
| Feedback to the physical asset | Through people, not actuators. The twin's margins drive the *What to do now* steps, action requests and stock decisions. It does not switch a fridge on or off | — | **Partial**, see below |

**Is it a "digital twin" or a "digital shadow"?** Under the strict
Kritzinger definition, which needs automatic data flow *back* to the physical
asset, ColdProof's twin is a **digital shadow**. Nothing in a clinic fridge
can be commanded remotely, and that is the right design for a medical cold
chain. Under the National Academies' definition, which allows the return path
to run through a human decision, it **is a digital twin**: it informs the
decisions that act on the asset. Say "digital twin (National Academies
sense)" when precision matters.

### 1.3 Verification: does it estimate correctly?

200 simulated appliances, each with a known true *k* (0.3–1.8 per hour), were
given a datasheet prior wrong by up to a factor of two. Each was fed weekly
warming episodes with realistic episode-to-episode variation and probe noise.

| Check | Result | Required |
|---|---|---|
| 95% band contains the true *k*, after 1 episode | 95% | ≈ 95% |
| … after 2 / 5 / 10 episodes | 97% / 99% / 99% | ≥ 95% (slightly conservative because uncertainty grows between weekly episodes) |
| Error in the estimated *k*, after 1 / 10 episodes | 6% / 4% | shrinking |
| False drift alarms on unchanged appliances | 1.7% | ≤ 5% |
| Drift detected when *k* rises 30% / 50% / 100% | 100% / 100% / 100% | high |

**Verdict:** the estimator works, and its uncertainty is honest. It is never
overconfident, and only slightly conservative.

### 1.4 Validation: problems found and fixed

**Problem 1: forecasts were scored against the wrong question.** Every few
readings, the twin wrote down "if cooling stopped now, the load would be X °C
in 30 minutes and in 2 hours". That forecast was then scored against what
actually happened, which was nearly always that the power stayed on. In your
store, the result was an average error of 4.3 °C and only 0.7% of outcomes
inside the band. That made the twin look badly wrong, but the comparison
itself was invalid: it measured how often the power stayed on.

*Fixed.* The twin is now validated **prequentially** (Dawid, 1984) on real
warming episodes, the regime it actually models:
1. When an episode is detected, the twin predicts the whole curve from its
   first reading, using only what it knew *before* the episode (`holdout_check`).
2. The prediction is scored at every reading, and at 30 minutes, 1 hour and
   2 hours (`kind = 'episode_holdout'` in the forecast table).
3. Only then is the episode learned from.

The "if cooling stopped now" predictions are kept, labelled `what_if`, and
reported apart. They never count as accuracy evidence. The Validation tab,
the validation suite and `/v1/validation/forecasts` now report the
out-of-sample figures.

*Result on simulated appliances,* from the second episode on: average error
0.50 °C, bias −0.02 °C, and 92.5% of readings inside the band. The band is
widened by 0.3 °C for the probe's own error. The first episode, predicted from
the datasheet prior, is worse (average error 1.9 °C), as it should be.

**Problem 2: the twin's "residuals" measured nothing.** Each reading of a
working fridge was compared with the no-cooling prediction over the few
seconds since the previous reading. That reduces to "is this reading close to
the last one", so it could never detect a real bias.

*Fixed.* There is now one residual per warming episode: the twin's
out-of-sample prediction against the measured curve.

**Problem 3: the bias alarm was triggered by the datasheet guess.** Once
residuals were per episode, the first episode (predicted from the
uncalibrated prior) dominated the average. The alarm then fired on **27 of 60
correct twins**.

*Fixed.* Only predictions made after the twin has learned something count
towards the bias alarm. False alarms are now 1 in 60 (1.7%).

**Problem 4: a model that didn't fit was silent.** Given the wrong room
temperature, a twin correctly refused to learn from curves it couldn't fit.
But the refusals sat quietly in its calibration history.

*Fixed.* A new `model_fit` report flags `poor_fit` when most recent episodes
fail the fit check, and `biased` when out-of-sample errors stay one-sided. It
names the likely causes: probe placement, the ambient temperature used, or
the wrong appliance type. It is shown on the Digital Twins tab.

The Digital Twins tab now shows, for each twin, *Checked against reality*: the
number of real episodes it predicted before learning from them, its average
error, its bias, and the share of readings inside its band. Simulated
episodes are shown separately and marked as not evidence.

### 1.5 Room temperature and the latent reserve (added 24 October 2026)

**Finding.** The twin had no measurement of the air around an appliance. It
used the **outdoor** temperature from the weather service at the clinic's
coordinates, which can be 5–10 °C from the room. It also had no way to know
when cooling stopped, so the latent reserve of an ice-lined fridge (hours of
flat temperature while the lining melts) was configured, never measured: from
temperature alone a melting lining looks exactly like a fridge that is running.

**Fixed.**

* **Room sensors** (`POST /v1/rooms`, `POST /v1/telemetry/room`, fed by the
  LoRaWAN bridge from fPort 2 uplinks, or by MQTT
  `coldproof/room/<room_id>/telemetry` for Wi-Fi development nodes) and an optional **probe outside the
  cabinet** on the fridge's own node (`ambient_temperature`). The air
  temperature is taken from a fresh room-sensor reading, else the outside
  probe, else the outdoor weather. The source is shown on every screen and in
  every API response (`ambient_source`). Each warming episode is fitted
  against the air temperature measured **during** it, not whatever the room
  is when the fit runs (`lib/surroundings.py`).
* **A mains-power signal** (`mains_power`, from a room sensor or the probe
  node's mains-sense input) times every power cut.
* **The latent reserve is learned** (`digital_twin.ReserveEstimate`), filtered
  like k, in log(R + 0.5 h) so that a fridge with no reserve can be
  represented:
  - a cut followed by warming **measures** it, as the time from power-off to
    the onset of warming, converted to the reference ambient;
  - a cut that ends before warming begins is a **lower bound**, folded in
    with the exact censored-normal (Tobit) update, which was checked against
    Monte Carlo to three decimals;
  - the out-of-sample episode check now predicts from the moment the power
    went off, so a reserve guessed too long shows up as error.
* **Conservative throughout.** The conservative margin uses the short end of
  the reserve's 95% range, as it uses the fast end of k's. A reserve learned
  only from simulated cuts may shorten a margin, never lengthen one.

**Verification** (300 simulated fridges with known rated reserves of 1–30 h,
configured figures wrong by up to a factor of two, 8 power cuts each of
realistic long-tailed length, rooms at 18–34 °C;
`tests/test_room_sensor_and_reserve.py`):

| Check | Result |
|---|---|
| 95% range contains the true reserve, after 1 to 8 cuts | 97.7–99.7% |
| Short end of the range at or below the truth, the property the conservative margin relies on | 98.3–99.7% |
| Average error (log scale), after 1 → 8 cuts | 0.205 → 0.128 |
| Using lower bounds vs ignoring them (average error after 8 cuts) | 0.139 vs 0.152 |
| End to end: a 10 h cut in a 22 °C room, with outdoor weather at 35 °C | k recovered within 15% (fitted against the room, not the weather); plateau measured within 0.2 h; reserve recovered within 10% |

**What the lower bounds cannot do, stated so it is not mistaken for more.** A
lower bound can only push the estimate up. It corrects a configured reserve
that is too short, but not one that is too long: only a cut that outlasts the
reserve can pull it down. For long reserves that cuts rarely exhaust
(10–30 h at 43 °C), the point estimate therefore reads about 9% high on
average. Learning from exhausted cuts alone is no better: it reads low (−2 to
−4%), because only the shorter-holding occasions produce a measurement, and it
learns nothing at all about a unit that never runs out. That is why the
**conservative margin uses the short end of the range**, which covered the
truth in at least 98% of cases, and not the point estimate.

### 1.6 What the twin does not yet do

* **It has never seen a real outage.** Every reading in your store is
  simulated, so the *Checked against reality* line says "not yet" for every
  appliance. Field validation happens the first time a real probe records a
  fridge warming.
* **The room sensor and mains signal are new hardware.** Until one is fitted
  the twin falls back to the outdoor weather (labelled) and the configured
  reserve (with a wide range, the short end of which sets conservative margins).
* **Episode-to-episode variability of the reserve** (17%) is an assumption, to
  be replaced by the spread of repeated measurements on real units.
* **It models a fridge without cooling.** The powered duty cycle is described
  but not estimated. That's sufficient for its purpose, which is margins
  during interruptions.

---

## Part 2. The Interruption Simulator's random numbers

### 2.1 Was every run new? No: fixed in this review

**Finding.** The simulation defaulted to `seed=42`, and neither the Simulator
page nor the API overrode it. **Every run used exactly the same random
numbers.** Changing the inputs changed the answer, but running it again never
did.

**Fixed.**
* **New numbers every run.** Each run draws a fresh 63-bit seed from the
  operating system's secure random source (`secrets`). Two runs never share
  their random numbers: 2,000 consecutive seeds were all distinct.
* **Every run can be repeated.** The seed is shown under the results and
  written to the audit trail. Entering it under *Repeat an earlier run
  exactly* reproduces the run to the last digit, so any result can be checked
  or shown to someone else.
* **One seed per run, shared by its appliances** ("common random numbers").
  The same sampled outage, ambient and door openings hit every fridge in a
  run, so differences between fridges are the fridges', not luck.
* **The Monte Carlo error is reported.** Each breach probability now comes
  with its standard error, and the page shows the 95% margin, so a difference
  between two runs can be judged against it. Over 60 runs, the spread actually
  observed matched the reported error.
* **Kept fixed on purpose:**
  - the Kedro pipeline (`reproducibility.random_seed: 42`)
  - the validation suite
  - the twin's synthetic test telemetry

  These produce evidence, and evidence must be reproducible. The demonstration
  feed is also seeded per appliance on purpose: a demonstration has to behave
  the same every time.

### 2.2 The generator

The generator is NumPy's **PCG64** (O'Neill, 2014), NumPy's default. It
passes the TestU01 BigCrush and PractRand statistical batteries. The tests
don't re-test the generator itself; they test what the simulator does with it.

### 2.3 Do the sampled inputs follow real-world behaviour?

| Input | Distribution | Real-world basis | Verified |
|---|---|---|---|
| Load-shedding outage length | Normal around the block length, SD 0.2 h | Eskom blocks are 2 hours (4 hours in Eskom-supplied Johannesburg), with up to 30 minutes added for network switching. An SD of 12 minutes puts 95% of outages within ±24 minutes | KS test, p > 0.001; a wrong SD is rejected |
| Planned maintenance, distribution fault, equipment failure | Lognormal with the stated duration as the median; log-SD 0.30 / 0.65 / 0.95 | Repair and restoration times are long-right-tailed. In US utility outage data, lognormal fits restoration better than exponential (Dobson et al.) | Log-durations normal (KS); median and mean match `median·exp(σ²/2)`; a normal fit is rejected |
| Ambient temperature over the interruption | Normal (mean, SD 2.5 °C) | Day-ahead temperature forecast errors are typically 1.6–2.0 °C RMSE (Federico, 2011), so 2.5 °C is slightly conservative for a site-level reading | KS test |
| Load temperature when power goes | Uniform across the thermostat's cut-in to cut-out range | A thermostat cycles the load at a roughly constant rate (a triangle wave). A random moment on a triangle wave is uniformly distributed | KS test |
| Door openings | Count ~ Poisson; times uniform over the outage | Independent openings at a steady rate: a homogeneous Poisson process | χ² goodness of fit; variance = mean; times uniform (KS) |
| Independence | — | — | No serial correlation, runs test passed, all cross-correlations below 4 standard errors (20,000 draws) |

**Honest caveat on the dispersions.** The *shapes* are supported by the
evidence above. The lognormal *spreads* (0.30, 0.65, 0.95) are judgement,
documented as such in `storage_risk.py`. The only published fits found
(Dobson et al.) report log-SDs of about 1.3–1.9. Those come from large
weather-driven transmission events, which last longer and vary more than a
single distribution fault, so they don't transfer directly. **The right fix is
to fit these spreads to a district's own outage log** (start and restore times
from the municipality or Eskom) once one is available. The code is built for
that: one profile per cause, in one place.

---

## Part 3. What changed

| Area | Change |
|---|---|
| `lib/digital_twin.py` | `holdout_check` (out-of-sample prediction of each episode before learning from it); `validation_summary`; `structure_report` (model fit); residuals now scored per episode, and only once calibrated |
| `lib/store.py` | `forecast.kind` (`episode_holdout` or `what_if`); `record_holdout`; metrics filter by kind |
| `app/backend.py` | Removed the per-reading residual scoring. Episode checks are recorded on auto-calibration. `/v1/validation/forecasts` reports out-of-sample figures, with what-if predictions apart. The Simulator takes a fresh seed per run and returns it, with `seed_source` and the generator name |
| `lib/storage_risk.py` | `seed=None` gives a fresh seed; `fresh_seed()`; `sample_trial_inputs()` (all random inputs drawn together and testable); Monte Carlo standard error on each result |
| `lib/validation.py` | The accuracy check uses out-of-sample episode checks only |
| Platform | Digital Twins tab: *Checked against reality* and model-fit warnings. Interruption Simulator: shows the seed and the Monte Carlo margin, and adds *Repeat an earlier run exactly* |
| Room temperature and latent reserve | `lib/surroundings.py` (which air temperature, power-cut timing); store schema v8 (`room_sensor`, `room_reading`, `reading.ambient_c`, `reading.mains_power`, `appliance.room_id`); `ReserveEstimate` and `AssetTwin.learn_reserve`; room endpoints; MQTT room topic; firmware 1.2 (outside probe, mains sense, room mode); Digital Twins tab shows the reserve and whether it is measured; the fridge card says where its room temperature came from |
| Tests | `test_digital_twin_verification.py` (8 tests, including one end to end through the API), `test_simulation_randomness.py` (11 tests) and `test_room_sensor_and_reserve.py` (15 tests, including four end to end through the API) |

## References

* Dawid, A. P. (1984). Present position and potential developments: some
  personal views. Statistical theory: the prequential approach. *Journal of the
  Royal Statistical Society A* 147, 278–292.
* Dobson, I., et al. (2022). How long is a resilience event in a transmission
  system?: Metrics and models driven by utility data. arXiv:2208.06985.
* Eskom. Finding and interpreting load-shedding schedules.
  loadshedding.eskom.co.za.
* Federico, S. (2011). Verification of surface minimum, mean, and maximum
  temperature forecasts in Calabria for summer 2008. *Natural Hazards and
  Earth System Sciences* 11, 487–500.
* Grieves, M., Vickers, J. (2017). Digital twin: mitigating unpredictable,
  undesirable emergent behavior in complex systems. In *Transdisciplinary
  Perspectives on Complex Systems*, Springer, 85–113.
* Kritzinger, W., Karner, M., Traar, G., Henjes, J., Sihn, W. (2018). Digital
  twin in manufacturing: a categorical literature review and classification.
  *IFAC-PapersOnLine* 51(11), 1016–1022.
* National Academies of Sciences, Engineering, and Medicine (2023).
  *Foundational Research Gaps and Future Directions for Digital Twins.* The
  National Academies Press.
* O'Neill, M. E. (2014). PCG: a family of simple fast space-efficient
  statistically good algorithms for random number generation. Harvey Mudd
  College, HMC-CS-2014-0905.
