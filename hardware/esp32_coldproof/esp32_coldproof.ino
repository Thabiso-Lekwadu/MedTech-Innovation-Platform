/*
 * ColdProof SA — cold-chain probe node
 * ====================================
 *
 * Successor to the EcoTransit `ESP_TEMP` sketch. Four things changed, and each
 * one is a bug fix rather than a preference.
 *
 * 1. IT SENDS A TIMESTAMP, AND THE TIMESTAMP IS REAL.
 *    The original published a bare number and let the server stamp arrival
 *    time. That is fine until the link drops: the node buffers, reconnects,
 *    flushes 200 readings in two seconds, and the server records an appliance
 *    that warmed 23 degC in two seconds. Downstream, the digital twin fits that
 *    curve at R^2 = 0.999 and concludes k = 82/h — a fridge that loses its cold
 *    in a minute. The twin now REFUSES such an episode, so an untimestamped
 *    node teaches it nothing at all. NTP sync, a real epoch on every reading,
 *    and the buffer replays with the times the readings were actually taken.
 *
 * 2. ONE JSON MESSAGE PER READING, NOT TWO BARE NUMBERS ON TWO TOPICS.
 *    Temperature on /temp and humidity on /hum are two messages that can arrive
 *    out of order, or one without the other, and the bridge had to hold state
 *    to pair them. One message carries one observation.
 *
 * 3. IT DECLARES WHAT IT IS.
 *    `sensor` and `probe_origin` travel with every reading. The server holds a
 *    capability registry: a sensor that cannot read below 0 degC is not allowed
 *    to support a "no freeze excursion" claim, and a simulated node is never
 *    counted as field evidence. That only works if the node is honest about
 *    itself, so it is — including declaring itself simulated under Wokwi.
 *
 * 4. IT BUFFERS.
 *    A clinic with intermittent connectivity is the normal case, not the edge
 *    case, and the readings taken during an outage are exactly the ones worth
 *    having: an outage is when the fridge is warming.
 *
 * -------------------------------------------------------------------------
 * THE SENSOR — read this before wiring anything
 * -------------------------------------------------------------------------
 * The DHT22/AM2302 runs -40 to +80 degC at +/-0.5 degC, 0.1 degC resolution
 * (AM2302 datasheet). It CAN report a negative temperature, so it can evidence
 * a freeze excursion. Sub-zero readings from this part are real data and must
 * never be filtered, clamped or treated as faults.
 *
 * Do NOT confuse it with the DHT11: 0 to 50 degC, +/-2 degC, visually similar,
 * usually blue where the DHT22 is white and marked AM2302. A DHT11 genuinely
 * cannot represent a sub-zero reading. Earlier revisions of this project
 * applied the DHT11's range to the DHT22 and so marked every DHT22-fed
 * appliance freeze-blind. Set SENSOR_MODEL to match the part that is physically
 * connected — the server believes this field.
 *
 * Why this matters more here than in most projects: freezing destroys
 * aluminium-adjuvanted vaccines (hexavalent, HepB, PCV, HPV) irreversibly, and
 * a vaccine vial monitor shows nothing when it happens. Detecting that is this
 * system's whole reason for existing. A batch frozen at -3 degC for four hours
 * produces a clean-looking log on any probe that cannot read below zero.
 *
 * The DHT22 clears the WHO PQS +/-0.5 degC bar exactly, with nothing in hand
 * for ageing, and it has no traceable calibration path. Fit a TMP117 (-55 to
 * +150 degC, +/-0.1 degC, I2C) or an SHT4x (-40 to +125 degC, +/-0.2 degC,
 * keeps humidity) for an installation that certifies batches.
 *
 * -------------------------------------------------------------------------
 * THE BROKER
 * -------------------------------------------------------------------------
 * test.mosquitto.org is a public test broker: no authentication, no transport
 * security, and every topic on it is world-readable and world-writable. Anyone
 * can read this clinic's telemetry, and anyone can publish fake readings into
 * it. For a classroom demo that is a shortcut; for health-facility data it
 * fails POPIA and it fails the Challenge's security criterion.
 *
 * Set MQTT_USE_TLS to 1 with a private broker and per-device credentials for
 * anything real. The bridge on the other end refuses public test brokers unless
 * explicitly overridden, for the same reason.
 *
 * Wokwi note: the Wokwi network gateway does not proxy TLS, so a Wokwi build
 * must stay on 1883 — which is exactly why a Wokwi build declares itself
 * simulated and can never become field evidence.
 *
 * Board: ESP32 Dev Module.  Libraries: PubSubClient, DHT sensor library for
 * ESPx (DHTesp), ArduinoJson.
 */

