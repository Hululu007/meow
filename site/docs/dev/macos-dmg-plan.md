# macOS 桌面端（dmg）落地：VM x86_64 全链路 + arm64 融入（设计稿）

> 状态：**设计稿，未实施**。用户确认后再按 §六 编号点单执行。
>
> 目标：先用现有 Intel macOS 虚拟机（Reims-Go + macOS 26）把 **x86_64 的 app + dmg
> 构建、安装、运行验证**整条链路打通；再把 arm64 / universal / 签名公证 / CI 并入。
>
> 本文只写与 Windows 包**不同**的部分；通用契约（插件清单、`packages.json`、
> 更新检查）见 [插件系统](./plugin-system.md) 与 [构建与发版](./build-release.md)。

---

## 零、结论先行

| 能力 | VM（Intel macOS） | 正式发布 |
|---|---|---|
| x86_64 app + dmg 构建 | ✅ 可做 | — |
| ad-hoc 签名 | ✅ 可做 | — |
| 本机安装 / 首启 / 插件 / 权限验证 | ✅ 可做 | — |
| arm64 原生二进制 | ❌ 交叉编不出依赖 | 需 Apple Silicon 或 CI |
| universal 合并 | ❌ 缺 arm64 依赖 | 两套产物 lipo 合并 |
| 公证（notarize） | ❌ 需 $99 账号 | Developer ID + notarytool |
| Apple Silicon 用户行为 | ❌ 验不到 | 真机 / CI |

**关键前提（实测）**：这台 VM 目前**只有 Xcode 26.6**，
`node / pnpm / rustc / cargo` 全部 `MISSING`（2026-12-01 实测）。
§2.1 的工具链安装是 P0 第一步。

**仓库现状（实测）**：

| 项 | 现状 |
|---|---|
| `tauri.conf.json` | `bundle.targets = ["nsis"]`（只有 Windows 安装器）；`frontendDist = ../../web/dist`（可直接复用 web 产物） |
| 图标 | 只有 `32x32.png / 128x128.png / icon.ico`，**缺 `.icns`** |
| 平台耦合 | `cfg(windows)` 出现在 `proc.rs`、`lib.rs`、`appupdate.rs`、`single_instance.rs`、`plugins.rs` 五个文件 |
| 插件清单 | `exec: "jre/bin/java"`，`args` 用 `-cp "apiserver.jar;dist/spider.jar"`——**`;` 是 Windows classpath 分隔符，macOS 要 `:`** |
| jre 组装 | `server/build-plugin.ps1` 用 `jlink --compress=2` 产 ~45MB 运行时，是 PowerShell 脚本 |
| CI | 没有任何 macOS 工作流（`.github/workflows/` 无 `*mac*`） |
| 构建单元 | `deploy/units.json` 的 `chains.pc` 只指向 `build-gnu.ps1`（Windows GNU 工具链） |

---

## 一、P0：VM 内 x86_64 全链路

### 1.1 工具链安装（VM 内，一次）

```sh
# 1) Xcode 命令行工具（已有 Xcode 26.6，只需确认路径）
sudo xcode-select -s /Applications/Xcode.app
xcodebuild -version

# 2) Rust（默认 host 就是 x86_64-apple-darwin，不需要额外 target）
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
. "$HOME/.cargo/env"
rustc -V && cargo -V

# 3) Node 22 + pnpm 11（前端构建 + Tauri CLI）
#    用 nvm 或官方 pkg 均可；装完确认 node -v / pnpm -v
npm i -g pnpm@11
pnpm -v

# 4) Tauri CLI（项目内通常已有 devDependency，不装全局也可）
cd ~/meow/client && pnpm install
```

**验收**：`rustc -V`、`node -v`（22.x）、`pnpm -v`（11.x）、`xcodebuild -version` 四条都有输出。

### 1.2 代码改造清单（按文件，全部未动）

> 原则：**只加 cfg 分支，不删 Windows 路径**。Windows 分支行为必须与现在完全一致。

