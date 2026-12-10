# macOS 构建机（虚拟机装机 · IPA 打包 · 验证）

> 用途：在没有 Mac 硬件的 Windows 开发机上，用虚拟机跑 macOS，完成
> **iOS 壳的编译、未签名 IPA 产出与装机验证**。本文只讲构建机本身；
> 壳的形态、能力边界与 CI 契约见 [iOS 端接入](./ios-integration.md)。
>
> 关键词：WHPX、Reims-Go、离线安装器、OpenCore EFI 禁区、XcodeGen、
> `-target` 构建、`EXCLUDED_SOURCE_FILE_NAMES`、未签名 IPA 的验证边界。

---

## 零、这套方案解决什么、不解决什么

| 解决 | 不解决 |
|---|---|
| 在 Windows 上完整装出可用的 macOS（图形加速、SSH、共享目录） | 替代真机验收：签名、本地网络权限、HLS、安全区仍要 iPhone |
| 产出 `Meow-unsigned.ipa`（arm64、未签名） | 直接安装到非越狱设备（必须重签名） |
| 用 `xcodebuild -target` 绕过 Simulator runtime 缺失 | `Assets.xcassets` 全量编译（无 Simulator runtime 时 `actool` 会失败） |
| 一套可复现的 SSOT 命令（脚本 + 参数） | Apple 开发者账号相关的签名链（见 ios-integration §7） |

**许可边界（事实陈述，不做建议）**：Apple EULA 只允许在 Apple 硬件上虚拟化 macOS。
商用或分发场景请自行评估；本文只解决工程可执行性。

---

## 一、宿主机门槛

| 项 | 要求 | 判据 |
|---|---|---|
| CPU | Intel VT-x / AMD-V，建议 ≥ 8 线程分给 VM | `reims-go doctor` 显示 WHPX 可用 |
| 虚拟化 | **WHPX**（Windows Hypervisor Platform）；Hyper-V / VBS / WSL2 / Docker 可保持开启 | `WinHvPlatform.dll` 就绪 |
| 显卡 | 支持 Vulkan 的独显（Metal 经 Vulkan 转发） | `vulkan-1.dll` 探测通过；老卡可退 `vmware-svga` |
| 内存 | 宿主 ≥ 32 GB，VM 分 16 GB | 宿主保留 ≥ 16 GB 给 Windows |
| 磁盘 | ≥ 150 GB 空闲（安装器 18 GB + 系统 ~53 GB + Xcode ~40 GB） | 见 §七 空间账 |
| 网络 | 安装阶段可离线；装 Xcode 需联网 | 离线安装器可完全断网装机 |

WHPX 不可用时（需要管理员）：

```powershell
Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -NoRestart
# 重启 Windows
```

> 与 VMware/VirtualBox 的取舍不同：Reims-Go 走 WHPX，**不需要关掉 Hyper-V 系全家桶**。

---

## 二、装虚拟机

### 2.1 三类前置（一次做完）

```powershell
# 1) 体检：WHPX / Vulkan / 大小核 / 内存 / 磁盘
.\reims-go.exe --data-root <DATA> doctor

# 2) 装便携运行时（含 QEMU、OpenCore 生成器、reims-util）
.\reims-go.exe --data-root <DATA> runtime fetch

# 3) 下 macOS 安装器（图形界面或 CLI 均可）
.\reims-go.exe --data-root <DATA> installer download tahoe
```

`<DATA>` 建议放在非系统盘、且**排除杀软实时扫描**的目录（QEMU 与 qcow2 会被反复扫描，
拖慢装机与启动）。

### 2.2 离线安装器（弱网/大文件加速）

在线下载走 Apple chunklist，速度波动大。加速做法是**把官方 `InstallAssistant.pkg`
写进工具预分配的离线镜像**，而不是让工具重新下：

1. 先触发一次 `installer download`，得到 `.part` 镜像后中断（镜像头部已就绪）；
2. pkg 在镜像内的偏移是**固定值**（工具版本相关，从 `offline-installer` 的报错或文档确认，
   当前运行时为 `0x30D000`）；
