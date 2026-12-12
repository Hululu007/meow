<p align="center">
  <img src="client/brand/logo.svg" width="96" height="96" alt="猫窝 Meow" />
</p>

<p align="center">
  <strong>简体中文</strong> · <a href="README.en.md">English</a>
</p>

<p align="center">
  <a href="https://upchr.github.io/meow/">文档站</a>
  ·
  <a href="https://github.com/upchr/meow/releases">下载</a>
  ·
  <a href="#交流群">交流群</a>
  ·
  <a href="docs/00-目录索引.md">技术文档</a>
</p>

# 猫窝 Meow

> **⚠️ AI 全链路开发声明**
> 本项目的代码、文档、测试与发版流程均有 AI 全链路参与，可能存在未经人工逐行复核的改动。版本升级请自行斟酌风险：先备份数据，在测试环境验证，再用于生产。

跨端影视客户端：**手机、电脑、电视、NAS 同源同进度**，支持弹幕、直播与自家片库。

同一套 JVM 宿主 + 同一份 spider jar，同时服务浏览器、Windows 桌面端和 Android TV。后端负责加载第三方内容源、聚合搜索、弹幕聚合与代理播放；三端共用同一份 Vue 前端。

> 本项目不提供任何内容源，用户自行承担合规责任。影视内容、站点配置与弹幕数据均来自第三方，由用户自行导入；本项目只提供播放与加载能力。

```
Web  ─┐
PC   ─┼─→ 同一个 JVM 宿主 + 同一份 spider jar + 同一套配置语义
TV   ─┘
```

版本号见 [`client/package.json`](client/package.json)。

---

## 能做什么

| 模块 | 能力 |
|---|---|
| 跨端同源 | 收藏、进度、历史、观看统计与偏好跨端同步；WebDAV 备份与恢复 |
| 浏览与搜索 | 首页推荐、分类、详情、聚合搜索、搜索历史、收藏与追剧更新 |
| 播放 | HLS/DASH、解析播放、自动/手动换线、续播、倍速、片头尾跳过、字幕、画中画、DLNA |
| 弹幕与直播 | 多源弹幕降级、屏蔽与密度控制、直播换台、坏台自动跳过、IPTV m3u/txt |
| 片库与缓存 | WebDAV / 本地 / SMB 片库、海报刮削、单集/整季离线缓存、断点续传 |
| 源与配置 | CatVod spider jar、drpy JS、苹果CMS、多仓索引、`/config.json` 导入；站点健康与停用 |
| 设置与 AI | 外观/网络/弹幕/播放/搜索/数据维护；AI 助手（规则 + 检索 + 模型层） |
| 三端形态 | Web 四容器；PC 插件化 + 内置 MCP；TV 端内网关 + 遥控导航 + 扫码配置，同一 APK 也可装手机/平板 |

已知限制：

- **源站时效**：不少源的播放地址绑定客户端 IP，几分钟后过期。
- **线路存活**：上游源经常整条失效，需要手动换线。
- **type 0 源**：需要浏览器解析，后端没有 WebView，Web 端不支持。
- **多画质**：只在播放失败页提供「换个画质」，没有常驻选择器。
- **部分投影仪**：Android 9 / armeabi-v7a 设备上聚合搜索可能崩溃，尚未修复。

---

## 快速开始

> 启动后需要在设置页导入你自己的源配置；本项目不自带任何源。

### Web（Docker，四个容器）

直接用发布镜像：

```bash
cd deploy/docker
cp .env.example .env
docker compose up -d
# 浏览器打开 http://localhost:30010
```

不 clone 仓库也可以：

```bash
mkdir meow && cd meow
curl -O https://upchr.github.io/meow/docker-compose.yml
docker compose up -d
```

| 容器 | 内容 | 端口 |
|---|---|---|
| `web` | nginx + 静态文件 | 30010 |
| `apiserver` | JVM + spider jar + ffmpeg | 30011（默认只绑本机） |
| `drpy` | Node 运行时，跑 `.js`/drpy 源 | 30013 |
| `danmu_api` | 弹幕聚合（可选） | 30012（默认只绑本机） |

按需组合：

