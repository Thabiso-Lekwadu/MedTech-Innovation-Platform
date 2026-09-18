# Run order

Every command in order, with what each one should show. Run from the project
root in PowerShell.

---

## 0. Check the credentials first

```powershell
uv sync
uv run coldproof-build --check-keys
```

This makes a **real call to each provider**. It is not a check that a string is
present. A key that is configured and rejected is the failure worth catching,
and "configured: true" would hide it.

Expect OpenWeatherMap `[OK]`, Open-Meteo `[OK]`, SAWS "not configured", and a
`[WARN]` on the custody signing key, which step 6 fixes.

If OpenWeatherMap reports `FAIL`, it is almost always one of three things: the
key is less than two hours old and not yet activated, it is in
`conf/base/credentials.yml` instead of `conf/local/credentials.yml`, or the
quota is spent. The check says which.

---

## 1. Start the two processes

Two terminals, both in the project root.

```powershell
# terminal 1, the service
uv run uvicorn app.backend:app --host 0.0.0.0 --port 8000
```

```powershell
# terminal 2, the operator interface
uv run streamlit run app/dashboard.py
```

**Both commands start with `uv run`, and that matters.** Dropping it runs
whatever `streamlit` is first on your PATH, which on a machine with Anaconda
installed is the base environment and not this project's. You get whatever
versions happen to be in base, none of them the ones we pin. The symptom that
gives it away is a wall of NumPy text at startup:

```
A module that was compiled using NumPy 1.x cannot be run in NumPy 2.0.2
```

That is a package in the base environment built against NumPy 1 and running
under NumPy 2, and it has nothing to do with this project. `uv run` sidesteps
it. If you want base working anyway, `conda update bottleneck` or
`conda install "numpy<2"` in that environment will settle it.

In terminal 1's startup log, look for:

```
Loaded N appliances from data/05_model_input/asset_register.json
Durable store data/coldproof.sqlite3: ... schema v3
Rehydrated N custody chain(s)          <- once you have sealed one
```

---

## 2. Keep the estate reporting

Third terminal:

```powershell
python -m app.local_probe_feed --all
```

Leave it running. It feeds every registered appliance from one process at real
time with wall-clock timestamps, and it survives the service restarting
underneath it.

This is a different mode from the demo runs, and the difference matters. The
compressed scenarios pack six simulated hours into four minutes, which is what
makes an outage watchable, and is exactly why you cannot leave one running.
Their simulated clock is anchored so the newest reading lands at about now, so
keeping one going pushes timestamps hours into the future. We order warming
episodes by measurement time, so simulated data dated ahead of real time sorts
as newer than the first genuine hardware reading, burying the one measurement
that turns verification into validation.

Compression and an unbounded run cannot both be true. `--all` picks unbounded.

For a compressed demonstration of a single failure:

```powershell
python -m app.local_probe_feed --asset JOZ-FRIDGE-03 --scenario outage --cycles 1
```

---

## 3. Cold Chain Monitor

1. Open **Cold Chain Monitor**. Cards update every five seconds from the feed.
2. There are **two** forms at the bottom. We removed the holdover test form,
   because it was a manual path to a calculation we already perform from every
   power cut in an appliance's own telemetry.
3. **Register or update an appliance**, and register `TEST-FRIDGE-01` at any
   facility. The confirmation includes a twin status line.
4. **Digital Twins** tab: `TEST-FRIDGE-01` is listed, marked uncalibrated.
5. Back on the monitor, **Decommission or delete an appliance**:
   - Pick `TEST-FRIDGE-01`, leave the mode on Decommission, give a reason.
   - It leaves the monitor, the ranking and Dispatch. An **Out of service** list
     appears below with its reading count.
   - Press **Restore**. It returns, and if it had learned anything it comes back
     with that calibration and not with the configured starting values.
6. Decommission it again, switch to **Purge**, type the asset id to confirm. It
   reports the exact row counts it destroyed.

---

## 4. Dispatch and Routing

1. Open **Dispatch and Routing**. The red panel lists appliances in trouble.
2. Press **Plan a move** on one at a clinic. The origin picker lands on that
   clinic.
3. Expand **Move stock from any appliance** for the whole estate, in the same
   order, because most vaccine movements have nothing to do with a failing
   appliance.
4. Set a consignment and press **Evaluate this trip**. The first search on a
   pair takes a few seconds, because it walks the national graph. The same pair
   again is served from the route cache and is immediate.
5. Expand **Why this road**: the product we optimised the route for, that
   product's heat budget, the detour rate, and the ambient range we sampled
   along the corridor.
6. On the map, hover the line for the road name, the predicted cargo temperature
   there, which side of the window it falls on, and the distance along the
   route. The full itinerary is in a collapsed panel below the map.

To watch the cost function change a route you need a passive cooler box on a
long leg. A properly refrigerated van holds the cargo in specification at any
realistic South African ambient, so road choice cannot affect potency and the
cost correctly collapses to travel time.

---

## 5. Weather

1. Open **Weather and Ambient** and pick a facility.
2. The **Source** tile should read `openweathermap`. That is the provider that
   answered, not the one the build prefers.
3. On **Dispatch**, under **Plan a future trip**, set **Days ahead** to 3 and
   rank the slots. The provenance line names OpenWeatherMap and says how many
   hours were real forecast points and how many we filled by interpolation.
   OpenWeather publishes three-hourly and we rank hourly, so two hours in three
   are filled, and each one says so.
4. Set **Days ahead** to 10 and rank again. Provenance switches to Open-Meteo,
   because beyond five days OpenWeather cannot answer and we let the horizon
   fall through to a provider that can instead of cutting it to a third of what
   you asked for.

