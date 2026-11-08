"""Train the obstacle detector on a FREE Google Colab GPU, then export for the Raspberry Pi 5.

Colab: Runtime -> Change runtime type -> T4 GPU. Then in a cell:
    !pip install -q ultralytics
    from google.colab import drive; drive.mount('/content/drive')
    !python train.py --data /content/drive/MyDrive/aerothon/dataset/data.yaml

Dataset folder (YOLO format, e.g. exported from Roboflow "YOLOv11"):
    dataset/data.yaml   images/train images/val images/test   labels/train labels/val labels/test

Output: runs/obstacle/weights/best.pt and best_ncnn_model/ -> copy best_ncnn_model to the Pi
        at ~/aerothon_m2/models/best_ncnn_model
"""
import argparse
import sys

from ultralytics import YOLO

ap = argparse.ArgumentParser()
ap.add_argument("--data", required=True)
ap.add_argument("--imgsz", type=int, default=640)
ap.add_argument("--epochs", type=int, default=200)
ap.add_argument("--model", default="yolo11n.pt", help="n = fastest on Pi 5; s = more accurate, ~2.5x slower")
ap.add_argument("--min-recall", type=float, default=0.95)
a = ap.parse_args()

model = YOLO(a.model)
model.train(
    data=a.data, imgsz=a.imgsz, epochs=a.epochs, patience=50, batch=32,
    project="runs", name="obstacle", exist_ok=True,
    # augmentation matched to outdoor drone footage
    hsv_h=0.01, hsv_s=0.5, hsv_v=0.4,        # sun / shade changes; small hue so colours stay true
    degrees=8, translate=0.1, scale=0.5,      # drone roll/pitch and distance changes
    fliplr=0.5, flipud=0.0, mosaic=1.0, close_mosaic=20, mixup=0.05,
)

best = YOLO("runs/obstacle/weights/best.pt")
split = "test"
try:
    m = best.val(data=a.data, split="test", imgsz=a.imgsz, conf=0.5)
except Exception:
    split = "val"
    m = best.val(data=a.data, split="val", imgsz=a.imgsz, conf=0.5)
recall, precision = float(m.box.mr), float(m.box.mp)
print(f"\n[{split}] precision {precision:.3f}  recall {recall:.3f}  mAP50 {m.box.map50:.3f}  mAP50-95 {m.box.map:.3f}")

# A missed obstacle is a crash; a false alarm is only a safe stop. So recall is the gate.
if recall < a.min_recall:
    print(f"!! recall {recall:.3f} < {a.min_recall} - DO NOT FLY THIS MODEL. Add more images of the "
          "missed cases (check runs/obstacle/val_batch*_pred.jpg) and retrain.")
    sys.exit(1)

best.export(format="ncnn", imgsz=a.imgsz)   # -> runs/obstacle/weights/best_ncnn_model
print("Exported runs/obstacle/weights/best_ncnn_model  -> copy to the Pi: ~/aerothon_m2/models/")
