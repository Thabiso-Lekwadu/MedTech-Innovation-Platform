# Run order

Every command in order, with what each one should show. Run from the project
root in PowerShell.

---

## 0. Check the credentials first

```powershell
uv sync --extra app --extra web
uv run coldproof-build --check-keys
```

Use `uv sync --extra app --extra web`, not a bare `uv sync`. A bare sync
installs the core only and **removes** anything outside it, which takes the
platform and the MQTT client out of the environment.

**On 24 September the Streamlit console was retired from this copy** and
`streamlit` was removed from the dependencies. The first `uv sync` after that
update re-resolves the lock file, so run it once while you are online. The
console is still in the original `MedTech-Innovation` folder if you ever need
it.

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

## 0b. Set up the platform (once)

Since 24 September the signed-in platform in `web/` is how people use the
system. Full detail is in [PLATFORM.md](PLATFORM.md), section 12.

```powershell
uv sync --extra app --extra web
uv run python web/init_platform.py
uv run python web/manage.py migrate
uv run python web/manage.py create_platform_user <your-name> --role Administrator
```

`init_platform.py` prints the names of the keys it wrote to `.env`, never their
values. `create_platform_user` prints a one-time password. You change it at
first sign-in, straight after setting up your authenticator app.

**Once `.env` holds `COLDPROOF_SERVICE_TOKEN`, the service refuses every call
without it.** The platform, the console, the MQTT bridge and the local probe
feed all read the token from `.env`. A tool started with a different
environment gets `401`.

**After every code update**, run `uv sync --extra app --extra web` and
`uv run python web/manage.py migrate` before starting. The migrate step adds any
new tables and brings the three roles' permissions up to date; skip it and a
new tab or action (the System tab, for example) stays refused for everyone.

Every key and setting, and where it goes, is in
[CONFIGURATION.md](CONFIGURATION.md). The **System** tab (Administrator) shows
what was actually loaded.

---

## 1. Start the processes

Start the service on `127.0.0.1`, not `0.0.0.0`. The platform and the service
talk over plain HTTP, so neither may be reachable from the network.

```powershell
# terminal 1, the service
uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000
```

```powershell
# terminal 2, the platform: open http://127.0.0.1:8080
uv run python web/serve.py
```

**Both commands start with `uv run`, and that matters.** Dropping it runs
whatever Python is first on your PATH, which on a machine with Anaconda is the
base environment and not this project's. A wall of NumPy text at startup
(`A module that was compiled using NumPy 1.x cannot be run in NumPy 2.0.2`) is
the sign. `uv run` sidesteps it.

In terminal 1's startup log, look for:

```
Durable store data/coldproof.sqlite3: ... schema v5
Rehydrated N custody chain(s)          <- once you have sealed one
```

**There is no line about loading appliances, and that is correct.** The estate
starts empty. Nothing is registered until somebody registers it, because a live
register that fills itself with units nobody installed is a register you cannot
trust. `conf/base/parameters.yml: assets.register` is example data for the
offline pipeline, and the service adopts it only when `COLDPROOF_LOAD_REGISTER=1`
is set, in which case you do get a `Loaded N appliances` line.

---

## 2. Put something in the estate, and start the feed

Both are buttons on the **Cold Chain Monitor**, under **Live feed**. No third
terminal.

1. **Load demonstration estate.** Registers seven example appliances across five
   real facilities: three in one room with three different thermal models, an
   ice-lined unit in another province, and a cooler box at a depot. They hold
   **no stock** until you record a delivery in step 3.
2. Set **Reading every** to 5 s and **Power cuts, about every** to 3 h, then
   press **Start live feed**.

The feed runs in **real time**, on wall-clock timestamps. Each appliance runs its
own registered thermal model: its decay constant, its ice reserve, its own
compressor cycle, its own door traffic and its own luck with the grid, seeded
from its asset id so the same fridge behaves the same way on every run. That is
why the estate looks like seven fridges and not one fridge copied seven times.

Every reading is tagged `local_sim`, is reported everywhere as a simulated feed,
and can never count as evidence about a physical appliance.

