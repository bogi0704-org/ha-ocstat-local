# Ocstat / SmartTherm for Home Assistant (local)

Keeps the Wi-Fi receivers of SmartTherm / Ocstat thermostats connected to your own MQTT broker.

After a power cut these receivers can forget the broker and go back to the manufacturer's cloud. This integration notices that and restores the connection. The SmartTherm app keeps working next to it.

**It manages the connection only.** It does not create a thermostat entity yet: room temperature and control come from MQTT entities that you set up yourself. The receivers send and accept raw data on `<MAC>/up` and `<MAC>/down`.

Not affiliated with the manufacturer. Tested on receivers with a Hi-Flying HF-LPT230 module, firmware 4.13.31.

## What it does

- Finds the receivers on the local network. Other devices with the same Wi-Fi module are not offered.
- Checks each receiver every 5 minutes, and restores its settings when they are wrong.
- Changes nothing while the MQTT broker is down.
- Repairs a receiver at most 3 times in 6 hours, then shows a message under **Settings > Repairs**.

A repair restarts the Wi-Fi module of the receiver, not the heating.

| Entity (per receiver) | Meaning |
|---|---|
| Connection to Home Assistant | On while the receiver is connected to your broker |
| Connection to the app cloud | On while the app connection works |
| Status | Connected, not connected, broker unavailable, repair failed, unreachable |
| Last repair | When the connection was last restored |
| Reconnect | Button: writes the settings again now |

## Requirements

- Home Assistant 2026.12 or newer
- An MQTT broker that the receivers can reach, such as the Mosquitto app, with a login for them (no commas)
- Home Assistant and the receivers on the same network. Otherwise, enter the address of a receiver during setup.

## Installation

1. In Home Assistant, go to **Settings > Marketplace > Add from link**, and enter `bogi0704-org/ha-ocstat-local`.
2. Open it and select **Install**.
3. Go to **Settings > Devices & services > Add integration** and choose **Ocstat / SmartTherm (local)**.

To add or replace a receiver later, remove the integration and add it again. Removing it leaves the settings of the receivers as they are.

## Security

The configuration channel of the Wi-Fi module (UDP 48899) has no password, and MQTT login data is sent unencrypted in the local network. Use a separate broker login for the receivers.

## Back to the manufacturer's setting

Remove the integration first. Then send these commands to the receiver on UDP port 48899, after the usual Hi-Flying handshake:

```
AT+NETP=TCP,Client,8804,www.ocstat-thermostat.com
AT+SOCKB=NONE
AT+Z
```

## Development

```
uv venv --python 3.14
uv pip install pytest-homeassistant==2026.12.2
uv run --no-project pytest
```

The tests use simulated receivers and a simulated broker (Linux, needs 127.0.0.2 and 127.0.0.3).
