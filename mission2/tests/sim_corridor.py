"""Monte-Carlo test of CorridorPilot: drone lag, wind gusts, GPS drift, missed detections.

Reports collisions (prop tip touching obstacle/wall), aborts and minimum clearance.
Run:  python tests/sim_corridor.py
"""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import yaml  # noqa: E402
from corridor import CorridorPilot  # noqa: E402

CFG = yaml.safe_load(open(os.path.join(os.path.dirname(__file__), "..", "config.yaml")))
PROP_TIP_RADIUS = 0.50   # real physical radius (config drone_radius adds safety on top)
W = CFG["corridor"]["width"]
OW = CFG["corridor"]["obstacle_width"]
L = 10.0
DT = 1 / 15


def ray_rect(px, py, dx, dy, rect, maxd):
    """distance along ray to axis-aligned rect (x0,y0,x1,y1); x = along corridor, y = right."""
    best = maxd
    x0, y0, x1, y1 = rect
    for t_axis in ("x", "y"):
        for edge in ((x0, x1) if t_axis == "x" else (y0, y1)):
            d = dx if t_axis == "x" else dy
            if abs(d) < 1e-9:
                continue
            t = (edge - (px if t_axis == "x" else py)) / d
            if 0 < t < best:
                hx, hy = px + dx * t, py + dy * t
                if (t_axis == "x" and y0 - 1e-6 <= hy <= y1 + 1e-6) or (t_axis == "y" and x0 - 1e-6 <= hx <= x1 + 1e-6):
                    best = t
    return best


class SimSweep:
    """Stepped TFmini-S sweep like src/scanner.py: 10 deg steps, ~57 ms per reading, +left."""
    def __init__(self, rng, step_s=0.057):
        from scanner import sweep_sequence
        self.seq, self.i, self.next, self.step, self.rng = sweep_sequence(), 0, 0.0, step_s, rng
        self.hist = []

    def update(self, t, cast):
        new = []
        while self.next <= t:
            ang = math.radians(self.seq[self.i % len(self.seq)])
            self.i += 1
            d = cast(ang)
            if d < 12.0:
                d += self.rng.gauss(0, 0.02)
            rec = (self.next, ang, d if d < 12.0 else None)
            self.hist.append(rec)
            if rec[2] is not None:
                new.append(rec)
            self.next += self.step
        self.hist = [h for h in self.hist if t - h[0] < 2.0]
        return new

    def sector(self, t, c_deg, half_deg, age):
        v = [h[2] for h in self.hist if abs(math.degrees(h[1]) - c_deg) <= half_deg and t - h[0] <= age]
        if not v:
            return None
        v = [x for x in v if x is not None]
        return min(v) if v else 12.0


