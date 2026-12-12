# 载荷契约（payload contract）

这里回答一个问题：**某个插件的源码目录里，哪些文件应该进分发包？**

2026-12-12 的 drpy 0.9.26 事故（Docker/Windows/TV/iOS 都漏了 `sync-http*.js`）
不是某一次手滑，而是每个端各写一份“复制哪些文件”的清单。清单会漂移，新增文件
就会被静默漏掉。现在把“文件集”收敛到这里：**一份契约，所有端共用**。

## 文件

| 文件 | 对应单元 | 源目录 |
|---|---|---|
| `drpy.json` | drpy 插件、Docker drpy、TV/iOS drpy 载荷 | `server/drpy` |
| `pyrt.json` | pyrt 插件、Docker pyrt、TV/iOS Python 运行时 | `server/pyrt` |
| `park.json` | TV Park/HGhubX 载荷 | `server/drpy` 的共享引擎子集 |
| `danmu.json` | danmu 插件（可选，源码不入库） | `research/upstream/danmu_api` |

`deploy/units.json` 里每个插件用 `payload` 指向契约；没有契约的单元必须写
`payloadWhy` 说明原因（如 apiserver 全量编译、ffmpeg 单文件）。

## 字段

```json
{
  "id": "drpy",
  "source": "server/drpy",
  "include": ["*"],
  "exclude": ["tests/*", "node_modules/*"],
  "required": ["server.js", "sync-http.js", "manifest.json"],
  "compare": ["server.js", "sync-http.js"],
  "artifact": ["drpy-*.zip", "*_drpy_*.zip"],
  "optionalSource": false,
  "optionalArtifact": false
}
```

- `include` / `exclude`：PowerShell 通配符；`*` 可以跨目录，所以 `"*"` = 整棵树。
- **不变量**：源目录里的每个文件，必须被 `include` 命中，或被 `exclude` 明确排除。
  两边都没命中的文件 = “谁都没管”，`verify.ps1` 直接 FAIL。
- `required`：产物里必须存在的文件。`manifest.json` 这类生成文件只查存在。
- `compare`：要和源码逐字节比对的文件；不写则比对所有 `include` 命中的源码文件。
  生成文件（如 Park 的精简 `package.json`）不要放进 `compare`。
- `compareExclude`：从 `compare` 里排除的模式。目前只用于 `package-lock.json`：
  `npm ci/install` 会重写 lock 的换行和 resolved 字段，它不是源码事实；但
  `required` 里仍要求它存在。
- `artifact`：本地/CI 产物的文件名通配符，可写多个（兼容 `drpy-*.zip` 与
  `MeowTV_04_win_drpy_*.zip`）。
- `optionalSource`：源码不入库（danmu），不存在时跳过而不是红。
- `optionalArtifact`：插件本身可选（pyrt 在无 Python 构建机上会跳过），没有产物时跳过。

## 三个门禁

```powershell
# 1. 静态审计：源文件是否都被契约覆盖（verify.ps1 每次都会跑）
./deploy/scripts/verify-payloads.ps1 -AuditOnly

# 2. 插件产物对账：zip 里每个文件是否真在、内容是否和源码一致
./deploy/scripts/verify-payloads.ps1 -ArtifactDir server/release

# 3. TV 入库载荷对账（zip 与源码逐字节比）
python client/apps/tv/check-payload.py
```

`build-plugins.ps1` 在生成 packages 清单后会跑第 2 步；`release.ps1` 在插件
步骤后再跑一次；CI `_plugins.yml` 在缓存命中时也会跑（缓存不能绕过）。
`release.yml` 的 publish 在“继承上一版资产”之后还会跑一次第 2 步，防止
“源码变了但继承判定误以为没变”的错包进入 Release。

## 新增文件时怎么做

1. 普通运行期文件放在 `source` 目录下：`include` 是整棵树时会自动进包。
2. 如果它是测试/私有源/缓存：在 `exclude` 里明确排除。
3. 如果它只属于某个子载荷（如 Park 共享引擎）：确认 `include` 模式能命中；
   命中不了就加模式，不能让它处于“未归属”状态。
4. 跑 `./deploy/scripts/verify.ps1 -Fast`；再跑对应端的构建脚本。
5. **不需要为了“文件进了包”而强行升版本**：版本号仍按现有规则走
   （`check-plugin-versions.ps1` 只在源码相对上一版有改动时要求升版本）。
   契约校验看内容，不看版本号；没改内容的插件可以继续用旧版本。

## 各端现在怎么取文件

- Windows drpy/pyrt：整棵源目录复制（排除测试/依赖/私有源），再装依赖。
- macOS drpy/pyrt：整棵源目录复制（排除测试/依赖/私有源），再装依赖。
- Docker drpy/pyrt：`COPY server/<id>/ ./`，`.dockerignore` 排除测试/依赖/私有源。
- TV drpy：整棵源目录复制，再 `npm ci`，zip 里带全部非 `node_modules` 文件。
- TV park：按 `*-engine.js` / `*-host.js` / `sync-http*.js` 模式取共享引擎。
- iOS drpy/python：整棵源目录复制，再按端上约束裁剪/打桩。
- TV python：Gradle `syncPyrtPayload` 整目录同步到 `generated/python`。

任何一端再出现“手写文件清单”，都应改成“整目录 + 排除”或从本目录契约取，
否则下一次新增文件还会重演。
