"""MQTT → backend bridge for cold-chain probe telemetry.

Successor to EcoTransit's `mqtt_bridge.py`, with its security problem fixed.

**What was wrong.** The original subscribed to `test.mosquitto.org` on port 1883:
a public test broker, no authentication, no TLS, plaintext topics. Anyone in the
world can subscribe to a public broker's topics or publish to them. For a hackathon
demo that is a shortcut; for a system carrying health-facility telemetry it fails
§3.3's POPIA requirement and §7's "technical support & security robustness"
criterion outright, and it is the kind of thing a reviewer checks.

**What this does instead.** TLS by default, credentials from the environment, a
per-device topic namespace, and it refuses to run against a known public test
broker unless you explicitly acknowledge it with --insecure-demo. The refusal is
the point: an insecure path should take a deliberate act, not be the default.

Configuration (environment or flags):

    COLDPROOF_MQTT_HOST       broker hostname            (required)
    COLDPROOF_MQTT_PORT       default 8883 (TLS) / 1883 (plain)
    COLDPROOF_MQTT_USER       username
    COLDPROOF_MQTT_PASSWORD   password
    COLDPROOF_MQTT_CA         path to a CA bundle for a private broker
    COLDPROOF_MQTT_TOPIC      default coldproof/+/telemetry
    COLDPROOF_BACKEND_URL     default http://127.0.0.1:8000

Topic convention: `coldproof/<asset_id>/telemetry`, one JSON object per reading:

    {"asset_id": "JOZ-FRIDGE-03", "temperature": 4.8, "humidity": 52.1,
     "timestamp": 1773657600, "sensor": "tmp117", "probe_origin": "hardware",
     "seq": 4711}

Two fields there are not decoration:

  * `timestamp` is the device's own MEASUREMENT time. Without it the bridge
    falls back to arrival time, which is right for a live feed and wrong for a
    buffer replayed after a reconnect, and a mis-timed warming curve is how a
    fridge comes to look like it loses 23 degC in two seconds. The digital twin
    rejects such an episode outright, so an unstamped node teaches it nothing.
  * `sensor` names the instrument. The backend holds a capability registry: a
    probe that cannot read below 0 degC is not permitted to support a "no freeze
    excursion" claim, and that check can only run if the model is declared.

`coldproof/<asset_id>/status` carries a retained status / last-will document and
is logged rather than ingested. Single-field topics (`.../temp`, `.../hum`) are
still accepted and combined, which is how a minimal sketch usually publishes.

Reference firmware that speaks all of this: `hardware/esp32_coldproof/`.

Run:  python -m app.mqtt_bridge --host broker.example.org --user probe01
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import ssl
import sys
import time
from datetime import datetime, timezone

import requests

try:
    import paho.mqtt.client as mqtt
except ImportError:  # pragma: no cover
    print("paho-mqtt is in the 'app' extra, not the core dependencies:\n"
          "    uv sync --extra app\n"
          "(add --extra geo to the same command if you build the road graph on\n"
          "this machine; naming one extra prunes the other. Do not `pip install`\n"
          "into a uv-managed venv, the next `uv sync` removes it again.)",
          file=sys.stderr)
    raise

# `.env` has to be loaded BEFORE the module-level os.environ reads below and
# before main() builds its argparse defaults, or a correctly-filled `.env` is
# read too late to affect anything.
#
# This is bug 13's shape repeated: `.env.example` documents COLDPROOF_MQTT_*
# and says "copy to .env and fill in", but this process imports nothing from
# `coldproof_sa`, and the only `load_dotenv()` call in the codebase is a
# module-level side effect of importing `weather_engine`. So the bridge never
# loaded the file: every value in it was silently ignored and the bridge
# stopped for a missing --host exactly as if the file did not exist.
# `load_dotenv` uses os.environ.setdefault, so a real environment variable
# still wins over the file.
try:
    from coldproof_sa.lib.weather_engine import load_dotenv
except ImportError:  # pragma: no cover - bridge still runs on a real environment
    def load_dotenv(*_args, **_kwargs) -> bool:
        return False

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s [BRIDGE] %(message)s")
logger = logging.getLogger("coldproof.mqtt")

# Brokers that are public test infrastructure. Telemetry published here is world
# readable. Refused unless explicitly acknowledged.
PUBLIC_TEST_BROKERS = {
    "test.mosquitto.org", "broker.hivemq.com", "broker.emqx.io",
    "mqtt.eclipseprojects.io", "test.mosquitto.com",
}

DEFAULT_TOPIC = os.environ.get("COLDPROOF_MQTT_TOPIC", "coldproof/+/telemetry")
# Room sensors publish to coldproof/room/<room_id>/telemetry: the air in the
# room the appliances stand in, and whether mains power is present.
DEFAULT_ROOM_TOPIC = os.environ.get("COLDPROOF_MQTT_ROOM_TOPIC", "coldproof/room/+/telemetry")
DEFAULT_BACKEND = os.environ.get("COLDPROOF_BACKEND_URL", "http://127.0.0.1:8000")

# Per-asset partial readings, held until a temperature is available.
_partial: dict[str, dict] = {}
# Assets already warned about for a missing device clock, once each, not once
# per reading.
_warned_no_clock: set[str] = set()


def _asset_from_topic(topic: str) -> str:
    """`coldproof/<asset_id>/telemetry` → `<asset_id>`."""
    parts = [p for p in topic.split("/") if p]
    if len(parts) >= 2:
        return parts[1]
    return "UNKNOWN-ASSET"


def _room_from_topic(topic: str) -> str | None:
    """`coldproof/room/<room_id>/telemetry` -> `<room_id>`; None otherwise."""
    parts = [p for p in topic.split("/") if p]
    if len(parts) >= 4 and parts[1].lower() == "room":
        return parts[2]
    return None


def _forward_room(backend_url: str, room_id: str, payload: dict, origin: str,
                  session: requests.Session) -> None:
    """A room sensor's reading: air temperature, mains power, or both."""
    body = {"room_id": room_id, "probe_origin": payload.get("probe_origin", origin)}
    if payload.get("temperature") is not None:
        body["temperature"] = float(payload["temperature"])
    if payload.get("mains_power") is not None:
        body["mains_power"] = bool(payload["mains_power"])
    if "temperature" not in body and "mains_power" not in body:
        logger.warning("Room %s sent neither a temperature nor mains_power, ignored.", room_id)
        return
    stamp = payload.get("timestamp", payload.get("ts"))
    try:
        body["timestamp"] = float(stamp) if stamp is not None else \
            datetime.now(timezone.utc).timestamp()
    except (TypeError, ValueError):
        body["timestamp"] = datetime.now(timezone.utc).timestamp()
    if payload.get("sensor"):
        body["sensor"] = str(payload["sensor"])
    try:
        resp = session.post(f"{backend_url.rstrip('/')}/v1/telemetry/room", json=body, timeout=5)
        if not resp.ok:
            logger.warning("room %s  backend returned %s: %s", room_id, resp.status_code,
                           resp.text[:120])
    except requests.RequestException as exc:
        logger.warning("room %s  backend unreachable (%s)", room_id, exc)


