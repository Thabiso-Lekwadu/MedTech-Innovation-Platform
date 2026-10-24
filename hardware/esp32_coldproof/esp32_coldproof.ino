/*
 * ColdProof SA — cold-chain probe node (HiveMQ Cloud / Wokwi-ready)
 *
 * v1.2.0
 *   - Optional second probe OUTSIDE the cabinet ("ambient_temperature"),
 *     optional mains-sense input ("mains_power"), and a room-sensor mode
 *     (NODE_ROLE_ROOM). See "What surrounds the appliance" below.
 *
 * v1.1.1
 *   - WiFiClientSecure + TLS on 8883 (HiveMQ Cloud accepts nothing else)
 *   - Wi-Fi credentials switch automatically: Wokwi-GUEST when simulated,
 *     your real network when SIMULATED_NODE is 0
 *   - Faster sampling in the simulator (10 s instead of 60 s)
 *   - Freeze-excursion message prints in the simulator too, for testing
 *   - DHT_PIN matches diagram.json (SDA -> GPIO 15)
 *   - Reconnect attempts are rate-limited so a broker outage doesn't stall sampling
 *
 * Wokwi libraries needed: PubSubClient, DHT sensor library for ESPx, ArduinoJson
 * Board: ESP32 Dev Module
 */

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <DHTesp.h>
#include <ArduinoJson.h>
#include <time.h>
#include <Wire.h>

// Credentials live in secrets.h, which is git-ignored and never committed.
// Copy secrets.example.h to secrets.h and fill it in before flashing a real
// node. Without secrets.h the sketch still builds, from the placeholders, and
// simply fails to connect: the Wokwi simulator needs no secrets.
#if __has_include("secrets.h")
  #include "secrets.h"
#else
  #include "secrets.example.h"
#endif

// ---------------------------------------------------------------------------
// Identity
// ---------------------------------------------------------------------------
#define ASSET_ID      "JOZ-FRIDGE-03"
#define SENSOR_MODEL  "dht22"            // dht22 | tmp117  (the driver follows this)
// The probe driver. 1 = TMP117 on I2C (SDA GPIO 21, SCL GPIO 22, address 0x48,
// ADD0 to GND): +/-0.1 C, the part to use for a certifying installation.
// 0 = DHT22/AM2302 on DHT_PIN: fine to develop and demonstrate on.
// SENSOR_MODEL must name the part actually fitted, because the service
// believes it when it decides what a reading may certify.
#define PROBE_TMP117  0
#define FIRMWARE_VER  "coldproof-1.2.0"

#if PROBE_TMP117
  #define SENSOR_MIN_C  -55.0f           // TMP117 rated span
  #define SENSOR_MAX_C  150.0f
#else
  #define SENSOR_MIN_C  -40.0f           // DHT22/AM2302 rated span
  #define SENSOR_MAX_C   80.0f
#endif
#define FREEZE_ALERT_C  -0.5f

// 1 = Wokwi simulator, 0 = real board with a real probe attached.
// Readings from a simulated node are tagged "wokwi" and never count as evidence.
#define SIMULATED_NODE 1

// DHT22 data pin. Matches diagram.json: dht1:SDA -> esp:15
#define DHT_PIN 15

