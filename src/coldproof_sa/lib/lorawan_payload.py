"""The ColdProof LoRaWAN uplink payload: one definition, three implementations.

A LoRaWAN uplink is small (51 bytes at the slowest data rate in EU868) and its
airtime is rationed (1% duty cycle in the 868 MHz sub-bands), so a node does not
send one JSON message per reading as the Wi-Fi node did. It samples every
minute and sends a compact binary batch every few minutes, or at once when
something changes (mains power lost or restored, the local alarm starting or
stopping).

This module is the reference definition. The same format is encoded by the
node firmware (`hardware/lorawan_node/payload.h`) and decoded, for display in
the ChirpStack console only, by `deploy/lorawan/codec/coldproof_codec.js`. The
tests build bytes with the C encoder and the JS decoder and check they agree
with this file, so the three cannot drift apart unnoticed.

Format, version 1, big-endian
-----------------------------

=======  =====  ==============================================================
offset   bytes  field
=======  =====  ==============================================================
0        1      version (1)
1        1      flags: bit0 mains state known, bit1 local alarm sounding,
                bit2 outside-air temperature present, bit3 probe fault,
                bit4 this batch is a resend of older readings (backlog)
2        1      sensor model code (see SENSOR_CODES)
3        1      number of samples n, 1..MAX_SAMPLES
4        2      boot id: random per power-up of the node
6        4      sequence number of the oldest sample since that boot
10       4      age: seconds from the newest sample to transmission
14       2      interval: seconds between samples
16       2n     temperatures, oldest first, signed centi-degrees C;
                0x8000 = no reading (probe fault)
+0       2      mains mask, only if bit0: bit i = mains present at sample i
+0       2      outside-air temperature, only if bit2, centi-degrees C,
                at the newest sample
=======  =====  ==============================================================

fPort 1 carries a fridge probe node's batch, fPort 2 a room sensor's.

Why each field
--------------
* **No clock on the node.** A LoRaWAN node has no NTP. Each batch says how
  long ago its newest sample was taken (`age`) and how far apart the samples
  are, and the network server's reception time anchors them. A batch held
  back for hours by a gateway outage is still placed on the right minutes.
* **Boot id and sequence number.** A confirmed uplink whose acknowledgement is
  lost is resent from the backlog, so the same readings can arrive twice. The
  pair (boot id, sequence) names each sample, and the bridge drops a sample it
  has already delivered. Reception times cannot do that: they differ between
  the two deliveries.
* **Mains mask per sample**, because a power cut can begin inside a batch, and
  the latent reserve is measured from the minute it began.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

VERSION = 1
MAX_SAMPLES = 12          # 16 + 2*12 + 4 = 44 bytes, under the 51-byte DR0 limit
HEADER_BYTES = 16
MISSING = -32768          # 0x8000

FPORT_FRIDGE = 1
FPORT_ROOM = 2

FLAG_MAINS_KNOWN = 0x01
FLAG_ALARM = 0x02
FLAG_AMBIENT = 0x04
FLAG_PROBE_FAULT = 0x08
FLAG_BACKLOG = 0x10

SENSOR_CODES = {0: None, 1: "tmp117", 2: "dht22", 3: "ds18b20", 4: "sht4x"}
SENSOR_IDS = {v: k for k, v in SENSOR_CODES.items() if v}


class PayloadError(ValueError):
    """The bytes are not a ColdProof payload this version can read."""


@dataclass
class Batch:
    """One decoded uplink."""

    temps_c: list[float | None]
    boot_id: int
    first_seq: int
    age_s: int
    interval_s: int
    sensor: str | None = None
    mains: list[bool] | None = None
    ambient_c: float | None = None
    alarm: bool = False
    probe_fault: bool = False
    backlog: bool = False
    version: int = VERSION

    @property
    def n(self) -> int:
        return len(self.temps_c)

    def sample_times(self, received_at: datetime) -> list[datetime]:
        """When each sample was measured, oldest first, from the reception time."""
        newest = received_at - timedelta(seconds=self.age_s)
        return [newest - timedelta(seconds=self.interval_s * (self.n - 1 - i))
                for i in range(self.n)]

    def samples(self, received_at: datetime) -> list[dict]:
        """One dict per sample: seq, measured_at (UTC), temp_c (or None),
        mains_power (or None), and ambient_c on the newest sample only."""
        times = self.sample_times(received_at)
        out = []
        for i, (t, temp) in enumerate(zip(times, self.temps_c)):
            out.append({
                "seq": self.first_seq + i,
                "measured_at": t,
                "temp_c": temp,
                "mains_power": None if self.mains is None else self.mains[i],
                "ambient_c": self.ambient_c if i == self.n - 1 else None,
            })
        return out


def _centi(value: float | None) -> int:
    if value is None:
        return MISSING
    c = int(round(float(value) * 100))
    if not -32767 <= c <= 32767:
        raise PayloadError(f"temperature {value} out of range")
    return c


def encode(batch: Batch) -> bytes:
    """Reference encoder, used by tests and the bench simulator."""
    if not 1 <= batch.n <= MAX_SAMPLES:
        raise PayloadError(f"a batch carries 1 to {MAX_SAMPLES} samples, not {batch.n}")
    if batch.mains is not None and len(batch.mains) != batch.n:
        raise PayloadError("one mains state per sample")
    flags = ((FLAG_MAINS_KNOWN if batch.mains is not None else 0)
             | (FLAG_ALARM if batch.alarm else 0)
             | (FLAG_AMBIENT if batch.ambient_c is not None else 0)
             | (FLAG_PROBE_FAULT if batch.probe_fault else 0)
             | (FLAG_BACKLOG if batch.backlog else 0))
    out = struct.pack(">BBBBHIIH", batch.version, flags, SENSOR_IDS.get(batch.sensor or "", 0),
                      batch.n, batch.boot_id & 0xFFFF, batch.first_seq & 0xFFFFFFFF,
                      batch.age_s & 0xFFFFFFFF, batch.interval_s & 0xFFFF)
    out += struct.pack(f">{batch.n}h", *(_centi(t) for t in batch.temps_c))
    if batch.mains is not None:
        out += struct.pack(">H", sum(1 << i for i, on in enumerate(batch.mains) if on))
    if batch.ambient_c is not None:
        out += struct.pack(">h", _centi(batch.ambient_c))
    return out


def decode(data: bytes) -> Batch:
    """Decode an uplink. Raises PayloadError, with the reason, on anything else."""
    data = bytes(data)
    if len(data) < HEADER_BYTES + 2:
        raise PayloadError(f"{len(data)} bytes is too short for a ColdProof payload")
    version, flags, sensor, n, boot_id, first_seq, age_s, interval_s = struct.unpack(
        ">BBBBHIIH", data[:HEADER_BYTES])
    if version != VERSION:
        raise PayloadError(f"payload version {version}; this bridge reads version {VERSION}")
    if not 1 <= n <= MAX_SAMPLES:
        raise PayloadError(f"sample count {n} outside 1..{MAX_SAMPLES}")
    expected = (HEADER_BYTES + 2 * n + (2 if flags & FLAG_MAINS_KNOWN else 0)
                + (2 if flags & FLAG_AMBIENT else 0))
    if len(data) != expected:
        raise PayloadError(f"{len(data)} bytes, expected {expected} for these flags and {n} samples")
    if interval_s == 0 and n > 1:
        raise PayloadError("several samples with a zero interval")
    pos = HEADER_BYTES
    raw = struct.unpack(f">{n}h", data[pos:pos + 2 * n])
    pos += 2 * n
    temps = [None if c == MISSING else c / 100.0 for c in raw]
    mains = None
    if flags & FLAG_MAINS_KNOWN:
        (mask,) = struct.unpack(">H", data[pos:pos + 2])
        pos += 2
        mains = [bool(mask >> i & 1) for i in range(n)]
    ambient = None
    if flags & FLAG_AMBIENT:
        (c,) = struct.unpack(">h", data[pos:pos + 2])
        ambient = None if c == MISSING else c / 100.0
    return Batch(temps_c=temps, boot_id=boot_id, first_seq=first_seq, age_s=age_s,
                 interval_s=interval_s, sensor=SENSOR_CODES.get(sensor), mains=mains,
                 ambient_c=ambient, alarm=bool(flags & FLAG_ALARM),
                 probe_fault=bool(flags & FLAG_PROBE_FAULT),
                 backlog=bool(flags & FLAG_BACKLOG), version=version)


def parse_time(value) -> datetime | None:
    """ChirpStack's ISO times carry nanoseconds; Python reads microseconds."""
    if not value:
        return None
    text = str(value).replace("Z", "+00:00")
    if "." in text:
        head, rest = text.split(".", 1)
        frac = "".join(ch for ch in rest if ch.isdigit())
        tz = rest[len(frac):]
        text = f"{head}.{frac[:6].ljust(6, '0')}{tz}"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


__all__ = ["Batch", "FPORT_FRIDGE", "FPORT_ROOM", "MAX_SAMPLES", "PayloadError",
           "SENSOR_CODES", "decode", "encode", "parse_time"]