| 文件 | 现状 | 需要的改动 |
|---|---|---|
| `src-tauri/tauri.conf.json` | `targets: ["nsis"]`、icon 无 icns | 不改 `targets`（用 `--bundles app,dmg` 覆盖）；`pnpm tauri icon` 生成 `icons/icon.icns` 并加进 `bundle.icon` |
| `src-tauri/Cargo.toml` | `[target.'cfg(windows)'.dependencies] windows-sys` | 追加 `[target.'cfg(target_os = "macos")'.dependencies]`（先留空，按需加 `objc2`/`core-foundation`） |
| `src-tauri/src/single_instance.rs` | Win32 互斥量 + `AllowSetForegroundWindow` | macOS 用 `tauri-plugin-single-instance`（官方跨平台）或 `NSRunningApplication` 唤前台；**推荐换官方插件，删掉自研 Win32 实现只在 windows cfg 下保留** |
| `src-tauri/src/proc.rs` | Job Object 保证 sidecar 随主进程退出 | macOS 用 `kqueue`/`NOTE_EXIT` 或直接依赖 Tauri 的 `RunEvent::Exit`；**首版可接受"异常退出残留子进程"**，但要写进已知限制 |
| `src-tauri/src/plugins.rs` | `exec` 相对路径 + `-cp "a;b"` + `.exe` 后缀假设 | ① 路径分隔符：把清单里的 `;` 在非 Windows 下替换为 `:`；② `execFallback` 里 `java` 在 mac 上就是 `java`（PATH），不变；③ 可执行位：`chmod +x`（dmg 打包时保证） |
| `src-tauri/src/lib.rs` | 窗口无边框 + Win32 DWM 圆角 | macOS 用 `NSWindow` 的 `titlebarAppearsTransparent` 或 Tauri 内建 `decorations:false`；首版可不做圆角/阴影 |
| `src-tauri/src/tray.rs` | 托盘图标 + 菜单 | `tray-icon` feature 本身跨平台；macOS 托盘菜单需要 template icon（黑白），首版可先用彩色 |
| `src-tauri/src/appupdate.rs` | 检查/下载/安装更新，Windows 走 exe 替换 | macOS 更新只能打开 dmg 让用户拖拽安装（`open`）；**不要尝试自替换 .app**（签名会失效） |
| `src-tauri/src/mcp.rs` | 基于 WebView2 CDP（`--remote-debugging-port`） | **WKWebView 没有 CDP**。首版：macOS 关闭 MCP（`cfg` 下返回 unsupported），文档标"mac 端暂不支持自动化" |
| `src-tauri/src/installer.rs` | 插件包导入/校验 | 纯 Rust + fs，跨平台，预计零改动（需实测） |

**验收口径**：`cargo check --target x86_64-apple-darwin` 在 VM 内通过；`git diff` 里 Windows 分支无行为变化。

### 1.3 运行时 / 插件备料（x86_64 macOS）

与 Windows 的区别只有"二进制从哪来"，目录结构不变：

| 依赖 | Windows 现在 | macOS x86_64 备料 |
|---|---|---|
| jre | `jlink` 裁剪（`server/build-plugin.ps1`） | 用 **macOS x86_64 JDK 17** 跑同样的 `jlink --compress=2`；建议脚本化 `server/build-plugin.sh` 或 `build-plugin.ps1 -Platform mac` |
| node 插件 | 自带 `node.exe` | 下载 `node-v22.x-darwin-x64.tar.gz`，取 `bin/node` |
| ffmpeg | 自带 `ffmpeg.exe` | `evermeet.cx` 或自编的 `ffmpeg`（darwin x64） |
| pyrt 插件 | 内嵌 CPython（Windows wheel） | python-build-standalone 的 `x86_64-apple-darwin` 包 |
| apiserver | `apiserver.jar` + `dist/spider.jar` | 同一份 jar（Java 字节码跨平台），只换 jre |

**清单改动**：`server/plugin-manifests/*.manifest.json` 里的 `exec`、`args` 建议改成
"平台占位符"（如 `{pathSep}`、`{exeSuffix}`），由 Rust 侧渲染；或按平台生成两份清单。
推荐前者——只改一处逻辑，插件包只有二进制不同。

### 1.4 构建命令（VM 内）

```sh
cd ~/meow/client
pnpm install                      # 首次
cd apps/desktop

# 只出 app + dmg（不碰 nsis）
pnpm tauri build --target x86_64-apple-darwin --bundles app,dmg
```

产物：

```
client/apps/desktop/src-tauri/target/x86_64-apple-darwin/release/bundle/
├── macos/猫窝.app
└── dmg/猫窝_<version>_x64.dmg
```

> `beforeBuildCommand` 会自动跑 `pnpm --filter @meow/web build`，web 产物与 PC 同源，
> 不需要另备一份。

### 1.5 产物静态验收

```sh
APP="client/apps/desktop/src-tauri/target/x86_64-apple-darwin/release/bundle/macos/猫窝.app"

lipo -info "$APP/Contents/MacOS/猫窝"          # 期望 x86_64
codesign -dv "$APP" 2>&1 | head -5             # 期望 ad-hoc 或未签名
/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' "$APP/Contents/Info.plist"

hdiutil attach client/apps/desktop/src-tauri/target/x86_64-apple-darwin/release/bundle/dmg/*.dmg
ls /Volumes/                                    # 挂载点里应有 .app + Applications 快捷方式
```