// ---------------------------------------------------------------------------
// What surrounds the appliance (v1.2). All optional; off by default.
//
// The digital twin's physics runs on the gap between the load and the AIR
// AROUND the appliance. Without a measurement of that air the service falls
// back to the outdoor weather, which can be 5-10 C from the room.
//
// AMBIENT_PROBE 1   a second DHT22 OUTSIDE the cabinet, at the height of the
//                   cabinet's middle, away from the condenser's warm exhaust.
//                   Sent as "ambient_temperature" with every reading.
// MAINS_SENSE_PIN   a GPIO reading HIGH while mains power is present, e.g. the
//                   5 V of a USB adapter on the fridge's socket through a
//                   10k/20k divider (5 V -> 3.3 V), or an optocoupler. The node
//                   itself must run from a battery or power bank so it keeps
//                   sampling through the cut. Sent as "mains_power"; a change
//                   is sampled at once so the cut is timed to the second. This
//                   is what lets the service MEASURE an ice-lined fridge's
//                   latent reserve: its temperature is flat while the ice melts,
//                   exactly as when it runs, so only the power signal says when
//                   cooling stopped. -1 = not fitted.
// NODE_ROLE_ROOM 1  this node is a ROOM sensor, not a fridge probe: its DHT22
//                   hangs in the room's air, it publishes to
//                   coldproof/room/<ROOM_ID>/telemetry, and every fridge in the
//                   room uses it. Register the room with POST /v1/rooms first.
// ---------------------------------------------------------------------------
#define AMBIENT_PROBE    0
#define AMBIENT_DHT_PIN  4
#define MAINS_SENSE_PIN  -1
#define NODE_ROLE_ROOM   0
#define ROOM_ID          "CLINIC-VACC-ROOM"

#if SIMULATED_NODE
  #define PROBE_ORIGIN "wokwi"
  const char* WIFI_SSID     = "Wokwi-GUEST";
  const char* WIFI_PASSWORD = "";
  const unsigned long SAMPLE_INTERVAL_MS = 10000UL;   // 10 s for testing
  const unsigned long STATUS_INTERVAL_MS = 60000UL;
#else
  #define PROBE_ORIGIN "hardware"
  const char* WIFI_SSID     = SECRET_WIFI_SSID;
  const char* WIFI_PASSWORD = SECRET_WIFI_PASSWORD;   // from secrets.h
  const unsigned long SAMPLE_INTERVAL_MS = 60000UL;   // a fridge is slow
  const unsigned long STATUS_INTERVAL_MS = 300000UL;
#endif

// ---------------------------------------------------------------------------
// MQTT — HiveMQ Cloud (TLS only, port 8883). Leave MQTT_USE_TLS at 1.
// ---------------------------------------------------------------------------
const char* MQTT_HOST = SECRET_MQTT_HOST;
#define MQTT_USE_TLS 1
const int   MQTT_PORT = MQTT_USE_TLS ? 8883 : 1883;
const char* MQTT_USER = SECRET_MQTT_USER;
const char* MQTT_PASS = SECRET_MQTT_PASS;   // from secrets.h

#define TOPIC_ROOT "coldproof"
char topicTelemetry[96];
char topicStatus[96];
char topicCommand[96];

#define BUFFER_SIZE 256

const int   LED_PIN = 2;
const char* NTP_PRIMARY   = "pool.ntp.org";
const char* NTP_SECONDARY = "time.nist.gov";

// Minimum gap between MQTT reconnect attempts, so sampling keeps running
// while the broker is unreachable.
const unsigned long MQTT_RETRY_MS = 10000UL;

DHTesp dht;
const uint8_t TMP117_ADDR = 0x48;

// One TMP117 conversion result, in degrees C. NAN on an I2C failure. The
// temperature register (0x00) is a signed 16-bit value at 7.8125 mC per bit;
// the part converts continuously at power-up, so no configuration is needed.
float readTmp117() {
  Wire.beginTransmission(TMP117_ADDR);
  Wire.write((uint8_t)0x00);
  if (Wire.endTransmission(false) != 0) return NAN;
  if (Wire.requestFrom((int)TMP117_ADDR, 2) != 2) return NAN;
  int16_t raw = (int16_t)((Wire.read() << 8) | Wire.read());
  return raw * 0.0078125f;
}