def _parse_payload(topic: str, raw: bytes) -> dict | None:
    """Accept a JSON object, or a bare number on a `/temp` or `/hum` topic."""
    text = raw.decode("utf-8", errors="replace").strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
        value = float(obj)
    except (json.JSONDecodeError, TypeError, ValueError):
        try:
            value = float(text)
        except ValueError:
            logger.warning("Unparseable payload on %s: %r", topic, text[:80])
            return None

    leaf = topic.rsplit("/", 1)[-1].lower()
    if leaf.startswith("temp"):
        return {"temperature": value}
    if leaf.startswith("hum"):
        return {"humidity": value}
    logger.warning("Bare number on an unrecognised topic leaf %r, ignored.", leaf)
    return None


def _is_status(topic: str) -> bool:
    return topic.rsplit("/", 1)[-1].lower() in ("status", "state", "lwt")


def _forward(backend_url: str, asset_id: str, payload: dict, origin: str,
             session: requests.Session) -> None:
    # The device's own clock when it has one. This matters after a reconnect:
    # the bridge then flushes a buffer of readings in milliseconds, and stamping
    # them with arrival time would tell the backend that an appliance warmed
    # 20 degC in half a second. Downstream that is a nonsense time axis, and the
    # twin would rather learn nothing than learn from it.
    measured_at = payload.get("timestamp", payload.get("ts"))
    try:
        measured_at = float(measured_at) if measured_at is not None else None
    except (TypeError, ValueError):
        logger.warning("%s sent an unparseable timestamp %r, using arrival time.",
                       asset_id, measured_at)
        measured_at = None

    if measured_at is None:
        # The node did not stamp the reading. Arrival time is the best available
        # answer and it is usually right for a live feed, but it is NOT right
        # for a replayed buffer, so say so once per asset rather than silently
        # substituting.
        if asset_id not in _warned_no_clock:
            _warned_no_clock.add(asset_id)
            logger.warning(
                "%s sends no timestamp. Arrival time will be used, which is "
                "wrong for any reading the node buffered. Sync the node's clock "
                "over NTP and publish a `timestamp` field, see "
                "hardware/esp32_coldproof.", asset_id)

    body = {
        "asset_id": asset_id,
        "temperature": float(payload["temperature"]),
        "timestamp": measured_at if measured_at is not None
                     else datetime.now(timezone.utc).timestamp(),
        "probe_origin": payload.get("probe_origin", origin),
    }
    if payload.get("humidity") is not None:
        body["humidity"] = float(payload["humidity"])
    # What instrument produced this. The backend holds a capability registry and
    # will not let a probe that cannot read below 0 degC support a "no freeze
    # excursion" claim, which only works if the model travels with the reading.
    if payload.get("sensor"):
        body["sensor"] = str(payload["sensor"])
    if payload.get("seq") is not None:
        body["sequence"] = payload["seq"]
    # A node with a second probe outside the cabinet, and/or a mains-sense input.
    if payload.get("ambient_temperature") is not None:
        body["ambient_temperature"] = float(payload["ambient_temperature"])
    if payload.get("mains_power") is not None:
        body["mains_power"] = bool(payload["mains_power"])

    try:
        resp = session.post(f"{backend_url.rstrip('/')}/v1/telemetry/incoming",
                            json=body, timeout=5)
        if resp.ok:
            data = resp.json()
            warn = data.get("sensor_warning")
            logger.info("%s  %.2f C -> %s | %s%s", asset_id, body["temperature"],
                        data.get("disposition", "?"),
                        data.get("data_feed_source", "?"),
                        f"  [{warn}]" if warn else "")
        else:
            logger.warning("%s  backend returned %s: %s", asset_id, resp.status_code,
                           resp.text[:120])
    except requests.RequestException as exc:
        logger.warning("%s  backend unreachable (%s), is the API running?", asset_id, exc)


