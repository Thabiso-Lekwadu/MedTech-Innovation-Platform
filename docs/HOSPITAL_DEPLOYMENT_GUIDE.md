# Setting up ColdProof SA at a hospital

From an empty store room to a working, monitored cold chain: which sensors to
buy, how to build and connect them, how to install and configure the system for
one hospital, how to commission and run it, and what it takes to have it
verified and certified.

**Who this is for:** the person setting the system up (an IT technician,
clinical engineer or project lead) and the hospital's pharmacist or EPI
coordinator who will own it. You need a laptop, a soldering iron or a set of
pre-wired modules, and administrator access to one computer that can stay on.

**The sensors talk LoRaWAN.** Each probe node and room sensor sends its
readings by radio to one LoRaWAN gateway next to the server, so nothing
depends on the hospital Wi-Fi and the whole chain keeps working through a
power cut with the server and gateway on one UPS. The radio side (parts,
wiring, the ChirpStack network server, the gateway, flashing a node, the
bridge and its tests) has its own guide, **[LORAWAN_SETUP.md](LORAWAN_SETUP.md)**;
this guide points to it at each step.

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
  flashing the firmware (details in `LORAWAN_SETUP.md`)
- **Part C. Install the server:** the computer, ColdProof, the LoRaWAN
  network server and gateway, HTTPS, running it as services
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
| LoRa signal at each appliance and room, measured with one test node and the gateway (`LORAWAN_SETUP.md`, section 4) | Decides where the gateway goes and whether a second one is needed. Steel cold rooms block the radio: their node goes outside |
| Where the server and the gateway can live: a locked room with a UPS and a network point, central in the building | The server and the gateway must ride through a power cut together. They are the only parts that need the UPS; the nodes have their own batteries |
| Who will be an Administrator, who a Manager (pharmacist, EPI coordinator, nursing manager), who a Clinical User | Accounts and roles (Part D) |

## A2. Bill of materials

The full list with part choices and notes is in `LORAWAN_SETUP.md`, section 3.
In short:

| Where | What |
|---|---|
| **Per fridge or freezer** | One probe node: a **Heltec WiFi LoRa 32 (V3), 868 MHz** board with its antenna, a 2,000–3,000 mAh LiPo, a sealed **TMP117** probe in a glycol vial, a 3 V active buzzer for the local alarm, an NRCS-approved USB adapter, optionally a second adapter as the mains-sense input, an IP54 plastic (not metal) box |
| **Per room** | One room sensor: the same board, battery and box, a TMP117 in free air, a mains-sense input on the fridges' circuit |
| **For the hospital** | One EU868 **LoRaWAN gateway** (8-channel, PoE, Semtech UDP packet forwarder, with ICASA type approval), a PoE switch or injector, the **server** (small PC, 8–16 GB RAM, SSD, wired network), a **UPS** for the server, switch and gateway, a **reference thermometer** with a SANAS-accredited calibration certificate, one spare node and spare probe |

Ultra-cold freezers (−70 °C) are below the TMP117's range and need a
PT100/thermocouple interface, which this firmware does not yet have.
A DHT22 (±0.5 °C) is for development and demonstration only.

## A3. How the parts connect