**通过线**：架构 x86_64、Bundle ID `com.meow.player`、dmg 能挂载且内含 `.app` 与
`/Applications` 链接、`codesign` 至少是 ad-hoc（`codesign -s - --deep`）。

### 1.6 安装与运行验证（VM 内全链路）

| 步骤 | 命令 / 操作 | 通过线 |
|---|---|---|
| 安装 | dmg 拖进 `/Applications` | 拷贝完成，Launchpad 可见 |
| 首启（未签名） | 右键 → 打开 | 能过 Gatekeeper 提示并启动 |
| 后端插件 | 等 5–10 秒，`curl -s 127.0.0.1:9979/api/health` | `ok:true`，`sites` 非空（数据目录为空时也不应为 0） |
| web 加载 | 应用窗口 | 首页/搜索/详情/播放页可打开（web 与 PC 同源） |
| 插件 | 设置 → 运行时 | jre / node / pyrt 状态正常；`.js`/`.py` 源可加载 |
| 托盘 | 关闭窗口 | 驻留托盘，菜单可唤回 |
| 单实例 | 再次双击 .app | 不新开进程，唤到前台 |
| 文件选择器 | 插件导入本地包 | 弹系统面板，选中生效（TCC 首次授权） |
| 更新检查 | 设置 → 关于 → 检查更新 | 能读到清单；mac 端动作是**打开下载页/dmg**，不是自替换 |
| MCP | 无 | 预期不支持（WKWebView 无 CDP），确认无残留崩溃 |

**必须记录的证据**：`/api/health` 返回、插件状态截图、`codesign -dv` 输出、dmg 挂载截图。

### 1.7 P0 明确不验的

- arm64 / universal、Rosetta；
- 公证与"下载即开"（未签名只能右键打开）；
- Apple Silicon 上的性能、TCC 差异、Metal 行为；
- 真机 iPhone（与 dmg 无关）。

---

## 二、P1：arm64 / universal 融入

### 2.1 原生依赖矩阵（谁卡住 arm64）

| 依赖 | x86_64 来源 | arm64 来源 | 是否可交叉 |
|---|---|---|---|
| Rust / Tauri 主体 | 本机编译 | `rustup target add aarch64-apple-darwin` | ✅ Intel 上可编 |
| Swift / ObjC 壳代码 | Xcode | 同一套代码，`-arch arm64` | ✅ |
| jre（jlink） | Intel JDK 17 | **arm64 JDK 17 的 jmods**（`jlink --module-path` 指向 arm64 jmods） | ⚠️ 需下载 arm64 JDK；可交叉生成但需实测 |
| node | darwin-x64 官方包 | darwin-arm64 官方包 | ✅ 下载即得 |
| ffmpeg | darwin-x64 | darwin-arm64（evermeet/自编） | ✅ 下载即得 |
| pyrt（CPython） | python-build-standalone x86_64 | 同项目 aarch64 包 | ✅ 下载即得 |
| 原生 addon（如有） | 本机编 | 需 arm64 SDK 交叉编 | ⚠️ 看具体 crate |

**结论**：卡点不是"架构隔离"，是"每个预编译二进制都要有 arm64 版本"。Rust/Swift 侧不卡。

### 2.2 两条发布路线

| 路线 | 产物 | 优点 | 缺点 |
|---|---|---|---|
| A. 双 dmg | `猫窝_x64.dmg` + `猫窝_arm64.dmg` | 实现简单；每个架构只带自己的依赖 | 用户要选对；下载页要判断架构 |
| B. universal 单 dmg | `猫窝_universal.dmg` | 一个包通吃；与主流做法一致 | 每个原生依赖都要双架构；包体接近 2×；打包脚本要重写 |

**建议**：先 A（P1a，验证 arm64 链路），确认稳定后再评估 B（P1b）。

### 2.3 CI 设计（未实施）

```yaml
# .github/workflows/_pc_macos.yml（新增，独立链）
# macos-14 = arm64 runner，macos-13 = x86_64 runner
jobs:
  build-macos:
    strategy:
      matrix:
        include:
          - runner: macos-13   # x86_64
            target: x86_64-apple-darwin
          - runner: macos-14   # arm64
            target: aarch64-apple-darwin
    runs-on: ${{ matrix.runner }}
    steps:
      - checkout
      - setup node 22 + pnpm 11 + rust (target=${{ matrix.target }})
      - pnpm install --frozen-lockfile
      - pnpm tauri build --target ${{ matrix.target }} --bundles app,dmg
      - upload-artifact (dmg)
```

- 公开仓库 macOS runner 免费（仅私有仓按 10× 计费），见既有评估；
- 两个 artifact 直接发两个 dmg（路线 A）；
- 若要 universal：在 macos-14 上把 x86_64 产物 `lipo` 合并，再 `hdiutil` 重打 dmg（路线 B）。