def run(seed, centred=False, side_sensors=True, verbose=False, trace=None, latency=(0.0, 0.0), compensate=True,
        sweep=False, cam_miss=0.25, length=None):
    rng = random.Random(seed)
    c = dict(CFG["corridor"])
    c["expect_obstacles"] = True
    # staggered layout like the rulebook drawing: alternating near walls
    obs = []
    Lc = length or L
    for i, s in enumerate((Lc * 0.25, Lc * 0.5, Lc * 0.75)):
        side = 1 if i % 2 == 0 else -1
        off = 0.0 if centred else side * rng.uniform(0.6, W / 2 - OW / 2)
        obs.append((s - 0.05, off - OW / 2, s + 0.05, off + OW / 2))
    walls = [(0, -W / 2 - 0.05, Lc, -W / 2), (0, W / 2, Lc, W / 2 + 0.05)]    # walls start AT the entry
    t = [0.0]
    pilot = CorridorPilot((0.0, 0.0), (Lc, 0.0), c, now=lambda: t[0])
    x, y, yaw = -2.5, rng.uniform(-0.3, 0.3), rng.uniform(-0.1, 0.1)      # mission approach point
    vx = vy = 0.0
    gps_bias = [rng.uniform(-0.8, 0.8)]
    min_clear, status = 99.0, "run"
    pending = []            # (deliver_time, capture_time, boxes)
    sw = SimSweep(rng) if sweep else None
    next_cap = 0.0
    hf, vf = math.radians(c["hfov_deg"]) / 2, math.radians(c["vfov_deg"]) / 2
    while t[0] < 120:
        gps_bias[0] += rng.gauss(0, 0.01)
        ne = (x + rng.gauss(0, 0.05), y + gps_bias[0] + rng.gauss(0, 0.05))
        fx, fy = math.cos(yaw), math.sin(yaw)
        def rr(dx, dy, mx=12.0):
            return min([ray_rect(x, y, dx, dy, r, mx) for r in obs + walls])
        scan = None
        if sw is not None:
            lx, ly = fy, -fx
            off_f = c.get("rf_mount_fwd", 0.10)
            def cast(ang):
                dx, dy = fx * math.cos(ang) + lx * math.sin(ang), fy * math.cos(ang) + ly * math.sin(ang)
                return min([ray_rect(x + fx * off_f, y + fy * off_f, dx, dy, r, 12.0) for r in obs + walls])
            scan = sw.update(t[0], cast)
            r_f, left, right = sw.sector(t[0], 0, 8, 0.8), sw.sector(t[0], 90, 8, 1.2), sw.sector(t[0], -90, 8, 1.2)
        else:
            r_f = rr(fx, fy) + rng.gauss(0, 0.03)
            left = rr(fy, -fx, 8.0) + rng.gauss(0, 0.03) if side_sensors else None
            right = rr(-fy, fx, 8.0) + rng.gauss(0, 0.03) if side_sensors else None
        boxes = []
        for r in obs:
            ox, oy = (r[0] + r[2]) / 2 - x, (r[1] + r[3]) / 2 - y
            fwd = ox * fx + oy * fy
            lat = -ox * fy + oy * fx
            if fwd > 0.6 and abs(lat / fwd) < math.tan(hf) * 0.95 and rng.random() > cam_miss:
                cx = 0.5 + lat / fwd / (2 * math.tan(hf)) + rng.gauss(0, 0.01)
                w = OW / (fwd * 2 * math.tan(hf))
                x0b, x1b = max(0.0, cx - w / 2), min(1.0, cx + w / 2)   # clip to frame like a real detector
                h = min(1.0, c["obstacle_height"] / (fwd * 2 * math.tan(vf)) * rng.uniform(0.93, 1.07))
                boxes.append({"cx": (x0b + x1b) / 2, "w": x1b - x0b, "h": h, "cy": 0.5, "conf": 0.8})
        # camera pipeline: a frame captured now is delivered latency later, ~8 fps (YOLO on Pi 5)
        if t[0] >= next_cap:
            pending.append((t[0] + rng.uniform(*latency), t[0], boxes))
            next_cap = t[0] + rng.uniform(0.11, 0.14)
        ready = [p for p in pending if p[0] <= t[0]]
        pending = [p for p in pending if p[0] > t[0]]
        delivered, age = [], 0.0
        if ready:
            _, cap_t, delivered = ready[-1]
            age = t[0] - cap_t
        if compensate:
            cvx, cvy, cyr, status = pilot.step(ne, yaw, r_f, left, right, delivered, obs_age=age, scan=scan)
        else:
            cvx, cvy, cyr, status = pilot.step(ne, yaw, r_f, left, right, delivered)
        if status == "done" or status.startswith("abort"):
            break
        a = 1 - math.exp(-DT / 0.4)
        vx += a * (cvx - vx)
        vy += a * (cvy - vy)
        gust = rng.gauss(0, 0.05)
        x += (vx * fx - vy * fy) * DT
        y += (vx * fy + vy * fx + gust) * DT
        yaw += cyr * DT
        for r in obs + walls:
            dxr = max(r[0] - x, 0, x - r[2])
            dyr = max(r[1] - y, 0, y - r[3])
            min_clear = min(min_clear, math.hypot(dxr, dyr) - PROP_TIP_RADIUS)
        if trace is not None: trace.append((round(t[0],1),round(x,2),round(y,2),round(cvx,2),round(cvy,2),status,r_f and round(r_f,2),pilot.lock and {k:round(v,2) for k,v in pilot.lock.items()}, round(min_clear,2)))
        t[0] += DT
    return status, min_clear, t[0]


if __name__ == "__main__":
    import sys as _s
    cases = [("SWEEP, 6.7 m corridor (1.7 m spacing)", {"sweep": True, "latency": (0.15, 0.5), "length": 6.7}),
             ("SWEEP, 8 m corridor (2 m spacing)", {"sweep": True, "latency": (0.15, 0.5), "length": 8.0}),
             ("TFmini SWEEP, cam delay 0.15-0.5 s", {"sweep": True, "latency": (0.15, 0.5)}),
             ("TFmini SWEEP, delay 0.5-0.8 s", {"sweep": True, "latency": (0.5, 0.8)}),
             ("TFmini SWEEP, camera misses 60 %", {"sweep": True, "latency": (0.15, 0.5), "cam_miss": 0.6}),
             ("TFmini SWEEP, camera BLIND", {"sweep": True, "cam_miss": 1.0}),
             ("staggered, side RF, no delay", {}),
             ("staggered, NO side RF", {"side_sensors": False}),
             ("obstacle dead-centre", {"centred": True}),
             ("delay 0.15-0.5 s, compensated", {"latency": (0.15, 0.5)}),
             ("delay 0.5-0.8 s, compensated", {"latency": (0.5, 0.8)})]
    if "--uncompensated" in _s.argv:
        cases = [("delay 0.15-0.5 s, NOT compensated", {"latency": (0.15, 0.5), "compensate": False})]
    for label, kw in cases:
        res = [run(i, **kw) for i in range(200)]
        coll = sum(1 for _, m, _ in res if m <= 0)
        done = sum(1 for s, _, _ in res if s == "done")
        ab = [s for s, _, _ in res if s.startswith("abort")]
        clears = [m for s, m, _ in res if s == "done"]
        print(f"{label:34s} done {done:3d}/200  collisions {coll:3d}  aborts {len(ab):3d}"
              f"  min clearance {min(clears) if clears else float('nan'):.2f} m"
              f"  avg time {sum(t for _, _, t in res) / len(res):.0f}s"
              + (f"  e.g. {ab[0]}" if ab else ""))
