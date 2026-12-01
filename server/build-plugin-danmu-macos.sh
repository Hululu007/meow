#!/bin/sh
# 构建 danmu-api 插件（macOS / Linux）。对等 server/build-plugin-danmu.ps1。
#
# 产物：
#   build/plugins/danmu-api/{manifest.json, danmu_api/, node_modules/, config/, package.json}
#   build/plugins/node/node          ← 内嵌运行时（danmu 的 execFallback 找 ../node/node）
#
# 前置：research/upstream/danmu_api 已 `npm install --omit=dev`（纯 JS 依赖）。
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SRC="$ROOT/../research/upstream/danmu_api"
OUT="$ROOT/build/plugins/danmu-api"
NODE_OUT="$ROOT/build/plugins/node"

[ -f "$SRC/danmu_api/server.js" ] || { echo "缺少 $SRC/danmu_api/server.js" >&2; exit 1; }
[ -d "$SRC/node_modules" ] || { echo "缺少 node_modules，请先在 $SRC 跑 npm install --omit=dev" >&2; exit 1; }

NATIVE=$(find "$SRC/node_modules" -name '*.node' 2>/dev/null | wc -l | tr -d ' ')
[ "$NATIVE" = "0" ] && echo "  纯 JS 依赖" || echo "  警告：$NATIVE 个原生模块（跨机器可能不兼容）"

rm -rf "$OUT"
mkdir -p "$OUT"

# 复制运行所需：排除点开头的仓库文件与部署/测试目录（与 ps1 的 exclude 一致）
(
    cd "$SRC"
    tar cf - \
        --exclude='.*' \
        --exclude='node-functions' --exclude='netlify' \
        --exclude='vercel.json' --exclude='netlify.toml' \
        --exclude='wrangler.toml' --exclude='edgeone.json' \
        --exclude='forward' --exclude='test' --exclude='tests' \
        . 2>/dev/null
) | ( cd "$OUT" && tar xf - )

# 裁掉从不引用的重型包（ps1 实测：116MB → 47MB）
for d in '@electric-sql' 'drizzle-orm' '@esbuild'; do
    [ -e "$OUT/node_modules/$d" ] && { rm -rf "$OUT/node_modules/$d"; echo "  裁剪 $d"; }
done

# DANMU_API_BIND 补丁：上游把 host 写死 '::' / '0.0.0.0'，会忽略绑定地址
UTIL="$OUT/danmu_api/utils/server-listen-util.js"
if [ -f "$UTIL" ]; then
    python3 - "$UTIL" <<'PY'
import sys
p = sys.argv[1]
s = open(p, encoding='utf-8').read()
s = s.replace("host: '::'", "host: (process.env.DANMU_API_BIND || '::')")
s = s.replace("host: '0.0.0.0'", "host: (process.env.DANMU_API_BIND || '0.0.0.0')")
open(p, 'w', encoding='utf-8').write(s)
PY
    grep -q 'DANMU_API_BIND' "$UTIL" || { echo "DANMU_API_BIND 补丁未命中" >&2; exit 1; }
    echo "  listen util patched"
else
    echo "  警告：未找到 server-listen-util.js，跳过补丁"
fi

# 内嵌 node（优先用 PATH 上的 node；VM/CI 都已装）
mkdir -p "$NODE_OUT"
if [ ! -x "$NODE_OUT/node" ]; then
    NODE_BIN=$(command -v node || true)
    [ -n "$NODE_BIN" ] || { echo "找不到 node，无法内嵌（用户机器需自备 node）" >&2; exit 1; }
    cp "$NODE_BIN" "$NODE_OUT/node"
fi
chmod +x "$NODE_OUT/node"
echo "  node: $(du -m "$NODE_OUT/node" | cut -f1)MB"

cp "$ROOT/plugin-manifests/danmu-api.manifest.json" "$OUT/manifest.json"

SIZE=$(du -sm "$OUT" | cut -f1)
echo "完成: $OUT (${SIZE}MB)"
