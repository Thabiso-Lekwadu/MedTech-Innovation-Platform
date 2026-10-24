"""ChirpStack uplinks into the service: identity, timing, duplicates, end to end.

The end-to-end test sends a whole power cut as LoRaWAN uplinks (a fridge probe
node and a room sensor, five readings a batch) through the bridge into the
service, and checks the digital twin learns from it exactly as it does from a
Wi-Fi node: the warming rate fitted against the room, and the latent reserve
measured from the mains signal.
"""
from __future__ import annotations

import base64
import importlib
import math
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.lorawan_bridge import (  # noqa: E402
    SeenSamples, ServiceUnavailable, handle_event, identify)
from coldproof_sa.lib.lorawan_payload import Batch, encode  # noqa: E402
from coldproof_sa.lib.storage_risk import scaled_reserve_hours  # noqa: E402

RX = datetime(2026, 10, 25, 10, 0, 0, tzinfo=timezone.utc)


def _event(batch: Batch, port: int, rx: datetime, name="F-1", tags=None, dev="70b3d57ed0000001"):
    """A ChirpStack v4 `up` event, in the shape its MQTT integration publishes."""
    return {"deviceInfo": {"tenantId": "t", "applicationId": "a", "deviceName": name,
                           "devEui": dev, "tags": tags if tags is not None else {}},
            "devAddr": "00189440", "fCnt": 7, "fPort": port, "dr": 5,
            "data": base64.b64encode(encode(batch)).decode(),
            "rxInfo": [{"gatewayId": "0016c001f153a14c", "rssi": -80, "snr": 7.5}],
            # ChirpStack writes nanoseconds: nine digits after the second.
            "time": rx.strftime("%Y-%m-%dT%H:%M:%S.") + f"{rx.microsecond:06d}789+00:00"}


def _collect():
    posts = []
    return posts, lambda path, body: posts.append((path, body))


def test_a_fridge_batch_becomes_one_reading_per_sample_on_its_own_time():
    posts, post = _collect()
    b = Batch(temps_c=[4.0, 4.2, None, 4.5], boot_id=3, first_seq=10, age_s=30, interval_s=60,
              sensor="tmp117", mains=[True, True, True, False], ambient_c=23.5)
    out = handle_event(_event(b, 1, RX, tags={"asset_id": "PHARM-ILR-01"}), post, SeenSamples())
    assert out["posted"] == 3 and out["skipped"] == 1 and out["error"] is None
    rx = RX
    assert [p[0] for p in posts] == ["/v1/telemetry/incoming"] * 3
    bodies = [p[1] for p in posts]
    assert [x["temperature"] for x in bodies] == [4.0, 4.2, 4.5]
    assert bodies[0]["timestamp"] == pytest.approx((rx - timedelta(seconds=210)).timestamp())
    assert bodies[-1]["timestamp"] == pytest.approx((rx - timedelta(seconds=30)).timestamp())
    assert [x["mains_power"] for x in bodies] == [True, True, False]
    assert bodies[-1]["ambient_temperature"] == 23.5 and "ambient_temperature" not in bodies[0]
    assert all(x["asset_id"] == "PHARM-ILR-01" and x["sensor"] == "tmp117"
               and x["probe_origin"] == "hardware" for x in bodies)


def test_a_room_sensor_batch_goes_to_the_room_endpoint():
    posts, post = _collect()
    b = Batch(temps_c=[22.0, None], boot_id=1, first_seq=0, age_s=0, interval_s=60,
              mains=[True, False])
    out = handle_event(_event(b, 2, RX, name="PHARM-VACC-ROOM"), post, SeenSamples())
    assert out["kind"] == "room" and out["posted"] == 2
    assert posts[0] == ("/v1/telemetry/room", {"room_id": "PHARM-VACC-ROOM",
                                               "timestamp": pytest.approx(posts[0][1]["timestamp"]),
                                               "probe_origin": "hardware", "temperature": 22.0,
                                               "mains_power": True})
    assert "temperature" not in posts[1][1] and posts[1][1]["mains_power"] is False


