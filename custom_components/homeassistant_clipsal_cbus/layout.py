"""Validation of the user supplied C-Bus layout.

This module has no Home Assistant imports on purpose, so it can be tested on
its own. Values arrive from the options flow (YAML typed into a form) or from
the stored config entry, so keys may be ints or strings and numbers may be
ints or floats.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .const import (
    ALARM_TYPES,
    CONF_ALARMS,
    CONF_APPLICATIONS,
    CONF_BLINDS,
    CONF_FANS,
    CONF_LIGHTS,
    CONF_MOTION_SENSORS,
    CONF_SCENES,
    CONF_AC_ZONES,
    DEFAULT_APP_AIR_CONDITIONING,
    DEFAULT_APP_LIGHTING,
    DEFAULT_APP_SCENES,
    DEFAULT_APP_SECURITY,
    DEFAULT_FAN_VALUES,
    DEFAULT_MODE_VALUES,
)

GROUP_MAP_LABELS = {
    CONF_LIGHTS: "Lights",
    CONF_FANS: "Fans",
    CONF_BLINDS: "Blinds",
    CONF_SCENES: "Scenes",
    CONF_MOTION_SENSORS: "Motion sensors",
}

_AC_GROUP_KEYS = (
    "power",
    "mode",
    "fan",
    "temp_up",
    "temp_down",
    "current_temp_group",
    "set_temp_group",
)


class LayoutError(ValueError):
    """The layout contains something that cannot be used."""


def _is_empty(raw: Any) -> bool:
    return raw is None or raw == "" or raw == [] or raw == {}


def _as_int(value: Any, label: str, low: int = 0, high: int = 255) -> int:
    """Convert a user supplied number to an int within a range."""
    if isinstance(value, bool):
        raise LayoutError(f"{label}: expected a whole number, got {value!r}")
    try:
        if isinstance(value, float):
            if not value.is_integer():
                raise ValueError
            number = int(value)
        else:
            number = int(str(value).strip())
    except (TypeError, ValueError):
        raise LayoutError(f"{label}: expected a whole number, got {value!r}") from None
    if not low <= number <= high:
        raise LayoutError(f"{label}: {number} is outside {low}-{high}")
    return number


def parse_group_map(raw: Any, label: str) -> dict[int, str]:
    """Parse ``group: name`` pairs."""
    if _is_empty(raw):
        return {}
    if not isinstance(raw, Mapping):
        raise LayoutError(f"{label}: expected one 'group: name' pair per line")
    result: dict[int, str] = {}
    for key, name in raw.items():
        group = _as_int(key, f"{label} group")
        if group in result:
            raise LayoutError(f"{label}: group {group} is listed twice")
        if not isinstance(name, str) or not name.strip():
            raise LayoutError(f"{label} group {group}: the name must be text")
        result[group] = name.strip()
    return result


@dataclass(frozen=True, slots=True)
class Alarm:
    """A smoke or gas alarm."""

    name: str
    kind: str


def parse_alarms(raw: Any) -> dict[int, Alarm]:
    """Parse ``group: {name, type}`` pairs."""
    if _is_empty(raw):
        return {}
    if not isinstance(raw, Mapping):
        raise LayoutError("Alarms: expected a group number followed by 'name' and 'type'")
    result: dict[int, Alarm] = {}
    for key, item in raw.items():
        group = _as_int(key, "Alarms group")
        if group in result:
            raise LayoutError(f"Alarms: group {group} is listed twice")
        if not isinstance(item, Mapping):
            raise LayoutError(f"Alarms group {group}: expected 'name' and 'type'")
        name = item.get("name")
        kind = item.get("type")
        if not isinstance(name, str) or not name.strip():
            raise LayoutError(f"Alarms group {group}: 'name' is required")
        if kind not in ALARM_TYPES:
            raise LayoutError(
                f"Alarms group {group}: 'type' must be one of {', '.join(ALARM_TYPES)}"
            )
        result[group] = Alarm(name=name.strip(), kind=kind)
    return result


def _parse_value_map(
    raw: Any, defaults: Mapping[str, int], label: str, *, allow_zero: bool
) -> dict[str, int]:
    values = dict(defaults)
    if not _is_empty(raw):
        if not isinstance(raw, Mapping):
            raise LayoutError(f"{label}: expected 'name: value' lines")
        for name, value in raw.items():
            if name not in defaults:
                raise LayoutError(
                    f"{label}: unknown name '{name}' (allowed: {', '.join(defaults)})"
                )
            values[name] = _as_int(value, f"{label} {name}")
    if not allow_zero and 0 in values.values():
        raise LayoutError(f"{label}: 0 is reserved for 'off'")
    if len(set(values.values())) != len(values):
        raise LayoutError(f"{label}: two entries share the same value")
    return values


@dataclass(frozen=True, slots=True)
class AcZone:
    """One air conditioning zone."""

    name: str
    power: int
    mode: int
    fan: int
    temp_up: int
    temp_down: int
    current_temp_group: int
    set_temp_group: int
    mode_values: Mapping[str, int]
    fan_values: Mapping[str, int]

    @property
    def unique_key(self) -> str:
        """Stable key used in unique IDs."""
        return self.name.lower().replace(" ", "_")

    @property
    def mode_map(self) -> dict[int, str]:
        """C-Bus value -> mode name."""
        return {0: "off", **{value: name for name, value in self.mode_values.items()}}

    @property
    def fan_map(self) -> dict[int, str]:
        """C-Bus value -> fan speed name."""
        return {value: name for name, value in self.fan_values.items()}

    def to_storage(self) -> dict[str, Any]:
        """Return a JSON friendly form accepted again by parse_ac_zones."""
        return {
            "name": self.name,
            "power": self.power,
            "mode": self.mode,
            "fan": self.fan,
            "temp_up": self.temp_up,
            "temp_down": self.temp_down,
            "current_temp_group": self.current_temp_group,
            "set_temp_group": self.set_temp_group,
            "modes": dict(self.mode_values),
            "fan_speeds": dict(self.fan_values),
        }


def parse_ac_zones(raw: Any) -> list[AcZone]:
    """Parse the list of AC zones."""
    if _is_empty(raw):
        return []
    if not isinstance(raw, list):
        raise LayoutError("AC zones: expected a list; start each zone with '- name: ...'")
    zones: list[AcZone] = []
    seen: set[str] = set()
    allowed = {"name", *_AC_GROUP_KEYS, "modes", "fan_speeds"}
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, Mapping):
            raise LayoutError(f"AC zone {index}: expected 'key: value' lines")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise LayoutError(f"AC zone {index}: 'name' is required")
        name = name.strip()
        label = f"AC zone '{name}'"
        key = name.lower().replace(" ", "_")
        if key in seen:
            raise LayoutError(f"{label}: the name is used twice")
        seen.add(key)
        unknown = set(item) - allowed
        if unknown:
            raise LayoutError(
                f"{label}: unknown setting(s): {', '.join(sorted(map(str, unknown)))}"
            )
        groups: dict[str, int] = {}
        for field_name in _AC_GROUP_KEYS:
            if field_name not in item:
                raise LayoutError(f"{label}: '{field_name}' is required")
            groups[field_name] = _as_int(item[field_name], f"{label} {field_name}")
        zones.append(
            AcZone(
                name=name,
                **groups,
                mode_values=_parse_value_map(
                    item.get("modes"), DEFAULT_MODE_VALUES, f"{label} modes", allow_zero=False
                ),
                fan_values=_parse_value_map(
                    item.get("fan_speeds"),
                    DEFAULT_FAN_VALUES,
                    f"{label} fan_speeds",
                    allow_zero=True,
                ),
            )
        )
    return zones


@dataclass(frozen=True, slots=True)
class Applications:
    """C-Bus application numbers used by the entities."""

    lighting: int = DEFAULT_APP_LIGHTING
    air_conditioning: int = DEFAULT_APP_AIR_CONDITIONING
    scenes: int = DEFAULT_APP_SCENES
    security: int = DEFAULT_APP_SECURITY

    def to_storage(self) -> dict[str, int]:
        """Return a JSON friendly form."""
        return {
            "lighting": self.lighting,
            "air_conditioning": self.air_conditioning,
            "scenes": self.scenes,
            "security": self.security,
        }


def parse_applications(raw: Any) -> Applications:
    """Parse application numbers, falling back to the defaults."""
    if _is_empty(raw):
        return Applications()
    if not isinstance(raw, Mapping):
        raise LayoutError("Application numbers: expected 'name: number' lines")
    defaults = Applications().to_storage()
    unknown = set(raw) - set(defaults)
    if unknown:
        raise LayoutError(
            f"Application numbers: unknown name(s): {', '.join(sorted(map(str, unknown)))}"
        )
    values = {}
    for name, default in defaults.items():
        value = raw.get(name)
        values[name] = default if value is None else _as_int(value, f"Application '{name}'")
    return Applications(**values)


@dataclass(frozen=True, slots=True)
class Layout:
    """Everything the user has told us about their installation."""

    applications: Applications = field(default_factory=Applications)
    lights: dict[int, str] = field(default_factory=dict)
    fans: dict[int, str] = field(default_factory=dict)
    blinds: dict[int, str] = field(default_factory=dict)
    scenes: dict[int, str] = field(default_factory=dict)
    motion_sensors: dict[int, str] = field(default_factory=dict)
    alarms: dict[int, Alarm] = field(default_factory=dict)
    ac_zones: tuple[AcZone, ...] = ()


def parse_layout(options: Mapping[str, Any]) -> Layout:
    """Build a Layout from stored config entry options."""
    return Layout(
        applications=parse_applications(options.get(CONF_APPLICATIONS)),
        lights=parse_group_map(options.get(CONF_LIGHTS), GROUP_MAP_LABELS[CONF_LIGHTS]),
        fans=parse_group_map(options.get(CONF_FANS), GROUP_MAP_LABELS[CONF_FANS]),
        blinds=parse_group_map(options.get(CONF_BLINDS), GROUP_MAP_LABELS[CONF_BLINDS]),
        scenes=parse_group_map(options.get(CONF_SCENES), GROUP_MAP_LABELS[CONF_SCENES]),
        motion_sensors=parse_group_map(
            options.get(CONF_MOTION_SENSORS), GROUP_MAP_LABELS[CONF_MOTION_SENSORS]
        ),
        alarms=parse_alarms(options.get(CONF_ALARMS)),
        ac_zones=tuple(parse_ac_zones(options.get(CONF_AC_ZONES))),
    )


def normalise_devices(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the "devices" form and return what to store."""
    result: dict[str, Any] = {}
    for key, label in GROUP_MAP_LABELS.items():
        groups = parse_group_map(raw.get(key), label)
        result[key] = {str(group): name for group, name in groups.items()}
    alarms = parse_alarms(raw.get(CONF_ALARMS))
    result[CONF_ALARMS] = {
        str(group): {"name": alarm.name, "type": alarm.kind} for group, alarm in alarms.items()
    }
    return result


def normalise_ac_zones(raw: Any) -> list[dict[str, Any]]:
    """Validate the AC zones form and return what to store."""
    return [zone.to_storage() for zone in parse_ac_zones(raw)]


def normalise_applications(raw: Any) -> dict[str, int]:
    """Validate the application numbers form and return what to store."""
    return parse_applications(raw).to_storage()