3. 把 pkg 原始字节按偏移写入镜像，改名 `.img`；
4. 用 Apple 的 `.integrityDataV1`（CNKL）逐块校验，全部通过后工具会判定
   `is already here and checks out`。

校验脚本要点：分块读、不整包进内存；坏块只补缺失块，不要整包重下。

> 安装器版本与产品号随 Apple 目录变化，**不要在文档或脚本里写死版本号**；
> 以 `installer list` 与镜像内 pkg 元数据为准。

### 2.3 创建 VM 与关键参数

```powershell
.\reims-go.exe --data-root <DATA> vm create `
  -cpus 8 -memory 16G -disk-size 112G `
  -macos tahoe -guest-lang zh-Hans:0 -gpu auto macos-tahoe
```

| 参数 | 建议 | 理由 |
|---|---|---|
| `-cpus` | 8（6P+2E 之类的混合核按性能核优先） | 宿主仍要跑 Windows/IDE |
| `-memory` | 16G | 少于 12G Xcode 会频繁换页 |
| `-disk-size` | ≥ 112G | 系统 ~53G + Xcode ~40G + 余量 |
| `-guest-lang` | `zh-Hans:0` | 决定 Recovery/安装器/首次进系统的语言，**重建后 NVRAM 会丢** |
| `-gpu` | `auto` | 自动识别独显；不满足 Vulkan 门槛时改 `vmware-svga` |

装完可按宿主余量调资源（`vm.toml` 的 `cpus` / `memory_mib`，单位 MiB，重启生效）：
初始 8 vCPU / 16 GB 够用；宿主 ≥ 64 GB 时可升到 **10 vCPU / 24 GB**，
Xcode 全量构建与 `xcodebuild` 并行链接的收益明显。

创建后编辑 `<VM目录>/vm.toml`：

```toml
[network]
enabled = false            # 离线装机期间关网，避免设置助理卡在联网校验

[q35]
installer = "<绝对路径>/…-offline-installer.img"
```

在线转换出来的 `installer.img` 要删掉，否则仍会走在线安装器。

### 2.4 抹盘：唯一的禁区

Recovery 的「磁盘工具」里**只抹 QEMU NVMe 系统盘**（约 120 GB），格式 APFS、GUID 分区图。

**绝对不要抹的卷**：

| 卷 | 大小特征 | 是什么 |
|---|---|---|
| `EFI` / 无卷名 | **~134 MB** | OpenCore 引导分区，抹掉后 `BdsDxe: Failed to load Boot000… Not Found` |
| `Installer` | ~18 GB | 离线安装器 |
| `RECOVERY` | ~1 GB | 安装器的恢复分区 |
| 辅助盘 | ~134 MB | 构建机辅助脚本盘 |

抹错的恢复见 §六.1。

### 2.5 跑安装

Recovery →「实用工具」→「终端」：

```sh
sh /Volumes/Installer/install-macos.sh
```

脚本做的事（与图形界面「一键装机」等价）：把 `InstallAssistant.pkg` 安装到目标卷 →
找到 `Install macOS *.app` → `startosinstall --agreetolicense --volume …` → 重启。

之后 OpenCore picker 每轮选 **`macOS Installer`**（没出菜单按 `Esc`），
约 25–30 分钟、自动重启 2–3 次，最后一次选系统盘。

### 2.6 设置助理

| 页面 | 选择 | 原因 |
|---|---|---|
| 国家/地区 | 按需 | 只影响语言与区域格式 |
| 传输数据 | 设置为新机 | — |
| 网络 | **不接入互联网** | 装机期 `[network] enabled = false`，手动填 IP 只会卡住 |
| Apple ID | 跳过 | 构建机不需要；签名在 Xcode 里单独配 |
| 账户 | 建一个**本地管理员**账户 | 后续 `sudo`、`systemsetup`、LaunchAgent 都要它 |

进系统后先 `vm eject` 弹掉安装盘，再把 `[network] enabled = true` 并在 `vm.toml` 加端口转发：

```toml
[network]
enabled = true
ssh_port = 2222
```

等价 QEMU 参数：`hostfwd=tcp:127.0.0.1:2222-:22`（**只绑回环**，局域网设备连不上）。

---

## 三、进系统后的三件基础设施

