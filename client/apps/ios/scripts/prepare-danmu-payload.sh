#!/usr/bin/env bash
# 准备 iOS 端内弹幕载荷（danmu_api）。
#
# 为什么用发布出来的 zip：TV / PC 用的就是同一个包（`danmu-api-1.0.0.zip`），
# 里面是已经裁过的运行期文件（~12MB 压缩 / ~40MB 解开）。直接打进 IPA，
# 首次启动拷到 Documents 就能跑 —— iOS 没有 fork/exec，也不能在沙盒外写文件，
# 但「读包里只读目录 → 拷到容器」这条是允许的。
#
# 产物：
#   client/apps/ios/build/danmu-api/           ← 解开的载荷（含 node_modules）
#   client/apps/ios/build/danmu-api/.payload-version   ← 版本标记（App 用来判断要不要重拷）
#
# 用法：
#   bash client/apps/ios/scripts/prepare-danmu-payload.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../../.." && pwd)"
BUILD="$ROOT/client/apps/ios/build"
CACHE="$BUILD/cache"
OUT="$BUILD/danmu-api"

VERSION="${DANMU_PAYLOAD_VERSION:-1.0.0}"
ZIP_NAME="danmu-api-${VERSION}.zip"
# latest 会跳到最新 release；失败再回退到已知可用的 tag（两处都只改这一行）
URL_LATEST="https://github.com/upchr/meow/releases/latest/download/${ZIP_NAME}"
URL_PINNED="https://github.com/upchr/meow/releases/download/release-v1.2.21/${ZIP_NAME}"

mkdir -p "$CACHE"
ZIP="$CACHE/$ZIP_NAME"
# ★ 每次都重下：发布出来的 zip 文件名固定（danmu-api-1.0.0.zip），内容却随每次
#   发版更新。用本地缓存会让"同一台机器第二次构建"拿到旧包，载荷版本也跟着旧。
if [ -s "$ZIP" ]; then
  rm -f "$ZIP"
fi
echo "[danmu] 下载 $URL_LATEST"
if ! curl -fL --retry 2 --retry-delay 2 -o "$ZIP.part" "$URL_LATEST"; then
  echo "[danmu] latest 失败，回退 $URL_PINNED" >&2
  curl -fL --retry 3 --retry-delay 3 -o "$ZIP.part" "$URL_PINNED"
fi
mv "$ZIP.part" "$ZIP"
echo "[danmu] 载荷包 $(du -h "$ZIP" | cut -f1)"

rm -rf "$OUT"
mkdir -p "$OUT"
unzip -q -o "$ZIP" -d "$OUT"

# 载荷**不裁剪**：发布出来的 zip 已经是 TV/PC 用的那份（构建时已去掉
# @electric-sql / drizzle-orm / @esbuild 等没人引的重型包）。再裁容易踩到
# 动态 import 的依赖 —— 宁可大 40MB，也不要运行时 MODULE_NOT_FOUND。
rm -f "$OUT/build-forward-widget.js" "$OUT/Dockerfile" 2>/dev/null || true

[ -f "$OUT/danmu_api/server.js" ] || { echo "[danmu] 载荷结构不对：缺 danmu_api/server.js" >&2; exit 2; }
[ -d "$OUT/node_modules" ] || { echo "[danmu] 载荷结构不对：缺 node_modules" >&2; exit 2; }

# 加固：让监听地址尊重 DANMU_API_BIND（iOS 壳已设 127.0.0.1）。
# 上游 server-listen-util.js 把 host 写死成 '::' / '0.0.0.0'，等于把 19321/5321
# 暴露到整个局域网。发布出来的 zip 里还是旧代码，这里解包后打补丁；
# PC/TV 的插件构建（server/build-plugin-danmu.ps1）打同一处补丁。
UTIL="$OUT/danmu_api/utils/server-listen-util.js"
if [ -f "$UTIL" ]; then
  sed -i.bak \
    -e "s/host: '::'/host: (process.env.DANMU_API_BIND || '::')/" \
    -e "s/host: '0.0.0.0'/host: (process.env.DANMU_API_BIND || '0.0.0.0')/" \
    "$UTIL"
  rm -f "$UTIL.bak"
  grep -q "DANMU_API_BIND" "$UTIL" || { echo "[danmu] DANMU_API_BIND 补丁未命中" >&2; exit 3; }
  echo "[danmu] listen util patched for DANMU_API_BIND"
fi

# 版本标记用**载荷内容哈希**，不是版本号。
#
# ★ 只写 $VERSION 时，发版换了 zip 内容但文件名不变（danmu-api-1.0.0.zip），
#   App 比对 .payload-version 相同 → 不重拷 → 升级后仍跑旧弹幕载荷。
#   drpy 载荷在 1.5.8 踩过同一个坑（见 prepare-drpy-payload.sh 的注释）。
if command -v shasum >/dev/null 2>&1; then
  H=$(shasum -a 256 "$ZIP" | cut -d' ' -f1)
else
  H=$(sha256sum "$ZIP" | cut -d' ' -f1)
fi
echo "danmu-${H:0:16}" > "$OUT/.payload-version"
du -sh "$OUT"
echo "[danmu] ok: $OUT"
