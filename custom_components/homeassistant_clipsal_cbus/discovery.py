"""Find devices on a 5500SHAC from the object list in its touch page.

The SHAC's touch visualisation (``/scada-vis/touch``) embeds two JSON blocks in
its HTML: ``data``, whose ``cbustags`` hold the names of the network,
applications and groups, and ``objects``, which lists every object the SHAC
knows with its raw address, data type and current value.

Nothing found here is trusted as final. SHAC names are often out of date, so
the result is a draft that the user reviews, tests and renames in the options
flow. This module has no Home Assistant imports on purpose, so it can be
tested on its own.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .const import (
    APP_USER_PARAM,
    CONF_AC_ZONES,
    CONF_BLINDS,
    CONF_FANS,
    CONF_LIGHTS,
    CONF_MOTION_SENSORS,
    CONF_SCENES,
)
from .layout import Applications, LayoutError, parse_ac_zones, parse_group_map

TOUCH_PATH = "/scada-vis/touch"
DEFAULT_HTTP_PORT = 80

# Device kinds on the lighting application, in the order they are reviewed.
LIGHTING_KINDS = (CONF_LIGHTS, CONF_FANS, CONF_BLINDS, CONF_MOTION_SENSORS)
REVIEW_KINDS = (*LIGHTING_KINDS, CONF_SCENES)

_PLACEHOLDER_NAMES = {"", "n/a", "na", "none", "spare", "unused", "not used"}
_GROUP_PREFIX = re.compile(r"^\s*(?:trigger\s+)?group\s+\d+\s*[-:]\s*", re.IGNORECASE)
_NUMBERED_NAME = re.compile(r"^\s*(?:trigger\s+)?group\s+(\d+)\b", re.IGNORECASE)
_GENERIC_NAME = re.compile(r"^\s*(?:trigger\s+)?group\s+\d+\s*$", re.IGNORECASE)
_ADDRESS_NAME = re.compile(r"^\s*\d+(?:/\d+)+\s*$")
_MOTION = re.compile(r"\bpir\b|occupan|motion|presence|\bsensor\b", re.IGNORECASE)
_BLIND = re.compile(r"blind|curtain|shutter|shade|awning|louvre", re.IGNORECASE)
_FAN = re.compile(r"\bfans?\b|exhaust", re.IGNORECASE)
_TEST = re.compile(r"\btest\b", re.IGNORECASE)

# AC object names such as "coolmaster_1_Mode" or "Aircon_2_SetTemp", compared
# with spaces, underscores and hyphens removed.
_AC_FIELD = re.compile(r"(\d+)(power|mode|fanspeed|fan|tempup|tempdown)$")
_AC_FIELD_KEYS = {
    "power": "power",
    "mode": "mode",
    "fan": "fan",
    "fanspeed": "fan",
    "tempup": "temp_up",
    "tempdown": "temp_down",
}
_TEMP_FIELD = re.compile(r"(\d+)(currenttemp|roomtemp|settemp|setpoint)$")
_TEMP_FIELD_KEYS = {
    "currenttemp": "current_temp_group",
    "roomtemp": "current_temp_group",
    "settemp": "set_temp_group",
    "setpoint": "set_temp_group",
}
AC_ZONE_FIELDS = (
    "power",
    "mode",
    "fan",
    "temp_up",
    "temp_down",
    "current_temp_group",
    "set_temp_group",
)


class DiscoveryError(Exception):
    """The SHAC's object list could not be read."""


class DiscoveryConnectionError(DiscoveryError):
    """The SHAC's web page could not be reached."""


class DiscoveryAuthError(DiscoveryError):
    """The SHAC asked for a login."""


@dataclass(frozen=True, slots=True)
class ShacObject:
    """One object from the SHAC's object list."""

    app: int
    net: int
    group: int
    name: str | None
    level: int | None
    control: str | None


@dataclass(slots=True)
class Candidate:
    """A group that might be a device, waiting for the user to confirm it."""

    group: int
    shac_name: str | None
    name: str
    selected: bool
    level: int | None = None
    on_shac: bool = True

    @property
    def label(self) -> str:
        """How the group is shown in the review list."""
        if not self.on_shac:
            return f"Group {self.group} (saved, not in the SHAC's list)"
        if not self.shac_name:
            return f"Group {self.group} · no name on the SHAC"
        numbered = _NUMBERED_NAME.match(self.shac_name)
        if numbered and int(numbered.group(1)) == self.group:
            return self.shac_name
        return f"Group {self.group} · {self.shac_name}"


