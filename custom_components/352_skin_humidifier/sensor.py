"""Sensor entities for 352 Life devices (PM2.5, temperature, humidity, filters, etc.)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfTemperature

try:
    from homeassistant.const import UnitOfDensity, UnitOfRatio

    _UG_M3 = UnitOfDensity.MICROGRAMS_PER_CUBIC_METER
    _PPM = UnitOfRatio.PARTS_PER_MILLION
except ImportError:  # pragma: no cover - fallback for older Home Assistant versions
    from homeassistant.const import (
        CONCENTRATION_MICROGRAMS_PER_CUBIC_METER as _UG_M3,
        CONCENTRATION_PARTS_PER_MILLION as _PPM,
    )
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import SkinHumidifierCoordinator
from .const import DOMAIN, HUMIDITY_KEYS, PM25_KEYS, TEMPERATURE_KEYS, WIND_SPEED_KEYS
from .tsl import coerce_number, extract_property_value


@dataclass(frozen=True, kw_only=True)
class ThreeFiveTwoSensorDescription(SensorEntityDescription):
    """Describe a 352 Life sensor backed by one or more TSL property keys."""

    property_keys: tuple[str, ...]


SENSOR_DESCRIPTIONS: tuple[ThreeFiveTwoSensorDescription, ...] = (
    ThreeFiveTwoSensorDescription(
        key="pm25",
        name="PM2.5",
        property_keys=PM25_KEYS,
        device_class=SensorDeviceClass.PM25,
        native_unit_of_measurement=_UG_M3,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    ThreeFiveTwoSensorDescription(
        key="temperature",
        name="Temperature",
        property_keys=TEMPERATURE_KEYS,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    ThreeFiveTwoSensorDescription(
        key="humidity",
        name="Humidity",
        property_keys=HUMIDITY_KEYS,
        device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    ThreeFiveTwoSensorDescription(
        key="co2",
        name="CO2",
        property_keys=("CO2", "co2"),
        device_class=SensorDeviceClass.CO2,
        native_unit_of_measurement=_PPM,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    ThreeFiveTwoSensorDescription(
        key="tvoc",
        name="TVOC",
        property_keys=("TVOC", "tvoc"),
        device_class=SensorDeviceClass.VOLATILE_ORGANIC_COMPOUNDS,
        native_unit_of_measurement=_UG_M3,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    ThreeFiveTwoSensorDescription(
        key="hcho",
        name="Formaldehyde",
        property_keys=("HCHO", "hcho"),
        native_unit_of_measurement=_UG_M3,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:molecule",
    ),
    ThreeFiveTwoSensorDescription(
        key="air_quality",
        name="Air Quality",
        property_keys=("AirQuality", "airQualityGrade"),
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:air-purifier",
    ),
    ThreeFiveTwoSensorDescription(
        key="wind_speed",
        name="Wind Speed",
        property_keys=WIND_SPEED_KEYS,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:fan",
    ),
    ThreeFiveTwoSensorDescription(
        key="air_volume",
        name="Air Volume",
        property_keys=("WindValue",),
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:weather-windy",
    ),
    ThreeFiveTwoSensorDescription(
        key="surplus_water",
        name="Remaining Water",
        property_keys=("surplusWater",),
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:water-percent",
    ),
    ThreeFiveTwoSensorDescription(
        key="finished_water_tds",
        name="Pure Water TDS",
        property_keys=("FinishedWaterTDS",),
        native_unit_of_measurement=_PPM,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:water-check",
    ),
    ThreeFiveTwoSensorDescription(
        key="raw_water_tds",
        name="Raw Water TDS",
        property_keys=("RawWaterTDS",),
        native_unit_of_measurement=_PPM,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:water-outline",
    ),
    ThreeFiveTwoSensorDescription(
        key="filter_1_life",
        name="Filter 1 Life",
        property_keys=("FilterLifeTimePercent_1",),
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:air-filter",
    ),
    ThreeFiveTwoSensorDescription(
        key="filter_2_life",
        name="Filter 2 Life",
        property_keys=("FilterLifeTimePercent_2",),
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:air-filter",
    ),
    ThreeFiveTwoSensorDescription(
        key="filter_3_life",
        name="Filter 3 Life",
        property_keys=("FilterLifeTimePercent_3",),
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:air-filter",
    ),
)


def _extract_value(properties: dict[str, Any], keys: tuple[str, ...]) -> Any:
    return extract_property_value(properties, *keys)


def _has_any_key(properties: dict[str, Any], keys: tuple[str, ...]) -> bool:
    return any(key in properties for key in keys)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create sensors dynamically for properties reported by this 352 device."""
    coordinator: SkinHumidifierCoordinator = entry.runtime_data
    props = coordinator.data.properties if coordinator.data is not None else {}
    entities = [
        ThreeFiveTwoSensor(coordinator, entry, description)
        for description in SENSOR_DESCRIPTIONS
        if _has_any_key(props, description.property_keys)
    ]
    if entities:
        async_add_entities(entities)


class ThreeFiveTwoSensor(CoordinatorEntity[SkinHumidifierCoordinator], SensorEntity):
    """A sensor entity representing one 352 device property."""

    entity_description: ThreeFiveTwoSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SkinHumidifierCoordinator,
        entry: ConfigEntry,
        description: ThreeFiveTwoSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        device_id = str(coordinator.config.get("iot_id") or coordinator.config.get("device_id") or entry.entry_id)
        base_uid = entry.unique_id or f"352:{device_id}"
        self._attr_unique_id = f"{base_uid}:{description.key}"
        props = coordinator.data.properties if coordinator.data is not None else {}
        fw = _extract_value(props, ("HardwareFirmwareVersion", "firmwareVersion"))
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=entry.title,
            manufacturer="352",
            model=str(coordinator.config.get("product_name") or coordinator.config.get("product_key") or "352 Device"),
            sw_version=str(fw) if fw else None,
        )

    @property
    def native_value(self) -> Any:
        if self.coordinator.data is None:
            return None
        val = _extract_value(self.coordinator.data.properties, self.entity_description.property_keys)
        if val is None:
            return None
        if self.entity_description.key in ("finished_water_tds", "raw_water_tds"):
            if str(val).strip() in ("", "65535"):
                return None
            num = coerce_number(val)
            return int(num) if num is not None else None
        if self.entity_description.state_class == SensorStateClass.MEASUREMENT:
            return coerce_number(val)
        return val
