"""Offline tests (no drone, no camera). Run: python tests/test_offline.py"""
import math
import os
import sys
import types

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import yaml  # noqa: E402

import geo  # noqa: E402
from vision import BLUE_EXIT, GREEN_ENTRY, RED_ZONE, ColorBlob, QRReader, body_to_ne, ground_offset  # noqa: E402

CFG = yaml.safe_load(open(os.path.join(ROOT, "config.yaml")))
passed = 0


def check(name, cond):
    global passed
    assert cond, name
    passed += 1
    print("PASS", name)



# --- colour detection on synthetic frames
img = np.full((480, 640, 3), (60, 140, 60), np.uint8)       # grass
for hexc in (GREEN_ENTRY, BLUE_EXIT, RED_ZONE):
    f = img.copy()
    h = hexc.lstrip("#")
    bgr = (int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16))
    cv2.rectangle(f, (400, 100), (560, 160), bgr, -1)
    b = ColorBlob(hexc).detect(f)
    check(f"colour {hexc} found at right place", b is not None and abs(b["cx"] - 480 / 640) < 0.02)
check("red not confused with grass", ColorBlob(RED_ZONE).detect(img) is None)
check("blue not confused with green banner", ColorBlob(BLUE_EXIT).detect(
    cv2.rectangle(img.copy(), (100, 100), (300, 200), (64, 177, 0), -1)) is None)

# --- QR decode
enc = cv2.QRCodeEncoder.create()
qr = cv2.resize(enc.encode("IGNITE-KNIGHTS-TEST"), (200, 200), interpolation=cv2.INTER_NEAREST)
f = img.copy()
f[140:340, 300:500] = cv2.cvtColor(qr, cv2.COLOR_GRAY2BGR)
res = QRReader().read(f)
check("QR decoded", len(res) == 1 and res[0]["data"] == "IGNITE-KNIGHTS-TEST")
check("QR centre correct", abs(res[0]["cx"] - 400 / 640) < 0.03 and abs(res[0]["cy"] - 240 / 480) < 0.03)

# --- pixel -> ground
fw, rt = ground_offset(1.0, 0.5, 6.0, 90, 60)
check("ground offset right edge = alt*tan(45)", abs(rt - 6.0) < 1e-6 and abs(fw) < 1e-6)
n, e = body_to_ne(1, 0, math.pi / 2)
check("body->NE yaw east", abs(n) < 1e-9 and abs(e - 1) < 1e-9)

# --- geofence / routing
rz, m = CFG["safety"]["red_zone"], CFG["safety"]["red_zone_margin"]
keep = geo.inflate(rz, m)
p, q = (rz[0] - 6, (rz[1] + rz[3]) / 2), (rz[2] + 6, (rz[1] + rz[3]) / 2)
r = geo.route(p, q, rz, m)
pts = [p] + r
check("route avoids red zone", all(not geo.seg_hits_rect(a, b, keep) for a, b in zip(pts, pts[1:])))
lm = geo.lawnmower(CFG["search"]["area"], 5.0, rz, m)
check("search lanes never enter red zone", all(not geo.inside(x, keep) for x in lm))
try:
    geo.route(p, ((rz[0] + rz[2]) / 2, (rz[1] + rz[3]) / 2), rz, m)
    check("target in red zone rejected", False)
except ValueError:
    check("target in red zone rejected", True)


# --- full mission flow against a fake vehicle (fast clock) -------------------
class Clock:
    t = 1000.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += max(s, 0.01)


clock = Clock()