```bash
docker compose up -d                             # 四个都起
docker compose up -d apiserver drpy danmu_api    # 只起后端
docker compose up -d web                         # 只起前端
```

只起前端连别的后端：在 `.env` 里改 `MEOW_APISERVER=http://192.0.2.10:30011`，再 `up -d web`。

### PC 与源码开发

PC 需要 Rust + MinGW：

```bash
rustup toolchain install stable-x86_64-pc-windows-gnu
winget install BrechtSanders.WinLibs.POSIX.UCRT
cd client && pnpm install
cd apps/desktop
powershell -ExecutionPolicy Bypass -File ./build-gnu.ps1 --bundles nsis
```

本地开发：

```bash
cd server && powershell -ExecutionPolicy Bypass -File ./build-plugin.ps1
cd client && pnpm install && pnpm dev
```

更完整的构建、源包和部署说明见[文档站](https://upchr.github.io/meow/)。

---

## 源包

源包由用户自行准备，仓库不附带任何站点配置、spider jar 或第三方令牌。支持 CatVod / TVBox / Fongmi 系 spider jar、drpy `.js`、苹果CMS 直连、多仓索引和 `/config.json`。

现成的聚合源、源服务镜像、导入步骤与校验脚本见：

- [导入源包](https://upchr.github.io/meow/guide/source-pack.html)
- [源服务与生态](https://upchr.github.io/meow/ecosystem/source-service.html)
- [`deploy/source-pack/`](deploy/source-pack/README.md)

---

## 仓库结构

```
meow/
├── client/          前端 + 桌面壳 + TV 壳
│   ├── apps/web/       Vue 3 + TypeScript + Vite + Tailwind v4
│   ├── apps/desktop/   Tauri 2 壳
│   ├── apps/tv/        Android WebView 壳 + 端上 ExoPlayer + 本地 jar 执行
│   └── brand/          图标单一源（SVG）+ 生成脚本
├── server/          后端宿主、drpy 运行时、插件构建
├── site/            文档站（VitePress）
├── deploy/          Docker、compose、standalone 与发版脚本
└── data/            运行时数据挂载目录
```

`node_modules/`、`build/`、`data/` 等本地产物不入库。

---

## 参考项目

以下项目只作协议、契约与交互参考，不作为运行时依赖：

| 项目 | 参考了什么 |
|---|---|
| [Fongmi/TV](https://github.com/Fongmi/TV) | TV 端契约、`/config.json` 九字段、`spider;md5` 语义 |
| [Fongmi/CatVodSpider](https://github.com/Fongmi/CatVodSpider) | spider jar 的 class 结构与动态加载模型 |
| [huangxd-/danmu_api](https://github.com/huangxd-/danmu_api) | 弹幕聚合协议与两段式取弹幕 |
| [LibreSpark/LibreTV](https://github.com/LibreSpark/LibreTV) | 选线规则与季数感知过滤思路 |
| [MoonTechLab/LunaTV](https://github.com/MoonTechLab/LunaTV) | 用户态存储接口化思路 |

> 这些项目只在私有开发环境作为只读参考，公开库不包含其源码。

---

## 许可

本项目采用 [GNU General Public License v3.0](LICENSE)（GPL-3.0-only）开源：

- 可以自由使用、修改、分发，也可以商用。
- 分发时必须提供对应源码、保留版权与许可声明，并以相同许可授权衍生作品。
- 「猫窝 / Meow」名称与图标不随 GPL 授权，修改版本请使用不同名称与图标。
- 本项目不提供任何内容源，用户自行承担合规责任。

---

## 交流群

使用问题、Bug 反馈可以扫码加入猫窝 MeowTV（QQ 群：93217947），也可以[点击链接加入群聊](https://qm.qq.com/q/jSIVeE6uAw)：

<p align="center">
  <img src="docs/qq-group.png" width="300" alt="猫窝 MeowTV QQ 群二维码（群号 93217947）" />
</p>

---

## ⭐ Star 趋势

<p align="center">
  <a href="https://star-history.com/#upchr/meow&Date">
    <img src="https://api.star-history.com/svg?repos=upchr/meow&type=Date" alt="Star History Chart" width="760">
  </a>
</p>
