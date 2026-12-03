# 飞牛开放 API 速查（JS SDK / 后端 API）

来源：`/api/calling`、`/api/authorization/*`、`/api/page/*`、`/api/error-codes`。

## 1. 前置：API Scope

在 `config/resource` 声明，**只声明实际用到的**：

```json
{ "api-scope": ["trim.file.userAccess", "trim.file.userAcl"] }
```

| 能力 | Scope |
|---|---|
| 应用共享授权 | `trim.file.sharedAccess` |
| 用户个人授权 | `trim.file.userAccess` |
| 文件权限检查 | `trim.file.userAcl` |
| 路径转换 | `trim.file.path` |
| 平台配置读取 | `trim.system.getPlatformConfig` |

用 JS SDK 还必须在 `manifest` 声明 `micro_app=true`。

## 2. 前端 JS SDK

```bash
npm install @trimjs/web-app
```

```js
const sdk = new TrimApp()
const config = await sdk.getPlatformConfig()
```

环境判断：

| 属性 | 含义 |
|---|---|
| `sdk.isWeb` | 是否 Web 运行时（移动 App 内嵌通常 `false`） |
| `sdk.isStandaloneWeb` | 是否独立浏览器页（无宿主注入） |

- `isStandaloneWeb=false`：直接 `pickSharedFile` / `pickUserFile`。
- `isStandaloneWeb=true`：`openAppAuth(...)` + `redirectUri` 回调。
- `$on`（监听主题/语言）只在 `isWeb === true && isStandaloneWeb === false` 可用。

授权示例：

```js
const authState = createAuthState()
if (sdk.isStandaloneWeb) {
  await sdk.openAppAuth('pickUserFile', {
    appName: 'your-app',
    directory: true,
    redirectUri: '/app/your-app/callback.html',
    state: authState
  }, { target: '_blank', features: 'width=750,height=630' })
} else {
  await sdk.pickUserFile({ directory: true })
}
```

## 3. 授权模型

- 应用服务以**独立应用用户**运行，访问用户文件前需要系统给该用户写 ACL。
- 两种授权：
  - **应用共享授权**（`sharedAccess`）：管理员配固定目录，不按用户区分。
  - **用户个人授权**（`userAccess`）：当前用户选目录/文件，按用户区分。
- 选择器调用**直接返回本次授权结果**；后端查询用于刷新/重启后同步。
- **拿到授权路径不等于绕过当前用户权限**，返回内容前仍要按用户权限判断。

## 4. 页面路由（JS SDK，无 Scope）

| 方法 | 作用 |
|---|---|
| `openFile(path)` | 用系统方式打开文件 |
| `showFileDetails(paths, options?)` | 打开文件详情/权限页 |
| `openFileManager(path)` | 打开文件管理器并定位 |
| `openAppSetting()` | 打开当前应用设置页 |
| `openURL(url, target?, features?)` | 打开外部地址 |

系统 `1.2.0401+`、App `1.34.0+`。打开前确保路径在授权范围内。

## 5. 后端 API

后端用 `TRIM_API_TOKEN` 认证。已确认能力：

- `trim.file.checkUserACL`：检查用户对路径的读/写/删除权限。
- `trim.file.convertPath`：`/vol1/...` 内部路径转展示路径。
- 平台配置：读系统语言、版本。

请求/响应结构见 `/api/calling`，具体字段按功能页拉原文。

## 6. 错误码

`code == 0` 成功；非 0 失败。后端还要看 HTTP 状态码。

| code | 含义 | 处理 |
|---|---|---|
| `1000000` | 服务/内部异常 | 刷新后重试 |
| `1000001` | 登录/认证失败 | 重新登录 |
| `1000002` | 管理员权限或 Scope 不足 | 检查 `api-scope` |
| `1000030` | 请求不合法/路径不支持 | 检查参数与路径 |
| `1000300` | 未找到已安装应用 | 确认已安装且运行 |
| `1000701` | 路径不存在 | 让用户重选 |
| `1003103` | 应用权限校验失败 | 重装应用 |
| `1003201` | 管理员关闭了普通用户授权 | 仅管理员可操作 |

后端：

| HTTP | code | msg | 处理 |
|---|---|---|---|
| 200/400 | `200001` | Invalid Params | 检查 JSON/字段类型 |
| 401 | `200004` | Unauthorized | 检查 token |
| 403 | `200003` | Forbidden | 检查 Scope 与 token |
| 404 | `200005` | Not Found | 检查 `req` / 系统版本 |
| 200/500 | `200006` | Internal Error | 业务内部错误 |

普通用户调共享授权可能返回 `code:1` + `"仅管理员可进行此操作"`，或回调
`status:"error"` + `error:"access_denied"`。
