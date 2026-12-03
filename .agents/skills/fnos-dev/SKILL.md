---
name: fnos-dev
description: 飞牛 fnOS 应用开发、打包、签名、上架时使用。覆盖 fnpack、fpk、manifest、生命周期脚本、应用权限、资源、入口、统一网关、向导、依赖、运行时、appcenter-cli、开放 API（JS SDK / 后端 API）、开发者证书与签名。用户提到飞牛/fnOS/fpk/fnpack/应用上架/打包签名/开发者中心/统一网关时先读本技能。
---

# 飞牛 fnOS 应用开发

**官方文档是唯一真源**，本技能只做路由、速查和本仓库约定，不复制全文。
细节按需读 `references/`。

## 一、文档从哪取（按需拉，不要整包塞上下文）

| 用途 | 地址 |
|---|---|
| 全站索引（36 页，约 4KB） | `https://developer.fnnas.com/llms.txt` |
| 单页 markdown 原文 | `https://developer.fnnas.com/docs/<path>/index.md` |
| 开放 API 单页原文 | `https://developer.fnnas.com/api/<path>/index.md` |
| 全站正文快照（**172KB，会过期**） | `https://developer.fnnas.com/llms-full.txt` |

拉单页：

```bash
curl -sL https://developer.fnnas.com/docs/core-concepts/manifest/index.md
curl -sL https://developer.fnnas.com/api/calling/index.md
```

> `llms-full.txt` 只在需要跨页检索时整包拉；**不要把正文抄进仓库**，官方会更新。

## 二、文档路由表

| 主题 | 路径 |
|---|---|
| 准备工作 | `/docs/quick-started/prerequisites` |
| 创建应用 | `/docs/quick-started/create-application` |
| 测试应用 | `/docs/quick-started/test-application` |
| **应用签名** | `/docs/quick-started/app-signing` |
| **上架应用** | `/docs/quick-started/publish-application` |
| 应用框架 / 目录 / 生命周期 | `/docs/core-concepts/framework` |
| **Manifest 字段** | `/docs/core-concepts/manifest` |
| 环境变量 | `/docs/core-concepts/environment-variables` |
| 应用权限（run-as / join-groups） | `/docs/core-concepts/privilege` |
| 应用资源（data-share / usr-local-linker / docker） | `/docs/core-concepts/resource` |
| 应用入口（桌面图标 / 文件打开方式） | `/docs/core-concepts/app-entry` |
| **统一网关**（`/app/{appname}` + Unix Socket） | `/docs/core-concepts/gateway-registration` |
| 用户向导（install/upgrade/uninstall/config） | `/docs/core-concepts/wizard` |
| 应用依赖 | `/docs/core-concepts/dependency` |
| 中间件（redis/minio/rabbitmq） | `/docs/core-concepts/middleware` |
| 运行时（python312/nodejs_v22/java-21-openjdk） | `/docs/core-concepts/runtime` |
| 图标 | `/docs/core-concepts/icon` |
| Native 案例 | `/docs/examples/native` |
| Docker 案例 | `/docs/examples/docker` |
| **fnpack** | `/docs/cli/fnpack` |
| **appcenter-cli** | `/docs/cli/appcentercli` |
| 开放 API 总览 | `/api/overview` |
| **调用方式 / API Scope** | `/api/calling` |
| 平台配置 | `/api/platform-config` |
| 授权总览 | `/api/authorization/overview` |
| 共享授权 | `/api/authorization/shared-access` |
| 用户授权 | `/api/authorization/user-access` |
| 文件权限检查 | `/api/authorization/file-acl` |
| 路径转换 | `/api/authorization/path-convert` |
| 页面路由 | `/api/page/routing` |
| 页面交互 | `/api/page/ui` |
| 错误码 | `/api/error-codes` |

## 三、本仓库 fpk 事实（改之前先看这里）

