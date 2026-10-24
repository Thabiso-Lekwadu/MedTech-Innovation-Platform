"""LoRaWAN → backend bridge: ChirpStack uplinks into the ColdProof service.

The production path for probe nodes and room sensors since October 2026:

    node (LoRa radio) → gateway (on a UPS) → ChirpStack on the hospital server
                     → ChirpStack's MQTT integration → THIS bridge
                     → POST /v1/telemetry/incoming  (fridge probe nodes, fPort 1)
                     → POST /v1/telemetry/room      (room sensors, fPort 2)

Why LoRaWAN rather than Wi-Fi: a node runs for days on its battery, one
gateway covers a whole hospital, and nothing depends on the hospital Wi-Fi or
on the internet. The whole chain (nodes, gateway, ChirpStack, this bridge, the
service) keeps working through a power cut as long as the gateway and the
server are on a UPS. Set-up: `docs/LORAWAN_SETUP.md`.

What the bridge does with each uplink
-------------------------------------
1. Reads ChirpStack's `up` event (JSON) and decodes the payload bytes itself
   (`coldproof_sa.lib.lorawan_payload`). The ChirpStack codec is for the
   console only; this decoder is the authority, so the two cannot disagree
   about what was stored.
2. Names the appliance or room from the device's tags in ChirpStack
   (`asset_id` for a fridge node, `room_id` for a room sensor), falling back to
   the ChirpStack device name. fPort 1 must name an appliance, fPort 2 a room.
3. Places every sample on its own measurement time: the event's reception time,
   minus the batch's age, minus the interval for each older sample.
4. Drops any sample already delivered (a confirmed uplink resent after a lost
   acknowledgement repeats readings), identified by (DevEUI, boot id, sequence).
5. Posts each sample to the service with the ingest token, oldest first.
6. If the service is down (or refuses the token), holds the uplink and retries
   with backoff instead of dropping it. ChirpStack's broker keeps the uplinks
   that arrive meanwhile in this bridge's persistent session, so a service
   outage or restart delays readings and loses none.

Configuration (environment or flags):

    COLDPROOF_LORAWAN_MQTT_HOST      ChirpStack's MQTT broker   (default 127.0.0.1)
    COLDPROOF_LORAWAN_MQTT_PORT      default 1883, 8883 with --tls
    COLDPROOF_LORAWAN_MQTT_USER      username, if the broker requires one
    COLDPROOF_LORAWAN_MQTT_PASSWORD
    COLDPROOF_LORAWAN_MQTT_CA        CA file, with --tls
    COLDPROOF_LORAWAN_TOPIC          default application/+/device/+/event/up
    COLDPROOF_BACKEND_URL            default http://127.0.0.1:8000
    COLDPROOF_INGEST_TOKEN           the narrow token for posting readings

Run:  uv run python -m app.lorawan_bridge
"""
from __future__ import annotations

import argparse
import base64
import ipaddress
import json
import logging
import os
import ssl
import sys
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Callable

try:
    from coldproof_sa.lib.weather_engine import load_dotenv
except ImportError:  # pragma: no cover
    def load_dotenv(*_args, **_kwargs) -> bool:
        return False

from coldproof_sa.lib.lorawan_payload import (
    FPORT_FRIDGE, FPORT_ROOM, PayloadError, decode, parse_time)

load_dotenv()

logger = logging.getLogger("coldproof.lorawan")

DEFAULT_TOPIC = "application/+/device/+/event/up"
DEDUP_CAPACITY = 200_000


class SeenSamples:
    """Samples already delivered, so a resent batch is not stored twice.

    Bounded, oldest forgotten first. After a bridge restart a resent batch can
    get through once; the service then keeps both copies only if their
    computed times differ, which the next restart-free delivery does not.
    """

    def __init__(self, capacity: int = DEDUP_CAPACITY) -> None:
        self.capacity = capacity
        self._keys: OrderedDict[tuple, None] = OrderedDict()

    def __contains__(self, key: tuple) -> bool:
        if key in self._keys:
            self._keys.move_to_end(key)
            return True
        return False

    def add(self, key: tuple) -> None:
        self._keys[key] = None
        self._keys.move_to_end(key)
        if len(self._keys) > self.capacity:
            self._keys.popitem(last=False)

    def seen(self, key: tuple) -> bool:
        """Check and record in one step (True if it was already there)."""
        if key in self:
            return True
        self.add(key)
        return False


class ServiceUnavailable(RuntimeError):
    """The service could not store a reading now (down, overloaded, or refusing
    the token). The uplink is retried, never dropped: see main()."""


