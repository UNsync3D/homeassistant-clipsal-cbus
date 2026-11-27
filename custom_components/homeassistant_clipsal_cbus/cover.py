"""Cover platform: blinds and curtains."""
from __future__ import annotations

from typing import Any

from homeassistant.components.cover import ATTR_POSITION, CoverEntity, CoverEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import CbusConfigEntry, CbusCoordinator
from .entity import CbusEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: CbusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up covers from the configured layout."""
    coordinator = entry.runtime_data
    async_add_entities(
        CbusBlind(coordinator, group, name) for group, name in coordinator.layout.blinds.items()
    )


class CbusBlind(CbusEntity, CoverEntity):
    """A blind or curtain driven as a dimmer level."""

    _attr_supported_features = (
        CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.SET_POSITION
    )

    def __init__(self, coordinator: CbusCoordinator, group: int, name: str) -> None:
        super().__init__(coordinator)
        self._app = coordinator.layout.applications.lighting
        self._group = group
        self._attr_name = name
        self._attr_unique_id = f"cbus_cover_{group}"
        self._level = 0

    @property
    def current_cover_position(self) -> int:
        return round(self._level / 255 * 100)

    @property
    def is_closed(self) -> bool:
        return self._level == 0

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self._coordinator.async_write(self._app, self._group, 255)

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self._coordinator.async_write(self._app, self._group, 0)

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        level = round(kwargs[ATTR_POSITION] / 100 * 255)
        await self._coordinator.async_write(self._app, self._group, level)

    def _apply(self, level: int) -> None:
        self._level = level

    async def async_added_to_hass(self) -> None:
        self._subscribe(self._app, self._group, self._apply)
