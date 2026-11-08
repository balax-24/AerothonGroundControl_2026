"""Fly a 3.5 m corridor using the scanning rangefinder: stay centred, stop at obstacles,
find a gap at least `min_gap` wide, sidestep into it, settle, re-scan, carry on."""
import logging
import math
import statistics
import time

from . import geo

log = logging.getLogger("corridor")


class CorridorNav:
    def __init__(self, fc, scanner, scan, cfg, entry, exit_, alt, check, init_bias=0.0):
        c = cfg["corridor"]
        self.fc, self.scanner, self.scan, self.c, self.alt, self.check = fc, scanner, scan, c, alt, check
        self.entry, self.exit = entry, exit_
        self.axis = geo.bearing(entry, exit_)              # heading along the corridor
        self.length = geo.dist(entry, exit_) or c["length"]
        self.half_w = c["width"] / 2
        self.tube = c["drone_half_width"] + c["side_margin"]    # half-width the drone needs
        self.lat_max = max(0.0, self.half_w - self.tube)        # furthest we may move off centre
        self.bias = init_bias                               # GPS -> wall correction (left +)
        self.target = 0.0                                   # wanted lateral position, left of centre +
        self._last_log = 0.0
        self.obstacle_along = None
        self.obst_map = set()       # every obstacle point seen in this corridor: (along, lateral), 5 cm grid
        self.along_now = 0.0

    # ---------- where are we ----------
    def _gps_lateral(self):
        n, e = self.fc.ne()
        dn, de = n - self.entry[0], e - self.entry[1]
        along = dn * math.cos(self.axis) + de * math.sin(self.axis)
        left = -(-dn * math.sin(self.axis) + de * math.cos(self.axis))
        return along, left

    def _points(self):
        """Recent scan points in corridor-aligned body frame: (forward, left of drone)."""
        return self.scan.body_points(self.fc.ne(), self.axis, max_age=1.6)

    def _walls(self, pts, est):
        """Distances to the left / right wall. A point only counts as wall if it lies where a wall
        should be (within 0.4 m of +-half_w, given our estimate `est`): an obstacle face beside
        us must never be taken for a wall, or the lateral estimate is pulled into the board."""
        hw, tol = self.half_w, 0.4
        left = [y for x, y in pts if -0.8 < x < 1.2 and y > 0.3 and abs(y + est - hw) < tol]
        right = [-y for x, y in pts if -0.8 < x < 1.2 and y < -0.3 and abs(y + est + hw) < tol]
        L = statistics.median(left) if len(left) >= 3 else None
        R = statistics.median(right) if len(right) >= 3 else None
        return L, R

    def lateral(self, pts):
        """Our position left of the corridor centre, fused from GPS and the walls."""
        along, gps_left = self._gps_lateral()
        est = gps_left + self.bias
        L, R = self._walls(pts, est)
        # Beside an obstacle one side reads the obstacle face, not the wall. Build every
        # possible estimate and only trust the one that agrees with where we think we are.
        cands = []
        if L is not None and R is not None and abs(L + R - 2 * self.half_w) < 0.25:
            cands.append((R - L) / 2)
        if L is not None and L < self.half_w + 0.3:
            cands.append(self.half_w - L)
        if R is not None and R < self.half_w + 0.3:
            cands.append(R - self.half_w)
        both_clean = L is not None and R is not None and abs(L + R - 2 * self.half_w) < 0.15
        if cands:
            meas = min(cands, key=lambda m: abs(m - est))
            if abs(meas - est) < (0.5 if both_clean else 0.25):   # two clean walls may correct more
                self.bias += 0.3 * (meas - est)
                est = gps_left + self.bias
        return along, est, L, R

    # ---------- what is ahead ----------
    def _tube_hits(self, pts, lat_now, c):
        """Forward distances of points inside the drone-wide tube at lateral c (corridor frame)."""
        out = []
        for x, y in pts:
            yc = y + lat_now
            if abs(yc) > self.half_w - 0.25:                # that's a wall, not an obstacle
                continue
            if 0.2 < x < self.c["lookahead"] and abs(yc - c) < self.tube:
                out.append(x)
        return out

    def _remember(self, pts, along, lat_now):
        """Add obstacle points (not walls) to the corridor map. The scan itself only keeps ~1.5 s
        and hardly sees a thin board edge-on once it is beside us, so the map is what tells us
        a board is still next to the props."""
        for x, y in pts:
            yc = y + lat_now
            if abs(yc) <= self.half_w - 0.25 and -1.0 < x < self.c["lookahead"]:
                self.obst_map.add((round((along + x) / 0.05), round(yc / 0.05)))

    def side_clear(self, pts, lat_now, target):
        """A sideways slide from lat_now to target must not sweep the props through anything
        beside us: any mapped obstacle point within prop reach fore and aft whose lateral
        position lies in the band the drone would sweep."""
        lo, hi = min(lat_now, target) - self.tube, max(lat_now, target) + self.tube
        reach = self.tube + 0.15
        for ka, ky in self.obst_map:
            a, yc = ka * 0.05, ky * 0.05
            if abs(a - self.along_now) < reach and lo < yc < hi:
                return False
        return True

    def _with_map(self, pts, lat_now):
        """Latest scan plus every mapped obstacle point ahead, in the same body frame."""
        ahead = [(ka * 0.05 - self.along_now, ky * 0.05 - lat_now) for ka, ky in self.obst_map
                 if -0.5 < ka * 0.05 - self.along_now < self.c["lookahead"]]
        return list(pts) + ahead

    def _creep(self, dist=0.3, speed=0.2):
        t0 = time.time()
        while time.time() - t0 < dist / speed:
            self.check()
            self._cmd(speed, 0)
            time.sleep(0.1)
        self._hold(self.c["settle_s"])

    def lane_clear(self, lat_now, target):
        """Moving forward while drifting from lat_now to target is only safe if no mapped
        obstacle lies in the swept band from just behind us to the look-ahead distance."""
        lo, hi = min(lat_now, target) - self.tube, max(lat_now, target) + self.tube
        a0, a1 = self.along_now - self.tube - 0.15, self.along_now + self.c["lookahead"]
        for ka, ky in self.obst_map:
            a, yc = ka * 0.05, ky * 0.05
            if a0 < a < a1 and lo < yc < hi:
                return False
        return True

    def _back_off(self, seconds=2.0, speed=0.3):
        t0 = time.time()
        while time.time() - t0 < seconds:
            self.check()
            self._cmd(-speed, 0)
            time.sleep(0.1)
        self._hold(self.c["settle_s"])

    def front(self, pts, lat_now, c):
        hits = self._tube_hits(pts, lat_now, c)
        return min(hits) if hits else 99.0

    def choose_gap(self, pts, lat_now):
        """Group free lateral positions into openings and aim for the middle of the opening
        nearest to us, so we pass with the most room on both sides."""
        n = int(self.lat_max / 0.04)
        cands = [k * 0.04 for k in range(-n, n + 1)]          # 4 cm steps: the corridor is narrow
        runs, cur = [], []
        for c in cands:
            if not self._tube_hits(pts, lat_now, c):
                cur.append(c)
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        if not runs:
            return None
        centres = [round((r[0] + r[-1]) / 2, 2) for r in runs]
        return min(centres, key=lambda c: abs(c - lat_now))

    # ---------- control ----------
    def _cmd(self, fwd, left):
        self.fc.vel_body_cmd(fwd, left, self.alt, self.axis)

    def _hold(self, seconds):
        t0 = time.time()
        while time.time() - t0 < seconds:
            self.check()
            self._cmd(0, 0)
            time.sleep(0.1)

    def _wait_sweeps(self, n):
        self.scanner.slow = True
        s0 = self.scan.sweeps
        t0 = time.time()
        while self.scan.sweeps - s0 < n and time.time() - t0 < 6:
            self.check()
            self._cmd(0, 0)
            time.sleep(0.1)
        self.scanner.slow = False

    def run(self):
        c = self.c
        self.scan.clear()
        self.scanner.start()
        self._hold(1.0)
        t_start = time.time()
        attempts = 0
        state = "FOLLOW"
        self.fc.say("corridor: start")
        while True:
            self.check()
            if time.time() - t_start > c["max_time_s"]:
                self.fc.say("corridor: timeout")
                return "timeout"
            pts = self._points()
            along, lat, L, R = self.lateral(pts)
            self.along_now = along
            self._remember(pts, along, lat)
            if time.time() - self._last_log > 5.0:
                self._last_log = time.time()
                log.info("corridor %s: %.0f s, along %.1f / %.1f m, lat %+.2f (target %+.2f), walls L %s R %s, %d pts",
                         state, time.time() - t_start, along, self.length, lat, self.target,
                         "-" if L is None else f"{L:.2f}", "-" if R is None else f"{R:.2f}", len(pts))

            if along > self.length + c["exit_margin"]:
                self.fc.say("corridor: exit")
                self.scanner.stop()
                return "exited"

            if state == "FOLLOW":
                if self.obstacle_along is not None and along > self.obstacle_along + 0.8:
                    if self.front(pts, lat, 0.0) > c["stop_dist"] and self.lane_clear(lat, 0.0):
                        self.target, self.obstacle_along = 0.0, None
                f = self.front(pts, lat, self.target)
                if f < c["stop_dist"]:
                    self.fc.say(f"obstacle {f:.1f} m - stop, scan")
                    self._hold(c["settle_s"])
                    state = "SCAN"
                    continue
                v = c["speed"] * max(0.3, min(1.0, (f - c["stop_dist"]) / (c["slow_dist"] - c["stop_dist"])))
                vl = max(-c["max_lateral_speed"], min(c["max_lateral_speed"], c["kp_lateral"] * (self.target - lat)))
                if abs(self.target - lat) > 0.1 and not self.lane_clear(lat, self.target):
                    vl = 0.0                                   # hold our lane until the drift is clear
                self._cmd(v, vl)

            elif state == "SCAN":
                self._wait_sweeps(c["scan_sweeps"])
                pts = self._points()
                along, lat, L, R = self.lateral(pts)
                self.along_now = along
                self._remember(pts, along, lat)
                pts = self._with_map(pts, lat)
                gap = self.choose_gap(pts, lat)
                if gap is None:
                    attempts += 1
                    self.fc.say(f"no gap, attempt {attempts}")
                    if attempts >= c["max_attempts"]:
                        return "blocked"
                    t0 = time.time()
                    while time.time() - t0 < 1.5:          # back off a little and look again
                        self.check()
                        self._cmd(-0.4, 0)
                        time.sleep(0.1)
                    self._hold(c["settle_s"])
                    continue
                if not self.side_clear(pts, lat, gap):
                    # something is right beside us (e.g. the board we just passed): sliding now
                    # would sweep the props through it. If our own lane is still clear ahead,
                    # creep forward past it; otherwise back off ~0.6 m. Then look again.
                    step = 0.15
                    if self.front(pts, lat, lat) - step > self.tube + 0.15 + 0.1:
                        self.fc.say("beside an obstacle - creeping forward past it")
                        self._creep(step, 0.15)
                    else:
                        self.fc.say("too close beside an obstacle - backing off")
                        self._back_off()
                    continue
                attempts = 0
                self.target = gap
                self.obstacle_along = along + self.front(pts, lat, lat)
                self.fc.say(f"gap at {gap:+.1f} m - sidestep")
                state = "SIDESTEP"

            elif state == "SIDESTEP":
                err = self.target - lat
                if abs(err) < 0.12:
                    self._hold(c["settle_s"])                  # set delay, then look again
                    self._wait_sweeps(1)
                    pts = self._points()
                    along, lat, L, R = self.lateral(pts)
                    if self.front(pts, lat, self.target) < c["stop_dist"] + 0.3:
                        state = "SCAN"
                    else:
                        state = "FOLLOW"
                    continue
                if not self.side_clear(pts, lat, self.target):
                    self.fc.say("obstacle beside us while sidestepping - stop, back off")
                    self._back_off()
                    state = "SCAN"
                    continue
                vl = max(-c["max_lateral_speed"], min(c["max_lateral_speed"], c["kp_lateral"] * err))
                self._cmd(0, vl)
            time.sleep(0.1)
