"""Config flow and options flow for the Clipsal C-Bus integration."""
from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    APP_USER_PARAM,
    CONF_AC_ZONES,
    CONF_ALARMS,
    CONF_APPLICATIONS,
    CONF_BLINDS,
    CONF_FANS,
    CONF_LIGHTS,
    CONF_MOTION_SENSORS,
    CONF_SCENES,
    DEFAULT_PORT,
    DOMAIN,
)
from .coordinator import CbusCoordinator, async_fetch_touch_page, async_test_connection
from .discovery import (
    DEFAULT_HTTP_PORT,
    REVIEW_KINDS,
    Candidate,
    Draft,
    DiscoveryAuthError,
    DiscoveryConnectionError,
    DiscoveryError,
    build_draft,
    parse_touch_page,
    zones_for_form,
)
from .layout import (
    Applications,
    LayoutError,
    normalise_ac_zones,
    normalise_applications,
    normalise_devices,
    parse_ac_zones,
    parse_applications,
    parse_group_map,
)

CONF_HTTP_PORT = "http_port"
CONF_INCLUDE = "include"
CONF_NAMES = "names"
CONF_TEST = "test"

# How long a light, fan or blind is left changed during a test.
TEST_SECONDS = {CONF_LIGHTS: 2, CONF_FANS: 3, CONF_BLINDS: 3}
# How long to wait for an AC set point to report back after a test press.
AC_TEST_WAIT = 2

SUMMARY_LABELS = {
    CONF_LIGHTS: "Lights",
    CONF_FANS: "Fans",
    CONF_BLINDS: "Blinds and curtains",
    CONF_MOTION_SENSORS: "Motion sensors",
    CONF_SCENES: "Scenes",
    CONF_AC_ZONES: "Air conditioning zones",
}

DEVICE_KEYS = (
    CONF_LIGHTS,
    CONF_FANS,
    CONF_BLINDS,
    CONF_SCENES,
    CONF_MOTION_SENSORS,
    CONF_ALARMS,
)


class CbusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the SHAC address. Devices are added afterwards via Configure."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> CbusOptionsFlow:
        """Return the options flow."""
        return CbusOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the first step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]
            await self.async_set_unique_id(f"cbus_{host}_{port}")
            self._abort_if_unique_id_configured()
            error = await async_test_connection(async_get_clientsession(self.hass), host, port)
            if error is None:
                return self.async_create_entry(
                    title=f"Clipsal C-Bus ({host})",
                    data={CONF_HOST: host, CONF_PORT: port},
                )
            errors["base"] = error

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): int,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )


