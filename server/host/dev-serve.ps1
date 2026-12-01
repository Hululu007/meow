# 起一个**一次性**开发后端实例：不复用、不共享、退出即回收。
#
# ## 为什么需要它
#
# 2026-11-30 到 12-01 实测留下 7 个孤儿 ApiServer（19981/19983/19984/9978/
# 9979/9980/30010），原因是会话里手写 `(java ... &)`：Windows 没有"终端退出
# 杀进程组"的语义，父 shell 一死，java 就 reparent 成孤儿，端口和内存一直占着。
#
# 多会话并行开发时**不能复用**别人的实例 —— 它跑的是别人的代码和 data-dir，
# 复用会把两边的验证结果搅在一起。所以这里的策略是：每个会话起自己的，
# 端口从 19800-19899 里挑空闲的，data-dir 强制放在仓库 tmp/ 下，退出时由
# finally 杀掉。
#
# ## 用法
#
#   # 前台跑（推荐配合 run_in_background），Ctrl+C 或超时自动回收
#   pwsh -NoProfile -File server/host/dev-serve.ps1 -DataDir tmp/2026-12-01-xxx/inst
#
#   # 指定端口（仍会校验空闲）
#   ... -DataDir tmp/... -Port 19820
#
# 调用方拿 stdout 里的 `PORT=` 行；健康检查通过后才输出。
#
# ## 为什么 DataDir 必须显式传
#
# 默认落到仓库 data/ 会把开发数据和用户数据混在一起（之前就发生过：
# 测试实例读写主 data，站点表被改）。所以这里强制要求，并且只允许仓库 tmp/ 下。

param(
    [Parameter(Mandatory = $true)][string]$DataDir,
    [int]$Port = 0,
    [int]$Xmx = 512,
    [int]$TimeoutMinutes = 60,
    [string]$Session = $(if ($env:ZCODE_SESSION_ID) { $env:ZCODE_SESSION_ID } else { "pid-$PID" })
)

$ErrorActionPreference = 'Stop'

$hostDir = $PSScriptRoot                              # <repo>/server/host
$repo = Split-Path (Split-Path $hostDir -Parent) -Parent
$tmpRoot = [IO.Path]::GetFullPath((Join-Path $repo 'tmp'))
$dataFull = [IO.Path]::GetFullPath($(if ([IO.Path]::IsPathRooted($DataDir)) { $DataDir } else { Join-Path $repo $DataDir }))

# 只允许 tmp/ 下：防止把开发实例指到 data/、release/ 或工作区外
if (-not $dataFull.StartsWith($tmpRoot, [StringComparison]::OrdinalIgnoreCase)) {
    throw "DataDir 必须位于仓库 tmp/ 下：$tmpRoot`n收到：$dataFull"
}

if (-not (Test-Path $dataFull)) { New-Item -ItemType Directory -Path $dataFull -Force | Out-Null }
$regDir = Join-Path $tmpRoot 'dev-instances'
if (-not (Test-Path $regDir)) { New-Item -ItemType Directory -Path $regDir -Force | Out-Null }

function Test-PortFree([int]$p) {
    $listener = $null
    try {
        $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $p)
        $listener.Start()
        return $true
    } catch {
        return $false
    } finally {
        if ($listener) { $listener.Stop() }
    }
}

if ($Port -ne 0) {
    if (-not (Test-PortFree $Port)) { throw "端口 $Port 已被占用（不复用别人的实例，换一个或留空自动挑）" }
} else {
    # 从会话 hash 的位置开始扫，降低两个会话同时探测到同一个端口的概率。
    # 光靠"探测后释放"仍有 TOCTOU 窗口，最终由下面的 health dataDir 校验兜底。
    $start = 19800 + ([math]::Abs($Session.GetHashCode()) % 100)
    $candidates = if ($start -le 19800) { @(19800..19899) } else { @(($start..19899) + (19800..($start - 1))) }
    $Port = ($candidates | Where-Object { Test-PortFree $_ } | Select-Object -First 1)
    if (-not $Port) { throw '19800-19899 没有空闲端口' }
}

$java = if ($env:JAVA_HOME) { Join-Path $env:JAVA_HOME 'bin\java.exe' } else { $null }
if (-not $java -or -not (Test-Path $java)) {
    $cmd = Get-Command java -ErrorAction SilentlyContinue
    if (-not $cmd) { throw '找不到 java（JAVA_HOME 或 PATH）' }
    $java = $cmd.Source
}

