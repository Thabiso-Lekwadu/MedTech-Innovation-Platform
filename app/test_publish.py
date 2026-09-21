"""Publish a few fake readings to HiveMQ, standing in for the ESP32.

Run in the same venv as the bridge, with the bridge running in a second terminal:

    python test_publish.py

Uses the same COLDPROOF_MQTT_* values as the bridge (from .env or the environment).
Reports connection problems and gives up after a timeout instead of hanging.
"""
import json
import os
import ssl
import sys
import threading
import time

import paho.mqtt.client as mqtt

try:
    from coldproof_sa.lib.weather_engine import load_dotenv
    load_dotenv()
except ImportError:
    pass


def clean(value: str) -> str:
    """Strip stray spaces and quotes that a hand-edited .env often carries."""
    return value.strip().strip('"').strip("'").strip()


try:
    HOST = clean(os.environ["COLDPROOF_MQTT_HOST"])
    USER = clean(os.environ["COLDPROOF_MQTT_USER"])
    PASSWORD = clean(os.environ["COLDPROOF_MQTT_PASSWORD"])
except KeyError as missing:
    sys.exit(f"{missing} is not set. The .env file was not found or not loaded.")
PORT = int(clean(os.environ.get("COLDPROOF_MQTT_PORT", "8883")))
ASSET = "JOZ-FRIDGE-03"
TOPIC = f"coldproof/{ASSET}/telemetry"

# Normal readings, then two sub-zero ones to exercise the freeze path.
TEMPS = [4.8, 5.1, 5.4, 3.2, 0.6, -1.2, -2.0]

print(f"Host {HOST!r}  port {PORT}  user {USER!r}  password length {len(PASSWORD)}")

connected = threading.Event()
refused = []


def on_connect(_client, _userdata, _flags, reason_code, _properties):
    if reason_code.is_failure:
        refused.append(str(reason_code))
        print(f"Broker REFUSED the connection: {reason_code}")
    else:
        print("Connected to broker.")
    connected.set()


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="coldproof-test-pub")
client.on_connect = on_connect
client.username_pw_set(USER, PASSWORD)
client.tls_set_context(ssl.create_default_context())

try:
    client.connect(HOST, PORT, keepalive=60)
except Exception as exc:
    sys.exit(f"Could not open a connection to {HOST}:{PORT}: {exc}")

client.loop_start()
if not connected.wait(timeout=15):
    client.loop_stop()
    sys.exit("No answer from the broker after 15 s. Check the host, port and your network.")
if refused:
    client.loop_stop()
    sys.exit("Fix the credentials in HiveMQ / .env and try again.")

for seq, temp in enumerate(TEMPS, start=1):
    payload = {
        "asset_id": ASSET,
        "temperature": temp,
        "humidity": 52.0,
        "timestamp": int(time.time()),
        "sensor": "dht22",
        "probe_origin": "wokwi",   # tagged as simulated, like the Wokwi node
        "seq": seq,
    }
    info = client.publish(TOPIC, json.dumps(payload), qos=1)
    info.wait_for_publish(timeout=10)
    if info.is_published():
        print(f"published {temp:5.1f} C  (seq {seq})")
    else:
        print(f"NOT acknowledged: {temp:5.1f} C. The credential may lack publish "
              f"permission on {TOPIC}.")
        break
    time.sleep(2)

client.loop_stop()
client.disconnect()