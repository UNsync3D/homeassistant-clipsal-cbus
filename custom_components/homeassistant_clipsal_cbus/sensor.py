"""Sensor platform: zone temperatures."""
from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import APP_USER_PARAM
from .coordinator import CbusConfigEntry, CbusCoordinator
from .entity import CbusEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: CbusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up one temperature sensor per distinct temperature group."""
    coordinator = entry.runtime_data
    seen: set[int] = set()
    entities: list[CbusTempSensor] = []
    for zone in coordinator.layout.ac_zones:
        if zone.current_temp_group not in seen:
            seen.add(zone.current_temp_group)
            entities.append(
                CbusTempSensor(coordinator, zone.current_temp_group, f"{zone.name} Temperature")
            )
    async_add_entities(entities)


class CbusTempSensor(CbusEntity, SensorEntity):
    """A room temperature published by the SHAC."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, coordinator: CbusCoordinator, group: int, name: str) -> None:
        super().__init__(coordinator)
        self._group = group
        self._attr_name = name
        self._attr_unique_id = f"cbus_temp_{group}"
        self._attr_native_value = None

    def _apply(self, level: int) -> None:
        self._attr_native_value = float(level)

    async def async_added_to_hass(self) -> None:
        self._subscribe(APP_USER_PARAM, self._group, self._apply)
