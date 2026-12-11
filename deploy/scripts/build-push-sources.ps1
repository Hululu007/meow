# 构建并推送「源导入镜像」（chrplus/meow-sources），**独立于 Docker 三镜像 CI**。
#
# 为什么单独一个脚本：
#   build-push-docker.ps1 是 CI 的 docker job（web/apiserver/drpy/pyrt）用的，
#   每次 release-v* 都会跑。源导入镜像走**自己的版本线**（源包更新跟主壳无关），
#   塞进那条链会让「tag 已存在」挡住正常发版，所以彻底分开。
#
# 版本真源：deploy/docker/default-sources/source-pack.json 的 version 字段。
#   改源包内容 → 升这个字段 → 跑本脚本。**禁止手工 docker tag/push 更大的号**
#   （2.2.0 号大内容旧、2.1.2 号小内容新的混乱就是这么来的）。
#
# 用法：
#   docker login
#   ./build-push-sources.ps1 -User chrplus              # 构建并推送（tag 已存在则拒绝）
#   ./build-push-sources.ps1 -User chrplus -DryRun      # 只构建不推送（导出 OCI tar）
#   ./build-push-sources.ps1 -User chrplus -Rebuild     # 强制重打同版本（慎用）
#
# 需要私仓文件：deploy/docker/Dockerfile.sources / nginx.sources.conf / default-sources/*
# （公开壳仓库没有这些文件，本脚本在公开壳里会明确提示并退出）。

param(
    [Parameter(Mandatory = $true)]
    [string]$User,

    # 仓库名前缀，默认 "meow-" → meow-sources
    [string]$RepoPrefix = "meow-",

    [string]$Platforms = "linux/amd64,linux/arm64",

    # 默认读 source-pack.json 的 version
    [string]$SourcesVersion,

    # 远端已有同 tag 时仍强制重打（默认拒绝：防止静默覆盖用户已拉到的版本）
    [switch]$Rebuild,

    [switch]$NoLatest,
    [switch]$DryRun,

    # builder 名称（docker-container 驱动，支持多架构）
    [string]$Builder = 'meow-multiarch'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$dd = Join-Path $root 'deploy/docker'

# ── 版本真源 ──────────────────────────────────────────────
if (-not $SourcesVersion) {
    $sp = Join-Path $dd 'default-sources/source-pack.json'
    if (-not (Test-Path $sp)) { throw "找不到源包版本真源：$sp" }
    $SourcesVersion = [string](([IO.File]::ReadAllText($sp, [Text.Encoding]::UTF8) | ConvertFrom-Json).version)
}
if (-not $SourcesVersion) { throw 'source-pack.json 缺 version 字段，无法确定源镜像版本' }
if ($SourcesVersion -notmatch '^\d+\.\d+\.\d+$') { throw "版本不是语义化格式：$SourcesVersion" }

$image = "$User/${RepoPrefix}sources"

Write-Host ""
Write-Host "源导入镜像：" -ForegroundColor Cyan
Write-Host "  $image`:$SourcesVersion（真源 source-pack.json）"
Write-Host "架构：$Platforms"
Write-Host "模式：$(if ($DryRun) { '仅构建（不推送）' } else { '构建并推送' })"
Write-Host ""

# ── 检查 ──────────────────────────────────────────────────
Write-Host "[1/4] 检查环境..." -ForegroundColor Yellow

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw '找不到 docker' }

$dockerfile = Join-Path $dd 'Dockerfile.sources'
if (-not (Test-Path $dockerfile)) {
    throw "缺 $dockerfile（源镜像构建需要私仓文件：Dockerfile.sources / nginx.sources.conf / default-sources/*）"
}

docker buildx version *> $null
if ($LASTEXITCODE -ne 0) { throw 'docker buildx 不可用。Docker Desktop 自带；Linux 需装 buildx 插件。' }

# 跨架构构建需要 QEMU 注册
if ($Platforms -match 'arm64') {
    $binfmt = (docker run --rm --privileged tonistiigi/binfmt 2>&1 | Out-String)
    if ($binfmt -notmatch 'aarch64') {
        Write-Host '  注册 arm64 模拟器...' -ForegroundColor DarkYellow
        docker run --rm --privileged tonistiigi/binfmt --install arm64 | Out-Null
        if ($LASTEXITCODE -ne 0) { throw '注册 QEMU 失败（Linux 需 binfmt_misc 支持）' }
    }
    Write-Host '  arm64 模拟器可用' -ForegroundColor Green
}