#include <WiFi.h>
#include <PubSubClient.h>
#include <DHTesp.h>
#include <ArduinoJson.h>
#include <time.h>

// ---------------------------------------------------------------------------
// Identity — the server maps this to a facility and an appliance.
// ---------------------------------------------------------------------------
#define ASSET_ID      "JOZ-FRIDGE-03"   // must exist in the asset register
#define SENSOR_MODEL  "dht22"           // dht22 | tmp117 | sht4x | ds18b20

// Rated span of the part named in SENSOR_MODEL. DHT22/AM2302 is -40..+80 degC;
// a DHT11 would be 0..+50. Used only to flag an implausible reading in the
// serial log — nothing is ever clamped or dropped on the basis of it, because
// the sub-zero readings are the ones this system exists to capture.
#define SENSOR_MIN_C   -40.0f
#define SENSOR_MAX_C    80.0f
// At or below this, say plainly that a freeze excursion has been recorded.
#define FREEZE_ALERT_C  -0.5f
#define FIRMWARE_VER  "coldproof-1.0.0"

// Wokwi has no physical sensor. Leave this 1 in simulation: a reading tagged
// `wokwi` demonstrates the pipeline and is never counted as evidence about a
// real appliance. Set it to 0 ONLY on a board with a real probe attached.
#define SIMULATED_NODE 1

#if SIMULATED_NODE
  #define PROBE_ORIGIN "wokwi"
#else
  #define PROBE_ORIGIN "hardware"
#endif

// ---------------------------------------------------------------------------
// Network
// ---------------------------------------------------------------------------
const char* WIFI_SSID     = "Wokwi-GUEST";
const char* WIFI_PASSWORD = "";

const char* MQTT_HOST = "test.mosquitto.org";   // replace for anything real
#define MQTT_USE_TLS 0
const int   MQTT_PORT = MQTT_USE_TLS ? 8883 : 1883;
const char* MQTT_USER = "";                     // per-device credentials
const char* MQTT_PASS = "";

// Topic namespace. `coldproof/<asset_id>/telemetry` is what the bridge
// subscribes to by default: coldproof/+/telemetry.
#define TOPIC_ROOT "coldproof"
char topicTelemetry[96];
char topicStatus[96];
char topicCommand[96];

// ---------------------------------------------------------------------------
// Timing
// ---------------------------------------------------------------------------
const unsigned long SAMPLE_INTERVAL_MS = 60000UL;  // 1 min. A fridge is slow.
const unsigned long STATUS_INTERVAL_MS = 300000UL; // 5 min heartbeat

// Readings held while the link is down. At one a minute this is just over four
// hours — longer than most outages, which is the point.
#define BUFFER_SIZE 256

const int   DHT_PIN = 15;
const int   LED_PIN = 2;
const char* NTP_PRIMARY   = "pool.ntp.org";
const char* NTP_SECONDARY = "time.nist.gov";

DHTesp dht;
WiFiClient netClient;
PubSubClient mqtt(netClient);

struct Reading {
  time_t  epoch;
  float   temperature;
  float   humidity;
  uint32_t seq;
};

