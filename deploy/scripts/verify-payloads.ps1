# 载荷契约校验。
#
# 为什么需要它（2026-12-12）：
#   drpy 0.9.26 的 `sync-http*.js` 在 Docker/Windows/TV/iOS 各端漏打包，源码、
#   单测、CI 全绿，用户装上去才启动崩溃。根因不是某一次手滑，而是每个端各写一份
#   “要复制哪些文件”的清单，新增文件时必然漂移。
#
# 这份脚本把 `deploy/payloads/<id>.json` 当成唯一契约，做两件事：
#   1. 静态审计：源目录里的每个文件，必须被 include 命中或被 exclude 明确排除；
#      不能出现“谁都没管”的文件（新增文件忘了登记就会在这里红）。
#   2. 产物对账：给定插件 zip 或产物目录时，逐个比对契约里的文件是否真的进包，
#      且内容与源码一致（不是只看 manifest.json 在不在）。
#
# 用法：
#   ./deploy/scripts/verify-payloads.ps1 -AuditOnly
#   ./deploy/scripts/verify-payloads.ps1 -ArtifactDir server/release
#   ./deploy/scripts/verify-payloads.ps1 -Unit drpy -Zip server/release/drpy-0.1.10.zip
#
# 退出码：0 = 通过；非 0 = 有 FAIL。

