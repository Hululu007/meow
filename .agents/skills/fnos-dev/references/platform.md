# 飞牛 fnOS 应用结构与平台配置速查

来源：`https://developer.fnnas.com/docs/core-concepts/*`。只保留高频字段与判据，
完整说明拉对应单页。

## 1. 应用包结构（打包前）

```text
myapp/
├── manifest              # 必需，无扩展名
├── ICON.PNG              # 64x64
├── ICON_256.PNG          # 256x256
├── app/                  # 应用文件（ui/、docker/ 等）
│   └── ui/
│       ├── config        # 应用入口（desktop_uidir=ui 时）
│       └── images/
├── cmd/                  # 生命周期脚本
│   ├── install_init / install_callback
│   ├── main
│   ├── upgrade_init / upgrade_callback
│   ├── uninstall_init / uninstall_callback
│   └── config_init / config_callback
├── config/
│   ├── privilege         # 运行身份
│   └── resource          # 资源 / API Scope / docker
└── wizard/
    ├── install / upgrade / uninstall / config
```

安装后落到 `/var/apps/{appname}`，含 `target`（程序）、`etc`（配置）、`var`（运行数据）、
`tmp`、`home`、`shares`、`meta`。**脚本里用 `TRIM_*` 环境变量，不要硬编码路径。**

## 2. Manifest 字段

| 字段 | 说明 |
|---|---|
| `appname` | 应用唯一标识 |
| `version` | 版本，如 `1.0.0` / `2.1.3-beta` |
| `display_name` | 应用中心显示名 |
| `desc` | 描述，可含 HTML |
| `source` | 第三方填 `thirdparty` |
| `platform` | `x86` / `arm` / `all`（`all` 仅当包内无架构相关二进制） |
| `maintainer` / `maintainer_url` | 开发者 |
| `distributor` / `distributor_url` | 发布者（与开发者不同时填） |
| `os_min_version` / `os_max_version` | 兼容范围；多端口/向导端口需 `>=1.2.1200` |
| `ctl_stop` | `true` 显示启停；静态应用可 `false` |
| `install_type` | 空=用户选位置；`root`=系统分区 |
| `install_dep_apps` | 依赖，`:` 分隔，`>` 声明最低版本，如 `database>2.2.2:cache` |
| `desktop_uidir` | UI 目录，默认 `ui` |
| `desktop_applaunchname` | 多入口时指定应用卡片打开的入口 ID |
| `service_port` | 服务端口；多端口逗号分隔；可写 `${wizard_port}` |
| `checkport` | 启动前查端口，默认 `true` |
| `disable_authorization_path` | `true` 隐藏授权目录设置（仅不需要文件访问时） |
| `changelog` | 更新说明（应用中心更新弹框读它） |
| `micro_app` | 用 JS SDK 时必须 `true` |

最小示例：

```ini
appname=HelloFnos
version=1.0.0
display_name=Hello fnOS
desc=一个最小的飞牛 fnOS 应用。
source=thirdparty
platform=all
maintainer=Example Team
maintainer_url=https://example.com
os_min_version=1.2.0
desktop_uidir=ui
desktop_applaunchname=HelloFnos.Application
ctl_stop=false
checkport=false
```

## 3. 环境变量（脚本里直接用）

| 类别 | 变量 |
|---|---|
| 应用信息 | `TRIM_APPNAME` `TRIM_APPVER` `TRIM_OLD_APPVER` `TRIM_APP_STATUS` |
| 路径 | `TRIM_APPDEST` `TRIM_PKGETC` `TRIM_PKGVAR` `TRIM_PKGTMP` `TRIM_PKGHOME` `TRIM_PKGMETA` `TRIM_APPDEST_VOL` |
| 用户 | `TRIM_USERNAME` `TRIM_GROUPNAME` `TRIM_UID` `TRIM_GID`；运行脚本的 `TRIM_RUN_USERNAME` 等 |
| 网络/资源 | `TRIM_SERVICE_PORT` `TRIM_DATA_SHARE_PATHS` `TRIM_DATA_ACCESSIBLE_PATHS` |
| 认证 | `TRIM_API_TOKEN`（调开放 API 用） |
| 日志 | `TRIM_TEMP_LOGFILE`（脚本失败前写用户可见错误） |
| 系统 | `TRIM_SYS_VERSION*` `TRIM_SYS_ARCH` `TRIM_SYS_LANGUAGE` `TRIM_SYS_TIMEZONE` |
| 向导值 | 字段名原样成为环境变量（如 `wizard_port`），**不要用 `TRIM_` 前缀** |

## 4. 生命周期脚本

| 脚本 | 时机 |
|---|---|
| `install_init` / `install_callback` | 安装文件应用前 / 后 |
| `main` | 处理 `start` / `stop` / `status` |
| `upgrade_init` / `upgrade_callback` | 升级前 / 后 |
| `uninstall_init` / `uninstall_callback` | 卸载前 / 清理后 |
| `config_init` / `config_callback` | 配置变更前 / 后 |

