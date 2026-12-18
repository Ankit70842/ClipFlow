param([switch]$SurvivalTest)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$service=New-Object -ComObject 'Schedule.Service'
$service.Connect()
$folder=$service.GetFolder('\')
$task=$service.NewTask(0)
$task.RegistrationInfo.Description='Supervise the existing Zip preview only; no publishing or paid services.'
$task.Principal.UserId=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$task.Principal.LogonType=3
$task.Settings.Enabled=$true
$task.Settings.AllowDemandStart=$true
$task.Settings.DisallowStartIfOnBatteries=$false
$task.Settings.StopIfGoingOnBatteries=$false
$task.Settings.ExecutionTimeLimit='PT0S'
$task.Settings.MultipleInstances=2
$task.Settings.Hidden=$true
$task.Settings.RestartCount=1
$task.Settings.RestartInterval='PT1M'
$action=$task.Actions.Create(0)
$action.Path=Join-Path $root '.venv\Scripts\pythonw.exe'
$action.WorkingDirectory=$root
$action.Arguments='"'+(Join-Path $root 'scripts\zip_supervisor.py')+'"'
$name='ClipFlow-Zip-Preview-Supervisor'
if($SurvivalTest){$name+='-Test';$action.Arguments+=' --survival-test'}
$registered=$folder.RegisterTaskDefinition($name,$task,6,$null,$null,3,$null)
$instance=$registered.Run($null)
Write-Output ('Scheduler launched '+$name+'; instance '+$instance.InstanceGuid)