@dataclass(slots=True)
class DraftZone:
    """An air conditioning unit pieced together from object names."""

    unit: int
    name: str
    groups: dict[str, int]

    @property
    def missing(self) -> tuple[str, ...]:
        """Group numbers that could not be found."""
        return tuple(key for key in AC_ZONE_FIELDS if key not in self.groups)

    def to_form(self) -> dict[str, Any]:
        """The zone in the form used by the AC zones screen."""
        return {"name": self.name, **{key: self.groups[key] for key in AC_ZONE_FIELDS}}

    def to_form_partial(self) -> dict[str, Any]:
        """Like to_form, with None for the groups that weren't found."""
        return {"name": self.name, **{key: self.groups.get(key) for key in AC_ZONE_FIELDS}}


@dataclass(slots=True)
class Draft:
    """Everything found on the SHAC, sorted into device kinds."""

    candidates: dict[str, list[Candidate]] = field(
        default_factory=lambda: {kind: [] for kind in REVIEW_KINDS}
    )
    ac_zones: list[DraftZone] = field(default_factory=list)
    ignored: int = 0

    @property
    def complete_zones(self) -> list[DraftZone]:
        """Zones with every group number found."""
        return [zone for zone in self.ac_zones if not zone.missing]

    @property
    def incomplete_zones(self) -> list[DraftZone]:
        """Zones with at least one group number missing."""
        return [zone for zone in self.ac_zones if zone.missing]


def _extract_json(text: str, marker: str, start: int = 0) -> tuple[Any, int]:
    """Return the JSON object that follows ``marker`` and the index after it."""
    at = text.find(marker, start)
    if at == -1:
        raise DiscoveryError(f"'{marker.strip()}' was not found in the touch page")
    begin = text.find("{", at + len(marker))
    if begin == -1:
        raise DiscoveryError(f"No JSON after '{marker.strip()}'")
    depth = 0
    in_string = False
    escaped = False
    for index in range(begin, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[begin : index + 1]), index + 1
                except json.JSONDecodeError as err:
                    raise DiscoveryError(
                        f"The JSON after '{marker.strip()}' could not be read: {err}"
                    ) from err
    raise DiscoveryError(f"The JSON after '{marker.strip()}' is not complete")


def decode_address(raw: int) -> tuple[int, int, int]:
    """Decode a raw SHAC address into (application, network, group)."""
    app = (raw >> 24) & 0xFF
    if app == APP_USER_PARAM:
        return (app, 0, raw & 0xFFFFFF)
    return (app, (raw >> 16) & 0xFF, (raw >> 8) & 0xFF)


def _level(datadec: Any) -> int | None:
    if isinstance(datadec, Mapping):
        datadec = datadec.get("level")
    if isinstance(datadec, bool) or not isinstance(datadec, (int, float)):
        return None
    return int(datadec)


def _control(visparams: Any) -> str | None:
    if not isinstance(visparams, str) or not visparams:
        return None
    try:
        params = json.loads(visparams)
    except json.JSONDecodeError:
        return None
    control = params.get("control") if isinstance(params, Mapping) else None
    return control if isinstance(control, str) and control else None


def parse_touch_page(html: str) -> list[ShacObject]:
    """Read every object, with its name, from the SHAC's touch page."""
    data, end = _extract_json(html, "var data = ")
    objects, _ = _extract_json(html, "objects = ", end)
    raw_objects = objects.get("data") if isinstance(objects, Mapping) else None
    if not isinstance(raw_objects, list) or not raw_objects:
        raise DiscoveryError("The touch page lists no objects")

    names: dict[tuple[int, int, int], str] = {}
    tags = data.get("cbustags") if isinstance(data, Mapping) else None
    for tag in tags or []:
        if not isinstance(tag, Mapping) or tag.get("tagtype") != "G":
            continue
        try:
            key = (int(tag.get("net", 0)), int(tag["app"]), int(tag["tagid"]))
        except (KeyError, TypeError, ValueError):
            continue
        if isinstance(tag.get("tag"), str):
            names[key] = tag["tag"]

    result: dict[tuple[int, int, int], ShacObject] = {}
    for item in raw_objects:
        if not isinstance(item, Mapping) or not isinstance(item.get("id"), int):
            continue
        app, net, group = decode_address(item["id"])
        name = names.get((net, app, group)) or item.get("name")
        if not isinstance(name, str) or _ADDRESS_NAME.match(name) or not name.strip():
            name = None
        result[(app, net, group)] = ShacObject(
            app=app,
            net=net,
            group=group,
            name=name.strip() if name else None,
            level=_level(item.get("datadec")),
            control=_control(item.get("visparams")),
        )
    return [result[key] for key in sorted(result)]


