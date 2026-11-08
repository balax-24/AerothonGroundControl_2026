@echo off
REM Train another model on the SAME prepared dataset (no download, no Roboflow key).
REM Example:  run_more_training.bat --name v8n_b --weights work\runs\v8n\weights\best.pt --epochs 60 --batch 32
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python -c "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)" 2>nul
if errorlevel 1 pip install --force-reinstall torch torchvision --index-url https://download.pytorch.org/whl/cu128
python train_local.py --api-key none --reuse-data %*
pause
