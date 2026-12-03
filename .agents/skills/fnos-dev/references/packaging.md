# fnpack / appcenter-cli / 签名 / 上架

来源：`/docs/cli/fnpack`、`/docs/cli/appcentercli`、`/docs/quick-started/app-signing`、
`/docs/quick-started/publish-application`。

## 1. fnpack 下载（官方固定版本）

```text
https://static2.fnnas.com/fnpack/fnpack-1.3.3-linux-amd64
https://static2.fnnas.com/fnpack/fnpack-1.3.3-linux-arm
https://static2.fnnas.com/fnpack/fnpack-1.3.3-darwin-amd64
https://static2.fnnas.com/fnpack/fnpack-1.3.3-darwin-arm64
https://static2.fnnas.com/fnpack/fnpack-1.3.3-windows-amd64
```

> **1.3.3 Windows 实测打包失败**（`Access is denied`），见 SKILL.md §五。
> 1.2.3 无 `cert` / `--nosign` / `--key` / `--cert`。

## 2. 命令

```bash
fnpack create <appname>                     # 普通应用
fnpack create <appname> --without-ui true   # 无桌面入口
fnpack create <appname> --template docker   # Docker 模板

fnpack build                                # 默认签名（1.3.3）
fnpack build -d <dir>                       # 指定目录
fnpack build --key ./developer.key --cert ./developer.crt
fnpack build --nosign                       # 仅本地调试，不能上架

fnpack cert import -key ./developer.key -crt ./developer.crt
fnpack cert import -crt ./developer.crt     # 同私钥仅更新证书
fnpack cert status
```

## 3. 打包前检查（fnpack 会校验）

| 路径 | 要求 |
|---|---|
| `manifest` | 存在且含必要字段 |
| `config/privilege` | 存在且合法 JSON |
| `config/resource` | 存在且合法 JSON |
| `ICON.PNG` / `ICON_256.PNG` | 存在 |
| `app/` `cmd/` `wizard/` | 目录存在 |
| `app/{desktop_uidir}/` | 声明了 `desktop_uidir` 时必须存在 |

## 4. 签名流程（上架硬要求）

1. 激活开发者中心账号。
2. 生成私钥 + CSR：
   ```bash
   openssl req -new -newkey rsa:2048 -nodes \
     -keyout developer.key -out developer.csr \
     -subj "/CN=fnOS Development/O=fnOS/OU=P1"
   ```
3. 开发者中心上传 `developer.csr`，下载 `developer.crt`。
4. `fnpack cert import -key ./developer.key -crt ./developer.crt`
5. `fnpack build`。

签名后包内自动生成：

```text
META-INF/signature.json
META-INF/checksums.json
META-INF/developer.crt
```

**红线**：

- `developer.key` 只留本地；不进仓库、不进包、不上传。
- 一个开发者同时最多一张有效证书。
- 改内容后重新打包签名；不要改签名包内部文件来"修"问题。
- `--nosign` 包提交会因缺少可信签名被拒。

## 5. appcenter-cli（设备端）

```bash
appcenter-cli install-fpk myapp.fpk
appcenter-cli install-fpk myapp.fpk --env config.env   # 带向导变量
appcenter-cli install-local                            # 从项目目录打包并安装
appcenter-cli default-volume [n]                       # 查看/设置默认安装位置
appcenter-cli list
appcenter-cli start <appname>
appcenter-cli stop <appname>
```

`config.env` 示例：

```ini
wizard_admin_username=admin
wizard_database_type=sqlite
wizard_app_port=8080
wizard_agree_terms=true
```

敏感变量文件不要提交仓库。

## 6. 上架流程

1. 准备开发者账号 + 签名包（`fnpack cert status` / `fnpack build`）。
2. 准备发布材料：签名 `.fpk`、图标、真实界面截图。
3. 在计划支持的 fnOS 版本和架构上测安装/升级/卸载。
4. 开发者中心创建应用（或新版本页），上传 `.fpk`，等待解析。
5. 解析成功后补截图、审核说明，提交审核。
6. 审核通过后**还要点「发布上线」**，版本才面向用户。

## 7. 本仓库打包（改 CI 前看）

```bash
# 本地（1.2.3 无签名；1.3.3 需 --nosign 否则会尝试签名）
bash client/apps/fnos/build-fpk.sh
```

- CI：`.github/workflows/fpk.yml`，版本钉在 `:281-290`。
- 产物：`MeowTV_01_fnos_<arch>_<ver>.fpk`。
- 本仓库特有校验：desc <575 字节、web base `/app/{appname}/`（现为 `/app/com.meow.player/`）、双架构、包体 <45MiB。
- 升级 1.3.3 时：CI 加证书注入（Secrets → 临时文件 → `cert import` → `build` → 删除），
  `build-fpk.sh` 本地默认 `--nosign`，并补 `test -f meow.fpk`（1.3.3 失败仍 exit 0）。
