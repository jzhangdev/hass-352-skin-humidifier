# hass-352-skin-humidifier

Home Assistant integration for 352 Life devices.

## Screenshots

![dashboard](https://raw.githubusercontent.com/jzhangdev/hass-352-skin-humidifier/main/screenshots/dashboard.png)
![entity-details](https://raw.githubusercontent.com/jzhangdev/hass-352-skin-humidifier/main/screenshots/entity-details.png)

## Environment Variables

Application credentials are not hardcoded in the repository. Provide them as environment variables
for Home Assistant before adding the integration:

```bash
HASS_352_ACCOUNT_APP_ID=<352_account_app_id>
HASS_352_IOT_APP_KEY=<aliyun_iot_app_key>
HASS_352_IOT_APP_SECRET=<aliyun_iot_app_secret>
```

## Config

Set up through **Settings -> Devices & services -> Add integration -> 352 Life**.
Enter your 352 username and password. The integration calls `https://app.352air.com/api/v1/enduser/login`,
discovers both legacy Wi-Fi devices and Aliyun IoT devices (`/uc/listBindingByAccount`) automatically,
and loads each device's TSL schema (`/thing/tsl/get`) to expose the appropriate humidifier, fan,
wind speed number, work mode select, switch, and sensor entities. Entry options allow overriding
`iot_app_key` / `iot_app_secret` per config entry, and expired sessions trigger a Home Assistant
reauthentication flow.

> Legacy YAML setup is only kept for backwards compatibility and requires a valid legacy `device_id`
> and `token` (or `username` + `password` with `HASS_352_ACCOUNT_APP_ID` set). UI Config Flow is strongly recommended.

## License

This project is licensed under the [MIT License](LICENSE).

