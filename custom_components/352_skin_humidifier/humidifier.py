"""Home Assistant humidifier entity for 352 Life devices."""
from __future__ import annotations

from typing import Any

from homeassistant.components.humidifier import HumidifierEntity, HumidifierEntityFeature
from homeassistant.components.humidifier.const import HumidifierAction
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import DeviceStatusResponse, SkinHumidifierCoordinator
from .const import (
    DOMAIN,
    HUMIDIFIER_MODES,
    HUMIDITY_KEYS,
    HumidifierConf,
    PM25_KEYS,
    POWER_SWITCH_KEYS,
    TARGET_HUMIDITY_KEYS,
    TEMPERATURE_KEYS,
    WIND_SPEED_KEYS,
    WORK_MODE_KEYS,
)
from .tsl import extract_property_value


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType,
) -> None:
    coordinator = SkinHumidifierCoordinator(hass, dict(config))
    await coordinator.async_setup()
    await coordinator.async_config_entry_first_refresh()
    add_entities([SkinHumidifier(coordinator, str(config.get(HumidifierConf.NAME, "352 Life")))])


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the humidifier entity when the 352 device supports humidification."""
    coordinator: SkinHumidifierCoordinator = entry.runtime_data
    props = coordinator.data.properties if coordinator.data is not None else {}
    if not coordinator.schema.is_humidifier_device(coordinator.config, props):
        return
    async_add_entities([SkinHumidifier(coordinator, entry.title, entry.unique_id or entry.entry_id)])


class SkinHumidifier(CoordinatorEntity[SkinHumidifierCoordinator], HumidifierEntity):
    """A 352 humidifier backed by legacy API, IoT API, or MQTT."""

    _attr_has_entity_name = True
    _attr_supported_features = HumidifierEntityFeature.MODES

    def __init__(
        self,
        coordinator: SkinHumidifierCoordinator,
        name: str,
        unique_id: str | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._attr_name = name
        device_id = str(coordinator.config.get("iot_id") or coordinator.config.get("device_id") or name)
        self._attr_unique_id = unique_id or f"352:{device_id}"
        props = coordinator.data.properties if coordinator.data is not None else {}
        fw = extract_property_value(props, "HardwareFirmwareVersion", "firmwareVersion")
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=name,
            manufacturer="352",
            model=str(coordinator.config.get("product_name") or coordinator.config.get("product_key") or "352 Humidifier"),
            sw_version=str(fw) if fw else None,
        )

        min_h, max_h = coordinator.schema.humidity_bounds()
        self._attr_min_humidity = min_h
        self._attr_max_humidity = max_h

        self._value_to_mode, self._mode_to_value = coordinator.schema.mode_mappings(HUMIDIFIER_MODES)
        self._attr_available_modes = list(self._mode_to_value.keys())

        self._attr_is_on = False
        self._attr_mode = None
        self._attr_action = HumidifierAction.OFF
        self._attr_current_humidity = None
        self._attr_target_humidity = None
        self._attr_current_temperature = None
        self._attr_pm25 = None
        self._wind_speed: Any = None
        if coordinator.data is not None:
            self._sync_from_data(coordinator.data)

    def _props(self) -> dict[str, Any]:
        return self.coordinator.data.properties if self.coordinator.data is not None else {}

    def _power_key(self) -> str:
        return (
            self.coordinator.schema.resolve_key(POWER_SWITCH_KEYS, self._props(), rw_only=True, default="PowerSwitch")
            or "PowerSwitch"
        )

    def _target_humidity_key(self) -> str:
        spec = self.coordinator.schema.target_humidity_spec()
        if spec is not None:
            return spec.identifier
        return (
            self.coordinator.schema.resolve_key(
                TARGET_HUMIDITY_KEYS, self._props(), rw_only=True, default="SetHumidity"
            )
            or "SetHumidity"
        )

    def _work_mode_key(self) -> str:
        return (
            self.coordinator.schema.resolve_key(WORK_MODE_KEYS, self._props(), rw_only=True, default="WorkMode")
            or "WorkMode"
        )

    def _wind_speed_key(self) -> str | None:
        spec = self.coordinator.schema.wind_speed_spec()
        if spec is not None:
            return spec.identifier
        return self.coordinator.schema.resolve_key(WIND_SPEED_KEYS, self._props(), rw_only=False)

    def _sync_from_data(self, response: DeviceStatusResponse) -> None:
        props = response.properties
        self._attr_is_on = bool(extract_property_value(props, *POWER_SWITCH_KEYS))

        current_h = extract_property_value(props, *HUMIDITY_KEYS)
        self._attr_current_humidity = current_h if isinstance(current_h, (int, float)) else None

        target_candidates = (self._target_humidity_key(), *TARGET_HUMIDITY_KEYS)
        target = extract_property_value(props, *target_candidates)
        self._attr_target_humidity = int(round(target)) if isinstance(target, (int, float)) and target > 0 else None

        work_mode = extract_property_value(props, self._work_mode_key(), *WORK_MODE_KEYS)
        if isinstance(work_mode, (int, float)) and float(work_mode).is_integer():
            self._attr_mode = self._value_to_mode.get(int(work_mode))
        elif isinstance(work_mode, str) and work_mode in self._mode_to_value:
            self._attr_mode = work_mode
        else:
            self._attr_mode = None

        self._attr_current_temperature = extract_property_value(props, *TEMPERATURE_KEYS)
        self._attr_pm25 = extract_property_value(props, *PM25_KEYS)

        wind_key = self._wind_speed_key()
        wind_candidates = (wind_key, *WIND_SPEED_KEYS) if wind_key else WIND_SPEED_KEYS
        self._wind_speed = extract_property_value(props, *wind_candidates)

        self._attr_action = HumidifierAction.HUMIDIFYING if self._attr_is_on else HumidifierAction.OFF

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.coordinator.data is not None:
            self._sync_from_data(self.coordinator.data)
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_properties({self._power_key(): 1})

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_properties({self._power_key(): 0})

    async def async_set_humidity(self, humidity: int) -> None:
        key = self._target_humidity_key()
        spec = self.coordinator.schema.target_humidity_spec()
        if spec is not None:
            value: int | float = spec.coerce_numeric(humidity)
        else:
            value = max(self._attr_min_humidity, min(self._attr_max_humidity, int(round(humidity))))
        await self.coordinator.async_set_properties({key: value})

    async def async_set_mode(self, mode: str) -> None:
        if mode not in self._mode_to_value:
            raise ValueError(f"Unsupported mode: {mode}")
        await self.coordinator.async_set_properties({self._work_mode_key(): self._mode_to_value[mode]})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "current_temperature": self._attr_current_temperature,
            "transport": self.coordinator.transport.value,
            "target_humidity_key": self._target_humidity_key(),
        }
        if self._attr_pm25 is not None:
            attrs["pm25"] = self._attr_pm25
        if self._wind_speed is not None:
            attrs["wind_speed"] = self._wind_speed
        wind_key = self._wind_speed_key()
        if wind_key:
            attrs["wind_speed_key"] = wind_key
        return attrs
