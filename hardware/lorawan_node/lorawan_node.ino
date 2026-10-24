/*
 * ColdProof SA: LoRaWAN probe node and room sensor, firmware 2.0.0
 *
 * Board:    Heltec WiFi LoRa 32 (V3): ESP32-S3 + SX1262, LiPo charger on board
 * Probe:    TMP117 (+/-0.1 C) on I2C; optional second TMP117 outside the cabinet
 * Network:  LoRaWAN 1.1, OTAA, Class A, EU868, to a private ChirpStack server
 * Library:  RadioLib 7.8.1   Board package: esp32 by Espressif 3.1.3
 *
 * What it does, in order of importance:
 *
 *   1. Measures every minute, whatever else is happening.
 *   2. Sounds a LOCAL alarm (buzzer + light) when the appliance leaves its band
 *      for two readings in a row, with no network needed at all. PRG silences
 *      it for 30 minutes.
 *   3. Sends a batch of readings every five minutes, or at once when mains
 *      power is lost or restored or the alarm starts or stops. Every uplink is
 *      confirmed; a batch that is not acknowledged is kept (up to 24 hours) and
 *      resent, so a gateway or server outage costs no readings.
 *
 * Wi-Fi is OFF. The node needs no hospital network and no internet: it talks to
 * the hospital's own LoRaWAN gateway, which is on a UPS with the server.
 *
 * Set-up: docs/LORAWAN_SETUP.md. Per-node settings: config.h. Keys: secrets.h.
 */

#include <Arduino.h>
#include <Wire.h>
#include <Preferences.h>
#include <WiFi.h>
#include <RadioLib.h>
#include <esp_random.h>

#include "config.h"
#include "payload.h"
#if __has_include("secrets.h")
  #include "secrets.h"
#else
  #warning "No secrets.h: building with placeholder keys. The node cannot join."
  #include "secrets.example.h"
#endif

#define FIRMWARE_VERSION "coldproof-lorawan-2.0.0"

// ---------------------------------------------------------------------------
// Radio and LoRaWAN stack
// ---------------------------------------------------------------------------
SX1262 radio = new Module(LORA_NSS, LORA_DIO1, LORA_RST, LORA_BUSY);
LoRaWANNode node(&radio, &LORAWAN_REGION);
Preferences store;

const uint64_t joinEUI = SECRET_JOIN_EUI;
const uint64_t devEUI  = SECRET_DEV_EUI;
uint8_t appKey[] = { SECRET_APP_KEY };
uint8_t nwkKey[] = { SECRET_NWK_KEY };

const uint8_t FPORT = NODE_ROLE_ROOM ? CP_FPORT_ROOM : CP_FPORT_FRIDGE;

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------
uint16_t bootId = 0;
uint32_t nextSeq = 0;

cp_batch_t current;                 // being filled
bool currentOpen = false;

cp_batch_t queue[BACKLOG_BATCHES];  // closed batches awaiting acknowledgement
uint16_t qHead = 0, qCount = 0;
uint32_t droppedBatches = 0;

bool joined = false;
uint32_t nextJoinAt = 0, joinBackoffS = 30;
uint32_t nextSendAt = 0, sendBackoffS = 30;
uint32_t lastSampleAt = 0;

int8_t lastMains = -1;              // -1 unknown, 0 off, 1 on
uint32_t mainsChangedAt = 0;

uint8_t outOfBand = 0, inBand = 0;
bool alarmOn = false, probeFault = false;
uint32_t silencedUntil = 0;

// ---------------------------------------------------------------------------
// Sensors
// ---------------------------------------------------------------------------
float readTmp117(uint8_t addr) {
  Wire.beginTransmission(addr);
  Wire.write((uint8_t)0x00);                       // temperature register
  if (Wire.endTransmission(false) != 0) return NAN;
  if (Wire.requestFrom((int)addr, 2) != 2) return NAN;
  int16_t raw = (int16_t)((Wire.read() << 8) | Wire.read());
  return raw * 0.0078125f;                          // 7.8125 mC per bit
}

