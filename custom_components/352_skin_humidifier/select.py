"""Home Assistant select entity for 352 Life device work modes."""
from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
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
from .const import AIR_PURIFIER_MODES, DOMAIN, HUMIDIFIER_MODES, WORK_MODE_KEYS
from .tsl import coerce_number, extract_property_value


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create a work-mode select entity when the 352 device exposes writable WorkMode."""
    coordinator: SkinHumidifierCoordinator = entry.runtime_data
    props = coordinator.data.properties if coordinator.data is not None else {}
    has_work_mode = (
        coordinator.schema.work_mode_spec() is not None
        or coordinator.schema.resolve_key(WORK_MODE_KEYS, props, rw_only=True) is not None
    )
    if not has_work_mode:
        return
    async_add_entities([ThreeFiveTwoWorkModeSelect(coordinator, entry)])


class ThreeFiveTwoWorkModeSelect(CoordinatorEntity[SkinHumidifierCoordinator], SelectEntity):
    """Select entity for switching a 352 device's WorkMode cleanly in Home Assistant."""

    _attr_has_entity_name = True
    _attr_translation_key = "work_mode"
    _attr_icon = "mdi:tune-variant"

    def __init__(self, coordinator: SkinHumidifierCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        device_id = str(coordinator.config.get("iot_id") or coordinator.config.get("device_id") or entry.entry_id)
        base_uid = entry.unique_id or f"352:{device_id}"
        self._attr_unique_id = f"{base_uid}:work_mode"
        props = coordinator.data.properties if coordinator.data is not None else {}
        fw = extract_property_value(props, "HardwareFirmwareVersion", "firmwareVersion")
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=entry.title,
            manufacturer="352",
            model=str(coordinator.config.get("product_name") or coordinator.config.get("product_key") or "352 Device"),
            sw_version=str(fw) if fw else None,
        )

        is_humidifier = coordinator.schema.is_humidifier_device(coordinator.config, props)
        fallback_modes = HUMIDIFIER_MODES if is_humidifier else AIR_PURIFIER_MODES
        self._value_to_mode, self._mode_to_value = coordinator.schema.mode_mappings(fallback_modes)
        self._attr_options = list(self._mode_to_value.keys())

    def _props(self) -> dict[str, Any]:
        return self.coordinator.data.properties if self.coordinator.data is not None else {}

    def _work_mode_key(self) -> str | None:
        return self.coordinator.schema.resolve_key(
            WORK_MODE_KEYS, self._props(), rw_only=True, default="WorkMode"
        )

    @property
    def current_option(self) -> str | None:
        key = self._work_mode_key()
        candidates = (key, *WORK_MODE_KEYS) if key else WORK_MODE_KEYS
        val = extract_property_value(self._props(), *candidates)
        num = coerce_number(val)
        if num is not None and float(num).is_integer():
            return self._value_to_mode.get(int(num))
        if isinstance(val, str) and val in self._mode_to_value:
            return val
        return None

    async def async_select_option(self, option: str) -> None:
        key = self._work_mode_key()
        if key is None:
            raise HomeAssistantError("Device TSL does not expose a writable work mode property")
        if option not in self._mode_to_value:
            raise ValueError(f"Unsupported work mode: {option}")
        await self.coordinator.async_set_properties({key: self._mode_to_value[option]})
