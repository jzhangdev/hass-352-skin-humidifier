"""Aliyun IoT Thing Specification Language (TSL) parser and capability resolver."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any

from .const import (
    DEFAULT_MAX_WIND_SPEED,
    DEFAULT_MIN_WIND_SPEED,
    HUMIDIFIER_INDICATOR_KEYS,
    HUMIDIFIER_PRODUCT_KEYS,
    MAX_HUMIDITY,
    MIN_HUMIDITY,
    NON_HUMIDIFIER_PRODUCT_KEYS,
    POWER_SWITCH_KEYS,
    TARGET_HUMIDITY_KEYS,
    WIND_SPEED_KEYS,
    WORK_MODE_KEYS,
)

# Property identifiers that should never be auto-exposed as generic TSL switches
# (matched case-insensitively).
_EXCLUDED_DYNAMIC_SWITCH_PREFIXES = (
    "_",
    "reset",
    "research",
    "filterreset",
    "ota",
    "wifi_",
)
_EXCLUDED_DYNAMIC_SWITCH_NAMES = {
    "ProductLinkage",
    "LinkageStatus",
    "SetResearchAll",
    "ResearchAllProperty",
    "ResearchAllFilter",
}
_EXCLUDED_DYNAMIC_SWITCH_SUBSTRINGS = (
    "error",
    "fault",
    "alarm",
    "alert",
    "warning",
    "depletion",
    "shortage",
    "fake",
)


_FALSE_STRINGS = frozenset({"0", "false", "off", "no", "n", ""})
_TRUE_STRINGS = frozenset({"1", "true", "on", "yes", "y"})


def coerce_bool(value: Any) -> bool | None:
    """Safely convert scalar/string property values to bool (e.g. '0' -> False)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        low = value.strip().lower()
        if low in _FALSE_STRINGS:
            return False
        if low in _TRUE_STRINGS:
            return True
        try:
            return float(low) != 0.0
        except ValueError:
            return None
    return None


def coerce_number(value: Any) -> int | float | None:
    """Safely convert scalar or numeric string values to int/float; reject bool/dict/invalid."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value:  # NaN
            return None
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            fval = float(text)
        except ValueError:
            return None
        if fval != fval:  # NaN
            return None
        return int(fval) if fval.is_integer() else fval
    return None


def extract_property_value(properties: dict[str, Any], *names: str) -> Any:
    """Extract the scalar value for the first matching property name."""
    for name in names:
        if name not in properties:
            continue
        raw = properties[name]
        if isinstance(raw, dict) and "value" in raw:
            if raw["value"] is not None:
                return raw["value"]
            continue
        if raw is not None:
            return raw
    return None


def _to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    fval = _to_float(value)
    if fval is None:
        return None
    if float(fval).is_integer():
        return int(fval)
    return None


@dataclass(frozen=True)
class PropertySpec:
    """Normalized metadata for a single Aliyun TSL property."""

    identifier: str
    name: str = ""
    access_mode: str = "rw"
    data_type: str = "int"
    min_value: float | None = None
    max_value: float | None = None
    step: float | None = None
    unit: str | None = None
    enum_map: dict[int, str] = field(default_factory=dict)

    @property
    def is_writable(self) -> bool:
        mode = self.access_mode.lower()
        return "w" in mode

    @property
    def is_boolean_switch(self) -> bool:
        if not self.is_writable:
            return False
        if self.data_type == "bool":
            return True
        if self.data_type == "enum" and set(self.enum_map.keys()) == {0, 1}:
            return True
        if (
            self.data_type == "int"
            and self.min_value == 0
            and self.max_value == 1
            and (self.step is None or self.step == 1)
        ):
            return True
        return False

    @property
    def discrete_levels(self) -> list[int]:
        """Return sorted valid integer levels for discrete controls (e.g. wind speed)."""
        if self.enum_map:
            return sorted(self.enum_map.keys())
        if self.min_value is not None and self.max_value is not None:
            step_val = self.step if self.step and self.step > 0 else 1.0
            if (
                float(self.min_value).is_integer()
                and float(self.max_value).is_integer()
                and float(step_val).is_integer()
            ):
                min_i = int(self.min_value)
                max_i = int(self.max_value)
                step_i = int(step_val)
                if max_i >= min_i and step_i > 0 and ((max_i - min_i) // step_i) <= 100:
                    return list(range(min_i, max_i + 1, step_i))
        return []

    def coerce_numeric(self, value: float | int) -> int | float:
        """Clamp and snap a numeric value to this property's TSL constraints."""
        val = float(value)
        if self.min_value is not None:
            val = max(self.min_value, val)
        if self.max_value is not None:
            val = min(self.max_value, val)

        levels = self.discrete_levels
        if levels:
            return min(levels, key=lambda lvl: abs(lvl - val))

        if self.step and self.step > 0:
            base = self.min_value if self.min_value is not None else 0.0
            steps = round((val - base) / self.step)
            val = base + steps * self.step
            if self.min_value is not None:
                val = max(self.min_value, val)
            if self.max_value is not None:
                val = min(self.max_value, val)

        if self.data_type in ("int", "enum", "bool"):
            return int(round(val))
        if float(val).is_integer():
            return int(round(val))
        return round(val, 2)