def build_client(args) -> "mqtt.Client":
    client = mqtt.Client(client_id=f"coldproof-bridge-{int(time.time())}", clean_session=True)

    if args.user:
        client.username_pw_set(args.user, args.password)
    elif not args.insecure_demo:
        logger.warning("No MQTT username set. A production broker should require "
                       "per-device credentials.")

    if args.tls:
        context = ssl.create_default_context(cafile=args.ca or None)
        # A private broker with a self-signed cert supplies its CA via --ca.
        # Verification is never disabled here; that would defeat the point.
        client.tls_set_context(context)
        logger.info("TLS enabled (verifying %s).", args.ca or "against the system CA store")
    else:
        logger.warning("TLS DISABLED, telemetry crosses the network in plaintext. "
                       "Acceptable only on a trusted local segment.")

    session = requests.Session()
    _tok = (os.environ.get("COLDPROOF_INGEST_TOKEN") or os.environ.get("COLDPROOF_SERVICE_TOKEN") or "").strip()
    if _tok:
        session.headers["Authorization"] = f"Bearer {_tok}"
    origin = args.origin

    def on_connect(_c, _u, _f, rc):
        if rc == 0:
            logger.info("Connected to %s:%s", args.host, args.port)
            for topic in args.topic:
                _c.subscribe(topic, qos=1)
                logger.info("Subscribed to %s", topic)
        else:
            logger.error("Connection refused, code %s (5 = not authorised).", rc)

    def on_message(_c, _u, msg):
        parsed = _parse_payload(msg.topic, msg.payload)
        if not parsed:
            return
        room_id = _room_from_topic(msg.topic)
        if room_id is not None:
            if not _is_status(msg.topic):
                _forward_room(args.backend, room_id, parsed, origin, session)
            return
        asset_id = parsed.pop("asset_id", None) or _asset_from_topic(msg.topic)

        if _is_status(msg.topic):
            # A node's retained status/last-will. Useful to see, but it is not a
            # reading and must never be paired with one as a partial.
            logger.info("%s status: %s", asset_id,
                        parsed.get("state", json.dumps(parsed)[:100]))
            return

        if "temperature" not in parsed:
            # Hold a humidity-only reading until its temperature arrives.
            _partial.setdefault(asset_id, {}).update(parsed)
            return

        merged = {**_partial.pop(asset_id, {}), **parsed}
        _forward(args.backend, asset_id, merged, origin, session)

    def on_disconnect(_c, _u, rc):
        if rc != 0:
            logger.warning("Unexpected disconnect (rc=%s), paho will retry.", rc)

    client.on_connect = on_connect
    client.on_message = on_message
    client.on_disconnect = on_disconnect
    return client


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="ColdProof SA MQTT → backend bridge.")
    ap.add_argument("--host", default=os.environ.get("COLDPROOF_MQTT_HOST", ""),
                    help="Broker hostname. Required.")
    ap.add_argument("--port", type=int, default=int(os.environ.get("COLDPROOF_MQTT_PORT", "0")),
                    help="Default 8883 with TLS, 1883 without.")
    ap.add_argument("--user", default=os.environ.get("COLDPROOF_MQTT_USER", ""))
    ap.add_argument("--password", default=os.environ.get("COLDPROOF_MQTT_PASSWORD", ""))
    ap.add_argument("--ca", default=os.environ.get("COLDPROOF_MQTT_CA", ""),
                    help="CA bundle for a private broker.")
    ap.add_argument("--topic", action="append", default=None,
                    help="Topic filter; repeatable. Default coldproof/+/telemetry")
    ap.add_argument("--backend", default=DEFAULT_BACKEND)
    ap.add_argument("--origin", default="hardware",
                    help="probe_origin tag when the payload omits one. Use 'hardware' "
                         "only for a physical device; 'wokwi' for a simulator.")
    ap.add_argument("--no-tls", dest="tls", action="store_false", default=True)
    ap.add_argument("--insecure-demo", action="store_true",
                    help="Permit a public test broker. Telemetry will be world-readable.")
    args = ap.parse_args(argv)

    if not args.topic:
        args.topic = [DEFAULT_TOPIC, DEFAULT_ROOM_TOPIC]
    if not args.port:
        args.port = 8883 if args.tls else 1883
    return args


