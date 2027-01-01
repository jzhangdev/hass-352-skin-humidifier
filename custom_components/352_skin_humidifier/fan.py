"""Home Assistant fan entity for 352 Life humidifiers and air purifiers."""
from __future__ import annotations

import math
from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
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

try:
    from homeassistant.util.percentage import (
        ordered_list_item_to_percentage,
        percentage_to_ordered_list_item,
        percentage_to_ranged_value,
        ranged_value_to_percentage,
    )
except ImportError:  # pragma: no cover - lightweight unit test fallback
    def ordered_list_item_to_percentage(ordered_list: list[int], item: int) -> int:
        if not ordered_list:
            return 0
        idx = ordered_list.index(item) + 1
        return int(round(idx * 100 / len(ordered_list)))

    def percentage_to_ordered_list_item(ordered_list: list[int], percentage: int) -> int:
        if not ordered_list:
            raise ValueError("ordered_list is empty")
        idx = max(0, min(len(ordered_list) - 1, math.ceil(percentage * len(ordered_list) / 100) - 1))
        return ordered_list[idx]

    def ranged_value_to_percentage(low_high_range: tuple[float, float], value: float) -> int:
        low, high = low_high_range
        if high <= low:
            return 100 if value >= low else 0
        offset = low - 1
        return int(round((value - offset) * 100 / (high - offset)))

    def percentage_to_ranged_value(low_high_range: tuple[float, float], percentage: int) -> float:
        low, high = low_high_range
        offset = low - 1
        return offset + (high - offset) * (percentage / 100)

