// ColdProof SA payload codec for ChirpStack v4 (device profile -> Codec ->
// "JavaScript functions"). It only makes the ChirpStack console readable: the
// ColdProof bridge decodes the raw bytes itself (src/coldproof_sa/lib/
// lorawan_payload.py is the reference), and the test suite checks that this
// file and the reference agree on the same bytes.
//
// fPort 1 = fridge probe node, fPort 2 = room sensor. Format version 1.
var SENSORS = { 0: null, 1: "tmp117", 2: "dht22", 3: "ds18b20", 4: "sht4x" };

function u16(b, i) { return (b[i] << 8) | b[i + 1]; }
function s16(b, i) { var v = u16(b, i); return v & 0x8000 ? v - 0x10000 : v; }
function u32(b, i) { return ((b[i] << 24) >>> 0) + (b[i + 1] << 16) + (b[i + 2] << 8) + b[i + 3]; }
function centi(v) { return v === -32768 ? null : v / 100; }

function decodeUplink(input) {
  var b = input.bytes;
  if (input.fPort !== 1 && input.fPort !== 2) {
    return { errors: ["fPort " + input.fPort + " is not a ColdProof port (1 fridge, 2 room)"] };
  }
  if (b.length < 18 || b[0] !== 1) {
    return { errors: ["not a ColdProof version 1 payload"] };
  }
  var flags = b[1], n = b[3];
  if (n < 1 || n > 12) { return { errors: ["sample count " + n + " outside 1..12"] }; }
  var expected = 16 + 2 * n + ((flags & 1) ? 2 : 0) + ((flags & 4) ? 2 : 0);
  if (b.length !== expected) {
    return { errors: [b.length + " bytes, expected " + expected] };
  }
  var temps = [], pos = 16, i;
  for (i = 0; i < n; i++) { temps.push(centi(s16(b, pos))); pos += 2; }
  var mains = null;
  if (flags & 1) {
    var mask = u16(b, pos); pos += 2; mains = [];
    for (i = 0; i < n; i++) { mains.push(((mask >> i) & 1) === 1); }
  }
  var ambient = null;
  if (flags & 4) { ambient = centi(s16(b, pos)); }
  return {
    data: {
      role: input.fPort === 1 ? "fridge" : "room",
      version: b[0],
      sensor: SENSORS[b[2]] === undefined ? null : SENSORS[b[2]],
      boot_id: u16(b, 4),
      first_seq: u32(b, 6),
      age_s: u32(b, 10),
      interval_s: u16(b, 14),
      temps_c: temps,
      latest_c: temps[n - 1],
      mains: mains,
      ambient_c: ambient,
      alarm: (flags & 2) !== 0,
      probe_fault: (flags & 8) !== 0,
      backlog: (flags & 16) !== 0
    }
  };
}

if (typeof module !== "undefined") { module.exports = { decodeUplink: decodeUplink }; }
