"""Fake camera and fake rangefinder for testing the whole mission in ArduPilot SITL.

The world (QR codes, red zone, corridor walls, posts) comes from config.yaml -> sim and geometry.
"""
import logging
import math
import random
import threading
import time
import zlib

import numpy as np

from . import geo, pattern
from .perception import empty_snapshot


_PATTERNS = {}
log = logging.getLogger("sim")
PROP_R = 0.44                       # prop tip radius from the centre (0.88 m tip to tip)


def _sim_pattern(text):
    """A fixed pattern code per text (same code -> same pattern), drawn in the organisers' style
    and read by the real matcher, so the simulator exercises pattern.py."""
    if text not in _PATTERNS:
        img = pattern.demo_code(zlib.crc32(text.encode()) & 0xFFFF)
        _PATTERNS[text] = pattern.signature(img, pattern.find_codes(img)[0])
    return _PATTERNS[text]


class World:
    def __init__(self, cfg, home):
        g = cfg["geometry"]
        rp = lambda s: geo.resolve_point(s, *home)
        self.W = cfg["corridor"]["width"]
        self.segs = []
        for key in ("forward_corridor", "return_corridor"):
            a, b = rp(g[key]["entry"]), rp(g[key]["exit"])
            th = geo.bearing(a, b)
            ln, le = -math.sin(th) * self.W / 2, math.cos(th) * self.W / 2   # left/right offsets
            for s in (1, -1):
                self.segs.append(((a[0] + s * ln, a[1] + s * le), (b[0] + s * ln, b[1] + s * le)))
        for o in cfg["sim"].get("obstacles", []):
            n, e = o["ne"]
            size = o.get("size", 0.5)
            hn, he = (size[0] / 2, size[1] / 2) if isinstance(size, (list, tuple)) else (size / 2, size / 2)
            sq = [(n - hn, e - he), (n - hn, e + he), (n + hn, e + he), (n + hn, e - he)]
            for i in range(4):
                self.segs.append((sq[i], sq[(i + 1) % 4]))
        self.qrs = [{"text": q["text"], "n": q["ne"][0], "e": q["ne"][1]} for q in cfg["sim"]["qrs"]]
        self.start_qr = {"text": cfg["sim"]["start_qr_text"], "n": 0.0, "e": cfg["mission"]["qr_forward_m"]}
        self.red = [[tuple(p) for p in z] for z in cfg["sim"].get("red_zones", [])]
        self.banners = []                      # (position, heading the printed side faces)
        for key in ("forward_corridor", "return_corridor"):
            a, b = rp(g[key]["entry"]), rp(g[key]["exit"])
            self.banners.append((a, geo.bearing(b, a)))

    def clearance(self, o):
        """Distance from the drone centre to the nearest wall / obstacle segment (m)."""
        best = 99.0
        for (ax, ay), (bx, by) in self.segs:
            ex, ey = bx - ax, by - ay
            L2 = ex * ex + ey * ey
            t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((o[0] - ax) * ex + (o[1] - ay) * ey) / L2))
            best = min(best, math.hypot(o[0] - (ax + t * ex), o[1] - (ay + t * ey)))
        return best

    def raycast(self, o, h, max_r=12.0):
        dx, dy = math.cos(h), math.sin(h)
        best = None
        for (ax, ay), (bx, by) in self.segs:
            ex, ey = bx - ax, by - ay
            den = dx * ey - dy * ex
            if abs(den) < 1e-9:
                continue
            t = ((ax - o[0]) * ey - (ay - o[1]) * ex) / den
            u = ((ax - o[0]) * dy - (ay - o[1]) * dx) / den
            if 0 <= u <= 1 and 0.05 < t < max_r and (best is None or t < best):
                best = t
        return best


