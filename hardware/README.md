# Hardware — probe node and telematics

Two data streams reach this system from the field, and they are different kinds
of observation that must not be merged into one:

| Stream | What it says | How it arrives |
|---|---|---|
| **Appliance and room temperature, mains power** | How cold the vaccine actually is, and the air and power around it | **Hospitals:** LoRaWAN node → gateway → ChirpStack → `app/lorawan_bridge.py` → `POST /v1/telemetry/incoming` and `/v1/telemetry/room`. **Development:** Wi-Fi ESP32 → MQTT → `app/mqtt_bridge.py` → the same endpoints |
| **Vehicle position** | Where the van is, against the plan | Traccar Client (phone) → `GET/POST /v1/telematics/incoming`, or a Traccar server → `app/traccar_client.py` |

Once the service has a token set (`COLDPROOF_SERVICE_TOKEN`, see `docs/PLATFORM.md`), both streams need the ingest token. The LoRaWAN and MQTT bridges and the Traccar poller read `COLDPROOF_INGEST_TOKEN` from `.env`. A phone running Traccar Client cannot send a header, so its server URL becomes `http://<host>:8000/v1/telematics/incoming?token=<COLDPROOF_INGEST_TOKEN>`.

A GPS timestamp must never end up vouching for a temperature, so each is stored
with its own provenance even when one ping carries both.

---

## 0. Two firmwares: which one to use

| | `lorawan_node/` (2.0) | `esp32_coldproof/` (1.x) |
|---|---|---|
| **Use it for** | **Every hospital installation** | Development, demonstrations, the Wokwi simulator |
| Board | Heltec WiFi LoRa 32 (V3): ESP32-S3 + SX1262 radio, LiPo charger | Any ESP32 |
| Network | LoRaWAN 1.1 (OTAA, Class A, EU868) to the hospital's own ChirpStack | Wi-Fi + MQTT over TLS to a broker |
| Survives a power cut | Yes: only the server and one gateway need the UPS | Only if every Wi-Fi access point is on a UPS |
| Local alarm | Buzzer and light at the fridge, no network needed | No |
| Buffer | 24 hours, acknowledged and resent | About 4 hours |
| Identity | Set in ChirpStack (device tag `asset_id` / `room_id`) | `ASSET_ID` / `ROOM_ID` in the sketch |
| Credentials | Per-node DevEUI and keys in `secrets.h` (git-ignored; `make_secrets.py` writes it) | Wi-Fi and broker passwords in `secrets.h` (git-ignored) |
| Set-up | [`docs/LORAWAN_SETUP.md`](../docs/LORAWAN_SETUP.md) | Section 1 below |

Both send the same observations (temperature with its own measurement time,
the declared sensor, `probe_origin`, mains power, optional outside air) to the
same service endpoints, so the service, the twin and the platform do not care
which one a reading came from. Everything in sections 1–3 about the sensor,
timestamps, provenance and what a reading may certify applies to both.

### The LoRaWAN node in brief

* `lorawan_node.ino`: samples every minute; sends a batch of up to 5 readings
  every 5 minutes, or at once when mains power is lost or restored or the
  local alarm changes; every uplink is confirmed, and unacknowledged batches
  are kept (288 = 24 hours) and resent, newest first, within the 1% duty
  cycle. Wi-Fi off, CPU at 80 MHz.
* `config.h`: role (fridge or room), mains-sense pin, outside probe, alarm
  band, antenna gain. One build fits every node with the same band.
* `payload.h`: the compact payload (at most 44 bytes; format in
  `docs/LORAWAN_SETUP.md` §16). The test suite checks it byte for byte against
  the Python reference `src/coldproof_sa/lib/lorawan_payload.py` and the
  ChirpStack codec `deploy/lorawan/codec/coldproof_codec.js`.
