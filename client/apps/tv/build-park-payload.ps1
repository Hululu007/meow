# 打 TV 的 Park 载荷（node-payload-park.zip）
#
# 为什么单独一个载荷：TV 的 nodejs-mobile 载荷是上游 danmu_api（不能混入我们的
# 文件），而 nodejs-mobile 一进程只能 node_start 一次 —— 所以 park 作为
# 第二个模块解压到 payload/node-park，由 assets/meow-entry.cjs 在同一个
# node 进程里 require（见该文件头注释）。
#
# 内容：park-server.js + park-engine.js + park-host.js + node_modules/linkedom
# 源脚本（39 个 .js）**不打进来**：导入源包时由 Java 下载到 {appData}/park-sources
# （park-engine 的 PARKRT_SOURCES 默认指向那里，见 manifest 与 ApiServer.syncParkSources）。
#
# 用法：pwsh -File client/apps/tv/build-park-payload.ps1
param(
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'
$tvDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $tvDir))   # client/apps/tv -> repo 根
$drpy = Join-Path $repo 'server\drpy'
$out = Join-Path $tvDir 'app\src\main\assets\node-payload-park.zip'
$tmp = Join-Path $repo 'build\.tmp\park-payload'

if ($Clean -and (Test-Path $tmp)) { Remove-Item $tmp -Recurse -Force }
New-Item -ItemType Directory -Force -Path $tmp | Out-Null

foreach ($f in @('park-server.js', 'park-engine.js', 'park-host.js')) {
    $src = Join-Path $drpy $f
    if (-not (Test-Path $src)) { throw "缺少 $src（先提交 Park 引擎）" }
    Copy-Item $src (Join-Path $tmp $f) -Force
}

# 依赖：linkedom（纯 JS，无 WASM —— nodejs-mobile 的 V8 没编 WASM，undici 那类不能进）
$pkg = @'
{ "name": "meow-park-payload", "private": true, "dependencies": { "linkedom": "0.16.11" } }
'@
Set-Content -Path (Join-Path $tmp 'package.json') -Value $pkg -Encoding UTF8

Push-Location $tmp
try {
    npm install --omit=dev --no-audit --no-fund 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'npm install 失败（linkedom）' }
} finally {
    Pop-Location
}

if (Test-Path $out) { Remove-Item $out -Force }
Compress-Archive -Path (Join-Path $tmp '*') -DestinationPath $out -CompressionLevel Optimal

$mb = [math]::Round((Get-Item $out).Length / 1MB, 2)
Write-Host "  park 载荷: ${mb}MB → $out" -ForegroundColor Green