```
 fridge probe nodes ─┐                     the server room (ONE UPS for all of it)
 room sensors ───────┤  LoRa radio,        ┌──────────────────────────────────────┐
 (own batteries,     └─ 868 MHz ──────────►│ LoRaWAN gateway ── Ethernet / PoE    │
  local alarm)                             │      │  UDP 1700                     │
                                           │      ▼                               │
                                           │ ChirpStack (Docker, deploy/lorawan/) │
                                           │      │  MQTT on 127.0.0.1            │
                                           │      ▼                               │
                                           │ LoRaWAN bridge (app/lorawan_bridge)  │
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

* Each node has its own keys, and every uplink is signed and encrypted. Only
  the gateway's port (UDP 1700) is open to the hospital network.
* Each node beeps and flashes **at the fridge** when the temperature leaves
  its band, with or without any network.
* Nodes keep up to 24 hours of readings if the gateway or server is
  unreachable, and resend them; the bridge holds uplinks if the ColdProof
  service is down. A power cut, a server restart or a gateway fault delays
  readings and loses none.
* The service and the platform listen only on the server itself (127.0.0.1).
  People reach the platform through the HTTPS proxy.
* Nothing needs to be reachable from the internet. The weather provider is
  called outbound only, and is optional once room sensors are fitted.

---

# Part B. Build the sensors

## B1. The fridge probe node

Wire it as in `LORAWAN_SETUP.md`, section 5 (TMP117 on GPIO 41/42, buzzer on
GPIO 6, mains sense on GPIO 7, antenna connected **before** first power), then:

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
5. Mount the box on the **outside** of the cabinet (the radio cannot get out
   of a steel cabinet), antenna up and clear of metal, label it with the asset
   ID, connect the battery, and plug in the node's adapter.
6. Plug the mains-sense adapter into **the appliance's own socket** (a double
   adapter if necessary), so it loses power exactly when the appliance does.

## B2. The room sensor

The same board and battery, no buzzer. Hang the TMP117 (no glycol: it should
follow the air) on its cable about 1.2 m up, away from direct sun, doors,
windows, air-conditioner outlets and the back of any fridge. Plug its
mains-sense adapter into a socket on the circuit that feeds the fridges.

## B3. Flash the firmware

The firmware is `hardware/lorawan_node/lorawan_node.ino` (2.0.0). The steps,
with screenshots of what to expect, are in `LORAWAN_SETUP.md`, sections 8
and 9. In short:

1. In ChirpStack, add a device for the node: name and tag `asset_id` (a fridge)
   or `room_id` (a room sensor), **exactly** the ID registered on the platform
   (Part D). Generate its DevEUI and its two keys.
2. Arduino IDE with **esp32 3.1.3** and **RadioLib 7.8.1**; board *Heltec
   WiFi LoRa 32(V3)*.
3. In `config.h`: `NODE_ROLE_ROOM` (`0` fridge, `1` room), `MAINS_SENSE_PIN`
   (`7`, or `-1` if not fitted), the alarm band (`ALARM_LOW_C`, `ALARM_HIGH_C`),
   `AMBIENT_PROBE`.
4. `python hardware/lorawan_node/make_secrets.py --dev-eui … --app-key …
   --nwk-key …` writes the node's `secrets.h` (git-ignored, never committed).
5. Upload; the Serial Monitor (115200 baud) shows `[LORA] Joined.` and then
   `Sent … and acknowledged` every 5 minutes.

The asset or room ID is set in ChirpStack, not in the firmware, so one build
fits every fridge with the same alarm band. The probe is declared as `tmp117`
in every reading: the service believes it when deciding what a reading may
certify (a probe that cannot read below zero is never allowed to certify "no
freeze excursion").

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
| `COLDPROOF_INGEST_TOKEN` | Set with the service token (see `docs/PLATFORM.md`); the LoRaWAN bridge posts readings with it |
| `COLDPROOF_LORAWAN_MQTT_*` | Nothing to set when ChirpStack runs on this server (the default). See `LORAWAN_SETUP.md`, section 10, for a remote one |
| `OPENWEATHERMAP_API_KEY` | Optional. Without it the free Open-Meteo is used. Weather is only the fallback once room sensors report |
| `COLDPROOF_WEB_HOSTS`, `COLDPROOF_WEB_HTTPS=1`, `COLDPROOF_WEB_TRUST_PROXY=1` | Once the HTTPS proxy is in place (C4) |

**Keep a copy of `.env` offline** (an encrypted USB stick in the pharmacy safe).
Losing `COLDPROOF_AUDIT_KEY` or `COLDPROOF_FIELD_KEY` cannot be undone: the
audit trail stops verifying and every authenticator has to be re-enrolled.

## C3. The LoRaWAN network server and the gateway

ChirpStack, the LoRaWAN network server, runs on this server in Docker, from
the configuration in `deploy/lorawan/` (already set for South Africa's EU868
band, with no default passwords and only the gateway's port open to the
network). Follow `LORAWAN_SETUP.md`:

1. **Section 6**: install Docker, fill in `deploy/lorawan/lorawan.env` with two
   generated secrets, `docker compose --env-file lorawan.env up -d`, and change
   the console's `admin` password.
2. **Section 7**: set the gateway to EU868 and the Semtech UDP packet
   forwarder pointing at this server, port 1700; add it in ChirpStack and see
   it *Online*.
3. **Section 8**: create the device profile (LoRaWAN 1.1.0, OTAA, EU868, the
   ColdProof codec) and the `ColdProof` application.

Allow UDP 1700 in the server's firewall from the gateway's address only. A node
that is lost or stolen is revoked by deleting its device in ChirpStack, without
touching any other node.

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

These must start with the computer and restart if they stop:

| Process | Command (from the project folder) |
|---|---|
| The service | `uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000` |
| The platform | `uv run python web/serve.py` |
| The LoRaWAN bridge | `uv run python -m app.lorawan_bridge` (reads `COLDPROOF_INGEST_TOKEN` from `.env`) |
| ChirpStack | Docker restarts its containers by itself (`restart: unless-stopped`); make sure Docker starts with the computer |
| Caddy | Its installer registers it as a service |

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

Copy it for `coldproof-platform` and `coldproof-lorawan` with their commands
(the bridge's unit is written out in `LORAWAN_SETUP.md`, section 10), then
`sudo systemctl enable --now docker coldproof-service coldproof-platform coldproof-lorawan`.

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
room (ID, room name, probe). Use the same ID as the node's `room_id` tag (and
name) in ChirpStack. Within five minutes of the node joining, the table shows
its latest air temperature and mains state.

## D4. Appliances

On **Cold Chain Monitor → Register**, register every appliance from the site
survey. The asset ID must match the probe node's `asset_id` tag (and name) in
ChirpStack.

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

Run the nine-step test in `LORAWAN_SETUP.md`, section 11, for each node before
it goes into service. It checks that the node joins and reports with origin
**hardware**; that it responds to warmth; that the **local alarm** sounds and
can be silenced; that a mains loss is reported at once; that it runs on its
battery; and that **no reading is lost** when the gateway is unplugged or the
service is stopped (the readings from the gap arrive afterwards, at their own
times). Record the node's DevEUI, RSSI and SNR on its commissioning record.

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
| **Monthly** | Administrator | *Check the chain* on the Audit Trail; review the trail for refused access and personal-information access; restore a backup to a test machine; check disk space; check node battery health (a node that drops out soon after a power cut has a worn battery); in ChirpStack, check every gateway is *Online* and no node's signal has weakened |
| **Every 6 months** | Manager + technician | Accuracy check of every probe against the reference thermometer (E2) |
| **Every year** | Administrator | Recalibrate the reference thermometer at a SANAS-accredited laboratory; review users and roles; review POPIA records; apply firmware, software and ChirpStack updates; replace LiPo batteries every 2–3 years; test each node's buzzer |
| **When anything changes** | Manager | An appliance moved, replaced or repaired: update its registration. A repaired fridge gets 7 days of readings before its breakdown risk is scored again |

## F2. Monitoring the system itself

| Signal | Where | Means |
|---|---|---|
| A card shows *stale* | Cold Chain Monitor | That node has stopped reporting for longer than expected: its battery, its signal, the gateway, ChirpStack or the bridge. ChirpStack's *Devices* page shows when it was last heard |
| Gateway *last seen* | ChirpStack console, *Gateways* | Under a minute. Longer: the gateway, its PoE power or its cable |
| Bridge log | `journalctl -u coldproof-lorawan` | One line per uplink. `holding the uplink and retrying` means the service is down or refusing the token |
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
docker compose -f deploy/lorawan/docker-compose.yml exec -T postgres \
    pg_dump -U chirpstack chirpstack | gzip > backup/chirpstack-$(date +%F).sql.gz
```

