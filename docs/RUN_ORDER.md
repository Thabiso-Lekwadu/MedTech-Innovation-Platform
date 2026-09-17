# Run order

Every command in order, with what each one should show. Run from the project
root in PowerShell.

---

## 0. Check the credentials first

```powershell
uv sync
uv run coldproof-build --check-keys
```

This makes a **real call to each provider**, not a check that a string is
present. A key that is configured and rejected is the failure worth catching,
and "configured: true" would hide it.

Expect OpenWeatherMap `[OK]`, Open-Meteo `[OK]`, SAWS "not configured", and a
`[WARN]` on the custody signing key, which step 6 fixes.

If OpenWeatherMap reports `FAIL`, it is almost always one of three things: the
key is less than two hours old and not yet activated; it is in
`conf/base/credentials.yml` instead of `conf/local/credentials.yml`; or the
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
makes an outage watchable, and is exactly why they cannot be left running: their
simulated clock is anchored so the newest reading lands at about now, so keeping
one running pushes timestamps hours into the future. Warming episodes are
ordered by measurement time, so simulated data dated ahead of real time sorts as
newer than the first genuine hardware reading, burying the one measurement that
turns verification into validation.

Compression and an unbounded run cannot both be true. `--all` picks unbounded.

For a compressed demonstration of a single failure:

```powershell
python -m app.local_probe_feed --asset JOZ-FRIDGE-03 --scenario outage --cycles 1
```

---

## 3. Cold Chain Monitor

1. Open **Cold Chain Monitor**. Cards update every five seconds from the feed.
2. There are **two** forms at the bottom. The holdover test form was removed: it
   was a manual path to a calculation the system already performs from every
   power cut in an appliance's own telemetry.
3. **Register or update an appliance**, and register `TEST-FRIDGE-01` at any
   facility. The confirmation includes a twin status line.
4. **Digital Twins** tab: `TEST-FRIDGE-01` is listed, marked uncalibrated.
5. Back on the monitor, **Decommission or delete an appliance**:
   - Pick `TEST-FRIDGE-01`, leave the mode on Decommission, give a reason.
   - It leaves the monitor, the ranking and Dispatch. An **Out of service** list
     appears below with its reading count.
   - Press **Restore**. It returns, and if it had learned anything it returns
     with that calibration rather than on the configured starting values.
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
4. Set a consignment and press **Evaluate this trip**.
5. Expand **Why this road**: the product the route was optimised for, that
   product's heat budget, the detour rate, and the ambient range sampled along
   the corridor.
6. On the map, hover the line for the road name, the predicted cargo temperature
   there, which side of the window it falls on, and the distance along the
   route. The full itinerary is in a collapsed panel below the map.

To see the cost function change a route you need a passive cooler box on a long
leg. A properly refrigerated van holds the cargo in specification at any
realistic South African ambient, so road choice cannot affect potency and the
cost correctly collapses to travel time.

---

## 5. Weather

1. Open **Weather and Ambient** and pick a facility.
2. The **Source** tile should read `openweathermap`. That is the provider that
   answered, not the one the build prefers.
3. On **Dispatch**, under **Plan a future trip**, set **Days ahead** to 3 and
   rank the slots. The provenance line names OpenWeatherMap and says how many
   hours were real forecast points and how many were filled by interpolation.
   OpenWeather publishes three-hourly and the planner ranks hourly, so two hours
   in three are filled, and each says so.
4. Set **Days ahead** to 10 and rank again. Provenance switches to Open-Meteo,
   because beyond five days OpenWeather cannot answer and the horizon falls
   through rather than being cut to a third of what was asked for.

Severe weather warnings show as unavailable. They require SAWS, which is behind
paid tiers. A warning cannot be computed from a forecast feed, so the system
reports the feature as unavailable rather than simulating one.

---

## 6. Issue a certificate

Full detail in [CERTIFICATE.md](CERTIFICATE.md). In short:

```powershell
uv run coldproof-build --keygen --facility CLIN-KZN-01
```

Put the printed value in `.env` as `COLDPROOF_SIGNING_KEY=`, restart the
service, and confirm with `--check-keys`.

Then on **Dispatch and Routing**, below the evaluated trip: **Proof of cold**,
Raise a consignment, Append an event, Seal on arrival, Verify, Download.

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
clear it once with:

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

Then on **Dispatch and Routing**, scroll to **Live vehicle**.

Read the panel carefully, because it is comparing two things you chose
separately:

- It measures the vehicle against **the origin and destination selected on that
  tab**. Nothing links a phone to a consignment yet, so a phone that is simply
  somewhere else will correctly report as diverted. The panel names the route it
  is comparing against.
- A fix older than fifteen minutes is labelled **last known position**, not
  live, and the panel says how old it is.
- A vehicle that is off route or whose fix is stale is given **no arrival time**
  at all, because an arrival time derived from a route the vehicle is not on has
  no meaning.

---

## 9. Before a demonstration

```powershell
uv run pytest
uv run python tests/harness/run_dashboard.py .
```

415 tests. The second executes the whole interface against a stubbed backend
with every control exercised, across seven scenarios. It catches the class of
error that otherwise appears when somebody clicks a tab in front of an audience.

---

## Two items that still need attention

1. **Rotate the OpenWeatherMap key.** The one in `conf/local/credentials.yml`
   ends `a947` and was committed in a predecessor project's example file.
   Anything committed to a repository is disclosed. Generate a new key at
   openweathermap.org, replace it, and delete the old one from the account so
   the published value stops working.
2. **Run `uv run pytest` and `uv run kedro run` locally.** The environment this
   work was done in could not reach PyPI, so FastAPI, Streamlit and pytest were
   not installed there. The interface was exercised through the project's own
   harness and the service through a minimal shim. Both need one real run.
