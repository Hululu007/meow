# 网络出口（代理 / 安全 DNS / GitHub 加速）

> **状态：已实现（P0/P1/P3 已验收；P2 部分）**。2026-12-10 在 .76 MuMu TV（local/remote 双形态）与本机后端验收通过，记录见文末 §11。
> 不覆盖整机 TUN / VPN / DNS 分流——那是用户环境的职责。

## 0. 一句话

**代理属于后端，GitHub 加速属于前端，safeDns 只属于后端解析层；三者按链路各管一段，只有代理与 safeDns 互斥。**

## 1. 部署形态（先定这个）

| 形态 | 典型 | 后端在哪 | 代理配置存在哪 |
|---|---|---|---|
| **A 本机后端** | PC 桌面版（壳 + 内置 apiserver 同机）、开发 dev-serve | 本机 9979~9983 | 本机 data 目录 |
| **B 壳连外部后端** | TV remote / 手机 / iOS → NAS 或 Docker | 远端 | 远端后端 data 目录 |
| **D 纯后端** | Docker / 飞牛 fpk | 容器 / NAS | 容器 data 目录 |

### 1.1 TV 是双形态（终极验证载体）

| TV 形态 | 后端 | 数据目录 | jar 走哪个 OkHttp |
|---|---|---|---|
| `K_MODE=local` | 设备内 `GatewayServer`（**直接复用 `ApiServer` 源码**） | `filesDir/gateway` | TV app 的 `com.github.catvod.net.OkHttp`（挂 `OkProxySelector`） |
| `K_MODE=remote` | 远端后端 | 远端 data 目录 | 远端 JVM 的 `com.github.catvod.net.OkHttp`（宿主 stub） |

由此推出两条实现要求：

1. **TV local 的代理**要注入 TV app 的 `OkProxySelector`（`addAll`），因为 jar 链接的是 TV app 那份 OkHttp；`ApiServer` 自有请求走 shared 的 `Outbound`，自动生效。
2. **TV remote 不需要 TV 端改代理**——代理配在远端后端，P0 覆盖即可。

### 1.2 铁律：不存在"前端代理"

- 代理配置只存后端 `policy.json`；切换后端 = 切换代理配置。
- 设置页永远操作"当前连接的后端"：TV local 改设备本地、TV remote 改远端、Web 改远端——天然正确，UI 只需展示当前后端地址。
- 前端只存 `gitAccel`（更新加速），**不存代理密码**。

## 2. 出站链路归属

| # | 链路 | 执行端 | 控制机制 |
|---|---|---|---|
| 1 | 源站搜索/详情/解析 | 后端 | 代理 > safeDns > 直连 |
| 2 | 刮削（豆瓣）、海报 | 后端 | 同上 |
| 3 | jar/源包下载（`Jars`） | 后端 | 同上 |
| 4 | 转码探活、直播探活 | 后端 | 同上 |
| 5 | 弹幕抓取、`/api/proxy/stream`、`/api/proxy/image` | 后端 | 同上 |
| 6 | 缓存回源（`VideoCache`） | 后端 | 同上 |
| 7 | LLM 中转（`LlmRelay`） | 后端 | 同上（HTTP 代理可见明文，UI 提示） |
| 8 | 播放流（m3u8/分片） | **前端** | 直连；可选 `playViaProxy` 中转 |
| 9 | 更新/插件/fpk/配置导入（GitHub） | **前端** | git 加速候选 > 直连 |
| 10 | PC 安装包下载（curl.exe） | 桌面端 | git 加速（P2 补代理） |
| 11 | fpk 升级（meowd reqwest） | 后端侧 | git 加速 + 代理（P2） |
| 12 | 投屏 SOAP（`Cast`） | 后端 | **永远直连**（局域网） |
| 13 | 局域网扫描/设备访问 | 前后端 | **永远直连** |

## 3. 优先级（按链路唯一）

### 3.1 后端出站（链路 1~7）

```
① 局域网/本机/链路本地 → 直连（硬白名单）
② 显式代理（policy.proxy）→ HTTP / SOCKS5
③ safeDns → DoH 解析 + 直连 IP
④ 直连
```

