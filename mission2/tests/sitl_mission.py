"""Full Mission 2 on REAL ArduCopter SITL physics with a virtual AeroTHON field.

Real code under test (unchanged): mission.py, corridor.py, scanner.Scanner (sweep logic), qr_match
(capture/rectify/compare/store), winch.Winch (dry-run timing), geo.
Simulated: TFmini-S distance (ray cast at the servo angle), camera frames (top-down frames are
RENDERED with real QR codes so the pattern matcher really runs), YOLO boxes (geometric + noise +
missed detections), banners.

Field: team QR at the pad, 1 matching + 4 DECOY codes in the delivery zone, 3 obstacle boards in
the return corridor, walls 8 ft. Checks: no prop-tip contact, payload delivered on the TRUE team
code (not a decoy), landed on the pad.

Run: ArduCopter SITL (tcp 5760 = GCS stand-in, 5762 = Mission 2), then
     SEED=1 CAM_LAT=0.35 python tests/sitl_mission.py
"""
import logging
import math
import os
import random
import sys
import threading
import time
from collections import deque

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "training"))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import yaml  # noqa: E402

import corridor as _cor  # noqa: E402
import mission as M  # noqa: E402
import synth  # noqa: E402
from scanner import Scanner  # noqa: E402
from vehicle import Vehicle  # noqa: E402
from winch import Winch  # noqa: E402

CAMERA_LATENCY = float(os.environ.get("CAM_LAT", 0.35))
PROP_TIP = 0.50
SEED = int(os.environ.get("SEED", 1))
rng = random.Random(SEED)

cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml")))
cfg["qr"]["store_dir"] = f"/tmp/claude-0/sitl/run/qr_seed{SEED}"
CC = cfg["corridor"]
W, OW = CC["width"], CC["obstacle_width"]

# ---------------- virtual world (N/E metres from take-off pad) ----------------
rects = []            # (n0, e0, n1, e1, kind)
for name, cor in cfg["corridors"].items():
    (n0, e0), (n1, e1) = cor["entry"], cor["exit"]
    lo, hi = min(n0, n1), max(n0, n1)
    rects.append((lo, e0 - W / 2 - 0.05, hi, e0 - W / 2, "wall"))
    rects.append((lo, e0 + W / 2, hi, e0 + W / 2 + 0.05, "wall"))
ret = cfg["corridors"]["return"]
L = abs(ret["exit"][0] - ret["entry"][0])
direction = 1 if ret["exit"][0] > ret["entry"][0] else -1
for i, s in enumerate((L * 0.25, L * 0.5, L * 0.75)):
    side = 1 if i % 2 == 0 else -1
    off = side * rng.uniform(0.7, W / 2 - OW / 2)
    n = ret["entry"][0] + direction * s
    rects.append((n - 0.05, ret["entry"][1] + off - OW / 2, n + 0.05, ret["entry"][1] + off + OW / 2, "obstacle"))
