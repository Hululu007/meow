# 盘点并回收开发用 ApiServer 实例（dev-serve.ps1 起的那些）。
#
# ## 为什么需要它
#
# `dev-serve.ps1` 的 finally 能覆盖"脚本正常结束/抛异常/Ctrl+C"，但盖不住：
#   - ZCode 会话被强关（父 shell 先死，java 已 reparent）
#   - 任务管理器/Stop-Process -Force 杀掉宿主
#   - 会话中途换任务，脚本被丢下
# 这些情况下进程还在监听端口、占着内存。本脚本按「登记表 + 进程命令行」两个
# 判据把它们找出来，默认只报告，`-Apply` 才动手。
#
# ## 为什么不复用
#
# 多会话并行时，复用别人的实例 = 用别人的代码和 data-dir 做验证，结果不可信。
# 所以这里只清理，不做任何"接管/复用"。
#
# ## 用法
#
#   pwsh -NoProfile -File server/host/dev-clean.ps1            # 只报告
#   pwsh -NoProfile -File server/host/dev-clean.ps1 -Apply     # 清登记表里的死条目
#   # 清理未登记的历史实例（默认保留 9979/9981，见 -KeepPorts）
#   pwsh -NoProfile -File server/host/dev-clean.ps1 -Apply -IncludeUnregistered
#
# ## 判据
#
# 登记表条目算活，必须同时满足：PID 存在 + 命令行含 `--port=<登记端口>`。
# 只 PID 存在不够 —— PID 会被系统复用，可能已经变成别的 java 进程。

param(
    [switch]$Apply,
    [switch]$IncludeUnregistered,
    [int[]]$KeepPorts = @(9979, 9981),
    [switch]$Quiet
)

$ErrorActionPreference = 'Stop'

$hostDir = $PSScriptRoot
$repo = Split-Path (Split-Path $hostDir -Parent) -Parent
$regDir = Join-Path $repo 'tmp\dev-instances'

function Get-JavaApiServers {
    Get-CimInstance Win32_Process -Filter "Name='java.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine -match 'ApiServer' -and $_.CommandLine -match '--port=(\d+)' } |
        ForEach-Object {
            [pscustomobject]@{
                Pid         = [int]$_.ProcessId
                Port        = [int]([regex]::Match($_.CommandLine, '--port=(\d+)').Groups[1].Value)
                CommandLine = $_.CommandLine
                Created     = $_.CreationDate
            }
        }
}

# 进程命令行里的 --data-dir 便于人工核对（不参与判活）
function Get-DataDirFromCmd([string]$cmd) {
    $m = [regex]::Match($cmd, '--data-dir=("?)([^"\s]+)\1')
    if ($m.Success) { return $m.Groups[2].Value }
    return ''
}

$rows = @()

# 1) 登记表
$registered = @{}
if (Test-Path $regDir) {
    Get-ChildItem $regDir -Filter '*.json' -File -ErrorAction SilentlyContinue | ForEach-Object {
        try {
            $j = Get-Content $_.FullName -Raw | ConvertFrom-Json
        } catch {
            $rows += [pscustomobject]@{ State = 'BAD-REG'; Port = 0; Pid = 0; Session = ''; DataDir = ''; Detail = "登记文件解析失败: $($_.Name)" }
            return
        }
        $registered[[int]$j.pid] = $j

        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$([int]$j.pid)" -ErrorAction SilentlyContinue
        $javaAlive = $proc -and $proc.CommandLine -and $proc.CommandLine -match "ApiServer" -and $proc.CommandLine -match "--port=$([int]$j.port)\b"
        # dev-serve 被强杀时 java 还活着、登记也在 —— 只按 PID+端口会误判成 LIVE。
        # 登记里有 supervisorPid 就必须一并存活；老登记没这个字段时按旧逻辑放行。
        $supAlive = $true
        if (($j.PSObject.Properties.Name -contains 'supervisorPid') -and $j.supervisorPid) {
            $supAlive = [bool](Get-Process -Id ([int]$j.supervisorPid) -ErrorAction SilentlyContinue)
        }
        if ($javaAlive -and $supAlive) {
            $rows += [pscustomobject]@{ State = 'LIVE'; Port = [int]$j.port; Pid = [int]$j.pid; Session = $j.session; DataDir = $j.dataDir; Detail = '' }
        } elseif ($javaAlive -and -not $supAlive) {
            $rows += [pscustomobject]@{ State = 'ORPHAN'; Port = [int]$j.port; Pid = [int]$j.pid; Session = $j.session; DataDir = $j.dataDir; Detail = 'dev-serve 已退出，java 遗留' }
        } else {
            $rows += [pscustomobject]@{ State = 'STALE'; Port = [int]$j.port; Pid = [int]$j.pid; Session = $j.session; DataDir = $j.dataDir; Detail = '进程已不在或端口不符（登记残留）' }
        }
    }
}

