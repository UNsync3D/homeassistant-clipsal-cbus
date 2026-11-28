"""Constants for the Clipsal C-Bus integration.

Nothing in here describes a particular building. The devices (lights, blinds,
AC zones and so on) are entered by the user and stored in the config entry.
"""
from __future__ import annotations

DOMAIN = "homeassistant_clipsal_cbus"
DEFAULT_PORT = 8087

# Application number of the SHAC "user parameter" space, where it publishes
# room temperatures and set points. This is a property of the SHAC itself.
APP_USER_PARAM = 250

# Common C-Bus application numbers. These are only defaults: they can be
# changed in the options flow under "Application numbers".
DEFAULT_APP_LIGHTING = 56
DEFAULT_APP_AIR_CONDITIONING = 48
DEFAULT_APP_SCENES = 202
DEFAULT_APP_SECURITY = 208

# Keys used in the config entry options.
CONF_LIGHTS = "lights"
CONF_FANS = "fans"
CONF_BLINDS = "blinds"
CONF_SCENES = "scenes"
CONF_MOTION_SENSORS = "motion_sensors"
CONF_ALARMS = "alarms"
CONF_AC_ZONES = "ac_zones"
CONF_APPLICATIONS = "applications"

ALARM_TYPES = ("smoke", "gas")

# Typical value encodings for air conditioning zones. They can be overridden
# per zone, because zones on the same controller are not always identical.
DEFAULT_MODE_VALUES = {"heat": 10, "cool": 20, "fan_only": 30, "dry": 40, "auto": 50}
DEFAULT_FAN_VALUES = {"low": 20, "medium": 30, "high": 40, "auto": 50}
