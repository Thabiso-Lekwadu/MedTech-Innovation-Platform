# Setting up ColdProof SA at a hospital

From an empty store room to a working, monitored cold chain: which sensors to
buy, how to build and connect them, how to install and configure the system for
one hospital, how to commission and run it, and what it takes to have it
verified and certified.

**Who this is for:** the person setting the system up (an IT technician,
clinical engineer or project lead) and the hospital's pharmacist or EPI
coordinator who will own it. You need a laptop, a soldering iron or a set of
pre-wired modules, and administrator access to one computer that can stay on.

**What you end up with:** every vaccine fridge, freezer and blood fridge in the
hospital reporting its temperature every minute; a room sensor in each cold-chain
room measuring the air and the mains power; a signed-in platform on the
hospital network showing which appliances are at risk, how long each one has if
the power fails, and what to do; and a tamper-evident audit trail of who did
what.

> **Read this first: what this is and is not.** ColdProof SA is a working
> prototype. It has not been certified by any regulator, and its probe node is
> not WHO PQS prequalified. Until it is (Part G), run it **alongside** the
> monitoring the National Department of Health requires (a WHO-approved
> continuous temperature recorder in every vaccine fridge, and the twice-daily
> temperature chart), never instead of it. It can tell you sooner and better
> what is happening; it may not yet be the record that decides whether stock is
> discarded.

---

## Contents

- **Part A. Plan:** site survey, the bill of materials, the network design
- **Part B. Build the sensors:** the fridge probe node, the room sensor,
  flashing the firmware
- **Part C. Install the server:** the computer, ColdProof, the MQTT broker,
  HTTPS, running it as services
- **Part D. Configure it for your hospital:** reference place, users, room
  sensors, appliances, stock
- **Part E. Commission:** bench test, accuracy check, mapping, a controlled
  power-cut test, alarm test, parallel run, go-live checklist
- **Part F. Operate:** daily to annual maintenance, monitoring the system
  itself, backups, updates, incidents
- **Part G. Verification, validation and certification:** which bodies, in
  what order, and the evidence each one wants
- **Appendices:** naming convention, commissioning record, troubleshooting

---

# Part A. Plan

## A1. Site survey (half a day)

Walk the hospital with the pharmacist and the EPI coordinator and fill in one
row per appliance and one per room. You will use this table for everything
that follows.

| Record | Why it matters |
|---|---|
| Every appliance holding vaccines, blood or other temperature-sensitive medicines: type (ice-lined, domestic, blood bank, freezer, cold room), make and model, WHO PQS code if it has one, room | Becomes the appliance register (Part D). The type sets the starting thermal model |
| What each one holds, and its required range (2–8 °C vaccines, 2–6 °C red cells, −25 to −15 °C freezers) | Sets the alarm band |
| Each room: name, approximate size, air-conditioned or not, sun-facing walls | One room sensor per room (A2) |
| Which socket and circuit each appliance is on; which circuits are on the generator or a UPS | A mains-power signal is only meaningful for appliances on that circuit. Fridges on a different circuit need their own signal |
| Wi-Fi signal strength at each appliance (use a phone app) | A node needs a usable signal (better than −75 dBm). Plan access points or a dedicated router where it is weak |
| Where the server can live: a locked room with a UPS and a network point | The server, the broker and the Wi-Fi must ride through a power cut, or the readings during the cut stall in the nodes' buffers |
| Who will be an Administrator, who a Manager (pharmacist, EPI coordinator, nursing manager), who a Clinical User | Accounts and roles (Part D) |

## A2. Bill of materials

**Per fridge or freezer: one probe node**

| Item | Choose | Notes |
|---|---|---|
| Microcontroller | An ESP32 board **with a built-in LiPo charger** (for example LOLIN D32, FireBeetle ESP32, Adafruit HUZZAH32 Feather), or an ESP32-DevKitC plus a separate charger/boost module | The node must keep sampling through a power cut. A board with a charger switches to its battery automatically when USB power drops |
| Battery | 3.7 V LiPo, 2,000–3,000 mAh, with protection circuit | An ESP32 on Wi-Fi draws roughly 100–150 mA, so 2,000 mAh is about half a day. Size it for your longest expected outage, and see A3 for what else must stay powered |
| Temperature probe | **TMP117** breakout (±0.1 °C, −55 to 150 °C, I²C), sealed against condensation (potted or in heat-shrink), on a 1–2 m shielded 4-core cable | The part to use for anything that may become evidence. A **DHT22/AM2302** (±0.5 °C) is acceptable for development and demonstration only. Ultra-cold freezers (−70 °C) are below the TMP117's range and need a PT100/thermocouple interface, which this firmware does not yet have |
| Probe buffer | A 30–60 mL sealed vial or bottle of 50:50 propylene glycol and water, with the probe tip inside | A buffered probe follows the temperature of the **product**, not every gust of air when the door opens. This is how vaccine fridge probes are normally fitted |
| Mains-sense input | A second **NRCS-approved** 5 V USB adapter plugged into the appliance's own socket, its 5 V wired through a 10 kΩ / 20 kΩ divider (5 V to 3.3 V) to a GPIO; or a mains optocoupler module | Tells the system the moment cooling power is lost. Optional for a fridge if its room sensor's socket is on the same circuit |
| Power | One **NRCS-approved** 5 V USB adapter for the node | Never a mains-side component you build yourself |
| Enclosure | Small ABS box, IP54 or better, mounted on the outside of the cabinet | Label it with the asset ID |
| Cable entry | A flat section of cable or a thin flat ribbon where it passes the door seal, on the hinge side | A cable that holds the door gasket open warms the fridge and condenses water on the probe |

