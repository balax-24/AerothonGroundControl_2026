@echo off
rem Laptop GCS in OFFLINE mode: planning, saved missions, logs and Pi status. No Pi needed.
powershell.exe -NoExit -ExecutionPolicy Bypass -File "%~dp0Run-GCS-Laptop.ps1" -Mode offline