def clean_name(shac_name: str | None, group: int) -> str:
    """Suggest a friendly name: drop "Group 12 - " and fill in blanks."""
    if not shac_name:
        return f"Group {group}"
    name = _GROUP_PREFIX.sub("", shac_name).strip()
    return name or shac_name.strip()


def _is_placeholder(shac_name: str | None) -> bool:
    if not shac_name or _GENERIC_NAME.match(shac_name):
        return True
    return _GROUP_PREFIX.sub("", shac_name).strip().lower() in _PLACEHOLDER_NAMES


def guess_lighting_kind(obj: ShacObject) -> str:
    """Guess what a lighting application group drives from its name."""
    name = obj.name or ""
    if _MOTION.search(name):
        return CONF_MOTION_SENSORS
    if _BLIND.search(name) or obj.control == "shutters":
        return CONF_BLINDS
    if _FAN.search(name):
        return CONF_FANS
    return CONF_LIGHTS


def _squash(name: str | None) -> str:
    return re.sub(r"[\s_\-]+", "", name or "").lower()


def _existing_groups(existing: Mapping[str, Any], kind: str) -> dict[int, str]:
    try:
        return parse_group_map(existing.get(kind), kind)
    except LayoutError:
        return {}


def build_draft(
    objects: list[ShacObject],
    applications: Applications | None = None,
    existing: Mapping[str, Any] | None = None,
) -> Draft:
    """Sort the SHAC's objects into candidate devices.

    Groups already in the saved layout keep their kind and name and start
    selected, so running discovery again does not undo earlier work.
    """
    apps = applications or Applications()
    existing = existing or {}
    saved = {kind: _existing_groups(existing, kind) for kind in REVIEW_KINDS}
    saved_lighting_kind = {
        group: kind for kind in LIGHTING_KINDS for group in saved[kind]
    }

    draft = Draft()
    units: dict[int, dict[str, int]] = {}
    for obj in objects:
        if obj.net != 0:
            draft.ignored += 1
            continue
        if obj.app == apps.lighting:
            kind = saved_lighting_kind.get(obj.group) or guess_lighting_kind(obj)
            in_saved = obj.group in saved[kind]
            draft.candidates[kind].append(
                Candidate(
                    group=obj.group,
                    shac_name=obj.name,
                    name=saved[kind].get(obj.group) or clean_name(obj.name, obj.group),
                    selected=in_saved or not _is_placeholder(obj.name),
                    level=obj.level,
                )
            )
        elif obj.app == apps.scenes:
            in_saved = obj.group in saved[CONF_SCENES]
            placeholder = _is_placeholder(obj.name) or bool(_TEST.search(obj.name or ""))
            draft.candidates[CONF_SCENES].append(
                Candidate(
                    group=obj.group,
                    shac_name=obj.name,
                    name=saved[CONF_SCENES].get(obj.group) or clean_name(obj.name, obj.group),
                    selected=in_saved or not placeholder,
                    level=obj.level,
                )
            )
        elif obj.app == apps.air_conditioning and (
            match := _AC_FIELD.search(_squash(obj.name))
        ):
            units.setdefault(int(match.group(1)), {})[_AC_FIELD_KEYS[match.group(2)]] = obj.group
        elif obj.app == APP_USER_PARAM and (match := _TEMP_FIELD.search(_squash(obj.name))):
            units.setdefault(int(match.group(1)), {})[_TEMP_FIELD_KEYS[match.group(2)]] = obj.group
        else:
            draft.ignored += 1

    # Keep saved groups the SHAC doesn't list, so saving doesn't drop them.
    for kind in REVIEW_KINDS:
        found = {c.group for items in draft.candidates.values() for c in items}
        if kind == CONF_SCENES:
            found = {c.group for c in draft.candidates[CONF_SCENES]}
        for group, name in sorted(saved[kind].items()):
            if group not in found:
                draft.candidates[kind].append(
                    Candidate(group=group, shac_name=None, name=name, selected=True, on_shac=False)
                )

    draft.ac_zones = [
        DraftZone(unit=unit, name=f"AC Zone {unit}", groups=groups)
        for unit, groups in sorted(units.items())
        if any(key in groups for key in ("power", "mode", "fan"))
    ]
    return draft


def zones_for_form(draft: Draft, existing: Mapping[str, Any] | None = None) -> list[dict]:
    """AC zones to pre-fill: the saved ones if there are any, else those found."""
    existing = existing or {}
    try:
        saved = parse_ac_zones(existing.get(CONF_AC_ZONES))
    except LayoutError:
        saved = []
    if saved:
        return [zone.to_storage() for zone in saved]
    return [zone.to_form() for zone in draft.complete_zones]
