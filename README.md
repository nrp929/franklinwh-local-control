# FranklinWH aGate Local Control

Poll and control your [FranklinWH](https://franklinwh.com/) battery system directly via the aGate gateway's local TCP protocol — **no cloud dependency, no vendor app required**.

## What this does

- **Read** real-time battery SOC, solar power, grid import/export, and home load
- **Set operating mode** (Time-Of-Use / Self-Consumption / Emergency Backup)
- **Publish to MQTT** for Home Assistant, Node-RED, or any broker client
- **Receive mode commands via MQTT** — e.g. trigger from HA automations

## How it works

The FranklinWH aGate gateway exposes a local TCP service on port `9000` (on the `10.100.1.x` hotspot network). This project uses [voidstarr's `franklinwh-local`](https://github.com/voidstarr/franklinwh-local) library to speak that protocol.

**Protocol summary:**
- TCP connection to gateway at `10.100.1.1:9000`
- Payloads are JSON, encrypted with a simple byte-shift cipher: `enc[i] = (plain[i] + i + 66) & 0xFF`
- Key command types: `1302` (device detail), `1725` (mode list), `1727` (set mode)
- Modes: Emergency Backup (`1`), Self-Consumption (`2`), Time-Of-Use (`3`)

> ⚠️ **Important Note**
> 
> This integration uses a reverse-engineered protocol. It may break if FranklinWH updates their gateway firmware or changes the API. Keep this code updated and monitor GitHub issues for compatibility reports.

## Quick start

### 1. Network setup

Your machine needs to be on the FranklinWH gateway's hotspot network (`10.100.1.x`). Options:

- **WiFi adapter** connected to the FranklinWH AP (see [Connecting WiFi](#connecting-wifi) below)
- **Dedicated VM** with USB WiFi passthrough (see [Bridge Setup](#bridge-setup) below)
- **Any device** that can reach `10.100.1.1:9000`

#### Connecting WiFi

The FranklinWH AP password is derived from the gateway's serial number. The password is typically the last 12 characters of the serial number (printed on the device label).

```bash
# Replace with your actual serial's last 12 characters
PASSWORD="XXXXXXXXXXXX"

nmcli dev wifi connect "FranklinWH-xxxx" password "$PASSWORD"
```

Alternatively, you can use the `wpa_supplicant` command or your OS's WiFi settings.

### 2. Install dependencies

```bash
python3 -m venv franklinwh-env
source franklinwh-env/bin/activate
pip install -r requirements.txt
```

### 3. Configure

Copy and edit the environment file:

```bash
cp .env.example .env
# Edit .env with your gateway IP and MQTT broker details
```

### 4. Run the bridge

```bash
source .env && python3 mqtt_bridge.py
```

You should see sensor data published to MQTT every 5 seconds.

## MQTT topics

### Published (read-only sensors)

| Topic | Value |
|---|---|
| `franklinwh/solar_w` | Current solar power (W) |
| `franklinwh/solar_kwh` | Total solar energy (kWh) |
| `franklinwh/battery_w` | Battery charge/discharge power (W) |
| `franklinwh/soc_pct` | Battery state of charge (%) |
| `franklinwh/grid_w` | Grid power (W, +import / -export) |
| `franklinwh/grid_import_kwh` | Total grid import (kWh) |
| `franklinwh/grid_export_kwh` | Total grid export (kWh) |
| `franklinwh/home_load_w` | Home load power (W) |
| `franklinwh/battery_charge_kwh` | Total battery charge (kWh) |
| `franklinwh/battery_discharge_kwh` | Total battery discharge (kWh) |
| `franklinwh/mode` | Current mode name (string) |

### Subscribed (commands)

| Topic | Payload | Action |
|---|---|---|
| `franklinwh/set_mode` | `tou` | Switch to Time-Of-Use mode |
| `franklinwh/set_mode` | `self_consumption` | Switch to Self-Consumption mode |
| `franklinwh/set_mode` | `emergency_backup` | Switch to Emergency Backup mode |

## Available Data Points

The following data points can be retrieved from the aGate gateway via the local TCP protocol. The bridge currently publishes a subset to MQTT; you can extend it by adding more fields from the gateway responses.

### Device Info (`QUERY_DEVICE_INFO`)
- `IBG_SN` — Serial number
- `equipNo` — Equipment number
- `model` — Device model
- `firmwareVersion` — Firmware version

### Device Detail (`DEVICE_DETAIL_INFO`)
- `name` — Current mode name (e.g., "TOU-D-PRIME")
- `soc` — Battery state of charge (%)
- `p_fhp` — Battery power (W)
- `equipNo`, `model`, `firmwareVersion`

### AC Power (`DEVICE_APOWER_INFO`)
- `batterySoc` — Battery SOC (%)
- `batteryPower` — Battery charge/discharge power (W)
- `homeLoad` — Home load power (W)
- `batteryCharge` — Total battery charge energy (kWh)
- `batteryDischarge` — Total battery discharge energy (kWh)

### Solar (`SOLAR_INFO`)
- `solarPower` — Current solar power (W)
- `totalSolarEnergy` — Total solar energy generated (kWh)

### Energy Management (`EMS`)
- `gridPower` — Grid power (W, +import / -export)
- `gridImport` — Total grid import energy (kWh)
- `gridExport` — Total grid export energy (kWh)

### Alarms (`DEVICE_ALARMS`)
- `alarmList` — List of active alarms
- `alarmCount` — Number of active alarms

### Mode (`MODE_V2`)
- `modeType` — Mode type number (1=Backup, 2=Self-Consumption, 3=Time-Of-Use)
- `name` — Mode name
- `list` — List of all available modes with IDs and names

### SunSpec/Modbus (`SUNSPEC_MODBUS`)
- `enable` — IEEE 2030.5 enabled/disabled
- `sunsMdEn` — SunSpec Modbus enabled/disabled
- `ip`, `port`, `uri` — Network settings
- `dcap2030_5`, `lfdi`, `sfdi`, `pin` — Configuration parameters
- `status2030_5` — Connection status

## Bridge setup (dedicated VM)

For reliable 24/7 operation, run the bridge on a dedicated lightweight VM:

1. Create a small Ubuntu server VM (1 vCPU, 512 MB RAM)
2. Pass through a USB WiFi adapter to the VM
3. Connect the WiFi adapter to the FranklinWH AP (`10.100.1.x`)
4. Install dependencies and deploy `mqtt_bridge.py` as a systemd service

```bash
# Copy the example service file
cp examples/franklinwh-mqtt.service ~/.config/systemd/user/

# Edit to match your paths, then enable:
systemctl --user daemon-reload
systemctl --user enable --now franklinwh-mqtt.service

# Watch the logs
journalctl --user -u franklinwh-mqtt -f
```

## Home Assistant integration

### MQTT sensors

Add these to your `configuration.yaml` or as an MQTT discovery entry:

```yaml
sensor:
  - platform: mqtt
    state_topic: "franklinwh/soc_pct"
    name: "FranklinWH Battery SOC"
    unit_of_measurement: "%"
    device_class: battery

  - platform: mqtt
    state_topic: "franklinwh/solar_w"
    name: "FranklinWH Solar Power"
    unit_of_measurement: "W"
    device_class: power

  - platform: mqtt
    state_topic: "franklinwh/grid_w"
    name: "FranklinWH Grid Power"
    unit_of_measurement: "W"
    device_class: power

  - platform: mqtt
    state_topic: "franklinwh/home_load_w"
    name: "FranklinWH Home Load"
    unit_of_measurement: "W"
    device_class: power

  - platform: mqtt
    state_topic: "franklinwh/mode"
    name: "FranklinWH Mode"
```

### Select entity for mode control

To change modes via Home Assistant, create a select entity that publishes to the `franklinwh/set_mode` topic:

```yaml
select:
  - platform: mqtt
    name: "FranklinWH Operating Mode"
    command_topic: "franklinwh/set_mode"
    state_topic: "franklinwh/mode"
    options:
      - "tou"
      - "self_consumption"
      - "emergency_backup"
    value_template: "{{ state_attr('select.franklinwh_operating_mode', 'current_option') }}"
```

This gives you a dropdown in HA to switch between:
- **TOU** (Time-Of-Use)
- **Self-Consumption**
- **Emergency Backup**

### Automations

See [`examples/ha-automation.yaml`](examples/ha-automation.yaml) for a complete time-of-use optimization automation that uses this select entity.

## Protocol Details (for transparency and extensibility)

The following protocol information is documented to allow others to understand, extend, or maintain the integration if needed.

### Encryption

Payloads are encrypted with a simple byte-shift cipher:
```python
def encrypt(plaintext: str) -> bytes:
    return bytes((b + i + 66) & 0xFF for i, b in enumerate(plaintext.encode()))
```

Decryption is the inverse:
```python
def decrypt(ciphertext: bytes) -> str:
    return ''.join(chr((b - i - 66) & 0xFF) for i, b in enumerate(ciphertext))
```

### Key Command Types

| cmdType | Name | Purpose |
|---|---|---|
| 1302 | `DEVICE_DETAIL_INFO` | Query device detail (includes current mode name) |
| 1725 | `MODE_V2` | Query available modes (returns list with IDs) |
| 1727 | `MODE_SETTING_V2` | Set operating mode (requires mode ID from MODE_V2) |

### Mode Values

| Value | Name | Description |
|---|---|---|
| 1 | `Backup` | Emergency Backup mode (battery reserves charge) |
| 2 | `Self-Consumption` | Charge from solar, discharge to home load |
| 3 | `Time-Of-Use` | Optimize based on utility rate schedule |

### MQTT Topics

**Published (read-only):**
- `franklinwh/solar_w` — Current solar power (W)
- `franklinwh/solar_kwh` — Total solar energy (kWh)
- `franklinwh/battery_w` — Battery charge/discharge power (W)
- `franklinwh/soc_pct` — Battery state of charge (%)
- `franklinwh/grid_w` — Grid power (W, +import / -export)
- `franklinwh/grid_import_kwh` — Total grid import (kWh)
- `franklinwh/grid_export_kwh` — Total grid export (kWh)
- `franklinwh/home_load_w` — Home load power (W)
- `franklinwh/battery_charge_kwh` — Total battery charge (kWh)
- `franklinwh/battery_discharge_kwh` — Total battery discharge (kWh)
- `franklinwh/mode` — Current mode name (string)

**Subscribed (commands):**
- `franklinwh/set_mode` — Accepts: `tou`, `self_consumption`, `emergency_backup`

## Troubleshooting

| Problem | Fix |
|---|---|
| `ConnectionRefusedError` | Make sure you're on the FranklinWH hotspot (`10.100.1.x`) and the gateway is reachable: `ping 10.100.1.1` |
| `ImportError: franklinwh_local` | Run `pip install franklinwh-local` in your venv |
| Mode change fails | The gateway assigns dynamic IDs to modes. The bridge refreshes these every ~8 minutes. Wait a cycle and retry |
| No MQTT messages | Verify `MQTT_BROKER` is set correctly in `.env` and the broker accepts connections: `mosquitto_sub -h <broker> -t '#'` |
| WiFi drops | Use a dedicated VM with USB passthrough rather than sharing the adapter with your main machine |

## Disclaimer

This project uses a reverse-engineered protocol. It is not affiliated with or endorsed by FranklinWH. Use at your own risk — changing battery modes affects how your system operates and may impact your energy costs or backup readiness.

## License

MIT — see [LICENSE](LICENSE)
