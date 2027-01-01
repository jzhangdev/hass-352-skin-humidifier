"""Constants for the 352 Life integration."""
from enum import StrEnum
import os

DOMAIN = "352_skin_humidifier"


class HumidifierConf(StrEnum):
    """Configuration keys."""

    NAME = "name"
    TRANSPORT = "transport"
    DEVICE_ID = "device_id"
    TOKEN = "token"
    USERNAME = "username"
    PASSWORD = "password"
    AREA = "area"
    ACCOUNT_BASE_URL = "account_base_url"
    APP_VERSION = "app_version"
    APP_TYPE = "app_type"
    LEGACY_BASE_URL = "legacy_base_url"
    LEGACY_PRIVATE_KEY = "legacy_private_key"
    PRODUCT_KEY = "product_key"
    DEVICE_NAME = "device_name"
    IOT_ID = "iot_id"
    IOT_BASE_URL = "iot_base_url"
    IOT_TOKEN = "iot_token"
    IOT_APP_KEY = "iot_app_key"
    IOT_APP_SECRET = "iot_app_secret"
    IOT_AUTH_URL = "iot_auth_url"
    OA_BASE_URL = "oa_base_url"
    IOT_AUTH_CODE = "iot_auth_code"
    IOT_REFRESH_TOKEN = "iot_refresh_token"
    IOT_IDENTITY_ID = "iot_identity_id"
    IOT_TOKEN_EXPIRES_AT = "iot_token_expires_at"
    IOT_API_VERSION = "iot_api_version"
    MQTT_HOST = "mqtt_host"
    MQTT_PORT = "mqtt_port"
    MQTT_TLS = "mqtt_tls"
    DEVICE_SECRET = "device_secret"
    DEVICE_TOKEN = "device_token"
    CLIENT_ID = "client_id"
    POLL_INTERVAL = "poll_interval"
    ACCESS_TOKEN = "access_token"


class Transport(StrEnum):
    """Supported 352 transport implementations."""

    LEGACY_API = "legacy_api"
    IOT_API = "iot_api"
    MQTT = "mqtt"


class HumidifierMode(StrEnum):
    """Default 352 humidifier modes (fallback when TSL enum is unavailable)."""

    AUTO = "auto"
    COMFORT = "comfort"
    SLEEP = "sleep"
    HUMIDITY_FIRST = "Humidity First"
    WIND_SPEED_FIRST = "Wind Speed First"


class AirPurifierMode(StrEnum):
    """Default 352 air purifier modes (fallback when TSL enum is unavailable)."""

    AUTO = "auto"
    MANUAL = "manual"
    SLEEP = "sleep"


HUMIDIFIER_MODES = [mode.value for mode in HumidifierMode]
AIR_PURIFIER_MODES = [mode.value for mode in AirPurifierMode]

MIN_HUMIDITY = 30
MAX_HUMIDITY = 85
DEFAULT_MIN_WIND_SPEED = 1
DEFAULT_MAX_WIND_SPEED = 5
DEFAULT_POLL_INTERVAL = 30

# Canonical TSL / runtime property key candidate tuples (ordered by priority).
POWER_SWITCH_KEYS: tuple[str, ...] = (
    "PowerSwitch",
    "powerSwitch",
    "PowerState",
    "powerstate",
    "powerState",
)
HUMIDITY_KEYS: tuple[str, ...] = (
    "RelativeHumidity",
    "relativeHumidity",
    "humidity",
    "Humidity",
)
TARGET_HUMIDITY_KEYS: tuple[str, ...] = (
    "SetHumidity",
    "TargetHumidity",
    "targetHumidity",
    "humidityTarget",
    "HumiditySet",
    "setHumidity",
)
WIND_SPEED_KEYS: tuple[str, ...] = (
    "WindSpeed",
    "windspeed",
    "windSpeed",
    "WindLevel",
    "windLevel",
    "FanSpeed",
    "fanSpeed",
    "WindGear",
    "windGear",
    "Gear",
)
WORK_MODE_KEYS: tuple[str, ...] = (
    "WorkMode",
    "workMode",
    "DeviceMode",
    "deviceMode",
    "mode",
    "Mode",
    "MX352_WorkMode",
)
TEMPERATURE_KEYS: tuple[str, ...] = (
    "CurrentTemperature",
    "currentTemperature",
    "temperature",
    "Temperature",
)
PM25_KEYS: tuple[str, ...] = ("PM25", "pm25", "pm2_5", "PM2_5")