def test_a_resent_batch_is_not_stored_twice():
    posts, post = _collect()
    seen = SeenSamples()
    b = Batch(temps_c=[4.0, 4.1, 4.2], boot_id=9, first_seq=50, age_s=10, interval_s=60)
    handle_event(_event(b, 1, RX), post, seen)
    resent = Batch(temps_c=[4.1, 4.2, 4.3], boot_id=9, first_seq=51, age_s=400, interval_s=60,
                   backlog=True)
    out = handle_event(_event(resent, 1, RX + timedelta(seconds=390)), post, seen)
    assert out["duplicates"] == 2 and out["posted"] == 1 and len(posts) == 4
    # A reboot (new boot id) starts a new sequence: nothing is mistaken for a resend.
    again = Batch(temps_c=[4.0], boot_id=10, first_seq=50, age_s=0, interval_s=60)
    assert handle_event(_event(again, 1, RX), post, seen)["posted"] == 1


def test_a_service_outage_holds_the_uplink_and_the_retry_sends_only_what_is_missing():
    """The bridge retries an event whose posts failed part-way. Samples already
    stored are not sent again; the rest are, and nothing is lost."""
    posts, calls = [], {"n": 0}

    def flaky(path, body):
        calls["n"] += 1
        if calls["n"] == 3:
            raise ServiceUnavailable("service unreachable")
        posts.append(body["sequence"])

    seen = SeenSamples()
    ev = _event(Batch(temps_c=[4.0, 4.1, 4.2, 4.3], boot_id=5, first_seq=20, age_s=0,
                      interval_s=60), 1, RX)
    with pytest.raises(ServiceUnavailable):
        handle_event(ev, flaky, seen)
    assert posts == [20, 21]
    out = handle_event(ev, flaky, seen)
    assert posts == [20, 21, 22, 23] and out["posted"] == 2 and out["duplicates"] == 2


@pytest.mark.parametrize("port,tags,name,error", [
    (3, {}, "X", "not a ColdProof port"),
    (1, {"room_id": "R"}, "X", "tagged as a room"),
    (2, {"asset_id": "F"}, "X", "tagged as a fridge"),
    (1, {}, "", "no asset_id"),
])
def test_uplinks_that_cannot_be_placed_are_reported_not_guessed(port, tags, name, error):
    ev = _event(Batch(temps_c=[4.0], boot_id=1, first_seq=0, age_s=0, interval_s=60),
                1, RX, name=name, tags=tags)
    ev["fPort"] = port
    with pytest.raises(ValueError, match=error):
        identify(ev)
    posts, post = _collect()
    assert handle_event(ev, post, SeenSamples())["error"]
    assert posts == []


def test_a_garbled_payload_is_reported_and_nothing_is_posted():
    posts, post = _collect()
    ev = _event(Batch(temps_c=[4.0], boot_id=1, first_seq=0, age_s=0, interval_s=60), 1, RX)
    ev["data"] = base64.b64encode(b"\x07garbage").decode()
    out = handle_event(ev, post, SeenSamples())
    assert out["error"] and posts == []


def test_a_device_tag_can_mark_bench_readings_so_they_never_count_as_evidence():
    posts, post = _collect()
    ev = _event(Batch(temps_c=[4.0], boot_id=1, first_seq=0, age_s=0, interval_s=60), 1, RX,
                tags={"asset_id": "F", "probe_origin": "bench"})
    handle_event(ev, post, SeenSamples())
    assert posts[0][1]["probe_origin"] == "bench"