The ChirpStack dump holds every node's registration and keys: without it,
every node must be registered and flashed again. Treat it like `.env`.

Use SQLite's `.backup`, not a file copy: the databases run in WAL mode and a
plain copy of a live file can be inconsistent. `.env` and
`deploy/lorawan/lorawan.env` are backed up separately and offline, never with
the data.

## F4. Updating the software

On a test machine first, then:

```powershell
git pull
uv sync --extra app --extra web
uv run python web/manage.py migrate
```

and restart the three ColdProof services (service, platform, LoRaWAN bridge).
ChirpStack is updated separately (`LORAWAN_SETUP.md`, section 12). The service database migrates itself
on start. Read the commit messages for anything that changes behaviour.

## F5. When something goes wrong

| Situation | Do |
|---|---|
| A real excursion | Follow the hospital's cold-chain SOP and the NDoH guidance: quarantine the stock, label it *do not use*, record the excursion and the action, and consult the pharmacist before any decision. The platform's stock view shows each batch's heat and freeze history to inform that decision |
| A node stops reporting | Check its battery and adapter, then its signal in ChirpStack; swap in the spare node (a ChirpStack device with the same `asset_id` tag, its own keys); record it |
| The server or gateway is down | Nodes keep sampling, keep alarming locally, and hold up to 24 hours of readings, which they resend once it is back. Beyond 24 hours the oldest are dropped. The required recorders in each fridge are the backstop |
| A node is lost or stolen | Delete its device in ChirpStack |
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
| **ICASA** (Independent Communications Authority of South Africa) | **Type approval** of radio equipment before it is sold or offered for sale: the LoRaWAN **gateway** and the **node** (an 868 MHz short-range device, standard SANS 300 220, within the 863–870 MHz allocation of the 2021 radio frequency regulations, Annexure B). Test reports must come from an ICASA-accredited test laboratory; the applicant must be a South African registered entity. Equipment identical to an already-approved unit can take *simplified* type approval; *provisional* type approval (up to 6 months) covers non-commercial trials and demonstration | Buy a gateway whose supplier shows its ICASA certificate. For the nodes, before supplying any hospital other than your own pilot. No licence is needed to operate within the short-range device limits (`LORAWAN_SETUP.md`, section 13) |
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

