"""Bench test of servo + TFmini-S together. Prints a text "radar" of one sweep.
Put a box on the drone's LEFT: it must show up at a positive angle. If not, set servo.invert: true.
Run: python tools/test_scanner.py"""
import math
import sys
import time

import yaml

sys.path.insert(0, __file__.rsplit("tools", 1)[0])
from skyscan.lidar import LgpioServo, Scan, ServoScanner, TFminiS  # noqa: E402

cfg = yaml.safe_load(open(__file__.rsplit("tools", 1)[0] + "config.yaml", encoding="utf-8"))
l, s = cfg["lidar"], cfg["servo"]
tf = TFminiS(l["port"], l["baud"], l["frame_rate_hz"], l["min_strength"], l["max_range"])
servo = LgpioServo(s["gpio"], s["pulse_min_us"], s["pulse_max_us"], s["trim_deg"], s["invert"])
scan = Scan(keep_s=1.2)
sc = ServoScanner(tf, servo, lambda: (0.0, 0.0, 0.0), scan, s["sweep_deg"], s["step_deg"], s["settle_s"], s["dwell_s"])
sc.start()
try:
    while True:
        time.sleep(1.0)
        pts = scan.recent()
        rows = []
        for n, e in pts:                       # pose is fixed at yaw 0, so forward = north, right = east
            ang = math.degrees(math.atan2(-e, n))
            rows.append((round(ang / 10) * 10, math.hypot(n, e)))
        line = []
        for a in range(-90, 91, 10):
            ds = [d for aa, d in rows if aa == a]
            line.append(f"{a:+3d}:{min(ds):4.1f}" if ds else f"{a:+3d}: -- ")
        print(f"sweeps {scan.sweeps:4d} | " + " ".join(line))
except KeyboardInterrupt:
    sc.stop()
    servo.off()
