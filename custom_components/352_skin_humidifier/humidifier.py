"""Home Assistant humidifier entity for 352 Life devices."""
from __future__ import annotations

from typing import Any

from homeassistant.components.humidifier import HumidifierEntity, HumidifierEntityFeature
from homeassistant.components.humidifier.const import HumidifierAction
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

try:
    from homeassistant.exceptions import HomeAssistantError
except ImportError:  # pragma: no cover - lightweight unit test fallback
    class HomeAssistantError(RuntimeError):
        pass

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
from .tsl import coerce_bool, coerce_number, extract_property_value


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType,
) -> None:
    coordinator = SkinHumidifierCoordinator(hass, dict(config))
    try:
        await coordinator.async_setup()
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await coordinator.async_shutdown()
        raise

    async def _async_stop(_event: Any) -> None:
        await coordinator.async_shutdown()

    if hasattr(hass, "bus") and hasattr(hass.bus, "async_listen_once"):
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop)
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

        if self._work_mode_key() is not None:
            self._value_to_mode, self._mode_to_value = coordinator.schema.mode_mappings(HUMIDIFIER_MODES)
            self._attr_available_modes = list(self._mode_to_value.keys())
            self._attr_supported_features = HumidifierEntityFeature.MODES
        else:
            self._value_to_mode, self._mode_to_value = {}, {}
            self._attr_available_modes = []
            self._attr_supported_features = HumidifierEntityFeature(0)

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

    def _power_key(self) -> str | None:
        return self.coordinator.schema.resolve_key(
            POWER_SWITCH_KEYS, self._props(), rw_only=True, default="PowerSwitch"
        )

    def _target_humidity_key(self) -> str | None:
        spec = self.coordinator.schema.target_humidity_spec()
        if spec is not None:
            return spec.identifier
        return self.coordinator.schema.resolve_key(
            TARGET_HUMIDITY_KEYS, self._props(), rw_only=True, default="SetHumidity"
        )

    def _work_mode_key(self) -> str | None:
        return self.coordinator.schema.resolve_key(
            WORK_MODE_KEYS, self._props(), rw_only=True, default="WorkMode"
        )

    def _wind_speed_key(self) -> str | None:
        spec = self.coordinator.schema.wind_speed_spec()
        if spec is not None:
            return spec.identifier
        return self.coordinator.schema.resolve_key(WIND_SPEED_KEYS, self._props(), rw_only=False)

    def _sync_from_data(self, response: DeviceStatusResponse) -> None:
        props = response.properties
        self._attr_is_on = bool(coerce_bool(extract_property_value(props, *POWER_SWITCH_KEYS)))

        current_h = coerce_number(extract_property_value(props, *HUMIDITY_KEYS))
        self._attr_current_humidity = current_h

        target_key = self._target_humidity_key()
        target_candidates = (target_key, *TARGET_HUMIDITY_KEYS) if target_key else TARGET_HUMIDITY_KEYS
        target = coerce_number(extract_property_value(props, *target_candidates))
        self._attr_target_humidity = int(round(target)) if target is not None and target > 0 else None

        mode_key = self._work_mode_key()
        mode_candidates = (mode_key, *WORK_MODE_KEYS) if mode_key else WORK_MODE_KEYS
        raw_mode = extract_property_value(props, *mode_candidates)
        num_mode = coerce_number(raw_mode)
        if num_mode is not None and float(num_mode).is_integer():
            self._attr_mode = self._value_to_mode.get(int(num_mode))
        elif isinstance(raw_mode, str) and raw_mode in self._mode_to_value:
            self._attr_mode = raw_mode
        else:
            self._attr_mode = None

        self._attr_current_temperature = coerce_number(extract_property_value(props, *TEMPERATURE_KEYS))
        self._attr_pm25 = coerce_number(extract_property_value(props, *PM25_KEYS))

        wind_key = self._wind_speed_key()
        wind_candidates = (wind_key, *WIND_SPEED_KEYS) if wind_key else WIND_SPEED_KEYS
        self._wind_speed = coerce_number(extract_property_value(props, *wind_candidates))

        if not self._attr_is_on:
            self._attr_action = HumidifierAction.OFF
        else:
            hum_switch = coerce_bool(extract_property_value(props, "HumidificationSwitch", "humidificationSwitch"))
            mode_low = (self._attr_mode or "").lower()
            is_non_humidifying_mode = any(
                tok in mode_low for tok in ("待机", "风干", "standby", "dry", "消杀", "disinfect")
            )
            at_target = (
                self._attr_current_humidity is not None
                and self._attr_target_humidity is not None
                and self._attr_current_humidity >= self._attr_target_humidity
            )
            if hum_switch is False or is_non_humidifying_mode or at_target:
                self._attr_action = getattr(HumidifierAction, "IDLE", HumidifierAction.OFF)
            else:
                self._attr_action = HumidifierAction.HUMIDIFYING

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.coordinator.data is not None:
            self._sync_from_data(self.coordinator.data)
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        key = self._power_key()
        if key is None:
            raise HomeAssistantError("Device TSL does not expose a writable power property")
        await self.coordinator.async_set_properties({key: 1})

    async def async_turn_off(self, **kwargs: Any) -> None:
        key = self._power_key()
        if key is None:
            raise HomeAssistantError("Device TSL does not expose a writable power property")
        await self.coordinator.async_set_properties({key: 0})

    async def async_set_humidity(self, humidity: int) -> None:
        key = self._target_humidity_key()
        if key is None:
            raise HomeAssistantError("Device TSL does not expose a writable target humidity property")
        spec = self.coordinator.schema.target_humidity_spec()
        if spec is not None:
            value: int | float = spec.coerce_numeric(humidity)
        else:
            value = max(self._attr_min_humidity, min(self._attr_max_humidity, int(round(humidity))))
        await self.coordinator.async_set_properties({key: value})

    async def async_set_mode(self, mode: str) -> None:
        key = self._work_mode_key()
        if key is None:
            raise HomeAssistantError("Device TSL does not expose a writable work mode property")
        if mode not in self._mode_to_value:
            raise ValueError(f"Unsupported mode: {mode}")
        await self.coordinator.async_set_properties({key: self._mode_to_value[mode]})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "current_temperature": self._attr_current_temperature,
            "transport": self.coordinator.transport.value,
        }
        target_key = self._target_humidity_key()
        if target_key:
            attrs["target_humidity_key"] = target_key
        if self._attr_pm25 is not None:
            attrs["pm25"] = self._attr_pm25
        if self._wind_speed is not None:
            attrs["wind_speed"] = self._wind_speed
        wind_key = self._wind_speed_key()
        if wind_key:
            attrs["wind_speed_key"] = wind_key
        return attrs
