#!/bin/sh
# 校验 macOS 构建产物（VM 与 CI 共用同一份）。
#
# 断言：
#   1. .app 存在，主二进制架构 = 目标架构
#   2. Info.plist 的 CFBundleIdentifier = com.meow.player
#   3. codesign 能读（未签名/adhoc 也通过，只打印状态）
#   4. dmg 存在、能挂载、内含 .app 与 /Applications 链接
#   5. 可选：插件目录里的可执行文件有 +x（--plugins <dir>）
#
# 用法：
#   sh verify-macos.sh                       # 默认 x86_64
#   TARGET=aarch64-apple-darwin sh verify-macos.sh
#   sh verify-macos.sh --plugins server/build/plugins
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
TARGET="${TARGET:-x86_64-apple-darwin}"
PLUGINS=""
EXPECT_ARCH="x86_64"
case "$TARGET" in
    aarch64-*) EXPECT_ARCH="arm64" ;;
esac

while [ $# -gt 0 ]; do
    case "$1" in
        --plugins) PLUGINS="$2"; shift 2 ;;
        *) echo "未知参数: $1" >&2; exit 2 ;;
    esac
done

BUNDLE="$ROOT/src-tauri/target/$TARGET/release/bundle"
APP=$(find "$BUNDLE/macos" -maxdepth 1 -name '*.app' 2>/dev/null | head -1)
FAIL=0
ok()   { echo "  ok   $1"; }
bad()  { echo "  FAIL $1" >&2; FAIL=1; }

echo "[1] app 与架构"
[ -n "$APP" ] && [ -d "$APP" ] || { echo "找不到 .app（$BUNDLE/macos）" >&2; exit 1; }
echo "  app: $APP"
BIN=$(find "$APP/Contents/MacOS" -maxdepth 1 -type f | head -1)
ARCHS=$(lipo -info "$BIN" 2>/dev/null || true)
echo "  $ARCHS"
echo "$ARCHS" | grep -q "$EXPECT_ARCH" && ok "架构含 $EXPECT_ARCH" || bad "架构不含 $EXPECT_ARCH"

echo "[2] Info.plist"
BID=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$APP/Contents/Info.plist" 2>/dev/null || true)
[ "$BID" = "com.meow.player" ] && ok "CFBundleIdentifier=$BID" || bad "CFBundleIdentifier=$BID"
MINOS=$(/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' "$APP/Contents/Info.plist" 2>/dev/null || true)
[ -n "$MINOS" ] && ok "LSMinimumSystemVersion=$MINOS" || echo "  warn 无 LSMinimumSystemVersion"

echo "[3] 签名"
if codesign -dv "$APP" >/dev/null 2>&1; then
    ok "codesign 可读（$(codesign -dv "$APP" 2>&1 | grep -m1 'Signature' || echo '无 Signature 行')）"
else
    echo "  warn 未签名（P0 允许，用户需右键打开）"
fi

echo "[4] dmg"
DMG=$(find "$BUNDLE/dmg" -maxdepth 1 -name '*.dmg' 2>/dev/null | head -1)
[ -n "$DMG" ] || { bad "找不到 dmg"; }
if [ -n "$DMG" ]; then
    echo "  dmg: $(basename "$DMG") ($(du -m "$DMG" | cut -f1) MB)"
    MNT=$(mktemp -d /tmp/meow-dmg.XXXXXX)
    if hdiutil attach -nobrowse -readonly -mountpoint "$MNT" "$DMG" >/dev/null 2>&1; then
        ok "dmg 挂载成功"
        [ -d "$MNT" ] && find "$MNT" -maxdepth 1 -name '*.app' | grep -q . && ok "dmg 内含 .app" || bad "dmg 内无 .app"
        [ -e "$MNT/Applications" ] && ok "dmg 内含 /Applications 链接" || echo "  warn 无 /Applications 链接"
        hdiutil detach "$MNT" >/dev/null 2>&1 || true
    else
        bad "dmg 挂载失败"
    fi
    rmdir "$MNT" 2>/dev/null || true
fi

echo "[5] 插件可执行位"
if [ -n "$PLUGINS" ]; then
    for f in "$PLUGINS"/apiserver/jre/bin/java "$PLUGINS"/node/node "$PLUGINS"/ffmpeg/ffmpeg; do
        if [ -f "$f" ]; then
            [ -x "$f" ] && ok "$(echo "$f" | sed "s#$PLUGINS/##") 可执行" || bad "$f 缺 +x"
        fi
    done
else
    echo "  skip（未传 --plugins）"
fi

echo ""
if [ "$FAIL" -eq 0 ]; then
    echo "VERIFY OK"
else
    echo "VERIFY FAILED" >&2
    exit 1
fi
