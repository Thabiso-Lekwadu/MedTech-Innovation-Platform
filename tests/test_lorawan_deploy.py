"""The LoRaWAN server stack, the firmware and the bridge must describe the same system.

These are cheap static checks on files a technician copies to a hospital
server: one region (EU868), nothing management-facing published beyond the
server itself, no default secrets, and the event format the bridge reads.
A change that breaks one of them would otherwise first show up on site.
"""
from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
LORA = ROOT / "deploy" / "lorawan"
NODE = ROOT / "hardware" / "lorawan_node"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _compose():
    return yaml.safe_load((LORA / "docker-compose.yml").read_text())


def _chirpstack():
    return tomllib.loads((LORA / "configuration" / "chirpstack" / "chirpstack.toml").read_text())


def test_only_the_gateway_ports_are_open_to_the_hospital_network():
    open_to_lan = set()
    for name, svc in _compose()["services"].items():
        for port in svc.get("ports", []):
            if not str(port).startswith("127.0.0.1:"):
                open_to_lan.add((name, str(port)))
    assert open_to_lan == {("chirpstack-gateway-bridge", "1700:1700/udp"),
                           ("chirpstack-gateway-bridge-basicstation", "3001:3001")}


def test_chirpstack_does_not_take_the_platform_or_service_ports():
    host_ports = set()
    for svc in _compose()["services"].values():
        for p in svc.get("ports", []):
            parts = str(p).split("/")[0].split(":")
            host_ports.add(int(parts[-2]))          # [ip:]host:container
    assert not host_ports & {8000, 8080}            # the service and the platform
    assert 8081 in host_ports                       # the ChirpStack console


def test_secrets_come_from_the_env_file_never_the_upstream_defaults():
    text = (LORA / "docker-compose.yml").read_text() + (
        LORA / "configuration" / "chirpstack" / "chirpstack.toml").read_text()
    assert "you-must-replace-this" not in text
    assert "POSTGRES_PASSWORD=chirpstack" not in text and "chirpstack:chirpstack@" not in text
    cfg = _chirpstack()
    assert cfg["api"]["secret"] == "$CHIRPSTACK_API_SECRET"
    assert "$POSTGRES_PASSWORD" in cfg["postgresql"]["dsn"]
    template = (LORA / "lorawan.env.template").read_text()
    assert re.search(r"^POSTGRES_PASSWORD=$", template, re.M)
    assert re.search(r"^CHIRPSTACK_API_SECRET=$", template, re.M)
    assert "deploy/lorawan/lorawan.env" in (ROOT / ".gitignore").read_text()


def test_one_region_eu868_end_to_end():
    assert _chirpstack()["network"]["enabled_regions"] == ["eu868"]
    region = tomllib.loads((LORA / "configuration" / "chirpstack" / "region_eu868.toml").read_text())
    assert region["regions"][0]["common_name"] == "EU868"
    assert region["regions"][0]["gateway"]["backend"]["mqtt"]["topic_prefix"] == "eu868"
    bridge_env = " ".join(_compose()["services"]["chirpstack-gateway-bridge"]["environment"])
    assert "eu868/gateway/" in bridge_env
    assert re.search(r"#define\s+LORAWAN_REGION\s+EU868\b", (NODE / "config.h").read_text())


def test_events_are_json_on_the_topic_the_bridge_reads():
    from app.lorawan_bridge import DEFAULT_TOPIC
    cfg = _chirpstack()
    assert cfg["integration"]["enabled"] == ["mqtt"] and cfg["integration"]["mqtt"]["json"] is True
    assert DEFAULT_TOPIC == "application/+/device/+/event/up"


def test_firmware_ports_and_payload_limits_match_the_reference():
    from coldproof_sa.lib import lorawan_payload as p
    h = (NODE / "payload.h").read_text()
    assert re.search(rf"#define\s+CP_FPORT_FRIDGE\s+{p.FPORT_FRIDGE}\b", h)
    assert re.search(rf"#define\s+CP_FPORT_ROOM\s+{p.FPORT_ROOM}\b", h)
    assert re.search(rf"#define\s+CP_MAX_SAMPLES\s+{p.MAX_SAMPLES}\b", h)
    per = int(re.search(r"#define\s+SAMPLES_PER_UPLINK\s+(\d+)", (NODE / "config.h").read_text())[1])
    assert 1 <= per <= p.MAX_SAMPLES


def test_the_secrets_helper_writes_what_the_firmware_expects(tmp_path):
    sys.path.insert(0, str(NODE))
    try:
        import make_secrets
    finally:
        sys.path.remove(str(NODE))
    out = tmp_path / "secrets.h"
    assert make_secrets.main(["--dev-eui", "70-B3-D5-7E-D0-00-12-34",
                              "--app-key", "2b7e151628aed2a6abf7158809cf4f3c",
                              "--nwk-key", "00 01 02 03 04 05 06 07 08 09 0a 0b 0c 0d 0e 0f",
                              "--out", str(out)]) == 0
    text = out.read_text()
    assert "#define SECRET_DEV_EUI    0x70b3d57ed0001234ULL" in text
    assert "0x2b, 0x7e, 0x15, 0x16" in text and "0x0e, 0x0f" in text
    for name in ("SECRET_JOIN_EUI", "SECRET_DEV_EUI", "SECRET_APP_KEY", "SECRET_NWK_KEY"):
        assert f"#define {name}" in text
    with pytest.raises(ValueError, match="16 bytes"):
        make_secrets.render("70b3d57ed0001234", "abcd", "00" * 16)
    with pytest.raises(ValueError, match="all zeros"):
        make_secrets.render("00" * 8, "11" * 16, "22" * 16)
