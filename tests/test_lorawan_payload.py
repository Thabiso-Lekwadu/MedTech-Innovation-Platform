"""The LoRaWAN payload: one format, three implementations that must agree.

The Python module is the reference. The node firmware's C encoder
(hardware/lorawan_node/payload.h) and the ChirpStack console codec
(deploy/lorawan/codec/coldproof_codec.js) are checked against it on the same
bytes, so a change to one that is not made to the others fails here, not in a
hospital.
"""
from __future__ import annotations

import json
import random
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from coldproof_sa.lib.lorawan_payload import (
    MAX_SAMPLES, Batch, PayloadError, decode, encode, parse_time)

ROOT = Path(__file__).resolve().parents[1]
PAYLOAD_H = ROOT / "hardware" / "lorawan_node" / "payload.h"
CODEC_JS = ROOT / "deploy" / "lorawan" / "codec" / "coldproof_codec.js"


def _random_batch(rng: random.Random) -> Batch:
    n = rng.randint(1, MAX_SAMPLES)
    temps = [None if rng.random() < 0.1 else round(rng.uniform(-30, 45), 2) for _ in range(n)]
    return Batch(temps_c=temps, boot_id=rng.randrange(65536), first_seq=rng.randrange(2**32 - n),
                 age_s=rng.randrange(0, 200_000), interval_s=rng.choice([30, 60, 120]),
                 sensor=rng.choice(["tmp117", "dht22", None]),
                 mains=[rng.random() < 0.7 for _ in range(n)] if rng.random() < 0.8 else None,
                 ambient_c=round(rng.uniform(5, 40), 2) if rng.random() < 0.3 else None,
                 alarm=rng.random() < 0.2, probe_fault=any(t is None for t in temps),
                 backlog=rng.random() < 0.2)


def test_every_field_survives_a_round_trip():
    rng = random.Random(1)
    for _ in range(500):
        b = _random_batch(rng)
        assert decode(encode(b)) == b


def test_the_largest_batch_fits_the_slowest_data_rate():
    b = Batch(temps_c=[4.0] * MAX_SAMPLES, boot_id=1, first_seq=0, age_s=0, interval_s=60,
              sensor="tmp117", mains=[True] * MAX_SAMPLES, ambient_c=22.0)
    assert len(encode(b)) <= 51          # EU868 DR0 (SF12) maximum application payload


@pytest.mark.parametrize("data,reason", [
    (b"\x02" + bytes(17), "version"),
    (bytes([1, 0, 1, 0]) + bytes(14), "sample count"),
    (bytes([1, 0, 1, 13]) + bytes(40), "sample count"),
    (bytes([1, 0, 1, 2]) + bytes(10) + b"\x00\x3c" + bytes(3), "expected"),
    (bytes([1, 0, 1, 2]) + bytes(10) + b"\x00\x00" + bytes(4), "zero interval"),
    (b"\x01\x00", "too short"),
])
def test_malformed_payloads_are_refused_with_the_reason(data, reason):
    with pytest.raises(PayloadError, match=reason):
        decode(data)


def test_each_sample_is_placed_on_its_own_measurement_time():
    b = Batch(temps_c=[4.0, 4.1, 4.2], boot_id=7, first_seq=100, age_s=90, interval_s=60,
              mains=[True, True, False])
    rx = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
    s = b.samples(rx)
    assert [x["measured_at"] for x in s] == [rx - timedelta(seconds=210),
                                             rx - timedelta(seconds=150),
                                             rx - timedelta(seconds=90)]
    assert [x["seq"] for x in s] == [100, 101, 102]
    assert [x["mains_power"] for x in s] == [True, True, False]


def test_chirpstack_times_with_nanoseconds_are_read():
    t = parse_time("2022-07-18T09:34:15.775023242+00:00")
    assert t == datetime(2022, 7, 18, 9, 34, 15, 775023, tzinfo=timezone.utc)
    assert parse_time("2026-10-25T10:00:00Z").tzinfo is not None
    assert parse_time("not a time") is None