int8_t readMains() {
#if MAINS_SENSE_PIN >= 0
  return digitalRead(MAINS_SENSE_PIN) == HIGH ? 1 : 0;
#else
  return -1;
#endif
}

// ---------------------------------------------------------------------------
// Batches
// ---------------------------------------------------------------------------
void closeBatch() {
  if (!currentOpen || current.n == 0) return;
  if (qCount == BACKLOG_BATCHES) {                  // full: drop the oldest
    qHead = (qHead + 1) % BACKLOG_BATCHES;
    qCount--;
    droppedBatches++;
    Serial.println(F("[QUEUE] Full: the oldest batch was dropped."));
  }
  queue[(qHead + qCount) % BACKLOG_BATCHES] = current;
  qCount++;
  currentOpen = false;
}

void addSample(float t, float ambient, int8_t mains) {
  if (currentOpen && current.n == CP_MAX_SAMPLES) closeBatch();
  if (!currentOpen) {
    memset(&current, 0, sizeof(current));
    current.sensor = CP_SENSOR_TMP117;
    current.boot_id = bootId;
    current.first_seq = nextSeq;
    current.interval_s = SAMPLE_INTERVAL_S;
    current.ambient = CP_MISSING;
    if (mains >= 0) current.flags |= CP_FLAG_MAINS_KNOWN;
    currentOpen = true;
  }
  uint8_t i = current.n++;
  current.temps[i] = cp_centi(t);
  if (mains == 1) current.mains_mask |= (uint16_t)(1u << i);
  if (!isnan(ambient)) { current.ambient = cp_centi(ambient); current.flags |= CP_FLAG_AMBIENT; }
  if (isnan(t)) current.flags |= CP_FLAG_PROBE_FAULT;
  if (alarmOn) current.flags |= CP_FLAG_ALARM;
  current.newest_ms = millis();
  nextSeq++;
}

// ---------------------------------------------------------------------------
// Local alarm
// ---------------------------------------------------------------------------
// Returns true when the alarm state changed (so the batch is sent at once).
bool evaluateAlarm(float t) {
  if (!ALARM_ENABLED) return false;
  bool before = alarmOn;
  probeFault = isnan(t);
  bool out = probeFault || t < ALARM_LOW_C || t > ALARM_HIGH_C;
  if (out) { outOfBand = min(outOfBand + 1, 255); inBand = 0; }
  else     { inBand = min(inBand + 1, 255); outOfBand = 0; }
  if (!alarmOn && outOfBand >= ALARM_DELAY_SAMPLES) alarmOn = true;
  if (alarmOn && inBand >= 2) { alarmOn = false; silencedUntil = 0; }
  if (alarmOn != before) {
    Serial.printf("[ALARM] %s (%.2f C, band %.1f to %.1f C)\n",
                  alarmOn ? "SOUNDING" : "cleared", t, (double)ALARM_LOW_C, (double)ALARM_HIGH_C);
  }
  return alarmOn != before;
}

// Non-blocking: three short beeps every 30 s (a long beep for a probe fault).
void driveAlarm() {
  uint32_t now = millis();
  bool silenced = silencedUntil && (int32_t)(silencedUntil - now) > 0;
  if (!alarmOn) { digitalWrite(BUZZER_PIN, LOW); return; }
  digitalWrite(LED_PIN, ((now / 250) % 2) ? HIGH : LOW);       // fast flash
  if (silenced) { digitalWrite(BUZZER_PIN, LOW); return; }
  uint32_t phase = now % 30000UL;
  bool on = probeFault ? (phase < 1500) : (phase < 900 && (phase % 300) < 150);
  digitalWrite(BUZZER_PIN, on ? HIGH : LOW);
}

