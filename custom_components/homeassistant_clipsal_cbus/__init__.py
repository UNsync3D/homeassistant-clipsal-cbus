"""Clipsal C-Bus (5500SHAC) integration for Home Assistant."""
from __future__ import annotations

import logging

from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .coordinator import CbusConfigEntry, CbusConnectionError, CbusCoordinator
from .layout import Layout, LayoutError, parse_layout

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.LIGHT,
    Platform.SWITCH,
    Platform.COVER,
    Platform.CLIMATE,
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
]


async def async_setup_entry(hass: HomeAssistant, entry: CbusConfigEntry) -> bool:
    """Set up Clipsal C-Bus from a config entry."""
    try:
        layout = parse_layout(entry.options)
    except LayoutError as err:
        _LOGGER.error(
            "The saved C-Bus layout is not valid (%s). Open the integration and choose "
            "Configure to correct it",
            err,
        )
        layout = Layout()

    coordinator = CbusCoordinator(
        hass, entry.entry_id, entry.data[CONF_HOST], entry.data[CONF_PORT], layout
    )
    try:
        await coordinator.async_start()
    except CbusConnectionError as err:
        raise ConfigEntryNotReady(str(err)) from err

    entry.async_on_unload(coordinator.async_stop)
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: CbusConfigEntry) -> None:
    """Reload when the layout changes."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: CbusConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
