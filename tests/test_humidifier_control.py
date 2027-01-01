"""Unit tests for TSL parsing and 352 device controls (humidifier, fan, number, switch, sensor)."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import IntFlag, StrEnum
import importlib.util
import json
import os
import sys
import types
from typing import Any

os.environ.setdefault("HASS_352_ACCOUNT_APP_ID", "test-account-app-id")
os.environ.setdefault("HASS_352_IOT_APP_KEY", "env-app-key")
os.environ.setdefault("HASS_352_IOT_APP_SECRET", "env-app-secret")


def _install_ha_stubs() -> None:
    aiohttp = types.ModuleType("aiohttp")
    aiohttp.ClientSession = object
    sys.modules["aiohttp"] = aiohttp

    ha = types.ModuleType("homeassistant")
    core = types.ModuleType("homeassistant.core")
    core.HomeAssistant = object
    core.callback = lambda fn: fn

    const = types.ModuleType("homeassistant.const")

    class Platform(StrEnum):
        HUMIDIFIER = "humidifier"
        FAN = "fan"
        NUMBER = "number"
        SELECT = "select"
        SWITCH = "switch"
        SENSOR = "sensor"

    class EntityCategory(StrEnum):
        CONFIG = "config"
        DIAGNOSTIC = "diagnostic"

    class UnitOfTemperature(StrEnum):
        CELSIUS = "°C"

    class UnitOfDensity(StrEnum):
        MICROGRAMS_PER_CUBIC_METER = "µg/m³"

    class UnitOfRatio(StrEnum):
        PARTS_PER_MILLION = "ppm"

    const.Platform = Platform
    const.EntityCategory = EntityCategory
    const.EVENT_HOMEASSISTANT_STOP = "homeassistant_stop"
    const.PERCENTAGE = "%"
    const.UnitOfTemperature = UnitOfTemperature
    const.UnitOfDensity = UnitOfDensity
    const.UnitOfRatio = UnitOfRatio

    config_entries = types.ModuleType("homeassistant.config_entries")
    config_entries.ConfigEntry = object

    helpers = types.ModuleType("homeassistant.helpers")
    device_registry = types.ModuleType("homeassistant.helpers.device_registry")
    device_registry.DeviceInfo = lambda **kwargs: dict(kwargs)

    entity_platform = types.ModuleType("homeassistant.helpers.entity_platform")
    entity_platform.AddEntitiesCallback = Any

    typing_mod = types.ModuleType("homeassistant.helpers.typing")
    typing_mod.ConfigType = dict
    typing_mod.DiscoveryInfoType = dict

    update_coord = types.ModuleType("homeassistant.helpers.update_coordinator")

    class DataUpdateCoordinator:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.data = None

    class CoordinatorEntity:
        def __class_getitem__(cls, _item: Any):
            return cls

        def __init__(self, coordinator: Any) -> None:
            self.coordinator = coordinator

        def async_write_ha_state(self) -> None:
            pass

    update_coord.DataUpdateCoordinator = DataUpdateCoordinator
    update_coord.CoordinatorEntity = CoordinatorEntity

    components = types.ModuleType("homeassistant.components")

    # Humidifier stubs
    hum_mod = types.ModuleType("homeassistant.components.humidifier")
    hum_const = types.ModuleType("homeassistant.components.humidifier.const")

    class HumidifierEntityFeature(IntFlag):
        MODES = 1

    class HumidifierAction(StrEnum):
        HUMIDIFYING = "humidifying"
        IDLE = "idle"
        OFF = "off"

    class HumidifierEntity:
        @property
        def available_modes(self):
            return getattr(self, "_attr_available_modes", None)

    hum_mod.HumidifierEntity = HumidifierEntity
    hum_mod.HumidifierEntityFeature = HumidifierEntityFeature
    hum_const.HumidifierAction = HumidifierAction

    # Fan stubs
    fan_mod = types.ModuleType("homeassistant.components.fan")

    class FanEntityFeature(IntFlag):
        SET_SPEED = 1
        PRESET_MODE = 8
        TURN_OFF = 16
        TURN_ON = 32

    class FanEntity:
        pass

    fan_mod.FanEntity = FanEntity
    fan_mod.FanEntityFeature = FanEntityFeature

    # Number stubs
    num_mod = types.ModuleType("homeassistant.components.number")

    class NumberMode(StrEnum):
        AUTO = "auto"
        BOX = "box"
        SLIDER = "slider"

    class NumberEntity:
        pass

    num_mod.NumberEntity = NumberEntity
    num_mod.NumberMode = NumberMode

    # Select stubs
    sel_mod = types.ModuleType("homeassistant.components.select")

    class SelectEntity:
        pass

    sel_mod.SelectEntity = SelectEntity

    # Switch stubs
    sw_mod = types.ModuleType("homeassistant.components.switch")

    @dataclass(frozen=True, kw_only=True)
    class SwitchEntityDescription:
        key: str
        name: str | None = None
        translation_key: str | None = None
        icon: str | None = None
        entity_category: Any = None

    class SwitchEntity:
        pass

    sw_mod.SwitchEntity = SwitchEntity
    sw_mod.SwitchEntityDescription = SwitchEntityDescription

    # Sensor stubs
    sen_mod = types.ModuleType("homeassistant.components.sensor")

    class SensorDeviceClass(StrEnum):
        PM25 = "pm25"
        TEMPERATURE = "temperature"
        HUMIDITY = "humidity"
        CO2 = "carbon_dioxide"
        VOLATILE_ORGANIC_COMPOUNDS = "volatile_organic_compounds"

    class SensorStateClass(StrEnum):
        MEASUREMENT = "measurement"

    @dataclass(frozen=True, kw_only=True)
    class SensorEntityDescription:
        key: str
        name: str | None = None
        device_class: Any = None
        native_unit_of_measurement: Any = None
        state_class: Any = None
        icon: str | None = None

    class SensorEntity:
        pass

    sen_mod.SensorDeviceClass = SensorDeviceClass
    sen_mod.SensorStateClass = SensorStateClass
    sen_mod.SensorEntityDescription = SensorEntityDescription
    sen_mod.SensorEntity = SensorEntity

    sys.modules.update(
        {
            "homeassistant": ha,
            "homeassistant.core": core,
            "homeassistant.const": const,
            "homeassistant.config_entries": config_entries,
            "homeassistant.helpers": helpers,
            "homeassistant.helpers.device_registry": device_registry,
            "homeassistant.helpers.entity_platform": entity_platform,
            "homeassistant.helpers.typing": typing_mod,
            "homeassistant.helpers.update_coordinator": update_coord,
            "homeassistant.components": components,
            "homeassistant.components.humidifier": hum_mod,
            "homeassistant.components.humidifier.const": hum_const,
            "homeassistant.components.fan": fan_mod,
            "homeassistant.components.number": num_mod,
            "homeassistant.components.select": sel_mod,
            "homeassistant.components.switch": sw_mod,
            "homeassistant.components.sensor": sen_mod,
        }
    )


def _load_integration():
    _install_ha_stubs()
    base_dir = "custom_components/352_skin_humidifier"
    pkg_name = "custom_components.352_skin_humidifier"
    sys.modules["custom_components"] = types.ModuleType("custom_components")
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [base_dir]
    sys.modules[pkg_name] = pkg

    mods = {}
    for name in ("const", "tsl", "api", "humidifier", "fan", "number", "select", "switch", "sensor", "__init__"):
        fqn = f"{pkg_name}.{name}" if name != "__init__" else pkg_name
        spec = importlib.util.spec_from_file_location(fqn, f"{base_dir}/{name}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[fqn] = mod
        spec.loader.exec_module(mod)
        mods[name] = mod
    return mods


class FakeResponse:
    def __init__(self, status: int, payload: Any) -> None:
        self.status = status
        self.payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args: Any) -> None:
        pass

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise RuntimeError(f"HTTP {self.status}")

    async def json(self, content_type: Any = None) -> Any:
        return self.payload


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


class FakeCoordinator:
    def __init__(
        self,
        mods: dict[str, Any],
        config: dict[str, Any],
        props: dict[str, Any],
        tsl_payload: Any = None,
    ) -> None:
        self.config = config
        self.transport = mods["const"].Transport.IOT_API
        self.data = mods["api"].DeviceStatusResponse(data=props)
        self.schema = (
            mods["tsl"].DeviceSchema.from_tsl_payload(tsl_payload)
            if tsl_payload is not None
            else mods["tsl"].DeviceSchema()
        )
        self.sent: list[dict[str, Any]] = []

    async def async_set_properties(self, items: dict[str, Any]) -> None:
        self.sent.append(dict(items))
        for k, v in items.items():
            self.data.data[k] = {"value": v}


class FakeEntry:
    def __init__(self, title: str, unique_id: str, coordinator: Any) -> None:
        self.title = title
        self.unique_id = unique_id
        self.entry_id = unique_id
        self.runtime_data = coordinator


async def main() -> None:
    mods = _load_integration()
    api = mods["api"]
    tsl_mod = mods["tsl"]
    hum_mod = mods["humidifier"]
    fan_mod = mods["fan"]
    num_mod = mods["number"]
    sel_mod = mods["select"]
    sw_mod = mods["switch"]
    sen_mod = mods["sensor"]

    # 1. Verify IoTApiClient.get_tsl() sends /thing/tsl/get with apiVer 1.0.4
    h301_tsl = {
        "properties": [
            {"identifier": "PowerSwitch", "name": "电源", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "关", "1": "开"}}},
            {"identifier": "targetHumidity", "name": "目标湿度", "accessMode": "rw", "dataType": {"type": "int", "specs": {"min": "40", "max": "75", "step": "1", "unit": "%"}}},
            {"identifier": "WindSpeed", "name": "风速档位", "accessMode": "rw", "dataType": {"type": "int", "specs": {"min": "1", "max": "6", "step": "1"}}},
            {"identifier": "WindValue", "name": "当前风量", "accessMode": "r", "dataType": {"type": "int", "specs": {"min": "0", "max": "600", "step": "1"}}},
            {"identifier": "WorkMode", "name": "工作模式", "accessMode": "rw", "dataType": {"type": "enum", "specs": {"0": "自动", "1": "睡眠", "2": "手动"}}},
            {"identifier": "ScreenSwitch", "name": "屏幕灯光", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "关", "1": "开"}}},
            {"identifier": "ChildLockSwitch", "name": "童锁", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "关", "1": "开"}}},
            {"identifier": "AirDringMode", "name": "滤网风干", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "关", "1": "开"}}},
            {"identifier": "CustomH301Toggle", "name": "抗菌模式", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "关", "1": "开"}}},
            {"identifier": "FilterFakeError_1", "name": "非法滤芯1标识", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "正常", "1": "异常"}}},
            {"identifier": "FilterErr_1", "name": "滤芯故障", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "正常", "1": "故障"}}},
            {"identifier": "WaterShortage", "name": "缺水报警", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "正常", "1": "缺水"}}},
            {"identifier": "ResetFilter_1", "name": "复位滤芯", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "无", "1": "复位"}}},
            {"identifier": "resetLowerCase", "name": "小写复位", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "无", "1": "复位"}}},
            {"identifier": "otaUpdateFlag", "name": "OTA标志", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "无", "1": "更新"}}},
            {"identifier": "_sys_flag", "name": "内部标志", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "0", "1": "1"}}},
        ]
    }
    session = FakeSession([FakeResponse(200, {"code": 200, "data": h301_tsl})])
    client = api.IoTApiClient(
        session,
        {"iot_id": "h301-iot", "iot_token": "tok-1", "iot_app_key": "k", "iot_app_secret": "s"},
    )
    fetched_tsl = await client.get_tsl()
    assert fetched_tsl == h301_tsl
    tsl_url, tsl_kwargs = session.calls[0]
    assert "/thing/tsl/get?x-ca-request-id=" in tsl_url
    tsl_body = json.loads(tsl_kwargs["data"])
    assert tsl_body["request"]["apiVer"] == "1.0.4"
    assert tsl_body["params"]["iotId"] == "h301-iot"
    print("get_tsl apiVer 1.0.4 ok")

    # 2. Verify stringified TSL payload parsing
    schema_from_str = tsl_mod.DeviceSchema.from_tsl_payload({"tsl": json.dumps(h301_tsl)})
    assert schema_from_str.target_humidity_spec().identifier == "targetHumidity"
    assert schema_from_str.humidity_bounds() == (40, 75)
    assert schema_from_str.wind_speed_spec().identifier == "WindSpeed"
    assert schema_from_str.wind_speed_bounds() == (1, 6, 1, [1, 2, 3, 4, 5, 6])
    print("tsl parser ok")

    # 3. Verify H301 combo humidifier + fan + wind number + switches + sensors
    h301_props = {
        "PowerSwitch": {"value": 1},
        "RelativeHumidity": {"value": 48},
        "targetHumidity": {"value": 55},
        "CurrentTemperature": {"value": 23.5},
        "PM25": {"value": 14},
        "WindSpeed": {"value": 3},
        "WindValue": {"value": 220},
        "WorkMode": {"value": 0},
        "ScreenSwitch": {"value": 1},
        "ChildLockSwitch": {"value": 0},
        "AirDringMode": {"value": 1},
        "CustomH301Toggle": {"value": 0},
        "surplusWater": {"value": 80},
        "FilterLifeTimePercent_1": {"value": 92},
    }
    h301_coord = FakeCoordinator(
        mods,
        {"iot_id": "h301-iot", "product_key": "a1eLtLlIKYR", "product_name": "352 H301 加湿净化一体机"},
        h301_props,
        tsl_payload=h301_tsl,
    )
    h301_entry = FakeEntry("352 H301 加湿净化一体机", "352:h301-iot", h301_coord)

    # Humidifier entity
    hum_entities = []
    await hum_mod.async_setup_entry(None, h301_entry, hum_entities.extend)
    assert len(hum_entities) == 1
    hum = hum_entities[0]
    assert hum._attr_min_humidity == 40 and hum._attr_max_humidity == 75
    assert hum._attr_target_humidity == 55
    assert hum._attr_mode == "自动"
    assert hum._attr_available_modes == ["自动", "睡眠", "手动"]
    assert hum.extra_state_attributes["wind_speed"] == 3
    assert hum.extra_state_attributes["target_humidity_key"] == "targetHumidity"

    await hum.async_set_humidity(60)
    assert h301_coord.sent[-1] == {"targetHumidity": 60}
    await hum.async_set_humidity(99)  # clamped to TSL max 75
    assert h301_coord.sent[-1] == {"targetHumidity": 75}
    await hum.async_set_mode("手动")
    assert h301_coord.sent[-1] == {"WorkMode": 2}

    # Wind speed Number entity
    num_entities = []
    await num_mod.async_setup_entry(None, h301_entry, num_entities.extend)
    assert len(num_entities) == 1
    wind_num = num_entities[0]
    assert wind_num.native_min_value == 1.0
    assert wind_num.native_max_value == 6.0
    assert wind_num.native_step == 1.0
    assert wind_num.native_value == 3.0
    await wind_num.async_set_native_value(5.0)
    assert h301_coord.sent[-1] == {"WindSpeed": 5}
    await wind_num.async_set_native_value(10.0)  # clamped to 6
    assert h301_coord.sent[-1] == {"WindSpeed": 6}

    # Fan entity (pure power + speed slider without preset_modes to keep HomeKit clean)
    fan_entities = []
    await fan_mod.async_setup_entry(None, h301_entry, fan_entities.extend)
    assert len(fan_entities) == 1
    fan = fan_entities[0]
    assert fan.speed_count == 6
    assert fan.is_on is True
    assert fan.percentage == 100  # WindSpeed was set to 6 above
    assert not (fan._attr_supported_features & sys.modules["homeassistant.components.fan"].FanEntityFeature.PRESET_MODE)
    await fan.async_set_percentage(50)  # 50% of 6 levels -> level 3
    assert h301_coord.sent[-1] == {"WindSpeed": 3}
    await fan.async_set_percentage(0)  # 0% -> power off
    assert h301_coord.sent[-1] == {"PowerSwitch": 0}
    assert fan.is_on is False and fan.percentage == 0
    await fan.async_set_percentage(100)  # from off -> turn on + set wind speed
    assert h301_coord.sent[-1] == {"WindSpeed": 6, "PowerSwitch": 1}

    # WorkMode Select entity
    sel_entities = []
    await sel_mod.async_setup_entry(None, h301_entry, sel_entities.extend)
    assert len(sel_entities) == 1
    assert sel_entities[0]._attr_options == ["自动", "睡眠", "手动"]
    await sel_entities[0].async_select_option("睡眠")
    assert h301_coord.sent[-1] == {"WorkMode": 1}
    assert sel_entities[0].current_option == "睡眠"

    # Switch entities (known + dynamic TSL boolean, excluding PowerSwitch/ResetFilter/_sys_flag)
    sw_entities = []
    await sw_mod.async_setup_entry(None, h301_entry, sw_entities.extend)
    sw_keys = {e.entity_description.key: e for e in sw_entities}
    assert set(sw_keys.keys()) == {"screen_switch", "child_lock", "air_drying", "customh301toggle"}
    assert sw_keys["screen_switch"].is_on is True
    assert sw_keys["child_lock"].is_on is False
    await sw_keys["child_lock"].async_turn_on()
    assert h301_coord.sent[-1] == {"ChildLockSwitch": 1}
    await sw_keys["customh301toggle"].async_turn_on()
    assert h301_coord.sent[-1] == {"CustomH301Toggle": 1}

    # Sensor entities (retains wind_speed + adds WindValue)
    sen_entities = []
    await sen_mod.async_setup_entry(None, h301_entry, sen_entities.extend)
    sen_keys = {e.entity_description.key: e for e in sen_entities}
    assert "wind_speed" in sen_keys and "air_volume" in sen_keys and "pm25" in sen_keys
    assert sen_keys["air_volume"].native_value == 220
    print("h301 full control ok")

    # 4. Verify H70 fallback WITHOUT TSL
    h70_props = {
        "PowerSwitch": {"value": 1},
        "RelativeHumidity": {"value": 42},
        "SetHumidity": {"value": 50},
        "WindSpeed": {"value": 2},
        "WorkMode": {"value": 4},
        "ScreenSwitch": {"value": 0},
    }
    h70_coord = FakeCoordinator(
        mods,
        {"iot_id": "h70-iot", "product_key": "a13CscjWwrj", "product_name": "352 H70 加湿器"},
        h70_props,
        tsl_payload=None,
    )
    h70_entry = FakeEntry("352 H70 加湿器", "352:h70-iot", h70_coord)
    h70_hums = []
    await hum_mod.async_setup_entry(None, h70_entry, h70_hums.extend)
    assert len(h70_hums) == 1
    assert h70_hums[0]._attr_min_humidity == 30 and h70_hums[0]._attr_max_humidity == 85
    assert h70_hums[0]._attr_mode == "Humidity First"
    await h70_hums[0].async_set_humidity(58)
    assert h70_coord.sent[-1] == {"SetHumidity": 58}
    h70_nums = []
    await num_mod.async_setup_entry(None, h70_entry, h70_nums.extend)
    assert len(h70_nums) == 1 and h70_nums[0].native_max_value == 5.0
    await h70_nums[0].async_set_native_value(4)
    assert h70_coord.sent[-1] == {"WindSpeed": 4}
    print("h70 fallback without TSL ok")

    # 5. Verify pure Air Purifier (X66/X86): NO humidifier entity, YES fan/number/switch
    air_props = {
        "powerstate": {"value": 1},
        "windspeed": {"value": 3},
        "mode": {"value": 2},
        "PM25": {"value": 19},
        "childLockOnOff": {"value": 1},
        "IonsSwitch": {"value": 0},
        "PTC": {"value": 0},
    }
    air_coord = FakeCoordinator(
        mods,
        {"iot_id": "x66-iot", "product_key": "a1UZUJNPPSa", "product_name": "X66C 空气净化器"},
        air_props,
        tsl_payload=None,
    )
    air_entry = FakeEntry("X66C 空气净化器", "352:x66-iot", air_coord)
    air_hums, air_fans, air_nums, air_sels, air_sws = [], [], [], [], []
    await hum_mod.async_setup_entry(None, air_entry, air_hums.extend)
    await fan_mod.async_setup_entry(None, air_entry, air_fans.extend)
    await num_mod.async_setup_entry(None, air_entry, air_nums.extend)
    await sel_mod.async_setup_entry(None, air_entry, air_sels.extend)
    await sw_mod.async_setup_entry(None, air_entry, air_sws.extend)
    assert len(air_hums) == 0, "Pure air purifier should not create humidifier entity"
    assert len(air_fans) == 1 and len(air_nums) == 1 and len(air_sels) == 1
    assert air_sels[0]._attr_options == ["auto", "manual", "sleep"]
    assert air_sels[0].current_option == "manual"
    await air_sels[0].async_select_option("sleep")
    assert air_coord.sent[-1] == {"mode": 3}
    await air_fans[0].async_set_percentage(80)
    assert air_coord.sent[-1] == {"windspeed": 4}
    await air_fans[0].async_turn_off()
    assert air_coord.sent[-1] == {"powerstate": 0}
    air_sw_keys = {e.entity_description.key for e in air_sws}
    assert air_sw_keys == {"child_lock", "ions", "ptc"}
    print("pure air purifier ok")

    # 6. Verify Water Purifier: NO humidifier/fan/wind-number, YES switches + TDS sensors (filtering 65535)
    water_props = {
        "HeatSwitch": {"value": 1},
        "SleepMode": {"value": 0},
        "FinishedWaterTDS": {"value": "12"},
        "RawWaterTDS": {"value": "65535"},
    }
    water_coord = FakeCoordinator(
        mods,
        {"iot_id": "dr10-iot", "product_key": "a1Ktxpu7com", "product_name": "DR10 净水器"},
        water_props,
        tsl_payload=None,
    )
    water_entry = FakeEntry("DR10 净水器", "352:dr10-iot", water_coord)
    w_hums, w_fans, w_nums, w_sws, w_sens = [], [], [], [], []
    await hum_mod.async_setup_entry(None, water_entry, w_hums.extend)
    await fan_mod.async_setup_entry(None, water_entry, w_fans.extend)
    await num_mod.async_setup_entry(None, water_entry, w_nums.extend)
    await sw_mod.async_setup_entry(None, water_entry, w_sws.extend)
    await sen_mod.async_setup_entry(None, water_entry, w_sens.extend)
    assert len(w_hums) == 0 and len(w_fans) == 0 and len(w_nums) == 0
    assert {e.entity_description.key for e in w_sws} == {"heat_switch", "sleep_mode"}
    w_sen_map = {e.entity_description.key: e for e in w_sens}
    assert w_sen_map["finished_water_tds"].native_value == 12
    assert w_sen_map["raw_water_tds"].native_value is None
    print("water purifier ok")

    # 7. Verify stepless wind speed range (1..100) in TSL
    stepless_tsl = {
        "properties": [
            {"identifier": "PowerSwitch", "accessMode": "rw", "dataType": {"type": "bool", "specs": {"0": "0", "1": "1"}}},
            {"identifier": "WindSpeed", "accessMode": "rw", "dataType": {"type": "int", "specs": {"min": "1", "max": "100", "step": "1"}}},
        ]
    }
    stepless_coord = FakeCoordinator(
        mods,
        {"iot_id": "z120-iot", "product_key": "a10n269QEvP", "product_name": "Z120 空气净化器"},
        {"PowerSwitch": {"value": 1}, "WindSpeed": {"value": 50}},
        tsl_payload=stepless_tsl,
    )
    stepless_entry = FakeEntry("Z120 空气净化器", "352:z120-iot", stepless_coord)
    sl_fans = []
    await fan_mod.async_setup_entry(None, stepless_entry, sl_fans.extend)
    assert len(sl_fans) == 1
    assert sl_fans[0].speed_count == 100
    assert sl_fans[0].percentage == 50
    await sl_fans[0].async_set_percentage(75)
    assert stepless_coord.sent[-1] == {"WindSpeed": 75}
    print("stepless wind speed ok")

    # 8. Verify string boolean/numeric coercion, IDLE action, non-humidifier empty classification, and TSL rw strictness
    assert tsl_mod.coerce_bool("0") is False
    assert tsl_mod.coerce_bool("false") is False
    assert tsl_mod.coerce_bool("1") is True
    assert tsl_mod.coerce_number("55") == 55
    assert tsl_mod.coerce_number({"bad": 1}) is None
    assert tsl_mod.coerce_number(True) is None

    str_props = {
        "PowerSwitch": {"value": "0"},
        "RelativeHumidity": {"value": "60"},
        "targetHumidity": {"value": "55"},
        "WindSpeed": {"value": "2"},
        "PM25": {"value": "not-a-number"},
        "ScreenSwitch": {"value": "0"},
    }
    str_coord = FakeCoordinator(
        mods,
        {"iot_id": "h301-str", "product_key": "a1eLtLlIKYR", "product_name": "H301"},
        str_props,
        tsl_payload=h301_tsl,
    )
    str_entry = FakeEntry("H301", "352:h301-str", str_coord)
    str_hums, str_sws, str_sens = [], [], []
    await hum_mod.async_setup_entry(None, str_entry, str_hums.extend)
    await sw_mod.async_setup_entry(None, str_entry, str_sws.extend)
    await sen_mod.async_setup_entry(None, str_entry, str_sens.extend)
    assert str_hums[0]._attr_is_on is False, "String '0' must be coerced to False"
    assert str_hums[0]._attr_current_humidity == 60
    assert str_hums[0]._attr_target_humidity == 55
    # Turn on with current_humidity (60) >= target_humidity (55) -> IDLE
    str_props["PowerSwitch"] = {"value": "1"}
    str_hums[0]._sync_from_data(str_coord.data)
    assert str_hums[0]._attr_is_on is True
    assert str_hums[0]._attr_action == sys.modules["homeassistant.components.humidifier.const"].HumidifierAction.IDLE
    str_sw_map = {e.entity_description.key: e for e in str_sws}
    assert str_sw_map["screen_switch"].is_on is False
    str_sen_map = {e.entity_description.key: e for e in str_sens}
    assert str_sen_map["pm25"].native_value is None

    # Non-humidifier productKey with empty props and no TSL must not create humidifier
    empty_schema = tsl_mod.DeviceSchema()
    assert empty_schema.is_humidifier_device({"product_key": "a1BA5uGK6sf", "product_name": "X86"}, {}) is False
    assert empty_schema.is_humidifier_device({"product_key": "a1eLtLlIKYR", "product_name": "H301"}, {}) is True

    # When TSL is loaded, rw_only=True must return None even when a default is provided
    assert h301_coord.schema.resolve_key(("NonExistentTslKey",), {"NonExistentTslKey": 1}, rw_only=True, default="Fallback") is None

    # Read-only TSL with SetHumidity="r" and surplusWater="r" must NOT classify as writable humidifier
    ro_tsl = {
        "properties": [
            {"identifier": "SetHumidity", "accessMode": "r", "dataType": {"type": "int", "specs": {"min": "30", "max": "80"}}},
            {"identifier": "surplusWater", "accessMode": "r", "dataType": {"type": "int", "specs": {"min": "0", "max": "100"}}},
            {"identifier": "WindSpeed", "accessMode": "r", "dataType": {"type": "int", "specs": {"min": "1", "max": "5"}}},
        ]
    }
    ro_schema = tsl_mod.DeviceSchema.from_tsl_payload(ro_tsl)
    assert ro_schema.is_humidifier_device({"product_key": "unknown"}, {"SetHumidity": 50, "surplusWater": 80}) is False
    assert ro_schema.has_wind_speed_control({"WindSpeed": 2}) is False
    assert ro_schema.resolve_key(("SetHumidity",), {"SetHumidity": 50}, rw_only=True, default="SetHumidity") is None
    # Directly instantiating SkinHumidifier on a read-only TSL must refuse writes instead of writing default keys
    ro_coord = FakeCoordinator(mods, {"iot_id": "ro-iot", "product_key": "a1eLtLlIKYR"}, {"SetHumidity": 50}, tsl_payload=ro_tsl)
    ro_hum = hum_mod.SkinHumidifier(ro_coord, "RO Humidifier")
    try:
        await ro_hum.async_set_humidity(55)
        raise AssertionError("expected error when TSL has no writable target humidity")
    except hum_mod.HomeAssistantError:
        pass
    assert not ro_coord.sent

    # MQTT validation rejects missing product_key/device_name with ValueError
    try:
        api.MqttClient({})
        raise AssertionError("expected ValueError")
    except ValueError:
        pass
    print("string coercion, idle action, and strict TSL checks ok")

    # 9. Verify PLATFORMS includes all 6 platforms
    assert len(mods["__init__"].PLATFORMS) == 6
    print("all control tests ok")


if __name__ == "__main__":
    asyncio.run(main())
