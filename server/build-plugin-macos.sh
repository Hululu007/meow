#!/bin/sh
# 构建 apiserver 插件（macOS / Linux 版）。
#
# 与 server/build-plugin.ps1 的 1–5 步等价：
#   1. javac 编译 host/src
#   2. fat jar（合并 host/libs/*.jar，排除 spider.jar）
#   3. jlink 裁剪 JRE（模块白名单与 ps1 完全一致）
#   4. dist/（spider.jar 可选，纯壳不阻断）
#   5. manifest + VERSION
#
# 不做的部分：
#   （2026-12-02 起 guard-libs / tools/dex2jar 已补齐，见第 6 步——此前注释说
#   "mac 端极少导 dex 源 / guard-libs 只有 Windows natives"，两条都不成立：
#   dex2jar 纯 Java 跨平台，guard-libs 31 个 jar 无平台 natives）
#
# 用法：
#   JAVA_HOME=/path/to/jdk17 sh server/build-plugin-macos.sh
#   ... --skip-jre      只出 jar（调试用）
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
OUT="$ROOT/build/plugins/apiserver"
TMP="$ROOT/build/.tmp/plugin-build"
SKIP_JRE=0

for arg in "$@"; do
    case "$arg" in
        --skip-jre) SKIP_JRE=1 ;;
        *) echo "未知参数: $arg" >&2; exit 2 ;;
    esac
done

if [ ! -x "${JAVA_HOME:-}/bin/javac" ]; then
    echo "JAVA_HOME 未设置或没有 javac：${JAVA_HOME:-<empty>}" >&2
    exit 1
fi
# JAVA_RUN：交叉产 jre 时用 `arch -x86_64` 包住 x64 JDK 的调用
# （macos-15 是 arm64，x64 的 jlink 需要 Rosetta；探针实测可行）
JAVA_RUN="${JAVA_RUN:-}"
run_java() {
    if [ -n "$JAVA_RUN" ]; then $JAVA_RUN "$@"; else "$@"; fi
}
JAVA="$JAVA_HOME/bin/java"
JAVAC="$JAVA_HOME/bin/javac"
JAR="$JAVA_HOME/bin/jar"
JLINK="$JAVA_HOME/bin/jlink"

echo "JDK: $JAVA_HOME"

# ---------------------------------------------------------------- 1. 编译
echo ""
echo "[1/5] 编译源码..."
rm -rf "$TMP"
mkdir -p "$TMP/classes"
SOURCES="$TMP/sources.txt"
find "$ROOT/host/src" -name '*.java' > "$SOURCES"
echo "  源文件: $(wc -l < "$SOURCES" | tr -d ' ') 个"

# 与 ps1 同：javac 的 unchecked 警告走 stderr，不能当失败
if ! run_java "$JAVAC" -encoding UTF-8 -cp "$ROOT/host/libs/*" -d "$TMP/classes" "@$SOURCES" 2>"$TMP/javac.log"; then
    grep -E '错误|error:' "$TMP/javac.log" || cat "$TMP/javac.log"
    echo "javac 失败" >&2
    exit 1
fi
echo "  编译成功"

