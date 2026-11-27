"""Shared base entity."""
from __future__ import annotations

from collections.abc import Callable

from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .coordinator import CbusCoordinator


class CbusEntity(Entity):
    """Base class: push updates, no polling."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, coordinator: CbusCoordinator) -> None:
        self._coordinator = coordinator

    def _subscribe(self, app: int, group: int, apply: Callable[[int], None]) -> None:
        """Apply the last known value, then apply and publish every new one."""

        @callback
        def _update(level: int) -> None:
            apply(level)
            self.async_write_ha_state()

        self.async_on_remove(
            async_dispatcher_connect(self.hass, self._coordinator.signal(app, group), _update)
        )
        if (value := self._coordinator.get_level(app, group)) is not None:
            apply(value)
