"""Camera + gimbal check. Points the gimbal down, decodes QR codes, shows banner/red detection.
Run: python tools/test_camera.py [down|forward]   (saves annotated frames to ./camtest/)"""
import os
import sys
import time

import cv2
import numpy as np
import yaml

sys.path.insert(0, __file__.rsplit("tools", 1)[0])
from skyscan import vision  # noqa: E402
from skyscan.camera import RTSPCamera, SiyiGimbal  # noqa: E402

cfg = yaml.safe_load(open(__file__.rsplit("tools", 1)[0] + "config.yaml", encoding="utf-8"))
mode = sys.argv[1] if len(sys.argv) > 1 else "down"
g = SiyiGimbal(cfg["camera"]["gimbal_ip"], cfg["camera"]["gimbal_port"])
(g.look_down if mode == "down" else g.look_forward)()
cam = RTSPCamera(cfg["camera"]["rtsp"])
os.makedirs("camtest", exist_ok=True)
k = 0
ref = None          # pattern of the first code seen; other codes are compared against it
while True:
    f, _ = cam.latest()
    if f is None:
        print("no frame yet")
        time.sleep(0.5)
        continue
    t0 = time.time()
    out = f.copy()
    if mode == "down":
        qrs = vision.find_qrs(f, thorough=True)
        polys, centre = vision.detect_red(f, cfg["search"])
        if ref is None and qrs and qrs[0]["sig"] is not None:
            ref = qrs[0]["sig"]                    # first code seen = reference pattern
        for q in qrs:
            u, v = q["uv"]
            sim = vision.sig_similarity(ref, q["sig"])
            cv2.putText(out, f"{q['text'] or '?'} {sim:.2f}", (int(u), int(v)), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 0), 3)
        for p in polys:
            cv2.polylines(out, [np.array(p, np.int32)], True, (0, 0, 255), 3)
        msg = (f"QR {[(q['text'], round(vision.sig_similarity(ref, q['sig']), 2)) for q in qrs]}  "
               f"red zones {len(polys)}  red under drone {centre:.2f}")
    else:
        b = vision.detect_banner(f, cfg["banner"])
        if b:
            cv2.circle(out, (int(b[0]), int(b[1])), 20, (0, 255, 0), 4)
        msg = f"banner {'(%.0f, %.0f) area %.3f' % b if b else 'not found'}"
    print(f"{msg}   {1000 * (time.time() - t0):.0f} ms  {f.shape[1]}x{f.shape[0]}")
    k += 1
    if k % 10 == 0:
        cv2.imwrite(f"camtest/{k:04d}.jpg", out)
    time.sleep(0.2)
