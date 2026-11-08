"""Event-day helper: carry the drone (powered, GPS locked) to a spot and record its GPS.
Run: python tools/mark_point.py forward_entry   -> prints a line to paste into config.yaml
Points to record: forward_corridor entry/exit, return_corridor entry/exit (centre of each opening)."""
import sys
import time

import yaml

sys.path.insert(0, __file__.rsplit("tools", 1)[0])
from skyscan.mav import FC  # noqa: E402

cfg = yaml.safe_load(open(__file__.rsplit("tools", 1)[0] + "config.yaml", encoding="utf-8"))
name = sys.argv[1] if len(sys.argv) > 1 else "point"
fc = FC(cfg["connection"]["fc"], cfg["connection"]["baud"])
fc.start()
samples = []
print("averaging GPS for 10 s, keep the drone still...")
t0 = time.time()
while time.time() - t0 < 10:
    lat, lon = fc.latlon
    if lat:
        samples.append((lat, lon))
    time.sleep(0.2)
lat = sum(s[0] for s in samples) / len(samples)
lon = sum(s[1] for s in samples) / len(samples)
print(f"{name}: {{latlon: [{lat:.7f}, {lon:.7f}]}}   ({len(samples)} samples)")
