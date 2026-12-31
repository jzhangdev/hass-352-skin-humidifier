"""Home Assistant humidifier entity for 352 Life devices."""
from __future__ import annotations

from homeassistant.components.humidifier import HumidifierEntity, HumidifierEntityFeature
from homeassistant.components.humidifier.const import HumidifierAction
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.config_entries import ConfigEntry

from .api import DeviceStatusResponse, SkinHumidifierCoordinator
from .const import HumidifierConf, HumidifierMode, MAX_HUMIDITY, MIN_HUMIDITY

DOMAIN = "352_skin_humidifier"


def _value(properties: dict, *names: str):
    for name in names:
        value = properties.get(name)
        if isinstance(value, dict) and "value" in value:
            return value["value"]
        if value is not None:
            return value
    return None


async def async_setup_platform(hass: HomeAssistant, config: ConfigType, add_entities: AddEntitiesCallback, discovery_info: DiscoveryInfoType) -> None:
    coordinator = SkinHumidifierCoordinator(hass, dict(config))
    await coordinator.async_setup()
    await coordinator.async_config_entry_first_refresh()
    add_entities([SkinHumidifier(coordinator, str(config.get(HumidifierConf.NAME, "352 Life")))])


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the entity for a config entry."""
    coordinator: SkinHumidifierCoordinator = entry.runtime_data
    async_add_entities([SkinHumidifier(coordinator, entry.title, entry.unique_id or entry.entry_id)])


class SkinHumidifier(CoordinatorEntity, HumidifierEntity):
    """A 352 humidifier backed by legacy API, IoT API, or MQTT."""

    _attr_has_entity_name = True
    _attr_supported_features = HumidifierEntityFeature.MODES
    _attr_available_modes = [mode.value for mode in HumidifierMode]
    _attr_min_humidity = MIN_HUMIDITY
    _attr_max_humidity = MAX_HUMIDITY

    def __init__(self, coordinator: SkinHumidifierCoordinator, name: str, unique_id: str | None = None) -> None:
        super().__init__(coordinator)
        self._attr_name = name
        device_id = str(coordinator.config.get("iot_id") or coordinator.config.get("device_id") or name)
        self._attr_unique_id = unique_id or f"352:{device_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=name,
            manufacturer="352",
            model=str(coordinator.config.get("product_name") or coordinator.config.get("product_key") or "352 Humidifier"),
        )
        self._attr_is_on = False
        self._attr_mode = None
        self._attr_action = HumidifierAction.OFF
        self._attr_current_humidity = None
        self._attr_target_humidity = None
        self._attr_current_temperature = None
        self._attr_pm25 = None
        if coordinator.data is not None:
            self._sync_from_data(coordinator.data)

    def _sync_from_data(self, response: DeviceStatusResponse) -> None:
        props = response.properties
        self._attr_is_on = bool(_value(props, "PowerSwitch", "powerSwitch", "PowerState", "powerstate"))
        self._attr_current_humidity = _value(props, "RelativeHumidity", "relativeHumidity", "humidity")
        target = _value(props, "SetHumidity", "targetHumidity", "TargetHumidity", "humidityTarget")
        self._attr_target_humidity = int(round(target)) if isinstance(target, (int, float)) and target > 0 else None
        work_mode = _value(props, "WorkMode", "workMode", "DeviceMode")
        if isinstance(work_mode, int) and 1 <= work_mode <= len(self.available_modes):
            self._attr_mode = self.available_modes[work_mode - 1]
        self._attr_current_temperature = _value(props, "CurrentTemperature", "currentTemperature", "temperature")
        self._attr_pm25 = _value(props, "PM25", "pm25", "pm2_5", "PM2_5")
        self._attr_action = HumidifierAction.HUMIDIFYING if self._attr_is_on else HumidifierAction.OFF

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.coordinator.data is not None:
            self._sync_from_data(self.coordinator.data)
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_set_properties({"PowerSwitch": 1})

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_set_properties({"PowerSwitch": 0})

    async def async_set_humidity(self, humidity: int) -> None:
        props = self.coordinator.data.properties if self.coordinator.data else {}
        key = "SetHumidity" if "SetHumidity" in props else "targetHumidity"
        await self.coordinator.async_set_properties({key: humidity})

    async def async_set_mode(self, mode: str) -> None:
        await self.coordinator.async_set_properties({"WorkMode": self.available_modes.index(mode) + 1})

    @property
    def extra_state_attributes(self):
        attrs = {
            "current_temperature": self._attr_current_temperature,
            "transport": self.coordinator.transport.value,
        }
        if self._attr_pm25 is not None:
            attrs["pm25"] = self._attr_pm25
        return attrs