Severe weather warnings show as unavailable. They need SAWS, which sits behind
paid tiers. A warning cannot be computed from a forecast feed, so we report the
feature as unavailable instead of simulating one.

---

## 6. Issue a certificate

Full detail in [CERTIFICATE.md](CERTIFICATE.md). In short:

```powershell
uv run coldproof-build --keygen --facility CLIN-KZN-01
```

Put the printed value in `.env` as `COLDPROOF_SIGNING_KEY=`, restart the
service, and confirm with `--check-keys`.

Then on **Dispatch and Routing**, below the evaluated trip: **Proof of cold**,
Raise a consignment, Append an event, Seal on arrival, Confirm delivery, Verify,
Download.

Download the PDF **before** you confirm the delivery, because the two states are
worth seeing side by side. A sealed certificate is provisional: it carries the
journey and the temperatures and a blue panel reading **AWAITING CONFIRMATION AT
DELIVERY**, and the verdict is withheld. Sealing is the depot's signature, and a
delivery is a second party's. Press **Confirm delivery** with the receiving
facility's own key, and the verdict appears above a record now carrying two
signatures.

Leave the key box blank and we derive one for that facility from the signing
key, so the mechanism works out of the box. The screen says so when it happens:
that demonstrates the mechanism, it does not prove the facility was present. Set
`COLDPROOF_RECEIVER_KEY_CLIN_KZN_01` to give the clinic a key of its own.

Two downloads appear. The JSON is the evidence, because the signature covers
that exact file. The PDF is the same record laid out for somebody who will not
open a JSON file, and it prints the SHA-256 of the JSON so the two can be tied
together. Open the PDF once: it says on its own face that it is a rendering, and
if you have not set a signing key it says at the top of page one that the seal
is the demonstration one.

Restart the service afterwards. The startup log prints `Rehydrated 1 custody
chain(s), 1 sealed`, and the certificate is still there.

---

## 7. Look at the data

```powershell
uv run coldproof-build --report list
uv run coldproof-build --report provenance
uv run coldproof-build --db
```

No SQL required. Full detail in [DATABASE.md](DATABASE.md).

If `--db` reports a DATA INTEGRITY warning about readings dated in the future,
clear it once:

```powershell
uv run coldproof-build --purge-future-readings
```

Those rows come from an earlier compressed feed run whose simulated clock outran
real time. They corrupt the accuracy figures silently, because a prediction gets
scored against a reading stamped at a moment it did not happen. The service now
refuses them at ingest, so this is a one-off cleanup.

---

## 8. Track a vehicle

Install Traccar Client on a phone and set:

- Server URL: `http://<this machine>:8000/v1/telematics/incoming`
- Identifier: the asset id, or a device id mapped in `parameters.yml` under
  `telematics.devices`

You should see `200 OK` in the service log within a few seconds. Traccar Client
POSTs the OsmAnd fields as a urlencoded body, and we read that with the standard
library, so nothing extra needs installing. If a ping comes back **422**, the
message names the fields it received, the content type and how it read the body,
which is enough to tell a wrong URL from a body in a shape we did not expect.

Then on **Dispatch and Routing**, scroll to **Live vehicle**.

Read the panel carefully, because it compares two things you chose separately:

- It measures the vehicle against **the origin and destination selected on that
  tab**. Nothing links a phone to a consignment yet, so a phone that is simply
  somewhere else will correctly report as diverted. The panel names the route it
  is comparing against.
- A fix older than fifteen minutes is labelled **last known position**, never
  live, and the panel says how old it is.
- A vehicle that is off route, or whose fix is stale, gets **no arrival time**
  at all, because an arrival time derived from a route the vehicle is not on
  means nothing.

---

## 9. Before a demonstration

```powershell
uv run pytest
uv run python tests/harness/run_dashboard.py .
```

519 tests. The second one drives the whole interface against a stubbed backend
with every control exercised, across seven scenarios. It catches the class of
error that otherwise turns up when somebody clicks a tab in front of an
audience.

---

## Three items that still need attention

1. **Rebuild the road graph.** Do this one first, because until it is done the
   distances on screen are too small.

   ```powershell
   uv run coldproof-build --roads --graph
   ```

   Our builder used to measure a graph edge as the hop from the last map vertex
   inside one 150 m cluster cell to the first vertex inside the next. On a road
   drawn with a vertex every few dozen metres that hop is a few metres, so the
   road covered inside each cell was thrown away. The loss is one-sided, and it
   is worst on winding roads, which is exactly what a rural clinic sits at the
   end of. It understated distance, drive time and therefore the heat the cargo
   takes on, and it made the router prefer those roads for a reason that was not
   real.

   You can see it without rebuilding anything. Plan Auckland Park to Manguzi: it
   used to report 446 km for a leg whose straight line is 482 km, which no road
   can be. The service now checks every leg against that straight line and says
   so on screen when one fails.

   Rebuilding takes roughly forty minutes and invalidates the cached bundle
   automatically, so you cannot accidentally keep the old one. While you are
   there, the same rebuild puts each graph node on its cell centre instead of on
   whichever map vertex reached the cell first, which is what made the drawn
   route wander and measure 612 km for that same leg.

2. **Rotate the OpenWeatherMap key.** The one in `conf/local/credentials.yml`
   ends `a947` and was committed in an earlier project's example file. Anything
   committed to a repository is disclosed. Generate a new key at
   openweathermap.org, replace it, and delete the old one from the account so
   the published value stops working.
3. **Run `uv run pytest` and `uv run kedro run` locally.** The environment this
   work was done in could not reach PyPI, so FastAPI, Streamlit and pytest were
   not installed there. We exercised the interface through the project's own
   harness and the service through a minimal shim. Both need one real run.
