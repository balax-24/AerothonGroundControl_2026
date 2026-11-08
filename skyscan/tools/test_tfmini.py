"""Bench test: prints TFmini-S distance and strength. Run: python tools/test_tfmini.py /dev/ttyAMA2"""
import sys
import time

sys.path.insert(0, __file__.rsplit("tools", 1)[0])
from skyscan.lidar import TFminiS  # noqa: E402

port = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyAMA2"
tf = TFminiS(port, 115200, frame_rate_hz=500, min_strength=0)
time.sleep(0.5)
while True:
    t, d = tf.latest()
    n = len(tf.window(time.time() - 1, time.time()))
    print(f"\rdist {d if d is not None else '----'} m   frames/s {n:4d}   ", end="", flush=True)
    time.sleep(0.1)