Nothing here compresses hours into minutes. That is deliberate: a compressed feed
anchors its clock so the newest reading lands at about now, so leaving one
running pushes timestamps into the future. We order warming episodes by
measurement time, so simulated data dated ahead of real time sorts as newer than
the first genuine hardware reading, burying the one measurement that turns
verification into validation.

To make something happen while somebody is watching, pick an appliance in the
table and press **Cut power**, **Restore power** or **Open door**. A unit with a
perished door seal bends its trace within a minute; the ice-lined unit barely
moves, which is the point of the comparison.

`python -m app.local_probe_feed` still exists for a scripted single-appliance
scenario, but it is no longer how you start a feed.

---

## 3. Cold Chain Monitor

1. Open **Cold Chain Monitor**. Cards update every five seconds from the feed.
2. **Stock in and out.** The estate is registered but empty, so record a
   delivery: pick an appliance, a product it is commissioned for, a count of
   vials or doses, a lot, an expiry and how it is packed. Each delivery becomes
   its own **batch** with its own history. Record a second delivery of the same
   product and lot and that batch grows; take stock out and it shrinks, or goes,
   with a reason attached.
3. **Register or update an appliance**, and register `TEST-FRIDGE-01` at any
   facility. Note what this form asks for: the **appliance** only. Facility,
   asset id, description, type, the products it **may** hold (a multi-select,
   because a clinic fridge holds several at once), its own alarm band, setpoint,
   decay constant, latent reserve and probe. There is no dose count here any
   more. Stock is a movement with a date and a reason, not a property of the
   fridge. The confirmation includes a twin status line.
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

### SAWS weather warnings

Without SAWS credentials the warnings panel says the feature is unavailable. A
warning cannot be computed from a forecast feed, so we never invent one.

**To test the whole warnings path before the key arrives**, point the service
at the simulated fixture and restart it:

```powershell
$env:SAWS_WARNINGS_FIXTURE = "data/01_raw/weather/saws_warnings_sample.json"
uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000
```

Every warning read from that file is labelled SIMULATED on screen and in every
response. Then:

1. **Weather and Ambient**, pick Jozini Clinic: one Heat Wave, level 4, matched
   by area, with its instruction underneath.
2. **Dispatch and Routing**, KwaZulu-Natal depot to Jozini Clinic, **Rank
   departure slots** with "Score each slot against SAWS warnings" ticked. The
   orange disruptive rain over Pietermaritzburg makes the early slots **not
   advised**; the heat wave raises the ambient of the slots it overlaps; the
   table gains "SAWS warnings" and "Advised" columns, and an expander lists the
   warnings with why each one applies.
3. Untick it and rank again to see the same plan without warnings.
4. **Interruption Simulator**, 30 hours, tick "Apply SAWS weather warnings":
   the Jozini and Manguzi appliances run hotter for the share of the outage the
   heat wave covers, and the others are unchanged.

### When your SAWS key arrives

1. Put the three values AfriGIS gives you in `.env` (or
   `conf/local/credentials.yml` under `saws:`): `SAWS_CLIENT_ID`,
   `SAWS_CLIENT_SECRET`, `SAWS_API_KEY`. Leave `SAWS_PRODUCTS=warnings`.
2. Remove `SAWS_WARNINGS_FIXTURE` (it is ignored anyway once credentials are
   set, unless `SAWS_WARNINGS_FIXTURE_FORCE=1`).
3. Run `uv run coldproof-build --check-keys`. The SAWS block makes one real feed
   call and reports `[OK]` with the record count, or names the stage that failed:
   the token (client id or secret), the feed (api key or subscription), or the
   payload (a shape the adapter does not read). It also lists any event names
   the classifier does not recognise.
4. Restart the service and open **Weather and Ambient**. The simulated banner is
   gone and the source is `saws`.
5. Once one live response has been read with nothing discarded and every event
   classified, set `WARNINGS_ADAPTER_VERIFIED = True` in
   `src/coldproof_sa/lib/saws.py`.
