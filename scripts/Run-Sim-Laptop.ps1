<#
  Practice on the Windows laptop with the built-in SIMULATED vehicle. No Pi or drone needed.
  Needs Python 3.11+ (python.org installer, "Add to PATH"). ffmpeg is optional (test video).
#>
$ErrorActionPreference = "Stop"
$gcsDir = Split-Path $PSScriptRoot -Parent
Set-Location $gcsDir
$py = if (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { "python" }
if (-not (Test-Path ".venv\Scripts\python.exe")) { & $py -3 -m venv .venv }
& .venv\Scripts\python.exe -m pip install -q -r backend\requirements.txt
$env:GCS_MODE = "sim"
$env:GCS_PORT = "8000"
$env:GCS_TOKEN = [guid]::NewGuid().ToString("N").Substring(0, 16)
$env:ALLOW_VEHICLE_COMMANDS = "true"
$env:GCS_DATA_DIR = Join-Path $gcsDir "data-sim"
if (Get-Command ffmpeg -ErrorAction SilentlyContinue) { $env:CAMERA_MODE = "builtin"; $env:SIM_VIDEO_SOURCE = "testsrc=size=1280x720:rate=15" } else { $env:CAMERA_MODE = "off" }
$url = "http://localhost:8000/?token=$($env:GCS_TOKEN)"
Write-Host "SIMULATED GCS: $url  (Ctrl+C to stop)" -ForegroundColor Magenta
Start-Job -ScriptBlock { param($u) Start-Sleep 4; Start-Process $u } -ArgumentList $url | Out-Null
Set-Location backend
& ..\.venv\Scripts\python.exe -m gcs.main
