param([string]$PiHost = "ignite.local", [string]$PiUser = "ignite")
$ErrorActionPreference = "Stop"
& ssh -t "$PiUser@$PiHost" "sudo systemctl stop aerothon-gcs && systemctl is-active aerothon-gcs || true"
Write-Host "AeroTHON GCS stopped on $PiHost. (It starts again at the next boot unless you run: sudo systemctl disable aerothon-gcs)"
Read-Host "Press Enter to close this window"
