@echo off
rem Checks the Pi step by step (name, network, SSH, GCS service) without changing anything.
powershell.exe -NoExit -ExecutionPolicy Bypass -File "%~dp0Deploy-GCS.ps1" -CheckOnly