**Per room: one room sensor**

The same ESP32 board and battery, one TMP117 (or DHT22 for development) hanging
in free air about 1.2 m above the floor, away from windows, doors and the
fridges' warm exhaust grilles, and a mains-sense input on a socket of the
circuit that feeds the fridges. It is built exactly like a probe node and
flashed in room mode (B3).

**For the installation as a whole**

| Item | Notes |
|---|---|
| Server: a small PC or mini-PC, 8 GB RAM, SSD, wired network | Windows 11 or Ubuntu 24.04 LTS. It runs the service, the platform, the MQTT broker and the bridge |
| UPS for the server, the network switch and the Wi-Fi access points or router | Readings during a power cut are the ones that matter most. If the Wi-Fi dies with the mains, the nodes buffer 256 readings (about 4 hours at one a minute) and then start overwriting the oldest |
| A dedicated 2.4 GHz Wi-Fi network (SSID) for the nodes, or a 4G router where hospital Wi-Fi is not allowed | ESP32 is 2.4 GHz only |
| A **reference thermometer with a SANAS-accredited calibration certificate** (ISO/IEC 17025), with a probe that fits the glycol vial | For the accuracy checks in Part E and F. It is what makes every probe reading traceable |
| Spare probe node and spare probe | So a failed node is swapped in minutes, not ordered |

## A3. How the parts connect

```
 fridge probe nodes ─┐                     the server (on a UPS, hospital LAN)
 room sensors ───────┤  Wi-Fi, MQTT over   ┌──────────────────────────────────────┐
                     └─ TLS (port 8883) ──►│ Mosquitto broker  (per-node password,│
                                           │                    topic ACLs)       │
                                           │      │                               │
                                           │      ▼                               │
                                           │ MQTT bridge (app/mqtt_bridge.py)     │
                                           │      │  ingest token                 │
                                           │      ▼                               │
                                           │ ColdProof service  127.0.0.1:8000    │
                                           │      ▲  service token                │
                                           │ Platform (web/)    127.0.0.1:8080    │
                                           │      ▲                               │
                                           │ HTTPS reverse proxy (Caddy), :443    │
                                           └──────┼───────────────────────────────┘
                                                  │
                                    staff browsers on the hospital network
```

* Nodes talk **only** to the broker, with their own username and password, and
  may only publish to their own topic.
* The service and the platform listen only on the server itself (127.0.0.1).
  People reach the platform through the HTTPS proxy.
* Nothing needs to be reachable from the internet. The weather provider is
  called outbound only, and is optional once room sensors are fitted.

---

# Part B. Build the sensors

## B1. The fridge probe node

**Wiring** (ESP32 GPIO numbers as used by the firmware):

| From | To | Notes |
|---|---|---|
| TMP117 VCC | 3V3 | |
| TMP117 GND | GND | |
| TMP117 SDA | GPIO 21 | |
| TMP117 SCL | GPIO 22 | |
| TMP117 ADD0 | GND | I²C address 0x48 |
| DHT22 data (development alternative) | GPIO 15 | Plus a 10 kΩ pull-up to 3V3 if your module has none |
| Outside probe (optional, DHT22) data | GPIO 4 | Only if the node also measures the air outside the cabinet and there is no room sensor |
| Mains-sense divider midpoint | GPIO 27 | 5 V from the sense adapter → 10 kΩ → GPIO 27 → 20 kΩ → GND. GND of the sense adapter joined to the ESP32's GND |
| LiPo | Battery connector | |
| Node USB adapter | USB | Into any socket, preferably one on a UPS |

**Assembly**

1. Seal the TMP117 board: pot it in epoxy or shrink adhesive-lined heat-shrink
   over it, leaving only the cable. Test it reads room temperature before
   sealing.
2. Push the sealed probe into the glycol vial so the sensor sits in the middle
   of the liquid. Close and tape the vial.
3. Stand the vial on the **middle shelf**, in the centre, among the stock, not
   touching the walls or the evaporator plate. If the appliance has been
   temperature-mapped (E3), put it at the location the mapping identified.
4. Route the cable out through the door seal on the hinge side, at a flat
   section. Close the door on a sheet of paper at that point: if the paper
   pulls out easily, the seal is not closing and the cable must be moved.
5. Mount the enclosure on the outside of the cabinet, label it with the asset
   ID, connect the battery, and plug in the node's adapter.
6. Plug the mains-sense adapter into **the appliance's own socket** (a double
   adapter if necessary), so it loses power exactly when the appliance does.

## B2. The room sensor

The same board and battery. Hang the TMP117 (no glycol: it should follow the
air) on its cable about 1.2 m up, away from direct sun, doors, windows,
air-conditioner outlets and the back of any fridge. Plug its mains-sense
adapter into a socket on the circuit that feeds the fridges.

## B3. Flash the firmware

The firmware is `hardware/esp32_coldproof/esp32_coldproof.ino`.