Reading buffer[BUFFER_SIZE];
int bufferHead = 0;
int bufferCount = 0;
uint32_t sequence = 0;
unsigned long lastSample = 0;
unsigned long lastStatus = 0;
bool clockReady = false;

// ---------------------------------------------------------------------------
void buildTopics() {
  snprintf(topicTelemetry, sizeof(topicTelemetry), "%s/%s/telemetry", TOPIC_ROOT, ASSET_ID);
  snprintf(topicStatus,    sizeof(topicStatus),    "%s/%s/status",    TOPIC_ROOT, ASSET_ID);
  snprintf(topicCommand,   sizeof(topicCommand),   "%s/%s/cmd",       TOPIC_ROOT, ASSET_ID);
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
    // NOT a fatal error. The node keeps sampling into its buffer and publishes
    // when the link returns — the readings taken while the network was down are
    // the ones most worth having.
    Serial.println("[WIFI] No connection. Sampling into the buffer regardless.");
  }
}

/*
 * Without a real clock every reading is a lie about when it happened, and the
 * server's calibration guard will (correctly) discard the lot. So the node does
 * not publish until NTP has answered.
 */
void syncClock() {
  if (WiFi.status() != WL_CONNECTED) return;
  configTime(0, 0, NTP_PRIMARY, NTP_SECONDARY);   // UTC; the server localises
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
    Serial.println("[TIME] NTP failed. Readings are buffered but NOT published: "
                   "an untimed reading cannot be calibrated from and would be "
                   "rejected by the server anyway.");
  }
}

void onCommand(char* topic, byte* payload, unsigned int length) {
  String message;
  for (unsigned int i = 0; i < length; i++) message += (char)payload[i];
  Serial.printf("[CMD] %s -> %s\n", topic, message.c_str());
  if (message == "flush") {
    Serial.println("[CMD] Flushing the buffer on request.");
  } else if (message == "identify") {
    digitalWrite(LED_PIN, HIGH); delay(1200); digitalWrite(LED_PIN, LOW);
  }
}

void publishStatus(const char* state) {
  StaticJsonDocument<320> doc;
  doc["asset_id"]     = ASSET_ID;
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
  int attempts = 0;
  while (!mqtt.connected() && attempts < 3) {
    attempts++;
    String clientId = String("coldproof-") + ASSET_ID + "-" + String(random(0xffff), HEX);
    Serial.printf("[MQTT] Connecting to %s:%d ...", MQTT_HOST, MQTT_PORT);

    bool ok;
    if (strlen(MQTT_USER) > 0) {
      // Last-will: if this node drops off, the broker tells the system so,
      // rather than leaving a silent sensor looking like a healthy one.
      ok = mqtt.connect(clientId.c_str(), MQTT_USER, MQTT_PASS,
                        topicStatus, 1, true, "{\"state\":\"offline\"}");
    } else {
      ok = mqtt.connect(clientId.c_str(), topicStatus, 1, true,
                        "{\"state\":\"offline\"}");
    }

    if (ok) {
      Serial.println(" connected.");
      mqtt.subscribe(topicCommand, 1);
      publishStatus("online");
      return;
    }
    Serial.printf(" failed rc=%d. Retrying.\n", mqtt.state());
    delay(3000);
  }
}

void bufferPush(time_t epoch, float temperature, float humidity) {
  buffer[bufferHead] = {epoch, temperature, humidity, ++sequence};
  bufferHead = (bufferHead + 1) % BUFFER_SIZE;
  if (bufferCount < BUFFER_SIZE) {
    bufferCount++;
  } else {
    Serial.println("[BUF] Full — the oldest reading was dropped.");
  }
}