def _parse_property_item(item: dict[str, Any]) -> PropertySpec | None:
    identifier = str(item.get("identifier") or "").strip()
    if not identifier:
        return None
    name = str(item.get("name") or identifier).strip()
    access_mode = str(item.get("accessMode") or "rw").strip().lower()
    dt = item.get("dataType")
    if isinstance(dt, str):
        data_type = dt.lower()
        specs: Any = item.get("specs") or {}
    elif isinstance(dt, dict):
        data_type = str(dt.get("type") or "int").strip().lower()
        specs = dt.get("specs") or {}
    else:
        data_type = "int"
        specs = {}

    if isinstance(specs, str):
        try:
            specs = json.loads(specs)
        except json.JSONDecodeError:
            specs = {}

    min_value: float | None = None
    max_value: float | None = None
    step: float | None = None
    unit: str | None = None
    enum_map: dict[int, str] = {}

    if isinstance(specs, dict):
        if data_type in ("enum", "bool"):
            for raw_k, raw_v in specs.items():
                int_k = _to_int(raw_k)
                if int_k is not None:
                    enum_map[int_k] = str(raw_v).strip() or str(int_k)
            if enum_map:
                min_value = float(min(enum_map))
                max_value = float(max(enum_map))
                step = 1.0
        else:
            min_value = _to_float(specs.get("min"))
            max_value = _to_float(specs.get("max"))
            step = _to_float(specs.get("step"))
            raw_unit = specs.get("unit") or specs.get("unitName")
            if raw_unit:
                unit = str(raw_unit).strip()

    return PropertySpec(
        identifier=identifier,
        name=name,
        access_mode=access_mode,
        data_type=data_type,
        min_value=min_value,
        max_value=max_value,
        step=step,
        unit=unit,
        enum_map=enum_map,
    )


