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

The preferred setup is through Settings -> Devices & services -> Add integration -> 352 Life.
Enter the 352 username and password. The integration calls `https://app.352air.com/api/v1/enduser/login`,
discovers legacy Wi-Fi devices if present, and falls back to the Aliyun OpenAccount + IoT path
(`/uc/listBindingByAccount`) automatically. Entry options still allow overriding `iot_app_key` /
`iot_app_secret` per config entry.

`configuration.yaml`

```yaml
humidifier:
  - platform: 352_skin_humidifier
    name: 352 Skin Humidifier
    device_id:
    token:

template:
  - sensor:
    - name: Temperature
      unit_of_measurement: "°C"
      state: "{{ state_attr('humidifier.352_skin_humidifier', 'current_temperature')}}"
```

## License

This project is licensed under the [MIT License](LICENSE).

