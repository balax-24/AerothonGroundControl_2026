"""Read-only flight-controller check: link, mode, arming state, GPS, battery, RC, and what
Mission Planner has written to the FC (fence + waypoints). Never arms or moves anything.
Run: python3 tools/check_fc.py [/dev/ttyACM0]"""
import sys
import time

import yaml

sys.path.insert(0, __file__.rsplit("tools", 1)[0])
from skyscan.mav import FC  # noqa: E402

cfg = yaml.safe_load(open(__file__.rsplit("tools", 1)[0] + "config.yaml", encoding="utf-8"))
url = sys.argv[1] if len(sys.argv) > 1 else cfg["connection"]["fc"]
fc = FC(url, cfg["connection"]["baud"])
fc.start(timeout=15)
time.sleep(2)
g = fc.get("GPS_RAW_INT")
print(f"link       OK on {url} (system {fc.m.target_system})")
print(f"mode       {fc.mode}   armed {fc.armed}")
print(f"gps        fix {g.fix_type if g else '?'} (3 = 3D)  sats {g.satellites_visible if g else '?'}")
print(f"position   {fc.latlon}   alt {fc.alt:.1f} m   heading {fc.yaw * 57.3:.0f} deg")
print(f"battery    {fc.battery_v():.2f} V")
print(f"rc ch{cfg['start']['rc_channel']}     {fc.rc(cfg['start']['rc_channel'])} (start switch, GO above {cfg['start']['rc_threshold']})")
fence = fc.fence_polygon()
wps = fc.mission_points()
print(f"fence      {len(fence) if fence else 0} inclusion points")
print(f"waypoints  {len(wps)}  (WP1-4 = corridor entry/exit points)")
fc.say("check_fc OK")
fc.stop()