1. Install the Arduino IDE (or `arduino-cli`), the **esp32** board package from
   Espressif, and the libraries **PubSubClient**, **DHT sensor library for
   ESPx** and **ArduinoJson**. Board: *ESP32 Dev Module* (or your board).
2. Copy `secrets.example.h` to **`secrets.h`** in the same folder and fill in
   the Wi-Fi network, the broker address, and **this node's own** MQTT username
   and password (C3). `secrets.h` is git-ignored and must never be committed.
3. Copy `ca_cert.example.h` to **`ca_cert.h`** and paste in the certificate of
   the authority that signed the broker's certificate (C3). Without it the node
   encrypts its traffic but cannot tell your broker from an impostor; that is
   acceptable on the bench only.
4. Set the options at the top of the sketch:

| Setting | Fridge probe node | Room sensor |
|---|---|---|
| `ASSET_ID` | The appliance's asset ID, exactly as registered (D4) | (not used) |
| `SENSOR_MODEL` | `"tmp117"` (or `"dht22"` for development) | same |
| `PROBE_TMP117` | `1` for a TMP117, `0` for a DHT22 | same |
| `SIMULATED_NODE` | **`0`** for a real board. `1` tags every reading as simulated, and it can then never count as evidence | `0` |
| `AMBIENT_PROBE` | `1` only if this node has an outside probe and the room has no room sensor | `0` |
| `MAINS_SENSE_PIN` | `27` if the mains-sense input is fitted, else `-1` | `27` |
| `NODE_ROLE_ROOM` | `0` | **`1`** |
| `ROOM_ID` | (not used) | The room sensor's ID, exactly as registered (D3) |

5. Upload, open the Serial Monitor at 115200 baud and check:
   `[WIFI] Connected`, `[TIME] Synced`, `[MQTT] ... connected.`, then one
   `[PROBE] 4.87 C ...` line a minute and `[MQTT] Published seq ...`.

`SENSOR_MODEL` must name the part that is actually fitted: the service believes
it when deciding what a reading may certify (a probe that cannot read below
zero is never allowed to certify "no freeze excursion").

---

# Part C. Install the server

## C1. The computer

Install Windows 11 or Ubuntu 24.04 LTS, give it a fixed address on the hospital
network (or a DHCP reservation) and a name such as `coldproof.hospital.local` in
the hospital DNS, connect it to the UPS, and set it to start automatically when
power returns (a BIOS setting on most PCs). Turn on full-disk encryption
(BitLocker or LUKS): the server holds staff accounts and the audit trail.

## C2. Install ColdProof SA

