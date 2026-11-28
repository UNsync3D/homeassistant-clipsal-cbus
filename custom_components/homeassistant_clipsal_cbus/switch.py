"""Switch platform: fans and scenes."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import CbusConfigEntry, CbusCoordinator
from .entity import CbusEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: CbusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up fans and scenes from the configured layout."""
    coordinator = entry.runtime_data
    layout = coordinator.layout
    entities: list[SwitchEntity] = [
        CbusFan(coordinator, g, n) for g, n in layout.fans.items()
    ]
    entities += [CbusScene(coordinator, g, n) for g, n in layout.scenes.items()]
    async_add_entities(entities)


class CbusFan(CbusEntity, SwitchEntity):
    """An on/off fan."""

    _attr_icon = "mdi:fan"

    def __init__(self, coordinator: CbusCoordinator, group: int, name: str) -> None:
        super().__init__(coordinator)
        self._app = coordinator.layout.applications.lighting
        self._group = group
        self._attr_name = name
        self._attr_unique_id = f"cbus_fan_{group}"
        self._attr_is_on = False

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._coordinator.async_write(self._app, self._group, 255)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._coordinator.async_write(self._app, self._group, 0)

    def _apply(self, level: int) -> None:
        self._attr_is_on = level > 0

    async def async_added_to_hass(self) -> None:
        self._subscribe(self._app, self._group, self._apply)


class CbusScene(CbusEntity, SwitchEntity):
    """A momentary scene trigger. It always reads as off."""

    _attr_icon = "mdi:palette"
    _attr_is_on = False

    def __init__(self, coordinator: CbusCoordinator, group: int, name: str) -> None:
        super().__init__(coordinator)
        self._app = coordinator.layout.applications.scenes
        self._group = group
        self._attr_name = f"Scene: {name}"
        self._attr_unique_id = f"cbus_scene_{group}"

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._coordinator.async_write(self._app, self._group, 255)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Scenes cannot be switched off."""