param(
    # 只做源目录覆盖审计，不检查构建产物
    [switch]$AuditOnly,
    # 插件 zip 所在目录（按契约里的 artifact 通配符找）
    [string]$ArtifactDir = '',
    # 只校验一个契约 id（配合 -Zip 使用）
    [string]$Unit = '',
    # 只校验这些契约 id（逗号分隔；build-plugins -Only 时传同样的列表）
    [string[]]$Only,
    # 显式校验某个 zip
    [string]$Zip = '',
    # 只输出错误；给 verify.ps1 用
    [switch]$Quiet
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$contractDir = Join-Path $root 'deploy\payloads'

function Write-Info([string]$Text) {
    if (-not $Quiet) { Write-Host $Text -ForegroundColor DarkGray }
}

function Read-Contract([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { throw "契约不存在：$Path" }
    $c = [IO.File]::ReadAllText($Path, [Text.Encoding]::UTF8) | ConvertFrom-Json
    foreach ($k in @('id', 'source', 'include', 'required')) {
        if (-not $c.$k) { throw "契约缺字段 $k：$Path" }
    }
    return $c
}

function Test-Match([string]$Rel, $Patterns) {
    foreach ($p in @($Patterns)) {
        if (-not $p) { continue }
        if ($Rel -like $p) { return $true }
    }
    return $false
}

# 返回：Exists / Files（include 命中且未 exclude）/ Unclaimed（两边都没命中）
function Get-ContractFiles($C) {
    $src = Join-Path $root $C.source
    if (-not (Test-Path -LiteralPath $src)) {
        if ($C.optionalSource) {
            return [pscustomobject]@{ Exists = $false; Files = @(); Unclaimed = @() }
        }
        throw "源目录不存在：$($C.source)"
    }

    $files = New-Object System.Collections.Generic.List[string]
    $unclaimed = New-Object System.Collections.Generic.List[string]
    $stack = New-Object System.Collections.Stack
    $stack.Push($src)

    while ($stack.Count -gt 0) {
        $dir = [string]$stack.Pop()
        foreach ($f in Get-ChildItem -LiteralPath $dir -File -Force) {
            $rel = $f.FullName.Substring($src.Length + 1).Replace('\', '/')
            if (Test-Match $rel $C.exclude) { continue }
            if (Test-Match $rel $C.include) { $files.Add($rel) }
            else { $unclaimed.Add($rel) }
        }
        foreach ($d in Get-ChildItem -LiteralPath $dir -Directory -Force) {
            $rel = $d.FullName.Substring($src.Length + 1).Replace('\', '/')
            # 目录也先看 exclude：命中就整棵剪掉，避免把 node_modules 走一遍
            if (Test-Match ($rel + '/') $C.exclude) { continue }
            $stack.Push($d.FullName)
        }
    }

    return [pscustomobject]@{
        Exists = $true
        Files = @($files | Sort-Object)
        Unclaimed = @($unclaimed | Sort-Object)
    }
}

function Get-NormalizedHash([byte[]]$Bytes) {
    # 跨平台 checkout 的换行可能被 Git 改成 CRLF；打包保留 staging 字节，
    # 但契约要校验的是源码内容，不是 Windows 换行噪音。比较前统一 LF。
    $bom = ($Bytes.Length -ge 3 -and $Bytes[0] -eq 0xEF -and $Bytes[1] -eq 0xBB -and $Bytes[2] -eq 0xBF)
    $start = if ($bom) { 3 } else { 0 }
    $text = [Text.Encoding]::UTF8.GetString($Bytes, $start, $Bytes.Length - $start)
    $text = $text -replace "`r`n", "`n"
    $text = $text -replace "`r", "`n"
    $normalized = (New-Object System.Text.UTF8Encoding($false)).GetBytes($text)
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $hash = $sha.ComputeHash($normalized)
        return ([BitConverter]::ToString($hash) -replace '-', '').ToLowerInvariant()
    } finally {
        $sha.Dispose()
    }
}

function Get-ZipEntryHash($Entry) {
    $stream = $Entry.Open()
    try {
        $ms = New-Object System.IO.MemoryStream
        $stream.CopyTo($ms)
        return Get-NormalizedHash $ms.ToArray()
    } finally {
        $stream.Dispose()
    }
}

function Assert-SourceContract($C) {
    $info = Get-ContractFiles $C
    if (-not $info.Exists) {
        return "跳过（源目录不存在，可选）：$($C.id)"
    }
    if ($info.Unclaimed.Count -gt 0) {
        throw ("$($C.id) 有未归属文件（既没 include、也没 exclude）：`n       " +
               ($info.Unclaimed -join "`n       ") +
               "`n       => 在 deploy/payloads/$($C.id).json 里决定它进包还是排除")
    }
    $missing = @()
    foreach ($rel in @($C.required)) {
        # manifest.json 等生成文件不在源码里，产物校验时再查
        if ($rel -eq 'manifest.json') { continue }
        if (-not (Test-Path -LiteralPath (Join-Path (Join-Path $root $C.source) $rel))) {
            $missing += $rel
        }
    }
    if ($missing.Count -gt 0) {
        throw ("$($C.id) 必需文件不在源码里：`n       " + ($missing -join "`n       "))
    }
    return "$($C.id)：$($info.Files.Count) 个文件已归属"
}

function Assert-ZipContract($C, [string]$ZipPath) {
    if (-not (Test-Path -LiteralPath $ZipPath)) { throw "zip 不存在：$ZipPath" }
    $info = Get-ContractFiles $C
    if (-not $info.Exists) { return "跳过（源目录不存在，可选）：$($C.id)" }

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $ZipPath).Path)
    try {
        $entries = @{}
        foreach ($e in $zip.Entries) {
            if ($e.FullName.EndsWith('/')) { continue }
            $entries[$e.FullName.Replace('\', '/')] = $e
        }

        $bad = @()
        foreach ($rel in @($C.required)) {
            if (-not $entries.ContainsKey($rel)) { $bad += "缺必需文件 $rel" }
        }

        # compare 为空 = 比对所有 include 命中的源码文件；有 compare 时只比对列出的模式
        $compare = if ($C.compare) {
            @($info.Files | Where-Object { Test-Match $_ $C.compare })
        } else {
            @($info.Files)
        }
        # npm ci / npm install 会重写 lock（换行、resolved 字段），它不是源码事实，
        # 不能逐字节比；但 required 里仍然要求存在。
        if ($C.compareExclude) {
            $compare = @($compare | Where-Object { -not (Test-Match $_ $C.compareExclude) })
        }
        foreach ($rel in $compare) {
            if (-not $entries.ContainsKey($rel)) {
                $bad += "缺源码文件 $rel"
                continue
            }
            $srcPath = Join-Path (Join-Path $root $C.source) $rel
            $srcBytes = [IO.File]::ReadAllBytes($srcPath)
            $srcHash = Get-NormalizedHash $srcBytes
            $zipHash = Get-ZipEntryHash $entries[$rel]
            if ($srcHash -ne $zipHash) { $bad += "内容不一致 $rel" }
        }

        if ($bad.Count -gt 0) {
            throw ("$($C.id) 产物对账失败：$ZipPath`n       " + ($bad -join "`n       "))
        }
        return "$($C.id)：$ZipPath（$($compare.Count) 个文件与源码一致）"
    } finally {
        $zip.Dispose()
    }
}

if (-not (Test-Path -LiteralPath $contractDir)) { throw "契约目录不存在：deploy/payloads" }
$contracts = @(Get-ChildItem -LiteralPath $contractDir -Filter '*.json' -File |
    ForEach-Object { Read-Contract $_.FullName } |
    Sort-Object id)

if ($Only -and $Only.Count -gt 0) {
    $contracts = @($contracts | Where-Object { $Only -contains $_.id })
    if ($contracts.Count -eq 0) { throw "没有匹配 -Only 的契约：$($Only -join ',')" }
}

if ($Unit) {
    $contracts = @($contracts | Where-Object { $_.id -eq $Unit })
    if ($contracts.Count -eq 0) { throw "没有契约：$Unit" }
}

if ($Zip) {
    if (-not $Unit) { throw '-Zip 必须配合 -Unit 使用' }
    $msg = Assert-ZipContract $contracts[0] $Zip
    if (-not $Quiet) { Write-Host "OK  $msg" -ForegroundColor Green }
    exit 0
}

$messages = @()
foreach ($c in $contracts) {
    try {
        $messages += Assert-SourceContract $c
    } catch {
        throw "载荷契约审计失败：`n       $($_.Exception.Message)"
    }
}

if (-not $AuditOnly) {
    if (-not $ArtifactDir) { throw '需要 -ArtifactDir，或显式给 -AuditOnly' }
    if (-not (Test-Path -LiteralPath $ArtifactDir)) { throw "产物目录不存在：$ArtifactDir" }
    foreach ($c in $contracts) {
        if (-not $c.artifact) { continue }
        $info = Get-ContractFiles $c
        if (-not $info.Exists) { continue }
        $zips = @()
        foreach ($pat in @($c.artifact)) {
            $zips += @(Get-ChildItem -LiteralPath $ArtifactDir -Filter $pat -File -ErrorAction SilentlyContinue)
        }
        $zips = @($zips | Sort-Object FullName -Unique)
        if ($zips.Count -eq 0) {
            if ($c.optionalSource -or $c.optionalArtifact) {
                $messages += "跳过（没有产物，可选）：$($c.id)"
                continue
            }
            throw "找不到 $($c.id) 的产物（$($c.artifact)）：$ArtifactDir"
        }
        # 多架构/多版本时逐个校验；同名多份说明目录混了旧产物，直接报出来
        foreach ($z in $zips) {
            try {
                $messages += Assert-ZipContract $c $z.FullName
            } catch {
                throw "载荷产物校验失败：`n       $($_.Exception.Message)"
            }
        }
    }
}

foreach ($m in $messages) { Write-Info "  $m" }
if (-not $Quiet) {
    Write-Host "载荷契约校验通过（$($contracts.Count) 份契约）" -ForegroundColor Green
}
exit 0