class FakeVehicle:
    def __init__(self):
        self.n = self.e = self.a = 0.0
        self.yawv = 0.0
        self.mode, self.armed = "STABILIZE", False
        self.tgt, self.vel = None, None
        self.t = clock.time()
        self.servo = []
        self.origin = (0, 0, 0)

    def _step(self):
        dt = clock.time() - self.t
        self.t = clock.time()
        if dt <= 0:
            return
        if self.mode == "LAND":
            self.a = max(0.0, self.a - 1.0 * dt)
            if self.a == 0:
                self.armed = False
            return
        if self.tgt:
            tn, te, ta, ty = self.tgt
            d = math.hypot(tn - self.n, te - self.e)
            st = min(d, 2.0 * dt)
            if d > 1e-6:
                self.n += (tn - self.n) / d * st
                self.e += (te - self.e) / d * st
            self.a += max(-1.5 * dt, min(1.5 * dt, ta - self.a))
            self.yawv = ty
        elif self.vel:
            vx, vy, vz, yr = self.vel
            c, s = math.cos(self.yawv), math.sin(self.yawv)
            self.n += (vx * c - vy * s) * dt
            self.e += (vx * s + vy * c) * dt
            self.a -= vz * dt
            self.yawv += yr * dt

    def heartbeat_ok(self, *a):
        return True

    def get(self, k, d=None):
        self._step()
        return {"mode": self.mode, "armed": self.armed, "volt": 25.0, "fix": 3, "sats": 15,
                "pos": (self.n, self.e, -self.a)}.get(k, d)

    def ne(self):
        self._step()
        return (self.n, self.e)

    def alt(self):
        self._step()
        return self.a

    def yaw(self):
        return self.yawv

    def range(self, o, max_age=0.3):
        return 12.0 if o == 0 else None

    def has_sensor(self, o):
        return o == 0

    def set_mode(self, m, timeout=5):
        self.mode = m

    def arm(self):
        self.armed = True

    def takeoff(self, alt):
        self.tgt = (self.n, self.e, alt, self.yawv)

    def goto_ne(self, n, e, alt, yaw):
        self._step()
        self.tgt, self.vel = (n, e, alt, yaw), None

    def vel_body(self, vx, vy, vz=0, yr=0):
        self._step()
        self.tgt, self.vel = None, (vx, vy, vz, yr)

    def hover(self):
        self.vel_body(0, 0)

    def set_servo(self, ch, pwm):
        self.servo.append((ch, pwm))

    def statustext(self, t):
        pass


import mission as mission_mod  # noqa: E402
import corridor as corridor_mod  # noqa: E402

fake_time = types.SimpleNamespace(time=clock.time, sleep=clock.sleep, strftime=__import__("time").strftime)
mission_mod.time = fake_time
corridor_mod.time = fake_time
corridor_mod.CorridorPilot.__init__.__defaults__ = (clock.time,)
cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml")))
cfg["corridor"]["require_side_rangefinders"] = False
for c in cfg["corridors"].values():
    c["expect_obstacles"] = False
class FakeWinch:
    def __init__(self):
        self.calls = []

    def lower(self, m, guard=None):
        self.calls.append(("lower", round(m, 2)))
        for _ in range(int(m / 0.28 / 0.05)):
            guard and guard()
            clock.sleep(0.05)

    def reel_in(self, guard=None):
        self.calls.append(("reel_in",))
        for _ in range(40):
            guard and guard()
            clock.sleep(0.05)

    def stop(self):
        self.calls.append(("stop",))


cfg["qr"]["store_dir"] = "/tmp/claude-0/test_qr_store"
veh = FakeVehicle()
fw = FakeWinch()
ms = mission_mod.Mission(cfg, veh, sitl=True, winch=fw)
log = []
orig_stop = ms.safe_stop
ms.safe_stop = lambda why: log.append(why)
ms.run()
check("fake mission finished without abort: " + str(log), not log)
check("fake mission ended in LAND at pad", veh.mode == "LAND" and math.hypot(veh.n, veh.e) < 0.8)
w = cfg["winch"]
exp_len = round(cfg["flight"]["drop_alt"] - w["hook_below_drone_m"] + w["extra_line_m"], 1)
check("winch: lower ~drop height + slack, then reel in, then stop: %s" % fw.calls,
      [c[0] for c in fw.calls] == ["lower", "reel_in", "stop"] and abs(fw.calls[0][1] - exp_len) < 0.4)

# pilot takeover must stop the script, with no abort mode commands
veh2 = FakeVehicle()
ms2 = mission_mod.Mission(cfg, veh2, sitl=True, winch=FakeWinch())
stops = []
ms2.safe_stop = lambda why: stops.append(why)
orig_goto = veh2.goto_ne
count = [0]


def goto_then_pilot(*a):
    count[0] += 1
    if count[0] == 50:
        veh2.mode = "LOITER"
    orig_goto(*a)


veh2.goto_ne = goto_then_pilot
ms2.run()
check("pilot mode switch -> script stops, no override", veh2.mode == "LOITER" and not stops)

print(f"\nALL {passed} TESTS PASSED")