def _received_at(event: dict, now: datetime | None = None) -> datetime:
    """When the network received the uplink: the event time, else a gateway
    or network-server time from rxInfo, else now."""
    t = parse_time(event.get("time"))
    if t is None:
        for rx in event.get("rxInfo") or []:
            t = parse_time(rx.get("nsTime")) or parse_time(rx.get("gwTime"))
            if t:
                break
    if t is None:
        logger.warning("Uplink without a readable reception time; using now. Readings "
                       "buffered by the node will be placed later than they were taken.")
    return t or now or datetime.now(timezone.utc)


def identify(event: dict) -> tuple[str, str]:
    """('asset', id) or ('room', id) for this uplink, or raise ValueError."""
    info = event.get("deviceInfo") or {}
    tags = info.get("tags") or {}
    port = int(event.get("fPort") or 0)
    if port == FPORT_FRIDGE:
        if tags.get("room_id") and not tags.get("asset_id"):
            raise ValueError("fPort 1 (fridge node) from a device tagged as a room sensor")
        name = tags.get("asset_id") or info.get("deviceName")
        kind = "asset"
    elif port == FPORT_ROOM:
        if tags.get("asset_id") and not tags.get("room_id"):
            raise ValueError("fPort 2 (room sensor) from a device tagged as a fridge node")
        name = tags.get("room_id") or info.get("deviceName")
        kind = "room"
    else:
        raise ValueError(f"fPort {port} is not a ColdProof port (1 fridge node, 2 room sensor)")
    if not name:
        raise ValueError("the device has no asset_id/room_id tag and no name")
    return kind, str(name)


def handle_event(event: dict, post: Callable[[str, dict], object], seen: SeenSamples,
                 default_origin: str = "hardware", now: datetime | None = None) -> dict:
    """Turn one ChirpStack `up` event into service posts. Pure apart from `post`.

    Returns a summary: what was posted, skipped as duplicate, or why nothing was.
    A sample is recorded as delivered only after `post` returns. If `post`
    raises ServiceUnavailable the exception propagates; retrying the same event
    then posts only the samples that had not yet gone through.
    """
    info = event.get("deviceInfo") or {}
    dev_eui = str(info.get("devEui") or event.get("devEui") or "?")
    summary = {"dev_eui": dev_eui, "posted": 0, "duplicates": 0, "skipped": 0, "error": None}
    raw = event.get("data")
    if not raw:
        summary["error"] = "no payload (a MAC-only uplink)"
        return summary
    try:
        kind, ident = identify(event)
        batch = decode(base64.b64decode(raw))
    except (ValueError, PayloadError) as exc:
        summary["error"] = str(exc)
        return summary
    summary.update(kind=kind, id=ident, samples=batch.n, alarm=batch.alarm, backlog=batch.backlog)
    tags = info.get("tags") or {}
    origin = str(tags.get("probe_origin") or default_origin)
    received = _received_at(event, now)
    for s in batch.samples(received):
        key = (dev_eui, batch.boot_id, s["seq"])
        if key in seen:
            summary["duplicates"] += 1
            continue
        stamp = s["measured_at"].timestamp()
        if kind == "asset":
            if s["temp_c"] is None:
                summary["skipped"] += 1            # probe fault: no reading to store
                continue
            body = {"asset_id": ident, "temperature": s["temp_c"], "timestamp": stamp,
                    "probe_origin": origin, "sequence": s["seq"]}
            if batch.sensor:
                body["sensor"] = batch.sensor
            if s["mains_power"] is not None:
                body["mains_power"] = s["mains_power"]
            if s["ambient_c"] is not None:
                body["ambient_temperature"] = s["ambient_c"]
            post("/v1/telemetry/incoming", body)
            seen.add(key)
        else:
            if s["temp_c"] is None and s["mains_power"] is None:
                summary["skipped"] += 1
                continue
            body = {"room_id": ident, "timestamp": stamp, "probe_origin": origin}
            if s["temp_c"] is not None:
                body["temperature"] = s["temp_c"]
            if s["mains_power"] is not None:
                body["mains_power"] = s["mains_power"]
            if batch.sensor:
                body["sensor"] = batch.sensor
            post("/v1/telemetry/room", body)
            seen.add(key)
        summary["posted"] += 1
    return summary


