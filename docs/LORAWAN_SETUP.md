# Setting up the LoRaWAN sensor network

How the fridge probe nodes and room sensors get their readings to ColdProof SA
over LoRaWAN, and how to set it up from nothing: parts, wiring, the network
server, the gateway, flashing a node, the bridge, and the tests that prove it
works. It is the radio part of the
[hospital deployment guide](HOSPITAL_DEPLOYMENT_GUIDE.md), which covers the
rest (the platform, users, appliances, commissioning, certification).

**Who it is for:** the IoT or electronics technician who builds and flashes the
nodes, and the IT technician who installs the server and the gateway. No
LoRaWAN experience is assumed; each step says what to click or type and what
you should see.

---

## Contents

1. [Why LoRaWAN, and what changes](#1-why-lorawan-and-what-changes)
2. [How the parts connect](#2-how-the-parts-connect)
3. [Parts list](#3-parts-list)
4. [Plan the coverage](#4-plan-the-coverage)
5. [Build a node](#5-build-a-node)
6. [Install the network server (ChirpStack)](#6-install-the-network-server-chirpstack)
7. [Connect the gateway](#7-connect-the-gateway)
8. [Set up ChirpStack for ColdProof](#8-set-up-chirpstack-for-coldproof)
9. [Flash a node](#9-flash-a-node)
10. [Run the bridge](#10-run-the-bridge)
11. [Test it end to end](#11-test-it-end-to-end)
12. [Day-to-day operation](#12-day-to-day-operation)
13. [Radio regulations](#13-radio-regulations)
14. [Security](#14-security)
15. [Troubleshooting](#15-troubleshooting)
16. [Reference: payload format](#16-reference-payload-format)

---

## 1. Why LoRaWAN, and what changes

The first nodes used the hospital Wi-Fi. That works until the power fails,
which is exactly when the readings matter: Wi-Fi access points across a
hospital are rarely all on a UPS, so the nodes went quiet at the start of every
power cut and could only replay their buffer afterwards.

LoRaWAN removes that dependency:

| | Wi-Fi node (1.x) | LoRaWAN node (2.0) |
|---|---|---|
| What must stay powered in a cut | The server **and every Wi-Fi access point** the nodes use | The server and **one gateway**, side by side on one UPS |
| Range | One access point per ward or two | One gateway usually covers a whole hospital building through walls and floors |
| Depends on the hospital network or IT | Yes: an SSID, passwords, firewall rules | No. The gateway needs one cable to the server |
| Node battery | Hours (Wi-Fi draws 100–150 mA) | Days (Wi-Fi is off) |
| Alarm without any network | No | **Yes**: the node itself beeps and flashes when the appliance leaves its band |
| Readings during an outage of the gateway or server | Up to about 4 hours buffered | Up to **24 hours** buffered, resent and acknowledged |

**What does not change.** The service, the platform, the digital twin, the
room-sensor logic, the database and every API stay exactly as they are. The
LoRaWAN bridge posts to the same two endpoints the Wi-Fi bridge uses
(`/v1/telemetry/incoming` and `/v1/telemetry/room`) with the same fields, the
same ingest token and the same provenance rules. Appliances and room sensors
are registered on the platform exactly as before.

**The Wi-Fi firmware** (`hardware/esp32_coldproof/`) and its bridge
(`app/mqtt_bridge.py`) stay in the repository for development, demonstrations
and the Wokwi simulator. For a hospital, use LoRaWAN.

---

## 2. How the parts connect

```
  fridge probe nodes ──┐                  the server room (everything here on ONE UPS)
  room sensors ────────┤   LoRa radio     ┌────────────────────────────────────────────────┐
  (Heltec V3 + TMP117, │   868 MHz        │ LoRaWAN gateway ──Ethernet── server             │
   battery, buzzer)    └────────────────► │ (on the wall,       │                           │
                                          │  PoE)               ▼  UDP 1700                 │
                                          │            ChirpStack (Docker, deploy/lorawan/) │
                                          │                     │  MQTT on 127.0.0.1:1883   │
                                          │                     ▼                           │
                                          │            LoRaWAN bridge (app/lorawan_bridge)  │
                                          │                     │  ingest token             │
                                          │                     ▼                           │
                                          │            ColdProof service  127.0.0.1:8000    │
                                          │            Platform (web/)    127.0.0.1:8080    │
                                          │            HTTPS proxy (Caddy) :443             │
                                          └────────────────────────────────────────────────┘
                                                               │
                                                  staff browsers on the hospital network
```

One reading's journey:

1. The node measures the fridge every minute and keeps the readings.
2. Every 5 minutes (or **at once** when mains power is lost or restored, or
   the local alarm starts or stops) it sends the readings it holds in one
   short radio message, an *uplink*.
3. The gateway hears it and passes it to ChirpStack, the LoRaWAN network
   server. ChirpStack checks it is from a known node with the right keys,
   decrypts it and sends the node an acknowledgement.
4. ChirpStack publishes the uplink on its internal MQTT broker. The bridge
   reads it, works out each reading's own time, and posts each reading to the
   ColdProof service.
5. From there everything is as before: the reading is stored, the twin learns,
   the platform shows it.

If the node hears no acknowledgement (gateway down, server down), it keeps the
batch and tries again with growing pauses, for up to 24 hours. If the
ColdProof service is down, ChirpStack still acknowledges the node, and the
uplinks wait in the broker until the bridge can deliver them. Either way no
reading is lost.

---

## 3. Parts list

### Per fridge or freezer: one probe node

| Item | Choose | Notes |
|---|---|---|
| Board | **Heltec WiFi LoRa 32 (V3)**, **868 MHz** version | ESP32-S3 with an SX1262 LoRa radio, a LiPo charger and a battery connector. Order the 863–928 MHz / 868 MHz variant, not 433 or 470 MHz. Comes with a small spring or flexible antenna |
| Antenna | The supplied 868 MHz antenna, or a 2–3 dBi 868 MHz whip on a short U.FL-to-SMA lead for nodes in difficult spots | **Never power the board without its antenna connected**: transmitting into nothing can damage the radio |
| Battery | 3.7 V LiPo, 2,000–3,000 mAh, with protection circuit, **JST 1.25 mm** two-pin plug (check the polarity against the board before plugging in) | The node draws about 20–30 mA, so 3,000 mAh lasts roughly four to five days without mains. Measure your own during the bench test |
| Temperature probe | **TMP117** breakout (±0.1 °C, −55 to 150 °C, I²C), sealed, on a 1–2 m shielded 4-core cable | As before. A probe that cannot read below 0 °C is never allowed to certify "no freeze" |
| Probe buffer | 30–60 mL sealed vial of 50:50 propylene glycol and water | The probe follows the product, not the air when the door opens |
| Buzzer | **3 V active** buzzer (it beeps when given DC; not a passive "transducer"), at most 25 mA | The local alarm. A louder buzzer goes through a small NPN transistor (2N2222 or BC547 and a 1 kΩ base resistor) |
| Mains-sense input | A second **NRCS-approved** 5 V USB adapter on the appliance's own socket, its 5 V through a 10 kΩ / 20 kΩ divider to GPIO 7 | Optional for a fridge whose room sensor watches the same circuit |
| Power | One **NRCS-approved** 5 V USB-C adapter for the node, on a socket that is on the UPS or generator if possible | The board charges the battery from it and switches to the battery when it fails |
| Enclosure | Small ABS box, IP54 or better, with a hole for the buzzer and a small window or light pipe for the LED. **Not metal**: a metal box blocks the radio | Mount on the outside of the cabinet, never inside a fridge (the radio does not get out of a steel cabinet) |
| Optional outside probe | A second TMP117 with its ADD0 pin tied to 3V3 (address 0x49), on the same cable bus | Only where the room has no room sensor |

### Per room: one room sensor

The same board, battery, antenna and enclosure, one TMP117 hanging in free air
(no glycol), and a mains-sense input on a socket of the circuit that feeds the
fridges. No buzzer is needed (a room sensor has no alarm). It is flashed with
`NODE_ROLE_ROOM 1` (section 9).

### For the hospital: the gateway and the server

| Item | Choose | Notes |
|---|---|---|
| LoRaWAN gateway | An **8-channel, EU868**, indoor gateway that can run the **Semtech UDP packet forwarder** (most can), with **PoE** and Ethernet. Examples: RAKwireless **WisGate Edge Lite 2 (RAK7268V2)**, Milesight **UG65**, MikroTik **wAP LR8 kit** | Ask the supplier for its **ICASA type-approval certificate** (section 13). Buy the EU868 model. A model with an LTE backhaul is not needed: the gateway talks only to the server next to it |
| PoE switch or injector | 802.3af PoE | So the gateway is powered from the same UPS as the server through its network cable |
| Server | As in the deployment guide: a small PC, 8 GB RAM (16 GB is comfortable with ChirpStack), SSD, Ubuntu 24.04 LTS or Windows 11 with Docker | Runs ChirpStack alongside ColdProof |
| UPS | Sized for the server, the switch and the gateway for your longest expected cut | The gateway draws about 3–5 W |
| Spare node | One flashed, registered spare | So a failed node is swapped in minutes |

**How many gateways?** One indoor gateway in a central position usually
covers a hospital building of a few floors. Add a second one if the survey
(section 4) finds weak spots, if there is more than one building, or above
about 40 nodes: every uplink is acknowledged, and a gateway's transmit time is
limited by the same regulations as the nodes'. A second gateway also means the
network survives one failing.

---

## 4. Plan the coverage

Do this with the gateway and one flashed node before buying the rest.

1. Put the gateway where the server will be (or where its network cable can
   reach), as high as practical, away from metal cabinets and lift shafts.
2. Set up ChirpStack and the gateway (sections 6–8) and register one test node.
3. Carry the node, on battery, to each appliance and room on the site-survey
   list. At each spot wait for two uplinks and read, on the device's **LoRaWAN
   frames** tab in ChirpStack, the **RSSI** and **SNR** of the uplink.
4. Record them on the site survey:

| Signal at the gateway | Means |
|---|---|
| RSSI better than −110 dBm and SNR above 0 dB | Good |
| RSSI −110 to −120 dBm, or SNR −10 to 0 dB | Works, at a slower data rate. Acceptable |
| RSSI below −120 dBm, SNR below −10 dB, or uplinks missing | Move the node's antenna (out of the cabinet's shadow, higher), fit a larger antenna, or add a gateway |

Cold rooms with steel walls block the radio. Put the node **outside** the cold
room and run the probe cable in through the door seal or a gland, exactly as
for a fridge.

---

## 5. Build a node

**Wiring** (Heltec WiFi LoRa 32 V3; GPIO numbers as printed on the board and
used by the firmware):

| From | To | Notes |
|---|---|---|
| TMP117 VCC | 3V3 | |
| TMP117 GND | GND | |
| TMP117 SDA | **GPIO 41** | |
| TMP117 SCL | **GPIO 42** | |
| TMP117 ADD0 | GND | Address 0x48 (the fridge probe) |
| Outside TMP117 (optional) | Same four wires, ADD0 to **3V3** | Address 0x49 |
| Buzzer + | **GPIO 6** | Buzzer − to GND. Through a transistor if it draws more than 25 mA |
| Mains-sense divider midpoint | **GPIO 7** | 5 V from the sense adapter → 10 kΩ → GPIO 7 → 20 kΩ → GND. Join the sense adapter's GND to the board's GND |
| LiPo | Battery connector (JST 1.25) | Check polarity first |
| Antenna | The U.FL / IPEX connector | **Before** the board is ever powered |
| Node power | USB-C | |

The board's own white LED (GPIO 35) is the alarm light, and its **PRG**
button (GPIO 0) silences the buzzer. The OLED display is switched off to save
battery.

**Assembly** is as in the deployment guide (B1): seal the probe, put it in the
glycol vial on the middle shelf, route the flat cable through the door seal on
the hinge side, mount the box **outside** the cabinet with the antenna
pointing up and clear of the metal, label it with the asset ID, connect the
battery, plug in the node adapter and the mains-sense adapter (the latter into
the appliance's own socket).

---

## 6. Install the network server (ChirpStack)

ChirpStack runs on the ColdProof server in Docker. The configuration is in the
repository, already set for South Africa, so this is a few commands.

**1. Install Docker.** Ubuntu: `sudo apt install docker.io docker-compose-v2`
(or Docker's own packages), then `sudo usermod -aG docker $USER` and sign out
and in. Windows 11: Docker Desktop with the WSL 2 back end, set to start with
Windows.

**2. Make the secrets.** In the project folder:

```bash
cd deploy/lorawan
cp lorawan.env.template lorawan.env
openssl rand -base64 32      # paste as POSTGRES_PASSWORD
openssl rand -base64 32      # paste as CHIRPSTACK_API_SECRET
```

`lorawan.env` is git-ignored. Keep a copy with the `.env` backup, offline.

**3. Start it.**

```bash
docker compose --env-file lorawan.env up -d
docker compose ps            # every service "running" (basicstation only if enabled)
```

The containers restart on their own after a reboot or a power cut
(`restart: unless-stopped`), once Docker itself starts with the computer.

**4. Open the console** on the server: `http://127.0.0.1:8081`. Sign in as
`admin` / `admin` and **change the password at once** (top right, the user
menu → *Change password*). Store it in the hospital's password manager.

The console listens on the server only. To use it from your laptop, tunnel
to it: `ssh -L 8081:127.0.0.1:8081 you@coldproof.hospital.local`, then open
`http://127.0.0.1:8081` on the laptop.

| Port | Open to | Used by |
|---|---|---|
| 1700/udp | The hospital network (ideally only the gateway's address) | The gateway |
| 8081/tcp | The server only | The ChirpStack console |
| 1883/tcp | The server only | The ColdProof bridge |

On Ubuntu with `ufw`: `sudo ufw allow from <gateway-ip> to any port 1700 proto udp`.
On Windows: an inbound firewall rule for UDP 1700 from the gateway's address.

---

## 7. Connect the gateway

Give the gateway a fixed address (or a DHCP reservation) and connect it to
the PoE switch on the UPS. Then, in the gateway's own web page (see its
manual for the address and first password, and change that password):

1. Set the **region / frequency plan** to **EU868**.
2. Set the **work mode** to **Packet forwarder** (sometimes called *Semtech
   UDP*, *Legacy packet forwarder* or *UDP packet forwarder*). Turn off any
   built-in network server.
3. **Server address**: the ColdProof server's address (for example
   `10.0.0.20`). **Port up** and **port down**: **1700**.
4. Save, and note the **Gateway EUI** (or *Gateway ID*), 16 hex digits, shown
   on the status page or the label.

Then in ChirpStack: **Gateways → Add gateway**: name (`GW-PHARM-01`), the
Gateway EUI from step 4, a description of where it is, **Stats interval** 30
seconds. Submit. Within a minute the gateway shows **Online** with a *last
seen* time. If it stays *Never seen*, see section 15.

A gateway that only speaks **LoRa Basics Station**: start the stack with the
Basics Station profile (`docker compose --env-file lorawan.env --profile
basicstation up -d`), open TCP 3001 to the gateway, and point the gateway's
*LNS server* at `ws://<server>:3001`.

---

## 8. Set up ChirpStack for ColdProof

Do this once per hospital. Then each node is one form (8.3).

### 8.1 Device profile

**Device profiles → Add device profile**:

| Tab / field | Value |
|---|---|
| General → Name | `ColdProof node (EU868, 1.1)` |
| Region | **EU868** |
| MAC version | **LoRaWAN 1.1.0** |
| Regional parameters revision | **RP002-1.0.3** (or the newest offered) |
| ADR algorithm | Default ADR algorithm |
| Expected uplink interval | **300** seconds (a node sends every 5 minutes) |
| Device-status request frequency | 1 per day |
| Join (OTAA / ABP) → Device supports OTAA | **On** |
| Class-B, Class-C | Off (the nodes are Class A) |
| Codec → Payload codec | **JavaScript functions**, then paste the whole of `deploy/lorawan/codec/coldproof_codec.js` |

The codec only makes the console readable (each uplink's *Events* show the
temperatures). The bridge decodes the bytes itself, so a mistake in the
console codec cannot change what is stored.

### 8.2 Application

**Applications → Add application**: name `ColdProof`, description `Fridge probe
nodes and room sensors`. Submit.

Then the MQTT integration that the bridge reads is already on (it is set in
`chirpstack.toml`); nothing to add under *Integrations*.

### 8.3 One device per node

In the **ColdProof** application, **Add device**:

| Field | Fridge probe node | Room sensor |
|---|---|---|
| Name | The **asset ID** exactly as registered on the platform, e.g. `PHARM-ILR-01` | The **room sensor ID**, e.g. `PHARM-VACC-ROOM` |
| Description | Make, model and location | Room name |
| Device EUI (EUI64) | Press the **generate** button (the ↻ icon). Each node gets its own | same |
| Join EUI | `0000000000000000` | same |
| Device profile | `ColdProof node (EU868, 1.1)` | same |
| Tags (*Tags* tab) | key `asset_id`, value the asset ID | key `room_id`, value the room sensor ID |

Submit. ChirpStack opens the **OTAA keys** tab. Press **generate** next to
**Application key** and next to **Network key**, then **Submit**.

The tag is what tells the bridge which appliance or room the readings belong
to (the name is the fallback). A fridge node must have `asset_id`, a room
sensor `room_id`; a fridge node tagged as a room is refused, not guessed.

Two optional tags:

* `probe_origin` = `bench` for a node on the bench or in training, so its
  readings are stored but never count as evidence.
* `serial` = the board's serial number, for your records.

**Keep the three values** (Device EUI, Application key, Network key) for
flashing (section 9). They are the node's credentials: anyone with them can
pretend to be this node. Do not paste them into email or chat.

---

## 9. Flash a node

**1. Install the tools** (once, on the technician's laptop):

* Arduino IDE 2.x.
* *File → Preferences → Additional boards manager URLs*:
  `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
* *Tools → Board → Boards Manager*: install **esp32 by Espressif Systems**,
  version **3.1.3**.
* *Tools → Manage Libraries*: install **RadioLib** by Jan Gromeš, version
  **7.8.1**.

Use these exact versions: they are the ones the firmware is built and tested
against. Newer ones are usually fine, but check the build and one join before
rolling a new version out.

**2. Open** `hardware/lorawan_node/lorawan_node.ino` and select:

| Setting | Value |
|---|---|
| Tools → Board | **Heltec WiFi LoRa 32(V3)** (under *esp32*) |
| Tools → Port | The board's USB port |
| Tools → Erase all flash before sketch upload | **Enabled** the first time a board is flashed, then Disabled |

**3. Set the node's options** in `config.h` (the tab next to the sketch):

| Setting | Fridge probe node | Room sensor |
|---|---|---|
| `NODE_ROLE_ROOM` | `0` | **`1`** |
| `AMBIENT_PROBE` | `1` only with an outside TMP117 fitted and no room sensor | `0` |
| `MAINS_SENSE_PIN` | `7` if the mains-sense input is fitted, else `-1` | `7` |
| `ALARM_LOW_C`, `ALARM_HIGH_C` | The appliance's band: `2.0` / `8.0` vaccines, `2.0` / `6.0` red cells, `-25.0` / `-15.0` vaccine freezer | (no alarm) |
| `ANTENNA_GAIN_DBI` | `2` for the supplied antenna; the gain of a larger one if fitted | same |

The asset or room ID is **not** set in the firmware: it is the device's tag in
ChirpStack. One firmware build therefore fits every fridge with the same band.

**4. Put in the keys.** From the project folder, with the three values from
8.3:

```bash
python hardware/lorawan_node/make_secrets.py \
    --dev-eui  <Device EUI> \
    --app-key  <Application key> \
    --nwk-key  <Network key>
```

It writes `hardware/lorawan_node/secrets.h` (git-ignored) and prints nothing
but the path, so the keys do not end up on screen or in a terminal log. Copy
the values from ChirpStack with its copy button, as shown (most significant
byte first). Paste the Application key as `--app-key` and the Network key as
`--nwk-key`: swapping them is the usual reason a node never joins.

**5. Upload**, open *Tools → Serial Monitor* at **115200** baud, and press the
board's **RST** button. You should see:

```
=== ColdProof SA coldproof-lorawan-2.0.0 | fridge probe node ===
[PROBE] 4.87 C  mains on  (seq 0)
[LORA] Joining ...
[LORA] Joined.
[LORA] Sent 1 readings (seq 0, 20 bytes, DR5) and acknowledged. 0 waiting.
```

and in ChirpStack, on the device's **LoRaWAN frames** tab, a *JoinRequest*,
a *JoinAccept*, then *ConfirmedDataUp* every 5 minutes; on **Events**, an *up*
event whose *object* shows the temperatures.

**6. Delete `secrets.h`** from the laptop once the node is flashed and joined
(the keys stay in ChirpStack), or keep the laptop encrypted. Never commit it.

A board flashed without a `secrets.h` builds with placeholder keys and prints
a warning; it can sample and alarm but cannot join.

---

## 10. Run the bridge

The bridge is part of ColdProof (`app/lorawan_bridge.py`); it was installed
with `uv sync --extra app`. On the server, where ChirpStack's broker is on
127.0.0.1, it needs no settings beyond the ingest token already in `.env`:

| Setting in `.env` | Default | When to change |
|---|---|---|
| `COLDPROOF_INGEST_TOKEN` | (none) | Must be set once the service has a token (see `docs/PLATFORM.md`) |
| `COLDPROOF_LORAWAN_MQTT_HOST` | `127.0.0.1` | Only if ChirpStack runs on another machine (then also `_CA` for TLS) |
| `COLDPROOF_LORAWAN_MQTT_PORT` | `1883` (8883 with TLS) | |
| `COLDPROOF_LORAWAN_MQTT_USER`, `_PASSWORD`, `_CA` | (none) | A remote, password-protected broker |
| `COLDPROOF_LORAWAN_TOPIC` | `application/+/device/+/event/up` | Rarely; to listen to one application only |
| `COLDPROOF_BACKEND_URL` | `http://127.0.0.1:8000` | If the service runs elsewhere |

Try it in a terminal first:

```bash
uv run python -m app.lorawan_bridge
```

Each uplink logs a line such as
`asset PHARM-ILR-01: 5 posted, 0 duplicate`. Then run it as a service, next to
the service and the platform (deployment guide C5):

```ini
# /etc/systemd/system/coldproof-lorawan.service
[Unit]
Description=ColdProof SA LoRaWAN bridge
After=network-online.target docker.service coldproof-service.service

[Service]
User=coldproof
WorkingDirectory=/opt/coldproof
ExecStart=/home/coldproof/.local/bin/uv run python -m app.lorawan_bridge
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

`sudo systemctl enable --now coldproof-lorawan`. On Windows, NSSM: application
`uv.exe`, arguments `run python -m app.lorawan_bridge`, start-up directory the
project folder.

**What the bridge does for you:**

* Places each reading on the time it was **measured**, from the uplink's
  reception time and the batch's age, not on the time it arrived. Backlog
  readings sent after an outage land where they belong.
* Stores each reading once, even when a batch is resent after a lost
  acknowledgement.
* If the ColdProof service is down, restarting, or refusing the token, it
  **holds** the uplink and retries (5 s, then up to every 60 s), and the broker
  keeps later uplinks queued for it (on disk, for days). Nothing is dropped.
* Refuses, with a reason in the log, an uplink it cannot place: a device with
  no tag and no name, a fridge node tagged as a room, a garbled payload.
* An uplink for an asset or room that is not registered on the platform is
  refused by the service with a log line, and the bridge moves on.

---

## 11. Test it end to end

For each node, after it is installed (these replace the Wi-Fi bench test in
the deployment guide, E1):

| # | Do | Pass when |
|---|---|---|
| 1 | Power the node | It joins within a few minutes; **Cold Chain Monitor** shows the appliance (or the room on *Room sensors*) with origin **hardware** |
| 2 | Hold the probe in your hand for two minutes | The reading rises; with the probe still warm after two out-of-band readings, the **buzzer beeps** three times every 30 s and the LED flashes |
| 3 | Press **PRG** | The buzzer stops for 30 minutes; the LED keeps flashing until the temperature is back in band |
| 4 | Unplug the mains-sense adapter | Within seconds, an uplink (not waiting for the 5 minutes); the platform shows mains **off** |
| 5 | Unplug the node's USB adapter | It carries on from the battery; readings keep arriving |
| 6 | Unplug the **gateway** for 15 minutes, then plug it back | During: the Serial Monitor shows `No acknowledgement ... Kept for resending`. After: the 15 minutes of readings arrive, at their own times (no gap on the chart) |
| 7 | Stop the ColdProof service for 10 minutes, then start it | The bridge logs `holding the uplink and retrying`; afterwards the readings from the gap appear, each once |
| 8 | Reboot the node (RST) | It rejoins and carries on; no duplicate or out-of-order readings |
| 9 | Unplug the probe cable | After two minutes, a long beep every 30 s (probe fault); the platform shows the node reporting but no temperature |

Write the results on the commissioning record (deployment guide, Appendix 2):
also the RSSI and SNR from the device's *LoRaWAN frames* tab, and the DevEUI.

Then carry on with the rest of commissioning in the deployment guide (accuracy
check, mapping, the controlled power cut, the parallel run). The **controlled
power cut** (E4) is where LoRaWAN shows its worth: the readings keep flowing
throughout, with the gateway and server on the UPS.

---

## 12. Day-to-day operation

**Health at a glance.** In ChirpStack, *Gateways* shows each gateway's *last
seen* (it should be under a minute) and *Devices* each node's last uplink
(under 5 minutes). On the platform, a node that stops reporting shows *stale*
exactly as before.

**Add a node.** Register the appliance on the platform, add the device in
ChirpStack with its tag (8.3), make its `secrets.h`, flash, test (11).

**Replace a failed node.** Flash the spare with the **failed node's** keys
(its DevEUI and keys are still in ChirpStack) or, cleaner, give the spare its
own device entry with the same `asset_id` tag and delete the old one. The
platform sees the same asset either way.

**Revoke a lost or stolen node.** Delete its device in ChirpStack. It can no
longer join or send.

**Battery.** A node that drops out soon after the mains fails has a worn
battery. Replace LiPos every 2–3 years.

**Firmware updates.** Flash over USB with the same `config.h` and `secrets.h`.
There is no over-the-air update, deliberately: it keeps the nodes simple and
their firmware under the technician's hand.

**Backups.** Back up ChirpStack's database with the nightly backup:

```bash
docker compose -f deploy/lorawan/docker-compose.yml exec -T postgres \
    pg_dump -U chirpstack chirpstack | gzip > backup/chirpstack-$(date +%F).sql.gz
```

It holds the devices and their keys. Losing it means re-registering and
re-flashing every node. Store it like `.env`: encrypted, offline copy monthly.

**ChirpStack updates.** Every few months:
`docker compose --env-file lorawan.env pull && docker compose --env-file lorawan.env up -d`,
after a backup, on a quiet day.

---

## 13. Radio regulations

**The band.** South Africa's radio frequency spectrum regulations (ICASA,
Annexure B to the 2021 regulations, Government Gazette 45690, Notice 737)
allow 863–870 MHz for non-specific short-range devices at up to 25 mW
e.r.p., under the technical standard SANS 300 220 (the same as European
ETSI EN 300 220), following CEPT recommendation 70-03. LoRaWAN's **EU868**
channel plan fits these rules, and it is the plan used in South Africa.
Do not use AS923, US915 or the 433 MHz band.

**Built into the system:**

* **Duty cycle.** Each node may transmit at most 1% of the time in each
  sub-band. The firmware switches on RadioLib's duty-cycle enforcement (it is
  off by default in the library), so a node waits rather than exceed it, even
  while catching up after an outage.
* **Power.** Transmit power is set to 16 dBm EIRP minus the antenna gain
  (`ANTENNA_GAIN_DBI` in `config.h`). Fitting a bigger antenna without
  changing that setting would exceed the limit.
* **Channels.** ChirpStack is configured for EU868 only (`chirpstack.toml`),
  and ADR lowers each node's power and airtime when its signal allows.

**What the hospital and the supplier must still do.**

* **Type approval.** Radio equipment sold or supplied in South Africa needs
  ICASA type approval: the **gateway** (buy a model whose supplier can show
  the ICASA certificate) and the **node** as a product. For a pilot built and
  operated by the project itself, ask ICASA about *provisional* type approval
  for trials. See the deployment guide, G4.
* No licence is needed to operate short-range devices within these limits.

---

## 14. Security

| Threat | How it is handled |
|---|---|
| Someone forges readings over the air | Every uplink is signed and encrypted with the node's own keys (AES-128, LoRaWAN 1.1); ChirpStack drops anything that does not verify, and replayed frames are refused by their frame counter |
| A node's keys leak | Keys are per node, so one leaked node is revoked (delete it in ChirpStack) without touching any other. Keys never go into git (`secrets.h` is ignored) and the helper never prints them |
| Someone on the hospital network reaches ChirpStack | Only UDP 1700 (the gateway's packets, which are themselves encrypted end to end) is open to the network, ideally only from the gateway's address. The console and the broker listen on the server only |
| Default passwords | The stack will not start without its own two secrets in `lorawan.env`; the console's `admin` password is changed at first sign-in; the gateway's own admin password is changed at installation |
| The bridge is pointed at a remote broker in clear text | It refuses, unless TLS with a CA is configured or `--allow-plaintext-lan` is passed deliberately |
| The ingest path | Unchanged: the bridge holds only the narrow ingest token, which can post readings and nothing else |

---

## 15. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Gateway shows *Never seen* in ChirpStack | Gateway not in packet-forwarder mode, wrong server address or port, firewall blocking UDP 1700, or the Gateway EUI typed wrong. `docker compose logs chirpstack-gateway-bridge` shows packets arriving from it |
| `[LORA] Radio not found` | Wrong board selected (must be *Heltec WiFi LoRa 32(V3)*), or a V2 board |
| `[LORA] Join failed (-1116)` repeatedly, nothing in ChirpStack | The gateway does not hear the node: antenna, distance, metal box, or the gateway is offline. Check the gateway's *LoRaWAN frames* tab for any traffic |
| JoinRequest visible in ChirpStack, but no JoinAccept | Keys swapped or wrong (Application key vs Network key), wrong DevEUI, or the device profile is not **LoRaWAN 1.1.0** |
| Joined once, then never again after a re-flash | The device's join nonces: in ChirpStack, open the device and use its *Flush OTAA device nonces* action, then reset the node. (Using *Erase all flash* when re-flashing causes this) |
| Uplinks in ChirpStack, nothing on the platform | Is the bridge running? Its log says why: a missing `asset_id`/`room_id` tag, the asset not registered on the platform (service refuses it), or the ingest token |
| Bridge logs `Not JSON` | `chirpstack.toml` has lost `json=true`; restore it from the repository |
| Bridge logs `holding the uplink and retrying` | The ColdProof service is down or refuses the token (401/403). Fix it; the held readings follow |
| Readings arrive in bursts with `(backlog)` | The node lost contact for a while and is catching up. Normal after an outage; if it happens often, the signal is marginal (section 4) |
| `[QUEUE] Full: the oldest batch was dropped` | The node could not deliver for more than 24 hours. Restore the gateway or server; consider a second gateway |
| `[PROBE] TMP117 did not answer` | SDA/SCL swapped (SDA is GPIO 41), ADD0 not grounded, cable too long (keep under 2 m) |
| Card shows origin `bench` | The device has a `probe_origin=bench` tag. Remove it when the node goes into service |
| Buzzer silent during an alarm | A passive buzzer was fitted (it needs an active one), wrong polarity, or it was silenced with PRG within the last 30 minutes |

---

## 16. Reference: payload format

For whoever maintains the firmware or the bridge. Version 1, big-endian.
fPort **1** = fridge probe node, fPort **2** = room sensor.

| Bytes | Field | Notes |
|---|---|---|
| 0 | version | `1` |
| 1 | flags | 0x01 mains mask present · 0x02 local alarm sounding · 0x04 outside-air reading present · 0x08 probe fault · 0x10 backlog (resent after an outage) |
| 2 | sensor | 0 none · 1 tmp117 · 2 dht22 · 3 ds18b20 · 4 sht4x |
| 3 | n | samples in this batch, 1–12, oldest first |
| 4–5 | boot id | random at each start; with the sequence it identifies a sample |
| 6–9 | first sequence | sequence number of the oldest sample |
| 10–13 | age (s) | seconds from the newest sample to the moment of sending |
| 14–15 | interval (s) | seconds between samples |
| 16… | temperatures | n × int16, hundredths of °C; −32768 = no reading |
| next 2 | mains mask | if flag 0x01: bit i = mains on at sample i |
| next 2 | outside air | if flag 0x04: int16 hundredths of °C, at the newest sample |

At most 44 bytes, inside the 51-byte limit of the slowest EU868 data rate.
The node has no clock: the bridge dates each sample as *reception time − age −
(n − 1 − i) × interval*.

Three implementations must agree, and the test suite checks they do on
hundreds of random batches: `src/coldproof_sa/lib/lorawan_payload.py` (the
reference, used by the bridge), `hardware/lorawan_node/payload.h` (the node)
and `deploy/lorawan/codec/coldproof_codec.js` (the ChirpStack console).

---

## Sources

* ICASA, Radio Frequency Spectrum Regulations, Annexure B (2021), Government Gazette 45690, Notice 737
* LoRa Alliance, *RP002-1.0.3 LoRaWAN Regional Parameters*, EU863-870
* ChirpStack v4 documentation: [chirpstack.io](https://www.chirpstack.io/docs/) and [chirpstack-docker](https://github.com/chirpstack/chirpstack-docker)
* RadioLib LoRaWAN: [github.com/jgromes/RadioLib](https://github.com/jgromes/RadioLib)
* Heltec WiFi LoRa 32 (V3): [heltec.org](https://heltec.org/project/wifi-lora-32-v3/)
