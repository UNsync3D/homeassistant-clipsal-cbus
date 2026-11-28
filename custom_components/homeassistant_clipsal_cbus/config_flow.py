"""Config flow and options flow for the Clipsal C-Bus integration."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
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
from .coordinator import async_test_connection
from .layout import (
    Applications,
    LayoutError,
    normalise_ac_zones,
    normalise_applications,
    normalise_devices,
)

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

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the menu."""
        return self.async_show_menu(
            step_id="init", menu_options=["devices", "ac_zones", "applications"]
        )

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
