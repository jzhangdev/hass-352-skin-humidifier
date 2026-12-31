import asyncio
import importlib.util
import json
import os
import sys
import types
from urllib.parse import parse_qs

os.environ['HASS_352_ACCOUNT_APP_ID'] = 'test-account-app-id'
os.environ['HASS_352_IOT_APP_KEY'] = 'env-app-key'
os.environ['HASS_352_IOT_APP_SECRET'] = 'env-app-secret'

aiohttp = types.ModuleType('aiohttp')
aiohttp.ClientSession = object
sys.modules['aiohttp'] = aiohttp

homeassistant = types.ModuleType('homeassistant')
core = types.ModuleType('homeassistant.core')
core.HomeAssistant = object
helpers = types.ModuleType('homeassistant.helpers')
update = types.ModuleType('homeassistant.helpers.update_coordinator')


class DataUpdateCoordinator:
    pass


update.DataUpdateCoordinator = DataUpdateCoordinator
sys.modules.update({
    'homeassistant': homeassistant,
    'homeassistant.core': core,
    'homeassistant.helpers': helpers,
    'homeassistant.helpers.update_coordinator': update,
})
pkg = types.ModuleType('custom_components.352_life')
pkg.__path__ = ['custom_components/352_skin_humidifier']
sys.modules['custom_components'] = types.ModuleType('custom_components')
sys.modules['custom_components.352_life'] = pkg
spec = importlib.util.spec_from_file_location(
    'custom_components.352_life.api', 'custom_components/352_skin_humidifier/api.py'
)
api = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = api
spec.loader.exec_module(api)


class Response:
    def __init__(self, status, payload):
        self.status, self.payload = status, payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    def raise_for_status(self):
        if self.status >= 400:
            raise RuntimeError(f'HTTP {self.status}')

    async def json(self, content_type=None):
        return self.payload


class Session:
    def __init__(self):
        self.calls = []
        self.responses = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


