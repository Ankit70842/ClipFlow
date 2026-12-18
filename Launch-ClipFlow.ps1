param([switch]$Check, [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$clipflowPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $clipflowPython)) {
    Write-Host 'ClipFlow needs its Python virtual environment. Follow README.md setup instructions.' -ForegroundColor Red
    exit 1
}
if ($Check) {
    & $clipflowPython launcher.py --check
    exit $LASTEXITCODE
}
& (Join-Path $PSScriptRoot 'scripts\background.ps1') -Action Start
if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:8765' }
exit 0