// The probe inside the appliance, whichever part is fitted.
bool readProbe(float& temperature, float& humidity) {
#if PROBE_TMP117
  temperature = readTmp117();
  humidity = NAN;
  if (isnan(temperature)) {
    Serial.println("[PROBE] TMP117 did not answer on I2C. Check SDA/SCL wiring and ADD0.");
    return false;
  }
  return true;
#else
  TempAndHumidity data = dht.getTempAndHumidity();
  if (dht.getStatus() != 0) {
    Serial.printf("[PROBE] DHT22 read failed: %s\n", dht.getStatusString());
    return false;
  }
  temperature = data.temperature;
  humidity = data.humidity;
  return true;
#endif
}
#if AMBIENT_PROBE
DHTesp dhtAmbient;
#endif
WiFiClientSecure netClient;
PubSubClient mqtt(netClient);

struct Reading {
  time_t   epoch;
  float    temperature;
  float    humidity;
  uint32_t seq;
  float    ambient;   // NAN when no outside probe
  int8_t   mains;     // 1 present, 0 absent, -1 not fitted
};

int8_t lastMains = -1;

int8_t readMains() {
#if MAINS_SENSE_PIN >= 0
  return digitalRead(MAINS_SENSE_PIN) == HIGH ? 1 : 0;
#else
  return -1;
#endif
}

Reading buffer[BUFFER_SIZE];
int bufferHead = 0;
int bufferCount = 0;
uint32_t sequence = 0;
unsigned long lastSample = 0;
unsigned long lastStatus = 0;
unsigned long lastMqttAttempt = 0;
bool clockReady = false;

// ---------------------------------------------------------------------------
void buildTopics() {
#if NODE_ROLE_ROOM
  snprintf(topicTelemetry, sizeof(topicTelemetry), "%s/room/%s/telemetry", TOPIC_ROOT, ROOM_ID);
  snprintf(topicStatus,    sizeof(topicStatus),    "%s/room/%s/status",    TOPIC_ROOT, ROOM_ID);
  snprintf(topicCommand,   sizeof(topicCommand),   "%s/room/%s/cmd",       TOPIC_ROOT, ROOM_ID);
#else
  snprintf(topicTelemetry, sizeof(topicTelemetry), "%s/%s/telemetry", TOPIC_ROOT, ASSET_ID);
  snprintf(topicStatus,    sizeof(topicStatus),    "%s/%s/status",    TOPIC_ROOT, ASSET_ID);
  snprintf(topicCommand,   sizeof(topicCommand),   "%s/%s/cmd",       TOPIC_ROOT, ASSET_ID);
#endif
}

void connectWifi() {
  Serial.printf("[WIFI] Connecting to %s", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  unsigned long started = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - started < 30000UL) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("[WIFI] Connected, IP %s\n", WiFi.localIP().toString().c_str());
  } else {
    Serial.println("[WIFI] No connection. Sampling into the buffer regardless.");
  }
}

void syncClock() {
  if (WiFi.status() != WL_CONNECTED) return;
  configTime(0, 0, NTP_PRIMARY, NTP_SECONDARY);   // UTC
  Serial.print("[TIME] Waiting for NTP");
  for (int i = 0; i < 40 && time(nullptr) < 1700000000; i++) {
    delay(250);
    Serial.print(".");
  }
  Serial.println();
  time_t now = time(nullptr);
  clockReady = now > 1700000000;
  if (clockReady) {
    Serial.printf("[TIME] Synced: %lu\n", (unsigned long)now);
  } else {
    Serial.println("[TIME] NTP failed. Readings are held back until the clock is set.");
  }
}

void onCommand(char* topic, byte* payload, unsigned int length) {
  String message;
  for (unsigned int i = 0; i < length; i++) message += (char)payload[i];
  Serial.printf("[CMD] %s -> %s\n", topic, message.c_str());
  if (message == "identify") {
    digitalWrite(LED_PIN, HIGH); delay(1200); digitalWrite(LED_PIN, LOW);
  }
}