void checkSilenceButton() {
  static uint32_t pressedAt = 0;
  if (digitalRead(SILENCE_BUTTON_PIN) == LOW) {
    if (!pressedAt) pressedAt = millis();
    if (alarmOn && millis() - pressedAt > 300 && !silencedUntil) {
      silencedUntil = millis() + SILENCE_MINUTES * 60000UL;
      if (!silencedUntil) silencedUntil = 1;
      Serial.printf("[ALARM] Silenced for %d minutes.\n", SILENCE_MINUTES);
    }
  } else {
    pressedAt = 0;
  }
}

// ---------------------------------------------------------------------------
// LoRaWAN
// ---------------------------------------------------------------------------
void tryJoin() {
  node.beginOTAA(joinEUI, devEUI, nwkKey, appKey);
  store.begin("coldproof", false);
  if (store.isKey("nonces")) {
    uint8_t buf[RADIOLIB_LORAWAN_NONCES_BUF_SIZE];
    store.getBytes("nonces", buf, RADIOLIB_LORAWAN_NONCES_BUF_SIZE);
    node.setBufferNonces(buf);
  }
  Serial.println(F("[LORA] Joining ..."));
  int16_t state = node.activateOTAA();
  // The join nonces must survive a reboot (LoRaWAN 1.1 rejects a reused one).
  uint8_t* nonces = node.getBufferNonces();
  store.putBytes("nonces", nonces, RADIOLIB_LORAWAN_NONCES_BUF_SIZE);
  store.end();
  if (state == RADIOLIB_LORAWAN_NEW_SESSION) {
    joined = true;
    joinBackoffS = 30;
    node.setDutyCycle(true);                       // 1% in the 868 MHz sub-bands
    node.setADR(true);
    node.setTxPower(16 - ANTENNA_GAIN_DBI);        // keep EIRP within 16 dBm
    Serial.println(F("[LORA] Joined."));
  } else {
    Serial.printf("[LORA] Join failed (%d). Retrying in %lu s; sampling and the local alarm carry on.\n",
                  state, (unsigned long)joinBackoffS);
    nextJoinAt = millis() + joinBackoffS * 1000UL;
    joinBackoffS = min(joinBackoffS * 2, (uint32_t)1800);
  }
}

// Send the NEWEST waiting batch (current information first); older ones are
// marked as backlog and follow as the duty cycle allows.
void trySend() {
  if (!joined || qCount == 0) return;
  if ((int32_t)(nextSendAt - millis()) > 0) return;
  RadioLibTime_t wait = node.timeUntilUplink();
  if (wait > 0) { nextSendAt = millis() + (uint32_t)wait; return; }

  uint16_t idx = (qHead + qCount - 1) % BACKLOG_BATCHES;
  cp_batch_t* b = &queue[idx];
  uint32_t age = (millis() - b->newest_ms) / 1000UL;
  uint8_t extra = (qCount > 1 || age > (uint32_t)SAMPLE_INTERVAL_S * SAMPLES_PER_UPLINK * 2)
                    ? CP_FLAG_BACKLOG : 0;
  uint8_t payload[64];
  size_t len = cp_encode(b, age, extra, payload, sizeof(payload));
  if (len == 0 || len > node.getMaxPayloadLen()) {
    Serial.printf("[LORA] Batch of %u bytes does not fit (max %u); dropped.\n",
                  (unsigned)len, (unsigned)node.getMaxPayloadLen());
    qCount--;                                       // it was the newest
    return;
  }

  uint8_t down[64];
  size_t downLen = 0;
  LoRaWANEvent_t up, dn;
  digitalWrite(LED_PIN, HIGH);
  int16_t state = node.sendReceive(payload, len, FPORT, down, &downLen, true, &up, &dn);
  digitalWrite(LED_PIN, LOW);

  if (state > 0 && dn.confirming) {
    Serial.printf("[LORA] Sent %u readings (seq %lu, %u bytes, DR%u) and acknowledged. %u waiting.\n",
                  b->n, (unsigned long)b->first_seq, (unsigned)len, up.datarate, qCount - 1);
    // Remove it: it is the newest, so the queue simply shrinks.
    qCount--;
    sendBackoffS = 30;
    nextSendAt = millis() + 2000;                   // the duty cycle decides the rest
  } else if (state == RADIOLIB_ERR_NETWORK_NOT_JOINED) {
    joined = false;
    nextJoinAt = millis();
  } else {
    Serial.printf("[LORA] No acknowledgement (%d). Kept for resending; %u waiting.\n",
                  state, qCount);
    nextSendAt = millis() + sendBackoffS * 1000UL;
    sendBackoffS = min(sendBackoffS * 2, (uint32_t)900);
  }
}

