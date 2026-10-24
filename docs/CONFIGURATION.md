# Configuration: where every key and setting goes

Everything ColdProof SA needs to know about your installation lives in two
files in the project folder, with one exception: the **reference place** (the
hospital, clinic or depot the installation monitors), which an Administrator
sets on the System tab
because it has to change without a restart and every change has to be in the
audit trail. It is stored in the service database (`deployment_reference`).
See `docs/training/MANUAL_ADMINISTRATOR.md`, "Setting the reference place".

| File | What goes in it | Kept out of git? |
|---|---|---|
| `.env` | Keys, passwords, tokens and switches for both the service and the platform | Yes |
| `conf/local/credentials.yml` | The weather provider key, if you prefer it there instead of `.env` | Yes |

`.env.template` is a copy of `.env` with every value blank. It is committed to
git, so it must never hold a real value. (`.env.example`, the older name, is
git-ignored: an earlier copy of it was committed with real keys in it.)

## The three rules

1. **Edit `.env`, then restart both terminals.** The service and the platform
   read `.env` only when they start. A change made while they are running does
   nothing until you stop them (Ctrl+C) and start them again.
2. **One line per setting, no spaces around the `=`.** If a setting already has
   a line, fill in that line rather than adding a second one. (A blank line
   counts as "not set", so a leftover `COLDPROOF_SIGNING_KEY=` from the example
   file no longer hides a real value lower down, but one line is still easier
   to check.)
3. **Check on the System tab.** Sign in as an Administrator and open **System**.
   It shows which file each setting was read from, which keys are set (never
   the key itself, only its last four characters and length), and whether each
   provider key actually works. **Test every key now** makes one real call per
   provider.

A setting in the terminal's own environment wins over `.env`. If the System tab
shows a value you did not expect, check you have not also set it with
`$env:NAME=...` in PowerShell.

## First-time setup

```powershell
copy .env.template .env
uv run python web/init_platform.py
```

The second command fills in the five platform keys below with strong random
values. It never overwrites a key that already has a value.

## Every setting, by what it does

### Platform keys (made for you by `web/init_platform.py`)

| Setting | What it does | If it is missing |
|---|---|---|
| `COLDPROOF_WEB_SECRET_KEY` | Signs sign-in sessions and form tokens | The platform refuses to start |
| `COLDPROOF_SERVICE_TOKEN` | The password the platform and the tools use to call the service. Must be the same for both, which it is when both read the same `.env` | The service refuses every request except `/health` (HTTP 503), unless `COLDPROOF_ALLOW_OPEN_SERVICE=1` is also set |
| `COLDPROOF_INGEST_TOKEN` | A narrower password for probes and the bridges (LoRaWAN and MQTT). It opens only the four "post a reading" routes | Probes use the service token instead |
| `COLDPROOF_AUDIT_KEY` | Signs every audit-trail entry | The platform refuses to start |
| `COLDPROOF_FIELD_KEY` | Encrypts authenticator-app secrets in the database | The platform refuses to start |

**Changing `COLDPROOF_AUDIT_KEY` or `COLDPROOF_FIELD_KEY` after users exist has
consequences.** A new audit key makes the existing entries fail "Check the
chain". A new field key makes every enrolled authenticator unreadable, so each
Manager and Administrator has to be reset on the Users tab. Keep the originals.

### Custody certificates

| Setting | What it does |
|---|---|
| `COLDPROOF_SIGNING_KEY` | The depot's key. Seals a consignment at dispatch. Without it the service signs with a demonstration key published in the source, and every certificate says so |
| `COLDPROOF_RECEIVER_KEY_<FACILITY>` | One per receiving clinic. Countersigns on delivery. `CLIN-KZN-02` becomes `COLDPROOF_RECEIVER_KEY_CLIN_KZN_02` |
| `COLDPROOF_SALT` | Scrambles handler and receiver staff numbers before they are stored. Set it once and keep it; a new salt means the same person gets a different scrambled value |

Make keys with `uv run coldproof-build --keygen`. The full walk-through is in
`docs/CERTIFICATE.md`, "Quick start".

### Weather

| Setting | What it does |
|---|---|
| `OPENWEATHERMAP_API_KEY` | Optional. Without it the service uses Open-Meteo, which needs no key. Can also go in `conf/local/credentials.yml` under `openweathermap: api_key:` |
| `SAWS_CLIENT_ID`, `SAWS_CLIENT_SECRET`, `SAWS_API_KEY` | South African Weather Service warnings via AfriGIS. All three together or none |
| `SAWS_PRODUCTS` | What the AfriGIS account is subscribed to. Leave as `warnings` |

### Probes and trackers

| Setting | What it does |
|---|---|
| `COLDPROOF_LORAWAN_MQTT_HOST`, `_PORT` | Only for `app/lorawan_bridge.py`, the hospital path. ChirpStack's broker. Defaults `127.0.0.1` and `1883` (8883 with TLS): ChirpStack on the same server needs nothing set |
| `COLDPROOF_LORAWAN_MQTT_USER`, `_PASSWORD`, `_CA` | Only for a ChirpStack on another machine. Setting `_CA` turns on TLS; the bridge refuses a plaintext connection to a remote broker |
| `COLDPROOF_LORAWAN_TOPIC` | Default `application/+/device/+/event/up` (every ChirpStack application) |
| `COLDPROOF_MQTT_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_CA` | Only for `app/mqtt_bridge.py`, the Wi-Fi development nodes. The broker they publish to |
| `COLDPROOF_MQTT_TOPIC`, `COLDPROOF_MQTT_ROOM_TOPIC` | Topic filters that bridge subscribes to. Defaults `coldproof/+/telemetry` (fridge probes) and `coldproof/room/+/telemetry` (room sensors) |
| `TRACCAR_URL`, `_USER`, `_PASSWORD`, `_TOKEN` | Only for polling an existing Traccar server with `app/traccar_client.py`. The platform itself no longer shows live vehicles |