# --- end to end ------------------------------------------------------------------
@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("COLDPROOF_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("COLDPROOF_DB", str(tmp_path / "coldproof.sqlite3"))
    monkeypatch.setenv("COLDPROOF_AUTOCAL", "1")
    monkeypatch.setenv("COLDPROOF_AUTOCAL_EVERY", "1")
    monkeypatch.setenv("COLDPROOF_AUTOCAL_MIN_INTERVAL_S", "0")
    monkeypatch.setenv("COLDPROOF_FORECAST", "0")
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    importlib.import_module("coldproof_sa.lib.store").reset_store()
    sys.modules.pop("app.backend", None)
    backend = importlib.import_module("app.backend")
    monkeypatch.setattr(backend, "_ambient_cached", lambda facility_id: 35.0)   # outdoors
    from fastapi.testclient import TestClient
    with TestClient(backend.app) as client:
        client.backend = backend
        yield client
    importlib.import_module("coldproof_sa.lib.store").reset_store()
    sys.modules.pop("app.backend", None)


def test_a_power_cut_sent_over_lorawan_teaches_the_twin(api):
    """Readings a minute, batches of five, a 10 h cut in a 22 degC room: the
    twin fits k against the room (not the 35 degC outdoors) and measures the
    latent reserve from the room sensor's mains signal."""
    assert api.post("/v1/rooms", json={"room_id": "VACC-ROOM", "facility_id": "CLIN-KZN-01"}
                    ).status_code == 200
    r = api.post("/v1/assets", json={"asset_id": "F-1", "facility_id": "CLIN-KZN-01",
                                     "kind": "domestic_refrigerator", "product": "opv",
                                     "doses": 10, "k_per_hour": 0.8, "latent_reserve_hours": 1.5})
    assert r.status_code == 200, r.text

    def post(path, body):
        resp = api.post(path, json=body)
        assert resp.status_code in (200, 202), resp.text

    room_c, k, rated = 22.0, 1.3, 3.0          # the registered guess is k = 0.8
    plateau = scaled_reserve_hours(rated, 43.0, 5.0, room_c)
    pre, cut, post_h = 2.0, 10.0, 1.0
    minutes = int((pre + cut + post_h) * 60)
    start = datetime.now(timezone.utc) - timedelta(minutes=minutes + 5)
    fridge, room, seen = [], [], SeenSamples()
    temp = 5.0
    for i in range(minutes):
        h = i / 60.0
        powered = not (pre <= h < pre + cut)
        if powered and h >= pre + cut:
            temp = max(5.0, temp - 2.0)
        elif not powered:
            off = h - pre
            temp = 5.0 if off <= plateau else room_c + (5.0 - room_c) * math.exp(-k * (off - plateau))
        fridge.append((round(temp, 2), powered))
        room.append((room_c, powered))
    for samples, port, name, dev in ((room, 2, "VACC-ROOM", "a1"), (fridge, 1, "F-1", "b2")):
        for j in range(0, minutes, 5):
            chunk = samples[j:j + 5]
            newest = start + timedelta(minutes=j + len(chunk) - 1)
            b = Batch(temps_c=[c[0] for c in chunk], boot_id=42, first_seq=j, age_s=4,
                      interval_s=60, sensor="tmp117", mains=[c[1] for c in chunk])
            ev = _event(b, port, newest + timedelta(seconds=4), name=name, dev=dev)
            out = handle_event(ev, post, seen)
            assert out["error"] is None, out
    twin = api.get("/v1/twins/F-1").json()
    assert twin["calibrations_accepted"] >= 1
    assert twin["k"]["value"] == pytest.approx(k, rel=0.15)
    res = twin["latent_reserve"]
    assert res["status"] == "measured" and res["history"][-1]["ambient_source"] == "room_sensor"
    assert res["history"][-1]["plateau_hours"] == pytest.approx(plateau, abs=0.2)
    # The whole series arrived, each reading once.
    assert len(api.backend._db().readings_for("F-1", limit=5000)) == minutes


def test_blank_settings_in_env_mean_the_defaults(monkeypatch):
    """`.env.template` ships the LoRaWAN lines empty; an empty line must not
    become an empty host or a crash on an empty port."""
    from app.lorawan_bridge import parse_args
    for name in ("HOST", "PORT", "USER", "PASSWORD", "CA"):
        monkeypatch.setenv(f"COLDPROOF_LORAWAN_MQTT_{name}", "")
    monkeypatch.setenv("COLDPROOF_LORAWAN_TOPIC", "")
    a = parse_args([])
    assert (a.host, a.port, a.tls, a.topic) == ("127.0.0.1", 1883, False,
                                                "application/+/device/+/event/up")
