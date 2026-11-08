@echo off
REM ===== Ignite Knights 4.0 - YOLOv8n training on this laptop (RTX 4050) =====
REM Double-click this file. First run installs everything (~3 GB download, 10 min).
REM Training takes about 2-3 hours. Keep the laptop plugged in and awake.
cd /d "%~dp0"
title AeroTHON YOLOv8n training

where py >nul 2>nul
if %errorlevel%==0 (set PY=py -3) else (set PY=python)
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Install Python 3.11 from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH", then run this file again.
  pause
  exit /b 1
)

if not exist .venv (
  echo === Creating Python environment ===
  %PY% -m venv .venv || goto :fail
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
echo === Installing PyTorch with CUDA (CUDA 12.8: RTX 40xx and 50xx) ===
python -c "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)" 2>nul
if errorlevel 1 (
  pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128 || goto :fail
)
pip install ultralytics roboflow opencv-python pyyaml ncnn pnnx onnx onnxslim || goto :fail
python -c "import torch; print('CUDA available:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"

echo.
echo Paste your Roboflow PRIVATE API key (roboflow.com - Settings - API Keys) and press Enter.
echo (Right-click pastes in this window. The key is only used for downloading the datasets.)
set /p RFKEY=Roboflow key:
if "%RFKEY%"=="" goto :fail

python train_local.py --api-key %RFKEY% %*
if errorlevel 1 goto :fail
echo.
echo ===== FINISHED. Result: work\aerothon_v8n_model.zip  -  send report.json to Claude =====
explorer work
pause
exit /b 0

:fail
echo.
echo ===== Something failed - copy the last 30 lines of this window and send them to Claude =====
pause
exit /b 1
