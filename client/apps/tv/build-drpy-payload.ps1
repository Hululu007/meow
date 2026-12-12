# 打 TV 的 drpy 载荷（node-payload-drpy.zip）
#
# 目的：让 TV 的普通 `.js` 源也能跑在 node 载荷里（和 PC/Docker 同一套 drpy），
# 不再只有 QuickJS 一条路。nodejs-mobile 一进程只能 node_start 一次，所以它
# 和弹幕 / park / hgx 在同一个 node 进程里串起来（见 assets/meow-entry.cjs）。
#
# 内容：server.js / host.js / worker.js / sync-http* / park/hgx 引擎 / lib/ +
# node_modules（cheerio、crypto-js、sync-fetch、linkedom）。
# 与 iOS 的 prepare-drpy-payload.sh 同源；两处都保留 undici 桩（nodejs-mobile
# 的 V8 没编 WASM，cheerio 依赖的真 undici 一加载就抛）。
#
# 用法：pwsh -File client/apps/tv/build-drpy-payload.ps1 [-Clean]
param(
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'
$tvDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $tvDir))   # client/apps/tv -> repo 根
$drpy = Join-Path $repo 'server\drpy'
$out = Join-Path $tvDir 'app\src\main\assets\node-payload-drpy.zip'
# 中间产物放仓库 tmp/（AGENTS §0.1）：build/ 下的脚本会被 verify 当作
# 「构建目录里的一次性脚本」警告，而且 tmp/ 已在 .gitignore。
$tmp = Join-Path $repo 'tmp\build-drpy-payload'

if ($Clean -and (Test-Path $tmp)) { Remove-Item $tmp -Recurse -Force }
New-Item -ItemType Directory -Force -Path $tmp | Out-Null

$files = @(
    'server.js', 'host.js', 'worker.js',
    'sync-http.js', 'sync-http-worker.js',
    # server.js 顶层就 require 了这两个引擎；漏了 drpy 服务直接起不来。
    'park-engine.js', 'park-host.js', 'hgx-engine.js', 'hgx-host.js',
    'package.json', 'package-lock.json'
)
foreach ($f in $files) {
    $src = Join-Path $drpy $f
    if (-not (Test-Path $src)) { throw "缺少 $src（先提交 drpy 运行时）" }
    Copy-Item $src (Join-Path $tmp $f) -Force
}
# 顶层 .js 全量带上：新增引擎 / worker 不再依赖手工清单。
Get-ChildItem (Join-Path $drpy '*.js') -File | ForEach-Object {
    Copy-Item $_.FullName (Join-Path $tmp $_.Name) -Force
}
foreach ($f in @('server.js', 'worker.js', 'host.js', 'sync-http.js', 'sync-http-worker.js')) {
    if (-not (Test-Path (Join-Path $tmp $f))) { throw "TV drpy 载荷缺 $f" }
}
if (-not (Test-Path (Join-Path $drpy 'lib'))) { throw "缺少 $drpy\lib" }
Copy-Item (Join-Path $drpy 'lib') (Join-Path $tmp 'lib') -Recurse -Force

Write-Host '  安装 drpy 依赖（npm ci --omit=dev）…' -ForegroundColor Cyan
Push-Location $tmp
try {
    # npm 的 warn 会写 stderr；PowerShell 5.1 会把它当 NativeCommandError，
    # 在 $ErrorActionPreference=Stop 下直接中断。走 cmd /c 重定向到日志，只看退出码。
    $npmLog = Join-Path $tmp 'npm-ci.log'
    cmd /c "npm ci --omit=dev --ignore-scripts --no-audit --no-fund > `"$npmLog`" 2>&1"
    if ($LASTEXITCODE -ne 0) {
        Get-Content $npmLog -Tail 30 | Write-Host
        throw 'npm ci 失败（检查 server/drpy/package-lock.json）'
    }
} finally {
    Pop-Location
}

# ---- undici 桩：nodejs-mobile 的 V8 没编 WASM，cheerio@1 依赖的真 undici 会抛 ----
$undici = Join-Path $tmp 'node_modules\undici'
if (Test-Path $undici) { Remove-Item $undici -Recurse -Force }
New-Item -ItemType Directory -Force -Path $undici | Out-Null
Set-Content -Path (Join-Path $undici 'package.json') -Encoding UTF8 -Value @'
{ "name": "undici", "version": "0.0.0-tv-stub", "main": "index.js" }
'@
Set-Content -Path (Join-Path $undici 'index.js') -Encoding UTF8 -Value @'
// TV 端内桩：nodejs-mobile 的 V8 无 WASM，真实 undici 一加载就抛。
// drpy 的抓取走 sync-http（worker_threads + http/https），不需要 undici。
function nope() { throw new Error('undici stubbed on TV: use sync-http'); }
module.exports = { fetch: nope, request: nope, Agent: nope, setGlobalDispatcher: nope };
'@

# ---- 裁 sourcemap / 测试目录 / web-streams 多分发格式（与 iOS 同款）----
Get-ChildItem (Join-Path $tmp 'node_modules') -Recurse -File -Filter '*.map' -ErrorAction SilentlyContinue |
    Remove-Item -Force -ErrorAction SilentlyContinue
Get-ChildItem (Join-Path $tmp 'node_modules') -Recurse -Directory -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -in @('test', 'tests', 'docs', 'example', 'examples') } |
    Sort-Object { $_.FullName.Length } -Descending |
    ForEach-Object { Remove-Item $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }
$wsp = Join-Path $tmp 'node_modules\web-streams-polyfill'
if (Test-Path $wsp) {
    foreach ($d in @('es6', 'es2018', 'ponyfill')) {
        $p = Join-Path $wsp $d
        if (Test-Path $p) { Remove-Item $p -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

# ---- 结构自检 ----
foreach ($need in @('server.js', 'node_modules\cheerio\package.json', 'node_modules\sync-fetch\package.json')) {
    if (-not (Test-Path (Join-Path $tmp $need))) { throw "载荷结构不对：缺 $need" }
}

if (Test-Path $out) { Remove-Item $out -Force }
# ★ 不能用 Compress-Archive：它把顶层文件排在 node_modules 之后，Android 的
#   ZipInputStream 解到尾部会丢 entry（park 载荷踩过）。这里显式控制顺序：
#   顶层文件 → lib → node_modules；entry 名统一 '/'。
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::Open($out, 'Create')
try {
    foreach ($f in $files) {
        $p = Join-Path $tmp $f
        if (Test-Path $p) {
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $p, $f, 'Optimal')
        }
    }
    $libDir = Join-Path $tmp 'lib'
    if (Test-Path $libDir) {
        foreach ($file in Get-ChildItem $libDir -Recurse -File) {
            $rel = $file.FullName.Substring($tmp.Length + 1).Replace('\', '/')
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $file.FullName, $rel, 'Optimal')
        }
    }
    $nm = Join-Path $tmp 'node_modules'
    if (Test-Path $nm) {
        foreach ($file in Get-ChildItem $nm -Recurse -File) {
            $rel = $file.FullName.Substring($tmp.Length + 1).Replace('\', '/')
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $file.FullName, $rel, 'Optimal')
        }
    }
} finally { $zip.Dispose() }

$mb = [math]::Round((Get-Item $out).Length / 1MB, 2)
if ($mb -gt 20) {
    Write-Host "  drpy 载荷偏大：${mb}MB > 20MB，先查 node_modules 新增大件" -ForegroundColor Yellow
}
Write-Host "  drpy 载荷: ${mb}MB → $out" -ForegroundColor Green