| 项 | 值 / 位置 |
|---|---|
| 打包入口 | `client/apps/fnos/build-fpk.sh`（`fnpack build` 在 `:295`） |
| fpk 源目录 | `client/apps/fnos/fpk/`（`manifest` / `cmd/` / `config/` / `wizard/` / `app/` / 图标） |
| CI 工作流 | `.github/workflows/fpk.yml` |
| fnpack 版本 | **1.2.3 钉死**：`fpk.yml:281` 缓存路径、`:282` 缓存 key、`:290` 下载 URL |
| 构建环境 | `ubuntu-latest`，x86 / arm 双矩阵腿 |
| 产物名 | `MeowTV_01_fnos_<arch>_<ver>.fpk`（CI 改名；脚本内部仍输出 `meow_<ver>_<arch>.fpk`） |
| manifest 版本 | 构建时由 `VERSION` 覆盖；仓库里的 `client/apps/fnos/fpk/manifest` 也要同步 |
| desc 长度闸门 | 源行 **< 575 字节**（`build-fpk.sh:114-121`，基于 1.2.3 的 600 字节折行实测） |
| 包体绊线 | 默认 45MiB（`build-fpk.sh` 的 `FPK_MAX_MIB`） |
| 发布链 | tag → 构建 → draft Release → 人工 Publish → 写 FnDepot `fnpack.json` + `fpk-updates` 分支 |

**本仓库特有约束**：

- `build-fpk.sh` 拿不到 fnpack 时会退化成 `tar` 手工打包（`:298-303`），只警告不中断。
  日志里出现 `::warning::` 就要当心。
- fpk 的 web base 与网关前缀**必须等于 `/app/{appname}`**（构建参数 `VITE_API_BASE`/`--base` 用 `/app/com.meow.player`；meowd 的网关前缀运行时从 `TRIM_APPNAME` 推导，写死会被系统忽略 → 网关入口 404）。
- 双架构是硬条件；只有 x86 的索引比没有索引更糟。
- 版本号不手改，走 `deploy/scripts/bump-version.ps1`。

## 四、签名（当前重点，1.2.3 → 1.3.3）

**事实**：

- **1.2.3 没有 `cert` 命令**，`build` 也没有 `--nosign/--key/--cert`。
- **签名是 1.3.3 引入的**（官方更新日志 2026-11-19）。
- `fnpack build` 在 1.3.3 下**默认签名**；`--nosign` 只用于本地调试，不能上架。
- 上架硬要求：缺少可信签名、证书无效/已注销、证书不属于当前开发者，**安装包处理直接失败**。

**证书流程（人工一次性）**：

1. `openssl req -new -newkey rsa:2048 -nodes -keyout developer.key -out developer.csr -subj "/CN=fnOS Development/O=fnOS/OU=P1"`
2. 开发者中心上传 **CSR**，平台签发，下载 `developer.crt`。
3. `fnpack cert import -key ./developer.key -crt ./developer.crt`
4. `fnpack cert status`
5. `fnpack build`

**红线**：

- `developer.key` **不进仓库、不进 `.fpk`、不上传**；只进 GitHub Secrets。
- 一个开发者同时最多一张有效证书；x86/arm 两腿共用同一套 key/crt。
- 修改包内容后必须重新签名打包。

## 五、实测坑（2026-12-03 实测，别再踩）

1. **1.3.3 Windows 版打包失败**：`.meow.fpk-*` 写入后 `sync` 报 `Access is denied`；同环境 1.2.3 成功。CI 是 Ubuntu，不受影响；**本地 Windows 暂时继续用 1.2.3**。
2. **1.3.3 失败时退出码仍是 0**：不能只靠 exit code 判成败，必须断言 `.fpk` 文件存在。
3. **1.3.3 的 manifest 折行/对齐行为未实测**：575 字节闸门基于 1.2.3，升级后要在 Linux 复验。
4. **未导入证书时 `fnpack build` 的行为未实测**（报错还是产无签名包），CI 改造时要显式处理。
5. **FnDepot 自建源/手动安装是否强制签名**：官方只写「可能无法通过安全校验」，没有明说，需真机验证。

## 六、任务 → 该看哪

| 任务 | 先看 |
|---|---|
| 新建应用 / 最小结构 | `references/platform.md` + 官方 `create-application` |
| 改 manifest 字段 | `references/platform.md` 的「Manifest」 |
| 写生命周期脚本 | `references/platform.md` 的「生命周期」 |
| 配权限 / 资源 / 入口 / 网关 | `references/platform.md` 对应节 |
| 打包 / 签名 / 上架 | `references/packaging.md` |
| 接开放 API（JS SDK / 后端） | `references/api.md` |
| 改本仓库 fpk CI | 本文件 §三、§四 + `deploy/README.md` |

## 七、禁止

- 不要把 `llms-full.txt` 或官方正文抄进仓库（会过期、会漂移）。
- 不要手改版本号（走 `bump-version.ps1`）。
- 不要提交 `developer.key`、真实源包、keystore。
- 不要在 Windows 上用 1.3.3 打 fpk（已知失败）。
