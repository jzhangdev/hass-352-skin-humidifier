# 352 Life Home Assistant 集成配置说明

本文把 `352Life 1.7.5` APK 的静态反编译结果整理成 Home Assistant 集成可用的接口、MQTT 和设备型号说明。

## 先确定设备链路

APK 同时包含两套设备协议。集成应先根据设备数据判断链路。

| 链路 | 识别信息 | 推荐实现 |
|---|---|---|
| 旧 352 Wi-Fi 设备 | `deviceType`、`companyCode`、`authCode`、`macAddress` | HTTP API |
| 阿里云 IoT 设备 | `productKey`、`deviceName`、`iotId`、`deviceType`、`ble_pid` | IoT API，必要时 MQTT |

## 旧 352 API

### Base URL

旧设备、账号和设备控制业务固定使用：

```text
https://wifi.352air.com
```

主要接口：

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api2/user/loginByPwd` | 用户名密码登录 |
| POST | `/api2/user/loginBySms` | 短信登录 |
| POST | `/api2/user/getUserInfo` | 获取用户信息 |
| GET | `/api2/user/logout` | 注销，查询参数 `token` |
| POST | `/api2/verifyToken` | 校验 token |
| POST | `/api2/device/getDeviceList` | 获取设备列表 |
| POST | `/api2/device/getMcuVersion` | 获取 MCU 版本 |
| POST | `/api2/device/setParam` | 设置设备参数 |
| POST | `/api2/device/editDevice` | 编辑设备 |
| POST | `/api2/device/deleteDevice` | 删除设备 |
| POST | `/api2/device/getLinkList` | 获取联动设备 |
| POST | `/api2/share/getShareList` | 获取共享列表 |

接口使用 `application/x-www-form-urlencoded` 和 `FieldMap`。

### 旧 API 签名

```text
算法：RSA 2048 / SHA1withRSA
私钥：APK 内嵌的 PKCS#8 私钥，集成不应重新使用或硬编码
输出：Base64
```

参数按 ASCII 升序规范化为：

```text
key1=value1&key2=value2&key3=value3
```

签名参数名是 `sign`。登录请求静态可确认的参数为：

```text
username   = 手机号或用户名
password = MD5(用户输入密码)
appType    = "1"
appVersion = APK 版本号
sign       = MySignature.getSign(map)
```

获取设备列表至少包含：

```text
token = 登录返回的 token
sign  = MySignature.getSign(map)
```

## 352 新账号登录与认证链（已在线验证）

`com.mxchip.project352.constants.MxConstant.getHost()` 确认 352 新账号与设备主域名为：

```text
https://app.352air.com
```

### 1. 352 账号登录

- 接口：`POST https://app.352air.com/api/v1/enduser/login`
- 请求头（`Network.defaultClient()` + `WkUtil.getSignValue()`）：
  - `Content-Type: application/json;charset=utf-8`
  - `Authorization: Token `（登录后为 `Token <access_token>`）
  - `ts: <秒级 Unix 时间戳>`
  - `sign: MD5("<HASS_352_ACCOUNT_APP_ID>" + "/api/v1/enduser/login" + ts)`
- 请求体：`{"account": "<手机号>", "password": "<密码>", "area": "86"}`
- 返回：`code=0`，`data` 包含 `access_token`、`air_token`、`refresh_token`、`expires_in`、`expires_at`

### 2. 阿里云 OpenAccount 换取 sessionId (`sid`)

- 接口：`POST https://sdk.openaccount.aliyun.com/api/prd/loginbyoauth.json`
- 表单参数：`loginByOauthRequest={"oauthPlateform":23,"oauthAppKey":"<HASS_352_IOT_APP_KEY>","authCode":"<access_token>","country":"CN","riskControlInfo":{}}`
- 签名：Aliyun CloudAPI `HmacSHA1`（`POST_FORM`，`Content-Type: application/x-www-form-urlencoded; charset=utf-8`，无 `Content-MD5`）
- 返回：`data.code=1`，`data.data.loginSuccessResult.sid`

### 3. 阿里云 IoT 创建与刷新 Session

