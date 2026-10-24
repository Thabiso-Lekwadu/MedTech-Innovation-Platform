// ColdProof LoRaWAN uplink payload, version 1: the node-side encoder.
//
// The reference definition is src/coldproof_sa/lib/lorawan_payload.py, which
// documents every field. This header is plain C with no Arduino dependency, so
// the test suite compiles it on a PC and checks its bytes decode, field for
// field, to the same values in Python (tests/test_lorawan_payload.py).
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <math.h>

#define CP_PAYLOAD_VERSION   1
#define CP_MAX_SAMPLES       12
#define CP_HEADER_BYTES      16
#define CP_MISSING           ((int16_t)-32768)

#define CP_FPORT_FRIDGE      1
#define CP_FPORT_ROOM        2

#define CP_FLAG_MAINS_KNOWN  0x01
#define CP_FLAG_ALARM        0x02
#define CP_FLAG_AMBIENT      0x04
#define CP_FLAG_PROBE_FAULT  0x08
#define CP_FLAG_BACKLOG      0x10

#define CP_SENSOR_TMP117     1
#define CP_SENSOR_DHT22      2

typedef struct {
  uint8_t  flags;
  uint8_t  sensor;
  uint8_t  n;                          // samples held, 1..CP_MAX_SAMPLES
  uint16_t boot_id;
  uint32_t first_seq;                  // sequence number of temps[0]
  uint16_t interval_s;
  int16_t  temps[CP_MAX_SAMPLES];      // centi-degrees C, oldest first
  uint16_t mains_mask;                 // bit i: mains present at sample i
  int16_t  ambient;                    // centi-degrees C, newest sample
  uint32_t newest_ms;                  // node clock (millis) at the newest sample
} cp_batch_t;

// Degrees C to centi-degrees, with NAN (no reading) as CP_MISSING.
static inline int16_t cp_centi(float c) {
  if (isnan(c)) return CP_MISSING;
  float v = c * 100.0f;
  if (v > 32767.0f) v = 32767.0f;
  if (v < -32767.0f) v = -32767.0f;
  return (int16_t)lroundf(v);
}

static inline void cp_put16(uint8_t* p, uint16_t v) { p[0] = (uint8_t)(v >> 8); p[1] = (uint8_t)v; }
static inline void cp_put32(uint8_t* p, uint32_t v) {
  p[0] = (uint8_t)(v >> 24); p[1] = (uint8_t)(v >> 16); p[2] = (uint8_t)(v >> 8); p[3] = (uint8_t)v;
}

// Encode a batch for transmission `age_s` seconds after its newest sample.
// Returns the number of bytes written, or 0 if the batch is invalid or `cap`
// is too small. The extra flag bits (e.g. CP_FLAG_BACKLOG) are OR-ed in.
static inline size_t cp_encode(const cp_batch_t* b, uint32_t age_s, uint8_t extra_flags,
                               uint8_t* out, size_t cap) {
  if (b->n < 1 || b->n > CP_MAX_SAMPLES) return 0;
  uint8_t flags = (uint8_t)(b->flags | extra_flags);
  size_t need = CP_HEADER_BYTES + 2u * b->n
              + ((flags & CP_FLAG_MAINS_KNOWN) ? 2u : 0u)
              + ((flags & CP_FLAG_AMBIENT) ? 2u : 0u);
  if (cap < need) return 0;
  out[0] = CP_PAYLOAD_VERSION;
  out[1] = flags;
  out[2] = b->sensor;
  out[3] = b->n;
  cp_put16(out + 4, b->boot_id);
  cp_put32(out + 6, b->first_seq);
  cp_put32(out + 10, age_s);
  cp_put16(out + 14, b->interval_s);
  size_t pos = CP_HEADER_BYTES;
  for (uint8_t i = 0; i < b->n; i++) { cp_put16(out + pos, (uint16_t)b->temps[i]); pos += 2; }
  if (flags & CP_FLAG_MAINS_KNOWN) { cp_put16(out + pos, b->mains_mask); pos += 2; }
  if (flags & CP_FLAG_AMBIENT) { cp_put16(out + pos, (uint16_t)b->ambient); pos += 2; }
  return pos;
}