6. If SAWS names a municipality differently from `weather_warnings.
   facility_areas` in `parameters.yml`, add that spelling to the facility's list.

---

## 6. Issue a certificate

Full detail in [CERTIFICATE.md](CERTIFICATE.md). In short:

```powershell
uv run coldproof-build --keygen --facility CLIN-KZN-01
```

Put the printed value in `.env` as `COLDPROOF_SIGNING_KEY=`, restart the
service, and confirm with `--check-keys`.

Then on **Dispatch and Routing**, below the evaluated trip: **Proof of cold**,
Raise a consignment, Append an event, Seal at dispatch, Confirm delivery, Verify,
Download.

Seal against an appliance that actually holds stock. Name a batch and the
certificate carries that batch's own history; leave it unnamed and the worst
batch in the appliance is used. An appliance holding nothing is refused, because
there is no storage history to seal.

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

## 8. Driver directions (vehicle tracking removed)

The platform no longer shows a live vehicle. Hospitals track their vehicles with
their own systems, so the Traccar panel was taken out on request. In its place,
after **Evaluate this trip** on **Dispatch and Routing**, the panel **Directions
for the driver** lists the route one road at a time in travel order, with the
distance on each road and the running total. **Open printable directions** opens the
same list as a page to print or send to the driver.

Directions need the national road graph (`uv run coldproof-build --roads --graph`, once). Without it a trip is a
flagged straight-line estimate, and the panel says so rather than inventing
roads.

The service still accepts position fixes on its fleet routes
(`/v1/telematics/incoming` and others), so an integration with the hospital's
own tracker can be added later without changing the service.

---

## 9. Before a demonstration

```powershell
uv run pytest
```

719 tests across 33 modules, including every platform page for every role.
Then sign in and click through every tab once, as each of the three roles.

---

## What still needs attention

1. **The road graph rebuild is done.** The graph in `data/08_graph` was rebuilt
   on 17 September 2026 with builder version 2, the version that carries road
   distance across each cluster cell. Checked on 18 September: Auckland Park to
   Manguzi now measures 581.7 km by road against a 480.5 km straight line, where
   the old builder returned an impossible 446 km. Nothing to do here unless the
   extract or the build settings change. If they do, the cache key no longer
   matches and `uv run coldproof-build --roads --graph` rebuilds it (roughly
   forty minutes).

   The history is worth keeping. The builder used to measure a graph edge as the
   hop from the last map vertex inside one 150 m cluster cell to the first
   vertex inside the next, which threw away the road covered inside each cell.
   The loss was one-sided and worst on winding roads, which is exactly what a
   rural clinic sits at the end of. The service still checks every leg against
   its straight line and says so on screen when one fails.

2. **Rotate the OpenWeatherMap key.** The one in `conf/local/credentials.yml`
   ends `a947` and was committed in an earlier project's example file, and the
   same value sat in this project's `.env.example` until 18 September 2026.
   Anything committed to a repository is disclosed. Generate a new key at
   openweathermap.org, replace it, and delete the old one from the account so
   the published value stops working.
3. **Rotate the custody signing key.** `.env.example` also carried a
   `COLDPROOF_SIGNING_KEY` value until 18 September 2026. It is emptied now, but
   anything that has been in a committed file is disclosed. If `.env` uses that
   value, generate a new one with `uv run coldproof-build --keygen` before any
   certificate is relied on.
4. **One real click-through on Windows.** The platform was driven in a
   headless browser on Linux, not on your Windows machine. Click through every
   tab once before the demonstration.
5. **Your estate is whatever you registered.** The service no longer mirrors
   `parameters.yml: assets.register` into the live estate unless you ask it to
   with `COLDPROOF_LOAD_REGISTER=1`. An empty monitor after a fresh start is the
   system telling the truth, not a fault. Press **Load demonstration estate** or
   register your own units. What an appliance is commissioned to hold is now a
   list, and the tightest storage window among the stock actually inside governs
   it, so an empty unit falls back to the products it is commissioned for.