void publishStatus(const char* state) {
  StaticJsonDocument<320> doc;
#if NODE_ROLE_ROOM
  doc["room_id"]      = ROOM_ID;
#else
  doc["asset_id"]     = ASSET_ID;
#endif
  doc["state"]        = state;
  doc["sensor"]       = SENSOR_MODEL;
  doc["probe_origin"] = PROBE_ORIGIN;
  doc["firmware"]     = FIRMWARE_VER;
  doc["buffered"]     = bufferCount;
  doc["clock_synced"] = clockReady;
  doc["rssi"]         = WiFi.RSSI();
  char out[320];
  size_t n = serializeJson(doc, out);
  mqtt.publish(topicStatus, (const uint8_t*)out, n, true);   // retained
}

void connectMqtt() {
  if (WiFi.status() != WL_CONNECTED) return;
  if (millis() - lastMqttAttempt < MQTT_RETRY_MS && lastMqttAttempt != 0) return;
  lastMqttAttempt = millis();

  String clientId = String("coldproof-") + ASSET_ID + "-" + String(random(0xffff), HEX);
  Serial.printf("[MQTT] Connecting to %s:%d ...", MQTT_HOST, MQTT_PORT);

  bool ok = mqtt.connect(clientId.c_str(), MQTT_USER, MQTT_PASS,
                         topicStatus, 1, true, "{\"state\":\"offline\"}");
  if (ok) {
    Serial.println(" connected.");
    mqtt.subscribe(topicCommand, 1);
    publishStatus("online");
  } else {
    // rc -2 = TCP/TLS failed, 4 = bad credentials, 5 = not authorised
    Serial.printf(" failed rc=%d. Will retry.\n", mqtt.state());
  }
}

void bufferPush(time_t epoch, float temperature, float humidity,
                float ambient, int8_t mains) {
  buffer[bufferHead] = {epoch, temperature, humidity, ++sequence, ambient, mains};
  bufferHead = (bufferHead + 1) % BUFFER_SIZE;
  if (bufferCount < BUFFER_SIZE) {
    bufferCount++;
  } else {
    Serial.println("[BUF] Full — the oldest reading was dropped.");
  }
}

bool publishReading(const Reading& r) {
  StaticJsonDocument<384> doc;
#if !NODE_ROLE_ROOM
  doc["asset_id"]     = ASSET_ID;
#endif
  doc["temperature"]  = round(r.temperature * 100) / 100.0;
  if (!isnan(r.humidity)) doc["humidity"] = round(r.humidity * 10) / 10.0;
  if (!isnan(r.ambient))  doc["ambient_temperature"] = round(r.ambient * 100) / 100.0;
  if (r.mains >= 0)       doc["mains_power"] = (r.mains == 1);
  doc["timestamp"]    = (unsigned long)r.epoch;   // MEASUREMENT time
  doc["sensor"]       = SENSOR_MODEL;
  doc["probe_origin"] = PROBE_ORIGIN;
  doc["seq"]          = r.seq;
  doc["firmware"]     = FIRMWARE_VER;

  char out[384];
  size_t n = serializeJson(doc, out);
  return mqtt.publish(topicTelemetry, (const uint8_t*)out, n, false);
}

void drainBuffer() {
  while (bufferCount > 0 && mqtt.connected()) {
    int index = (bufferHead - bufferCount + BUFFER_SIZE) % BUFFER_SIZE;
    if (!publishReading(buffer[index])) {
      Serial.println("[MQTT] Publish failed — keeping the reading buffered.");
      return;
    }
    Serial.printf("[MQTT] Published seq %lu\n", (unsigned long)buffer[index].seq);
    bufferCount--;
    mqtt.loop();
    delay(20);
  }
}

