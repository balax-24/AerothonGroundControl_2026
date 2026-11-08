AeroTHON YOLOv8n training on your laptop (RTX 4050)
===================================================
1. Install Python 3.11 (python.org) - tick "Add python.exe to PATH".  Update the NVIDIA driver.
2. Double-click run_training.bat
3. When asked, paste your Roboflow Private API key (Settings -> API Keys) and press Enter.
4. Wait ~2-3 h (first run downloads ~3 GB of packages + the datasets).
5. Result: work\aerothon_v8n_model.zip
     weights\best_ncnn_model   -> copy to the Pi:  ~/aerothon_m2/models/best_ncnn_model
     weights\best.pt           -> the PyTorch model (keep it)
     report.json               -> accuracy per class - send it to Claude
     results.png, confusion_matrix.png, val_batch*_pred.jpg -> for your report

Options (add after the .bat name in a terminal):
   run_training.bat --epochs 30          faster (~1.2 h), a bit less accurate
   run_training.bat --batch 8            if you get "CUDA out of memory"