### 3.1 SSH（首选通道）

```sh
sudo systemsetup -setremotelogin on
```

宿主侧：

```powershell
ssh -i <DATA>\ssh\id_ed25519 -p 2222 <用户>@127.0.0.1
```

验通顺序：`echo KEY_OK` → `sw_vers -productVersion` → `hostname`。
重建 VM 后要重新写 `~/.ssh/authorized_keys`（`700` 目录 / `600` 文件）。

> 所有后续构建命令都走 SSH，**不要依赖虚拟机窗口的键盘注入**：
> 注入路径受输入法影响（拼音会拦截 ASCII），且长命令容易丢字符。

### 3.2 Guest Tools（剪贴板 / 共享目录）

启动方式决定有没有 Guest Tools：

```powershell
$env:REIMS_GO_DATA_ROOT = '<DATA>'
.\reims-go.exe vm start <name>      # 交给托盘进程，带 Guest Tools 与宿主桥
```

带 `--data-root` 的 `vm start` 在 CLI 进程内起 VM，**没有**剪贴板与共享目录
（`--data-root` 只用来指定数据目录，不是启动 Guest Tools 的开关）。

挂载实现是 **HTTP WebDAV**（`http://10.0.2.2:<port>/dav/...`）。macOS 26 直接
`mount_webdav` 带账号密码会弹两个 UI 并卡住登录自动挂载：

- Finder：「不安全的连接：你想以不安全的方式发送你的用户名和密码吗？」
- `webdavfs_agent` 请求访问登录钥匙串

当前 Guest Tools 已改成 **pty + `mount_webdav -i`**：用户名/密码走伪终端输入，
不带 `-s`（允许 HTTP 凭据但只记日志），**完全不触发 Finder 与钥匙串弹窗**，
登录后自动挂载。挂载点：

| 挂载 | 路径 | 权限 |
|---|---|---|
| 共享文件夹 | `~/ReimsShareMount` | 读写 |
| Windows 盘符 | `~/ReimsWindowsDrives/<盘符>` | 只读 |
| 桌面链接 | `~/Desktop/ReimsShare`、`~/Desktop/Windows <盘符>` | 指向上面两处 |

> `~/ReimsShare` 是更早的同步模式目录，WebDAV 模式下不使用；核对共享是否生效要看
> `~/ReimsShareMount`。

验证：

```sh
launchctl print gui/$(id -u)/com.<vendor>.guest-tools | head
mount | grep -E 'ReimsShare|ReimsWindowsDrives'
ls -la ~/ReimsShareMount ~/ReimsWindowsDrives
printf test | pbcopy                    # 宿主 Get-Clipboard 应读到 test
```

维护提示：Guest Tools 被上游升级覆盖时，`guest-tools.sh` 会恢复成原版并退回
「弹窗」行为，需要按同样的 pty 方式重新打补丁；挂载辅助脚本（`pty-mount.py`）
本身不受影响。若界面里没挂载 `REIMSTOOLS`，可在宿主起一个只监听回环的 HTTP 服务，
把 `config`、`guest-tools.sh`、`Install-Reims-Tools.command` 放进目录，再在 macOS 内
`curl` 下来把脚本里的 `/Volumes/REIMSTOOLS` 替换成本地路径后执行。

### 3.3 远程桌面

macOS 自带「屏幕共享」在 GPU 转发层下**截不到画面**
（`screencapture -x` 报 `could not create image from display`），不是权限问题。
可用方案是在 QEMU 层开 VNC：

```toml
# vm.toml 顶层
extra_args = ["-vnc", "127.0.0.1:1"]   # :1 → 5901
```

- 同机优先看 VM 窗口（GPU 加速、性能最好）；
- 异机先连宿主（RDP/Parsec/ToDesk），再用 `127.0.0.1:5901`；
- **不要**把 5901 直接暴露公网；要局域网直连就加 `password=on` + QMP 设密码 + 防火墙规则。

### 3.4 网络：slirp 的网关不能改

VM 走 QEMU user-mode NAT（slirp），固定三段：

| 项 | 值 |
|---|---|
| 客体 IP | `10.0.2.15` |
| 默认网关 | `10.0.2.2`（**必须保持**） |
| DNS | `10.0.2.3`（默认），可手动改 |

