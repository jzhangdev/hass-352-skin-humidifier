"""Config flow for the 352 Life integration."""
from __future__ import annotations

import logging
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    IoTApiClient,
    IoTApiError,
    IoTAuthenticationError,
    LegacyApiClient,
    extract_iot_application_credentials,
    login_352_account,
)
from .const import DOMAIN, Transport, get_default_iot_app_key, get_default_iot_app_secret

_LOGGER = logging.getLogger(__name__)


def _credentials_schema(
    default_username: str = "",
    default_area: str = "86",
) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_USERNAME, default=default_username): str,
            vol.Required(CONF_PASSWORD): str,
            vol.Optional("area", default=default_area): str,
        }
    )


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up a 352 account and discover its devices."""

    VERSION = 1

    def __init__(self) -> None:
        self._account: dict[str, Any] = {}
        self._devices: list[dict[str, Any]] = []
        self._reauth_entry: config_entries.ConfigEntry | None = None

    @staticmethod
    def async_get_options_flow(config_entry):
        return OptionsFlowHandler()

    async def _authenticate_account(
        self,
        session: aiohttp.ClientSession,
        config: dict[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Log into 352 and discover both legacy Wi-Fi and Aliyun IoT devices."""
        tokens = await login_352_account(session, config)
        air_token = str(tokens.get("air_token") or "")
        account_data: dict[str, Any] = {**config, **tokens, "token": air_token}
        devices: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()

        if air_token:
            client = LegacyApiClient(session, {**config, "token": air_token})
            try:
                legacy_devices = await client.discover_devices()
            except (aiohttp.ClientError, TimeoutError, IoTApiError, IoTAuthenticationError) as err:
                _LOGGER.debug("Legacy device discovery skipped or failed: %s", err)
                legacy_devices = []
            for dev in legacy_devices:
                key = (Transport.LEGACY_API.value, str(dev["device_id"]))
                if key not in seen_keys:
                    seen_keys.add(key)
                    devices.append({**dev, "transport": Transport.LEGACY_API.value})

        if tokens.get("access_token"):
            app_key, app_secret = extract_iot_application_credentials(tokens)
            iot_config = {
                **config,
                "iot_app_key": app_key or config.get("iot_app_key") or get_default_iot_app_key(),
                "iot_app_secret": app_secret or config.get("iot_app_secret") or get_default_iot_app_secret(),
                "iot_auth_url": config.get("iot_auth_url", "https://api.link.aliyun.com"),
            }
            iot = IoTApiClient(session, iot_config)
            try:
                iot_devices = await iot.authenticate_and_discover(str(tokens["access_token"]))
            except Exception:
                if not devices:
                    raise
                _LOGGER.debug("IoT device discovery failed; continuing with legacy devices", exc_info=True)
                iot_devices = []
            else:
                iot_account_data: dict[str, Any] = {
                    "access_token": tokens["access_token"],
                    "iot_token": iot.token,
                    "iot_refresh_token": iot.refresh_token,
                    "iot_identity_id": iot.identity_id,
                    "iot_token_expires_at": iot.token_expires_at,
                }
                if app_key:
                    iot_account_data["iot_app_key"] = app_key
                if app_secret:
                    iot_account_data["iot_app_secret"] = app_secret
                account_data.update(iot_account_data)
                for dev in iot_devices:
                    key = (Transport.IOT_API.value, str(dev["device_id"]))
                    if key not in seen_keys:
                        seen_keys.add(key)
                        devices.append({**dev, "transport": Transport.IOT_API.value})

        return account_data, devices

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                session = async_get_clientsession(self.hass)
                config = {
                    "username": user_input[CONF_USERNAME],
                    "password": user_input[CONF_PASSWORD],
                    "area": user_input.get("area", "86"),
                }
                self._account, self._devices = await self._authenticate_account(session, config)
                if not self._devices:
                    errors["base"] = "no_devices"
                elif len(self._devices) == 1:
                    return await self._create_entry(self._devices[0])
                else:
                    return await self.async_step_device()
            except aiohttp.ClientResponseError as err:
                _LOGGER.warning(
                    "352 login HTTP error: status=%s url=%s",
                    err.status,
                    err.request_info.url if err.request_info else "",
                )
                errors["base"] = "invalid_auth" if err.status in (401, 403) else "cannot_connect"
            except (aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.warning("352 login connection error: %s", err)
                errors["base"] = "cannot_connect"
            except IoTAuthenticationError as err:
                _LOGGER.warning("352 authentication error: %s", err)
                errors["base"] = "invalid_auth"
            except (IoTApiError, RuntimeError, ValueError) as err:
                _LOGGER.warning("352 login failed: %s", err)
                errors["base"] = "invalid_auth"
        return self.async_show_form(step_id="user", data_schema=_credentials_schema(), errors=errors)

    async def async_step_reauth(self, entry_data: dict[str, Any]):
        """Handle reauthentication when a 352 or Aliyun IoT session expires."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None):
        """Prompt for 352 account credentials to refresh the config entry."""
        errors: dict[str, str] = {}
        entry = self._reauth_entry
        existing_data = dict(entry.data) if entry is not None else {}
        existing_options = dict(entry.options) if entry is not None else {}

        if user_input is not None:
            try:
                session = async_get_clientsession(self.hass)
                config = {
                    **existing_data,
                    **existing_options,
                    "username": user_input[CONF_USERNAME],
                    "password": user_input[CONF_PASSWORD],
                    "area": user_input.get("area", existing_data.get("area", "86")),
                }
                tokens = await login_352_account(session, config)
                updates: dict[str, Any] = {
                    "username": config["username"],
                    "password": config["password"],
                    "area": config["area"],
                    "token": str(tokens.get("air_token") or ""),
                    "access_token": str(tokens.get("access_token") or ""),
                }
                transport = str(existing_data.get("transport", Transport.LEGACY_API.value))
                access_token = str(tokens.get("access_token") or "")
                if transport == Transport.IOT_API.value and not access_token:
                    raise IoTAuthenticationError("352 account login did not return access_token for IoT reauthentication")
                if transport == Transport.IOT_API.value or access_token:
                    app_key, app_secret = extract_iot_application_credentials(tokens)
                    iot_config = {
                        **config,
                        "iot_app_key": app_key or config.get("iot_app_key") or get_default_iot_app_key(),
                        "iot_app_secret": app_secret or config.get("iot_app_secret") or get_default_iot_app_secret(),
                    }
                    iot = IoTApiClient(session, iot_config)
                    await iot.authenticate_with_access_token(access_token)
                    updates.update(
                        {
                            "iot_token": iot.token,
                            "iot_refresh_token": iot.refresh_token,
                            "iot_identity_id": iot.identity_id,
                            "iot_token_expires_at": iot.token_expires_at,
                        }
                    )
                    if app_key:
                        updates["iot_app_key"] = app_key
                    if app_secret:
                        updates["iot_app_secret"] = app_secret
                if entry is not None:
                    return self.async_update_reload_and_abort(entry, data_updates=updates)
                return self.async_abort(reason="reauth_successful")
            except aiohttp.ClientResponseError as err:
                errors["base"] = "invalid_auth" if err.status in (401, 403) else "cannot_connect"
            except (aiohttp.ClientError, TimeoutError):
                errors["base"] = "cannot_connect"
            except (IoTAuthenticationError, IoTApiError, RuntimeError, ValueError):
                errors["base"] = "invalid_auth"

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=_credentials_schema(
                default_username=str(existing_data.get("username", "")),
                default_area=str(existing_data.get("area", "86")),
            ),
            errors=errors,
        )

    async def async_step_device(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            selected = next(
                (device for device in self._devices if device["device_id"] == user_input["device_id"]),
                None,
            )
            if selected:
                return await self._create_entry(selected)
        choices = {
            device["device_id"]: (
                f"{device['product_name']} ({device['device_name']})"
                if device.get("product_name") and device.get("device_name")
                else device.get("product_name")
                or device.get("device_name")
                or device.get("mac_address")
                or device["device_id"]
            )
            for device in self._devices
        }
        return self.async_show_form(
            step_id="device",
            data_schema=vol.Schema({vol.Required("device_id"): vol.In(choices)}),
        )

    async def _create_entry(self, device: dict[str, Any]):
        display_name = (
            device.get("product_name")
            or device.get("device_name")
            or f"352 {device['device_id']}"
        )
        transport = str(device.get("transport") or self._account.get("transport") or Transport.LEGACY_API.value)
        data = {
            **self._account,
            "transport": transport,
            "device_id": device["device_id"],
            "name": display_name,
            "product_name": device.get("product_name", ""),
            "device_name": device.get("device_name", device["device_id"]),
            "device_type": device.get("device_type", ""),
            "mac_address": device.get("mac_address", ""),
            "product_key": device.get("product_key", ""),
            "iot_id": device.get("iot_id", device.get("device_id", "")),
        }
        await self.async_set_unique_id(f"352:{device['device_id']}")
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=str(data["name"]),
            data={key: value for key, value in data.items() if key != "raw"},
        )


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Allow an existing entry to supply an app key when required."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            cleaned = {k: v.strip() for k, v in user_input.items() if isinstance(v, str) and v.strip()}
            return self.async_create_entry(title="", data=cleaned)
        current = getattr(self, "config_entry", None)
        opts = current.options if current is not None else {}
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional("iot_app_key", default=opts.get("iot_app_key", "")): str,
                    vol.Optional("iot_app_secret", default=opts.get("iot_app_secret", "")): str,
                }
            ),
        )