async def main():
    # 1. Verify 352 account login headers (MxConstant.APPID + WkUtil MD5 sign)
    login_session = Session()
    login_session.responses = [
        Response(200, {'code': 0, 'message': 'success', 'data': {'access_token': 'acc-1', 'air_token': ''}})
    ]
    tokens = await api.login_352_account(
        login_session, {'username': '13800138000', 'password': 'pw', 'area': '86'}
    )
    assert tokens['access_token'] == 'acc-1' and tokens['air_token'] == ''
    login_url, login_kwargs = login_session.calls[0]
    assert login_url == 'https://app.352air.com/api/v1/enduser/login'
    assert 'ts' in login_kwargs['headers'] and 'sign' in login_kwargs['headers']
    assert login_kwargs['headers']['Authorization'] == 'Token '
    print('account login headers ok')

    # 2. Verify OpenAccount loginbyoauth -> createSessionByAuthCode -> listBindingByAccount
    session = Session()
    session.responses = [
        Response(200, {'data': {'code': 1, 'data': {'loginSuccessResult': {'sid': 'oa-sid-1'}}}}),
        Response(200, {'code': 200, 'data': {'iotToken': 'iot-1', 'refreshToken': 'ref-1', 'identityId': 'id-1', 'iotTokenExpire': '3600'}}),
        Response(200, {'code': 200, 'data': {'total': 1, 'data': [{'iotId': 'iot-device', 'deviceName': 'SN123', 'productName': '352@H70@加湿器', 'productKey': 'a13CscjWwrj'}]}}),
    ]
    client = api.IoTApiClient(session, {'iot_app_key': 'app', 'iot_app_secret': 'secret'})
    devices = await client.authenticate_and_discover('access-1')
    assert len(devices) == 1 and devices[0]['iot_id'] == 'iot-device'
    assert devices[0]['product_name'] == '352 H70 加湿器'

    oa_url, oa_kwargs = session.calls[0]
    assert oa_url == 'https://sdk.openaccount.aliyun.com/api/prd/loginbyoauth.json'
    assert 'content-md5' not in oa_kwargs['headers']
    form = parse_qs(oa_kwargs['data'].decode('utf-8'))
    oa_req = json.loads(form['loginByOauthRequest'][0])
    assert oa_req['oauthPlateform'] == 23 and oa_req['authCode'] == 'access-1'

    create_url, create_kwargs = session.calls[1]
    assert '/account/createSessionByAuthCode?x-ca-request-id=' in create_url
    create_body = json.loads(create_kwargs['data'])
    assert create_body['request']['apiVer'] == '1.0.4'
    assert create_body['params']['request']['authCode'] == 'oa-sid-1'
    assert create_body['params']['request']['accountType'] == 'OA_SESSION'

    binding_url, binding_kwargs = session.calls[2]
    assert '/uc/listBindingByAccount?x-ca-request-id=' in binding_url
    binding_body = json.loads(binding_kwargs['data'])
    assert binding_body['request']['apiVer'] == '1.0.2'
    assert binding_body['request']['iotToken'] == 'iot-1'
    assert 'Authorization' not in binding_kwargs['headers']
    assert client.identity_id == 'id-1' and client.refresh_token == 'ref-1'
    print('iot flow ok', len(devices))

    # 3. Verify 401 refresh retry (both JSON code=401 and HTTP 401)
    refresh_session = Session()
    refresh_session.responses = [
        Response(200, {'code': 401, 'message': 'token expired'}),
        Response(200, {'code': 200, 'data': {'iotToken': 'iot-2', 'refreshToken': 'ref-2', 'identityId': 'id-1', 'iotTokenExpire': '3600'}}),
        Response(200, {'code': 200, 'data': {'property': {'PowerSwitch': 1}}}),
    ]
    refreshed = api.IoTApiClient(refresh_session, {
        'iot_token': 'expired', 'iot_refresh_token': 'ref-1',
        'iot_identity_id': 'id-1', 'iot_app_key': 'app', 'iot_app_secret': 'secret',
        'iot_id': 'iot-device',
    })
    state = await refreshed.get_state()
    assert refreshed.token == 'iot-2' and state.properties['PowerSwitch'] == 1
    assert '/account/checkOrRefreshSession?x-ca-request-id=' in refresh_session.calls[1][0]
    refresh_body = json.loads(refresh_session.calls[1][1]['data'])
    assert refresh_body['request']['apiVer'] == '1.0.4'
    retry_body = json.loads(refresh_session.calls[2][1]['data'])
    assert retry_body['request']['iotToken'] == 'iot-2'
    print('refresh retry ok', len(refresh_session.calls))

    # 4. Verify 29003 ("identityId is blank") -> refresh fails -> full re-login -> retry succeeds
    kicked_session = Session()
    kicked_session.responses = [
        Response(200, {'code': 29003, 'message': 'identityId is blank'}),
        Response(200, {'code': 2460, 'message': 'refresh token invalid'}),
        Response(200, {'code': 0, 'message': 'success', 'data': {'access_token': 'acc-new', 'air_token': ''}}),
        Response(200, {'data': {'code': 1, 'data': {'loginSuccessResult': {'sid': 'oa-sid-new'}}}}),
        Response(200, {'code': 200, 'data': {'iotToken': 'iot-new', 'refreshToken': 'ref-new', 'identityId': 'id-1', 'iotTokenExpire': '3600'}}),
        Response(200, {'code': 200, 'data': {'PowerSwitch': {'value': 1}}}),
    ]
    persisted = []
    reauth_client = api.IoTApiClient(
        kicked_session,
        {
            'username': '13800138000',
            'password': 'pw',
            'iot_token': 'kicked',
            'iot_refresh_token': 'ref-old',
            'iot_identity_id': 'id-1',
            'iot_app_key': 'app',
            'iot_app_secret': 'secret',
            'iot_id': 'iot-device',
        },
        on_credentials_updated=persisted.append,
    )
    st = await reauth_client.get_state()
    assert reauth_client.token == 'iot-new'
    assert st.properties['PowerSwitch']['value'] == 1
    assert persisted and persisted[-1]['iot_token'] == 'iot-new'
    print('kicked session re-login ok', len(kicked_session.calls))


asyncio.run(main())
