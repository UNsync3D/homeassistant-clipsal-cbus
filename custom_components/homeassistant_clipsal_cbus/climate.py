"""Climate platform: air conditioning zones."""
from __future__ import annotations

from typing import Any

from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature, HVACMode
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import APP_USER_PARAM
from .coordinator import CbusConfigEntry, CbusCoordinator
from .entity import CbusEntity
from .layout import AcZone

HVAC_BY_NAME = {
    "cool": HVACMode.COOL,
    "heat": HVACMode.HEAT,
    "fan_only": HVACMode.FAN_ONLY,
    "dry": HVACMode.DRY,
    "auto": HVACMode.AUTO,
}


async def async_setup_entry(
    hass: HomeAssistant, entry: CbusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up one climate entity per configured zone."""
    coordinator = entry.runtime_data
    async_add_entities(CbusClimate(coordinator, zone) for zone in coordinator.layout.ac_zones)


class CbusClimate(CbusEntity, ClimateEntity):
    """An air conditioning zone."""

    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_min_temp = 16
    _attr_max_temp = 30
    _attr_target_temperature_step = 1.0

    def __init__(self, coordinator: CbusCoordinator, zone: AcZone) -> None:
        super().__init__(coordinator)
        self._zone = zone
        self._app = coordinator.layout.applications.air_conditioning
        self._mode_map = zone.mode_map
        self._fan_map = zone.fan_map
        self._attr_name = f"{zone.name} AC"
        self._attr_unique_id = f"cbus_climate_{zone.unique_key}"
        self._attr_hvac_modes = [HVACMode.OFF] + [
            HVAC_BY_NAME[m] for m in zone.mode_values if m in HVAC_BY_NAME
        ]
        self._attr_fan_modes = list(zone.fan_values)
        self._power_on = False
        self._mode: HVACMode = HVACMode.OFF
        self._fan_mode: str | None = None
        self._current_temp: float | None = None
        self._target_temp: float | None = None

    @property
    def hvac_mode(self) -> HVACMode:
        return self._mode if self._power_on else HVACMode.OFF

    @property
    def fan_mode(self) -> str | None:
        return self._fan_mode

    @property
    def current_temperature(self) -> float | None:
        return self._current_temp

    @property
    def target_temperature(self) -> float | None:
        return self._target_temp

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        zone = self._zone
        if hvac_mode == HVACMode.OFF:
            await self._coordinator.async_write(self._app, zone.power, 0)
            return
        value = zone.mode_values.get(hvac_mode.value)
        if value is None:
            return
        await self._coordinator.async_write(self._app, zone.power, 255)
        await self._coordinator.async_write(self._app, zone.mode, value)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        value = self._zone.fan_values.get(fan_mode)
        if value is not None:
            await self._coordinator.async_write(self._app, self._zone.fan, value)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """The SHAC has no absolute set point, so pulse up or down once per degree."""
        target = kwargs.get("temperature")
        if target is None or self._target_temp is None:
            return
        delta = round(target - self._target_temp)
        if delta == 0:
            return
        group = self._zone.temp_up if delta > 0 else self._zone.temp_down
        for _ in range(abs(delta)):
            await self._coordinator.async_write(self._app, group, 1)

    def _apply_power(self, level: int) -> None:
        self._power_on = level > 0

    def _apply_mode(self, level: int) -> None:
        name = self._mode_map.get(level)
        if name in HVAC_BY_NAME:
            self._mode = HVAC_BY_NAME[name]

    def _apply_fan(self, level: int) -> None:
        self._fan_mode = self._fan_map.get(level, self._fan_mode)

    def _apply_current(self, level: int) -> None:
        self._current_temp = float(level)

    def _apply_target(self, level: int) -> None:
        self._target_temp = float(level)

    async def async_added_to_hass(self) -> None:
        zone = self._zone
        self._subscribe(self._app, zone.power, self._apply_power)
        self._subscribe(self._app, zone.mode, self._apply_mode)
        self._subscribe(self._app, zone.fan, self._apply_fan)
        self._subscribe(APP_USER_PARAM, zone.current_temp_group, self._apply_current)
        self._subscribe(APP_USER_PARAM, zone.set_temp_group, self._apply_target)
