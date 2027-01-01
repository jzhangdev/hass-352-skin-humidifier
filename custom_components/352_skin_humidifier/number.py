"""Home Assistant number entities for 352 Life devices (e.g. wind speed level)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

try:
    from homeassistant.exceptions import HomeAssistantError
except ImportError:  # pragma: no cover - lightweight unit test fallback
    class HomeAssistantError(RuntimeError):
        pass

from .api import SkinHumidifierCoordinator
from .const import DOMAIN, WIND_SPEED_KEYS
from .tsl import coerce_number, extract_property_value


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create controllable number entities for supported 352 device properties."""
    coordinator: SkinHumidifierCoordinator = entry.runtime_data
    props = coordinator.data.properties if coordinator.data is not None else {}
    entities: list[NumberEntity] = []
    if coordinator.schema.has_wind_speed_control(props):
        entities.append(ThreeFiveTwoWindSpeedNumber(coordinator, entry))
    if entities:
        async_add_entities(entities)


class ThreeFiveTwoWindSpeedNumber(CoordinatorEntity[SkinHumidifierCoordinator], NumberEntity):
    """Number slider for directly setting a 352 device's wind speed gear/value."""

    _attr_has_entity_name = True
    _attr_translation_key = "wind_speed"
    _attr_icon = "mdi:fan"
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: SkinHumidifierCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        device_id = str(coordinator.config.get("iot_id") or coordinator.config.get("device_id") or entry.entry_id)
        base_uid = entry.unique_id or f"352:{device_id}"
        self._attr_unique_id = f"{base_uid}:wind_speed"
        props = coordinator.data.properties if coordinator.data is not None else {}
        fw = extract_property_value(props, "HardwareFirmwareVersion", "firmwareVersion")
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=entry.title,
            manufacturer="352",
            model=str(coordinator.config.get("product_name") or coordinator.config.get("product_key") or "352 Device"),
            sw_version=str(fw) if fw else None,
        )

    def _props(self) -> dict[str, Any]:
        return self.coordinator.data.properties if self.coordinator.data is not None else {}

    def _wind_speed_key(self) -> str | None:
        spec = self.coordinator.schema.wind_speed_spec()
        if spec is not None:
            return spec.identifier
        return self.coordinator.schema.resolve_key(
            WIND_SPEED_KEYS, self._props(), rw_only=True, default="WindSpeed"
        )

    @property
    def native_value(self) -> float | None:
        key = self._wind_speed_key()
        candidates = (key, *WIND_SPEED_KEYS) if key else WIND_SPEED_KEYS
        val = coerce_number(extract_property_value(self._props(), *candidates))
        if val is not None:
            return float(val)
        return None

    @property
    def native_min_value(self) -> float:
        min_v, _, _, _ = self.coordinator.schema.wind_speed_bounds(self.native_value)
        return float(min_v)

    @property
    def native_max_value(self) -> float:
        _, max_v, _, _ = self.coordinator.schema.wind_speed_bounds(self.native_value)
        return float(max_v)

    @property
    def native_step(self) -> float:
        _, _, step_v, _ = self.coordinator.schema.wind_speed_bounds(self.native_value)
        return float(step_v)

    async def async_set_native_value(self, value: float) -> None:
        key = self._wind_speed_key()
        if key is None:
            raise HomeAssistantError("Device TSL does not expose a writable wind speed property")
        spec = self.coordinator.schema.wind_speed_spec()
        if spec is not None:
            coerced: int | float = spec.coerce_numeric(value)
        else:
            min_v, max_v, _, _ = self.coordinator.schema.wind_speed_bounds(self.native_value)
            coerced = int(max(min_v, min(max_v, round(value))))
        await self.coordinator.async_set_properties({key: coerced})