- **② 与 ③ 互斥**：代理启用时 safeDns 自动让位（代理接管解析），UI 置灰并提示。
- **`forceDoh` 同样让位**：弹幕抓取那条 `openStream(..., forceDoh=true)` 在代理启用时不走 DoH。
- **hosts 表优先于代理**：`tableHostOverride` 是用户显式写的域名→IP 映射，代理只处理"没有 hosts 覆盖"的目标；否则 hosts 表会被代理悄悄废掉。
- **② 失败不自动降级直连**（默认），`fallbackDirect` 显式开关默认关，防真实 IP 泄露。实现方式：调用方捕获代理连接异常后，显式再发一次"无代理"请求，而不是在 `Outbound` 里偷偷重试。
- **① 永远优先**：`localhost` / `127.0.0.1` / `::1` / `192.168.*` / `10.*` / `172.16-31.*` / `169.254.*` / 本机网关（路由表动态读）。

### 3.2 前端更新下载（链路 9~11）

```
① git 加速候选（directFirst / 前缀 / 赢家记忆 / 冷却）
② 直连兜底
```

- 只对 GitHub 宿主，只覆盖 `appUpdate` / `pluginSource` / `fpk` / `configImport`。
- **不是代理**：不用于源站、不用于播放；与后端代理是叠加关系。

### 3.3 播放流（链路 8）

```
① 默认前端直连（不受后端代理影响）
② playViaProxy=true → /api/proxy/stream（受后端代理影响，带宽压后端）
```

## 4. 稳定性（10 条，全部可验收）

1. 热生效：`Outbound` 读 policy 带版本号（mtime+size），改配置下一次请求生效，不重启。
2. 超时分离：代理连接 8s（可配），目标读超时沿用 30s。
3. 不静默降级：代理失败报"代理不可用"，不悄悄直连。
4. 测试通过才保存：设置页"测试连接"成功才写 policy。
5. 局域网白名单：硬编码 + 本机网关动态加入；单测锁死。
6. 凭据安全：密码全程 scrub；policy.json 在 Unix 下 600。
7. 配置隔离：代理只存后端；前端不存密码；切后端重新拉取。
8. 失败三分类：代理不可用 / DNS 失败 / 目标不可达。
9. 零回归：不配 = 现状（现有冒烟全绿）。
10. 可观测：trace `via=direct|doh|http-proxy|socks5|git-accel`，诊断包可导出。

## 5. 安全（8 条，逐条落到现有门禁）

1. **SSRF 不被代理绕过**：`/api/proxy/stream`、`/api/proxy/image`、缓存回源的 `UrlSafety` 内网拦截**在选出口之前**判断；代理只改变"怎么连"，不改变"能不能连内网"。
2. **写门禁复用**：代理配置写在 `policy.json`，`/api/policy` 已在 `writeRequiresAuth` 与 `originAllowed`（CSRF）覆盖内，不新增匿名写入口。
3. **凭据**：代理 URL 的 `user:pass@` 不进日志/trace/诊断包；前端不持久化密码。
4. **fallback**：默认关，避免"代理挂了悄悄直连"暴露真实 IP。
5. **TLS 不降级**：代理不改变现有证书/主机名校验逻辑（safeDns 的 SNI 逻辑也不动）。
6. **LLM 提示**：`LlmRelay` 目标是 HTTP 时，HTTP 代理可见明文；HTTPS 是 CONNECT 隧道，不可见。设置页按"代理类型 + 目标协议"给一行提示，不夸大。
7. **容器地址**：Docker / fpk 里 `127.0.0.1` 指容器自身，UI 提示代理地址要填宿主机 IP 或 `host.docker.internal`。
8. **认证作用域**：HTTP 代理 Basic 与 SOCKS 用户名密码统一走 `Authenticator`，只在 `RequestorType.PROXY` 时返回凭据；不得影响目标站点的 401。

## 6. 无回归（逐条验收）

1. 不配代理、不开 safeDns：所有请求与当前逐字节一致（现有冒烟 + TV local/remote 各一遍）。
2. 只开 safeDns：行为与当前一致（DoH 解析 + SNI 保留域名）。
3. git 加速算法不改：候选顺序、冷却、竞速、赢家记忆全部保持。
4. TV local/remote 不配时：网关启动、搜索、播放与当前一致。
5. 局域网：LanScan、投屏、设备访问不受任何配置影响。
6. `/api/proxy/stream` 的 Range/Referer/UrlSafety 行为不变。
7. 现有 `policy.json` 字段读取不变（新增 `proxy` 是可选字段，缺省 = 不启用）。

