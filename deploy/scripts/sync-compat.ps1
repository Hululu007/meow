# 把 server/drpy/lib/compat.js 同步到 TV 的 assets。
#
# 为什么需要：这份兼容层被 Node（require）和 TV QuickJS（eval）同时加载，
# 但两处运行时的文件位置不同。源码只保留 server/drpy/lib/compat.js 一份，
# TV 那份是构建期副本；本脚本负责复制，verify.ps1 负责比对 sha256。
#
# 用法：
#   ./deploy/scripts/sync-compat.ps1          # 复制（改完 compat.js 跑一次）
#   ./deploy/scripts/sync-compat.ps1 -Check   # 只校验两份是否一致（CI/verify 用）

param([switch]$Check)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$src = Join-Path $root 'server\drpy\lib\compat.js'
$dst = Join-Path $root 'client\apps\tv\app\src\main\assets\js\lib\compat.js'

if (-not (Test-Path $src)) { throw "找不到源文件：$src" }

if ($Check) {
    if (-not (Test-Path $dst)) {
        throw "TV assets 缺 compat.js：$dst（跑 deploy/scripts/sync-compat.ps1）"
    }
    $srcHash = (Get-FileHash $src -Algorithm SHA256).Hash
    $dstHash = (Get-FileHash $dst -Algorithm SHA256).Hash
    if ($srcHash -ne $dstHash) {
        throw "compat.js 两份不一致（src=$($srcHash.Substring(0,12))… dst=$($dstHash.Substring(0,12))…）；跑 deploy/scripts/sync-compat.ps1"
    }
    "compat.js 同步一致（$($srcHash.Substring(0,12))…）"
    exit 0
}

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
Copy-Item $src $dst -Force
"已同步 compat.js → $dst"
