param([ValidateRange(1024,65535)][int]$Port=8765)
$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
$dataFolder=Join-Path $projectRoot 'data'
New-Item -ItemType Directory -Path $dataFolder -Force | Out-Null
$stopMarker=Join-Path $dataFolder 'background.stop'
$watchdogLock=Join-Path $dataFolder 'background-watchdog.lock'
try{$guard=[IO.File]::Open($watchdogLock,[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)}catch{exit 0}
try{
 $backoffSeconds=5
 while(-not(Test-Path -LiteralPath $stopMarker)){
  foreach($logName in @('background.log','background-error.log')){
   $logPath=Join-Path $dataFolder $logName
   if((Test-Path -LiteralPath $logPath) -and (Get-Item -LiteralPath $logPath).Length -gt 5242880){
    Move-Item -LiteralPath $logPath -Destination ($logPath+'.previous') -Force
   }
  }
  $pythonPath=Join-Path $projectRoot '.venv\Scripts\python.exe'
  $launcherPath=Join-Path $projectRoot 'launcher.py'
  $productionDatabase=Join-Path $dataFolder 'clipflow.db'
  $arguments=@(('"'+$launcherPath+'"'),'--no-browser','--port',"$Port",'--database',('"'+$productionDatabase+'"'))
  $worker=Start-Process -FilePath $pythonPath -ArgumentList $arguments -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $dataFolder 'background.log') -RedirectStandardError (Join-Path $dataFolder 'background-error.log')
  $worker.WaitForExit();$worker.Refresh()
  if($worker.ExitCode -eq 0){break}
  for($remaining=$backoffSeconds;$remaining -gt 0 -and -not(Test-Path -LiteralPath $stopMarker);$remaining--){Start-Sleep -Seconds 1}
  $backoffSeconds=[Math]::Min(300,$backoffSeconds*2)
 }
}finally{$guard.Dispose()}