## 7. 遗漏检查（出站点清单，按文件）

| 文件 | 处数 | 性质 | 接入 |
|---|---|---|---|
| `ApiServer.java` | 24 | openStream / proxy stream / image / 探活 / 弹幕 / 下载 | **逐处分类**：openStream/proxy/弹幕/下载走 `Outbound`；`/health` 探活、cast、egress 探活**保持直连** |
| `core/Scrape.java` | 4 | 豆瓣刮削 | `Outbound` |
| `core/Jars.java` | 1 | jar 下载 | `Outbound` |
| `core/Transcode.java` | 1 | 转码探活 | `Outbound` |
| `core/VideoCache.java` | 1 | 缓存回源 | `Outbound` |
| `sources/CmsSource.java` | 1 | 原生源 | `Outbound` |
| `routes/LlmRelay.java` | 1 | LLM 中转 | `Outbound`（UI 提示） |
| `core/Doh.java` | 1 | DoH 请求本身 | 代理启用时不调用（互斥） |
| `core/Cast.java` | 2 | 投屏 SOAP（局域网） | **直连，不改** |
| `com/github/catvod/net/OkHttp.java` | 1 | jar 请求（JVM） | 挂 `Outbound` selector |
| TV `com/github/catvod/net/OkHttp.java` | — | jar 请求（TV local） | 注入 `OkProxySelector.addAll` |

**TV local 注入细节**：
- `OkProxySelector.find()` 用 `Util.containOrMatch(host, pattern)` = `contains || matches`；`"*"` 不是合法正则 → **不能写 `*`**，用 `hosts: [""]`（`contains("")` 恒真）或 `".*"`。
- 注入时机：`GatewayServer.start()` 之后 + policy 写入后（`GatewayServer` 里已有的 policy 写入分支）；先 `clear()` 再 `addAll()`，避免重复累积。
- `OkProxySelector.select()` 对 `127.0.0.1` 恒直连，天然满足局域网白名单。

## 8. 实施分期（文件级）

### P0 后端出口层（2 天）

1. 新建 `core/Outbound.java`：读 `policy.proxy`，按 scheme 建 `java.net.Proxy`；SOCKS 用 `createUnresolved`；局域网白名单；版本号缓存。
2. `policy.json` 增加 `proxy{url,connectTimeoutMs,fallbackDirect}`，读写走 `handlePolicy()`。
3. `ApiServer.openStream()` 接入；代理启用时跳过 safeDns。
4. `Scrape.httpConnection()` 接入。
5. `com/github/catvod/net/OkHttp.java` 的 `getBuilder()` 挂 selector + authenticator。
6. `Jars` / `Transcode` / `VideoCache` / `CmsSource` / `LlmRelay` 接入。
7. 单测：scheme 分派、白名单、热生效、密码 scrub。

### P1 配置与可观测（1 天）

8. 设置页"网络"分组：代理输入 + 测试按钮 + 当前后端标识。
9. `POST /api/proxy/test`：出口 IP / 耗时 / 失败原因。
10. trace `via` + 诊断包导出。
11. 失败三分类文案。
12. 密码 scrub 接入。

### P2 播放 / 壳 / 容器（1.5 天）

13. `playViaProxy` 开关 + host 白名单。
14. PC `curl.exe --proxy`。
15. meowd 出站 `reqwest.proxy()`（与入站 `proxy.rs` 区分）。
16. 容器 `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` 注入。

### P3 TV（0.5~1 天，P0 完成后）

17. TV local 的 jar 请求注入，**拍板走 B（保守案）**：
    - **B（采用）保留 `OkProxySelector`**：`GatewayServer` 启动后与 policy 写入后 `clear()` + `addAll()`；`hosts: [""]` 通配（`"*"` 不是合法正则）。给 shared 加一个极薄的 policy 变更钩子（`savePolicy` 后回调），TV 的 `GatewayServer` 注册；JVM 端无人注册，零影响。理由：不动 Fongmi 的 `OkAuthenticator`/`OkProxySelector.Policy` 认证链，回归风险最低。
    - **A（后续可选收敛）统一 `Outbound`**：TV 的 `getBuilder()` 换成 `Outbound.selector()` + `Outbound.authenticator()`；热生效天然。风险：`OkAuthenticator` 依赖 `OkProxySelector.Policy`，替换后要实测 `authInterceptor` 不回归。
