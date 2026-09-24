"""Traccar → ColdProof SA position bridge.

There are two ways to get a van's position into this system, and they suit
different deployments. Both are supported; neither is a fallback for the other.

**1. Direct (no Traccar server).** Point the Traccar Client phone app at the
backend's OsmAnd endpoint and you are done:

    Server URL:  http://<backend-host>:8000/v1/telematics/incoming
    Identifier:  the asset id, or a device id mapped in
                 `parameters.yml: telematics.devices`

Nothing else to run, nothing else to host. Right for a pilot, a demo, or a
single depot.

**2. Polled (a Traccar server already exists).** A province running Traccar for
its whole fleet is not going to re-point its drivers' phones at a prototype. This
module polls that server's REST API and forwards each vehicle's latest fix,
leaving Traccar as the system of record for the fleet and ColdProof SA as a
consumer of it. That is the correct shape: the cold chain should not own vehicle
tracking.

    python -m app.traccar_client --server https://traccar.example.org \\
        --user dispatch@example.org --password '...' --interval 20

Credentials come from the environment by preference, `TRACCAR_URL`,
`TRACCAR_USER`, `TRACCAR_PASSWORD`, or `TRACCAR_TOKEN`, and are never written
to a config file in this repository.

A device is attached to an asset only through the explicit map in
`parameters.yml: telematics.devices` (or `--map`). An unmapped device is
forwarded under its own name and flagged, never guessed onto a vehicle: a
position attached to the wrong consignment is worse than no position, because it
looks like an answer.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

import requests

# Load `.env` before the module-level os.environ reads below and before main()
# builds its argparse defaults. `.env.example` documents TRACCAR_URL / _USER /
# _PASSWORD / _TOKEN, but this process imports nothing from `coldproof_sa`, and
# the codebase's only `load_dotenv()` is a module-level side effect of importing
# `weather_engine`, so without this the polling client silently ignored every
# Traccar credential in the file. setdefault semantics: a real environment
# variable still wins over the file.
try:
    from coldproof_sa.lib.weather_engine import load_dotenv
except ImportError:  # pragma: no cover - client still runs on a real environment
    def load_dotenv(*_args, **_kwargs) -> bool:
        return False

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s [TRACCAR] %(message)s")
logger = logging.getLogger("coldproof.traccar")

DEFAULT_BACKEND = os.environ.get("COLDPROOF_BACKEND_URL", "http://127.0.0.1:8000")
DEFAULT_SERVER = os.environ.get("TRACCAR_URL", "")

# Traccar reports speed in knots, like the OsmAnd protocol.
KNOTS_TO_KMH = 1.852


def load_device_map(explicit: str | None) -> dict[str, str]:
    """`--map '{"862...": "VAN-01"}'`, else parameters.yml, else empty."""
    if explicit:
        try:
            return {str(k): str(v) for k, v in json.loads(explicit).items()}
        except json.JSONDecodeError as exc:
            logger.error("--map is not valid JSON: %s", exc)
            return {}

    params = Path("conf/base/parameters.yml")
    if not params.exists():
        return {}
    try:
        import yaml

        block = (yaml.safe_load(params.read_text(encoding="utf-8")) or {}).get("telematics", {})
        return {str(k): str(v) for k, v in (block.get("devices") or {}).items()}
    except Exception as exc:
        logger.warning("Could not read telematics.devices (%s).", exc)
        return {}


class TraccarSession:
    """Authenticated access to a Traccar server's REST API."""

    def __init__(self, base_url: str, user: str = "", password: str = "",
                 token: str = "", verify_tls: bool = True):
        self.base = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.verify = verify_tls
        self.token = token
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"
        elif user:
            # Traccar's session endpoint sets a cookie the rest of the API uses.
            resp = self.session.post(f"{self.base}/api/session",
                                     data={"email": user, "password": password},
                                     timeout=15)
            if not resp.ok:
                raise RuntimeError(
                    f"Traccar rejected the login ({resp.status_code}). Check "
                    f"TRACCAR_USER / TRACCAR_PASSWORD, and that the account can "
                    f"read positions.")
            logger.info("Authenticated to %s as %s.", self.base, user)
        else:
            raise RuntimeError(
                "Traccar needs credentials: --user/--password, or --token, or "
                "the TRACCAR_USER / TRACCAR_PASSWORD / TRACCAR_TOKEN environment "
                "variables.")

    def devices(self) -> list[dict]:
        resp = self.session.get(f"{self.base}/api/devices", timeout=15)
        resp.raise_for_status()
        return resp.json()

    def positions(self) -> list[dict]:
        """Latest position per device."""
        resp = self.session.get(f"{self.base}/api/positions", timeout=15)
        resp.raise_for_status()
        return resp.json()