class CbusOptionsFlow(OptionsFlow):
    """Describe the installation: devices, AC zones and application numbers."""

    def __init__(self) -> None:
        """Start with nothing found."""
        self._draft: Draft | None = None
        self._steps: list[str] = []
        self._result: dict[str, Any] = {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the menu."""
        return self.async_show_menu(
            step_id="init", menu_options=["discover", "devices", "ac_zones", "applications"]
        )

    # Discovery ---------------------------------------------------------------

    @property
    def _applications(self) -> Applications:
        try:
            return parse_applications(self.config_entry.options.get(CONF_APPLICATIONS))
        except LayoutError:
            return Applications()

    def _coordinator(self) -> CbusCoordinator | None:
        """The live connection, if the integration is running."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return None
        return getattr(self.config_entry, "runtime_data", None)

    async def async_step_discover(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Read the object list from the SHAC's touch page."""
        errors: dict[str, str] = {}
        detail = ""
        if user_input is not None:
            port = int(user_input[CONF_HTTP_PORT])
            session = async_get_clientsession(self.hass)
            try:
                html = await async_fetch_touch_page(
                    session, self.config_entry.data[CONF_HOST], port
                )
                objects = parse_touch_page(html)
            except DiscoveryAuthError:
                errors["base"] = "auth_required"
            except DiscoveryConnectionError as err:
                errors["base"] = "cannot_connect"
                detail = str(err)
            except DiscoveryError as err:
                errors["base"] = "invalid_response"
                detail = str(err)
            else:
                options = self.config_entry.options
                self._draft = build_draft(objects, self._applications, options)
                self._result = {}
                self._steps = [
                    f"discover_{kind}"
                    for kind in REVIEW_KINDS
                    if self._draft.candidates[kind]
                ]
                if self._draft.ac_zones or options.get(CONF_AC_ZONES):
                    self._steps.append("discover_ac_zones")
                if self._steps:
                    return await self._next_step()
                errors["base"] = "nothing_found"

        schema = vol.Schema(
            {
                vol.Required(CONF_HTTP_PORT, default=DEFAULT_HTTP_PORT): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=65535, step=1, mode=selector.NumberSelectorMode.BOX
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="discover",
            data_schema=schema,
            errors=errors,
            description_placeholders={"detail": detail},
        )

    async def _next_step(self) -> ConfigFlowResult:
        if self._steps:
            return await getattr(self, f"async_step_{self._steps.pop(0)}")()
        return await self.async_step_discover_confirm()

    async def _review(
        self, kind: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Tick, name and test the groups found for one kind of device."""
        assert self._draft is not None
        candidates = self._draft.candidates[kind]
        by_group = {c.group: c for c in candidates}
        status = ""
        error = False
        if user_input is None:
            suggested: dict[str, Any] = {
                CONF_INCLUDE: [str(c.group) for c in candidates if c.selected],
                CONF_NAMES: {c.group: c.name for c in candidates},
            }
        else:
            suggested = {
                CONF_INCLUDE: user_input.get(CONF_INCLUDE) or [],
                CONF_NAMES: user_input.get(CONF_NAMES) or {},
            }
            try:
                names = parse_group_map(user_input.get(CONF_NAMES), "Names")
            except LayoutError as err:
                status = f"⚠️ {err}"
                error = True
            else:
                if test := user_input.get(CONF_TEST):
                    group = int(test)
                    status = await self._test_group(kind, group, by_group.get(group))
                else:
                    chosen = sorted(int(g) for g in suggested[CONF_INCLUDE])
                    self._result[kind] = {
                        str(g): names.get(g) or by_group[g].name for g in chosen if g in by_group
                    }
                    return await self._next_step()

        choices = [selector.SelectOptionDict(value=str(c.group), label=c.label) for c in candidates]
        schema = vol.Schema(
            {
                vol.Optional(CONF_INCLUDE): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=choices, multiple=True, mode=selector.SelectSelectorMode.LIST
                    )
                ),
                vol.Optional(CONF_NAMES): selector.ObjectSelector(),
                vol.Optional(CONF_TEST): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=choices, mode=selector.SelectSelectorMode.DROPDOWN
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id=f"discover_{kind}",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors={"base": "invalid_layout"} if error else {},
            description_placeholders={"status": status, "count": str(len(candidates))},
        )

    async def _test_group(self, kind: str, group: int, candidate: Candidate | None) -> str:
        """Briefly drive one group so the user can see what it is."""
        coordinator = self._coordinator()
        if coordinator is None:
            return "⚠️ Testing needs the integration to be connected to the SHAC."
        apps = self._applications
        app = apps.scenes if kind == CONF_SCENES else apps.lighting
        known = coordinator.get_level(app, group)
        if known is None and candidate is not None:
            known = candidate.level
        try:
            if kind == CONF_MOTION_SENSORS:
                state = "unknown" if known is None else ("on" if known else "off")
                return (
                    f"ℹ️ Group {group} reads **{state}**. Trigger the sensor and test "
                    "again to see it change."
                )
            if kind == CONF_SCENES:
                await coordinator.async_write(app, group, 255)
                return f"✅ Triggered group {group}."
            before = known or 0
            target = 255 if before < 128 else 0
            seconds = TEST_SECONDS[kind]
            await coordinator.async_write(app, group, target)
            await asyncio.sleep(seconds)
            await coordinator.async_write(app, group, before)
        except HomeAssistantError as err:
            return f"⚠️ The test could not be sent: {err}"
        if kind == CONF_BLINDS:
            done = f"moved {'open' if target else 'closed'} for {seconds} seconds, then back"
        else:
            done = f"turned {'on' if target else 'off'} for {seconds} seconds, then back"
        return f"✅ Group {group} {done}. If nothing happened, untick it."

    async def async_step_discover_lights(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Review lights."""
        return await self._review(CONF_LIGHTS, user_input)

    async def async_step_discover_fans(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Review fans."""
        return await self._review(CONF_FANS, user_input)

    async def async_step_discover_blinds(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Review blinds and curtains."""
        return await self._review(CONF_BLINDS, user_input)

    async def async_step_discover_motion_sensors(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Review motion sensors."""
        return await self._review(CONF_MOTION_SENSORS, user_input)

    async def async_step_discover_scenes(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Review scenes."""
        return await self._review(CONF_SCENES, user_input)

    async def async_step_discover_ac_zones(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Review, correct and test the AC zones."""
        assert self._draft is not None
        status = ""
        error = False
        if user_input is None:
            suggested_zones: Any = zones_for_form(self._draft, self.config_entry.options)
        else:
            suggested_zones = user_input.get(CONF_AC_ZONES) or []
            try:
                zones = normalise_ac_zones(suggested_zones)
            except LayoutError as err:
                status = f"⚠️ {err}"
                error = True
            else:
                if test := user_input.get(CONF_TEST):
                    status = await self._test_ac(zones, test)
                else:
                    self._result[CONF_AC_ZONES] = zones
                    return await self._next_step()

        try:
            parsed = parse_ac_zones(suggested_zones)
        except LayoutError:
            parsed = []
        tests = []
        for index, zone in enumerate(parsed):
            tests.append(
                selector.SelectOptionDict(
                    value=f"{index}:temp_up",
                    label=f"{zone.name}: press temp up (group {zone.temp_up})",
                )
            )
            tests.append(
                selector.SelectOptionDict(
                    value=f"{index}:temp_down",
                    label=f"{zone.name}: press temp down (group {zone.temp_down})",
                )
            )
        fields: dict[Any, Any] = {vol.Optional(CONF_AC_ZONES): selector.ObjectSelector()}
        if tests:
            fields[vol.Optional(CONF_TEST)] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=tests, mode=selector.SelectSelectorMode.DROPDOWN
                )
            )
        incomplete = ", ".join(
            f"unit {zone.unit} (no {', '.join(zone.missing)})"
            for zone in self._draft.incomplete_zones
        )
        return self.async_show_form(
            step_id="discover_ac_zones",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields), {CONF_AC_ZONES: suggested_zones}
            ),
            errors={"base": "invalid_layout"} if error else {},
            description_placeholders={"status": status, "incomplete": incomplete or "none"},
        )

    async def _test_ac(self, zones: list[dict[str, Any]], test: str) -> str:
        """Press temp up or down once and report which set point moved."""
        coordinator = self._coordinator()
        if coordinator is None:
            return "⚠️ Testing needs the integration to be connected to the SHAC."
        index, _, field = test.partition(":")
        try:
            zone = zones[int(index)]
        except (ValueError, IndexError):
            return "⚠️ That zone is no longer in the list. Choose the test again."
        group = zone[field]
        set_points = {z["name"]: z["set_temp_group"] for z in zones}
        before = {
            name: coordinator.get_level(APP_USER_PARAM, g) for name, g in set_points.items()
        }
        try:
            await coordinator.async_write(self._applications.air_conditioning, group, 1)
        except HomeAssistantError as err:
            return f"⚠️ The test could not be sent: {err}"
        await asyncio.sleep(AC_TEST_WAIT)
        changed = []
        for name, set_group in set_points.items():
            after = coordinator.get_level(APP_USER_PARAM, set_group)
            if after != before[name]:
                changed.append(f"{name} {before[name]} → {after}")
        pressed = f"Pressed {field.replace('_', ' ')} for {zone['name']} (group {group})."
        if not changed:
            return (
                f"ℹ️ {pressed} No set point changed. The group may belong to another "
                "unit, or the unit may be off."
            )
        return f"✅ {pressed} Set points that changed: {', '.join(changed)}."

    async def async_step_discover_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save what was reviewed."""
        if user_input is not None:
            return self.async_create_entry(data={**self.config_entry.options, **self._result})
        lines = [
            f"- {SUMMARY_LABELS[key]}: {len(value)}" for key, value in self._result.items()
        ]
        return self.async_show_form(
            step_id="discover_confirm",
            data_schema=vol.Schema({}),
            description_placeholders={"summary": "\n".join(lines) or "- nothing"},
        )

    # Manual editing ----------------------------------------------------------

    def _form(
        self,
        step_id: str,
        schema: vol.Schema,
        error: str,
    ) -> ConfigFlowResult:
        return self.async_show_form(
            step_id=step_id,
            data_schema=schema,
            errors={"base": "invalid_layout"} if error else {},
            description_placeholders={"error": error},
        )

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Lights, fans, blinds, scenes, motion sensors and alarms."""
        error = ""
        if user_input is not None:
            try:
                updates = normalise_devices(user_input)
            except LayoutError as err:
                error = f"⚠️ {err}"
            else:
                return self.async_create_entry(data={**self.config_entry.options, **updates})
        source = user_input if user_input is not None else self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    key, description={"suggested_value": source.get(key) or {}}
                ): selector.ObjectSelector()
                for key in DEVICE_KEYS
            }
        )
        return self._form("devices", schema, error)

    async def async_step_ac_zones(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Air conditioning zones."""
        error = ""
        if user_input is not None:
            try:
                zones = normalise_ac_zones(user_input.get(CONF_AC_ZONES))
            except LayoutError as err:
                error = f"⚠️ {err}"
            else:
                return self.async_create_entry(
                    data={**self.config_entry.options, CONF_AC_ZONES: zones}
                )
        source = user_input if user_input is not None else self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_AC_ZONES,
                    description={"suggested_value": source.get(CONF_AC_ZONES) or []},
                ): selector.ObjectSelector()
            }
        )
        return self._form("ac_zones", schema, error)

    async def async_step_applications(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """C-Bus application numbers."""
        error = ""
        if user_input is not None:
            try:
                apps = normalise_applications(user_input)
            except LayoutError as err:
                error = f"⚠️ {err}"
            else:
                return self.async_create_entry(
                    data={**self.config_entry.options, CONF_APPLICATIONS: apps}
                )
        current = {
            **Applications().to_storage(),
            **(self.config_entry.options.get(CONF_APPLICATIONS) or {}),
        }
        number = selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0, max=255, step=1, mode=selector.NumberSelectorMode.BOX
            )
        )
        schema = vol.Schema(
            {
                vol.Required(name, description={"suggested_value": value}): number
                for name, value in current.items()
            }
        )
        return self._form("applications", schema, error)
