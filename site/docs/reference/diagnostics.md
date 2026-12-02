# 诊断手册

[常见问题](/guide/faq) 是按症状查的，这一页是按**证据**查的：日志在哪、健康接口怎么看、错误类型分别意味着什么。

## 第一步：确认后端活着

```bash
# Web / 远程后端
curl -s http://127.0.0.1:30011/api/health | jq

# PC 后端（端口可能顺延）
curl -s http://127.0.0.1:9979/api/health
```

返回示例：

```json
{
  "ok": true,
  "version": "<实际版本>",
  "sites": 56,
  "ext": 12,
  "spiderJar": true,
  "configLoaded": true,
  "nativeSources": 1,
  "capabilities": ["danmaku", "search", "proxy", "webdav", "dns", "state", "parse"],
  "danmakuApi": "builtin",
  "authRequired": true,
  "authSource": "env",
  "disabled": []
}
```

| 字段 | 怎么看 |
|---|---|
| `ok` | 服务活着 **且**（spider jar 已加载 **或** 有原生源）**且** 站点表非空 |
| `version` | 实际运行版本；以它为准，不要对照文档里的示例值 |
| `sites` | 站点总数；比预期少说明导入不全 |
| `ext` | 带 `ext` 的站点数；jar 站能否工作的关键 |
| `spiderJar` | 公开壳正常是 `false`，导入源包后应为 `true` |
| `configLoaded` | 配置是否加载 |
| `nativeSources` | 原生源数量（豆瓣等），没有 jar 也能靠它出内容 |
| `danmakuApi` | `builtin` 表示只用内置直连，`configured` 表示接了外部弹幕服务 |
| `capabilities` | 前端据此显示/隐藏功能；缺 `webdav` 说明后端不支持片库 |
| `authRequired` | 是否开启写鉴权（设了令牌即 `true`） |
| `authSource` | 鉴权来源：`none` = 未设令牌，`env` = 环境变量 `MEOW_AUTH_TOKEN`，`policy` = 策略文件；容器改完令牌用它确认生效没 |
| `disabled` | 被手动停用的站点 key 数组 |

::: tip `ok:false` 不等于进程没起来
后端活着但没配置时 `ok` 也是 `false`。区分方法：`version` 有值说明进程在，
`sites:0` 说明只是没导入配置。
:::

## 日志在哪

| 端 | 怎么拿 |
|---|---|
| **Web / Docker** | `docker compose logs -f apiserver`（加 `--tail 200`） |
| **PC / macOS** | 插件详情里的日志；或 `%APPDATA%\com.meow.player\`（macOS 为 `~/Library/Application Support/com.meow.player/`）下的日志文件 |
| **TV** | 设置 → 远程调试；或 `adb logcat --pid=$(adb shell pidof com.meow.tv)` |
| **fnOS** | 应用中心 → 猫窝 → 日志 |

面板里是 2000 条环形缓冲，重启就清空；落盘文件在 `data/logs/backend.log`（2 MB 轮转，留 2 份），重启后的现场去文件里看。

## 链路与体检（1.3.5 / 1.3.8）

除了日志，还有按证据查的两条路：

- **链路 trace**：一次用户动作（搜索 → 源 → 线路 → 解析 → 拉流）的完整树，失败全留、成功采样。
  AI 助手能读到它，识别「后端不可达」等故障并给出建议。
- **体检与动作**：`meow_doctor` 一次给出后端可达 / 请求池 / 搜索池 / 内存 / 源健康 / 脚本运行时 / 转码 / 弹幕能力 / 日志 / 链路的 pass/fail；
  `meow_logs` 按级别 / 模块 / 时间窗查日志；`meow_trace` 查链路；`meow_act` 执行可逆动作（危险动作需确认）。
  通过 MCP 或设置页的 AI 助手调用，详见 [脚本与 AI 操作](/guide/automation)。

## 播放错误分八类

客户端会把播放失败归类，不同类的处理方式完全不同：

| 类型 | 含义 | 该做什么 |
|---|---|---|
| `media` | 解码/容器不支持 | **转码**或换画质，换线没用 |
| `src` | 地址本身不是媒体（解析器给错） | 换解析器或换源 |
| `fake` | 源站把分片换成了图片（伪流） | 换源 |
| `network` | 清单/分片网络错误、重试耗尽 | **换线** |
| `timeout` | 起播看门狗超时（连清单都没拿到） | 换线 |
| `stall` | 清单能开、分片全失败（假死） | 换线 |
| `http` | 源站 4xx（403/404/410） | 换线 |
| `unknown` | 未归类 | 看日志 |

判断逻辑写死了：**只有 `media` / `src` / `fake` 才值得转码**，其余先换线。
否则一次网络抖动会白等 90 秒转码。

播放失败页会显示两级原因：

- **播放错误**：真实终止原因
- **换线错误**：换线过程中失败的原因

两者不要混着看。

## 站点健康

设置 → 站点管理里有每个站点的状态，可按 **全部 / 已跳过 / 失效 / 待配置 / 已停用 / 正常** 筛选，明细里还有「未探测」「反复失败」等文案：

| 状态 | 含义 |
|---|---|
| 正常 | 最近一次探测通过 |
| 已跳过 / 失效 | 累计失败被跳过 |
| 待配置 | 缺运行时，或 `ext` 为空 |
| 已停用 | 手动关掉，不参与搜索 |
| 反复失败 | 连续失败但仍参与搜索（**不算不可用**） |

批量排查顺序：先看 `ok`，再看站点健康，最后才看单个片。

## 自查命令

```bash
# 端口谁在听
netstat -ano | findstr :9979      # Windows
ss -lntp | grep 9979              # Linux

# 容器网络是否互通（web 能不能解析到 apiserver）
docker compose exec web getent hosts apiserver
docker compose exec apiserver curl -s localhost:9979/api/health

# 源包 jar 是否可下载
curl -I "<spider 里的地址去掉 ;md5;>"
```

## 提 Issue 要带什么

按价值排序：

1. **版本号与端**（设置页底部）
2. **`/api/health` 的完整返回**（脱敏后）
3. **复现步骤**：从哪个页面、点了什么
4. **错误类型**（`media` / `network` / …）与错误原文
5. **日志片段**：`error` 级别的 10–30 行
6. 源包形态（jar / drpy / CMS），**不要贴真实域名与 token**

::: warning 不要上传源包
源包可能涉及第三方授权，贴出来既帮不上排查，也有合规风险。
报错文本 + 结构信息就够了。
:::

## 相关

- 按症状排查：[常见问题](/guide/faq)
- 确认当前版本 / 下载资产：[下载与版本](/reference/downloads)
- 是否新版已修：[更新日志](/reference/changelog)
- 边界与已知缺陷：[已知限制](/reference/limits)
- 后端接口与错误码：开发文档 [接口契约](/dev/api-contract)
