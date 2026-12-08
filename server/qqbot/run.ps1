$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

if (-not $env:QQ_APPID -or -not $env:QQ_APP_SECRET) {
    Write-Error "QQ_APPID / QQ_APP_SECRET are not set. See README.md."
}

$python = Join-Path $here ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }

while ($true) {
    & $python "bot.py"
    $code = $LASTEXITCODE
    Write-Host "[run] bot exited with code $code; restarting in 5s"
    Start-Sleep -Seconds 5
}
