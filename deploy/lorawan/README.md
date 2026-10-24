# LoRaWAN network server (ChirpStack)

Everything the hospital server needs to receive the probe nodes' radio
messages: ChirpStack v4, its gateway bridge, PostgreSQL, Redis and a Mosquitto
broker, as one Docker Compose stack. The full set-up, from buying the gateway
to the first reading on the platform, is in
[`docs/LORAWAN_SETUP.md`](../../docs/LORAWAN_SETUP.md).

```bash
cd deploy/lorawan
cp lorawan.env.template lorawan.env        # fill in two secrets (openssl rand -base64 32)
docker compose --env-file lorawan.env up -d
```

| File | What it is |
|---|---|
| `docker-compose.yml` | The stack. Only the gateway ports (1700/udp, and 3001 with the `basicstation` profile) are open to the hospital network; the console (8081) and MQTT (1883) listen on the server only |
| `lorawan.env.template` | The two secrets the stack needs. Copy to `lorawan.env` (git-ignored) |
| `configuration/chirpstack/chirpstack.toml` | ChirpStack: EU868 only, secrets from the environment, JSON events for the ColdProof bridge |
| `configuration/chirpstack/region_eu868.toml` | The EU868 channel plan, unchanged from upstream |
| `configuration/chirpstack-gateway-bridge/` | Gateway bridge settings (Semtech UDP and Basics Station) |
| `configuration/mosquitto/mosquitto.conf` | The internal broker, with a persistent queue so readings wait out a ColdProof outage |
| `configuration/postgresql/initdb/` | Creates the PostgreSQL extensions ChirpStack needs |
| `codec/coldproof_codec.js` | Paste into the device profile so the ChirpStack console shows readable values. The ColdProof bridge does its own decoding |

Changes from upstream: one region instead of all of them; no default secrets
(the stack refuses to start without `lorawan.env`); the console moved from 8080
to 8081 (the platform uses 8080) and, with MQTT and the API, bound to
127.0.0.1; the REST API proxy left out (not needed); the broker's queue made
persistent. `tests/test_lorawan_deploy.py` checks these stay true.

## Licence

Adapted from [chirpstack-docker](https://github.com/chirpstack/chirpstack-docker),
Copyright (c) Orne Brocaar, MIT licence: see `LICENSE.chirpstack-docker`.
ChirpStack itself is MIT-licensed and runs from the official images.
