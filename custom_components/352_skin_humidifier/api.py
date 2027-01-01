"""Transport clients for the 352 Life integration."""
from __future__ import annotations

import asyncio
from base64 import b64encode
from dataclasses import dataclass
from datetime import timedelta
import hashlib
import hmac
import json
import logging
import platform
import time
import uuid
from urllib.parse import urlencode
from email.utils import formatdate
from pathlib import Path
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

try:
    from homeassistant.exceptions import ConfigEntryAuthFailed
except ImportError:  # pragma: no cover - lightweight unit test fallback
    class ConfigEntryAuthFailed(Exception):
        pass

try:
    from homeassistant.helpers.update_coordinator import UpdateFailed
except ImportError:  # pragma: no cover - lightweight unit test fallback
    class UpdateFailed(Exception):
        pass

try:
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
except ImportError:  # pragma: no cover - lightweight unit test fallback
    async_get_clientsession = None

from .const import (
    DEFAULT_ACCOUNT_BASE_URL,
    DEFAULT_HTTP_TIMEOUT_SECONDS,
    DEFAULT_IOT_BASE_URL,
    DEFAULT_OA_BASE_URL,
    DEFAULT_POLL_INTERVAL,
    ENV_ACCOUNT_APP_ID,
    ENV_IOT_APP_KEY,
    ENV_IOT_APP_SECRET,
    Transport,
    get_default_account_app_id,
    get_default_iot_app_key,
    get_default_iot_app_secret,
)
from .tsl import DeviceSchema

_LOGGER = logging.getLogger(__name__)


def _http_timeout() -> Any:
    """Return a bounded aiohttp ClientTimeout when aiohttp provides it."""
    cls = getattr(aiohttp, "ClientTimeout", None)
    return cls(total=DEFAULT_HTTP_TIMEOUT_SECONDS) if cls is not None else None


@dataclass
class DeviceStatusResponse:
    code: int = 200
    message: str = ""
    data: dict[str, Any] | None = None

    @property
    def properties(self) -> dict[str, Any]:
        current: Any = self.data
        for _ in range(4):
            if not isinstance(current, dict):
                return {}
            for key in ("property", "properties", "items", "data"):
                nested = current.get(key)
                if isinstance(nested, dict):
                    current = nested
                    break
            else:
                return current
        return current if isinstance(current, dict) else {}


def _unwrap(payload: Any) -> DeviceStatusResponse:
    if not isinstance(payload, dict):
        return DeviceStatusResponse(data={})
    data = payload.get("data")
    return DeviceStatusResponse(
        _payload_code(payload),
        str(payload.get("message") or payload.get("msg") or payload.get("localizedMsg") or ""),
        data if isinstance(data, dict) else payload,
    )


def _payload_code(payload: Any) -> int:
    if not isinstance(payload, dict):
        return 200
    if payload.get("success") is False:
        raw = payload.get("code", payload.get("status"))
        try:
            code = int(raw)
            return code if code != 200 else 500
        except (TypeError, ValueError):
            return 500
    value = payload.get("code", payload.get("status"))
    if value is None and isinstance(payload.get("data"), dict):
        nested = payload["data"]
        if nested.get("success") is False:
            value = nested.get("code", nested.get("status", 500))
        elif "code" in nested and not any(k in nested for k in ("property", "properties", "PowerSwitch")):
            value = nested.get("code")
    if value is None:
        return 200
    try:
        return int(value)
    except (TypeError, ValueError):
        return 200

def _canonical(params: dict[str, Any]) -> str:
    return "&".join(f"{key}={params[key]}" for key in sorted(params))

def _legacy_sign(params: dict[str, Any], private_key: str) -> str:
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
    except ImportError as err:
        raise RuntimeError("cryptography is required for legacy API signing") from err
    key_data = private_key.encode()
    if "BEGIN" not in private_key and Path(private_key).is_file():
        key_data = Path(private_key).read_bytes()
    key = serialization.load_pem_private_key(key_data, None)
    return b64encode(key.sign(_canonical(params).encode(), padding.PKCS1v15(), hashes.SHA1())).decode()

def _hmac_hex(secret: str, values: dict[str, str]) -> str:
    payload = "".join(f"{key}{values[key]}" for key in sorted(values))
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha1).hexdigest().upper()