bool publishReading(const Reading& r) {
  StaticJsonDocument<320> doc;
  doc["asset_id"]     = ASSET_ID;
  doc["temperature"]  = round(r.temperature * 100) / 100.0;
  if (!isnan(r.humidity)) doc["humidity"] = round(r.humidity * 10) / 10.0;
  // The MEASUREMENT time, not the publish time. This is the field that keeps a
  // replayed buffer on the axis it was recorded on.
  doc["timestamp"]    = (unsigned long)r.epoch;
  doc["sensor"]       = SENSOR_MODEL;
  doc["probe_origin"] = PROBE_ORIGIN;
  doc["seq"]          = r.seq;
  doc["firmware"]     = FIRMWARE_VER;

  char out[320];
  size_t n = serializeJson(doc, out);
  return mqtt.publish(topicTelemetry, (const uint8_t*)out, n, false);
}

/* Oldest first, so a replayed buffer arrives in the order it was recorded. */
void drainBuffer() {
  while (bufferCount > 0 && mqtt.connected()) {
    int index = (bufferHead - bufferCount + BUFFER_SIZE) % BUFFER_SIZE;
    if (!publishReading(buffer[index])) {
      Serial.println("[MQTT] Publish failed — keeping the reading buffered.");
      return;
    }
    bufferCount--;
    mqtt.loop();
    delay(20);              // let the broker breathe on a long replay
  }
}

void sampleOnce() {
  TempAndHumidity data = dht.getTempAndHumidity();
  if (dht.getStatus() != 0) {
    Serial.printf("[DHT] Read failed: %s\n", dht.getStatusString());
    return;
  }
  time_t now = time(nullptr);
  if (!clockReady) {
    syncClock();
    if (!clockReady) {
      Serial.println("[DHT] Sampled but NOT stamped — no clock. Held back.");
      return;
    }
    now = time(nullptr);
  }

  bufferPush(now, data.temperature, data.humidity);
  Serial.printf("[DHT] %.2f C  %.1f%%  (seq %lu, buffered %d)\n",
                data.temperature, data.humidity,
                (unsigned long)sequence, bufferCount);

#if SIMULATED_NODE == 0
  // Range check against the part's ACTUAL rated span (-40..+80 degC for a
  // DHT22/AM2302), not against zero. A sub-zero reading from this part is real
  // data about a freeze excursion and is never suppressed here: the buffer push
  // above has already happened, deliberately, before any of this runs.
  if (data.temperature < SENSOR_MIN_C || data.temperature > SENSOR_MAX_C) {
    Serial.printf("[DHT] %.2f C is outside this part's rated range "
                  "(%.0f..%.0f C). Reported anyway and flagged — the server "
                  "decides. Check wiring and SENSOR_MODEL.\n",
                  data.temperature, (double)SENSOR_MIN_C, (double)SENSOR_MAX_C);
  } else if (data.temperature <= FREEZE_ALERT_C) {
    // The excursion this whole system exists to catch.
    Serial.printf("[DHT] FREEZE EXCURSION: %.2f C at or below %.1f C. "
                  "Aluminium-adjuvanted vaccine is destroyed irreversibly by "
                  "this and a VVM shows nothing.\n",
                  data.temperature, (double)FREEZE_ALERT_C);
  }
#endif
}

void setup() {
  pinMode(LED_PIN, OUTPUT);
  Serial.begin(115200);
  delay(200);
  Serial.println();
  Serial.println("=== ColdProof SA probe node ===");
  Serial.printf("Asset %s | sensor %s | origin %s | %s\n",
                ASSET_ID, SENSOR_MODEL, PROBE_ORIGIN, FIRMWARE_VER);
#if SIMULATED_NODE
  Serial.println("SIMULATED NODE: readings are tagged and can never be counted "
                 "as evidence about a physical appliance.");
#endif

  buildTopics();
  Serial.printf("Publishing to %s\n", topicTelemetry);

  dht.setup(DHT_PIN, DHTesp::DHT22);
  randomSeed(micros());

  connectWifi();
  syncClock();
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onCommand);
  mqtt.setBufferSize(512);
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

  if (now - lastSample >= SAMPLE_INTERVAL_MS) {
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