from .api import SkinHumidifierCoordinator
from .const import DOMAIN, POWER_SWITCH_KEYS, WIND_SPEED_KEYS
from .tsl import coerce_bool, coerce_number, extract_property_value


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create a fan entity when the 352 device exposes writable wind speed."""
    coordinator: SkinHumidifierCoordinator = entry.runtime_data
    props = coordinator.data.properties if coordinator.data is not None else {}
    if not coordinator.schema.has_wind_speed_control(props):
        return
    async_add_entities([ThreeFiveTwoFan(coordinator, entry)])


class ThreeFiveTwoFan(CoordinatorEntity[SkinHumidifierCoordinator], FanEntity):
    """Fan control entity backed by a 352 device's wind speed and power properties.

    Intentionally omits preset_modes (exposed via HumidifierEntity and SelectEntity)
    so HomeKit Bridge renders a clean power + speed slider without extra unnamed switches.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "fan"
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, coordinator: SkinHumidifierCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        device_id = str(coordinator.config.get("iot_id") or coordinator.config.get("device_id") or entry.entry_id)
        base_uid = entry.unique_id or f"352:{device_id}"
        self._attr_unique_id = f"{base_uid}:fan"
        props = coordinator.data.properties if coordinator.data is not None else {}
        fw = extract_property_value(props, "HardwareFirmwareVersion", "firmwareVersion")
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=entry.title,
            manufacturer="352",
            model=str(coordinator.config.get("product_name") or coordinator.config.get("product_key") or "352 Device"),
            sw_version=str(fw) if fw else None,
        )

        features = FanEntityFeature.SET_SPEED
        if self._power_key() is not None:
            if hasattr(FanEntityFeature, "TURN_ON"):
                features |= FanEntityFeature.TURN_ON
            if hasattr(FanEntityFeature, "TURN_OFF"):
                features |= FanEntityFeature.TURN_OFF
        self._attr_supported_features = features

    def _props(self) -> dict[str, Any]:
        return self.coordinator.data.properties if self.coordinator.data is not None else {}

    def _power_key(self) -> str | None:
        return self.coordinator.schema.resolve_key(
            POWER_SWITCH_KEYS, self._props(), rw_only=True, default="PowerSwitch"
        )

    def _wind_speed_key(self) -> str | None:
        spec = self.coordinator.schema.wind_speed_spec()
        if spec is not None:
            return spec.identifier
        return self.coordinator.schema.resolve_key(
            WIND_SPEED_KEYS, self._props(), rw_only=True, default="WindSpeed"
        )

    def _raw_wind_speed(self) -> int | float | None:
        key = self._wind_speed_key()
        candidates = (key, *WIND_SPEED_KEYS) if key else WIND_SPEED_KEYS
        return coerce_number(extract_property_value(self._props(), *candidates))

    def _speed_config(self) -> tuple[list[int] | None, tuple[int, int], int]:
        """Return (discrete_active_levels_or_None, (min_active, max_val), step)."""
        min_v, max_v, step_v, levels = self.coordinator.schema.wind_speed_bounds(self._raw_wind_speed())
        active_levels = [lvl for lvl in levels if lvl > 0]
        if active_levels and len(active_levels) <= 20:
            return active_levels, (active_levels[0], active_levels[-1]), step_v
        min_active = max(1, min_v)
        max_active = max(min_active, max_v)
        return None, (min_active, max_active), max(1, step_v)

    @property
    def is_on(self) -> bool:
        return bool(coerce_bool(extract_property_value(self._props(), *POWER_SWITCH_KEYS)))

    @property
    def speed_count(self) -> int:
        active_levels, (min_active, max_active), step_v = self._speed_config()
        if active_levels is not None:
            return len(active_levels)
        return max(1, ((max_active - min_active) // step_v) + 1)

    @property
    def percentage(self) -> int | None:
        if not self.is_on:
            return 0
        raw = self._raw_wind_speed()
        if raw is None:
            return None
        if raw <= 0:
            return 0
        active_levels, speed_range, _ = self._speed_config()
        if active_levels is not None:
            closest = min(active_levels, key=lambda lvl: abs(lvl - raw))
            return ordered_list_item_to_percentage(active_levels, closest)
        clamped = max(speed_range[0], min(speed_range[1], raw))
        return int(ranged_value_to_percentage(speed_range, clamped))

    def _percentage_to_speed_value(self, percentage: int) -> int | float:
        active_levels, speed_range, step_v = self._speed_config()
        if active_levels is not None:
            target: int | float = percentage_to_ordered_list_item(active_levels, percentage)
        else:
            raw_target = percentage_to_ranged_value(speed_range, percentage)
            steps = round((raw_target - speed_range[0]) / step_v)
            target = int(max(speed_range[0], min(speed_range[1], speed_range[0] + steps * step_v)))
        spec = self.coordinator.schema.wind_speed_spec()
        if spec is not None:
            return spec.coerce_numeric(target)
        return int(round(target))

    async def async_set_percentage(self, percentage: int) -> None:
        if percentage <= 0:
            await self.async_turn_off()
            return
        wind_key = self._wind_speed_key()
        if wind_key is None:
            raise HomeAssistantError("Device TSL does not expose a writable wind speed property")
        speed_val = self._percentage_to_speed_value(percentage)
        items: dict[str, Any] = {wind_key: speed_val}
        power_key = self._power_key()
        if not self.is_on and power_key is not None:
            items[power_key] = 1
        await self.coordinator.async_set_properties(items)

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        power_key = self._power_key()
        if power_key is None:
            raise HomeAssistantError("Device TSL does not expose a writable power property")
        items: dict[str, Any] = {power_key: 1}
        if percentage is not None and percentage > 0:
            wind_key = self._wind_speed_key()
            if wind_key is not None:
                items[wind_key] = self._percentage_to_speed_value(percentage)
        await self.coordinator.async_set_properties(items)

    async def async_turn_off(self, **kwargs: Any) -> None:
        power_key = self._power_key()
        if power_key is None:
            raise HomeAssistantError("Device TSL does not expose a writable power property")
        await self.coordinator.async_set_properties({power_key: 0})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        active_levels, speed_range, _ = self._speed_config()
        attrs: dict[str, Any] = {
            "min_wind_speed": speed_range[0],
            "max_wind_speed": speed_range[1],
        }
        wind_key = self._wind_speed_key()
        if wind_key:
            attrs["wind_speed_key"] = wind_key
        raw = self._raw_wind_speed()
        if raw is not None:
            attrs["wind_speed"] = raw
        if active_levels is not None:
            attrs["wind_speed_levels"] = active_levels
        return attrs
