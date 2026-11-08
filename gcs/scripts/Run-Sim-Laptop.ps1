<#
  Practice on the Windows laptop with the built-in SIMULATED vehicle. No Pi or drone needed.
  Same as Run-GCS-Laptop.ps1 -Mode sim (kept so existing shortcuts keep working).
#>
param([int]$Port = 8000)
& (Join-Path $PSScriptRoot "Run-GCS-Laptop.ps1") -Mode sim -Port $Port