OBST = [r for r in rects if r[4] == "obstacle"]
area = cfg["search"]["area"]
# REAL practice prints from the team (organiser style, 1 m, no border): START = Q3's pattern
PRINTS = {n: cv2.imread(os.path.join(ROOT, "tests", "qr_prints", n + ".png")) for n in ("Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "START")}
true_target = (area[0] + rng.uniform(10, 26), area[1] + rng.uniform(4, 26))
codes = [{"name": "START", "pos": tuple(cfg["team_qr"]["pos"]), "rot": rng.uniform(0, 6.28)},
         {"name": "Q3", "pos": true_target, "rot": rng.uniform(0, 6.28)}]
for name in rng.sample(["Q1", "Q2", "Q4", "Q5", "Q6"], 4):          # rulebook: 5 codes in the zone
    while True:
        p = (area[0] + rng.uniform(3, 27), area[1] + rng.uniform(3, 27))
        rz = cfg["safety"]["red_zone"]
        if all(math.dist(p, c["pos"]) > 5 for c in codes) and not (rz[0] - 3 < p[0] < rz[2] + 3 and rz[1] - 3 < p[1] < rz[3] + 3):
            break
    codes.append({"name": name, "pos": p, "rot": rng.uniform(0, 6.28)})
for c in codes:
    c["tex"] = PRINTS[c["name"]]
M.qr_match.decode_text = lambda img: None        # force the PATTERN path (organisers' codes may not decode)


def ray(n, e, dn, de, maxd=12.0):
    best = maxd
    for (a0, b0, a1, b1, _) in rects:
        for axis, edges in ((0, (a0, a1)), (1, (b0, b1))):
            d = dn if axis == 0 else de
            if abs(d) < 1e-9:
                continue
            for edge in edges:
                t = (edge - (n if axis == 0 else e)) / d
                if 0 < t < best:
                    hn, he = n + dn * t, e + de * t
                    if (axis == 0 and b0 - 1e-6 <= he <= b1 + 1e-6) or (axis == 1 and a0 - 1e-6 <= hn <= a1 + 1e-6):
                        best = t
    return best


class World(threading.Thread):
    """Pose history + collision monitor."""

    def __init__(self, veh):
        super().__init__(daemon=True)
        self.v = veh
        self.hist = deque(maxlen=400)
        self.min_clear, self.min_where = 99.0, None
        self.gimbal_pitch = 0.0
        self.run_ = True

    def pose_at(self, t):
        best = None
        for h in self.hist:
            if h[0] <= t:
                best = h
        return best

    def now_pose(self):
        return self.hist[-1] if self.hist else None

    def run(self):
        while self.run_:
            ne, yaw, alt = self.v.ne(), self.v.yaw(), self.v.alt()
            if ne is not None and yaw is not None:
                self.hist.append((time.time(), ne[0], ne[1], yaw, alt or 0))
                if (alt or 0) < 2.6 and (alt or 0) > 0.3:
                    for (a0, b0, a1, b1, kind) in rects:
                        c = math.hypot(max(a0 - ne[0], 0, ne[0] - a1), max(b0 - ne[1], 0, ne[1] - b1)) - PROP_TIP
                        if c < self.min_clear:
                            self.min_clear, self.min_where = c, (kind, round(ne[0], 2), round(ne[1], 2))
            time.sleep(0.03)


class FakeServo:
    def __init__(self, world):
        self.world, self.angle = world, 0.0

    def set(self, deg):
        self.angle = deg


class FakeTFmini:
    """Distance along the CURRENT servo angle from the current pose (TFmini-S plane above the camera)."""

    def __init__(self, world, servo):
        self.world, self.servo = world, servo

    def read(self, newer_than):
        p = self.world.now_pose()
        if p is None:
            return None
        t, n, e, yaw, alt = p
        if alt > 2.6:
            return (time.time(), None)                     # above the walls: nothing in the plane
        ang = math.radians(self.servo.angle)               # + left; NED yaw clockwise
        hd = yaw - ang
        f = CC.get("rf_mount_fwd", 0.10)
        d = ray(n + f * math.cos(yaw), e + f * math.sin(yaw), math.cos(hd), math.sin(hd))
        return (time.time(), (d + rng.gauss(0, 0.02)) if d < 12.0 else None)


class PFrame(np.ndarray):
    pose = None


class FakeCamera:
    def __init__(self, world):
        self.w = world
        self.bg = synth.noise_img(synth.H, synth.W, (60, 140, 80), (35, 55, 45), 12)
        self.cache = (0.0, None)

    def _render(self, pose):
        _, n, e, yaw, alt = pose
        if self.w.gimbal_pitch > -80 or alt < 1.0:
            img = np.zeros((synth.H, synth.W, 3), np.uint8)
        else:
            cam = synth.Cam(cfg["camera"]["hfov_deg"], alt, -yaw, math.radians(90), 0.0)
            cam.pos = np.array([n, -e, alt])
            img = self.bg.copy()
            for c in codes:
                if math.dist(c["pos"], (n, e)) > alt * 1.3 + 2:
                    continue
                qn, qe = c["pos"]
                cx, cy, size = qn, -qe, 1.0
                co, si = math.cos(c["rot"]) * size / 2, math.sin(c["rot"]) * size / 2
                quad = [[cx + co - si, cy + si + co, .01], [cx - co - si, cy - si + co, .01],
                        [cx - co + si, cy - si - co, .01], [cx + co + si, cy + si - co, .01]]
                m = synth.warp_tex(img, cam, quad, c["tex"], rng.uniform(0.8, 1.05))
                if m is not None and m.any():
                    ys, xs = np.where(m)
                    bx = c.setdefault("_box", {})
                    bx[pose[0]] = (xs.min(), ys.min(), xs.max(), ys.max())
                    for k in [k for k in bx if k < pose[0] - 30]:
                        del bx[k]
            img = synth.photometric(img)
        f = img.view(PFrame)
        f.pose = pose
        return f

    def latest_with_time(self, max_age=0.4):
        t_cap = time.time() - CAMERA_LATENCY
        p = self.w.pose_at(t_cap)
        if p is None:
            return None, 0.0
        if self.cache[1] is None or time.time() - self.cache[0] > 0.08:
            self.cache = (time.time(), self._render(p))
        return self.cache[1], time.time() - CAMERA_LATENCY + cfg["camera"].get("relay_latency_s", 0.25)

    def latest(self, max_age=0.4):
        return self.latest_with_time(max_age)[0]


class FakeGimbal:
    def __init__(self, world):
        self.w = world

    def forward(self):
        self.w.gimbal_pitch = 0.0
        return True

    def down(self):
        self.w.gimbal_pitch = -90.0
        return True


HF, VF = math.radians(CC["hfov_deg"]) / 2, math.radians(CC["vfov_deg"]) / 2


class FakeDetector:
    names = {"obstacle", "gate", "gate_square", "qr"}

    def __init__(self, world):
        self.w = world

    def has(self, name):
        return name in self.names

    def detect(self, fr, want=None, conf=None):
        pose = getattr(fr, "pose", None)
        if pose is None:
            return []
        out = []
        want = set(want or self.names)
        if "qr" in want and self.w.gimbal_pitch <= -80:
            for c in codes:
                b = c.get("_box", {}).get(pose[0])
                if b and rng.random() > 0.15:
                    x0, y0, x1, y1 = b
                    out.append({"cls": "qr", "cx": (x0 + x1) / 2 / synth.W, "cy": (y0 + y1) / 2 / synth.H,
                                "w": (x1 - x0) / synth.W * rng.uniform(.95, 1.08),
                                "h": (y1 - y0) / synth.H * rng.uniform(.95, 1.08), "conf": 0.8})
        if "obstacle" in want and self.w.gimbal_pitch == 0.0:
            _, n, e, yaw, _ = pose
            for (a0, b0, a1, b1, _) in OBST:
                on, oe = (a0 + a1) / 2 - n, (b0 + b1) / 2 - e
                fwd = on * math.cos(yaw) + oe * math.sin(yaw)
                lat = -on * math.sin(yaw) + oe * math.cos(yaw)
                if fwd > 0.6 and abs(lat / fwd) < math.tan(HF) * 0.95 and rng.random() > 0.2:
                    cx = 0.5 + lat / fwd / (2 * math.tan(HF)) + rng.gauss(0, 0.01)
                    w = OW / (fwd * 2 * math.tan(HF))
                    x0, x1 = max(0.0, cx - w / 2), min(1.0, cx + w / 2)
                    h = min(1.0, CC["obstacle_height"] / (fwd * 2 * math.tan(VF)) * rng.uniform(0.93, 1.07))
                    out.append({"cls": "obstacle", "cx": (x0 + x1) / 2, "w": x1 - x0, "h": h, "cy": 0.5, "conf": 0.8})
        return out


class FakeBlob:
    def __init__(self, name):
        self.name = name

    def detect(self, fr):
        pose = getattr(fr, "pose", None)
        if pose is None or world.gimbal_pitch != 0.0:
            return None
        cor = cfg["corridors"]["forward" if self.name == "green" else "return"]
        _, n, e, yaw, _ = pose
        dn, de = cor["entry"][0] - n, cor["entry"][1] - e
        fwd = dn * math.cos(yaw) + de * math.sin(yaw)
        lat = -dn * math.sin(yaw) + de * math.cos(yaw)
        if fwd < 0.5:
            return None
        return {"cx": 0.5 + lat / fwd / (2 * math.tan(HF)), "cy": 0.3, "w": 0.6, "h": 0.1, "area": 0.05}

    def fraction_in_center(self, fr, frac=0.3):
        return 0.0


TRACE = []
_orig_step = _cor.CorridorPilot.step


def _traced(self, ne, yaw, r_fwd, left, right, obstacles, obs_age=0.0, scan=None):
    out = _orig_step(self, ne, yaw, r_fwd, left, right, obstacles, obs_age, scan)
    if self.c["expect_obstacles"] and ne is not None:
        s_, d_ = self.sd(ne)
        TRACE.append((round(time.time() % 1000, 2), round(s_, 2), round(d_ + self.bias, 2), r_fwd and round(r_fwd, 2),
                      left and round(left, 2), right and round(right, 2), len(obstacles or []),
                      [(round(t["s"], 2), round(t["d"], 2), t["n"]) for t in self.tracks],
                      len(self.points), self.wall_updates, tuple(round(x, 2) for x in out[:2]), out[3]))
    return out


_cor.CorridorPilot.step = _traced
M.CorridorPilot = _cor.CorridorPilot

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    veh = Vehicle(os.environ.get("SITL_URL", "tcp:127.0.0.1:5762"), 115200)
    time.sleep(3)
    veh.set_origin_here()
    world = World(veh)
    world.start()
    time.sleep(2)
    servo = FakeServo(world)
    scanner = Scanner(FakeTFmini(world, servo), servo, None, cfg["scanner"]["settle_s"], cfg["scanner"]["mount_fwd_m"])
    winch = Winch(cfg["winch"], dry_run=True)
    m = M.Mission(cfg, veh, FakeCamera(world), FakeGimbal(world), FakeDetector(world), sitl=True,
                  scanner=scanner, winch=winch)
    m.green, m.blue, m.red = FakeBlob("green"), FakeBlob("blue"), FakeBlob("red")
    delivered = []
    orig_deliver = m.deliver
    m.deliver = lambda tgt: (delivered.append(tgt), orig_deliver(tgt))
    problems = m.preflight(need_camera=True)
    print("PREFLIGHT problems:", problems)
    if problems:
        sys.exit(2)
    print("Obstacles:", [tuple(round(x, 2) for x in r[:4]) for r in OBST])
    print("TRUE target", tuple(round(x, 1) for x in true_target), "decoys",
          [(c["name"], tuple(round(x, 1) for x in c["pos"])) for c in codes[2:]], "camera latency", CAMERA_LATENCY)
    stopped = []
    orig = m.safe_stop
    m.safe_stop = lambda why: (stopped.append(why), orig(why))
    t0 = time.time()
    m.run()
    end = time.time() + 60
    while time.time() < end and veh.get("armed"):
        time.sleep(1)
    world.run_ = False
    scanner.stop()
    ne = veh.ne()
    err = math.dist(delivered[0], true_target) if delivered else None
    print("\n================ SITL RESULT ================")
    print(f"duration {time.time() - t0:.0f} s  aborts {stopped}")
    print(f"MIN PROP-TIP CLEARANCE {world.min_clear:.2f} m at {world.min_where}")
    print(f"QR codes checked {len(m.store.index) - 1} (store {m.store.dir}); delivered at "
          f"{tuple(round(x, 2) for x in delivered[0]) if delivered else None}  error to TRUE code "
          f"{err if err is None else round(err, 2)} m")
    print(f"final position {ne}  armed={veh.get('armed')}  mode={veh.get('mode')}")
    ok = (not stopped) and world.min_clear > 0.05 and not veh.get("armed") and ne and math.hypot(*ne) < 1.5 \
        and err is not None and err < 0.6
    with open(f"/tmp/claude-0/sitl/run/trace_s{SEED}.txt", "w") as fh:
        fh.write("\n".join(map(repr, TRACE)))
    print("PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)