def _extract_tsl_properties(payload: Any) -> list[dict[str, Any]]:
    """Unwrap the various Aliyun /thing/tsl/get payload shapes."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return []
    if not isinstance(payload, dict):
        return []
    if isinstance(payload.get("properties"), list):
        return [item for item in payload["properties"] if isinstance(item, dict)]
    for key in ("data", "tsl", "profile", "result"):
        nested = payload.get(key)
        if nested is not None:
            found = _extract_tsl_properties(nested)
            if found:
                return found
    return []


@dataclass
class DeviceSchema:
    """Device property capabilities derived from Aliyun TSL (with graceful fallback)."""

    properties: dict[str, PropertySpec] = field(default_factory=dict)
    _by_lower: dict[str, PropertySpec] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        self._by_lower = {k.lower(): v for k, v in self.properties.items()}

    @classmethod
    def from_tsl_payload(cls, payload: Any) -> DeviceSchema:
        """Build a DeviceSchema from an Aliyun /thing/tsl/get response."""
        specs: dict[str, PropertySpec] = {}
        for raw_item in _extract_tsl_properties(payload):
            spec = _parse_property_item(raw_item)
            if spec is not None:
                specs[spec.identifier] = spec
        return cls(properties=specs)

    @property
    def has_tsl(self) -> bool:
        return bool(self.properties)

    def get_spec(self, identifier: str) -> PropertySpec | None:
        if identifier in self.properties:
            return self.properties[identifier]
        return self._by_lower.get(identifier.lower())

    def find_spec(
        self,
        candidates: tuple[str, ...],
        *,
        rw_only: bool = True,
    ) -> PropertySpec | None:
        """Find the highest-priority TSL PropertySpec matching candidates."""
        for candidate in candidates:
            spec = self.get_spec(candidate)
            if spec is None:
                continue
            if rw_only and not spec.is_writable:
                continue
            return spec
        return None

    def resolve_key(
        self,
        candidates: tuple[str, ...],
        runtime_props: dict[str, Any] | None = None,
        *,
        rw_only: bool = True,
        default: str | None = None,
    ) -> str | None:
        """Resolve the exact property identifier from TSL first, then runtime properties.

        When TSL is loaded and ``rw_only=True``, only properties explicitly marked
        writable in TSL are returned so read-only properties are never misclassified.
        """
        spec = self.find_spec(candidates, rw_only=rw_only)
        if spec is not None:
            return spec.identifier

        if self.has_tsl and rw_only:
            return None

        if runtime_props:
            for candidate in candidates:
                if candidate in runtime_props:
                    tsl_spec = self.get_spec(candidate)
                    if rw_only and tsl_spec is not None and not tsl_spec.is_writable:
                        continue
                    return candidate
            lower_map = {k.lower(): k for k in runtime_props}
            for candidate in candidates:
                matched = lower_map.get(candidate.lower())
                if matched:
                    tsl_spec = self.get_spec(matched)
                    if rw_only and tsl_spec is not None and not tsl_spec.is_writable:
                        continue
                    return matched

        return default

    def power_switch_spec(self) -> PropertySpec | None:
        return self.find_spec(POWER_SWITCH_KEYS, rw_only=True)

    def target_humidity_spec(self) -> PropertySpec | None:
        spec = self.find_spec(TARGET_HUMIDITY_KEYS, rw_only=True)
        if spec is not None:
            return spec
        # Fallback fuzzy lookup for custom H5-panel TSL names containing "humidity"
        for prop in self.properties.values():
            low = prop.identifier.lower()
            if (
                prop.is_writable
                and "humidity" in low
                and any(tok in low for tok in ("set", "target", "goal", "aim"))
            ):
                return prop
        return None

    def wind_speed_spec(self) -> PropertySpec | None:
        spec = self.find_spec(WIND_SPEED_KEYS, rw_only=True)
        if spec is not None:
            return spec
        # Fallback fuzzy lookup for writable wind/fan speed properties
        for prop in self.properties.values():
            low = prop.identifier.lower()
            if (
                prop.is_writable
                and prop.data_type in ("int", "enum", "float", "double")
                and not prop.is_boolean_switch
                and (
                    ("wind" in low and any(tok in low for tok in ("speed", "level", "gear")))
                    or ("fan" in low and any(tok in low for tok in ("speed", "level", "gear")))
                )
            ):
                return prop
        return None

    def work_mode_spec(self) -> PropertySpec | None:
        return self.find_spec(WORK_MODE_KEYS, rw_only=True)

    def humidity_bounds(self) -> tuple[int, int]:
        spec = self.target_humidity_spec()
        min_h = int(round(spec.min_value)) if spec and spec.min_value is not None else MIN_HUMIDITY
        max_h = int(round(spec.max_value)) if spec and spec.max_value is not None else MAX_HUMIDITY
        if min_h >= max_h:
            return MIN_HUMIDITY, MAX_HUMIDITY
        return min_h, max_h

    def wind_speed_bounds(self, current_value: Any = None) -> tuple[int, int, int, list[int]]:
        """Return (min_speed, max_speed, step, discrete_levels) for wind speed."""
        spec = self.wind_speed_spec()
        if spec is not None:
            levels = spec.discrete_levels
            if levels:
                step = int(round(spec.step)) if spec.step and spec.step >= 1 else 1
                return min(levels), max(levels), step, levels
            min_v = int(round(spec.min_value)) if spec.min_value is not None else DEFAULT_MIN_WIND_SPEED
            max_v = int(round(spec.max_value)) if spec.max_value is not None else DEFAULT_MAX_WIND_SPEED
            step_v = int(round(spec.step)) if spec.step and spec.step >= 1 else 1
            if max_v > min_v:
                return min_v, max_v, step_v, []

        min_v = DEFAULT_MIN_WIND_SPEED
        max_v = DEFAULT_MAX_WIND_SPEED
        if isinstance(current_value, (int, float)):
            cur = int(round(current_value))
            if cur > max_v:
                max_v = cur
            if 0 <= cur < min_v:
                min_v = cur
        return min_v, max_v, 1, list(range(min_v, max_v + 1))

    def mode_mappings(
        self,
        fallback_modes: list[str],
    ) -> tuple[dict[int, str], dict[str, int]]:
        """Return (value_to_mode, mode_to_value) for WorkMode."""
        spec = self.work_mode_spec()
        if spec is not None and spec.enum_map:
            value_to_mode: dict[int, str] = {}
            mode_to_value: dict[str, int] = {}
            for code in sorted(spec.enum_map):
                label = spec.enum_map[code] or f"mode_{code}"
                # Ensure mode labels are unique for reverse lookup
                if label in mode_to_value:
                    label = f"{label} ({code})"
                value_to_mode[code] = label
                mode_to_value[label] = code
            return value_to_mode, mode_to_value

        value_to_mode = {idx + 1: mode for idx, mode in enumerate(fallback_modes)}
        mode_to_value = {mode: idx + 1 for idx, mode in enumerate(fallback_modes)}
        return value_to_mode, mode_to_value

    def dynamic_switch_specs(self, known_identifiers: set[str]) -> list[PropertySpec]:
        """Return writable boolean TSL properties not covered by known switches or primary controls."""
        excluded_lower = {
            k.lower()
            for k in (
                *POWER_SWITCH_KEYS,
                *WORK_MODE_KEYS,
                *WIND_SPEED_KEYS,
                *TARGET_HUMIDITY_KEYS,
                *_EXCLUDED_DYNAMIC_SWITCH_NAMES,
                *known_identifiers,
            )
        }
        result: list[PropertySpec] = []
        for spec in self.properties.values():
            if not spec.is_boolean_switch:
                continue
            low = spec.identifier.lower()
            if low in excluded_lower:
                continue
            if any(low.startswith(prefix) for prefix in _EXCLUDED_DYNAMIC_SWITCH_PREFIXES):
                continue
            if any(token in low for token in _EXCLUDED_DYNAMIC_SWITCH_SUBSTRINGS):
                continue
            if low.endswith("err") or "err_" in low:
                continue
            result.append(spec)
        return result

    def is_humidifier_device(
        self,
        config: dict[str, Any],
        runtime_props: dict[str, Any] | None = None,
    ) -> bool:
        """Determine whether this 352 device has controllable humidification capabilities."""
        if self.target_humidity_spec() is not None:
            return True
        product_key = str(config.get("product_key") or "")
        if self.has_tsl:
            # When TSL is loaded, require a writable power or humidification control
            # rather than exposing a write entity purely from read-only telemetry.
            has_writable_hum_control = any(
                (spec := self.get_spec(k)) is not None and spec.is_writable
                for k in ("HumidificationSwitch", "humidificationSwitch", "AirDringMode", "AirDryingMode")
            )
            if has_writable_hum_control:
                return True
            if product_key in HUMIDIFIER_PRODUCT_KEYS and self.power_switch_spec() is not None:
                return True
            return False
        if runtime_props and any(k in runtime_props for k in HUMIDIFIER_INDICATOR_KEYS):
            return True
        if product_key in HUMIDIFIER_PRODUCT_KEYS:
            return True
        if product_key in NON_HUMIDIFIER_PRODUCT_KEYS:
            return False
        product_name = str(config.get("product_name") or config.get("name") or "").lower()
        if "加湿" in product_name or "humidifier" in product_name:
            return True
        if any(tok in product_name for tok in ("净化器", "净水器", "消毒机", "purifier", "cooler")):
            return False
        # Preserve backwards compatibility if an unknown legacy humidifier was
        # offline with no properties yet.
        if not runtime_props:
            return True
        return False

    def has_wind_speed_control(self, runtime_props: dict[str, Any] | None = None) -> bool:
        """Determine whether this 352 device supports writable wind speed control."""
        if self.wind_speed_spec() is not None:
            return True
        if runtime_props:
            key = self.resolve_key(WIND_SPEED_KEYS, runtime_props, rw_only=True)
            if key is not None:
                return True
        return False