* **The test suite** (`uv run pytest`, over 950 tests) and the **validation
  suite** (Validation tab) are the developer's own verification. Keep their
  output with each release.
* Ask an **independent party** (a university engineering department, a clinical
  engineering unit, or a consultancy) to repeat the commissioning tests and
  review the records.
* Commission a **penetration test** of the server, ChirpStack, the gateway and
  the platform before wider roll-out.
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
8. Security: configuration (including ChirpStack's), penetration-test report, key management (node keys, `.env`, `lorawan.env`)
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

The ChirpStack device for a node is named with the same ID and carries it as
its `asset_id` or `room_id` tag.

## Appendix 2. Commissioning record (one per node)

| Item | Value |
|---|---|
| Asset ID / room sensor ID | |
| Node serial / DevEUI | |
| Gateway, RSSI and SNR at the installed position | |
| Probe type and serial | |
| Firmware version | |
| Date installed, by whom | |
| Bench test (E1, `LORAWAN_SETUP.md` §11): joins / responds / local alarm / silence / mains sense / battery / gateway outage replay / service outage replay / probe fault | ☐ ☐ ☐ ☐ ☐ ☐ ☐ ☐ ☐ |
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
| A node never joins, or the gateway is never seen | See the LoRaWAN troubleshooting table, `LORAWAN_SETUP.md` section 15 |
| `[PROBE] TMP117 did not answer` | SDA/SCL swapped (SDA is GPIO 41), ADD0 not grounded, or the cable is too long (keep under 2 m) |
| Card shows origin `bench` | The node's ChirpStack device still has the `probe_origin=bench` tag |
| Card shows origin `wokwi` | A development Wi-Fi node with `SIMULATED_NODE` 1 is reporting |
| Card shows *outdoor weather, no room sensor* | No fresh room-sensor reading: check the room node, its `room_id` tag in ChirpStack, and that the appliance's room is set (or the hospital has only one room sensor) |
| Reserve never learned | No mains-power signal on that circuit, or power cuts have been shorter than the reserve (the twin still records each as a lower bound) |
| Readings arrive in bursts marked backlog | The node lost contact with the gateway and is catching up. If it happens often, the signal is marginal: move the antenna or add a gateway |