18. TV 设置页无需单独做——设置页是共用的，local 时改本地 policy，remote 时改远端 policy。
19. TV 端验收：local 配 `socks5://` 后搜索出口 IP 变化；remote 配在远端后端、TV 本地不配，搜索同样变化。

### P4 文档与验收（0.5 天）

20. 本文转正式文档；`site/docs/dev/index.md` 登记。
21. 验收矩阵脚本（形态 × 配置 × 链路）。

## 9. 验收矩阵

| 配置 \ 链路 | 搜索/解析 | 更新（GitHub） | 播放 | 局域网 |
|---|---|---|---|---|
| 不配 | 直连 | git 加速候选 | 直连 | 直连 |
| 只配代理 | 代理 | git 加速（叠加） | 直连（或中转=代理） | 直连 |
| 只开 safeDns | DoH+直连 | git 加速 | 直连 | 直连 |
| 代理+safeDns | 代理（safeDns 让位） | 同上 | 同上 | 直连 |
| 代理不可用 | 报"代理不可用" | 不受影响 | 不受影响 | 直连 |

形态覆盖：A（PC 桌面）、B（TV remote）、TV local、D（Docker）各跑一遍。
判据：出口 IP + trace `via` + 失败文案 + 现有冒烟全绿。

## 10. 拍板结论（2026-12-10）

1. **safeDns 让位**：代理启用时 safeDns 自动失效并置灰，不提供二选一。
2. **fallbackDirect**：默认关（代理失败不降级直连）。
3. **playViaProxy**：默认关（带宽成本），单独开关。
4. **TV 双形态**：local 走 P3-B（保留 `OkProxySelector` + policy 变更钩子），remote 零改动；TV 作为终极验证载体。

## 11. 验收记录（2026-12-10）

环境：本机后端（`--port=19850`）+ 本机测试代理（SOCKS5 17890 / HTTP CONNECT 17891）+ .76 MuMu TV。

### 11.1 后端出站

| 用例 | 结果 | 证据 |
|---|---|---|
| SOCKS5 代理 | ✅ | `POST /api/proxy/test` 返回 `proxyType=socks5, ok=true`；代理日志 `SOCKS5 CONNECT 140.143.177.206:443` |
| HTTP 代理 | ✅ | 同上 `proxyType=http`；日志 `HTTP CONNECT frodo.douban.com:443`（域名，代理解析） |
| 清空代理 | ✅ | 同一请求成功，代理日志无新增（直连） |
| 代理 + safeDns 同开 | ✅ | `policy` 同时有 `proxy` 与 `safeDns=true` 时，`openStream` 请求仍走代理（日志有 CONNECT），证明 DoH 分支被跳过 |
| 局域网白名单 | ✅ | 目标 `192.168.1.76:9977` 直连失败（Connection refused），代理日志无新增 |

### 11.2 TV 双形态

| 形态 | 操作 | 结果 |
|---|---|---|
| local | 安装 debug APK；写设备 `files/gateway/policy.json` 指向 `http://127.0.0.1:17891`；`adb reverse` 到主机代理；触发本地网关 `/api/Douban/category` | ✅ 数据返回；主机代理日志出现 `HTTP CONNECT img2.doubanio.com:443` |
| remote | `am start --es api http://192.168.1.2:19850`；prefs 确认 `api_mode=remote` | ✅ 首页正常加载（数据经主机后端）；主机后端代理已按 11.1 单独验证 |

### 11.3 已知限制（未做/待补）

1. **TV local 的 DoH 未让位**：`LocalDns` 按配置 `doh` 表工作，代理启用时仍会本地解析（SOCKS 下 CONNECT 带 IP）。功能不受影响（代理仍生效），但"解析交给代理"只在 JVM 后端 + HTTP 代理下成立。
2. **meowd 仅 HTTP 代理**：reqwest 未开 `socks` feature，SOCKS5 会 warn 后跳过。
3. **PC 安装包下载（curl.exe）未接代理**：P2 待做。
4. **trace `via` 字段未做**：目前只有 `/api/proxy/test` 能看出口，单条请求的 `via` 还没进 trace。
5. **播放中转（playViaProxy）未做**：播放流仍直连，这是设计边界，不是缺陷。
6. **单测未补**：本机验证用集成用例（代理日志）代替；`Outbound` 的 scheme 分派/白名单还没有 Java 单测。
