#!/usr/bin/env python3
"""
FranklinWH aGate → MQTT Bridge

Polls the FranklinWH gateway via its local TCP protocol and publishes
battery, solar, grid, and load metrics to an MQTT broker. Also listens
for mode-change commands on the ``franklinwh/set_mode`` topic.

Requires:
    franklinwh-local  (pip install franklinwh-local)
    paho-mqtt         (pip install paho-mqtt)

Configuration via environment variables (see .env.example):
    FWH_GATEWAY       Gateway IP  (default: 10.100.1.1)
    FWH_PORT          Gateway port (default: 9000)
    MQTT_BROKER       Broker hostname/IP
    MQTT_PORT         Broker port  (default: 1883)
    MQTT_USER         MQTT username
    MQTT_PASS         MQTT password
    POLL_INTERVAL     Seconds between polls (default: 5)

Mode commands — publish one of the following to ``franklinwh/set_mode``:
    tou                → Time-Of-Use (TOU-D-PRIME)
    self_consumption   → Self-Consumption
    emergency_backup   → Emergency Backup

Example systemd service — see examples/franklinwh-mqtt.service
"""

import json
import os
import time
import paho.mqtt.client as mqtt
from franklinwh_local import LocalClient, CommunicationCmd

# ---------------------------------------------------------------------------
# Configuration — all values come from environment variables
# ---------------------------------------------------------------------------
FWH_GATEWAY = os.environ.get("FWH_GATEWAY", "10.100.1.1")
FWH_PORT = int(os.environ.get("FWH_PORT", "9000"))

MQTT_BROKER = os.environ.get("MQTT_BROKER", "")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_USER", "")
MQTT_PASS = os.environ.get("MQTT_PASS", "")

POLL_INTERVAL = int(os.environ.get("POLL_INTERVAL", "5"))
MQTT_BASE_TOPIC = "franklinwh"

# Field mapping: gateway key → MQTT topic suffix
FIELD_MAP = {
    "p_fhp":       "battery_w",
    "p_uti":       "grid_w",
    "p_load":      "home_load_w",
    "kwh_sun":     "solar_kwh",
    "p_sun":       "solar_w",
    "soc":         "soc_pct",
    "kwh_uti_in":  "grid_import_kwh",
    "kwh_uti_out": "grid_export_kwh",
    "kwh_fhp_chg": "battery_charge_kwh",
    "kwh_fhp_di":  "battery_discharge_kwh",
}

# MQTT command string → gateway mode name (used to look up the dynamic ID)
MODE_NAMES = {
    "tou":              "TOU-D-PRIME",
    "self_consumption":  "Self-Consumption",
    "emergency_backup":  "Emergency Backup",
}


# ---------------------------------------------------------------------------
# MQTT callbacks
# ---------------------------------------------------------------------------
def on_mode_command(client, userdata, msg):
    """Handle incoming mode-change commands."""
    mode_str = msg.payload.decode().strip().lower()
    mode_name = MODE_NAMES.get(mode_str)
    if mode_name is None:
        print(f"unknown mode request: {mode_str}")
        return

    fwh_client = userdata.get("fwh_client")
    mode_ids = userdata.get("mode_ids", {})

    if fwh_client is None:
        print("no aGate connection, skipping mode change")
        return

    target_id = mode_ids.get(mode_name)
    if target_id is None:
        # Try to refresh mode IDs from the gateway
        try:
            mv = fwh_client.request(CommunicationCmd.MODE_V2, {"opt": 1})
            for m in mv.get("dataArea", {}).get("list", []):
                mode_ids[m["name"]] = m["id"]
            target_id = mode_ids.get(mode_name)
        except Exception as e:
            print(f"failed to refresh mode IDs: {e}")
            return

    if target_id is None:
        print(f"mode '{mode_name}' not found in gateway")
        return

    try:
        resp = fwh_client.request(
            CommunicationCmd.MODE_SETTING_V2,
            {"opt": 3, "current_id": target_id},
        )
        print(f"mode set → {resp.get('dataArea', resp)}")
    except Exception as e:
        print(f"mode set failed: {e}")


# ---------------------------------------------------------------------------
# Polling & publishing
# ---------------------------------------------------------------------------
def poll_and_publish(fwh_client, mqtt_client):
    """Query device detail and publish every field to MQTT."""
    result = fwh_client.query_device_detail()
    data = result.get("dataArea", result)

    for raw_key, topic_suffix in FIELD_MAP.items():
        if raw_key in data:
            mqtt_client.publish(
                f"{MQTT_BASE_TOPIC}/{topic_suffix}", str(data[raw_key])
            )
        else:
            print(f"warning: {raw_key} missing from response")

    # Publish current mode name
    mqtt_client.publish(
        f"{MQTT_BASE_TOPIC}/mode", str(data.get("name", "unknown"))
    )


def connect_gateway():
    """Open a persistent connection to the aGate gateway."""
    c = LocalClient(host=FWH_GATEWAY, port=FWH_PORT)
    c.connect()
    return c


def refresh_mode_ids(fwh_client, userdata):
    """Query MODE_V2 to build mode-name → ID mapping."""
    try:
        mv = fwh_client.request(CommunicationCmd.MODE_V2, {"opt": 1})
        mode_ids = {}
        for m in mv.get("dataArea", {}).get("list", []):
            mode_ids[m["name"]] = m["id"]
        userdata["mode_ids"] = mode_ids
        print(f"mode IDs refreshed: {mode_ids}")
    except Exception as e:
        print(f"failed to refresh mode IDs: {e}")


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def main():
    if not MQTT_BROKER:
        print("ERROR: set MQTT_BROKER environment variable")
        raise SystemExit(1)

    # ---- MQTT connection ---------------------------------------------------
    mqtt_client = mqtt.Client()
    if MQTT_USER:
        mqtt_client.username_pw_set(MQTT_USER, MQTT_PASS)
    mqtt_client.connect(MQTT_BROKER, MQTT_PORT, keepalive=60)
    mqtt_client.user_data_set({"fwh_client": None, "mode_ids": {}})
    mqtt_client.on_message = on_mode_command
    mqtt_client.subscribe(f"{MQTT_BASE_TOPIC}/set_mode")
    mqtt_client.loop_start()

    # ---- Polling loop ------------------------------------------------------
    fwh_client = None
    poll_count = 0
    MODE_REFRESH_INTERVAL = 100  # refresh mode IDs every ~8 min

    while True:
        try:
            if fwh_client is None:
                fwh_client = connect_gateway()
                old_ids = mqtt_client.user_data_get().get("mode_ids", {})
                mqtt_client.user_data_set(
                    {"fwh_client": fwh_client, "mode_ids": old_ids}
                )
                refresh_mode_ids(fwh_client, mqtt_client.user_data_get())
                print("connected to aGate")

            poll_and_publish(fwh_client, mqtt_client)
            poll_count += 1

            # Periodic mode-ID refresh (handles firmware updates mid-session)
            if poll_count % MODE_REFRESH_INTERVAL == 0:
                refresh_mode_ids(fwh_client, mqtt_client.user_data_get())

        except (ConnectionError, OSError, ValueError) as e:
            print(f"aGate connection lost: {e}, reconnecting...")
            if fwh_client:
                fwh_client.close()
            fwh_client = None
            mqtt_client.user_data_set({"fwh_client": None, "mode_ids": {}})
            time.sleep(2)
            continue

        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