* `secrets.example.h` / `make_secrets.py`: the node's keys, from ChirpStack.
* Built and checked with esp32 3.1.3 and RadioLib 7.8.1 for *Heltec WiFi LoRa
  32(V3)*: about 0.96 MB of flash (28%) and 60 KB of RAM (18%), no warnings.

---

## 1. The Wi-Fi development node

`esp32_coldproof/esp32_coldproof.ino` — ESP32 + digital temperature sensor,
publishing one JSON message per reading to `coldproof/<asset_id>/telemetry`.

```json
{"asset_id":"JOZ-FRIDGE-03","temperature":4.82,"humidity":51.3,
 "timestamp":1773657600,"sensor":"tmp117","probe_origin":"hardware","seq":4711}
```

### What changed from the EcoTransit sketch, and why each change is a bug fix

**It sends a timestamp, and the timestamp is real.** The original published a
bare number and let the server stamp arrival time. That is fine until the link
drops: the node buffers, reconnects, flushes 200 readings in two seconds, and
the server records an appliance that warmed 23 °C in two seconds. The digital
twin fits that curve at R² = 0.999 and concludes k = 82/h — a fridge that loses
its cold in a minute. The twin now **refuses** such an episode, so an
untimestamped node teaches it nothing at all. NTP sync, a real epoch on every
reading, and a replayed buffer keeps the times the readings were actually taken.

**One JSON message, not two bare numbers on two topics.** `/temp` and `/hum`
were two messages that could arrive out of order or one without the other, and
the bridge had to hold state to pair them. One message carries one observation.
(The single-field topics still work — the bridge kept that path.)

**It declares what it is.** `sensor` and `probe_origin` travel with every
reading, because the server enforces what each can support (below).

**It buffers.** A clinic with intermittent connectivity is the normal case, and
the readings taken during an outage are exactly the ones worth having — an
outage is when the fridge is warming.

**It has a last will.** If the node drops off the broker, the system is told,
rather than a silent sensor looking like a healthy one.

### The sensor — the decisive point

