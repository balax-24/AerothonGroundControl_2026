"""On the Pi 5: measure real detector speed.  python tests/bench_pi.py models/best_ncnn_model"""
import sys, time
import numpy as np
from ultralytics import YOLO
m = YOLO(sys.argv[1] if len(sys.argv) > 1 else "models/best_ncnn_model", task="detect")
img = (np.random.rand(720, 1280, 3) * 255).astype("uint8")
for _ in range(5):
    m.predict(img, imgsz=640, verbose=False)
t = time.time(); N = 50
for _ in range(N):
    m.predict(img, imgsz=640, verbose=False)
dt = (time.time() - t) / N
print(f"{dt*1000:.0f} ms/frame = {1/dt:.1f} FPS  (need >= 8 FPS at corridor speed 0.5 m/s)")