- 创建：`POST https://api.link.aliyun.com/account/createSessionByAuthCode?x-ca-request-id=<uuid>`
  - `apiVer: "1.0.4"`，`params.request = {"authCode": "<sid>", "appKey": "<HASS_352_IOT_APP_KEY>", "accountType": "OA_SESSION"}`
  - 签名：Aliyun CloudAPI `HmacSHA1`（`POST_BODY`，`Content-Type: application/octet-stream; charset=utf-8`，带 `Content-MD5`）
  - 返回：`iotToken`、`refreshToken`、`identityId`、`iotTokenExpire`、`refreshTokenExpire`
- 刷新：`POST https://api.link.aliyun.com/account/checkOrRefreshSession?x-ca-request-id=<uuid>`
  - `apiVer: "1.0.4"`，`params.request = {"refreshToken": "...", "identityId": "..."}`
- 后续设备调用（`/uc/listBindingByAccount`、`/thing/properties/get`、`/thing/properties/set`）：
  - `iotToken` 放在请求 JSON 的 `request.iotToken` 字段中（`IoTCredentialProviderImpl` 机制），而不是 HTTP `Authorization` 头。

## 阿里云 IoT API

### APK SDK 请求封装

APK 使用 `IoTRequestWrapper` 发送 JSON，而不是直接发送参数对象。请求结构为 `id`、`version`、`request.apiVer`（鉴权接口附带 `request.iotToken`）和 `params`。创建/刷新 IoT session 使用 API 版本 `1.0.4`（参数位于 `params.request` 下），绑定列表和设备属性接口使用 `1.0.2`。集成已按这个结构发送，并完成真实在线验证。

release 默认 API host：

```text
api.link.aliyun.com
```

请求形式：

```text
https://api.link.aliyun.com<path>
```

测试分支使用 `api-performance.aliplus.com`。本地保存的区域信息可以覆盖默认 host。

常用路径和参数：

| 路径 | 关键参数 |
|---|---|
| `/thing/productInfo/getByAppKey` | 无设备参数 |
| `/uc/listBindingByAccount` | `pageNo`, `pageSize` |
| `/thing/info/get` | `iotId` |
| `/thing/properties/get` | `iotId` |
| `/thing/properties/set` | `iotId`, `items` |
| `/thing/tsl/get` | `iotId`（`apiVer = "1.0.4"`，获取设备完整物模型：属性读写权限、上下限与枚举映射） |
| `/thing/service/invoke` | `iotId`, `identifier`, `args` |
| `/thing/events/get` | `iotId` |
| `/thing/extended/property/get` | `iotId`, `dataKey` |
| `/uc/setDeviceNickName` | `iotId`, `nickName` |
| `/uc/listBindingByDev` | `iotId`, `pageNo`, `pageSize` |
| `/uc/unbindAccountAndDev` | `iotId` |
| `/awss/token/user/bind` | `productKey`, `deviceName`, `token` |
| `/thing/allProductInfo/getByProductKey` | `productkey` |
| `/living/ota/firmware/file/get` | `iotId`, `moduleName` |

常用 API 版本为 `1.0.2`，产品信息接口使用 `1.1.3`，OTA 接口使用 `1.0.0`。

## MQTT 配置

### Broker

普通连接：

```text
ssl://${productKey}.iot-as-mqtt.cn-shanghai.aliyuncs.com:1883
```

`secureMode == 3` 时使用 `tcp://`。动态注册默认使用：

```text
ssl://${productKey}.iot-as-mqtt.cn-shanghai.aliyuncs.com:443
```

### CONNECT 用户名和密码

用户名：

```text
${deviceName}&${productKey}
```

普通密码使用 HMAC-SHA1：

```text
HMAC-SHA1(
  key = deviceSecret,
  message = "clientId" + clientId
          + "deviceName" + deviceName
          + "productKey" + productKey
)
```

结果转换为大写十六进制字符串。普通 clientId 模板：

```text
${clientId}|securemode=${secureMode},_v=${sdkVersion},lan=Android,os=${androidVersion},signmethod=hmacsha1${suffix},ext=1|
```

同时存在 `mqttUserName` 和 `mqttPassWord` 时直接使用它们和 `mqttClientId`。同时存在 `clientId` 和 `deviceToken` 时密码直接使用 `deviceToken`。

动态注册密码为：

```text
HMAC-SHA1(
  key = productSecret,
  message = "deviceName" + deviceName
          + "productKey" + productKey
          + "random" + random
)
```

### MQTT topic

MobileChannel 连接成功后自动订阅：

```text
#
```

SDK 补全后的 wire topic：

```text
/sys/${productKey}/${deviceName}/app/down/#
```

