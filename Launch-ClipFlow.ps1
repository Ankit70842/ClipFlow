param([switch]$Check, [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$clipflowPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $clipflowPython)) {
    Write-Host 'ClipFlow needs its Python virtual environment. Follow README.md setup instructions.' -ForegroundColor Red
    exit 1
}
$clipflowArguments = @('launcher.py')
if ($Check) { $clipflowArguments += '--check' }
if ($NoBrowser) { $clipflowArguments += '--no-browser' }
& $clipflowPython @clipflowArguments
exit $LASTEXITCODE