$isDockerHub = -not ($User -match '[.:/]')
if (-not $DryRun -and $isDockerHub) {
    $cfg = if ($env:USERPROFILE) { Join-Path $env:USERPROFILE '.docker/config.json' }
           else { Join-Path $env:HOME '.docker/config.json' }
    if (-not (Test-Path $cfg)) { throw "找不到 $cfg，请先 docker login" }
    $json = Get-Content $cfg -Raw | ConvertFrom-Json
    $authKeys = @()
    if ($json.auths) { $authKeys = $json.auths.PSObject.Properties.Name }
    if (-not ($authKeys -match 'docker\.io|index\.docker\.io')) {
        throw '未登录 Docker Hub，请先执行：docker login'
    }
    Write-Host '  已登录 Docker Hub' -ForegroundColor Green
}

# ── 防覆盖 ────────────────────────────────────────────────
Write-Host "[2/4] 检查远端 tag..." -ForegroundColor Yellow
$tag = "$image`:$SourcesVersion"
$exists = $false
if (-not $Rebuild) {
    # ★ PS5 会把 native stderr 转成 NativeCommandError，配合上面 Stop 时，
    #   "tag 不存在"（正常业务分支）会直接中断脚本（2026-12-11 实测）。
    #   临时降级到 Continue，与下面读取 inspect 结果那段同一做法。
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & docker buildx imagetools inspect $tag 2>&1 | Out-Null
    $exists = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = $prevEap
}
if ($exists) {
    throw "$tag 已存在。源包内容有更新就升 source-pack.json 的 version；确需重打同版本加 -Rebuild。"
}
Write-Host "  $tag 未占用，可推送" -ForegroundColor Green

# ── builder ───────────────────────────────────────────────
Write-Host "[3/4] 准备 builder..." -ForegroundColor Yellow
if ((docker buildx ls 2>&1 | Out-String) -notmatch $Builder) {
    Write-Host "  创建 builder: $Builder" -ForegroundColor DarkGray
    docker buildx create --name $Builder --driver docker-container --bootstrap | Out-Null
    if ($LASTEXITCODE -ne 0) { throw '创建 builder 失败' }
}
docker buildx use $Builder | Out-Null

# ── 构建 ──────────────────────────────────────────────────
Write-Host "[4/4] 构建 $tag ..." -ForegroundColor Yellow
$buildArgs = @(
    'buildx', 'build',
    '--builder', $Builder,
    '--platform', $Platforms,
    '-f', $dockerfile,
    '-t', $tag
)
if (-not $NoLatest) { $buildArgs += @('-t', "$image`:latest") }
# 关掉 provenance/SBOM：否则多架构清单会多出 unknown/unknown 的 attestation 记录
$buildArgs += @('--provenance=false', '--sbom=false')
if ($DryRun) {
    $tar = Join-Path $root '.tmp/sources-oci.tar'
    New-Item -ItemType Directory -Force -Path (Split-Path $tar) | Out-Null
    $buildArgs += "--output=type=oci,dest=$tar"
}
else {
    $buildArgs += '--push'
}
# context 必须是 deploy/docker（Dockerfile 里 COPY default-sources/ 是相对路径）
$buildArgs += $dd

& docker @buildArgs
if ($LASTEXITCODE -ne 0) { throw 'sources 构建失败' }

# ── 结果 ──────────────────────────────────────────────────
if ($DryRun) {
    Write-Host ''
    Write-Host '演练完成，产物在 .tmp/sources-oci.tar' -ForegroundColor Cyan
    exit 0
}

Write-Host ''
Write-Host '已推送：' -ForegroundColor Green
$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$inspect = docker buildx imagetools inspect $tag 2>&1 | Out-String
if ($LASTEXITCODE -eq 0) {
    $inspect -split "`n" | Select-String 'Platform:' |
        ForEach-Object { Write-Host "  $($_.Line.Trim())" }
}
else {
    Write-Host '  （清单读取失败，稍后可手动 imagetools inspect 确认）' -ForegroundColor DarkYellow
}
$ErrorActionPreference = $prevEap
$global:LASTEXITCODE = 0

Write-Host ''
Write-Host "别人拉取（Docker 自动选架构）：" -ForegroundColor Cyan
Write-Host "  docker pull $image`:$SourcesVersion"
