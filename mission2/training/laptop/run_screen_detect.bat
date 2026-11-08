@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python -c "import mss" 2>nul || pip install mss
python screen_detect.py %*
pause