# --- the node's C encoder ----------------------------------------------------
HARNESS = r"""
#include <stdio.h>
#include "payload.h"
int main(void) {
  int nb;
  if (scanf("%d", &nb) != 1) return 1;
  for (int k = 0; k < nb; k++) {
    cp_batch_t b = {0};
    unsigned flags, sensor, n, boot, interval, mask; unsigned long seq, age; int amb, extra;
    if (scanf("%u %u %u %u %lu %lu %u %u %d %d", &flags, &sensor, &n, &boot, &seq, &age,
              &interval, &mask, &amb, &extra) != 10) return 2;
    b.flags = flags; b.sensor = sensor; b.n = n; b.boot_id = boot; b.first_seq = seq;
    b.interval_s = interval; b.mains_mask = mask; b.ambient = amb;
    for (unsigned i = 0; i < n; i++) { double t; scanf("%lf", &t);
      b.temps[i] = (t < -1000) ? CP_MISSING : cp_centi((float)t); }
    unsigned char out[64]; size_t len = cp_encode(&b, age, extra, out, sizeof out);
    for (size_t i = 0; i < len; i++) printf("%02x", out[i]);
    printf("\n");
  }
  return 0;
}
"""


@pytest.mark.skipif(shutil.which("cc") is None, reason="no C compiler")
def test_the_firmware_encoder_produces_the_reference_bytes(tmp_path):
    exe = tmp_path / "enc"
    (tmp_path / "h.c").write_text(HARNESS)
    subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-I", str(PAYLOAD_H.parent),
                    str(tmp_path / "h.c"), "-lm", "-o", str(exe)], check=True)
    rng = random.Random(2)
    batches, lines = [], []
    for _ in range(300):
        b = _random_batch(rng)
        # The node sets the backlog flag at send time; the rest at batch time.
        base = ((1 if b.mains is not None else 0) | (2 if b.alarm else 0)
                | (4 if b.ambient_c is not None else 0) | (8 if b.probe_fault else 0))
        extra = 16 if b.backlog else 0
        mask = sum(1 << i for i, on in enumerate(b.mains or []) if on)
        amb = int(round(b.ambient_c * 100)) if b.ambient_c is not None else -32768
        code = {"tmp117": 1, "dht22": 2}.get(b.sensor, 0)
        temps = " ".join("-9999" if t is None else repr(t) for t in b.temps_c)
        lines.append(f"{base} {code} {b.n} {b.boot_id} {b.first_seq} {b.age_s} "
                     f"{b.interval_s} {mask} {amb} {extra} {temps}")
        batches.append(b)
    out = subprocess.run([str(exe)], input=f"{len(lines)}\n" + "\n".join(lines),
                         capture_output=True, text=True, check=True).stdout.split()
    assert len(out) == len(batches)
    for b, hexed in zip(batches, out):
        assert bytes.fromhex(hexed) == encode(b), b


# --- the ChirpStack console codec ---------------------------------------------
@pytest.mark.skipif(shutil.which("node") is None, reason="no Node.js")
def test_the_chirpstack_codec_reads_what_the_reference_reads():
    rng = random.Random(3)
    cases = []
    for _ in range(200):
        b = _random_batch(rng)
        cases.append({"port": rng.choice([1, 2]), "hex": encode(b).hex(), "batch": b})
    script = ("const c=require(" + json.dumps(str(CODEC_JS)) + ");"
              "const cases=JSON.parse(require('fs').readFileSync(0,'utf8'));"
              "console.log(JSON.stringify(cases.map(x=>c.decodeUplink("
              "{fPort:x.port,bytes:[...Buffer.from(x.hex,'hex')]}))));")
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True,
                         input=json.dumps([{"port": c["port"], "hex": c["hex"]} for c in cases]))
    for case, res in zip(cases, json.loads(out.stdout)):
        b, d = case["batch"], res["data"]
        assert d["temps_c"] == b.temps_c
        assert d["mains"] == b.mains and d["ambient_c"] == b.ambient_c
        assert (d["boot_id"], d["first_seq"], d["age_s"], d["interval_s"]) == (
            b.boot_id, b.first_seq, b.age_s, b.interval_s)
        assert (d["alarm"], d["probe_fault"], d["backlog"], d["sensor"]) == (
            b.alarm, b.probe_fault, b.backlog, b.sensor)
        assert d["role"] == ("fridge" if case["port"] == 1 else "room")
    bad = subprocess.run(["node", "-e", "const c=require(" + json.dumps(str(CODEC_JS)) + ");"
                          "console.log(JSON.stringify(c.decodeUplink({fPort:9,bytes:[1]})))"],
                         capture_output=True, text=True, check=True)
    assert "errors" in json.loads(bad.stdout)
