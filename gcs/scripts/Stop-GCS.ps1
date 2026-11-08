param([string]$PiHost, [string]$PiUser, [int]$SshPort = 0)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "GcsCommon.ps1")
$cfg = Get-GcsSettings
if ($PiHost) { $cfg.PiHost = $PiHost }
if ($PiUser) { $cfg.PiUser = $PiUser }
if ($SshPort) { $cfg.SshPort = $SshPort }
$r = Invoke-Native "ssh" @("-p", "$($cfg.SshPort)", "-o", "ConnectTimeout=10", "-t", "$($cfg.PiUser)@$($cfg.PiHost)", "sudo systemctl stop aerothon-gcs; systemctl is-active aerothon-gcs || true") -Console
if ($r.Code -eq 0) {
    Write-Host "AeroTHON GCS stopped on $($cfg.PiHost). (It starts again at the next boot unless you run: sudo systemctl disable aerothon-gcs)"
} else {
    $f = Get-SshFailure "" $r.Code
    Write-Host "Could not stop the GCS on $($cfg.PiHost) (exit $($r.Code), $($f.Category)). Test-Pi.cmd shows which step fails." -ForegroundColor Red
}
Read-Host "Press Enter to close this window"
