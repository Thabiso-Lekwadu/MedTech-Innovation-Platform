/*
 * ColdProof SA — cold-chain probe node (HiveMQ Cloud / Wokwi-ready)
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

// ---------------------------------------------------------------------------
// Identity
// ---------------------------------------------------------------------------
#define ASSET_ID      "JOZ-FRIDGE-03"
#define SENSOR_MODEL  "dht22"            // dht22 | tmp117 | sht4x | ds18b20
#define FIRMWARE_VER  "coldproof-1.1.1"

#define SENSOR_MIN_C   -40.0f            // DHT22/AM2302 rated span
#define SENSOR_MAX_C    80.0f
#define FREEZE_ALERT_C  -0.5f

// 1 = Wokwi simulator, 0 = real board with a real probe attached.
// Readings from a simulated node are tagged "wokwi" and never count as evidence.
#define SIMULATED_NODE 1

// DHT22 data pin. Matches diagram.json: dht1:SDA -> esp:15
#define DHT_PIN 15

#if SIMULATED_NODE
  #define PROBE_ORIGIN "wokwi"
  const char* WIFI_SSID     = "Wokwi-GUEST";
  const char* WIFI_PASSWORD = "";
  const unsigned long SAMPLE_INTERVAL_MS = 10000UL;   // 10 s for testing
  const unsigned long STATUS_INTERVAL_MS = 60000UL;
#else
  #define PROBE_ORIGIN "hardware"
  const char* WIFI_SSID     = "REMOVED";
  const char* WIFI_PASSWORD = "REMOVED";                     // fill in before flashing
  const unsigned long SAMPLE_INTERVAL_MS = 60000UL;   // a fridge is slow
  const unsigned long STATUS_INTERVAL_MS = 300000UL;
#endif

// ---------------------------------------------------------------------------
// MQTT — HiveMQ Cloud (TLS only, port 8883). Leave MQTT_USE_TLS at 1.
// ---------------------------------------------------------------------------
const char* MQTT_HOST = "REMOVED";
#define MQTT_USE_TLS 1
const int   MQTT_PORT = MQTT_USE_TLS ? 8883 : 1883;
const char* MQTT_USER = "REMOVED";
const char* MQTT_PASS = "REMOVED";   // change this in HiveMQ, then here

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
WiFiClientSecure netClient;
PubSubClient mqtt(netClient);

struct Reading {
  time_t   epoch;
  float    temperature;
  float    humidity;
  uint32_t seq;
};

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
  doc["timestamp"]    = (unsigned long)r.epoch;   // MEASUREMENT time
  doc["sensor"]       = SENSOR_MODEL;
  doc["probe_origin"] = PROBE_ORIGIN;
  doc["seq"]          = r.seq;
  doc["firmware"]     = FIRMWARE_VER;

  char out[320];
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

  // Buffer first, always. Sub-zero readings are real data and are never dropped.
  bufferPush(now, data.temperature, data.humidity);
  Serial.printf("[DHT] %.2f C  %.1f%%  (seq %lu, buffered %d)\n",
                data.temperature, data.humidity,
                (unsigned long)sequence, bufferCount);

  if (data.temperature < SENSOR_MIN_C || data.temperature > SENSOR_MAX_C) {
    Serial.printf("[DHT] %.2f C is outside this part's rated range (%.0f..%.0f C). "
                  "Reported anyway. Check wiring and SENSOR_MODEL.\n",
                  data.temperature, (double)SENSOR_MIN_C, (double)SENSOR_MAX_C);
  } else if (data.temperature <= FREEZE_ALERT_C) {
    Serial.printf("[DHT] FREEZE EXCURSION: %.2f C at or below %.1f C.\n",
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

  dht.setup(DHT_PIN, DHTesp::DHT22);
  randomSeed(micros());

  connectWifi();
  syncClock();

#if MQTT_USE_TLS
  // Encrypts traffic but does not verify the broker's identity. Fine for the
  // simulator and first tests. For a real deployment, replace with
  // netClient.setCACert(ISRG_ROOT_X1_PEM);
  netClient.setInsecure();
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
