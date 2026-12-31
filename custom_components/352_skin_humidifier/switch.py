"""Home Assistant switch entities for 352 Life devices (screen light, child lock, air dry, etc.)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import SkinHumidifierCoordinator
from .const import DOMAIN
from .tsl import extract_property_value


@dataclass(frozen=True, kw_only=True)
class ThreeFiveTwoSwitchDescription(SwitchEntityDescription):
    """Describe a 352 Life switch backed by one or more TSL property keys."""

    property_keys: tuple[str, ...]


SWITCH_DESCRIPTIONS: tuple[ThreeFiveTwoSwitchDescription, ...] = (
    ThreeFiveTwoSwitchDescription(
        key="screen_switch",
        translation_key="screen_switch",
        property_keys=("ScreenSwitch", "screenSwitch", "LightSwitch", "DisplaySwitch"),
        icon="mdi:lightbulb-outline",
    ),
    ThreeFiveTwoSwitchDescription(
        key="child_lock",
        translation_key="child_lock",
        property_keys=("ChildLockSwitch", "childLockOnOff", "ChildLock", "childLock"),
        icon="mdi:lock",
        entity_category=EntityCategory.CONFIG,
    ),
    ThreeFiveTwoSwitchDescription(
        key="air_drying",
        translation_key="air_drying",
        property_keys=("AirDringMode", "AirDryingMode", "AirDrySwitch", "airDryingMode"),
        icon="mdi:hair-dryer",
    ),
    ThreeFiveTwoSwitchDescription(
        key="standby_sensor",
        translation_key="standby_sensor",
        property_keys=("StandbySensorSwitch", "standbySensorSwitch"),
        icon="mdi:radar",
        entity_category=EntityCategory.CONFIG,
    ),
    ThreeFiveTwoSwitchDescription(
        key="smart_mode",
        translation_key="smart_mode",
        property_keys=("SmartModeSwitch", "smartModeSwitch"),
        icon="mdi:auto-fix",
    ),
    ThreeFiveTwoSwitchDescription(
        key="ions",
        translation_key="ions",
        property_keys=("IonsSwitch", "IonSwitch", "AnionSwitch"),
        icon="mdi:creation",
    ),
    ThreeFiveTwoSwitchDescription(
        key="ptc",
        translation_key="ptc",
        property_keys=("PTC", "PtcSwitch", "AuxHeatSwitch"),
        icon="mdi:radiator",
    ),
    ThreeFiveTwoSwitchDescription(
        key="heat_switch",
        translation_key="heat_switch",
        property_keys=("HeatSwitch", "heatSwitch"),
        icon="mdi:water-boiler",
    ),
    ThreeFiveTwoSwitchDescription(
        key="sterilize",
        translation_key="sterilize",
        property_keys=("SterilizeSwitch", "UVSwitch", "UvSwitch", "UvLightSwitch"),
        icon="mdi:sun-wireless",
    ),
    ThreeFiveTwoSwitchDescription(
        key="voice_switch",
        translation_key="voice_switch",
        property_keys=("VoiceSwitch", "MuteSwitch", "BuzzerSwitch", "SoundSwitch"),
        icon="mdi:volume-high",
        entity_category=EntityCategory.CONFIG,
    ),
    ThreeFiveTwoSwitchDescription(
        key="sleep_mode",
        translation_key="sleep_mode",
        property_keys=("SleepMode",),
        icon="mdi:power-sleep",
    ),
    ThreeFiveTwoSwitchDescription(
        key="enhanced_mode",
        translation_key="enhanced_mode",
        property_keys=("EnhancedMode",),
        icon="mdi:flash",
    ),
    ThreeFiveTwoSwitchDescription(
        key="extremely_clean",
        translation_key="extremely_clean",
        property_keys=("ExtremelyClean",),
        icon="mdi:shimmer",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create switch entities dynamically for known and TSL-discovered boolean controls."""
    coordinator: SkinHumidifierCoordinator = entry.runtime_data
    props = coordinator.data.properties if coordinator.data is not None else {}
    entities: list[ThreeFiveTwoSwitch] = []
    matched_identifiers: set[str] = set()

    for description in SWITCH_DESCRIPTIONS:
        prop_key = coordinator.schema.resolve_key(description.property_keys, props, rw_only=True)
        if prop_key is not None:
            matched_identifiers.add(prop_key)
            entities.append(ThreeFiveTwoSwitch(coordinator, entry, description, prop_key))

    # Auto-expose any additional writable boolean switches defined in TSL
    # so newer or H5-panel 352 models work automatically without hardcoding.
    for spec in coordinator.schema.dynamic_switch_specs(matched_identifiers):
        desc = ThreeFiveTwoSwitchDescription(
            key=spec.identifier.lower(),
            name=spec.name or spec.identifier,
            property_keys=(spec.identifier,),
            icon="mdi:toggle-switch-outline",
        )
        entities.append(ThreeFiveTwoSwitch(coordinator, entry, desc, spec.identifier))

    if entities:
        async_add_entities(entities)


class ThreeFiveTwoSwitch(CoordinatorEntity[SkinHumidifierCoordinator], SwitchEntity):
    """A switch entity backed by a 352 boolean TSL property."""

    entity_description: ThreeFiveTwoSwitchDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SkinHumidifierCoordinator,
        entry: ConfigEntry,
        description: ThreeFiveTwoSwitchDescription,
        property_key: str,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._property_key = property_key
        device_id = str(coordinator.config.get("iot_id") or coordinator.config.get("device_id") or entry.entry_id)
        base_uid = entry.unique_id or f"352:{device_id}"
        self._attr_unique_id = f"{base_uid}:switch:{description.key}"
        props = coordinator.data.properties if coordinator.data is not None else {}
        fw = extract_property_value(props, "HardwareFirmwareVersion", "firmwareVersion")
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=entry.title,
            manufacturer="352",
            model=str(coordinator.config.get("product_name") or coordinator.config.get("product_key") or "352 Device"),
            sw_version=str(fw) if fw else None,
        )

    @property
    def is_on(self) -> bool | None:
        if self.coordinator.data is None:
            return None
        val = extract_property_value(
            self.coordinator.data.properties,
            self._property_key,
            *self.entity_description.property_keys,
        )
        if val is None:
            return None
        return bool(val)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_properties({self._property_key: 1})

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_properties({self._property_key: 0})