# classes/ 是 javac 产物；缺了先编，避免起了个空壳。
# 不走 build.bat：那个批处理是 UTF-8 无 BOM，cmd 按 GBK 读会把中文注释拆坏
# （实测 sources.gen.txt 生成为空 → javac 报「无源文件」），在 PowerShell 里
# 直接生成文件清单更可靠。
if (-not (Test-Path (Join-Path $hostDir 'classes\ApiServer.class'))) {
    Write-Host '[dev-serve] classes/ 缺失，直接 javac 编译' -ForegroundColor Yellow
    $javac = Join-Path (Split-Path $java -Parent) 'javac.exe'
    if (-not (Test-Path $javac)) { $javac = 'javac' }
    $srcs = Get-ChildItem (Join-Path $hostDir 'src') -Recurse -Filter '*.java' -File |
        ForEach-Object { $_.FullName }
    if (-not $srcs) { throw 'src/ 下没有 .java 文件' }
    $listFile = Join-Path $hostDir 'sources.gen.txt'
    # 必须无 BOM：javac 读 @file 时会把 UTF-8 BOM 当成文件名的一部分
    [IO.File]::WriteAllLines($listFile, [string[]]$srcs, (New-Object System.Text.UTF8Encoding($false)))
    $classesDir = Join-Path $hostDir 'classes'
    if (-not (Test-Path $classesDir)) { New-Item -ItemType Directory -Path $classesDir -Force | Out-Null }
    Push-Location $hostDir
    try {
        & $javac -encoding UTF-8 -cp 'libs/*' -d classes "@$listFile"
        if ($LASTEXITCODE -ne 0) { throw 'javac 编译失败' }
    } finally {
        Pop-Location
        Remove-Item $listFile -Force -ErrorAction SilentlyContinue
    }
}

$outLog = Join-Path $dataFull 'dev-server.out.log'
$errLog = Join-Path $dataFull 'dev-server.err.log'
$args = @(
    '-Dfile.encoding=UTF-8',
    '-XX:+UnlockDiagnosticVMOptions',
    '-XX:-BytecodeVerificationRemote',
    "-Xms64m", "-Xmx${Xmx}m",
    '-cp', 'classes;libs/*',
    'ApiServer',
    "--port=$Port",
    "--data-dir=$dataFull"
)

Write-Host "[dev-serve] java=$java"
Write-Host "[dev-serve] port=$Port data=$dataFull"
$proc = Start-Process -FilePath $java -ArgumentList $args -WorkingDirectory $hostDir `
    -RedirectStandardOutput $outLog -RedirectStandardError $errLog `
    -PassThru -WindowStyle Hidden

$reg = [ordered]@{
    pid       = $proc.Id
    port      = $Port
    dataDir   = $dataFull
    session   = $Session
    java      = $java
    startedAt = (Get-Date).ToString('o')
    outLog    = $outLog
    # dev-clean 用：supervisor（本 pwsh）死了但 java 还活着 = 强杀遗留的孤儿，
    # 不能因为「PID + 端口都对得上」就当成 LIVE。
    supervisorPid = $PID
}
$regFile = Join-Path $regDir ("{0}.json" -f $proc.Id)
$reg | ConvertTo-Json | Set-Content -Path $regFile -Encoding UTF8

$deadline = (Get-Date).AddMinutes($TimeoutMinutes)
$healthy = $false
try {
    # 等健康：最多 45 秒，进程提前退出就直接失败
    $healthDeadline = (Get-Date).AddSeconds(45)
    $conflict = $null
    while ((Get-Date) -lt $healthDeadline) {
        if ($proc.HasExited) { throw "ApiServer 启动即退出（code=$($proc.ExitCode)），看 $errLog" }
        try {
            $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri "http://127.0.0.1:$Port/api/health"
            if ($r.StatusCode -eq 200) {
                $h = $r.Content | ConvertFrom-Json
                $sameData = $h.dataDir -and (([string]$h.dataDir).TrimEnd('\') -ieq $dataFull.TrimEnd('\'))
                if ($sameData -and $h.ok) { $healthy = $true; break }
                # 同端口上活着的是别的实例：并发探测撞了，不能当成自己的。
                # 用标志跳出，不能在这里 throw —— 会被同一个 try 的 catch 吞掉。
                if ($h.ok -and -not $sameData) {
                    $conflict = "端口 $Port 上的 ApiServer 不是本实例（dataDir=$($h.dataDir)），并发抢占，重跑一次"
                    break
                }
            }
        } catch { }
        Start-Sleep -Milliseconds 400
    }
    if ($conflict) { throw $conflict }
    if (-not $healthy) { throw "45 秒内 /api/health 未就绪，看 $errLog" }

    Write-Host "[dev-serve] ready  PORT=$Port PID=$($proc.Id)"
    Write-Host "[dev-serve] 登记：$regFile（dev-clean.ps1 -List 可查）"

    # 前台保持：进程退出、超时、Ctrl+C 都会走到 finally
    while ((Get-Date) -lt $deadline) {
        if ($proc.HasExited) { break }
        Start-Sleep -Seconds 2
    }
    if (-not $proc.HasExited) { Write-Host "[dev-serve] 达到 TimeoutMinutes=$TimeoutMinutes，回收" -ForegroundColor Yellow }
} finally {
    if (-not $proc.HasExited) {
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        # 端口句柄不是瞬间释放，给一点时间再删登记
        Start-Sleep -Milliseconds 300
    }
    Remove-Item $regFile -Force -ErrorAction SilentlyContinue
    Write-Host "[dev-serve] 已回收 port=$Port pid=$($proc.Id)"
}