def main(argv=None) -> int:
    args = parse_args(argv)

    if not args.host:
        print("A broker host is required: --host, or COLDPROOF_MQTT_HOST.\n"
              "For a local test broker:  --host localhost --no-tls --insecure-demo",
              file=sys.stderr)
        return 2

    if args.host.lower() in PUBLIC_TEST_BROKERS and not args.insecure_demo:
        print(
            f"\nRefusing to connect to '{args.host}'.\n\n"
            "That is a PUBLIC test broker: it has no authentication, and anyone in\n"
            "the world can subscribe to your topics or publish fake readings to them.\n"
            "Health-facility telemetry must not cross it.\n\n"
            "  - Production: use a private broker with TLS and per-device credentials\n"
            "    (Mosquitto with certificates, or a hosted broker's free tier).\n"
            "  - Local testing: run a broker on localhost.\n"
            "  - If you understand the exposure and are demonstrating only synthetic\n"
            "    data, re-run with --insecure-demo.\n",
            file=sys.stderr)
        return 3

    if args.insecure_demo:
        logger.warning("INSECURE DEMO MODE, do not publish real facility data.")

    client = build_client(args)
    logger.info("Connecting to %s:%s (TLS=%s) ...", args.host, args.port, args.tls)
    try:
        client.connect(args.host, args.port, keepalive=60)
    except Exception as exc:
        logger.error("Could not connect: %s", exc)
        return 1

    try:
        client.loop_forever()
    except KeyboardInterrupt:
        logger.info("Stopping.")
        client.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