def _gateway_signature(
    method: str,
    path: str,
    body: bytes,
    app_key: str,
    app_secret: str,
    params: dict[str, Any] | None = None,
    form_params: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Build Alibaba CloudAPI headers matching ApiRequestMaker and SignUtil."""
    now_ms = str(int(time.time() * 1000))
    date = formatdate(usegmt=True)
    is_form = form_params is not None
    content_type = (
        "application/x-www-form-urlencoded; charset=utf-8"
        if is_form
        else "application/octet-stream; charset=utf-8"
    )
    accept = "application/json; charset=utf-8"
    content_md5 = b64encode(hashlib.md5(body).digest()).decode() if body else ""
    headers: dict[str, str] = {
        "accept": accept,
        "content-type": content_type,
        "date": date,
        "user-agent": "ALIYUN-ANDROID-DEMO",
        "CA_VERSION": "1",
        "X-Ca-Signature-Method": "HmacSHA1",
        "x-ca-key": app_key,
        "x-ca-nonce": str(uuid.uuid4()),
        "x-ca-timestamp": now_ms,
    }
    if content_md5:
        headers["content-md5"] = content_md5
    # SignUtil.buildHeaders() signs only headers starting with lowercase "x-ca-".
    signed_names = sorted(key for key in headers if key.startswith("x-ca-"))
    headers["x-ca-signature-headers"] = ",".join(signed_names)
    lines = [method.upper(), accept, content_md5, content_type, date]
    lines.extend(f"{name}:{headers[name]}" for name in signed_names)
    resource = path
    sign_params: dict[str, Any] = {}
    if params:
        sign_params.update(params)
    if form_params:
        sign_params.update(form_params)
    if sign_params:
        parts = []
        for key in sorted(sign_params):
            val = sign_params[key]
            parts.append(f"{key}={val}" if val is not None and val != "" else key)
        resource += "?" + "&".join(parts)
    string_to_sign = "\n".join(lines) + "\n" + resource
    headers["x-ca-signature"] = b64encode(
        hmac.new(app_secret.encode(), string_to_sign.encode(), hashlib.sha1).digest()
    ).decode()
    return headers


def _account_sign_headers(
    path: str,
    token: str = "",
    app_id: str | None = None,
) -> dict[str, str]:
    """Build headers matching Network.defaultClient() + WkUtil.getSignValue()."""
    resolved_app_id = app_id if app_id is not None else get_default_account_app_id()
    ts = str(int(time.time()))
    return {
        "Content-Type": "application/json;charset=utf-8",
        "Authorization": f"Token {token}",
        "User-Agent": "okhttp/4.10.0",
        "ts": ts,
        "sign": _md5_hex(f"{resolved_app_id}{path}{ts}"),
    }


def _iot_request_body(
    params: dict[str, Any],
    api_version: str,
    request_id: str,
    iot_token: str | None = None,
) -> bytes:
    """Serialize the IoT SDK envelope used by IoTRequestWrapper + IoTCredentialProviderImpl."""
    request_meta: dict[str, Any] = {"apiVer": api_version}
    if iot_token:
        request_meta["iotToken"] = iot_token
    payload = {
        "id": request_id,
        "version": "1.0",
        "request": request_meta,
        "params": params,
    }
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()


def _gateway_url(base_url: str, path: str, request_id: str) -> str:
    return f"{base_url.rstrip('/')}{path}?{urlencode({'x-ca-request-id': request_id})}"


def _signed_request_id() -> str:
    return str(uuid.uuid4())


class IoTAuthenticationError(RuntimeError):
    """The account token could not be exchanged for an IoT session."""


class IoTApiError(RuntimeError):
    """An authenticated IoT API call failed."""


# Aliyun IoT session-invalid / expired codes observed in IoTCredentialManageImpl
# and live gateway responses (e.g. 29003 = "identityId is blank" after another
# client logs in and invalidates the previous iotToken).
_IOT_AUTH_ERROR_CODES = {401, 2401, 2405, 2459, 2460, 2461, 2462, 29003}


def _md5_hex(value: str) -> str:
    return hashlib.md5(value.encode()).hexdigest()


def extract_devices(payload: Any) -> list[dict[str, Any]]:
    """Normalize the several list envelopes used by 352's device API."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return []
    if not isinstance(payload, dict):
        return []
    candidates: Any = payload.get("data", payload)
    if isinstance(candidates, dict):
        # Aliyun's listBindingByAccount response nests rows under data.data,
        # result.data, deviceList, or bindingList. Keep the envelope generic
        # because SDK versions return different wrappers.
        for key in ("data", "result", "resultData", "deviceList", "bindingList", "list", "items", "rows"):
            value = candidates.get(key)
            if isinstance(value, (list, dict)):
                candidates = value
                break
    if isinstance(candidates, dict):
        for key in ("list", "devices", "deviceList", "bindingList", "items", "rows"):
            if isinstance(candidates.get(key), list):
                candidates = candidates[key]
                break
    if not isinstance(candidates, list):
        if isinstance(candidates, dict):
            for value in candidates.values():
                if isinstance(value, (dict, list)):
                    nested = extract_devices({"data": value})
                    if nested:
                        return nested
        return []
    devices: list[dict[str, Any]] = []
    for item in candidates:
        if not isinstance(item, dict):
            continue
        product_info = item.get("productInfo")
        if isinstance(product_info, dict):
            item = {**product_info, **item}
        device_id = item.get("deviceId", item.get("id", item.get("device_id", item.get("iotId"))))
        device_name = item.get("deviceName", item.get("name", item.get("device_name")))
        if isinstance(item.get("deviceInfo"), dict):
            info = item["deviceInfo"]
            device_id = device_id or info.get("deviceId", info.get("iotId"))
            device_name = device_name or info.get("deviceName", info.get("name"))
        if device_id is None and device_name is None:
            continue
        product_name = str(item.get("nickName") or item.get("productName") or "").replace("@", " ").strip()
        devices.append({
            "device_id": str(device_id or device_name),
            "device_name": str(device_name or device_id),
            "product_name": product_name,
            "device_type": str(item.get("deviceType", item.get("type", ""))),
            "mac_address": str(item.get("macAddress", item.get("mac", ""))),
            "product_key": str(item.get("productKey", item.get("product_key", ""))),
            "iot_id": str(item.get("iotId", item.get("iot_id", ""))),
            "raw": item,
        })
    return devices


def extract_iot_application_credentials(data: dict[str, Any]) -> tuple[str | None, str | None]:
    """Find app credentials only when the account response explicitly returns them.

    The APK obtains these through SecurityGuard. We deliberately do not embed
    an APK secret. This helper supports deployments whose account gateway
    returns an app key or secret as part of the authenticated response.
    """
    app_key = data.get("appKey") or data.get("app_key") or data.get("iotAppKey")
    app_secret = data.get("appSecret") or data.get("app_secret") or data.get("iotAppSecret")
    nested = data.get("iot") or data.get("aliyun") or data.get("credentials")
    if isinstance(nested, dict):
        app_key = app_key or nested.get("appKey") or nested.get("app_key")
        app_secret = app_secret or nested.get("appSecret") or nested.get("app_secret")
    return (str(app_key) if app_key else None, str(app_secret) if app_secret else None)


def _first_dict_value(payload: Any) -> dict[str, Any]:
    """Find the credential object through common SDK response envelopes."""
    if not isinstance(payload, dict):
        return {}
    for key in ("data", "result", "resultData", "response"):
        value = payload.get(key)
        if isinstance(value, dict):
            nested = _first_dict_value(value)
            if nested:
                return nested
            return value
    return payload


def _device_state_payload(payload: Any, device_id: str) -> dict[str, Any]:
    """Pick one device's properties from a legacy device-list response."""
    if not isinstance(payload, dict):
        return {}
    data: Any = payload.get("data", payload)
    items: Any = data
    if isinstance(data, dict):
        for key in ("list", "devices", "deviceList", "items", "rows"):
            if isinstance(data.get(key), list):
                items = data[key]
                break
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            item_id = item.get("deviceId", item.get("id", item.get("device_id")))
            if not device_id or str(item_id) == str(device_id):
                return item
        return items[0] if items and isinstance(items[0], dict) else {}
    return data if isinstance(data, dict) else {}


async def login_352_account(session: aiohttp.ClientSession, config: dict[str, Any]) -> dict[str, Any]:
    """Perform the APK's primary 352 account login and return its token payload.

    Uses MxConstant.getHost() (https://app.352air.com) with the signed headers
    constructed by Network.defaultClient() + WkUtil.getSignValue().
    """
    username = config.get("username")
    password = config.get("password")
    if not username or password is None:
        raise RuntimeError("username and password are required for 352 login")
    base_url = str(config.get("account_base_url", DEFAULT_ACCOUNT_BASE_URL)).rstrip("/")
    app_id = str(config.get("account_app_id") or get_default_account_app_id())
    if not app_id:
        raise RuntimeError(f"352 account appId is required; set environment variable {ENV_ACCOUNT_APP_ID}")
    path = "/api/v1/enduser/login"
    body = {"account": str(username), "password": str(password), "area": str(config.get("area", "86"))}
    headers = _account_sign_headers(path, "", app_id)
    post_kwargs: dict[str, Any] = {"json": body, "headers": headers}
    timeout = _http_timeout()
    if timeout is not None:
        post_kwargs["timeout"] = timeout
    async with session.post(f"{base_url}{path}", **post_kwargs) as response:
        response.raise_for_status()
        payload = await response.json(content_type=None)
    if isinstance(payload, dict):
        code = payload.get("code")
        if payload.get("success") is False or (code is not None and str(code) not in ("0", "200")):
            raise IoTAuthenticationError(
                str(payload.get("message") or payload.get("msg") or f"352 login failed (code={code})")
            )
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        raise RuntimeError("352 login returned an invalid response")
    access_token = str(data.get("access_token") or "")
    air_token = str(data.get("air_token") or "")
    if not access_token and not air_token:
        raise RuntimeError("352 login did not return access_token or air_token")
    result = dict(data)
    result["access_token"] = access_token
    result["air_token"] = air_token
    return result


async def _login_352_account(session: aiohttp.ClientSession, config: dict[str, Any]) -> tuple[str, str]:
    """Compatibility wrapper returning the two tokens used by transports."""
    data = await login_352_account(session, config)
    return str(data["access_token"]), str(data["air_token"])

class LegacyApiClient:
    def __init__(self, session: aiohttp.ClientSession, config: dict[str, Any]) -> None:
        self.session = session
        self.config = config
        self.base_url = str(config.get("legacy_base_url", "https://wifi.352air.com")).rstrip("/")
        self.device_id = str(config.get("device_id", ""))
        self.token = str(config.get("token", ""))
        self.username = config.get("username")
        self.password = config.get("password")
        self.area = str(config.get("area", "86"))
        self.app_type = str(config.get("app_type", "1"))
        self.app_version = str(config.get("app_version", "1.7.5"))
        self.private_key = config.get("legacy_private_key")

    async def login(self) -> str:
        """Log in through the APK's primary account endpoint."""
        _, self.token = await _login_352_account(self.session, self.config)
        return self.token

    @property
    def is_authenticated(self) -> bool:
        return bool(self.token)

    def _validate_legacy_payload(self, path: str, payload: Any) -> None:
        current: Any = payload
        for _ in range(4):
            if not isinstance(current, dict):
                return
            code = current.get("code", current.get("status"))
            msg = str(current.get("message") or current.get("msg") or current.get("localizedMsg") or "")
            if current.get("success") is False or (code is not None and str(code) not in ("0", "200")):
                code_str = str(code) if code is not None else ""
                if code_str in ("401", "403") or "token" in msg.lower():
                    raise IoTAuthenticationError(msg or f"Legacy API auth failed on {path} (code={code})")
                raise IoTApiError(f"Legacy API {path} failed (code={code}): {msg}")
            next_obj = None
            for key in ("data", "result", "resultData"):
                candidate = current.get(key)
                if isinstance(candidate, dict):
                    next_obj = candidate
                    break
            if next_obj is None:
                return
            current = next_obj

    async def _post_legacy(self, path: str, params: dict[str, Any]) -> Any:
        params = {key: value for key, value in params.items() if value is not None}
        if self.private_key:
            params["sign"] = _legacy_sign(params, str(self.private_key))
        post_kwargs: dict[str, Any] = {"data": params, "headers": {"User-Agent": "okhttp/4.10.0"}}
        timeout = _http_timeout()
        if timeout is not None:
            post_kwargs["timeout"] = timeout
        async with self.session.post(f"{self.base_url}{path}", **post_kwargs) as response:
            if response.status in (401, 403):
                raise IoTAuthenticationError(f"Legacy API {path} returned HTTP {response.status}")
            response.raise_for_status()
            payload = await response.json(content_type=None)
        self._validate_legacy_payload(path, payload)
        return payload

    async def _request(self, path: str, params: dict[str, Any]) -> DeviceStatusResponse:
        return _unwrap(await self._post_legacy(path, params))

    async def discover_devices(self) -> list[dict[str, Any]]:
        """Return normalized devices from the APK's getDeviceList response."""
        if not self.token:
            await self.login()
        payload = await self._post_legacy("/api2/device/getDeviceList", {"token": self.token})
        return extract_devices(payload)

    async def get_state(self) -> DeviceStatusResponse:
        if not self.token:
            await self.login()
        payload = await self._post_legacy("/api2/device/getDeviceList", {"token": self.token})
        return DeviceStatusResponse(data=_device_state_payload(payload, self.device_id))

    async def set_properties(self, items: dict[str, Any]) -> DeviceStatusResponse:
        if not self.token:
            await self.login()
        return await self._request(
            "/api2/device/setParam",
            {"token": self.token, "deviceId": self.device_id, "params": json.dumps(items)},
        )

class IoTApiClient:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        config: dict[str, Any],
        on_credentials_updated: Any = None,
    ) -> None:
        self.session = session
        self.config = config
        self._on_credentials_updated = on_credentials_updated
        self.base_url = str(config.get("iot_base_url", DEFAULT_IOT_BASE_URL)).rstrip("/")
        self.oa_base_url = str(config.get("oa_base_url", DEFAULT_OA_BASE_URL)).rstrip("/")
        self.iot_id = str(config.get("iot_id", ""))
        self.token = config.get("iot_token") or config.get("token")
        self.app_key = config.get("iot_app_key") or get_default_iot_app_key()
        self.app_secret = config.get("iot_app_secret") or get_default_iot_app_secret()
        self.auth_code = str(config.get("iot_auth_code", "114d"))
        self.auth_url = str(config.get("iot_auth_url", DEFAULT_IOT_BASE_URL)).rstrip("/")
        self.refresh_token = config.get("iot_refresh_token")
        self.identity_id = config.get("iot_identity_id")
        self.token_expires_at = float(config.get("iot_token_expires_at", 0) or 0)
        self.api_version = str(config.get("iot_api_version", "1.0.2"))
        # IoTCredentialUtils uses apiVer 1.0.4 for both createSessionByAuthCode
        # (OA_SESSION) and checkOrRefreshSession.
        self.credential_api_version = str(config.get("iot_credential_api_version", "1.0.4"))
        self._auth_lock = asyncio.Lock()

    def _notify_credentials_updated(self, access_token: str | None = None) -> None:
        if not self._on_credentials_updated:
            return
        updates: dict[str, Any] = {
            "iot_token": self.token,
            "iot_refresh_token": self.refresh_token,
            "iot_identity_id": self.identity_id,
            "iot_token_expires_at": self.token_expires_at,
        }
        if access_token:
            updates["access_token"] = access_token
        try:
            self._on_credentials_updated(updates)
        except Exception:  # pragma: no cover - defensive persistence hook
            _LOGGER.debug("Failed to persist updated IoT credentials", exc_info=True)

    async def reauthenticate(self, failed_token: str | None = None) -> str:
        """Refresh the IoT token under a lock, falling back to full 352 login if kicked/invalid."""
        async with self._auth_lock:
            if failed_token is not None and self.token and self.token != failed_token:
                return str(self.token)
            if self.refresh_token and self.identity_id:
                try:
                    token = await self.refresh()
                    self._notify_credentials_updated()
                    return token
                except Exception as err:
                    _LOGGER.debug("IoT session refresh failed (%s); falling back to account login", err)
            if self.config.get("username") and self.config.get("password") is not None:
                tokens = await login_352_account(self.session, self.config)
                access_token = str(tokens.get("access_token") or "")
                if not access_token:
                    raise IoTAuthenticationError("352 re-login did not return access_token")
                token = await self.authenticate_with_access_token(access_token)
                self._notify_credentials_updated(access_token=access_token)
                return token
            raise IoTAuthenticationError("IoT session expired and no account credentials are available to re-login")

    async def refresh(self) -> str:
        """Refresh an existing IoT session using IoTCredentialUtils's 1.0.4 shape."""
        if not self.refresh_token or not self.identity_id:
            raise RuntimeError("iot_refresh_token and iot_identity_id are required")
        path = "/account/checkOrRefreshSession"
        request_id = _signed_request_id()
        body = {"request": {"refreshToken": self.refresh_token, "identityId": self.identity_id}}
        body_bytes = _iot_request_body(body, self.credential_api_version, request_id)
        headers: dict[str, str] = {}
        if self.app_key and self.app_secret:
            headers.update(
                _gateway_signature(
                    "POST",
                    path,
                    body_bytes,
                    str(self.app_key),
                    str(self.app_secret),
                    {"x-ca-request-id": request_id},
                )
            )
        post_kwargs: dict[str, Any] = {"data": body_bytes, "headers": headers}
        timeout = _http_timeout()
        if timeout is not None:
            post_kwargs["timeout"] = timeout
        async with self.session.post(
            _gateway_url(self.auth_url, path, request_id), **post_kwargs
        ) as response:
            response.raise_for_status()
            payload = await response.json(content_type=None)
        if _payload_code(payload) != 200:
            raise IoTAuthenticationError(
                str(payload.get("message") or payload.get("localizedMsg") or f"IoT refresh failed (code={_payload_code(payload)})")
            )
        data = _first_dict_value(payload)
        self._store_credentials(data)
        if not self.token:
            raise IoTAuthenticationError("IoT token refresh did not return iotToken")
        return str(self.token)

    def _store_credentials(self, data: Any) -> None:
        data = _first_dict_value(data)
        if not isinstance(data, dict):
            return
        self.token = data.get("iotToken", data.get("token", self.token))
        self.refresh_token = data.get("iotRefreshToken", data.get("refreshToken", self.refresh_token))
        self.identity_id = data.get("identityId", data.get("identity", self.identity_id))
        expires = data.get("expiresIn") or data.get("expires_in") or data.get("iotTokenExpire")
        if expires:
            value = float(expires)
            # APK stores expire durations in seconds. Accept milliseconds or
            # an absolute epoch for gateways that expose those variants.
            if value > 100_000_000_000:
                self.token_expires_at = value / 1000
            elif value > 100_000_000:
                self.token_expires_at = value
            else:
                self.token_expires_at = time.time() + value

    async def _request(self, path: str, params: dict[str, Any]) -> DeviceStatusResponse:
        result = await self._request_raw(path, params)
        return _unwrap(result)

    async def login_open_account(self, access_token: str) -> str:
        """Exchange 352's access_token for an OpenAccount sid via loginbyoauth.json.

        Matches OpenAccountServiceImpl.authCodeLogin -> LoginByOauthTask ->
        ApiGatewayRpcServiceImpl -> SyncApiClient (oauthPlateform=23).
        """
        if not self.app_key or not self.app_secret:
            raise RuntimeError(
                f"Aliyun IoT appKey and appSecret are required; set {ENV_IOT_APP_KEY} and {ENV_IOT_APP_SECRET}"
            )
        path = "/api/prd/loginbyoauth.json"
        oa_req = {
            "oauthPlateform": 23,
            "oauthAppKey": str(self.app_key),
            "authCode": access_token,
            "country": "CN",
            "riskControlInfo": {},
        }
        form_params = {
            "loginByOauthRequest": json.dumps(oa_req, separators=(",", ":"), ensure_ascii=False)
        }
        headers = _gateway_signature(
            "POST",
            path,
            b"",
            str(self.app_key),
            str(self.app_secret),
            form_params=form_params,
        )
        form_body = urlencode(form_params).encode("utf-8")
        post_kwargs: dict[str, Any] = {"data": form_body, "headers": headers}
        timeout = _http_timeout()
        if timeout is not None:
            post_kwargs["timeout"] = timeout
        async with self.session.post(
            f"{self.oa_base_url}{path}",
            **post_kwargs,
        ) as response:
            response.raise_for_status()
            payload = await response.json(content_type=None)
        if not isinstance(payload, dict):
            raise IoTAuthenticationError("OpenAccount login returned invalid payload")
        # ApiGatewayRpcServiceImpl unwraps payload["data"] -> {code, message, data: {loginSuccessResult: {sid}}}
        inner = payload.get("data", payload)
        if isinstance(inner, dict):
            oa_code = inner.get("code")
            if oa_code is not None and str(oa_code) not in ("1", "200"):
                raise IoTAuthenticationError(
                    str(inner.get("message") or f"OpenAccount login failed (code={oa_code})")
                )
            inner_data = inner.get("data", inner)
        else:
            inner_data = {}
        success_result = inner_data.get("loginSuccessResult", inner_data) if isinstance(inner_data, dict) else {}
        sid = success_result.get("sid") if isinstance(success_result, dict) else None
        if not sid:
            raise IoTAuthenticationError("OpenAccount login did not return sid")
        return str(sid)

    async def authenticate_with_access_token(self, access_token: str) -> str:
        """Create an Aliyun IoT session following the exact APK 2-step exchange.

        1. OpenAccount loginbyoauth (oauthPlateform=23) -> OA sessionId (sid)
        2. IoT /account/createSessionByAuthCode (apiVer=1.0.4, accountType=OA_SESSION) -> iotToken
        """
        if not self.app_key or not self.app_secret:
            raise RuntimeError(
                f"Aliyun IoT appKey and appSecret are required; set {ENV_IOT_APP_KEY} and {ENV_IOT_APP_SECRET}"
            )
        oa_sid = await self.login_open_account(access_token)
        path = "/account/createSessionByAuthCode"
        request_id = _signed_request_id()
        body = {
            "request": {
                "authCode": oa_sid,
                "appKey": str(self.app_key),
                "accountType": "OA_SESSION",
            }
        }
        body_bytes = _iot_request_body(body, self.credential_api_version, request_id)
        headers: dict[str, str] = {}
        if self.app_secret:
            headers.update(
                _gateway_signature(
                    "POST",
                    path,
                    body_bytes,
                    str(self.app_key),
                    str(self.app_secret),
                    {"x-ca-request-id": request_id},
                )
            )
        post_kwargs: dict[str, Any] = {"data": body_bytes, "headers": headers}
        timeout = _http_timeout()
        if timeout is not None:
            post_kwargs["timeout"] = timeout
        async with self.session.post(
            _gateway_url(self.auth_url, path, request_id),
            **post_kwargs,
        ) as response:
            response.raise_for_status()
            payload = await response.json(content_type=None)
        if _payload_code(payload) != 200:
            raise IoTAuthenticationError(
                str(payload.get("message") or payload.get("localizedMsg") or f"IoT session creation failed (code={_payload_code(payload)})")
            )
        data = _first_dict_value(payload)
        token = data.get("iotToken") or data.get("token")
        if not token:
            raise IoTAuthenticationError("Aliyun IoT session creation did not return iotToken")
        self._store_credentials(data)
        self.token = str(token)
        return self.token

    async def authenticate_and_discover(self, access_token: str) -> list[dict[str, Any]]:
        """Create the APK-compatible IoT session, then list account bindings."""
        await self.authenticate_with_access_token(access_token)
        return await self.discover_devices()

    async def discover_devices(self) -> list[dict[str, Any]]:
        """Discover account-bound Aliyun devices across all pages."""
        page_size = 50
        max_pages = 50
        all_devices: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for page_no in range(1, max_pages + 1):
            response = await self._request_raw(
                "/uc/listBindingByAccount",
                {"pageNo": page_no, "pageSize": page_size},
                include_iot_id=False,
            )
            page_devices = extract_devices(response)
            for dev in page_devices:
                key = dev.get("iot_id") or dev.get("device_id") or dev.get("device_name") or ""
                if key and key in seen_ids:
                    continue
                if key:
                    seen_ids.add(key)
                all_devices.append(dev)
            total: int | None = None
            if isinstance(response, dict):
                for container in (response, response.get("data"), response.get("result")):
                    if isinstance(container, dict) and container.get("total") is not None:
                        try:
                            total = int(container["total"])
                            break
                        except (TypeError, ValueError):
                            pass
            if len(page_devices) < page_size:
                break
            if total is not None and len(all_devices) >= total:
                break
        else:
            _LOGGER.warning(
                "IoT device discovery reached page cap (%d pages, %d devices); additional devices may be omitted",
                max_pages,
                len(all_devices),
            )
        return all_devices

    async def _request_raw(
        self,
        path: str,
        params: dict[str, Any],
        include_iot_id: bool = True,
        api_version: str | None = None,
    ) -> Any:
        """Issue an IoT API request with iotToken in request.iotToken (IoTCredentialProviderImpl)."""
        for attempt in range(2):
            used_token = str(self.token) if self.token else None
            payload = {"iotId": self.iot_id, **params} if (include_iot_id and self.iot_id) else params
            version = api_version or (
                "1.0.2" if path.startswith("/uc/") or path.startswith("/thing/") else self.api_version
            )
            request_id = _signed_request_id()
            body = _iot_request_body(payload, version, request_id, iot_token=used_token)
            headers: dict[str, str] = {}
            if self.app_key and self.app_secret:
                headers.update(
                    _gateway_signature(
                        "POST",
                        path,
                        body,
                        str(self.app_key),
                        str(self.app_secret),
                        {"x-ca-request-id": request_id},
                    )
                )
            post_kwargs: dict[str, Any] = {"data": body, "headers": headers}
            timeout = _http_timeout()
            if timeout is not None:
                post_kwargs["timeout"] = timeout
            async with self.session.post(
                _gateway_url(self.base_url, path, request_id), **post_kwargs
            ) as response:
                if response.status in (401, 403):
                    if attempt == 0:
                        await self.reauthenticate(failed_token=used_token)
                        continue
                    raise IoTAuthenticationError(
                        f"IoT API {path} returned HTTP {response.status} after reauthentication"
                    )
                response.raise_for_status()
                result = await response.json(content_type=None)
                code = _payload_code(result)
                if code in _IOT_AUTH_ERROR_CODES and attempt == 0:
                    _LOGGER.info("IoT session rejected on %s (code=%s), re-authenticating", path, code)
                    await self.reauthenticate(failed_token=used_token)
                    continue
                if code != 200:
                    msg = (
                        (result.get("message") or result.get("localizedMsg") or "")
                        if isinstance(result, dict)
                        else ""
                    )
                    if code in _IOT_AUTH_ERROR_CODES:
                        raise IoTAuthenticationError(f"IoT API {path} auth failed (code={code}): {msg}")
                    raise IoTApiError(f"IoT API {path} failed (code={code}): {msg}")
                return result
        raise IoTAuthenticationError("IoT API request could not be authenticated")
    async def get_state(self) -> DeviceStatusResponse:
        return await self._request("/thing/properties/get", {})
    async def get_tsl(self) -> dict[str, Any] | None:
        """Fetch the Aliyun IoT Thing Specification Language (TSL) schema."""
        result = await self._request_raw("/thing/tsl/get", {}, api_version="1.0.4")
        if isinstance(result, dict):
            data = result.get("data", result)
            return data if isinstance(data, dict) else result
        return None
    async def set_properties(self, items: dict[str, Any]) -> DeviceStatusResponse:
        return await self._request("/thing/properties/set", {"items": items})
    async def invoke(self, identifier: str, args: dict[str, Any]) -> DeviceStatusResponse:
        return await self._request("/thing/service/invoke", {"identifier": identifier, "args": args})