两条容易踩的约束：

1. **默认网关只能是 `10.0.2.2`**。把它改成宿主局域网网关后，出网与端口转发
   会一起失效，且不会报明显错误。
2. 想让 VM 走宿主代理（例如 OpenClash）时，**只改 DNS** 指向代理所在局域网 IP，
   网关保持 `10.0.2.2`；代理侧还要允许来自 VM 的请求。DNS 改错的表现是
   「浏览器打不开、`ping` 公网 IP 却通」。

验证（VM 内）：

```sh
scutil --dns | head -20
ping -c 2 223.5.5.5
ifconfig en0 | grep 'inet '
```

---

## 四、构建环境

### 4.1 Xcode 版本选择

| 版本 | 结果 |
|---|---|
| 最新大版本（例如 27.x） | App Store 常提示「与这台 Mac 不兼容」，不支持 Intel VM |
| **Universal 版（x86_64 + arm64）** | 可用；Intel VM 上必须选它 |
| 仅 Command Line Tools | 不能打 iOS 包 |

安装后固定校验（每次换构建机都跑一遍）：

```sh
codesign -dv --verbose=4 /Applications/Xcode.app
sudo xcode-select -s /Applications/Xcode.app
sudo xcodebuild -license accept
xcodebuild -version
```

`xcode-select -p` 必须指向 `/Applications/Xcode.app/Contents/Developer`，
否则 `xcodebuild` 仍是 CLT，报 `requires Xcode`。

### 4.2 依赖清单

| 依赖 | 用途 | 备注 |
|---|---|---|
| XcodeGen | `project.yml` → `.xcodeproj` | 需在 PATH（`/usr/local/bin` 或 Homebrew） |
| JDK 17（Temurin） | `build-host.sh` 里 `javac --release 9` | `JAVA_HOME` 必须是 17，不是 21/25 |
| Node / Python payload | `prepare-*.sh` 产出 | 脚本在 `client/apps/ios/scripts/` |
| VLCKit | 端内原生播放 | `prepare-vlckit.sh`，arm64 framework |

### 4.3 payload 生成（换构建机才需要）

```sh
cd ~/meow/client/apps/ios
bash scripts/prepare-runtime.sh          # web 产物 + 宿主 jar 依赖
bash scripts/prepare-node-runtime.sh     # NodeMobile.framework
bash scripts/prepare-python-payload.sh   # Python.framework + pyext
bash scripts/prepare-vlckit.sh           # MobileVLCKit.framework
```

产物都落在 `build/`（不入库）。**首次构建前必须跑完**，否则 Xcode 链接阶段报
`framework not found`。

---

## 五、构建 Meow IPA

### 5.1 命令（已封装）

```sh
export JAVA_HOME=/path/to/jdk-17
export PATH="$JAVA_HOME/bin:/usr/local/bin:$PATH"
cd ~/meow/client/apps/ios

bash scripts/build-host.sh        # 生成 build/jvm/host.jar
xcodegen generate                 # 生成 Meow.xcodeproj

xcodebuild -project Meow.xcodeproj -target Meow \
  -configuration Release -sdk iphoneos -arch arm64 \
  SYMROOT="$PWD/build/products" OBJROOT="$PWD/build/obj" \
  CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO \
  EXCLUDED_SOURCE_FILE_NAMES=Assets.xcassets build
```

仓库没有单独的 IPA 封装脚本；CI 的打包步骤在 `.github/workflows/_ios.yml` 的
「Build unsigned device IPA」里，用 `-scheme Meow` + `-derivedDataPath` 构建（上面的
`-target` 写法只用于构建机没装 Simulator runtime 的本机绕行）。

### 5.2 为什么用 `-target` 而不是 `-scheme`

| 写法 | 结果 |
|---|---|
| `-scheme Meow -destination "generic/platform=iOS"` | 构建机没装 iOS Simulator runtime 时报 `iOS x.y is not installed` / `Found no destinations` |
| `-target Meow -sdk iphoneos -arch arm64` | **绕过 destination 解析**，直接按 SDK 编译 |

配套约束：

