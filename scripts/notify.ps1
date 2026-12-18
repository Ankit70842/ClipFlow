param([ValidateRange(1024,65535)][int]$Port=8765,[ValidateRange(1,300)][int]$Count=1,[string]$Title='ClipFlow needs attention',[string]$Message='')
$ErrorActionPreference='Stop'
$noticeText=if($Message){$Message}else{"$Count actions need review. Open http://127.0.0.1:$Port"}
$noticeLog=Join-Path (Split-Path -Parent $PSScriptRoot) 'data\notification-delivery.jsonl'
function Write-NoticeLog([string]$Stage,[string]$Details='') {
 try {
  $entry=@{time=[DateTime]::UtcNow.ToString('o');title=$Title;stage=$Stage;details=$Details}|ConvertTo-Json -Compress
  Add-Content -LiteralPath $noticeLog -Value $entry -Encoding UTF8
 } catch {}
}
$toastAccepted=$false
try {
 $noticeApp='ClipFlow.Local'
 $noticeKey='HKCU:\Software\Classes\AppUserModelId\'+$noticeApp
 New-Item -Path $noticeKey -Force|Out-Null
 New-ItemProperty -Path $noticeKey -Name DisplayName -Value 'ClipFlow' -PropertyType String -Force|Out-Null
 New-ItemProperty -Path $noticeKey -Name ShowInSettings -Value 1 -PropertyType DWord -Force|Out-Null
 [Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]|Out-Null
 [Windows.UI.Notifications.ToastNotification,Windows.UI.Notifications,ContentType=WindowsRuntime]|Out-Null
 [Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]|Out-Null
 $noticeXml=New-Object Windows.Data.Xml.Dom.XmlDocument
 $safeTitle=[System.Security.SecurityElement]::Escape($Title)
 $safeText=[System.Security.SecurityElement]::Escape($noticeText)
 $noticeXml.LoadXml("<toast duration=`"long`"><visual><binding template=`"ToastGeneric`"><text>$safeTitle</text><text>$safeText</text></binding></visual><audio silent=`"true`"/></toast>")
 $noticeToast=[Windows.UI.Notifications.ToastNotification]::new($noticeXml)
 $noticeToast.ExpirationTime=[DateTimeOffset]::Now.AddMinutes(10)
 [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($noticeApp).Show($noticeToast)
 $toastAccepted=$true
 Write-NoticeLog 'toast_submitted' 'Windows accepted the request; visibility is not guaranteed.'
} catch {Write-NoticeLog 'toast_failed' $_.Exception.Message}
# Focus Assist suppression cannot be detected reliably: job outcomes also get a popup.
$important=$Title -match '(?i)complet|ready|fail|error|test|install|attention|waiting|stopped'
if($important -or -not $toastAccepted) {
 try {
  Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class ClipFlowNotice {
 [DllImport("user32.dll",CharSet=CharSet.Unicode)]
 public static extern int MessageBoxW(IntPtr owner,string text,string caption,uint type);
}
'@
  try {[System.Media.SystemSounds]::Exclamation.Play()} catch {}
  Write-NoticeLog 'popup_requested' 'Audible, topmost popup; dismiss with OK.'
  $noticeResult=[ClipFlowNotice]::MessageBoxW([IntPtr]::Zero,$noticeText+"`n`nClipFlow: http://127.0.0.1:$Port",$Title,0x00050040)
  if($noticeResult -eq 0){throw 'Windows could not create the desktop popup'}
  Write-NoticeLog 'popup_acknowledged'
 } catch {Write-NoticeLog 'popup_failed' $_.Exception.Message;exit 1}
}
