param([ValidateSet('Start','Stop','EnableStartup','DisableStartup')][string]$Action='Start',[int]$Port=8765)
$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
$pythonPath=Join-Path $projectRoot '.venv\Scripts\python.exe'
$launcherPath=Join-Path $projectRoot 'launcher.py'
$startupName='ClipFlowLocal'
$startupKey='HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
if($Port -lt 1024 -or $Port -gt 65535){throw 'Choose port 1024-65535'}
switch($Action){
 'Start' {
  $stopMarker=Join-Path $projectRoot 'data\background.stop'
  Remove-Item -LiteralPath $stopMarker -ErrorAction SilentlyContinue
  try { $health=Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 2; Write-Output "ClipFlow already responds on port $Port"; return } catch {}
  $logFolder=Join-Path $projectRoot 'data';New-Item -ItemType Directory -Path $logFolder -Force | Out-Null
  $supervisorPath=Join-Path $PSScriptRoot 'supervise.ps1'
  Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-WindowStyle','Hidden','-File',('"'+$supervisorPath+'"'),'-Port',"$Port") -WorkingDirectory $projectRoot -WindowStyle Hidden
  Write-Output "ClipFlow starting at http://127.0.0.1:$Port; check data/background.log"
 }
 'Stop' {
  $stopFolder=Join-Path $projectRoot 'data';New-Item -ItemType Directory -Path $stopFolder -Force | Out-Null
  Set-Content -LiteralPath (Join-Path $stopFolder 'background.stop') -Value 'User requested stop'
  try{Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/api/system/shutdown" -Headers @{'X-ClipFlow-Request'='1'} -TimeoutSec 10}catch{Write-Output 'Supervisor stop requested; no responsive local server found.'}
 }
 'EnableStartup' {
  $command='powershell.exe -NoProfile -WindowStyle Hidden -File "'+$PSCommandPath+'" -Action Start -Port '+$Port
  New-Item -Path $startupKey -Force | Out-Null
  New-ItemProperty -Path $startupKey -Name $startupName -Value $command -PropertyType String -Force | Out-Null
  Write-Output 'Enabled optional ClipFlow startup for this Windows user.'
 }
 'DisableStartup' { Remove-ItemProperty -Path $startupKey -Name $startupName -ErrorAction SilentlyContinue; Write-Output 'ClipFlow startup disabled.' }
}
