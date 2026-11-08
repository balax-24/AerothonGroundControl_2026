<#
  The laptop GCS. Works with no Pi, no drone and no internet.
    -Mode offline (default): planning, saved missions, logs, documentation, and live status of the Pi
                             (reachability + GCS service) with Retry. No flight controller.
    -Mode sim              : the built-in SIMULATED vehicle (clearly labelled). Never talks to real hardware.
  You can also switch offline <-> simulator from Settings > Connections.
  Needs Python 3.11+ (python.org installer, "Add to PATH"). ffmpeg is optional (simulated test video).
  Listens on this laptop only (127.0.0.1), so it is not exposed on the Wi-Fi.
#>
param(
    [ValidateSet("offline", "sim")][string]$Mode = "offline",
    [string]$PiHost,
    [int]$SshPort = 0,
    [int]$GcsPort = 0,
    [int]$Port = 8000
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "GcsCommon.ps1")
$gcsDir = $script:GcsDir
Set-Location $gcsDir
$cfg = Get-GcsSettings
if ($PiHost) { $cfg.PiHost = $PiHost.Trim() }
if ($SshPort) { $cfg.SshPort = $SshPort }
if ($GcsPort) { $cfg.GcsPort = $GcsPort }
$e = Test-ValidHost $cfg.PiHost
if ($e) { Write-Warning "$e. The Pi will not be monitored; set it in Settings > Connections."; $cfg.PiHost = "" }

$dataDir = Join-Path $gcsDir "data-laptop"
New-Item -ItemType Directory -Force -Path $dataDir | Out-Null
$tokenFile = Join-Path $dataDir "laptop_token.txt"

# Already running? Open it instead of starting a second backend on the same port.
$h = Test-GcsHealth "127.0.0.1" $Port 2
if ($h.Ok -and (Test-Path $tokenFile)) {
    $tok = (Get-Content $tokenFile -Raw).Trim()
    Write-Host "The laptop GCS is already running ($($h.Mode)). Opening it." -ForegroundColor Green
    Start-Process "http://localhost:$Port/?token=$tok"
    exit 0
} elseif ($h.Ok) {
    Write-Host "Something already answers on port $Port. Close it, or run with -Port 8100." -ForegroundColor Red
    exit 1
}

$py = $null
foreach ($c in @("py", "python", "python3")) { if (Get-Command $c -ErrorAction SilentlyContinue) { $py = $c; break } }
if (-not $py) { Write-Host "Python 3.11+ is not installed. Install it from python.org (tick 'Add to PATH')." -ForegroundColor Red; exit 1 }
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating the Python environment (first run only)..."
    if ($py -eq "py") { & py -3 -m venv .venv } else { & $py -m venv .venv }
    if ($LASTEXITCODE -ne 0) { Write-Host "Could not create .venv (exit $LASTEXITCODE)." -ForegroundColor Red; exit 1 }
}
& .venv\Scripts\python.exe -m pip install -q -r backend\requirements.txt
if ($LASTEXITCODE -ne 0) {
    & .venv\Scripts\python.exe -c "import fastapi, uvicorn, pymavlink, psutil" 2>$null
    if ($LASTEXITCODE -ne 0) { Write-Host "pip could not install the packages (no internet?). Connect once to install; later runs work offline." -ForegroundColor Red; exit 1 }
    Write-Host "pip could not update packages (offline?); using the ones already installed." -ForegroundColor Yellow
}

$token = [guid]::NewGuid().ToString("N").Substring(0, 20)
[System.IO.File]::WriteAllText($tokenFile, $token)
$env:GCS_MODE = $Mode
$env:GCS_ROLE = "laptop"
$env:GCS_HOST = "127.0.0.1"
$env:GCS_PORT = "$Port"
$env:GCS_TOKEN = $token
$env:GCS_DATA_DIR = $dataDir
$env:PI_HOST = $cfg.PiHost
$env:PI_SSH_PORT = "$($cfg.SshPort)"
$env:PI_GCS_PORT = "$($cfg.GcsPort)"
# Only the built-in simulator can ever be commanded from the laptop: this backend never opens a real flight controller.
$env:ALLOW_VEHICLE_COMMANDS = "true"
if (Get-Command ffmpeg -ErrorAction SilentlyContinue) { $env:CAMERA_MODE = "builtin"; $env:SIM_VIDEO_SOURCE = "testsrc=size=1280x720:rate=15" } else { $env:CAMERA_MODE = "off" }

$url = "http://localhost:$Port/?token=$token"
$label = if ($Mode -eq "sim") { "SIMULATED" } else { "OFFLINE (Pi: $(if ($cfg.PiHost) { $cfg.PiHost } else { 'not monitored' }))" }
Write-Host "Laptop GCS $label : $url   (Ctrl+C to stop)" -ForegroundColor $(if ($Mode -eq "sim") { "Magenta" } else { "Cyan" })
# open the browser once the backend answers (no fixed sleep)
Start-Job -ScriptBlock {
    param($u, $p)
    for ($i = 0; $i -lt 60; $i++) {
        try { $r = Invoke-WebRequest -Uri "http://127.0.0.1:$p/api/health" -TimeoutSec 1 -UseBasicParsing; if ($r.StatusCode -eq 200) { Start-Process $u; return } } catch { }
        Start-Sleep -Milliseconds 500
    }
} -ArgumentList $url, $Port | Out-Null
Set-Location backend
& ..\.venv\Scripts\python.exe -m gcs.main