Credentials that never go in `.env`:

* Each **LoRaWAN node's** DevEUI and keys go in `hardware/lorawan_node/secrets.h`
  on the computer that flashes it (git-ignored; made by `make_secrets.py`).
* The **ChirpStack stack's** database password and API secret go in
  `deploy/lorawan/lorawan.env` (git-ignored; template `lorawan.env.template`).
* A **Wi-Fi development node's** Wi-Fi and broker passwords go in
  `hardware/esp32_coldproof/secrets.h` (git-ignored).

Setting up the sensor network is in `docs/LORAWAN_SETUP.md`; the rest of a
hospital installation in `docs/HOSPITAL_DEPLOYMENT_GUIDE.md`.


### Breakdown prediction model

The breakdown model trains itself: on first start the service's worker trains
and validates a model in about a minute, then retrains as readings and logged
breakdowns arrive. Its settings are `breakdown_model.config` in
`conf/base/parameters.yml` (read by the Kedro pipeline and the service alike).

| Setting | What it does |
|---|---|
| `COLDPROOF_ML_AUTO` | `1` (default) runs the continuous-training worker in the service. `0` switches it off, for an external scheduler running `uv run coldproof-ml run` |
| `COLDPROOF_ML_REGISTRY` | Where model versions are kept. Default `data/06_models/breakdown` |
| `COLDPROOF_ML_CONFIG` | Optional JSON overriding `breakdown_model.config`, for one-off runs |

The transformer language model that used to write the Guidance tab's
explanation has been removed, together with the `ai` install extra and the
`COLDPROOF_AI_MODEL` / `COLDPROOF_AI_MAX_TOKENS` settings. See
`docs/ML_BREAKDOWN_MODEL.md`.

### POPIA (shown on the privacy notice)

| Setting | What it does |
|---|---|
| `COLDPROOF_ORG_NAME` | The organisation responsible for the personal information (the "responsible party") |
| `COLDPROOF_INFO_OFFICER_NAME`, `_EMAIL`, `_PHONE` | The registered Information Officer, shown on the notice so people know whom to ask |

See `docs/POPIA.md` for what the organisation must do before real use.

### Sign-in and sessions (platform)

| Setting | Default | What it does |
|---|---|---|
| `COLDPROOF_SESSION_IDLE_S` | `900` (15 min) | Signed out after this long with no activity. The automatic refreshes of the monitor do not count as activity, so a screen left open signs out too. For a wall-mounted monitor that nobody touches, raise this for that installation only |
| `COLDPROOF_SESSION_ABSOLUTE_S` | `28800` (8 h) | Signed out after this long regardless |
| `COLDPROOF_LOCKOUT_THRESHOLD` | `5` | Failed attempts before an account locks |
| `COLDPROOF_LOCKOUT_MINUTES` | `15` | How long the lock lasts |
| `COLDPROOF_LOGIN_RATE`, `COLDPROOF_LOGIN_RATE_WINDOW_S` | `20` per `300` s | Sign-in attempts allowed from one address |

### Where things run

| Setting | Default | What it does |
|---|---|---|
| `COLDPROOF_BACKEND_URL` | `http://127.0.0.1:8000` | Where the platform finds the service |
| `COLDPROOF_WEB_HOSTS` | `127.0.0.1,localhost` | Addresses the platform answers on. Anything else is refused unless `COLDPROOF_WEB_HTTPS=1` |
| `COLDPROOF_WEB_HTTPS` | off | Only set this behind a real TLS proxy |
| `COLDPROOF_WEB_DB` | `data/platform.sqlite3` | The platform's own database (users, roles, audit) |
| `COLDPROOF_DB` | `data/coldproof.sqlite3` | The service's database (readings, stock, forecasts, certificates) |
| `COLDPROOF_CORS_ORIGINS` | empty | Other web origins allowed to call the service. Leave empty |
| `COLDPROOF_HOST` | `127.0.0.1` | Where `python app/backend.py` listens. Leave it; put a TLS proxy in front instead of opening the port |
| `COLDPROOF_ALLOW_OPEN_SERVICE` | off | Lets the service answer without a token. Only for a closed development machine; never on a clinic or depot computer |
| `COLDPROOF_WEB_TRUST_PROXY` | off | Take the client address from the last `X-Forwarded-For` entry. Only behind a proxy that writes that header |
| `COLDPROOF_LOG_DIR` | `logs/` | Where `platform-errors.log` is written (errors with their traceback; no keys or passwords) |

### Forecast validation

These control the self-checking loop behind the Validation tab. The defaults
are sensible; change them only with a reason.

| Setting | Default | What it does |
|---|---|---|
| `COLDPROOF_FORECAST` | `1` | Record forecasts at all |
| `COLDPROOF_FORECAST_EVERY` | `6` | One forecast per this many readings, per appliance |
| `COLDPROOF_FORECAST_HORIZONS` | `0.5,2.0` | Hours ahead each forecast looks |
| `COLDPROOF_FORECAST_MAX_LAG_H` | `2` | A buffered reading older than this gets no forecast, because today's room temperature no longer describes that moment |
| `COLDPROOF_SENSOR_STALE_S` | `30` | Seconds without a reading before a probe counts as stale |

## Checking your settings worked

1. Restart both terminals.
2. Open **System** as an Administrator. Every platform key should say **set**.
3. Press **Test every key now**. Each provider you configured should say it
   works; the ones you did not configure say so, and the system uses the next
   one in line.
4. From the command line, `uv run coldproof-build --check-keys` gives the
   service's view of the same thing.