Install [uv](https://docs.astral.sh/uv/) and git, then:

```powershell
git clone https://github.com/Thabiso-Lekwadu/MedTech-Innovation-Platform.git coldproof
cd coldproof
uv sync --extra app --extra web
copy .env.template .env               # Linux: cp .env.template .env
uv run python web/init_platform.py    # generates the five platform keys in .env
uv run python web/manage.py migrate
uv run python web/manage.py create_platform_user <your-name> --role Administrator
uv run coldproof-build --facilities   # the national facility register, so you can find your hospital
```

Then fill in the rest of `.env` (every setting is explained in
`docs/CONFIGURATION.md`):

| Setting | For a hospital |
|---|---|
| `COLDPROOF_ORG_NAME`, `COLDPROOF_INFO_OFFICER_NAME`, `_EMAIL`, `_PHONE` | The hospital (or its provincial department) and its registered Information Officer. Shown on the POPIA notice |
| `COLDPROOF_SIGNING_KEY`, `COLDPROOF_SALT` | Only if the hospital dispatches consignments. Make the key with `uv run coldproof-build --keygen --facility <FACILITY-ID>` |
| `COLDPROOF_MQTT_HOST`, `_PORT` (8883), `_USER`, `_PASSWORD`, `_CA` | The bridge's own broker account (C3) and the CA file |
| `OPENWEATHERMAP_API_KEY` | Optional. Without it the free Open-Meteo is used. Weather is only the fallback once room sensors report |
| `COLDPROOF_WEB_HOSTS`, `COLDPROOF_WEB_HTTPS=1`, `COLDPROOF_WEB_TRUST_PROXY=1` | Once the HTTPS proxy is in place (C4) |

**Keep a copy of `.env` offline** (an encrypted USB stick in the pharmacy safe).
Losing `COLDPROOF_AUDIT_KEY` or `COLDPROOF_FIELD_KEY` cannot be undone: the
audit trail stops verifying and every authenticator has to be re-enrolled.

## C3. The MQTT broker (Mosquitto)

Install Mosquitto (`sudo apt install mosquitto mosquitto-clients`, or the
Windows installer from mosquitto.org).

**1. Certificates.** For a broker that only the hospital network reaches, make
a small private certificate authority:

```bash
mkdir -p certs && cd certs
openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -keyout ca.key -out ca.crt -subj "/CN=Hospital ColdProof CA"
openssl req -newkey rsa:2048 -nodes -keyout server.key -out server.csr -subj "/CN=coldproof.hospital.local"
printf "subjectAltName=DNS:coldproof.hospital.local,IP:10.0.0.20\n" > san.ext   # your server's name and address
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 825 -out server.crt -extfile san.ext
```

`ca.crt` goes into every node's `ca_cert.h` and into `COLDPROOF_MQTT_CA`. Keep
`ca.key` offline.

**2. One account per node, plus one for the bridge:**

```bash
sudo mosquitto_passwd -c /etc/mosquitto/passwd coldproof-bridge
sudo mosquitto_passwd /etc/mosquitto/passwd probe-PHARM-ILR-01
sudo mosquitto_passwd /etc/mosquitto/passwd room-PHARM-VACC-ROOM
```

**3. Each account may only publish to its own topic** (`/etc/mosquitto/acl`):

```
user coldproof-bridge
topic read coldproof/#

user probe-PHARM-ILR-01
topic write coldproof/PHARM-ILR-01/#
topic read coldproof/PHARM-ILR-01/cmd

user room-PHARM-VACC-ROOM
topic write coldproof/room/PHARM-VACC-ROOM/#
```

**4. The listener** (`/etc/mosquitto/conf.d/coldproof.conf`):

```
listener 8883
cafile /etc/mosquitto/certs/ca.crt
certfile /etc/mosquitto/certs/server.crt
keyfile /etc/mosquitto/certs/server.key
allow_anonymous false
password_file /etc/mosquitto/passwd
acl_file /etc/mosquitto/acl
```

Restart Mosquitto. A node that is lost or stolen is revoked by deleting its line
from the password file, without touching any other node.

The bridge refuses public test brokers (test.mosquitto.org and the like) unless
told `--insecure-demo`: anything on a public broker can be read and forged by
anyone.

## C4. HTTPS for the platform

The platform listens only on the server itself. Put [Caddy](https://caddyserver.com)
in front of it:

```
coldproof.hospital.local {
    tls internal
    reverse_proxy 127.0.0.1:8080
}
```

`tls internal` makes Caddy its own certificate authority. Install Caddy's root
certificate on the hospital's computers (or use a certificate from the
hospital's own CA instead). Then set in `.env`:

```
COLDPROOF_WEB_HOSTS=coldproof.hospital.local
COLDPROOF_WEB_HTTPS=1
COLDPROOF_WEB_TRUST_PROXY=1
```

## C5. Run everything as services

Four processes must start with the computer and restart if they stop:

| Process | Command (from the project folder) |
|---|---|
| The service | `uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000` |
| The platform | `uv run python web/serve.py` |
| The MQTT bridge | `uv run python -m app.mqtt_bridge` (reads the broker settings from `.env`) |
| Mosquitto and Caddy | Their own installers register them as services |

**Ubuntu (systemd)**, one unit per process, for example
`/etc/systemd/system/coldproof-service.service`:

```ini
[Unit]
Description=ColdProof SA service
After=network-online.target

[Service]
User=coldproof
WorkingDirectory=/opt/coldproof
ExecStart=/home/coldproof/.local/bin/uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Copy it for `coldproof-platform` and `coldproof-bridge` with their commands,
then `sudo systemctl enable --now coldproof-service coldproof-platform coldproof-bridge`.

**Windows**: use [NSSM](https://nssm.cc) to register each command as a service
(`nssm install ColdProofService`, application `uv.exe`, arguments
`run uvicorn app.backend:app --host 127.0.0.1 --port 8000`, start-up directory
the project folder), or a Task Scheduler task "At startup" with "restart on
failure".

**Check:** open `https://coldproof.hospital.local`, sign in, set up the
authenticator app, and open **System**: every platform key should say *set*.

---

# Part D. Configure it for your hospital

## D1. The reference place

Sign in as the Administrator, open **System** and set the **reference place**
to the hospital (search by name). From then on this installation monitors that
facility only. If the hospital is missing from the search, run
`uv run coldproof-build --facilities` again while online.

## D2. Users and roles

On **Users**, create an account for each person with the role they need:

| Role | Typically | Can |
|---|---|---|
| Administrator | IT technician, project lead | Users, settings, the audit trail, everything below |
| Manager | Pharmacist, EPI coordinator, nursing manager | Register appliances and room sensors, approve and sign actions, run simulations, dispatch |
| Clinical User | Nurses who use the fridges | See the monitor, record stock in and out, request actions |

Each person receives a one-time password, changes it at first sign-in and sets
up an authenticator app (Managers and Administrators). Managers confirm their
training the first time they open the Simulator and Dispatch. The training
manuals are in `docs/training/`.

## D3. Room sensors

On **Cold Chain Monitor → Register**, under **Room sensors**, register one per
room (ID, room name, probe). Use the same ID as `ROOM_ID` on the node. Within a
minute of the node starting, the table shows its latest air temperature and
mains state.

## D4. Appliances

On **Cold Chain Monitor → Register**, register every appliance from the site
survey. The asset ID must match `ASSET_ID` on its probe node.

| Field | What to enter |
|---|---|
| Asset ID | See Appendix 1 for a naming convention. Letters, digits, dot, dash |
| Type | `ice_lined_refrigerator`, `domestic_refrigerator`, `blood_bank_refrigerator`, `freezer`, `cold_room` or `cooler_box` |
| Products | Everything it is commissioned to hold |
| Alarm band | The appliance's own commissioned band. The tighter of this and the product label governs |
| Decay constant *k* | The starting guess. Ice-lined: about 0.3/h. Domestic upright, full, good seal: 0.5–0.8/h. Domestic, near-empty or worn seal: 1.2–2.5/h. Blood bank, forced air: about 0.45/h. The twin replaces it with this fridge's own value after its first real warming episode |
| Latent reserve | The starting guess. WHO PQS ice-lined: 18–24 h at 43 °C. Domestic with nothing frozen in it: 0. Water bottles in the empty space: 2–4 h. Learned from power cuts once a mains-power signal is fitted |
| Probe fitted | `tmp117` (or what is actually fitted) |
| Room sensor | The room's sensor ID. Leave empty if the hospital has only one |

## D5. Stock

Record what is in each appliance under **Stock in and out**: product, quantity,
lot and expiry. Stock is what makes a risk into a number of doses.

---

# Part E. Commission: from installed to a working prototype

Do these in order and keep the records (Appendix 2). Together they are the
evidence that the installation works, and the start of the evidence a
regulator will ask for (Part G).

## E1. Bench test each node (day 1)

With the node on the bench, before it goes into a fridge:

1. It connects (Serial Monitor) and its card appears on the **Cold Chain
   Monitor** with origin **hardware**, not simulated.
2. Hold the probe in your hand: the reading rises within a minute.
3. Unplug its mains-sense adapter: the room sensor's or the node's mains state
   changes to *off* on the platform within seconds.
4. Switch off the Wi-Fi for ten minutes, then on: the readings from the gap
   arrive, at their own times, not at the time they were delivered.

## E2. Accuracy check against the reference thermometer

Following WHO TRS 961 Annex 9, Supplement 10 ("Checking the accuracy of
temperature control and monitoring devices"):

1. Put the probe and the reference thermometer's probe side by side in the same
   glycol vial, in a stable fridge. Wait 30 minutes after the readings settle.
2. Record both readings five times, a minute apart. Repeat in a 0 °C ice-water
   slush (crushed ice topped up with water, stirred).
3. **Pass:** the mean difference at each point is within **±0.5 °C** (the WHO
   PQS requirement for monitoring devices across 2–8 °C; a TMP117 should be
   within ±0.2 °C). A probe that fails is replaced, not adjusted.

## E3. Temperature mapping (cold rooms and large fridges)

A walk-in cold room or a large pharmaceutical fridge has warm and cold spots.
Map it once, following WHO TRS 961 Annex 9, Supplement 8 ("Temperature mapping
of storage areas"): spread calibrated loggers through the space (corners, near
the door, near the evaporator, centre, top and bottom shelves), record for at
least 24–72 hours with the door used normally, and put the ColdProof probe where
the mapping shows the product is most at risk. Small vaccine fridges are not
usually mapped; their probe goes on the middle shelf, centre.

## E4. A controlled power cut (the best single test)

This tests the alarm, the people and the twin at once, and gives the twin its
first **real** measurement.

1. Move the stock to another fridge. Fill the space with water bottles so the
   thermal load is realistic. **Never do this with vaccines inside.**
2. Switch the fridge off at the wall. The mains-sense input records the moment.
3. Watch the platform: the card goes to *at risk*, shows its minutes of margin,
   and the room's mains state shows *off*.
4. Let it warm until it reaches 8 °C, or for at most four hours, then switch it
   back on and let it recover.
5. On **Digital Twins**, the appliance now shows a real calibration: its own
   decay constant and, if it has a latent reserve, the reserve **measured**
   from power-off to the start of warming. *Checked against reality* reports
   how well the twin predicted this episode **before** learning from it.

Do this once for each type of appliance at least, and for every ice-lined
refrigerator, whose reserve otherwise stays a configured figure.

## E5. Alarm and action test

Open a fridge door for ten minutes (stock removed or protected). Check that the
monitor shows the excursion, that a Clinical User can raise an action request,
and that a Manager can approve and sign it. Check the audit trail records each
step.

## E6. System checks

1. **Validation** tab: run the validation suite. Every check should pass or say
   plainly why it is skipped.
2. **Audit Trail** → *Check the chain*: intact.
3. Make a backup and restore it on another computer (F3). A backup nobody has
   restored is a hope, not a backup.

## E7. Parallel run (four weeks)

Run ColdProof alongside the existing NDoH-required monitoring: the WHO-approved
continuous temperature recorder in each vaccine fridge and the twice-daily
temperature chart. Once a week, compare the two for each fridge. Investigate any
difference of more than 0.5 °C and any excursion one system saw and the other
did not. Keep the comparison; it is the strongest evidence you will have.

## E8. Go-live checklist

- [ ] Every appliance in the site survey is registered and reporting with origin **hardware**
- [ ] Each node delivered at least 99% of its expected readings over the last 7 days
- [ ] Every probe passed its accuracy check (E2); certificates for the reference thermometer are current
- [ ] At least one controlled power cut per appliance type (E4); every ice-lined fridge has a measured reserve
- [ ] Alarm and action test passed (E5)
- [ ] Validation suite run; audit chain intact; backup restored on another machine (E6)
- [ ] Parallel run completed and reviewed (E7)
- [ ] Every user trained; Managers' training confirmations recorded
- [ ] The hospital's cold-chain SOP updated to say what ColdProof is used for and what it is **not** yet used for (it does not replace the required recorder and chart)
- [ ] Information Officer named in `.env`; POPIA steps in `docs/POPIA.md` done
- [ ] Sign-off by the pharmacist in charge and the facility manager

---

# Part F. Operate: maintenance and monitoring

## F1. Schedule

| When | Who | What |
|---|---|---|
| **Every shift** | Clinical users | Look at the monitor. Keep the twice-daily chart and the required recorder as before |
| **Daily** | Pharmacist or EPI coordinator | Any appliance *at risk* or *act now*? Any node not reporting (stale)? Any open action requests? |
| **Weekly** | Manager | **Validation** tab (accuracy, drift); **Breakdown Risk** tab (appliances likely to fail); log every breakdown and repair, which is what the breakdown model learns from |
| **After every power cut** | Manager | **Digital Twins**: did each fridge's reserve and warming rate update? Any *model does not fit* warning (usually a probe that has moved)? |
| **Monthly** | Administrator | *Check the chain* on the Audit Trail; review the trail for refused access and personal-information access; restore a backup to a test machine; check disk space; check node battery health (a node that drops out within minutes of a power cut has a worn battery) |
| **Every 6 months** | Manager + technician | Accuracy check of every probe against the reference thermometer (E2) |
| **Every year** | Administrator | Recalibrate the reference thermometer at a SANAS-accredited laboratory; review users and roles; review POPIA records; apply firmware and software updates; replace LiPo batteries every 2–3 years |
| **When anything changes** | Manager | An appliance moved, replaced or repaired: update its registration. A repaired fridge gets 7 days of readings before its breakdown risk is scored again |

## F2. Monitoring the system itself

| Signal | Where | Means |
|---|---|---|
| A card shows *stale* | Cold Chain Monitor | That node has stopped reporting: power, Wi-Fi, battery or the broker. Its last-will message also marks it offline |
| `/health` | `http://127.0.0.1:8000/health` on the server | The service is up |
| **System** tab | Platform | Which keys and settings are loaded; *Test every key now* checks each provider |
| `logs/platform-errors.log` | Server | Platform errors with tracebacks (never keys or passwords) |
| Service log | The service's console or journal (`journalctl -u coldproof-service`) | Ingest, auto-calibration, model training |
| `uv run python web/manage.py verify_audit` | Server | Exits with status 1 if the audit chain is broken. Schedule it nightly and alert on failure |

## F3. Backups

Back up nightly, keep 30 days on another machine and one copy a month offline:

```bash
sqlite3 data/coldproof.sqlite3 ".backup 'backup/coldproof-$(date +%F).sqlite3'"
sqlite3 data/platform.sqlite3  ".backup 'backup/platform-$(date +%F).sqlite3'"
tar czf backup/models-$(date +%F).tgz data/06_models
```

Use SQLite's `.backup`, not a file copy: the databases run in WAL mode and a
plain copy of a live file can be inconsistent. `.env` and the broker's `ca.key`
are backed up separately and offline, never with the data.

## F4. Updating the software

On a test machine first, then:

```powershell
git pull
uv sync --extra app --extra web
uv run python web/manage.py migrate
```

and restart the three ColdProof services. The service database migrates itself
on start. Read the commit messages for anything that changes behaviour.

## F5. When something goes wrong

| Situation | Do |
|---|---|
| A real excursion | Follow the hospital's cold-chain SOP and the NDoH guidance: quarantine the stock, label it *do not use*, record the excursion and the action, and consult the pharmacist before any decision. The platform's stock view shows each batch's heat and freeze history to inform that decision |
| A node stops reporting | Check power, battery and Wi-Fi; swap in the spare node (same `ASSET_ID`, its own `secrets.h`); record it |
| The server is down | Nodes keep sampling and buffer about 4 hours. Fix the server within that time and nothing is lost; beyond it, the oldest readings are overwritten. The required recorders in each fridge are the backstop |
| A node is lost or stolen | Delete its line from the broker's password file and restart Mosquitto |
| *Model does not fit* on a twin | Usually the probe moved or the room sensor is in the wrong place. Check and refit |
| The audit chain does not verify | Treat it as a security incident: preserve the database and the export, inform the Information Officer, investigate |

---

# Part G. Verification, validation and certification

> This part is a map of the bodies and standards involved, from public sources
> checked in October 2026. It is not legal advice. Before relying on it, confirm
> each point with the authority concerned; requirements and timelines change.

## G1. Three different questions

1. **Does the system work?** Verification and validation: evidence that it does
   what it claims, in the hospital, over time. You produce this yourselves
   (Part E and the records of Part F), and an independent party should check it.
2. **May the hospital rely on it?** That is governed by the rules the hospital
   already follows for storing medicines and vaccines: the NDoH cold-chain
   standard operating procedures, WHO good storage practice, and inspection by
   the Office of Health Standards Compliance.
3. **May the device be sold or supplied?** That is product regulation: radio
   equipment (ICASA), mains-powered electrical equipment (NRCS) and, if it is
   one, medical devices (SAHPRA); and, for use in national immunisation
   programmes, WHO prequalification.

## G2. Is it a medical device? (SAHPRA)

Under the Medicines and Related Substances Act, as amended by Act 14 of 2015, a
medical device includes **software** intended by its manufacturer for purposes
such as diagnosing, preventing, monitoring, treating or alleviating disease or
injury in humans or animals, supporting life, or giving diagnostic information
from specimens. ColdProof SA monitors the **storage** of medicines and blood,
not patients, which on the face of that definition places it outside it.
Borderline cases depend on the intended use the manufacturer claims, so:

* **Ask SAHPRA's medical devices unit for a written determination**, giving the
  intended-use statement exactly as you will market it.
* Keep the intended use to storage monitoring. A claim such as "decides whether
  blood may be transfused" moves the system towards the definition.
* If SAHPRA determines it **is** a medical device: the manufacturer, importer
  and distributor each need an establishment licence (from ZAR 15,000 to 25,200
  to apply, valid five years); an **ISO 13485** quality management system is
  being phased in as a licence requirement between 2025 and 2028; products are
  classified A to D by risk; and product registration is being called up in
  phases that had not been fully published at the time of writing. For software,
  IEC 62304 (software life cycle) and ISO 14971 (risk management) are the usual
  expectations.

## G3. What the hospital must already meet

| Requirement | What it asks, in short | How ColdProof helps, and what it does not replace |
|---|---|---|
| **NDoH standard operating procedures for cold-chain equipment** (vaccination and storage sites) | WHO-approved or WHO-compliant continuous temperature recording in every vaccine fridge and freezer; an alarm on power failure; temperatures recorded morning and afternoon; excursions recorded with the action taken; cold rooms mapped; equipment maintained, validated and calibrated; dedicated power points and backup power | Continuous recording, power-failure alarms, excursion records and calibration records. Until the probe node is WHO-approved (G5), the required WHO-approved recorder stays in every vaccine fridge |
| **WHO TRS 1025, Annex 7: Good storage and distribution practices for medical products** (2020) | The general good storage practice standard | Monitoring and records |
| **WHO TRS 961, Annex 9** (2011) and its **technical supplements**: 6 (temperature and humidity monitoring systems for fixed storage areas), 7 (qualification of temperature-controlled storage areas), 8 (temperature mapping), 10 (checking the accuracy of temperature control and monitoring devices) | How monitoring systems are specified, qualified, mapped and checked | Part E follows supplements 8 and 10; the commissioning record is the qualification evidence |
| **OHSC** inspection against the norms and standards for health establishments | The hospital's compliance, including how medicines are managed | The audit trail, stock records and excursion records are the evidence an inspector asks for |
| **POPIA**, regulated by the **Information Regulator** | A registered Information Officer; lawful, minimal, secure processing of staff personal information; data-subject rights | See `docs/POPIA.md`. The system holds staff accounts and the audit trail, not patient data |
| **Blood fridges** | Hospital blood banks operate under the licensed blood service (SANBS or the Western Cape Blood Service) and the blood regulations of the National Health Act | Consult the blood service before using ColdProof on blood fridges, and keep the blood service's own monitoring requirements |

## G4. Making the device lawful to supply

| Body | What | When |
|---|---|---|
| **ICASA** (Independent Communications Authority of South Africa) | **Type approval** of radio equipment, which includes Wi-Fi (RLAN) devices, before it is sold or offered for sale. Test reports must come from an ICASA-accredited test laboratory; the applicant must be a South African registered entity. Equipment identical to an already-approved unit can take *simplified* type approval; *provisional* type approval (up to 6 months) covers non-commercial trials and demonstration | Before supplying nodes to any hospital other than your own pilot. Check whether your ESP32 module or board already holds approval |
| **NRCS** (National Regulator for Compulsory Specifications) | A **Letter of Authority** for electrical and electronic apparatus under the compulsory specification VC 8055 | Use only LoA-approved USB adapters and chargers. A product that includes its own mains-powered supply needs its own LoA |
| **SANAS** (South African National Accreditation System) | Accredits calibration laboratories to **ISO/IEC 17025** | Calibrate the reference thermometer (and, for evidence-grade installations, the probes) at a SANAS-accredited laboratory, so every reading is traceable to national standards |
| **SAHPRA** | Medical device determination; licensing if it is one (G2) | Before marketing |

## G5. WHO prequalification (PQS E006)

For vaccine cold chains in national immunisation programmes, the recognised
mark of a monitoring device is **WHO PQS prequalification** under category
**E006 (temperature monitoring devices)**. The categories relevant to ColdProof
are **E006/TR03** (programmable remote temperature and event monitoring
systems) and **E006/EM01** (equipment monitoring devices); the 30-day
refrigerator logger already used in many clinics is **E006/TR06**. Each category
has a performance specification and a verification protocol (for example
TR03-VP), against which an independent accredited laboratory tests the device
before WHO lists it. Prequalification is applied for by the manufacturer and
expects a quality management system behind the product.

This is the route that would let a ColdProof node replace the separate required
recorder, and that UNICEF and Gavi-funded procurement look for.

## G6. Independent verification of the software

* **The test suite** (`uv run pytest`, over 900 tests) and the **validation
  suite** (Validation tab) are the developer's own verification. Keep their
  output with each release.
* Ask an **independent party** (a university engineering department, a clinical
  engineering unit, or a consultancy) to repeat the commissioning tests and
  review the records.
* Commission a **penetration test** of the server, broker and platform before
  wider roll-out.
* Run a **pilot evaluation** with the provincial EPI manager: several sites, a
  few months, compared with the existing monitoring. Its report is what a
  province decides on.

## G7. The evidence package

Keep these together; every body above will ask for some of them:

1. Intended-use statement and system description (`docs/PRODUCT_DESCRIPTION.md`, `docs/HOW_IT_WORKS.md`)
2. Risk assessment (ISO 14971 style: hazards, causes, controls, residual risk)
3. Site survey, commissioning records (Appendix 2), mapping reports, controlled power-cut results
4. Calibration certificates (SANAS-accredited) and accuracy-check records
5. Parallel-run comparison
6. Validation-suite reports and test-suite results for the release in use
7. Audit-trail export and chain verification
8. Security: configuration, penetration-test report, key management
9. POPIA records
10. SOPs and training records
11. Regulatory correspondence: SAHPRA determination, ICASA and NRCS certificates, PQS dossier

## G8. A sensible order

1. **Pilot** at one hospital under this guide, with the required monitoring
   kept in place, using ICASA provisional type approval if nodes are supplied
   by someone other than the hospital itself.
2. **SAHPRA determination** of whether it is a medical device.
3. **ICASA type approval** and **NRCS** compliance for the node as a product.
4. **Independent evaluation** of the pilot, with the provincial EPI programme.
5. **WHO PQS** submission under E006, if the aim is national immunisation use.

## Sources

* SAHPRA medical device registration overview (2026): [meddeviceguide.com](https://meddeviceguide.com/blog/south-africa-sahpra-medical-device-registration-guide); Medicines and Related Substances Amendment Act 14 of 2015: [text](https://spotlightnsp.co.za/wp-content/uploads/2025/09/act-14-of-2015-medicines-related-substances-amendment-act.pdf)
* WHO PQS E006 temperature monitoring devices: [WHO prequalification](https://extranet.who.int/prequal/immunization-devices/e006-temperature-monitoring-devices)
* WHO guidance on storage and distribution, TRS 1025 Annex 7, TRS 961 Annex 9 and its supplements: [WHO](https://www.who.int/teams/health-product-and-policy-standards/standards-and-specifications/norms-and-standards-for-pharmaceuticals/guidelines/distribution)
* ICASA Type Approval Regulations: [ICASA](https://www.icasa.org.za/uploads/files/Type-Approval-Regulations.pdf)
* NRCS Letter of Authority: [TÜV overview](https://www.tuv.com/market-access-services/en/certification-filter/south-africa-nrcs-loa-(letter-of-authority).html)
* NDoH SOP, preparation of cold chain equipment at storage, primary distribution and vaccination sites: [NDoH Knowledge Hub](https://knowledgehub.health.gov.za/system/files/elibdownloads/2022-01/SOP_Preparation%20of%20Cold%20Chain%20Equipment_20122021.pdf)
* POPIA prior authorisation: [Information Regulator](https://inforegulator.org.za/wp-content/uploads/2025/01/Revised-Application-for-Prior-Authorisation.docx)

---

# Appendices

## Appendix 1. Naming convention

`<AREA>-<KIND>-<NN>`, short, stable, written on the unit:

| Example | Meaning |
|---|---|
| `PHARM-ILR-01` | Pharmacy, ice-lined refrigerator 1 |
| `WARD3-FRIDGE-02` | Ward 3, domestic fridge 2 |
| `BLOOD-BBR-01` | Blood bank, blood bank refrigerator 1 |
| `PHARM-FRZ-01` | Pharmacy freezer 1 |
| `PHARM-VACC-ROOM` | Room sensor in the pharmacy vaccine store |

The MQTT username is `probe-<ASSET-ID>` or `room-<ROOM-ID>`.

## Appendix 2. Commissioning record (one per node)

| Item | Value |
|---|---|
| Asset ID / room sensor ID | |
| Node serial / MAC address | |
| Probe type and serial | |
| Firmware version | |
| Date installed, by whom | |
| Bench test (E1): connects / hardware origin / responds / mains sense / buffer replay | ☐ ☐ ☐ ☐ ☐ |
| Accuracy check (E2) at ~5 °C: probe mean / reference mean / difference | |
| Accuracy check (E2) at 0 °C: probe mean / reference mean / difference | |
| Reference thermometer serial and certificate number, expiry | |
| Mapping report reference (E3), if applicable | |
| Controlled power cut (E4): date, k learned, reserve measured, holdout error | |
| Alarm and action test (E5) | ☐ |
| Signed: technician / pharmacist | |

## Appendix 3. Troubleshooting

| Symptom | Likely cause |
|---|---|
| Serial Monitor shows `rc=5` | Wrong MQTT username or password, or the ACL does not allow this topic |
| `rc=-2` | TLS failed: wrong broker address, port, or `ca_cert.h` does not match the broker's CA |
| `[TIME] NTP failed` | The node cannot reach an NTP server. Allow UDP 123 to `pool.ntp.org`, or run an NTP server on the hospital network. Readings are held back until the clock is set |
| `[PROBE] TMP117 did not answer` | SDA/SCL swapped, ADD0 not grounded, or the cable is too long (keep under 2 m) |
| Card shows origin `wokwi` | `SIMULATED_NODE` is still 1 |
| Card shows *outdoor weather, no room sensor* | No fresh room-sensor reading: check the room node, its `ROOM_ID`, and that the appliance's room is set (or the hospital has only one room sensor) |
| Reserve never learned | No mains-power signal on that circuit, or power cuts have been shorter than the reserve (the twin still records each as a lower bound) |
| Readings arrive in bursts | Wi-Fi drops; the node buffers and replays. Improve coverage |
