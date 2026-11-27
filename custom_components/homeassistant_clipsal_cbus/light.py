"""Light platform."""
from __future__ import annotations

from typing import Any

from homeassistant.components.light import ATTR_BRIGHTNESS, ColorMode, LightEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import CbusConfigEntry, CbusCoordinator
from .entity import CbusEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: CbusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up lights from the configured layout."""
    coordinator = entry.runtime_data
    async_add_entities(
        CbusLight(coordinator, group, name) for group, name in coordinator.layout.lights.items()
    )


class CbusLight(CbusEntity, LightEntity):
    """A dimmable C-Bus light."""

    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

    def __init__(self, coordinator: CbusCoordinator, group: int, name: str) -> None:
        super().__init__(coordinator)
        self._app = coordinator.layout.applications.lighting
        self._group = group
        self._attr_name = name
        self._attr_unique_id = f"cbus_light_{group}"
        self._level = 0

    @property
    def is_on(self) -> bool:
        return self._level > 0

    @property
    def brightness(self) -> int:
        return self._level

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._coordinator.async_write(
            self._app, self._group, kwargs.get(ATTR_BRIGHTNESS, 255)
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._coordinator.async_write(self._app, self._group, 0)

    def _apply(self, level: int) -> None:
        self._level = level

    async def async_added_to_hass(self) -> None:
        self._subscribe(self._app, self._group, self._apply)
