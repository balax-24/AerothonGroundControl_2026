@echo off
rem SkyScan Field Setup - starts the app and opens it in the browser.
cd /d "%~dp0"
start "" http://localhost:8765
python server.py
pause