### 2.4 签名与公证（依赖账号）

| 阶段 | 需要 | 命令要点 |
|---|---|---|
| ad-hoc（P0 可用） | 无 | `codesign -s - --deep --force 猫窝.app` |
| Developer ID | $99/年 | `codesign -s "Developer ID Application: …" --options runtime --timestamp` |
| 公证 | 同上 | `xcrun notarytool submit xxx.dmg --apple-id … --team-id … --password …` |
| 装订 | 同上 | `xcrun stapler staple xxx.dmg` |

未签名/未公证的 dmg 在用户机器上会被 Gatekeeper 拦（右键打开可绕过），
这是 P0 的已知限制，不是 bug。

### 2.5 资产命名与更新清单

- 文件名建议：`Meow-<version>-macos-x64.dmg` / `Meow-<version>-macos-arm64.dmg`（与现有
  `Meow-unsigned-<version>.ipa`、`meow-<version>-win-x64.exe` 风格一致）。
- `packages.json` 增加 `darwin-x64` / `darwin-arm64` 两个 key；`appUpdate.ts` 的
  `platformFor()` 已按 `windows-x64` / `ios` 分支，需补 darwin 两值。
- 客户端"检查更新"在 macOS 上只做"打开下载页"，不做自替换（见 §1.2 `appupdate.rs`）。

---

## 三、风险清单

| # | 风险 | 影响 | 处置 |
|---|---|---|---|
| 1 | 单实例改官方插件 | 低 | P0 首版可先用插件，Windows 侧不动 |
| 2 | sidecar 生命周期（无 Job Object） | 中：异常退出残留 java/node | P0 接受并记录；P1 加 kqueue 或 pidfile 清理 |
| 3 | MCP 不可用（WKWebView 无 CDP） | 中：mac 端无自动化 | 首版明确降级；长期可换 `tauri-plugin-webkit` 注入或自研桥 |
| 4 | classpath 分隔符 / 可执行位 | 低但会直接起不来 | 清单占位符 + dmg 打包后 `chmod +x` |
| 5 | 未签名分发 | 中：用户安装门槛高 | P1 上 Developer ID + 公证 |
| 6 | pyrt wheel 平台差异 | 中 | 用 python-build-standalone 预编译包，不本地编 |
| 7 | VM 是 Intel，arm64 行为验不到 | 高（发布前） | P1 必须上 arm64 runner 或真机冒烟 |

---

## 四、验收标准（P0 完成定义）

1. VM 内 `pnpm tauri build --target x86_64-apple-darwin --bundles app,dmg` 一次通过；
2. dmg 能挂载，`.app` 的 `lipo -info` = x86_64，`codesign -dv` 可读；
3. 拖进 `/Applications` 后右键打开，窗口出现，首页可交互；
4. `127.0.0.1:9979/api/health` 返回 `ok:true`，`sites` 与 Windows 包同量级；
5. jre / node / pyrt 三个运行时插件状态正常，至少一个 `.js` 源与一个 `.py` 源能加载；
6. 托盘驻留、单实例、文件选择器三项可用；
7. 上述证据归档到 `tmp/<日期>-macos-dmg-p0/`（截图 + 命令输出），文档更新到
   `site/docs/dev/macos-build-vm.md` 的"dmg"小节或本文。

---

## 五、实施顺序（编号，等点单）

| # | 事项 | 预估 |
|---|---|---|
| 1 | VM 内装 Rust / Node / pnpm，`cargo check` 过 | 0.5 天 |
| 2 | `server/build-plugin.ps1` 平台化（mac 产 jre/node/ffmpeg/pyrt x64） | 1 天 |
| 3 | `plugins.rs` 分隔符/可执行位 + `single_instance` 换官方插件 + `mcp` 降级 | 1–2 天 |
| 4 | `tauri.conf` 图标 icns + 首版 `--bundles app,dmg` 构建通过 | 0.5 天 |
| 5 | 安装/首启/插件/托盘/单实例/TCC 全链路验证 + 证据归档 | 1 天 |
| 6 | （P1a）arm64 依赖备料 + macos-14 构建一次通过 | 1–2 天 |
| 7 | （P1b）universal 合并 + 签名/公证（需账号） | 2–3 天 + 账号 |

**总计**：P0 约 4–5 人日；P1a 1–2 人日；P1b 依赖账号。

---

## 相关

- 构建机本身（装 macOS、SSH、VNC、Xcode）：[macOS 构建机](./macos-build-vm.md)
- 插件清单与运行时：[插件系统](./plugin-system.md)
- tag / 资产 / 清单生成：[构建与发版](./build-release.md)
- iOS 侧（另一条产物线）：[iOS 端接入](./ios-integration.md)