# ---------------------------------------------------------------- 2. fat jar
echo ""
echo "[2/5] 打包 fat jar..."
cd "$TMP/classes"
for j in "$ROOT"/host/libs/*.jar; do
    name=$(basename "$j")
    # spider.jar 单独挂 classpath：里面 merge/N/F.class 与 merge/n/f.class 只差大小写，
    # 在大小写不敏感的文件系统（Windows / 默认 APFS）上合并会互相覆盖（ps1 注释详述）。
    [ "$name" = "spider.jar" ] && continue
    rm -rf "$TMP/dep"
    mkdir -p "$TMP/dep"
    unzip -q -o "$j" -d "$TMP/dep"
    # module-info.class 会把 fat jar 变成模块，随后 jar --main-class 报错（ps1 实测）
    find "$TMP/dep" -name 'module-info.class' -delete
    # 签名 jar 的 .SF/.RSA/.DSA 合并后会让运行时抛 Invalid signature file digest
    find "$TMP/dep" -path '*/META-INF/*' \( -name '*.SF' -o -name '*.RSA' -o -name '*.DSA' \) -delete
    cp -R "$TMP/dep/." .
done
# 兜底再清一次（合并过程中可能又带进来）
find . -path '*/META-INF/*' \( -name '*.SF' -o -name '*.RSA' -o -name '*.DSA' \) -delete

mkdir -p "$OUT"
run_java "$JAR" --create --file "$OUT/apiserver.jar" --main-class ApiServer .
echo "  apiserver.jar: $(du -m "$OUT/apiserver.jar" | cut -f1)MB"

# ---------------------------------------------------------------- 3-4. jlink
if [ "$SKIP_JRE" -eq 0 ]; then
    echo ""
    echo "[3/5] jdeps 分析（仅参考）..."
    run_java "$JAVA_HOME/bin/jdeps" --multi-release 17 --ignore-missing-deps --print-module-deps \
        --class-path "$ROOT/host/libs/*" "$OUT/apiserver.jar" 2>&1 | tail -1 | sed 's/^/  jdeps 认为: /'

    # 白名单与 ps1 完全一致：jdeps 漏 jdk.crypto.ec 会 HTTPS 全挂，
    # 且 Class.forName 动态加载的 spider 类 jdeps 看不见。
    MODULES="java.base,java.naming,java.net.http,java.sql,jdk.httpserver,jdk.crypto.ec,jdk.unsupported,java.management,java.security.jgss,java.security.sasl,java.xml,java.logging,jdk.zipfs"
    echo "  使用模块: $MODULES"

    echo ""
    echo "[4/5] jlink 裁剪运行时..."
    rm -rf "$OUT/jre"
    run_java "$JLINK" --add-modules "$MODULES" --strip-debug --no-header-files \
        --no-man-pages --compress=2 --output "$OUT/jre"
    echo "  jre: $(du -sm "$OUT/jre" | cut -f1 | awk '{printf "%.1f", $1}')MB"
else
    echo ""
    echo "[3-4/5] 跳过 jlink（--skip-jre）"
fi

# ---------------------------------------------------------------- 5. 资源 + manifest
echo ""
echo "[5/5] 复制资源与 manifest..."
rm -rf "$OUT/dist"
mkdir -p "$OUT/dist"

# 与 ps1 同：优先 build/dist 的 json 与 spider.jar，其次 host/libs/spider.jar；
# 都没有就是纯壳插件（合法，用户导入源包后补）。
if [ -d "$ROOT/build/dist" ]; then
    find "$ROOT/build/dist" -maxdepth 1 -name '*.json' -exec cp -f {} "$OUT/dist/" \;
    [ -f "$ROOT/build/dist/spider.jar" ] && cp -f "$ROOT/build/dist/spider.jar" "$OUT/dist/spider.jar"
fi
if [ ! -f "$OUT/dist/spider.jar" ] && [ -f "$ROOT/host/libs/spider.jar" ]; then
    cp -f "$ROOT/host/libs/spider.jar" "$OUT/dist/spider.jar"
fi
if [ -f "$OUT/dist/spider.jar" ]; then
    echo "  dist/spider.jar: $(du -m "$OUT/dist/spider.jar" | cut -f1)MB"
else
    echo "  dist/spider.jar: 未包含（纯壳插件）"
fi

cp -f "$ROOT/plugin-manifests/apiserver.manifest.json" "$OUT/manifest.json"

# 版本文件：ApiServer 运行时读它（resolveVersion），不参与编译
VER=$(python3 - "$OUT/manifest.json" <<'PY'
import json, sys
print(json.load(open(sys.argv[1]))["version"])
PY
)
printf '%s' "$VER" > "$OUT/VERSION"
echo "  VERSION: $VER"

# ------------------------------------------------- 6. guard-libs + tools/dex2jar
# 与 ps1 / fpk 的 seed 组装对齐（2026-12-02 补）。此前 mac 包两件都缺：
#   - tools/dex2jar：纯 dex 源（肥猫）在 mac 上靠 Dex2Jvm.convertLocal 转 class，
#     工具缺失 → 原样挂 dex → 41 站全被 siteImplemented 过滤（实测 sites:2）。
#   - guard-libs：31 个 jar 平台无关（unidbg/unicorn jar 内自带 osx_64/osx_arm64
#     natives）；缺它 Guard 加密源全废（GuardShell 只在插件目录找 guard-libs）。
# 不裁剪：trim-guard-libs 白名单没有 darwin target，全量带。
if [ -d "$ROOT/host/guard-libs" ]; then
    rm -rf "$OUT/guard-libs"
    cp -R "$ROOT/host/guard-libs" "$OUT/guard-libs"
    echo "  guard-libs: $(ls "$OUT/guard-libs"/*.jar | wc -l | tr -d ' ') jar"
    # 自检：本平台 natives 真能加载（对齐 ps1 / Dockerfile 的探针；x64 交叉时走 Rosetta）
    if ! run_java "$JAVA" -cp "$OUT/guard-libs/*" jvm.GuardNativeProbe; then
        echo "guard-libs 原生库自检失败" >&2
        exit 1
    fi
else
    echo "host/guard-libs 不存在" >&2
    exit 1
fi
if [ -d "$ROOT/tools/dex2jar/lib" ]; then
    rm -rf "$OUT/tools/dex2jar"
    # cp -R 不创建中间目录：$OUT/tools 必须先建（CI 实测踩过）
    mkdir -p "$OUT/tools"
    cp -R "$ROOT/tools/dex2jar" "$OUT/tools/dex2jar"
    echo "  tools/dex2jar: $(ls "$OUT/tools/dex2jar/lib"/*.jar | wc -l | tr -d ' ') jar"
else
    echo "tools/dex2jar 未找到：先跑 bash deploy/scripts/fetch-dex2jar.sh" >&2
    exit 1
fi

echo ""
echo "完成: $OUT"
ls -la "$OUT"