def to_iso_epoch(value) -> float | None:
    """Traccar timestamps are ISO-8601 with a Z."""
    if not value:
        return None
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def forward(backend: str, asset_id: str, position: dict, device_name: str,
            session: requests.Session) -> bool:
    attributes = position.get("attributes") or {}
    body = {
        "asset_id": asset_id,
        "lat": float(position["latitude"]),
        "lon": float(position["longitude"]),
        # Knots on the wire; km/h in this system. Getting this wrong overstates
        # every speed by 85% and makes a late consignment look on time.
        "speed_kmh": round(float(position.get("speed") or 0.0) * KNOTS_TO_KMH, 2),
        "bearing_deg": position.get("course"),
        "timestamp": to_iso_epoch(position.get("fixTime") or position.get("deviceTime")),
        "source": "traccar",
        "device_id": device_name,
        "accuracy_m": position.get("accuracy"),
        "battery_pct": attributes.get("batteryLevel"),
    }
    try:
        resp = session.post(f"{backend.rstrip('/')}/v1/fleet/position",
                            json=body, timeout=10)
        if resp.ok:
            return True
        logger.warning("%s backend %s: %s", asset_id, resp.status_code, resp.text[:140])
    except requests.RequestException as exc:
        logger.warning("%s backend unreachable (%s), is the API running?", asset_id, exc)
    return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Poll a Traccar server for fleet positions.")
    ap.add_argument("--server", default=DEFAULT_SERVER,
                    help="Traccar base URL, e.g. https://traccar.example.org")
    ap.add_argument("--user", default=os.environ.get("TRACCAR_USER", ""))
    ap.add_argument("--password", default=os.environ.get("TRACCAR_PASSWORD", ""))
    ap.add_argument("--token", default=os.environ.get("TRACCAR_TOKEN", ""))
    ap.add_argument("--backend", default=DEFAULT_BACKEND)
    ap.add_argument("--interval", type=float, default=20.0,
                    help="Seconds between polls. Traccar updates on the device's "
                         "own reporting interval, so polling faster than that "
                         "only adds load.")
    ap.add_argument("--map", dest="device_map", default=None,
                    help='JSON device-id -> asset-id, e.g. \'{"862...": "VAN-01"}\'')
    ap.add_argument("--once", action="store_true", help="Poll once and exit.")
    ap.add_argument("--insecure", action="store_true",
                    help="Skip TLS verification. Only for a self-signed lab server.")
    args = ap.parse_args(argv)

    if not args.server:
        print("A Traccar server URL is required: --server, or TRACCAR_URL.\n\n"
              "If you have no Traccar server, you do not need this at all, point\n"
              "the Traccar Client app directly at the backend:\n\n"
              "    Server URL: <backend>/v1/telematics/incoming\n"
              "    Identifier: the asset id\n", file=sys.stderr)
        return 2

    if args.insecure:
        logger.warning("TLS verification DISABLED. Fleet positions are personal "
                       "data about identifiable drivers under POPIA; do this only "
                       "against a lab server on a trusted network.")

    device_map = load_device_map(args.device_map)
    logger.info("Device map: %s", device_map or "(empty, devices keep their own ids)")

    try:
        traccar = TraccarSession(args.server, args.user, args.password, args.token,
                                 verify_tls=not args.insecure)
    except (RuntimeError, requests.RequestException) as exc:
        logger.error("%s", exc)
        return 1

    session = requests.Session()
    _tok = (os.environ.get("COLDPROOF_INGEST_TOKEN") or os.environ.get("COLDPROOF_SERVICE_TOKEN") or "").strip()
    if _tok:
        session.headers["Authorization"] = f"Bearer {_tok}"
    seen: dict[int, str] = {}
    unmapped_warned: set[str] = set()

    while True:
        try:
            devices = {d["id"]: d for d in traccar.devices()}
            positions = traccar.positions()
        except requests.RequestException as exc:
            logger.warning("Traccar unreachable (%s), retrying in %.0fs.",
                           exc, args.interval)
            time.sleep(args.interval)
            continue

        forwarded = 0
        for position in positions:
            device = devices.get(position.get("deviceId"), {})
            name = device.get("uniqueId") or device.get("name") or str(position.get("deviceId"))
            asset_id = device_map.get(name) or device_map.get(str(device.get("name"))) or name
            if asset_id == name and name not in device_map and name not in unmapped_warned:
                unmapped_warned.add(name)
                logger.warning(
                    "Device '%s' is not in telematics.devices. Its fixes are "
                    "forwarded under that name and attached to no vehicle, map "
                    "it rather than letting it be guessed at.", name)

            key = position.get("id")
            signature = f"{position.get('fixTime')}"
            if seen.get(position.get("deviceId")) == signature:
                continue                      # nothing new from this device
            seen[position.get("deviceId")] = signature

            if forward(args.backend, asset_id, position, name, session):
                forwarded += 1
                logger.info("%-16s %.5f, %.5f  %5.1f km/h  (device %s)",
                            asset_id, position["latitude"], position["longitude"],
                            float(position.get("speed") or 0.0) * KNOTS_TO_KMH, name)

        if forwarded == 0:
            logger.debug("No new fixes this poll.")
        if args.once:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