`main` 退出码：`0` 成功/运行中，`1` 失败，`3` 未运行。

```bash
#!/bin/bash
case "$1" in
  start)  # 启动服务
    exit 0 ;;
  stop)   # 停止服务
    exit 0 ;;
  status)
    pgrep -f "myapp.*$TRIM_SERVICE_PORT" >/dev/null && exit 0 || exit 3 ;;
  *) exit 1 ;;
esac
```

脚本应可重复执行；失败前把清晰错误写入 `TRIM_TEMP_LOGFILE`。

## 5. 权限 `config/privilege`

默认最小权限：

```json
{
  "defaults": { "run-as": "package" },
  "username": "myapp_user",
  "groupname": "myapp_group"
}
```

- `run-as=package`：专用应用用户（推荐）。
- `join-groups`：需要 `video` / `render` 等系统组时加，如 `["video","render"]`。
- `run-as=root`：仅生命周期脚本确需特权时用；长期服务应 `runuser -u "$TRIM_USERNAME" -- ...` 降权。

## 6. 资源 `config/resource`

共享目录：

```json
{
  "data-share": {
    "shares": [{ "name": "myapp/documents" }]
  }
}
```

系统链接：

```json
{
  "usr-local-linker": {
    "bin": ["bin/myapp-cli"],
    "lib": ["lib/mylib.so"],
    "etc": ["etc/myapp.conf"]
  }
}
```

Docker：

```json
{
  "docker-project": {
    "projects": [{ "name": "myapp-stack", "path": "docker" }]
  }
}
```

API Scope 也写在这里：

```json
{ "api-scope": ["trim.file.userAccess", "trim.file.userAcl"] }
```

## 7. 应用入口 `app/ui/config`

```json
{
  ".url": {
    "myapp.main": {
      "title": "My App",
      "icon": "images/icon_{0}.png",
      "type": "iframe",
      "protocol": "http",
      "port": "8080",
      "url": "/",
      "allUsers": true
    }
  }
}
```

- `type`：`iframe`（桌面窗口内）/ `url`（浏览器/外部视图）。
- 文件打开方式：加 `fileTypes` + `noDisplay: true`；宿主会追加 `?path=...`。
- 仅管理员：`allUsers=false` + `control.accessPerm=readonly`。
- `feature.app`（飞牛 App 1.36.0+）：导航栏/状态栏/背景色/屏幕方向/桌面模式。

## 8. 统一网关

入口里用 `gatewayPrefix` + `gatewaySocket`：

```json
{
  ".url": {
    "myapp.main": {
      "title": "My App",
      "icon": "images/icon_{0}.png",
      "type": "iframe",
      "protocol": "",
      "gatewayPrefix": "/app/myapp",
      "gatewaySocket": "app.sock",
      "url": "/app/myapp",
      "allUsers": true
    }
  }
}
```

- 访问地址 `/app/{appname}`，请求转发到 `target/app.sock`（Unix Socket）。
- 网关校验登录态，转发 Header：`X-Trim-Userid` / `X-Trim-Isadmin` / `X-Trim-Username`。
- 网关只管登录，不管业务权限；路径要防 `..`，只开放预期目录。
- WebSocket 放在稳定子路径（如 `/app/myapp/ws`）。

## 9. 向导 `wizard/*`

JSON 数组，每项 `{ stepTitle, items: [...] }`。字段类型：`text` `password` `radio`
`checkbox` `select` `switch` `tips`。校验 `rules`：`required` / `min` / `max` / `len` / `pattern`。

```json
[
  {
    "stepTitle": "Setup",
    "items": [
      { "type": "text", "field": "wizard_port", "label": "Port",
        "rules": [{ "required": true, "message": "Enter a port" },
                  { "pattern": "^[0-9]+$", "message": "Numbers only" }] }
    ]
  }
]
```

- 字段名 = 环境变量名；自定义字段用 `wizard_` 前缀，**不要用 `TRIM_`**。
- 密钥用 `password`，不要写日志。

## 10. 依赖与运行时

- 依赖：`install_dep_apps=database>2.2.2:cache`；**从右到左安装**；不递归解析嵌套依赖。
- 运行时包：`python312` / `nodejs_v22` / `java-21-openjdk`。
- 用之前把运行时 `bin` 加进 `PATH`：
  `export PATH=/var/apps/java-21-openjdk/target/bin:$PATH`。

## 11. 图标

- 根目录必须有 `ICON.PNG`（64x64）和 `ICON_256.PNG`（256x256）。
- PNG/JPG、sRGB、≤1024KB、正方形、**圆角矩形主体**（不要直角满铺）。
- 入口图标放 `app/ui/images/icon_{0}.png`，`{0}` 由系统替换为尺寸。