class MqttClient:
    def __init__(self, config: dict[str, Any]) -> None:
        product_key = str(config.get("product_key") or "").strip()
        device_name = str(config.get("device_name") or "").strip()
        if not product_key or not device_name:
            raise ValueError("product_key and device_name are required for MQTT transport")
        self.product_key = product_key
        self.device_name = device_name
        self.device_secret = config.get("device_secret")
        self.device_token = config.get("device_token")
        # Aliyun's SDK uses the logical clientId as the prefix. The full wire
        # client id is built only when connecting.
        self.client_id = str(config.get("client_id") or self.device_name)
        self.tls = bool(config.get("mqtt_tls", True))
        self.secure_mode = 2 if self.tls else 3
        self.sdk_version = str(config.get("sdk_version", "1.0.0"))
        self.android_version = str(config.get("android_version", platform.release()))
        self.extra_client_id_items = str(config.get("extra_mqtt_client_id_items", ""))
        self.uuid = config.get("uuid")
        self.host = str(config.get("mqtt_host") or f"{self.product_key}.iot-as-mqtt.cn-shanghai.aliyuncs.com")
        self.port = int(config.get("mqtt_port", 443 if self.tls and config.get("mqtt_dynamic") else 1883))
        self.state: dict[str, Any] = {}
        self._client = None
        self._connected = asyncio.Event()
        self._connect_done = asyncio.Event()
        self._state_ready = asyncio.Event()
        self._connect_rc: int | None = None
        self._subscribe_rc: int | None = None

    @property
    def topic(self) -> str:
        return f"/sys/{self.product_key}/{self.device_name}/app/down/#"

    def _wire_client_id(self) -> str:
        suffix = (
            f"|securemode={self.secure_mode},_v={self.sdk_version},lan=Android,"
            f"os={self.android_version},signmethod=hmacsha1"
            f"{self.extra_client_id_items}"
        )
        if self.uuid:
            suffix += f",_uuid={_md5_hex(str(self.uuid))}"
        return f"{self.client_id}{suffix},ext=1|"

    def _credentials(self) -> tuple[str, str]:
        username = f"{self.device_name}&{self.product_key}"
        if self.device_token:
            return username, str(self.device_token)
        if not self.device_secret:
            raise RuntimeError("device_secret or device_token is required for MQTT")
        digest = _hmac_hex(
            str(self.device_secret),
            {"clientId": self.client_id, "deviceName": self.device_name, "productKey": self.product_key},
        )
        return username, digest

    async def connect(self) -> None:
        try:
            import paho.mqtt.client as mqtt
        except ImportError as err:
            raise RuntimeError("paho-mqtt is required for MQTT transport") from err
        await self.disconnect()
        username, digest = self._credentials()
        loop = asyncio.get_running_loop()
        self._connected.clear()
        self._connect_done.clear()
        self._connect_rc = None
        self._subscribe_rc = None

        client = mqtt.Client(client_id=self._wire_client_id(), protocol=mqtt.MQTTv311)
        client.username_pw_set(username, digest)
        if self.tls:
            await asyncio.to_thread(client.tls_set)

        def _apply_state_on_loop(values: dict[str, Any]) -> None:
            self.state.update(values)
            self._state_ready.set()

        def on_connect(_client, _userdata, _flags, rc):
            self._connect_rc = rc
            if rc == 0:
                sub_res = _client.subscribe(self.topic)
                sub_rc = sub_res[0] if isinstance(sub_res, tuple) else getattr(sub_res, "rc", sub_res)
                self._subscribe_rc = sub_rc
                if sub_rc == 0:
                    loop.call_soon_threadsafe(self._connected.set)
                else:
                    loop.call_soon_threadsafe(self._connected.clear)
            loop.call_soon_threadsafe(self._connect_done.set)

        def on_disconnect(_client, _userdata, _rc):
            loop.call_soon_threadsafe(self._connected.clear)

        def on_message(_client, _userdata, message):
            try:
                payload = json.loads(message.payload.decode())
            except (UnicodeDecodeError, json.JSONDecodeError):
                return
            values = payload.get("params", payload.get("data", payload))
            if isinstance(values, dict) and values:
                loop.call_soon_threadsafe(_apply_state_on_loop, dict(values))

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        try:
            await asyncio.to_thread(client.connect, self.host, self.port, 30)
            client.loop_start()
            self._client = client
            await asyncio.wait_for(self._connect_done.wait(), timeout=15)
            if self._connect_rc != 0:
                raise IoTAuthenticationError(f"MQTT broker rejected connection (rc={self._connect_rc})")
            if self._subscribe_rc not in (None, 0):
                raise IoTApiError(f"MQTT subscribe failed on {self.topic} (rc={self._subscribe_rc})")
        except Exception:
            await self.disconnect()
            raise

    async def disconnect(self) -> None:
        client = self._client
        self._client = None
        self._connected.clear()
        self._connect_done.clear()
        if client is None:
            return
        try:
            await asyncio.to_thread(client.disconnect)
        except Exception:  # pragma: no cover - best-effort cleanup
            pass
        try:
            await asyncio.to_thread(client.loop_stop)
        except Exception:  # pragma: no cover - best-effort cleanup
            pass

    async def get_state(self) -> DeviceStatusResponse:
        if not self._client or not self._connected.is_set():
            await self.connect()
        if not self.state:
            try:
                await asyncio.wait_for(self._state_ready.wait(), timeout=2.0)
            except TimeoutError:
                pass
        return DeviceStatusResponse(data={"property": dict(self.state)})

    async def set_properties(self, items: dict[str, Any]) -> DeviceStatusResponse:
        if not self._client or not self._connected.is_set():
            await self.connect()
        topic = f"/sys/{self.product_key}/{self.device_name}/thing/service/property/set"
        payload = {
            "id": str(int(time.time() * 1000)),
            "version": "1.0",
            "method": "thing.service.property.set",
            "params": items,
        }
        info = await asyncio.to_thread(self._client.publish, topic, json.dumps(payload), 1)
        rc = getattr(info, "rc", 0)
        if rc != 0:
            raise IoTApiError(f"MQTT publish failed on {topic} (rc={rc})")
        self.state.update(items)
        return DeviceStatusResponse(data={"property": dict(self.state)})


