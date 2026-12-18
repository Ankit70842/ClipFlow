param([Parameter(Mandatory=$true)][string]$JobId)
$ErrorActionPreference='Stop'
$cleanupRoot=[IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$reportPath=Join-Path $cleanupRoot 'data\ai-video\wan5b-cleanup-report.json'
$rev='72d507536e49e624208efd04c565632ac581dea3'
$checkpointRoot=".tools\wangp\src\WanGP-$rev\ckpts"
$targets=@(
 "$checkpointRoot\wan2.2_text2video_5B_quanto_mbf16_int8.safetensors",
 "$checkpointRoot\wan2.2_text2video_5B_quanto_mbf16_int8.safetensors.partial",
 "$checkpointRoot\wan2.2_text2video_5B_quanto_mbf16_int8.safetensors.complete.json",
 "$checkpointRoot\Wan2.2_VAE.safetensors",
 "$checkpointRoot\Wan2.2_VAE.safetensors.partial",
 "$checkpointRoot\Wan2.2_VAE.safetensors.complete.json",
 "$checkpointRoot\umt5-xxl\models_t5_umt5-xxl-enc-quanto_int8.safetensors",
 "$checkpointRoot\umt5-xxl\models_t5_umt5-xxl-enc-quanto_int8.safetensors.partial"
)
# Only individually verified duplicate wheel files; never delete a whole cache directory.
$verifiedCachePath=Join-Path $cleanupRoot 'data\ai-video\verified-cache-cleanup.json'
if(Test-Path -LiteralPath $verifiedCachePath) {
 $verifiedCache=Get-Content -LiteralPath $verifiedCachePath -Raw|ConvertFrom-Json
 foreach($wheel in $verifiedCache.verified_redundant_wheels) {
  if($wheel.path -notmatch '^\.tools\\wangp\\pip-cache\\.+\.body$' -or $wheel.proof -ne 'Wheel METADATA matches installed package version in retained WanGP CUDA environment'){throw 'Unverified cache deletion request'}
  $targets+=$wheel.path
 }
}
$deleted=@();$reclaimed=[long]0;$workerGuard=$null
function Save-CleanupReport([string]$Status,[string]$Failure='') {
 $report=@{job_id=$JobId;status=$Status;deleted=$deleted;reclaimed_bytes=$reclaimed;reclaimed_gib=[math]::Round($reclaimed/1GB,3);error=$Failure;updated_at=[DateTime]::UtcNow.ToString('o');preserved='WanGP source, Python/CUDA environment, DreamShaper, narration models, reference image, diagnostic logs, videos, databases, credentials and learning history';replacement='LTX-Video 2B 0.9.8 Distilled FP8 with separate T5-XXL 1.1 INT8';downloads_started=$false}
 $report|ConvertTo-Json -Depth 6|Set-Content -LiteralPath $reportPath -Encoding UTF8
}
try {
 # Exclusive sharing proves the old Wan coordinator is not using any checkpoint.
 $workerGuard=[IO.File]::Open((Join-Path $cleanupRoot '.tools\wangp\worker.lock'),[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)
 foreach($relative in $targets) {
  $target=[IO.Path]::GetFullPath((Join-Path $cleanupRoot $relative))
  if(-not $target.StartsWith($cleanupRoot+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Cleanup target escaped workspace'}
  if(-not(Test-Path -LiteralPath $target)){continue}
  $ancestor=$target
  while($ancestor -ne $cleanupRoot) {
   if((Get-Item -LiteralPath $ancestor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw "Refusing reparse-point target: $ancestor"}
   $ancestor=Split-Path -Parent $ancestor
  }
  $entry=Get-Item -LiteralPath $target -Force
  if($entry.PSIsContainer){throw 'Directory deletion is prohibited by this narrow cleanup'}
  $bytes=[long]$entry.Length
  Remove-Item -LiteralPath $target -Force
  $reclaimed+=$bytes;$deleted+=@{path=$relative;bytes=$bytes};Save-CleanupReport 'running'
 }
 Save-CleanupReport 'completed'
 $workerGuard.Dispose();$workerGuard=$null
 & (Join-Path $PSScriptRoot 'notify.ps1') -Title 'ClipFlow cleanup completed' -Message ("Reclaimed {0:N2} GiB. WanGP/CUDA, existing content and diagnostics preserved. Replacement model awaits download approval." -f ($reclaimed/1GB))
} catch {
 Save-CleanupReport 'failed' $_.Exception.Message
 & (Join-Path $PSScriptRoot 'notify.ps1') -Title 'ClipFlow cleanup failed' -Message ($_.Exception.Message+' See data/ai-video/wan5b-cleanup-report.json. No replacement downloads started.')
 exit 1
} finally {if($workerGuard){$workerGuard.Dispose()}}