- `-derivedDataPath` 只能和 `-scheme` 同用；`-target` 用 `SYMROOT` + `OBJROOT`。
- `Traditional headermap style is no longer supported` 是无害警告。

### 5.3 Assets.xcassets 的绕行

没装 Simulator runtime 时，`actool` 即使 `--platform iphoneos` 也可能报
`No available simulator runtimes for platform iphonesimulator`。当前做法：

1. 构建时 `EXCLUDED_SOURCE_FILE_NAMES=Assets.xcassets` 跳过资源编译；
2. 从上一版 IPA 注入 `Assets.car` + 图标 png，并合并 `Info.plist` 的
   `CFBundleIcons` / `CFBundleIcons~ipad`。

彻底解决的两条路：

- `xcodebuild -downloadPlatform iOS` 装 Simulator runtime（数 GB；Intel VM 上是否可用需实测）；
- 接真机，让 scheme 出现 physical device destination，再走正常 `-scheme` 构建。

### 5.4 打包

```sh
cd build/ipa
rm -rf Payload && mkdir -p Payload
cp -R ../products/Release-iphoneos/Meow.app Payload/
zip -qry Meow-unsigned-local.ipa Payload
```

产物验收（宿主侧即可做）：

| 检查 | 命令 / 期望 |
|---|---|
| 架构 | `unzip -p … Info.plist` 或 `lipo -info Payload/Meow.app/Meow` → `arm64` |
| 平台 | `CFBundleSupportedPlatforms` 含 `iPhoneOS` |
| 签名 | `codesign -dv` 返回 `code object is not signed at all` |
| 文件数/体积 | 与上一版同量级（payload 未变时不应暴涨） |
| Bundle ID / 版本 | `CFBundleIdentifier` = `com.meow.player.ios`，版本取自 `Meow/Info.plist`（由 bump-version 维护） |

---

## 六、故障速查

### 6.1 抹掉 OpenCore EFI 后无法启动

现象：`BdsDxe: Failed to load Boot000… Not Found` / `No bootable option`。

恢复顺序：

```powershell
# 1) 停 VM
.\reims-go.exe --data-root <DATA> vm stop <name>

# 2) 用「原 SMBIOS 四元组」重建 OpenCore（serial / MLB / UUID / ROM 必须复用）
& <DATA>\runtimes\<ver>\bin\reims-util.exe opencore `
  -o <VM目录>\opencore-new.qcow2 `
  --model <原机型> --serial <原值> --mlb <原值> --uuid <原值> --rom <原值> `
  --timeout 10 --show-picker