class SkinHumidifierCoordinator(DataUpdateCoordinator):
    _TSL_RETRY_BACKOFF_SECONDS = 300.0

    def __init__(self, hass: HomeAssistant, config: dict[str, Any], config_entry: Any = None) -> None:
        self.config = config
        self._session: aiohttp.ClientSession | None = None
        self._owns_session = False
        self.client: LegacyApiClient | IoTApiClient | MqttClient | None = None
        self.transport = Transport(config.get("transport", Transport.LEGACY_API))
        self.schema: DeviceSchema = DeviceSchema()
        self._schema_loaded = False
        self._next_schema_retry_at = 0.0
        self._pending_refresh_task: asyncio.Task[Any] | None = None
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name="352 Life",
            update_interval=timedelta(seconds=int(config.get("poll_interval", DEFAULT_POLL_INTERVAL))),
        )

    def _persist_credentials(self, updates: dict[str, Any]) -> None:
        self.config.update(updates)
        if self.config_entry is not None and hasattr(self.hass, "config_entries"):
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**self.config_entry.data, **updates},
            )

    async def async_setup(self) -> None:
        if self.client is not None:
            return
        if self.transport is Transport.MQTT:
            self.client = MqttClient(self.config)
            return
        if self._session is None:
            if async_get_clientsession is not None and self.hass is not None:
                try:
                    self._session = async_get_clientsession(self.hass)
                    self._owns_session = False
                except Exception:
                    self._session = aiohttp.ClientSession()
                    self._owns_session = True
            else:
                self._session = aiohttp.ClientSession()
                self._owns_session = True
        if self.transport is Transport.LEGACY_API:
            self.client = LegacyApiClient(self._session, self.config)
        else:
            self.client = IoTApiClient(
                self._session,
                self.config,
                on_credentials_updated=self._persist_credentials,
            )

    async def async_login(self) -> str:
        """Authenticate a 352 account when username/password were configured."""
        if not isinstance(self.client, LegacyApiClient):
            raise RuntimeError(
                "352 username/password login is only available for the legacy API. "
                "Aliyun IoT credentials require an IoT token or device credentials."
            )
        return await self.client.login()

    async def async_load_schema(self) -> DeviceSchema:
        """Fetch and cache the Aliyun TSL schema, retrying with backoff on transient failure."""
        if self._schema_loaded:
            return self.schema
        if not isinstance(self.client, IoTApiClient) or not self.client.iot_id:
            self._schema_loaded = True
            return self.schema
        now = time.monotonic()
        if now < self._next_schema_retry_at:
            return self.schema
        try:
            tsl_payload = await self.client.get_tsl()
            if tsl_payload is not None:
                self.schema = DeviceSchema.from_tsl_payload(tsl_payload)
                self._schema_loaded = True
                _LOGGER.debug(
                    "Loaded TSL schema for %s: %d properties (target_humidity=%s, wind_speed=%s, work_mode=%s)",
                    self.client.iot_id,
                    len(self.schema.properties),
                    self.schema.target_humidity_spec().identifier if self.schema.target_humidity_spec() else None,
                    self.schema.wind_speed_spec().identifier if self.schema.wind_speed_spec() else None,
                    self.schema.work_mode_spec().identifier if self.schema.work_mode_spec() else None,
                )
            else:
                self._next_schema_retry_at = now + self._TSL_RETRY_BACKOFF_SECONDS
        except Exception as err:
            self._next_schema_retry_at = now + self._TSL_RETRY_BACKOFF_SECONDS
            _LOGGER.debug("Failed to load TSL schema for %s (%s); will retry later", self.client.iot_id, err)
        return self.schema

    async def _async_update_data(self) -> DeviceStatusResponse:
        try:
            if not self.client:
                await self.async_setup()
            if isinstance(self.client, IoTApiClient) and not self.client.token:
                await self.client.reauthenticate()
            if isinstance(self.client, IoTApiClient) and self.client.token_expires_at:
                if self.client.token_expires_at <= time.time() + 60:
                    await self.client.reauthenticate()
            state = await self.client.get_state()
            if not self._schema_loaded:
                await self.async_load_schema()
            return state
        except IoTAuthenticationError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (IoTApiError, TimeoutError, OSError, RuntimeError, ValueError) as err:
            raise UpdateFailed(str(err)) from err
        except Exception as err:
            client_err = getattr(aiohttp, "ClientError", None)
            if client_err is not None and isinstance(err, client_err):
                raise UpdateFailed(str(err)) from err
            raise

    def _apply_optimistic_update(self, items: dict[str, Any]) -> None:
        if self.data is None or not isinstance(self.data.data, dict):
            return
        props = self.data.properties
        for key, value in items.items():
            existing = props.get(key)
            if isinstance(existing, dict) and "value" in existing:
                props[key] = {**existing, "value": value}
            else:
                props[key] = {"value": value}
        if hasattr(self, "async_set_updated_data"):
            self.async_set_updated_data(self.data)

    async def _delayed_refresh(self) -> None:
        try:
            await asyncio.sleep(0.5)
            await self.async_request_refresh()
        except asyncio.CancelledError:
            return

    async def async_set_properties(self, items: dict[str, Any]) -> None:
        if not self.client:
            await self.async_setup()
        await self.client.set_properties(items)
        self._apply_optimistic_update(items)
        if self._pending_refresh_task is not None and not self._pending_refresh_task.done():
            self._pending_refresh_task.cancel()
        if hasattr(self, "async_request_refresh"):
            self._pending_refresh_task = asyncio.create_task(self._delayed_refresh())

    async def async_shutdown(self) -> None:
        if self._pending_refresh_task is not None and not self._pending_refresh_task.done():
            self._pending_refresh_task.cancel()
            try:
                await self._pending_refresh_task
            except asyncio.CancelledError:
                pass
        self._pending_refresh_task = None
        base_shutdown = getattr(super(), "async_shutdown", None)
        if callable(base_shutdown):
            await base_shutdown()
        if isinstance(self.client, MqttClient):
            await self.client.disconnect()
        if self._session is not None and self._owns_session:
            await self._session.close()
        self._session = None
        self._owns_session = False
