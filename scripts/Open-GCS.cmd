@echo off
rem Opens the last deployed GCS address (saved by Deploy-GCS.ps1).
if not exist "%~dp0..\gcs_url.txt" ( echo Run Deploy-GCS.cmd first. & pause & exit /b 1 )
set /p URL=<"%~dp0..\gcs_url.txt"
start "" "%URL%"