# 3) 备份旧文件后替换 opencore.qcow2 与 OVMF_CODE/VARS
```

> 四元组在首次创建 VM 时生成，**装完机先抄下来另存**。换了身份会导致 iCloud/iMessage
> 风控与系统激活状态异常。
> 装机还没开始时更省事的做法是直接重置：删 VM 目录 + 清 `vms.toml` 对应 `[[vm]]` 段。

### 6.2 删了 VM 仍提示同名已存在

注册表残留：`<DATA>\config\…\vms.toml`。删对应 `[[vm]]` 段或清空该文件。

### 6.3 语言变回英文

OpenCore 重建会重置 NVRAM。重建时带 `-guest-lang`，或在 Recovery 终端：

```sh
nvram prev-lang:kbd=zh-Hans:0
```

### 6.4 屏幕共享 / VNC 全黑

见 §3.3。判据是 `screencapture -x` 的报错文本，不是权限弹窗。

### 6.5 中文输入法把注入命令变成乱码

QMP 注入的 ASCII 会被拼音输入法拦截。切 `ABC`（Caps Lock）后再注入；
或按 §3.1 改用 SSH，从根上避开注入。

### 6.6 磁盘空间账

| 阶段 | 占用 |
|---|---|
| 离线安装镜像 | ~18 GB |
| 安装器复制到系统盘 | ~37 GB（装完可回收） |
| macOS 系统 | ~53 GB |
| 完整 Xcode | +35–40 GB |

装完立刻删离线镜像；`vm eject` 后再删安装盘快照。

### 6.7 `vm create` 卡在下载 OVMF

`vm create` 会去 Arch 归档取 `edk2-ovmf` 包，弱网下会长时间无输出。做法是**预缓存**到
工具的缓存目录（`<用户>\.cache\reims-util\`），再重跑 `vm create`；已经下了一半的
可以删掉残留文件重试。

---

## 七、维护

### 7.1 构建机调优（一次性）

| 项 | 做法 | 目的 |
|---|---|---|
| Spotlight 索引 | 系统设置 → Siri 与 Spotlight → 关闭「Spotlight 索引」 | 避免构建时磁盘被索引线程抢占 |
| 自动更新 | 软件更新 → 关自动检查/自动下载；App Store 同理 | 避免构建中途弹更新打断 |
| 诊断与用量 | 隐私与安全性 → 分析与改进 → 全关 | 减少后台上报与磁盘写入 |
| 宿主杀软排除 | 把数据根目录、VM 目录、`qemu-system-*.exe` 加入排除 | 避免实时扫描反复读取 qcow2 |

显示：`vm.toml` 的 `[display]` 里 `resolution` 与 `borderless = true` 控制无边框全屏
（全屏与分辨率共用一行，不是独立开关）；`borderless` 改完重启 VM 生效。
`Ctrl+Alt+Win` 用于释放键盘/鼠标；`vmware-svga` 图形下有 `Ctrl+Alt+F`，`reims-vgpu` 没有。

### 7.2 冷快照（装机完成后的唯一回滚点）

CLI 没有 `snapshot` 子命令时，直接在关机状态用 `qemu-img`：

```powershell
ssh … 'sudo shutdown -h now'
& <DATA>\runtimes\<ver>\qemu\bin\qemu-img.exe snapshot -c "<tag>" <VM目录>\disk.qcow2
& <DATA>\runtimes\<ver>\qemu\bin\qemu-img.exe snapshot -l <VM目录>\disk.qcow2
```

快照只覆盖 `disk.qcow2`；`vm.toml`、OpenCore/OVMF、宿主共享目录**不在里面**，
回滚后要单独核对这三处。客体内部的环境变更（Guest Tools 补丁、钥匙串、DNS、Xcode）
会被快照完整带回，所以**改完环境并验证通过后要重建一次快照**，把它当新基线。

### 7.3 升级 Reims-Go 前

1. 记下当前 `runtime` 版本与 `doctor` 结论；
2. 确认 `vm.toml` 里 `extra_args`（VNC）与端口转发仍被新版本接受；
3. 升完复跑 `doctor` 与 `vm list`，再 `vm start` 验证一次。

> 上游更新较快（插件市场、输入法桥、挂起等），**升级后按 §一 的判据复验**，
> 不要假定旧参数仍成立。

---

## 八、验收清单（换机/重建后逐条打勾）

- [ ] `doctor` 显示 WHPX 可用、Vulkan 门槛通过
- [ ] `vm start` 进系统，SSH `2222` 免密可登
- [ ] `sw_vers` 与 `uname -m` 符合预期（Intel VM 是 `x86_64`）
- [ ] 网络：IP `10.0.2.15`、网关 `10.0.2.2`、`ping` 公网 IP 通
- [ ] `xcode-select -p` 指向 Xcode.app；`xcodebuild -version` 正常
- [ ] Guest Tools：双向剪贴板 + `~/ReimsShareMount` 读写 + `~/ReimsWindowsDrives` 只读，登录后自动挂载且不弹钥匙串/不安全连接
- [ ] VNC `127.0.0.1:5901` 可连（异机维护）
- [ ] `build-host.sh` → `xcodegen generate` → `xcodebuild -target` 全绿
- [ ] `Meow-unsigned.ipa` 的架构/平台/签名三项与 §5.4 一致
- [ ] 冷快照已创建，SMBIOS 四元组已另存

---

## 相关

- 壳的形态、能力边界、签名与 CI 契约：[iOS 端接入](./ios-integration.md)
- 端内运行时（Node / CPython 载荷）：[iOS 运行时](./ios-runtime.md)
- tag / 构建单元 / Release 清单：[构建与发版](./build-release.md)
- 真机与冒烟验收：[测试与验收](./testing.md)
