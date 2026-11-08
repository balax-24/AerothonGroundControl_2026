#!/usr/bin/env python3
"""Record training images during MANUAL practice flights, using the GCS camera relay
(so the GCS keeps owning the SIYI camera and gimbal - point the gimbal from the GCS page).

  python src/capture.py --out data/raw/obst1 --every 0.4

Skips near-duplicate frames (drone hovering) so the dataset stays varied.
"""
import argparse
import os
import sys
import time

import cv2
import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gcs_client import GcsApi, GcsCamera, load_token  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--config", default=os.path.join(os.path.dirname(__file__), "..", "config.yaml"))
ap.add_argument("--out", required=True)
ap.add_argument("--every", type=float, default=0.5, help="seconds between saved frames")
ap.add_argument("--min-change", type=float, default=6.0, help="mean pixel change to keep a frame")
a = ap.parse_args()

g = yaml.safe_load(open(a.config))["gcs"]
cam = GcsCamera(GcsApi(g["url"], load_token(g["token_file"])))
os.makedirs(a.out, exist_ok=True)
prev, n = None, 0
print("Recording from GCS camera - Ctrl+C to stop")
try:
    while True:
        f = cam.latest(1.0)
        if f is None:
            time.sleep(0.2)
            continue
        small = cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (160, 90)).astype(np.float32)
        if prev is None or float(np.abs(small - prev).mean()) > a.min_change:
            cv2.imwrite(os.path.join(a.out, f"{time.strftime('%Y%m%d_%H%M%S')}_{n:05d}.jpg"), f,
                        [cv2.IMWRITE_JPEG_QUALITY, 92])
            prev, n = small, n + 1
            if n % 20 == 0:
                print(f"{n} frames saved")
        time.sleep(a.every)
except KeyboardInterrupt:
    print(f"done: {n} frames in {a.out}")
