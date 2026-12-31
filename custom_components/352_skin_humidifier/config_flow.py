"""Config flow for the 352 Life integration."""
from __future__ import annotations

import logging
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import IoTApiClient, IoTAuthenticationError, LegacyApiClient, extract_iot_application_credentials, login_352_account
from .const import Transport, get_default_iot_app_key, get_default_iot_app_secret

DOMAIN = "352_skin_humidifier"
_LOGGER = logging.getLogger(__name__)


def _credentials_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_USERNAME): str,
            vol.Required(CONF_PASSWORD): str,
            vol.Optional("area", default="86"): str,
        }
    )


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up a 352 account and discover its devices."""

    VERSION = 1

    def __init__(self) -> None:
        self._account: dict[str, Any] = {}
        self._devices: list[dict[str, Any]] = []

    @staticmethod
    def async_get_options_flow(config_entry):
        return OptionsFlowHandler()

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
                tokens = await login_352_account(session, config)
                air_token = str(tokens.get("air_token") or "")
                self._devices = []
                if air_token:
                    client = LegacyApiClient(session, {**config, "token": air_token})
                    try:
                        self._devices = await client.discover_devices()
                    except aiohttp.ClientError:
                        # Pure IoT accounts may not have accessible legacy Wi-Fi devices.
                        self._devices = []
                # IoT-only accounts may have no legacy Wi-Fi rows. The APK
                # first logs into Aliyun with access_token, creates an IoT
                # session, then calls listBindingByAccount.
                if not self._devices and tokens.get("access_token"):
                    app_key, app_secret = extract_iot_application_credentials(tokens)
                    iot_config = {
                        **config,
                        "iot_app_key": app_key or config.get("iot_app_key") or get_default_iot_app_key(),
                        "iot_app_secret": app_secret or config.get("iot_app_secret") or get_default_iot_app_secret(),
                        "iot_auth_url": config.get("iot_auth_url", "https://api.link.aliyun.com"),
                    }
                    iot = IoTApiClient(session, iot_config)
                    self._devices = await iot.authenticate_and_discover(str(tokens["access_token"]))
                    iot_account_data: dict[str, Any] = {
                        "transport": Transport.IOT_API.value,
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
                    self._account.update(iot_account_data)
                if not self._devices:
                    errors["base"] = "no_devices"
                else:
                    self._account = {**config, **tokens, "token": air_token, **self._account}
                    if len(self._devices) == 1:
                        return await self._create_entry(self._devices[0])
                    return await self.async_step_device()
            except aiohttp.ClientResponseError as err:
                _LOGGER.warning("352 login HTTP error: status=%s url=%s", err.status, err.request_info.url if err.request_info else "")
                errors["base"] = "invalid_auth" if err.status in (401, 403) else "cannot_connect"
            except aiohttp.ClientError as err:
                _LOGGER.warning("352 login connection error: %s", err)
                errors["base"] = "cannot_connect"
            except IoTAuthenticationError as err:
                _LOGGER.warning("352 Aliyun IoT authentication error: %s", err)
                errors["base"] = "invalid_auth"
            except (RuntimeError, ValueError) as err:
                _LOGGER.warning("352 login failed: %s", err)
                errors["base"] = "invalid_auth"
        return self.async_show_form(step_id="user", data_schema=_credentials_schema(), errors=errors)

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
        data = {
            **self._account,
            "transport": self._account.get("transport", Transport.LEGACY_API.value),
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
            return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Optional("iot_app_key"): str,
                vol.Optional("iot_app_secret"): str,
            }),
        )