应用层常见逻辑 topic：

```text
/thing/properties
/thing/status
/thing/events
/_thing/event/notify
```

SDK 还定义 `/app/down/thing/service/invoke/reply`、`thing/wifi/connect/event/notify` 和 `thing/wifi/status/notify`。不要把 `/thing/properties` 直接当成 wire topic。APK 静态代码没有证明 352 业务主动传入了另一组固定订阅 topic。

## 设备型号配置

### 型号判断

```text
isAirProduct()        = deviceType != null
isAirAndLifeProduct() = deviceType、product_key、ble_pid 均非空
```

本地类型覆盖：

```text
Air_X83_PLUS -> local deviceType 7
G30_G45     -> local deviceType 10
```

其他设备使用服务端返回的 `deviceType`。

### ProductKey 映射

| 型号 | productKey | 显示名称 |
|---|---|---|
| X83 Plus | `a1TNKV3wr7I` | X83 Plus 空气净化器 |
| G30/G45 | `a1VJw1Oud8X` | G30/G45 |
| Y109 | `a1WBMd7RruJ` | Y109C/Y109 空气净化器 |
| X88 | `a1ZNpm4kF9H` | X88C/X88 空气净化器 |
| X63/X66 | `a1UZUJNPPSa` | X66C/X63C 空气净化器 |
| H301 | `a1eLtLlIKYR` | H301 加湿净化一体机 |
| H70 | `a13CscjWwrj` | H70 加湿器（目标湿度属性为 `SetHumidity`） |
| HA400 | `a16zslBlezp` | H400 加湿净化一体机 |
| H500 | `a1uIfk3g1ur` | H500 加湿净化一体机 |
| H520 | `a17OodM0CuL` | H520 加湿净化一体机 |
| X86Pro | 由 `product_name == "X86Pro"` 特判 | X86 Pro 空气净化器 |

### Home Assistant 设备字段

建议保存：

```yaml
product_key: "..."
device_name: "..."
iot_id: "..."
device_type: 7
product_name: "H520"
ble_pid: "..."
```

实体能力由阿里云物模型（`/thing/tsl/get`，`apiVer = "1.0.4"`）与运行时上报属性动态决定，适用于 352 全系加湿器、加湿净化一体机（如 H301）、空气净化器与净水器：

- **加湿器实体（`humidifier`）**：具备加湿能力的机型自动创建；动态解析目标湿度键名（`SetHumidity` / `targetHumidity` / `TargetHumidity` 等）、上下限与 `WorkMode` 枚举。
- **风速控制（`fan` + `number`）**：具备可写风速属性（`WindSpeed` / `windspeed` / `WindLevel` / `FanSpeed` 等）的机型同时创建风扇百分比控制实体（支持开关、风速百分比与模式）和风速档位滑块（直观设置档位数字），并按 TSL 档位范围或枚举自动适配。
- **功能开关（`switch`）**：动态匹配已知开关（`ScreenSwitch`、`ChildLockSwitch`、`AirDringMode`、`StandbySensorSwitch`、`SmartModeSwitch`、`IonsSwitch`、`PTC`、`HeatSwitch`、`SterilizeSwitch`、`VoiceSwitch`、`SleepMode` 等），并自动暴露 TSL 中其他可写布尔开关。
- **传感器（`sensor`）**：保留原有风速只读传感器，并按上报字段动态暴露 PM2.5、温湿度、空气质量、CO2、TVOC、甲醛、风量（`WindValue`）、剩余水量、滤芯寿命及净水器 TDS（`FinishedWaterTDS` / `RawWaterTDS`）。

## Home Assistant 实现建议

云轮询优先使用：

```text
状态：POST /thing/properties/get，参数 iotId
设置属性：POST /thing/properties/set，参数 iotId、items
调用服务：POST /thing/service/invoke，参数 iotId、identifier、args
```

工作区原型当前调用 `https://app.352air.com/api/device/info/<device_id>`。这个 URL 不是 APK 中旧设备 API 或阿里云 API 的主要入口。建议先根据设备字段选择旧链路或 IoT 链路。

MQTT 配置需要设备级 `productKey`、`deviceName`、`deviceSecret` 或 `deviceToken` 和 `clientId`。APK 签名证书不是 MQTT 凭据。

静态分析无法确定某个账号真实运行时的区域覆盖、动态 channelHost、设备凭据和最终 CONNECT 报文。
