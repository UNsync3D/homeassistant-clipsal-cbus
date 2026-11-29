# Clipsal C-Bus Home Assistant Integration

<img src="custom_components/homeassistant_clipsal_cbus/brand/icon.png" alt="Clipsal C-Bus integration icon" width="96" align="right">

[![GitHub release](https://img.shields.io/github/v/release/UNsync3D/homeassistant-clipsal-cbus)](https://github.com/UNsync3D/homeassistant-clipsal-cbus/releases)
[![License: MIT](https://img.shields.io/github/license/UNsync3D/homeassistant-clipsal-cbus)](LICENSE)

A custom Home Assistant integration for the **Clipsal 5500SHAC** (Wiser C-Bus Network Automation Controller), communicating directly via its WebSocket API — no MQTT broker, no C-Gate, no middleware required.

## Features

- 💡 **Lights** — dimmable, real-time bidirectional sync
- 🌀 **Fans** — on/off control
- 🪟 **Blinds & Curtains** — open/close/position control
- ❄️ **Air Conditioning** — power, mode (Cool/Heat/Fan/Dry/Auto), fan speed, current & set temperature
- 🎬 **Scenes** — trigger C-Bus scenes from HA
- 👁️ **Motion Sensors** — real-time occupancy detection
- 🚨 **Alarms** — smoke and gas alarm monitoring
- 🌡️ **Temperature Sensors** — per-zone current temperature

## Requirements

- Home Assistant 2024.12 or later
- Clipsal 5500SHAC on your local network
- Network access between HA and the SHAC: port 8087 for the connection, and port 80 to find devices

Developed and tested against one real installation: a 5500SHAC with lighting, blinds, sensors and three air conditioning zones. Your group numbers will differ, so you describe your own layout after installing (see [Configuration](#configuration)).

## Installation

### HACS

1. In Home Assistant, open **HACS** and search for **Clipsal C-Bus (5500SHAC)**.
2. Click **Download**, then restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration** and search for **Clipsal C-Bus**.
4. Enter your SHAC IP address and port (default 8087).
5. Describe your devices: see [Configuration](#configuration).

Until the integration is in the HACS default list, add `https://github.com/UNsync3D/homeassistant-clipsal-cbus` as a custom repository (category **Integration**).

### Manual

Copy the `custom_components/homeassistant_clipsal_cbus` folder into your Home Assistant `config/custom_components/` directory, restart, then follow steps 3 to 5 above.

## Configuration

Your devices are stored in the integration's settings, not in any file, so updates never overwrite them. Open **Settings → Devices & services → Clipsal C-Bus → Configure**. Saving reloads the integration.

### Automated setup

Choose **Automated setup**. The integration reads the SHAC's object list from its touch page (`http://<SHAC-IP>/scada-vis/touch`, port 80 by default) and sorts the groups into lights, fans, blinds, motion sensors, scenes and AC zones using their SHAC names, then shows one screen per kind.

Each group is a block headed with its SHAC name, containing:

- **Add**: include it. Groups named N/A, NA or with no name start off; phantom objects can be turned off.
- **Preferred Name**: the friendly name. It starts from the SHAC name with `Group 12 - ` removed. Groups you have already set up keep their names.
- **Type** (lighting groups): light, fan, blind or motion sensor. Change it if a group was sorted wrongly and it moves to that page.
- **Test on Submit**: turn it on and press Submit to check the group. Lights and fans switch for a few seconds and go back, blinds move briefly and go back, motion sensors show their current state, scenes are triggered.

AC zones are blocks too, with all seven group numbers editable and temp up / temp down tests that report which zone's set point changed, which catches mislabelled groups.

Nothing is saved until the last screen. Saving replaces the lights, fans, blinds, motion sensors, scenes and AC zones you reviewed; alarms and application numbers are left as they are. SHAC names are often out of date, so test before trusting them. Automated setup doesn't support SHACs with a web password yet; use manual setup instead.

### Manual setup

Choose **Manual setup**, then the section to edit. Each box takes YAML. Find your group numbers with [the steps below](#finding-your-group-numbers).

#### Devices

One `group: name` line per device. Leave a box empty if you have none.

```yaml
# Lights (dimmable)
1: Kitchen Lights
2: Hallway Lights
```

```yaml
# Fans (on/off)
12: Bathroom Fan
```

```yaml
# Blinds and curtains
40: Lounge Curtain
```

```yaml
# Scenes
0: Goodbye
1: Welcome Home
```

```yaml
# Motion sensors
18: Hallway Occupancy
```

```yaml
# Alarms: type is smoke or gas
9:
  name: Smoke Alarm
  type: smoke
10:
  name: Gas Alarm
  type: gas
```

#### Air conditioning zones

A list with one entry per zone. Each zone needs a name and seven group numbers. Use the SHAC web UI traffic to find them (see below).

```yaml
- name: Living Room
  power: 8                # on/off group (0 = off, 255 = on)
  mode: 11                # mode group
  fan: 10                 # fan speed group
  temp_up: 12             # pulse to raise the set point
  temp_down: 13           # pulse to lower the set point
  current_temp_group: 4   # App 250 group: room temperature
  set_temp_group: 33      # App 250 group: set point
```

Optional per zone: `modes` and `fan_speeds` override the values the SHAC uses. Defaults are modes `heat: 10, cool: 20, fan_only: 30, dry: 40, auto: 50` and fan speeds `low: 20, medium: 30, high: 40, auto: 50`. Zones on the same controller can differ, so set only what is different:

```yaml
- name: Bedroom
  power: 4
  mode: 7
  fan: 6
  temp_up: 18
  temp_down: 9
  current_temp_group: 3
  set_temp_group: 23
  fan_speeds:
    auto: 60
```

> **Tip:** do not assume the lower group number is the mode and the higher is the fan. On the tested installation it was the other way round in every zone. Confirm each group by changing one setting at a time and watching which address appears.

Commands from Home Assistant use the same values in reverse, so one correct set per zone fixes both directions.

#### Application numbers

The defaults (lighting 56, air conditioning 48, scenes 202, security 208) suit most sites. Change them only if your project uses different applications.

## Finding Your Group Numbers

The easiest way to find the correct group numbers for your installation is:

1. Open your SHAC web UI at `http://<SHAC-IP>:8087`
2. Open your browser's Developer Tools (F12)
3. Go to **Network → WS** and click on the WebSocket connection
4. Go to the **Messages** tab
5. Operate a device (turn on a light, change AC mode, etc.)
6. Look for the `groupwrite` message — the `dst` field shows the address in `network/app/group` format

For example, `"dst":"0\/56\/1"` means App 56 (Lighting), Group 1.

### Alternative: list every object from the browser console

Navigate to the following page http://<Your_5500SHAC_IP>/scada-vis/touch, run this in the browser console to list all objects:

```javascript
var objs = objectStore.getObjects();
Object.keys(objs).forEach(function(id) {
  var obj = objs[id];
  console.log(obj.name, obj.address);
});
```

## How It Works

The 5500SHAC exposes a WebSocket endpoint at `ws://<ip>:8087/scada-vis/objects/ws`. This integration maintains a persistent connection, receiving real-time `groupwrite` events and translating them to HA entity state updates. Commands from HA are sent as JSON write commands over the same connection.

State updates may have a slight delay as the SHAC only broadcasts changes when something happens on the C-Bus network.

## Known Limitations

- **Discovery relies on SHAC names.** Finding devices sorts groups by the names in the SHAC project. Alarms (security application) are not in the touch page's object list, so they are entered by hand.
- **Temperature is set by pulses.** The SHAC has no "set to 23°" command, so the integration sends temperature up/down pulses (one per degree) based on the difference from the current set point. Large changes take a moment.
- **Air conditioning state can lag.** Changes made on a wall controller can take up to about a minute to appear in Home Assistant, because the SHAC re-broadcasts AC state periodically rather than on demand.
- **Read-only state requests are not supported.** The integration never asks the SHAC to "update" a group, because that writes zero to it.
- **Tested on one installation.** Other installations may use different groups and values.

## Troubleshooting

**Integration not appearing in the list:**

- Restart Home Assistant after installing and check the logs for errors

**Cannot connect:**

- If the SHAC is offline when Home Assistant starts, the integration shows as *retrying* and connects when it comes back

- Verify the SHAC IP address and port (default 8087)
- Confirm the SHAC web UI is accessible at `http://<ip>:8087`
- Check that HA can reach the SHAC on your network

**Wrong modes or fan speeds:**

- Monitor WebSocket traffic in the SHAC web UI while changing settings
- Set `modes` and `fan_speeds` for that zone in **Configure → Air conditioning zones**
- If changing the fan speed changes the mode (or the reverse), the `mode` and `fan` group numbers are swapped for that zone

**Temperatures read 0 or look wrong:**

- Check that `current_temp_group` and `set_temp_group` point at the right App 250 groups for that zone

**Nothing appears after setup:**

- Entities are created from what you enter under **Configure**. A new setup has none until you add them

**Devices not updating:**

- The SHAC only sends updates when something changes — state will populate as you use devices
- Check HA logs for WebSocket connection errors

## Author

[@UNsync3D](https://github.com/UNsync3D)

## License

[MIT](LICENSE)