void sampleOnce() {
  TempAndHumidity data;
  if (!readProbe(data.temperature, data.humidity)) {
    return;
  }
  time_t now = time(nullptr);
  if (!clockReady) {
    syncClock();
    if (!clockReady) {
      Serial.println("[PROBE] Sampled but NOT stamped — no clock. Held back.");
      return;
    }
    now = time(nullptr);
  }

  float ambient = NAN;
#if AMBIENT_PROBE
  TempAndHumidity outside = dhtAmbient.getTempAndHumidity();
  if (dhtAmbient.getStatus() == 0) ambient = outside.temperature;
#endif
  int8_t mains = readMains();
  lastMains = mains;

  // Buffer first, always. Sub-zero readings are real data and are never dropped.
  bufferPush(now, data.temperature, data.humidity, ambient, mains);
  Serial.printf("[PROBE] %.2f C  %.1f%%  (seq %lu, buffered %d)\n",
                data.temperature, data.humidity,
                (unsigned long)sequence, bufferCount);

  if (data.temperature < SENSOR_MIN_C || data.temperature > SENSOR_MAX_C) {
    Serial.printf("[PROBE] %.2f C is outside this part's rated range (%.0f..%.0f C). "
                  "Reported anyway. Check wiring and SENSOR_MODEL.\n",
                  data.temperature, (double)SENSOR_MIN_C, (double)SENSOR_MAX_C);
  } else if (data.temperature <= FREEZE_ALERT_C) {
    Serial.printf("[PROBE] FREEZE EXCURSION: %.2f C at or below %.1f C.\n",
                  data.temperature, (double)FREEZE_ALERT_C);
  }
}

void setup() {
  pinMode(LED_PIN, OUTPUT);
  Serial.begin(115200);
  delay(200);
  Serial.println();
  Serial.println("=== ColdProof SA probe node ===");
  Serial.printf("Asset %s | sensor %s | origin %s | %s\n",
                ASSET_ID, SENSOR_MODEL, PROBE_ORIGIN, FIRMWARE_VER);

  buildTopics();
  Serial.printf("Publishing to %s\n", topicTelemetry);

#if PROBE_TMP117
  Wire.begin(21, 22);
  Wire.setClock(100000);        // 100 kHz: tolerant of the probe's cable run
#else
  dht.setup(DHT_PIN, DHTesp::DHT22);
#endif
#if AMBIENT_PROBE
  dhtAmbient.setup(AMBIENT_DHT_PIN, DHTesp::DHT22);
#endif
#if MAINS_SENSE_PIN >= 0
  pinMode(MAINS_SENSE_PIN, INPUT);
#endif
  randomSeed(micros());

  connectWifi();
  syncClock();

#if MQTT_USE_TLS
  #if __has_include("ca_cert.h")
    // ca_cert.h defines BROKER_CA_PEM: the certificate of the authority that
    // signed your broker's certificate (your hospital CA, or the public root
    // of a cloud broker). The node then refuses an impostor broker.
    #include "ca_cert.h"
    netClient.setCACert(BROKER_CA_PEM);
  #else
    // No ca_cert.h: traffic is encrypted but the broker's identity is NOT
    // checked. Acceptable in the simulator and on the bench only. A hospital
    // deployment must provide ca_cert.h (docs/HOSPITAL_DEPLOYMENT_GUIDE.md).
    netClient.setInsecure();
  #endif
#endif

  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onCommand);
  mqtt.setBufferSize(512);
  mqtt.setKeepAlive(60);
  connectMqtt();

  lastSample = millis() - SAMPLE_INTERVAL_MS;   // sample immediately
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    connectWifi();
  } else if (!mqtt.connected()) {
    connectMqtt();
  }
  mqtt.loop();

  unsigned long now = millis();

  // A change in mains power is sampled at once, so a power cut is timed to
  // the second rather than to the next sampling interval.
  bool mainsChanged = (MAINS_SENSE_PIN >= 0) && lastMains >= 0 && readMains() != lastMains;

  if (now - lastSample >= SAMPLE_INTERVAL_MS || mainsChanged) {
    lastSample = now;
    digitalWrite(LED_PIN, HIGH);
    sampleOnce();
    digitalWrite(LED_PIN, LOW);
  }

  if (mqtt.connected() && bufferCount > 0) {
    drainBuffer();
  }

  if (mqtt.connected() && now - lastStatus >= STATUS_INTERVAL_MS) {
    lastStatus = now;
    publishStatus("online");
  }

  delay(50);
}