// ---------------------------------------------------------------------------
// Sampling
// ---------------------------------------------------------------------------
void takeSample(bool forceSend) {
  float t = readTmp117(PROBE_ADDR);
#if AMBIENT_PROBE
  float ambient = readTmp117(AMBIENT_ADDR);
#else
  float ambient = NAN;
#endif
  int8_t mains = readMains();
  lastSampleAt = millis();
  bool alarmChanged = evaluateAlarm(t);
  // A change of alarm state starts a fresh batch so the flag is exact.
  if (alarmChanged) closeBatch();
  addSample(t, ambient, mains);
  if (isnan(t)) Serial.println(F("[PROBE] TMP117 did not answer: check SDA/SCL, ADD0 and the cable."));
  else Serial.printf("[PROBE] %.2f C%s%s  (seq %lu)\n", t,
                     mains == 0 ? "  mains OFF" : (mains == 1 ? "  mains on" : ""),
                     alarmOn ? "  ALARM" : "", (unsigned long)(nextSeq - 1));
  if (forceSend || alarmChanged || current.n >= SAMPLES_PER_UPLINK) {
    closeBatch();
    nextSendAt = millis();
  }
}

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.printf("\n=== ColdProof SA %s | %s ===\n", FIRMWARE_VERSION,
                NODE_ROLE_ROOM ? "room sensor" : "fridge probe node");
  WiFi.mode(WIFI_OFF);
  setCpuFrequencyMhz(80);                           // plenty for this; saves battery

  pinMode(VEXT_PIN, OUTPUT);
  digitalWrite(VEXT_PIN, HIGH);                     // OLED and Vext off
  pinMode(LED_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, LOW);
  pinMode(SILENCE_BUTTON_PIN, INPUT_PULLUP);
#if MAINS_SENSE_PIN >= 0
  pinMode(MAINS_SENSE_PIN, INPUT);
#endif
  Wire.begin(I2C_SDA, I2C_SCL);
  Wire.setClock(100000);

  bootId = (uint16_t)(esp_random() & 0xFFFF);

  int16_t state = radio.begin(868.0, 125.0, 9, 7, RADIOLIB_SX126X_SYNC_WORD_PRIVATE, 10, 8,
                              LORA_TCXO_VOLTAGE);
  if (state != RADIOLIB_ERR_NONE) {
    Serial.printf("[LORA] Radio not found (%d). Check the board selection.\n", state);
  }
  lastMains = readMains();
  takeSample(true);                                 // a first reading at once
  tryJoin();
}

void loop() {
  uint32_t now = millis();

  // A change of mains state is the start (or end) of a power cut: close what
  // we have, take a reading now, and send, so the cut is timed to the second.
  int8_t mains = readMains();
  if (mains != lastMains) {
    if (!mainsChangedAt) mainsChangedAt = now;
    if (now - mainsChangedAt > 2000) {               // debounce 2 s
      lastMains = mains;
      mainsChangedAt = 0;
      Serial.printf("[MAINS] Power %s.\n", mains == 1 ? "RESTORED" : "LOST");
      closeBatch();
      takeSample(true);
    }
  } else {
    mainsChangedAt = 0;
  }

  if (now - lastSampleAt >= SAMPLE_INTERVAL_S * 1000UL) takeSample(false);

  checkSilenceButton();
  driveAlarm();

  if (!joined && (int32_t)(nextJoinAt - now) <= 0) tryJoin();
  trySend();
  delay(20);
}
