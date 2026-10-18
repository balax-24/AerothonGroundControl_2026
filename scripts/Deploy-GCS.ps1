<#
  Deploy (or update) the AeroTHON GCS on the Raspberry Pi and open it in the browser.
  Double-click Deploy-GCS.cmd, or run:  powershell -ExecutionPolicy Bypass -File Deploy-GCS.ps1
  Same Pi / user / Wi-Fi as Start-Aerothon.ps1. SSH asks for the Pi password a few times
  (set up an SSH key to avoid that).
#>
param(
    [string]$PiHost = "ignite.local",
    [string]$PiUser = "ignite",
    [switch]$SkipCameraNetwork
)
$ErrorActionPreference = "Stop"
trap {
    Write-Host "`nDeploy stopped: $($_.Exception.Message)" -ForegroundColor Red
    Read-Host "Press Enter to close this window"
    break
}
$gcsDir = Split-Path $PSScriptRoot -Parent
$parent = Split-Path $gcsDir -Parent
$gcsName = Split-Path $gcsDir -Leaf
$target = "$PiUser@$PiHost"

if (-not (Test-Path (Join-Path $gcsDir "frontend\dist\index.html"))) { throw "frontend\dist is missing. Build it first (see README)." }
$port = Test-NetConnection -ComputerName $PiHost -Port 22 -InformationLevel Quiet -WarningAction SilentlyContinue
if (-not $port) { throw "SSH on $PiHost is not reachable. Check the Pi is on the same Wi-Fi and SSH is enabled." }

Write-Host "Packing $gcsDir ..."
$tgz = Join-Path $env:TEMP "aerothon_gcs.tgz"
if (Test-Path $tgz) { Remove-Item $tgz }
& tar -czf $tgz -C $parent `
    --exclude="$gcsName/frontend/node_modules" --exclude="$gcsName/data" --exclude="$gcsName/data-sim" `
    --exclude="$gcsName/.env" --exclude="$gcsName/.venv" --exclude="__pycache__" --exclude="$gcsName/gcs_url.txt" $gcsName
if ($LASTEXITCODE -ne 0) { throw "tar failed" }

Write-Host "The old camera panel (pi_manual.py) also opens the flight-controller port, so it is stopped first."
& ssh -4 $target "pkill -f '[p]ython3 -u pi_manual.py' && echo 'Stopped pi_manual.py' || echo 'pi_manual.py was not running'"
& scp -4 -- $tgz "${target}:/tmp/aerothon_gcs.tgz"
if ($LASTEXITCODE -ne 0) { throw "Copy to Pi failed." }

Write-Host "Installing on the Pi (may ask for the sudo password)..."
& ssh -4 -t $target "mkdir -p ~/aerothon_gcs && tar -xzf /tmp/aerothon_gcs.tgz -C ~/aerothon_gcs --strip-components=1 && rm /tmp/aerothon_gcs.tgz && bash ~/aerothon_gcs/scripts/install_pi.sh && sudo systemctl restart aerothon-gcs"
if ($LASTEXITCODE -ne 0) { throw "Install on the Pi failed. Check the messages above." }

if (-not $SkipCameraNetwork) {
    # Same camera-Ethernet setup as Start-Aerothon.ps1 (SIYI A8 Mini on 192.168.144.x).
    $ethAddress = & ssh -4 $target "nmcli -g IP4.ADDRESS device show eth0"
    if ($LASTEXITCODE -eq 0 -and ($ethAddress -contains "192.168.144.10/24")) {
        Write-Host "Pi camera Ethernet is already 192.168.144.10."
    } else {
        Write-Host "Setting the Pi camera Ethernet address (Wi-Fi stays the default route)."
        $remoteNet = "sudo -v && printf '%s\n' 'network:' '  version: 2' '  ethernets:' '    eth0:' '      dhcp4: false' '      dhcp6: false' '      addresses: [192.168.144.10/24]' '      optional: true' | sudo tee /etc/netplan/99-aerothon-camera.yaml >/dev/null && sudo chmod 600 /etc/netplan/99-aerothon-camera.yaml && sudo netplan generate && sudo netplan apply"
        & ssh -4 -t $target $remoteNet
        for ($i = 0; $i -lt 20; $i++) {
            if (Test-NetConnection -ComputerName $PiHost -Port 22 -InformationLevel Quiet -WarningAction SilentlyContinue) { break }
            Start-Sleep -Seconds 1
        }
    }
}

$token = (& ssh -4 $target "grep '^GCS_TOKEN=' ~/aerothon_gcs/.env | cut -d= -f2-").Trim()
$gcsPort = (& ssh -4 $target "grep '^GCS_PORT=' ~/aerothon_gcs/.env | cut -d= -f2-").Trim()
if (-not $gcsPort) { $gcsPort = "8000" }
$url = "http://${PiHost}:${gcsPort}/?token=$token"
[System.IO.File]::WriteAllText((Join-Path $gcsDir "gcs_url.txt"), $url)

Write-Host "Waiting for the GCS..."
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "http://${PiHost}:${gcsPort}/api/health" -TimeoutSec 2 -UseBasicParsing
        if ($r.StatusCode -eq 200) { $ready = $true; Write-Host $r.Content; break }
    } catch { Start-Sleep -Seconds 1 }
}
if (-not $ready) { Write-Warning "GCS did not answer yet. On the Pi: journalctl -u aerothon-gcs -n 80" }
Write-Host "GCS URL (keep private, saved in gcs_url.txt): $url" -ForegroundColor Green
Start-Process $url
Read-Host "Press Enter to close this window"