# 2) 未登记实例
$unregistered = Get-JavaApiServers | Where-Object { -not $registered.ContainsKey($_.Pid) }
foreach ($u in $unregistered) {
    $rows += [pscustomobject]@{
        State   = 'UNREG'
        Port    = $u.Port
        Pid     = $u.Pid
        Session = ''
        DataDir = Get-DataDirFromCmd $u.CommandLine
        Detail  = if ($KeepPorts -contains $u.Port) { '保留端口（-KeepPorts）' } else { '无登记（历史遗留或手写启动）' }
    }
}

if ($rows.Count -eq 0) {
    if (-not $Quiet) { Write-Host '没有开发用 ApiServer 实例。' -ForegroundColor Green }
    return
}

if (-not $Quiet) {
    $rows = $rows | Sort-Object Port
    $rows | Format-Table -AutoSize State, Port, Pid, Session, DataDir, Detail
}

$live = @($rows | Where-Object State -eq 'LIVE')
$stale = @($rows | Where-Object State -eq 'STALE')
$orphan = @($rows | Where-Object State -eq 'ORPHAN')
$bad = @($rows | Where-Object State -eq 'BAD-REG')
$unreg = @($rows | Where-Object State -eq 'UNREG')

Write-Host ("[dev-clean] live={0} stale={1} orphan={2} unregistered={3} badReg={4}" -f $live.Count, $stale.Count, $orphan.Count, $unreg.Count, $bad.Count)

if (-not $Apply) {
    Write-Host '[dev-clean] 仅报告。加 -Apply 清理登记残留与孤儿；加 -IncludeUnregistered 一并处理未登记实例。' -ForegroundColor DarkGray
    return
}

# 3) 清理
foreach ($s in $stale) {
    Get-ChildItem $regDir -Filter '*.json' -File | Where-Object {
        try { [int]((Get-Content $_.FullName -Raw | ConvertFrom-Json).pid) -eq $s.Pid } catch { $false }
    } | Remove-Item -Force -ErrorAction SilentlyContinue
    if (-not $Quiet) { Write-Host "[dev-clean] 删除登记残留 pid=$($s.Pid) port=$($s.Port)" }
}

# 有登记但 dev-serve 已死：强杀场景的主要遗留，-Apply 直接回收
foreach ($o in $orphan) {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($o.Pid)" -ErrorAction SilentlyContinue
    if ($p -and $p.CommandLine -match 'ApiServer' -and $p.CommandLine -match "--port=$($o.Port)\b") {
        Stop-Process -Id $o.Pid -Force -ErrorAction SilentlyContinue
        if (-not $Quiet) { Write-Host "[dev-clean] 已杀孤儿 pid=$($o.Pid) port=$($o.Port)（dev-serve 已退出）" }
    }
    Get-ChildItem $regDir -Filter '*.json' -File | Where-Object {
        try { [int]((Get-Content $_.FullName -Raw | ConvertFrom-Json).pid) -eq $o.Pid } catch { $false }
    } | Remove-Item -Force -ErrorAction SilentlyContinue
}
foreach ($b in $bad) {
    if (-not $Quiet) { Write-Host "[dev-clean] 需人工处理: $($b.Detail)" -ForegroundColor Yellow }
}

if ($IncludeUnregistered) {
    foreach ($u in $unreg) {
        if ($KeepPorts -contains $u.Port) { continue }
        # 杀前再核一次命令行，防 PID 复用
        $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($u.Pid)" -ErrorAction SilentlyContinue
        if ($p -and $p.CommandLine -match 'ApiServer' -and $p.CommandLine -match "--port=$($u.Port)\b") {
            Stop-Process -Id $u.Pid -Force -ErrorAction SilentlyContinue
            if (-not $Quiet) { Write-Host "[dev-clean] 已杀未登记实例 pid=$($u.Pid) port=$($u.Port)" }
        }
    }
}

$left = @(Get-JavaApiServers)
Write-Host ("[dev-clean] 剩余 ApiServer 实例: {0}（端口：{1}）" -f $left.Count, (($left | Sort-Object Port | ForEach-Object { $_.Port }) -join ','))
