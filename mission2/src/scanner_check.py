#!/usr/bin/env python3
"""Bench check for the TFmini-S sweep (PROPS OFF). Prints forward / left / right and a text radar.
Hold a board at 1 m in front, then left, then right: the right numbers must change."""
import os, sys, time, math
import yaml
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scanner import Scanner, SweepServo, TFminiS
c = yaml.safe_load(open(os.path.join(os.path.dirname(__file__), "..", "config.yaml")))["scanner"]
sc = Scanner(TFminiS(c["port"], c["baud"]),
             SweepServo(c["servo_gpio"], c["servo_min_us"], c["servo_max_us"], c["servo_trim_deg"], c["servo_invert"]),
             c["angles_deg"], c["settle_s"], c["mount_fwd_m"])
try:
    while True:
        time.sleep(1.0)
        pts = {round(math.degrees(a)): d for _, a, d in sc.points(time.time() - 2.5)}
        row = "  ".join(f"{a:+4d}:{('%.2f' % pts[a]) if pts.get(a) else ' -- '}" for a in sorted(pts))
        print(f"FWD {sc.forward()}  LEFT {sc.left()}  RIGHT {sc.right()}  healthy={sc.healthy()}\n  {row}", flush=True)
except KeyboardInterrupt:
    sc.stop()