def _is_loopback(host: str) -> bool:
    if host in ("localhost",):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _env(name: str, default: str = "") -> str:
    """An environment setting; empty (as in an unfilled .env line) means unset."""
    return (os.environ.get(name) or "").strip() or default


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="ColdProof SA LoRaWAN (ChirpStack) → backend bridge.")
    ap.add_argument("--host", default=_env("COLDPROOF_LORAWAN_MQTT_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(_env("COLDPROOF_LORAWAN_MQTT_PORT", "0")))
    ap.add_argument("--user", default=_env("COLDPROOF_LORAWAN_MQTT_USER", ""))
    ap.add_argument("--password", default=_env("COLDPROOF_LORAWAN_MQTT_PASSWORD", ""))
    ap.add_argument("--tls", action="store_true",
                    default=bool(_env("COLDPROOF_LORAWAN_MQTT_CA")))
    ap.add_argument("--ca", default=_env("COLDPROOF_LORAWAN_MQTT_CA", ""))
    ap.add_argument("--topic", default=_env("COLDPROOF_LORAWAN_TOPIC", DEFAULT_TOPIC))
    ap.add_argument("--backend", default=_env("COLDPROOF_BACKEND_URL", "http://127.0.0.1:8000"))
    ap.add_argument("--origin", default="hardware",
                    help="probe_origin for readings whose device has no probe_origin tag")
    ap.add_argument("--allow-plaintext-lan", action="store_true",
                    help="Permit an unencrypted connection to a broker on another machine")
    args = ap.parse_args(argv)
    if not args.port:
        args.port = 8883 if args.tls else 1883
    return args


def main(argv=None) -> int:  # pragma: no cover - exercised on a real broker
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [LORAWAN] %(message)s")
    args = parse_args(argv)
    if not args.tls and not _is_loopback(args.host) and not args.allow_plaintext_lan:
        print(f"Refusing an unencrypted connection to {args.host}. ChirpStack's broker is "
              "normally on this same server (127.0.0.1). For a broker elsewhere, use --tls "
              "with --ca, or pass --allow-plaintext-lan on a closed network.", file=sys.stderr)
        return 3
    import paho.mqtt.client as mqtt
    import requests

    session = requests.Session()
    token = (os.environ.get("COLDPROOF_INGEST_TOKEN")
             or os.environ.get("COLDPROOF_SERVICE_TOKEN") or "").strip()
    if token:
        session.headers["Authorization"] = f"Bearer {token}"
    base = args.backend.rstrip("/")
    seen = SeenSamples()

    def post(path: str, body: dict):
        who = body.get("asset_id") or body.get("room_id")
        try:
            r = session.post(base + path, json=body, timeout=10)
        except requests.RequestException as exc:
            raise ServiceUnavailable(f"service unreachable ({exc.__class__.__name__})") from exc
        if r.status_code in (401, 403) or r.status_code >= 500:
            # A wrong token or a sick service: hold the reading and retry, so a
            # configuration slip loses nothing once it is put right.
            raise ServiceUnavailable(f"service answered {r.status_code} for {who}")
        if r.status_code >= 400:
            # The service will never accept this one (an unregistered asset or
            # room, a value it rejects): log it and move on.
            logger.warning("%s %s refused (%s): %s", path, who, r.status_code, r.text[:160])
        return r

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id="coldproof-lorawan-bridge", clean_session=False)
    if args.user:
        client.username_pw_set(args.user, args.password)
    if args.tls:
        client.tls_set_context(ssl.create_default_context(cafile=args.ca or None))

    def on_connect(c, _u, _flags, reason_code, _props):
        if reason_code.is_failure:
            logger.error("Broker refused the connection: %s", reason_code)
            return
        c.subscribe(args.topic, qos=1)
        logger.info("Connected to %s:%s, subscribed to %s", args.host, args.port, args.topic)

    def on_message(_c, _u, msg):
        try:
            event = json.loads(msg.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            logger.warning("Not JSON on %s. Is ChirpStack's MQTT integration set to json=true?",
                           msg.topic)
            return
        # Hold this uplink until the service has stored it. While we wait the
        # broker keeps later uplinks in this bridge's persistent session (QoS 1,
        # clean_session=False), so a service outage delays readings, never
        # loses them.
        wait = 5
        while True:
            try:
                result = handle_event(event, post, seen, args.origin)
                break
            except ServiceUnavailable as exc:
                logger.error("%s; holding the uplink and retrying in %d s.", exc, wait)
                time.sleep(wait)
                wait = min(wait * 2, 60)
        if result["error"]:
            logger.warning("%s: %s", result["dev_eui"], result["error"])
        else:
            logger.info("%s %s: %d posted, %d duplicate%s%s", result["kind"], result["id"],
                        result["posted"], result["duplicates"],
                        ", LOCAL ALARM SOUNDING" if result.get("alarm") else "",
                        " (backlog)" if result.get("backlog") else "")

    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=60)
    client.connect(args.host, args.port, keepalive=60)
    try:
        client.loop_forever()
    except KeyboardInterrupt:
        client.disconnect()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