**The DHT22/AM2302 fitted here operates from −40 to +80 °C at ±0.5 °C, 0.1 °C
resolution** ([AM2302 datasheet](https://cdn.sparkfun.com/assets/f/7/d/9/c/DHT22.pdf)).
It *can* report a negative temperature, so it can evidence a freeze excursion.

Do not confuse it with the **DHT11**, a visually similar and much cheaper part
that runs 0–50 °C at ±2 °C. The DHT11 genuinely cannot represent a sub-zero
reading, and earlier revisions of this project applied the DHT11's range to the
DHT22 — which wrongly marked every DHT22-fed appliance freeze-blind. If you are
unsure which part is on the bench: the DHT22 is usually white with four pins and
is marked AM2302; the DHT11 is usually blue. `SENSOR_MODEL` must match the part
that is physically connected, because the server believes this field.

Why the distinction carries so much weight: freezing destroys
aluminium-adjuvanted vaccines (hexavalent, HepB, PCV, HPV) irreversibly, and a
vaccine vial monitor shows nothing when it happens. Detecting that is this
system's central differentiator. So capability is modelled explicitly rather
than assumed. `lib/sensors.py` holds a capability registry, the reading carries
its sensor model, and a probe that cannot read below zero is **not permitted to
support a "no freeze excursion" claim**: a clean run on a freeze-sensitive
product comes back as `review` with the reason `freeze_detection_unavailable`,
not `usable`. The dashboard says so on the asset card, and
`/v1/sensors/assess?sensor=dht22` says so before you deploy.

| Part | Range | Accuracy | Verdict |
|---|---|---|---|
| DHT11 | 0…50 °C | ±2 °C | Unusable — blind to freezing *and* cannot police 8 °C |
| **DHT22 / AM2302** | **−40…80 °C** | ±0.5 °C | **Covers freezing.** Meets the PQS bar exactly, with no margin for drift, and has no traceable calibration path — fine to develop, demonstrate and trend on; verify against a reference before certifying a batch |
| **TMP117** | −55…150 °C | **±0.1 °C** | **The best part here.** I²C, NIST-traceable, a few hundred rand |
| SHT4x | −40…125 °C | ±0.2 °C | Good second choice, keeps humidity |
| DS18B20 | −55…125 °C | ±0.5 °C | Covers freezing, just meets PQS, no humidity |

WHO PQS E006 asks for ±0.5 °C across 2–8 °C. The 2–8 °C window is only 6 °C
wide, so ±2 °C cannot tell 7 °C from 9 °C either. The DHT22 sits exactly on the
±0.5 °C bar: it clears it on the datasheet and has nothing in hand once the part
ages, which is the honest reason to prefer a TMP117 for a certifying
installation — not an inability to see freezing.

> **Wokwi note.** Wokwi's DHT22 part simulates sub-zero temperatures, and for a
> DHT22 that is faithful rather than a trap: the real part reads to −40 °C. What
> a Wokwi build still cannot do is evidence anything about a *physical*
> appliance, which is why it sets `SIMULATED_NODE 1`, tags every reading
> `wokwi`, and can never become field evidence no matter what it reports.

### Credentials, the probe driver and the broker's certificate (firmware 1.2)

**No password is ever written in the sketch.** The node's Wi-Fi network and
password and its MQTT broker, username and password go in `secrets.h`, next to
the sketch. It is git-ignored; copy `secrets.example.h` to start it. Anything
committed to git stays in the repository's history even after it is deleted,
so a credential in the sketch is a disclosed credential. Without `secrets.h`
the sketch still builds, from placeholders, and simply fails to connect, so the
Wokwi simulator needs nothing. (To use a real broker from Wokwi, add a
`secrets.h` tab in the Wokwi project; never commit it.)

**The broker's identity is checked when `ca_cert.h` is present.** Copy
`ca_cert.example.h` to `ca_cert.h` and paste in the certificate of the authority
that signed your broker's certificate. Without it the node still encrypts its
traffic but cannot tell your broker from an impostor, which is acceptable on the
bench only.

**The probe driver follows the part fitted.** `PROBE_TMP117 1` reads a TMP117
over I²C (SDA GPIO 21, SCL GPIO 22, address 0x48 with ADD0 to GND, ±0.1 °C);
`0` reads a DHT22 on `DHT_PIN`. `SENSOR_MODEL` must name the same part. Earlier
firmware read a DHT22 whatever `SENSOR_MODEL` said.

Building, wiring and connecting nodes for a whole hospital, step by step, is in
[`docs/HOSPITAL_DEPLOYMENT_GUIDE.md`](../docs/HOSPITAL_DEPLOYMENT_GUIDE.md).

### What surrounds the appliance: room temperature and mains power (firmware 1.2)

The digital twin's physics runs on the gap between the load and the **air
around the appliance**: an unpowered fridge warms in proportion to it, and an
ice lining melts in proportion to it. Without a measurement of that air the
service falls back to the **outdoor** temperature from the weather service at
the clinic's coordinates, labelled as such on every screen. Indoors can differ
by 5–10 °C (thick walls, air-conditioning, a sun-facing store room, the heat
the fridges themselves reject), and in the twin verification that was the
largest source of error.

Three ways to measure it, from best to simplest:

| Option | Hardware | Firmware setting | What the service does with it |
|---|---|---|---|
| **Room sensor** (recommended) | A second ESP32 + probe hanging in the room's air, ~1.2 m up, away from windows, doors and the fridges' warm exhaust | `NODE_ROLE_ROOM 1`, `ROOM_ID "…"`; publishes to `coldproof/room/<ROOM_ID>/telemetry` | Register once on **Cold Chain Monitor → Register → Room sensors** (or `POST /v1/rooms`). Every appliance at a facility with one room sensor uses it; with several, give each appliance its `room_id` when registering (also on the Register form) |
| **Probe outside the cabinet** | A second probe on the fridge's own node, outside the cabinet at mid-height | `AMBIENT_PROBE 1`, `AMBIENT_DHT_PIN` | Sent as `ambient_temperature` with every reading. Used when no fresh room-sensor reading exists (it sits nearer the condenser's exhaust, so it ranks second) |
| **None** | — | — | Outdoor weather, shown as *outdoor weather, no room sensor* |

**Mains power.** Either node can also report whether mains power is present
(`MAINS_SENSE_PIN`): a GPIO reading HIGH while the socket is live, for example
the 5 V of a USB adapter plugged into the fridge's socket, through a 10 kΩ/20 kΩ
divider to 3.3 V, or an optocoupler. The node itself must run from a battery or
power bank so it keeps sampling through the cut. A change of state is sampled at
once, so a cut is timed to the second.

This is what lets the twin **learn the latent reserve** instead of assuming it.
An ice-lined refrigerator's temperature stays flat while its lining melts,
exactly as it does when running normally, so temperature alone cannot say when
cooling stopped. With the power signal:

* a cut followed by warming **measures** the reserve: the time from power-off
  to the onset of warming;
* a cut that ends before warming begins proves the reserve is **at least** that
  long, and is used as a lower bound;
* the out-of-sample check of each warming episode predicts from the moment the
  power went off, so a reserve guessed too long shows up as error.

One room sensor with a mains-sense input covers every fridge on that room's
supply. Fridges on a different circuit or a UPS need their own signal.

```json
{"temperature": 23.4, "mains_power": true, "timestamp": 1773657600,
 "sensor": "tmp117", "probe_origin": "hardware"}
```

### The broker

`test.mosquitto.org` is a public test broker: no authentication, no transport
security, every topic world-readable and world-writable. Anyone can read a
clinic's telemetry and anyone can publish fake readings into it. For a classroom
demo that is a shortcut; for health-facility data it fails POPIA and it fails
the Challenge's security criterion.

The bridge **refuses** public test brokers unless you pass `--insecure-demo`,
and the refusal is the point: the insecure path should take a deliberate act.

The bridge needs `paho-mqtt`, which is in the **`app` extra**, not the core
dependencies — the pipeline and the domain library never speak to a broker, and
keeping them broker-free is what lets `kedro run` work offline. Install it once:

```
uv sync --extra app          # add --extra geo too if you build the road graph
```

Naming one extra prunes the other, so pass both in a single command if you want
both. `pip install paho-mqtt` appears to work and then vanishes at the next
`uv sync`.

### A local broker on Windows (Eclipse Mosquitto)

`net start mosquitto` (as Administrator) starts the service; `net stop
mosquitto` stops it. Then:

```powershell
python -m app.mqtt_bridge --host localhost --no-tls --insecure-demo --origin wokwi
```

`--insecure-demo` is still required even on localhost, and `--no-tls` because
the default service has no certificate. Two Mosquitto 2.x defaults to know:

- **It binds to loopback only** unless a `listener` is configured. A bridge on
  the same machine connects; an ESP32 or a phone on the LAN cannot.
- **`allow_anonymous` defaults to false**, with local connections permitted
  when no authentication is configured at all. If the bridge is refused with
  `rc=5` (not authorised), that is this.

To let a device on the LAN publish, add a listener **with credentials** — not
`allow_anonymous true`, which would recreate on your own network exactly what
this project refuses `test.mosquitto.org` for:

```
# C:\Program Files\mosquitto\mosquitto.conf
listener 1883 0.0.0.0
password_file C:\Program Files\mosquitto\passwd
```

```powershell
# create the credential, then restart the service
& "C:\Program Files\mosquitto\mosquitto_passwd.exe" -c "C:\Program Files\mosquitto\passwd" probe-clinic-01
net stop mosquitto ; net start mosquitto
```

**A Wokwi node cannot reach a local broker.** The hosted web simulator's
network gateway gives the sketch internet access; it does not route to a
private LAN address, so pointing `MQTT_HOST` at `10.3.6.98` or `localhost` from
wokwi.com will not connect. Either publish to a broker reachable from the
internet (private, TLS, per-device credentials) or run the simulation from the
Wokwi VS Code extension, which can reach services on your own machine. For a
local-only demo the simplest path is `app/local_probe_feed.py`, which posts
straight to the API and needs no broker at all.

```bash
# local test broker
python -m app.mqtt_bridge --host localhost --no-tls --insecure-demo --origin wokwi

# real deployment — bash / zsh (Linux, macOS)
export COLDPROOF_MQTT_HOST=broker.example.org
export COLDPROOF_MQTT_USER=probe-clinic-01
export COLDPROOF_MQTT_PASSWORD=...
python -m app.mqtt_bridge --origin hardware
```

```powershell
# real deployment — PowerShell (Windows)
$env:COLDPROOF_MQTT_HOST = "broker.example.org"
$env:COLDPROOF_MQTT_USER = "probe-clinic-01"
$env:COLDPROOF_MQTT_PASSWORD = "<password>"
python -m app.mqtt_bridge --origin hardware
```

`export` is not a PowerShell command. It fails with
`CommandNotFoundException`, sets nothing, and the bridge then stops for a
missing `--host` — two unrelated-looking errors from one cause.

Either way the variables last only for that shell session. The supported
alternative is a `.env` in the project root (git-ignored; `.env.template` lists
every key), which the bridge and the Traccar client now load at startup. Do not
`setx` a broker password: that writes it into the user environment of every
process you launch afterwards.

Wokwi's network gateway does not proxy TLS, so a Wokwi build stays on 1883 —
another reason a Wokwi node declares itself simulated.

### Build it

Wokwi: create a project, paste `esp32_coldproof.ino`, `diagram.json` and
`libraries.txt`. Arduino IDE: ESP32 Dev Module; install **PubSubClient**,
**DHT sensor library for ESPx**, **ArduinoJson**.

Set `ASSET_ID` to an appliance in `conf/base/parameters.yml: assets.register`,
set `SENSOR_MODEL` to what is physically wired, and set `SIMULATED_NODE 0` only
on a board with a real probe attached. The server believes these fields.

---

## 2. Telematics — Traccar

Two ways in. They are alternatives, not a primary and a fallback.

### A. A phone, nothing else to host

Install **Traccar Client** (Android/iOS) and set:

```
Server URL:  http://<backend-host>:8000/v1/telematics/incoming
Identifier:  the asset id, or a device id mapped in
             conf/base/parameters.yml: telematics.devices
Frequency:   30–60 s is plenty for a 6-hour leg
```

The endpoint speaks the OsmAnd protocol on both GET and POST, so the phone
needs no reconfiguration. But **three things on the host side have to be right,
and the default backend command gets the first one wrong**:

1. **Bind the API to the network, not to loopback.** Every other command in
   these docs uses `uvicorn app.backend:app --port 8000`, which binds
   `127.0.0.1` — reachable from the laptop and from nothing else. A phone
   pointed at it gets no response at all, with no error on the host to explain
   why. For the phone path:

   ```powershell
   uv run uvicorn app.backend:app --host 0.0.0.0 --port 8000
   ```

2. **Use the host's LAN address, not `localhost`.** `ipconfig` (Windows) or
   `ip addr` (Linux/macOS) → the IPv4 of the adapter that is actually on the
   same network as the phone. On Windows that is usually under
   "Wireless LAN adapter WiFi"; ignore the VMware/VMnet adapters, which are
   virtual and unreachable from a phone. So the Server URL becomes
   `http://10.3.6.98:8000/v1/telematics/incoming` for a host at 10.3.6.98.
   That address changes when the network does — re-check it before a demo.

3. **Let it through the firewall.** Windows blocks inbound 8000 by default and
   fails silently from the phone's point of view. Once, as Administrator:

   ```powershell
   New-NetFirewallRule -DisplayName "ColdProof API (private networks)" `
     -Direction Inbound -Protocol TCP -LocalPort 8000 `
     -Profile Private -Action Allow
   ```

   `-Profile Private` deliberately excludes public networks. Remove it with
   `Remove-NetFirewallRule -DisplayName "ColdProof API (private networks)"`.

**Confirm the host before blaming the phone.** From the laptop, against its own
LAN address rather than localhost:

```powershell
Invoke-WebRequest "http://10.3.6.98:8000/v1/telematics/incoming?id=TEST-01&lat=-26.2&lon=28.05&timestamp=$([int](Get-Date -UFile %s))&speed=0"
```

A 2xx means the host side is correct and anything still missing is the phone,
its identifier, or its network. An immediate connection failure means the bind
address; a hang or timeout means the firewall.

> **Exposure note.** `--host 0.0.0.0` publishes an API that has **no
> authentication** to every device on that network. That is acceptable on a
> personal hotspot or a lab network you control, and it is not acceptable on
> clinic or conference WiFi — the same POPIA reasoning that makes this project
> refuse public MQTT brokers applies here. Bind to loopback again as soon as
> the demo is over, and never leave it exposed on a network carrying real
> facility data.

Two details this gets right that are easy to get wrong:

- **Speed arrives in knots.** Treating them as km/h overstates every speed by
  85%, and every ETA built on it then makes a late consignment look on time.
- **An unmapped device is not attached to a vehicle.** It is tracked under its
  own id and reported as unmapped. A position on the wrong consignment is worse
  than no position, because it looks like an answer.

### B. An existing Traccar server

A province already running Traccar for its whole fleet is not going to re-point
its drivers' phones at a prototype. Poll it instead, leaving Traccar as the
system of record:

```bash
# bash / zsh
export TRACCAR_URL=https://traccar.example.org
export TRACCAR_USER=dispatch@example.org
export TRACCAR_PASSWORD=...
python -m app.traccar_client --interval 20
```

```powershell
# PowerShell (Windows) — `export` is not a PowerShell command
$env:TRACCAR_URL = "https://traccar.example.org"
$env:TRACCAR_USER = "dispatch@example.org"
$env:TRACCAR_PASSWORD = "<password>"
python -m app.traccar_client --interval 20
```

Or put all four in `.env` (see `.env.template`), which this client loads at
startup.

### What the positions are for

Not a dot on a map. `POST /v1/fleet/progress` projects the fix onto the planned
polyline and returns:

- **progress** — 214 km into a 380 km leg, so arrival at 14:40
- **deviation** — 400 m off route is a filling station; 40 km off route means
  the leg's distance, drive time and temperature projection no longer describe
  this trip, and it says so rather than snapping the marker onto the plan
- **cargo against plan** — the leg predicted 6.1 °C at this point, the probe
  reports 9.4 °C. That gap is available hours before arrival, which is the whole
  reason to watch a trip rather than audit it afterwards

The dashboard's Dispatch tab draws it: the road coloured by predicted cargo
temperature, the vehicle **where it actually is**, and a dashed tether to the
route when it has diverged.

---

## 3. Checking your keys

```bash
uv run coldproof-build --check-keys
```

It makes one real call per provider rather than reporting that a string is
present — a key that is present and *rejected* is the failure worth catching.
No secret is printed; a key is shown as `…6789 (32 chars)`.

`GET /v1/system/credentials?probe=true` is the same check over HTTP.

**Rotate the OpenWeatherMap key in
`MICTSETA-Hackathon/files/.env.example`.** It is a live key committed to a
repository, which means disclosed. Nothing in this project ships a key:
`.env.template` is empty by design, and the probe nodes' credentials live in a
git-ignored `secrets.h` (below).
