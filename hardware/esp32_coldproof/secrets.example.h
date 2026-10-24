// Template for secrets.h. Copy this file to secrets.h (which is git-ignored),
// fill in the values for THIS node, and flash. Never put real values in this
// file or in esp32_coldproof.ino: anything committed to git stays in the
// repository's history.
//
// One MQTT username and password per node, created on your broker, so a node
// can be revoked on its own if it is lost or stolen (see
// docs/HOSPITAL_DEPLOYMENT_GUIDE.md, "The MQTT broker").
#pragma once
#define SECRET_WIFI_SSID      "your-clinic-wifi"
#define SECRET_WIFI_PASSWORD  "change-me"
#define SECRET_MQTT_HOST      "broker.example.org"
#define SECRET_MQTT_USER      "probe-ASSET-ID"
#define SECRET_MQTT_PASS      "change-me"