class SimScanner:
    def __init__(self, world, pose_fn, scan, sweep_deg=90, step_deg=4, **_):
        self.world, self.pose_fn, self.scan = world, pose_fn, scan
        n = int(sweep_deg // step_deg)
        up = [k * step_deg for k in range(-n, n + 1)]
        self.angles = up + up[-2:0:-1]
        self.active = False
        self.slow = False
        self.min_gap, self.hit = 99.0, False
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        i = 0
        while True:
            if not self.active:
                time.sleep(0.05)
                continue
            time.sleep(0.03 if self.slow else 0.018)
            n0, e0, yaw = self.pose_fn()
            gap = self.world.clearance((n0, e0)) - PROP_R          # prop tip to the nearest surface
            if gap < self.min_gap:
                self.min_gap = gap
            if gap < 0 and not self.hit:
                self.hit = True
                log.error("SIM COLLISION: props %.2f m into a wall/obstacle at n %.2f e %.2f", -gap, n0, e0)
            elif gap > 0.05:
                self.hit = False
            h = yaw - math.radians(self.angles[i])
            d = self.world.raycast((n0, e0), h)
            if d is not None:
                d += random.gauss(0, 0.02)
                self.scan.add(time.time(), n0 + d * math.cos(h), e0 + d * math.sin(h))
            i = (i + 1) % len(self.angles)
            if i == 0 or i == len(self.angles) // 2:
                self.scan.end_sweep()

    def start(self):
        self.active = True

    def stop(self):
        self.active = False
        log.info("SIM corridor clearance: closest prop tip %.2f m%s", self.min_gap,
                 "  <-- COLLISION" if self.min_gap < 0 else "")
        self.min_gap = 99.0


class SimPerception:
    def __init__(self, world, fc, cfg):
        self.world, self.fc, self.cfg = world, fc, cfg
        self.mode = "off"
        self.thorough = False
        self.hfov = math.radians(cfg["camera"]["hfov_deg"])
        self.vfov = 2 * math.atan(math.tan(self.hfov / 2) * 9 / 16)

    def set_mode(self, mode, pitch=None):
        self.mode = mode
        time.sleep(0.5)

    def save_frame(self, tag, frame=None):
        pass

    def snapshot(self):
        s = empty_snapshot()
        s["t"] = time.time()
        n0, e0 = self.fc.ne()
        alt, yaw = max(self.fc.alt, 0.3), self.fc.yaw
        vn, ve = self.fc.vel_ne
        hovering = math.hypot(vn, ve) < 0.4
        if self.mode == "down":
            hx, hz = alt * math.tan(self.hfov / 2), alt * math.tan(self.vfov / 2)

            def in_view(n, e, k=1.0):
                f, l = geo.ne_to_body(n - n0, e - e0, yaw)
                return abs(f) < hz * k and abs(l) < hx * k     # image top = forward, 16:9 wide sideways

            for q in self.world.qrs + [self.world.start_qr]:
                if not in_view(q["n"], q["e"]):
                    continue
                readable = hovering and alt <= 10.5 and in_view(q["n"], q["e"], 0.7)
                # the pattern needs ~7 px per module: from a hover at <= 6.5 m only (as with the real camera)
                pattern = readable and alt <= 6.5
                s["qrs"].append({"text": q["text"] if readable else None, "sig": _sim_pattern(q["text"]) if pattern else None,
                                 "n": q["n"], "e": q["e"]})
            for z in self.world.red:
                if any(in_view(n, e) for n, e in z) or geo.point_in_poly((n0, e0), z):
                    s["red"].append(list(z))
                    if geo.point_in_poly((n0, e0), z):
                        s["red_centre"] = 1.0
        elif self.mode == "forward":
            seen = []
            for b, facing in self.world.banners:
                d = geo.dist((n0, e0), b)
                err = geo.wrap_pi(geo.bearing((n0, e0), b) - yaw)
                front = math.cos(geo.bearing(b, (n0, e0)) - facing) > 0.2     # printed side only
                if 1.0 < d < 25 and abs(err) < self.hfov / 2 and front:
                    seen.append(err)
            if seen:
                s["banner"] = min(seen, key=abs) + random.gauss(0, 0.005)
        return s
