# Mission 2 detector model

YOLOv8n trained on the team laptop (RTX 4050) on 25 Oct 2026 with
`training/laptop/run_training.bat`. `config.yaml` loads `models/best_ncnn_model` on the Pi.

| File | Use |
| --- | --- |
| `best_ncnn_model/` | NCNN export that runs on the Raspberry Pi 5 (copy to `~/aerothon_m2/models/best_ncnn_model`) |
| `best.pt` | PyTorch weights (laptop testing with `training/laptop/screen_detect.py`, or retraining) |
| `training_report/` | `args.yaml` (all training arguments), `report.json` (dataset and accuracy), curves and a validation batch |

## Training setup

| Setting | Value |
| --- | --- |
| Base model | `yolov8n.pt` (Ultralytics 8.4.189) |
| Classes | `obstacle`, `gate`, `gate_square`, `qr` |
| Image size / epochs / batch | 640 / 60 / 16 |
| Seed / optimizer / lr0 | 0 / auto / 0.01 |
| Data | 5,628 real gate images and 4,162 real QR images from Roboflow Universe (sources listed in `report.json`), plus 4,000 synthetic AeroTHON images from `training/synth.py` |

## Accuracy

| Split | Precision | Recall | mAP50 | mAP50-95 |
| --- | --- | --- | --- | --- |
| Validation | 0.918 | 0.913 | 0.908 | 0.806 |
| Test | 0.953 | 0.971 | 0.970 | 0.849 |

These numbers come from the dataset splits only. The model has **not** been tested on the real
venue boards, banners and QR codes yet. Re-shoot them at the venue (`src/capture.py`) and retrain
if you can.

## Licences

The model was trained with Ultralytics YOLO, which is **AGPL-3.0**. The weights in this folder and
the scripts that import `ultralytics` fall under its terms, not the MIT licence of the rest of the
repository. Each Roboflow Universe dataset has its own licence; see the dataset pages listed in
`report.json`.