# Properties that strongly indicate humidification capability.
HUMIDIFIER_INDICATOR_KEYS: tuple[str, ...] = (
    *TARGET_HUMIDITY_KEYS,
    "surplusWater",
    "WaterShortage",
    "AirDringMode",
    "AirDryingMode",
    "HumidificationFunction",
)

# Known Aliyun productKeys for 352 humidifiers & humidifier-purifier combos
# extracted from com.mxchip.project352.constants.DeviceConstant.Device.
HUMIDIFIER_PRODUCT_KEYS: frozenset[str] = frozenset(
    {
        "a13CscjWwrj",  # Humidifier_Skin / H70
        "a1eLtLlIKYR",  # Humidifier_H301
        "a16zslBlezp",  # Humidifier_HA400
        "a1uIfk3g1ur",  # Humidifier_H500
        "a17OodM0CuL",  # Humidifier_H520
        "a1Jref2ui7k",  # H300
        "a15fOklB1DA",  # Humidifier_H150
        "a1tw2yfhNMG",  # Humidifier_H80
        "a1CVFKMMJY4",  # Humidifier_H100
    }
)

# Known Aliyun productKeys for non-humidifier 352 devices (air/water purifiers)
# so empty initial responses never misclassify them as humidifiers.
NON_HUMIDIFIER_PRODUCT_KEYS: frozenset[str] = frozenset(
    {
        "a1TNKV3wr7I",  # Air_X83_PLUS
        "a1VJw1Oud8X",  # G30_G45
        "a1WBMd7RruJ",  # Air_Y109
        "a1ZNpm4kF9H",  # Air_X88
        "a1UZUJNPPSa",  # Air_X63 / Air_X66
        "a12HMonUBUh",  # Air_X86_Pro
        "a1BA5uGK6sf",  # Air_X86
        "a16BtLvPGrE",  # Air_Y100
        "a1Kyjc2ZdBQ",  # Air_X63_Pet
        "a1L1JTVgreO",  # Air_X89C
        "a1eg4FzfkZU",  # Q80
        "a10n269QEvP",  # Air_Z120
        "a1o2ZnhLc0x",  # Air_Z90
        "a1Ak3NK5icw",  # Air_Z70
        "a1agpspjsbU",  # Air_Z91
        "a1gYFnlu4UC",  # Air_Z122
        "a1FnudGno3k",  # Dr03
        "a1Ktxpu7com",  # Dr10
        "a1A09hhvpmQ",  # Purifier_S100
        "a1HHQyBBOqh",  # Purifier_K10
        "a1lAZKRrLWS",  # Purifier_S130
        "a1oV1fokg3y",  # Purifier_S106
        "a11S8Iz0VGN",  # Purifier_B425HC
        "a1ixutwiNn7",  # Purifier_B420
        "a1hA1xLgHeZ",  # PIPE_LINE / QB01
    }
)

DEFAULT_HTTP_TIMEOUT_SECONDS = 15

ENV_ACCOUNT_APP_ID = "HASS_352_ACCOUNT_APP_ID"
ENV_IOT_APP_KEY = "HASS_352_IOT_APP_KEY"
ENV_IOT_APP_SECRET = "HASS_352_IOT_APP_SECRET"

DEFAULT_ACCOUNT_BASE_URL = "https://app.352air.com"
DEFAULT_OA_BASE_URL = "https://sdk.openaccount.aliyun.com"
DEFAULT_IOT_BASE_URL = "https://api.link.aliyun.com"


def get_default_account_app_id() -> str:
    """Return the 352 account API appId from the environment."""
    return os.environ.get(ENV_ACCOUNT_APP_ID, "").strip()


def get_default_iot_app_key() -> str:
    """Return the Aliyun IoT appKey from the environment."""
    return os.environ.get(ENV_IOT_APP_KEY, "").strip()


def get_default_iot_app_secret() -> str:
    """Return the Aliyun IoT appSecret from the environment."""
    return os.environ.get(ENV_IOT_APP_SECRET, "").strip()
