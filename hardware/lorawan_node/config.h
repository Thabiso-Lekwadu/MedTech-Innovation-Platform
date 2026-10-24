// ColdProof SA LoRaWAN node: everything a technician sets per node.
//
// Credentials (DevEUI, AppKey, NwkKey) are NOT here: they go in secrets.h,
// which is git-ignored. See docs/LORAWAN_SETUP.md.
#pragma once

// ---------------------------------------------------------------------------
// What this node is
// ---------------------------------------------------------------------------
// 0 = a fridge probe node (probe in a glycol bottle inside the appliance).
// 1 = a room sensor (probe in the room's open air).
// The node's identity on the platform (asset ID or room ID) is set in
// ChirpStack as a device tag, not here, so one firmware image fits every node.
#define NODE_ROLE_ROOM        0

// A second TMP117 OUTSIDE the cabinet, on the same I2C bus with its ADD0 pin
// tied to 3V3 (address 0x49). Only where the room has no room sensor.
#define AMBIENT_PROBE         0

// GPIO reading HIGH while mains power is present (5 V from a USB adapter on
// the appliance's own socket through a 10k/20k divider). -1 = not fitted.
#define MAINS_SENSE_PIN       7

// ---------------------------------------------------------------------------
// Local alarm: sounds at the node itself, with or without any network
// ---------------------------------------------------------------------------
// The alarm band is the appliance's own: 2-8 C for vaccines, 2-6 C for red
// cells, -25 to -15 C for a vaccine freezer. A room sensor has no alarm.
#define ALARM_ENABLED         (NODE_ROLE_ROOM == 0)
#define ALARM_LOW_C           2.0f
#define ALARM_HIGH_C          8.0f
// Consecutive out-of-band samples before the alarm sounds (one sample a
// minute, so 2 = two minutes; a door opening does not set it off).
#define ALARM_DELAY_SAMPLES   2
// Pressing the PRG button silences the buzzer for this long. The light keeps
// flashing and the platform still shows the alarm.
#define SILENCE_MINUTES       30
#define BUZZER_PIN            6        // active buzzer, + to GPIO 6, - to GND
#define SILENCE_BUTTON_PIN    0        // the board's PRG button
#define LED_PIN               35       // the board's white LED

// ---------------------------------------------------------------------------
// Timing
// ---------------------------------------------------------------------------
#define SAMPLE_INTERVAL_S     60       // one reading a minute
#define SAMPLES_PER_UPLINK    5        // one uplink every 5 minutes, or at once on a change
// Batches kept for resending while the gateway or server is unreachable:
// 288 batches of 5 minutes = 24 hours.
#define BACKLOG_BATCHES       288

// ---------------------------------------------------------------------------
// Radio: South Africa uses the EU868 plan (ICASA Annexure B, 2021: 863-870 MHz,
// non-specific short-range devices, 25 mW e.r.p., SANS 300 220).
// ---------------------------------------------------------------------------
#define LORAWAN_REGION        EU868
// Gain of the fitted antenna in dBi. Transmit power is reduced by it so the
// radiated power stays within the 16 dBm EIRP the band allows. The antenna
// supplied with the Heltec board is about 2 dBi; a larger one needs this raised.
#define ANTENNA_GAIN_DBI      2

// ---------------------------------------------------------------------------
// Board: Heltec WiFi LoRa 32 (V3), ESP32-S3 + SX1262.
// ---------------------------------------------------------------------------
#define LORA_NSS              8
#define LORA_DIO1             14
#define LORA_RST              12
#define LORA_BUSY             13
#define LORA_TCXO_VOLTAGE     1.8f
#define I2C_SDA               41
#define I2C_SCL               42
#define VEXT_PIN              36       // powers the OLED; kept OFF to save battery
#define PROBE_ADDR            0x48     // TMP117 inside, ADD0 to GND
#define AMBIENT_ADDR          0x49     // TMP117 outside, ADD0 to 3V3
