"""Binary sensor platform: motion sensors and alarms."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import CbusConfigEntry, CbusCoordinator
from .entity import CbusEntity

ALARM_CLASSES = {
    "smoke": BinarySensorDeviceClass.SMOKE,
    "gas": BinarySensorDeviceClass.GAS,
}


async def async_setup_entry(
    hass: HomeAssistant, entry: CbusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up motion sensors and alarms from the configured layout."""
    coordinator = entry.runtime_data
    layout = coordinator.layout
    entities = [
        CbusBinarySensor(
            coordinator, layout.applications.lighting, g, n, BinarySensorDeviceClass.MOTION
        )
        for g, n in layout.motion_sensors.items()
    ]
    entities += [
        CbusBinarySensor(
            coordinator,
            layout.applications.security,
            g,
            alarm.name,
            ALARM_CLASSES[alarm.kind],
        )
        for g, alarm in layout.alarms.items()
    ]
    async_add_entities(entities)


class CbusBinarySensor(CbusEntity, BinarySensorEntity):
    """A C-Bus group read as on/off."""

    def __init__(
        self,
        coordinator: CbusCoordinator,
        app: int,
        group: int,
        name: str,
        device_class: BinarySensorDeviceClass,
    ) -> None:
        super().__init__(coordinator)
        self._app = app
        self._group = group
        self._attr_name = name
        self._attr_unique_id = f"cbus_binary_{app}_{group}"
        self._attr_device_class = device_class
        self._attr_is_on = False

    def _apply(self, level: int) -> None:
        self._attr_is_on = level > 0

    async def async_added_to_hass(self) -> None:
        self._subscribe(self._app, self._group, self._apply)
