"""Corridor controller: centring, obstacle side-stepping, rangefinder stop.

Pure logic (no I/O) so it can be tested in simulation. Frame: s = metres along the
corridor from the entry, d = metres right of the centreline (facing the exit).
Rule of the controller: it NEVER moves forward unless it is sure the path ahead is clear.
"""
import math
import time
from collections import deque

from vehicle import wrap_pi


class CorridorPilot:
    def __init__(self, entry, exit_, c, now=time.time):
        self.p0 = entry
        dn, de = exit_[0] - entry[0], exit_[1] - entry[1]
        self.L = math.hypot(dn, de)
        self.u = (dn / self.L, de / self.L)
        self.v = (-self.u[1], self.u[0])          # right of travel direction
        self.yaw_ref = math.atan2(self.u[1], self.u[0])
        self.c = c
        self.now = now
        self.half = c["width"] / 2
        # lateral offset to pass an obstacle = keep-out half-width + tracking tolerance (so the
        # forward free-space check, which uses the same tolerance band, sees a clear path)
        self.need = c["obstacle_width"] / 2 + c["clear_r"] + 0.05
        self.limit = self.half - c["drone_radius"] - c["wall_margin"]
        self.tan_h = math.tan(math.radians(c["hfov_deg"]) / 2)
        self.tan_v = math.tan(math.radians(c["vfov_deg"]) / 2)
        self.lock = None                          # nearest confirmed obstacle
        self.tracks = []
        self.hist = deque(maxlen=60)               # (t, s, d, yaw) for camera-delay compensation
        self.bias = 0.0
        self.points = {}                           # TFmini-S hits in corridor frame: grid cell -> (s, d, t)
        self.wall_updates = 0
        self.last_move = now()
        self.min_wall_clear = 99.0

    # ---- geometry ----
    def sd(self, ne):
        rn, re = ne[0] - self.p0[0], ne[1] - self.p0[1]
        return rn * self.u[0] + re * self.u[1], rn * self.v[0] + re * self.v[1]

    def _shift(self, delta):
        """Lateral estimate changed by delta: everything measured relative to the drone moves with it."""
        if delta == 0:
            return
        self.bias += delta
        for t in self.tracks:
            t["d"] += delta
        self.points = {k: (v[0], v[1] + delta, v[2]) for k, v in self.points.items()}
        self.hist = deque(((h[0], h[1], h[2] + delta, h[3]) for h in self.hist), maxlen=self.hist.maxlen)

    def _lateral(self, d_pos, left, right):
        """Fuse GPS lateral with wall rangefinders (bias-corrected, robust to obstacle occlusion)."""
        if left is not None and right is not None:
            if abs((left + right) - self.c["width"]) < self.c["wall_sum_tol"]:
                self._shift(0.3 * (((left - right) / 2) - d_pos - self.bias))
                self.wall_updates += 1
        return d_pos + self.bias

    def _obstacle(self, s, d, ob, r_fwd, yaw):
        """Obstacle centre in corridor frame. Includes heading error (camera not aligned).
        Distance: box-height estimate, replaced by a TFmini-S hit inside the box's bearing span
        (ob['dist'], measured 10-15 cm above the camera - same bearing) when they agree."""
        h = max(ob["h"], 1e-3)
        dist = self.c["obstacle_height"] / (2 * self.tan_v * h)       # along camera axis
        if ob.get("dist") is not None and abs(ob["dist"] - dist) < 0.4 * dist + 0.3:
            dist = ob["dist"]
        elif r_fwd is not None and abs(ob["cx"] - 0.5) < 0.12 and abs(r_fwd - dist) < 1.5:
            dist = r_fwd
        lat_cam = dist * (ob["cx"] - 0.5) * 2 * self.tan_h             # right of camera axis
        e = wrap_pi(yaw - self.yaw_ref)                                 # heading error, + = turned right
        return (s + dist * math.cos(e) - lat_cam * math.sin(e),
                d + dist * math.sin(e) + lat_cam * math.cos(e))

    def _choose_ref(self, d_obs, d):
        opts = [r for r in (d_obs + self.need, d_obs - self.need) if abs(r) <= self.limit]
        if not opts:
            return None
        return min(opts, key=lambda r: abs(r - d))

    # ---- main step ----
    def _pose_at(self, t, s, d, yaw):
        """Drone pose when the camera frame was captured (frames arrive late)."""
        best = None
        for h in self.hist:
            if h[0] <= t:
                best = h
        return (best[1], best[2], best[3]) if best else (s, d, yaw)

    def add_scan(self, scan, s, d, yaw):
        """scan: [(t, angle_rad (+left), dist_m)] from the sweep; placed using the pose at time t."""
        c = self.c
        fwd = c.get("rf_mount_fwd", 0.10)
        e_now = wrap_pi(yaw - self.yaw_ref)
        for t, ang, dist in scan:
            ps, pd, pyaw = self._pose_at(t, s, d, yaw)
            e = wrap_pi(pyaw - self.yaw_ref)
            phi = e - ang                                   # bearing right-positive in corridor frame
            sp = math.sin(phi)
            # wall hit? -> correct the GPS lateral error (bias) from it
            if abs(sp) > 0.6:
                side = 1.0 if sp > 0 else -1.0
                r_wall = (side * self.half - pd - fwd * math.sin(e)) / sp
                if abs(dist - r_wall) < c.get("wall_gate", 0.6):
                    innov = (side * self.half - dist * sp - fwd * math.sin(e)) - pd
                    self._shift(0.25 * innov)
                    pd += 0.25 * innov
                    self.wall_updates += 1
            qs = ps + fwd * math.cos(e) + dist * math.cos(phi)
            qd = pd + fwd * math.sin(e) + dist * sp
            if abs(qd) > self.half - c.get("wall_band", 0.25) or dist > c.get("scan_max", 7.0):
                continue                                    # wall (handled by limits) or too far
            key = (round(qs / 0.1), round(qd / 0.1))
            self.points[key] = (qs, qd, t)
        # forget points well behind us
        self.points = {k: v for k, v in self.points.items() if v[0] > s - 1.5}

    def fuse_box_distance(self, obstacles, scan, cam_age):
        """Give each camera box the TFmini-S distance measured inside its bearing span."""
        for ob in obstacles or []:
            b0 = math.atan((ob["cx"] - ob["w"] / 2 - 0.5) * 2 * self.tan_h)   # right-positive bearings
            b1 = math.atan((ob["cx"] + ob["w"] / 2 - 0.5) * 2 * self.tan_h)
            ds = [dist for t, ang, dist in scan if b0 <= -ang <= b1]
            ob["dist"] = min(ds) if ds else None

    def step(self, ne, yaw, r_fwd, left, right, obstacles, obs_age=0.0, scan=None):
        """obs_age: seconds between camera capture and now (GCS relay + YOLO).
        scan: new TFmini-S sweep readings since the last call (see Scanner.points)."""
        c = self.c
        if ne is None or yaw is None:
            return 0, 0, 0, "stop:no position"
        s, d_pos = self.sd(ne)
        d = self._lateral(d_pos, left, right)
        now = self.now()
        self.hist.append((now, s, d, yaw))
        if s >= self.L + c["exit_extra"]:
            return 0, 0, 0, "done"
        if c["expect_obstacles"] and scan:
            b0 = self.bias
            self.add_scan(scan, s, d, yaw)
            d += self.bias - b0
            self.fuse_box_distance(obstacles, [p for p in scan if now - p[0] < 0.6], obs_age)

        # obstacle tracking: every obstacle gets its own track (s, d in corridor frame).
        # Only boxes fully inside the frame are used - a cut-off box gives a wrong distance.
        if c["expect_obstacles"]:
            if obs_age > c.get("max_frame_age", 0.9):
                obstacles = []                           # too old to trust: ignore (rangefinder still guards)
            cs, cd, cyaw = self._pose_at(now - obs_age, s, d, yaw) if obs_age > 0 else (s, d, yaw)
            for ob in obstacles or []:
                full = (ob["h"] < 0.92 and ob["cx"] - ob["w"] / 2 > 0.02 and ob["cx"] + ob["w"] / 2 < 0.98)
                if not full:
                    continue
                rf = r_fwd if obs_age < 0.15 else None   # rangefinder is "now", camera is "then"
                so, do = self._obstacle(cs, cd, ob, rf, cyaw)
                if so < s + 0.5 or so > s + c["look_ahead"]:
                    continue
                tr = next((t for t in self.tracks if abs(t["s"] - so) < 1.2 and abs(t["d"] - do) < 1.0), None)
                if tr is None:
                    self.tracks.append({"s": so, "d": do, "n": 1})
                else:
                    k = 1.0 / min(tr["n"] + 1, 5)
                    tr["s"] += k * (so - tr["s"])
                    tr["d"] += k * (do - tr["d"])
                    tr["n"] += 1
        # ---- safety-filtered velocity planner -----------------------------------------
        # Obstacles = thin boards (rectangles in s,d). For ~60 candidate (vx, vy) commands the
        # drone path for the next `horizon` s is predicted with a first-order lag (models real
        # ArduCopter drift while braking). A candidate is allowed only if EVERY predicted point
        # stays >= clear_r (drone radius + margin) from every board and inside the wall limits.
        # The allowed candidate closest to the desired command is flown.
        boards = []
        status = "run"
        if c["expect_obstacles"]:
            hd = c["obstacle_depth"] / 2
            self.tracks = [t for t in self.tracks if s <= t["s"] + hd + c["clear_r"] + 0.5]
            # lidar refines the camera: board hits near a track give its true lateral extent
            for t in self.tracks:
                near = [v[1] for v in self.points.values() if abs(v[0] - t["s"]) < 0.35 and abs(v[1] - t["d"]) < 1.2]
                if len(near) >= 2 and max(near) - min(near) >= 0.7 * c["obstacle_width"]:
                    t["d"] += 0.5 * ((max(near) + min(near)) / 2 - t["d"])
                    t["n"] = max(t["n"], 2)
                elif len(near) >= 1:                       # partial: board must contain the hits
                    lo, hi = min(near), max(near)
                    half_w = c["obstacle_width"] / 2
                    t["d"] = min(max(t["d"], hi - half_w), lo + half_w)
            confirmed = sorted((t for t in self.tracks if t["n"] >= 2), key=lambda t: t["s"])
            boards = [(t["s"] - hd, t["s"] + hd, t["d"] - c["obstacle_width"] / 2, t["d"] + c["obstacle_width"] / 2)
                      for t in confirmed]
            # every TFmini-S hit is a real surface: keep clear of it too (independent of the camera)
            boards += [(qs - 0.03, qs + 0.03, qd - 0.03, qd + 0.03) for qs, qd, _ in self.points.values()
                       if qs > s - 1.0]
            self.lock = None
            # plan for the next board as soon as we are level with the current one; the clearance
            # check below stops any lateral move that would cut the current board's corner
            ahead = [t for t in confirmed if t["s"] + hd > s]
            self.unknown_ahead = False
            if not ahead and self.points:                   # camera missed it, the scanner did not
                pts = sorted((v for v in self.points.values() if v[0] > s + 0.2), key=lambda v: v[0])
                if pts:
                    near = [v for v in pts if v[0] < pts[0][0] + 0.3]
                    lo, hi = min(v[1] for v in near), max(v[1] for v in near)
                    if hi - lo >= 0.8 * c["obstacle_width"]:          # board width measured -> plan around it
                        ahead = [{"s": pts[0][0] + hd, "d": (lo + hi) / 2}]
                    elif pts[0][0] - s < 3.5:
                        self.unknown_ahead = True                      # partial view: slow, gather more hits
            if ahead:
                t0 = ahead[0]
                ref = self._choose_ref(t0["d"], d)
                if ref is None:
                    # only give up when the measurement is mature and the board is close;
                    # otherwise hold and keep measuring (camera + sweep converge as we wait)
                    if t0["s"] - s < 2.0 and self.wall_updates >= 10:
                        return 0, 0, 0, "abort:gap beside obstacle too small for drone"
                    self.unknown_ahead = True
                    ref = 0.0
                self.lock = {"s": t0["s"], "d": t0["d"], "ref": ref}
        d_ref = self.lock["ref"] if self.lock else 0.0

        # desired command
        vx_des = c["v_max"]
        if getattr(self, "unknown_ahead", False):
            vx_des = min(vx_des, c.get("v_unknown", 0.2))
        if c["expect_obstacles"] and self.wall_updates < c.get("warmup_wall_hits", 6):
            if s < 0.6:                                       # still at the mouth: walls not in the scan yet
                vx_des = min(vx_des, c.get("v_unknown", 0.2))  # creep in (forward range still limits)
                status = "run:creeping in to measure walls"
            else:
                vx_des, status = 0.0, "stop:measuring walls"  # inside: never go deeper unmeasured
        if r_fwd is None:
            vx_des, status = 0.0, "stop:forward rangefinder stale"
        else:
            vx_des = min(vx_des, c["k_fwd"] * (r_fwd - c["stop_dist"]))
        vy_des = max(-c["v_lat_max"], min(c["v_lat_max"], c["k_lat"] * (d_ref - d)))

        # current velocity estimate (corridor frame) from pose history
        v0s = v0d = 0.0
        old = [h for h in self.hist if now - h[0] >= 0.25]
        if old:
            h = old[-1]
            dt = max(now - h[0], 1e-3)
            v0s, v0d = (s - h[1]) / dt, (d - h[2]) / dt

        def path_ok(vx, vy):
            tau, T, n = c["lag_tau"], c["horizon"], 8
            worst = 99.0
            for i in range(1, n + 1):
                t = T * i / n
                k = tau * (1 - math.exp(-t / tau))
                ps = s + v0s * k + vx * (t - k)
                pd = d + v0d * k + vy * (t - k)
                for (s0, s1, d0, d1) in boards:
                    ds = max(s0 - ps, 0.0, ps - s1)
                    dd = max(d0 - pd, 0.0, pd - d1)
                    worst = min(worst, math.hypot(ds, dd) - c["clear_r"])
                worst = min(worst, (self.limit + 0.05) - abs(pd))
            return worst

        best, best_cost, best_clear = None, 1e9, -1e9
        rescue, rescue_clear = (0.0, 0.0), -1e9
        vx_set = {0.0, -0.15, round(max(0.0, vx_des), 3)}
        vx_set |= {v for v in (0.05, 0.1, 0.2, 0.3, 0.4, 0.5) if v <= vx_des + 1e-6}
        for vx in sorted(vx_set):
            for j in range(-5, 6):
                vy = c["v_lat_max"] * j / 5
                cl = path_ok(vx, vy)
                if cl > rescue_clear:
                    rescue, rescue_clear = (vx, vy), cl
                if cl >= 0:
                    cost = 4 * (vx_des - vx) ** 2 + (vy_des - vy) ** 2 + (0.5 if vx < 0 else 0)
                    if cost < best_cost:
                        best, best_cost = (vx, vy), cost
        if best is None:
            best = rescue                                   # nothing fully safe: move to max clearance
            status = "stop:no safe velocity - escaping"
        vx, vy = best

        for side, rng, sign in (("left", left, +1), ("right", right, -1)):
            if rng is not None:
                self.min_wall_clear = min(self.min_wall_clear, rng)
                if rng < c["drone_radius"] + c["side_stop"]:
                    vy = sign * c["v_lat_max"]              # hardware rangefinder says too close
                    vx = min(vx, 0.0)
                    status = f"stop:too close {side}"
        if r_fwd is not None and r_fwd < c["stop_dist"]:
            vx = min(vx, -0.15 if r_fwd < c["stop_dist"] - 0.3 else 0.0)

        yaw_rate = max(-0.3, min(0.3, 0.8 * wrap_pi(self.yaw_ref - yaw)))

        t = now
        if vx > 0.05:
            self.last_move = t
        elif t - self.last_move > c["stall_timeout"]:
            return 0, 0, 0, "abort:no forward progress (blocked)"
        return vx, vy, yaw_rate, status
