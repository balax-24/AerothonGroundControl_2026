"""Mission 2 sequence. Every loop calls self.check(), which stops the script the moment the
pilot leaves GUIDED, and sends the drone home if the mission clock runs out."""
import json
import logging
import math
import os
import time

import numpy as np

from . import geo, pattern, vision
from .corridor import CorridorNav

log = logging.getLogger("mission")
STATE_DIR = os.path.join(os.path.dirname(__file__), "..", "state")


class Abort(Exception):
    pass


class PilotTookOver(Exception):
    pass


class Mission:
    def __init__(self, fc, perception, scanner, scan, winch, cfg):
        self.fc, self.per, self.scanner, self.scan, self.winch, self.cfg = fc, perception, scanner, scan, winch, cfg
        self.m = cfg["mission"]
        self.t0 = None
        self.target = None          # {"text": str|None, "sig": pattern signature|None}
        self.scores = []            # [((n, e), similarity)] of every code checked
        self.nogo = []
        self.visited = []           # (n, e) of codes already inspected

    # ---------------- safety ----------------
    def check(self):
        if self.t0 is not None and self.fc.mode != "GUIDED":
            raise PilotTookOver(self.fc.mode)
        if self.t0 is not None and time.time() - self.t0 > self.m["max_mission_s"]:
            raise Abort("mission time limit")

    def _hold(self, seconds, yaw=None):
        t0 = time.time()
        while time.time() - t0 < seconds:
            self.check()
            self.fc.hold(yaw)
            time.sleep(0.1)

    def _fly(self, ne, alt, yaw=None, on_tick=None, timeout=90):
        return self.fc.fly_to(ne[0], ne[1], alt, yaw=yaw, tol=self.m["arrive_tol_m"], alt_tol=self.m["alt_tol_m"],
                              timeout=timeout, check=self.check, on_tick=on_tick)

    # ---------------- geometry: Mission Planner first, config.yaml as fallback ----------------
    def load_geometry(self):
        g, home = self.cfg["geometry"], self.fc.home
        to_ne = lambda ll: geo.ne_from_latlon(home[0], home[1], ll[0], ll[1])
        rp = lambda s: geo.resolve_point(s, *home)
        use_fc = not getattr(self, "config_geometry", False)
        wps = self.fc.mission_points() if use_fc and hasattr(self.fc, "mission_points") else None
        fence = self.fc.fence_polygon() if use_fc and hasattr(self.fc, "fence_polygon") else None
        if wps and len(wps) >= 4:
            ne = [to_ne(p) for p in wps]
            self.fwd_entry, self.fwd_exit, self.ret_entry, self.ret_exit = ne[:4]
            zone_pts = ne[4:] if len(ne) >= 7 else None
            src = "Mission Planner waypoints"
        else:
            self.fwd_entry, self.fwd_exit = rp(g["forward_corridor"]["entry"]), rp(g["forward_corridor"]["exit"])
            self.ret_entry, self.ret_exit = rp(g["return_corridor"]["entry"]), rp(g["return_corridor"]["exit"])
            zone_pts = None
            src = "config.yaml"
        self.fence = [to_ne(p) for p in fence] if fence else None
        if zone_pts:
            self.zone = zone_pts
        elif self.fence:
            # whole-field geofence: search only the part beyond the forward corridor exit
            axis = geo.bearing(self.fwd_entry, self.fwd_exit)
            start = (self.fwd_exit[0] + 1.5 * math.cos(axis), self.fwd_exit[1] + 1.5 * math.sin(axis))
            self.zone = geo.clip_halfplane(self.fence, start, axis)
        elif g.get("delivery_zone"):
            self.zone = [rp(p) for p in g["delivery_zone"]]
        else:
            raise Abort("no delivery zone: upload the geofence or set geometry.delivery_zone")
        self.landing = rp(g["landing"]) if g.get("landing") else (0.0, 0.0)
        self.fc.say(f"corridors from {src}")
        self.fc.say(f"fence {len(self.fence) if self.fence else 0} pts, zone {len(self.zone)} pts")
        log.info("fwd %s->%s ret %s->%s zone %s", self.fwd_entry, self.fwd_exit, self.ret_entry, self.ret_exit, self.zone)

    # ---------------- target memory (for a restart from the delivery-zone start point) ----------------
    def save_target(self):
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(os.path.join(STATE_DIR, "target.json"), "w") as f:
            json.dump({"text": self.target.get("text"), "t": time.time()}, f)
        if self.target.get("sig") is not None:
            np.save(os.path.join(STATE_DIR, "target_sig.npy"), self.target["sig"])

    def load_target(self):
        p = os.path.join(STATE_DIR, "target.json")
        if not os.path.exists(p):
            raise Abort("no stored target - the start QR must be scanned first")
        with open(p) as f:
            d = json.load(f)
        sp = os.path.join(STATE_DIR, "target_sig.npy")
        self.target = {"text": d.get("text"), "sig": np.load(sp) if os.path.exists(sp) else None}
        self.fc.say("target loaded from start-QR scan")

    def is_target(self, text, sig):
        t = self.cfg["target"]
        return vision.same_code(self.target, text, sig, t["min_similarity"], t.get("use_text", True))

    # ---------------- steps ----------------
    def wait_start(self, go_now=False):
        rc = self.cfg["start"]
        ch, thr = rc["rc_channel"], rc["rc_threshold"]
        self.fc.say(f"ready - flip ch{ch} switch LOW then HIGH to start")
        seen_low = False
        while not go_now:                 # needs a LOW -> HIGH flip: a switch left high at boot won't start it
            v = self.fc.rc(ch)
            if 900 < v < thr - 200:
                seen_low = True
            elif v > thr and seen_low:
                break
            time.sleep(0.1)
        self.fc.say("START")

    def takeoff(self):
        # the take-off point (= landing point) was fixed at start-up: never start while flying
        if self.fc.armed or self.fc.alt > 1.0:
            raise Abort(f"already armed / airborne ({self.fc.alt:.1f} m) - land and disarm first")
        if not self.fc.set_mode("GUIDED"):
            raise Abort("could not enter GUIDED")
        if not self.fc.arm():
            raise Abort("arming failed")
        self.t0 = time.time()
        self.fc.takeoff(self.m["takeoff_alt"])
        self.fc.wait_alt(self.m["takeoff_alt"], tol=0.35, timeout=25, check=self.check)
        self.fc.say(f"take-off done {self.fc.alt:.1f} m")

    def _read_code_here(self, near, radius, seconds):
        """Hover and collect every reading of the code nearest `near`. Returns (text, sig, pos)."""
        self.per.thorough = True
        texts, sigs, pos = [], [], None
        t0 = time.time()
        try:
            while time.time() - t0 < seconds:
                self.check()
                self.fc.hold()
                for q in self.per.snapshot()["qrs"]:
                    if near is None or geo.dist((q["n"], q["e"]), near) < radius:
                        pos = (q["n"], q["e"])
                        if q["text"]:
                            texts.append(q["text"])
                        if q["sig"] is not None:
                            sigs.append(q["sig"])
                time.sleep(0.1)
        finally:
            self.per.thorough = False
        text = max(set(texts), key=texts.count) if texts else None
        sig = pattern.medoid(sigs)     # the reading that agrees best with the others
        return text, sig, pos

    def scan_start_qr(self):
        self.per.set_mode("down")
        yaw = self.fc.yaw
        n, e = self.fc.ne()
        dn, de = geo.body_to_ne(self.m["qr_forward_m"], 0, yaw)
        self._fly((n + dn, e + de), self.m["takeoff_alt"], yaw=yaw, timeout=15)
        self._hold(self.m["hover_decode_s"], yaw)
        use_text = self.cfg["target"].get("use_text", True)
        got = (lambda t, s: s is not None or (use_text and t is not None))   # pattern-only needs the pattern
        t0 = time.time()
        text = sig = pos = None
        while time.time() - t0 < self.m["start_qr_timeout_s"] and not got(text, sig):
            t, s, p = self._read_code_here(None, 0, 2.0)
            text, sig, pos = t or text, s if s is not None else sig, p or pos
        # the start code has the same pattern as the target: never "find" it again in the search
        self.visited.append(pos or self.fc.ne())
        if not got(text, sig):
            raise Abort("start QR not seen" if text is None else "start QR read, but its pattern could not be captured")
        self.target = {"text": text, "sig": sig}
        self.save_target()
        self.per.save_frame("start_qr")
        self.fc.say(f"target stored ({'pattern' if sig is not None else 'text only'}{' + text' if sig is not None and text else ''})")

    def align_banner(self, entry, exit_, color="green"):
        """Stand off before the entry, find the banner (green = entry corridor, blue = exit
        corridor), strafe until it is dead ahead.
        Returns our lateral offset from the surveyed corridor line when aligned (else None)."""
        b = self.cfg["banner"]
        axis = geo.bearing(entry, exit_)
        back = self.m["approach_back_m"]
        stand = (entry[0] - back * math.cos(axis), entry[1] - back * math.sin(axis))
        self.per.banner_color = color
        self.per.set_mode("forward", pitch=b["gimbal_pitch_deg"])
        self._fly(stand, self.m["approach_alt"], yaw=axis)
        self._hold(1.0, axis)
        t0, good_since = time.time(), None
        while time.time() - t0 < b["timeout_s"]:
            self.check()
            err = self.per.snapshot()["banner"]
            if err is None or abs(err) > math.radians(b["max_dev_deg"]):
                self.fc.hold(axis)
                good_since = None
            elif abs(err) < math.radians(b["aligned_deg"]):
                self.fc.hold(axis)
                good_since = good_since or time.time()
                if time.time() - good_since > b["aligned_hold_s"]:
                    self.per.save_frame("banner")
                    n, e = self.fc.ne()
                    dn, de = n - entry[0], e - entry[1]
                    left = dn * math.sin(axis) - de * math.cos(axis)
                    self.fc.say(f"banner aligned, {left:+.2f} m off survey line")
                    return left
            else:
                lateral = math.tan(err) * (back + 0.5)    # banner right of centre -> move right
                v = max(-0.3, min(0.3, 0.6 * lateral))
                self.fc.vel_body_cmd(0, -v, self.m["approach_alt"], axis)
                good_since = None
            time.sleep(0.1)
        self.fc.say("banner not confirmed - using surveyed corridor line")
        self._fly(stand, self.m["approach_alt"], yaw=axis, timeout=10)
        return None

    def corridor(self, entry, exit_, offset):
        axis = geo.bearing(entry, exit_)
        self.per.set_mode("forward")                       # camera faces forward in the corridor
        n, e = self.fc.ne()
        self._fly((n, e), self.m["corridor_alt"], yaw=axis, timeout=20)
        nav = CorridorNav(self.fc, self.scanner, self.scan, self.cfg, entry, exit_, self.m["corridor_alt"], self.check,
                          init_bias=-offset if offset is not None else 0.0)
        res = nav.run()
        if res != "exited":
            raise Abort(f"corridor {res}")

    # ---------- delivery zone ----------
    def _merge_red(self, polys):
        margin = self.cfg["search"]["red_margin_m"]
        for p in polys:
            if len(p) < 3:
                continue
            for z in self.nogo:
                if any(geo.dist_point_poly(v, z.poly) < 1.5 for v in p):
                    z.poly = geo.convex_hull(z.poly + p)
                    break
            else:
                self.nogo.append(geo.NoGo(geo.convex_hull(p), margin))
                self.fc.say("red zone marked no-go")
                self.per.save_frame("red_zone")

    def _escape_red(self):
        """We are over red: move away from the zone centre (rule: out within 10 s; we allow 3 s)."""
        s = self.cfg["search"]
        n, e = self.fc.ne()
        if not self.nogo:
            return
        z = min(self.nogo, key=lambda z: geo.dist_point_poly((n, e), z.poly))
        cn = sum(p[0] for p in z.poly) / len(z.poly)
        ce = sum(p[1] for p in z.poly) / len(z.poly)
        d = math.hypot(n - cn, e - ce) or 1.0
        vn, ve = (n - cn) / d * s["red_escape_speed"], (e - ce) / d * s["red_escape_speed"]
        self.fc.say("over red - escaping", 4)
        t0 = time.time()
        while time.time() - t0 < s["red_escape_s"]:
            self.check()
            self.fc.vel_ne_cmd(vn, ve, 0)
            time.sleep(0.1)
            if not z.violates(self.fc.ne(), -z.margin):
                break
        self.fc.hold()

    def _best_scored(self):
        """Exactly one code is the target. If no score passed min_similarity, take the best one
        only if it is clearly ahead of every other code checked."""
        t = self.cfg["target"]
        if not self.scores:
            return None
        ranked = sorted(self.scores, key=lambda s: -s[1])
        best, second = ranked[0][1], (ranked[1][1] if len(ranked) > 1 else 0.0)
        if best >= t.get("fallback_min", 0.75) and best - second >= t.get("fallback_margin", 0.10):
            self.fc.say(f"best code {best:.2f} vs next {second:.2f} - taking it")
            return ranked[0][0]
        return None

    def _seen_before(self, n, e, r=2.0):
        return any(geo.dist((n, e), v) < r for v in self.visited)

    def _inspect(self, spot, alt):
        """Fly over a code, hover (set delay), read and compare it. A clear yes / no is decided
        at search height (a 1 m code is ~110 px from 10 m, enough for the pattern compare);
        nothing read, or a score in the grey zone, means a second look from confirm_alt.
        Returns (text, sig, pos, similarity)."""
        t = self.cfg["target"]
        self._fly(spot, alt, timeout=25)
        self._hold(self.m["hover_decode_s"])
        text, sig, pos = self._read_code_here(spot, 3.0, 1.5)
        sim = vision.sig_similarity(self.target.get("sig"), sig)
        unsure = sig is None or t.get("reject_below", 0.70) <= sim < t["min_similarity"]
        if unsure and alt > self.m["confirm_alt"] + 0.5:
            self._fly(spot, self.m["confirm_alt"], timeout=20)
            self._hold(self.m["hover_decode_s"])
            t2, s2, p2 = self._read_code_here(spot, 3.0, 1.5)
            if s2 is not None:
                text, sig, pos = t2 or text, s2, p2 or pos
                sim = vision.sig_similarity(self.target.get("sig"), sig)
            self._fly(spot, alt, timeout=20)
        return text, sig, pos or spot, sim

    def search(self, alt=None):
        s = self.cfg["search"]
        alt = alt or self.m["search_alt"]
        self.per.set_mode("down")
        hfov = math.radians(self.cfg["camera"]["hfov_deg"])
        spacing = 2 * alt * math.tan(hfov / 2) * 0.7 * (1 - s["overlap"])
        lanes = geo.lawnmower(self.zone, spacing, s["inset_m"], self.fc.ne())
        bounds = geo.shrink_poly(self.zone, 0.5)
        self.fc.say(f"search: {len(lanes) // 2} lanes, spacing {spacing:.1f} m")
        for _pass in range(s["passes"]):
            for wp in lanes:
                while True:
                    path = geo.plan_around(self.fc.ne(), wp, self.nogo, bounds)
                    if path is None:
                        self.fc.say("waypoint unreachable - skipping")
                        break
                    found = self._fly_search_leg(path, alt)
                    if found == "replan":
                        continue
                    if isinstance(found, tuple):
                        return found
                    break
            self.fc.say("search pass finished, no match")
            best = self._best_scored()
            if best:
                return best
            alt = self.m["confirm_alt"]
            self.visited = self.visited[:1]           # forget checked codes, but keep the start QR
        return None

    def _fly_search_leg(self, path, alt):
        s = self.cfg["search"]
        for p in path:
            event = {}

            def tick():
                snap = self.per.snapshot()
                if snap["red"]:
                    self._merge_red(snap["red"])
                    if not geo.segment_clear(self.fc.ne(), p, self.nogo):
                        event["replan"] = True
                        return True
                if snap["red_centre"] > s["red_center_frac"]:
                    event["escape"] = True
                    return True
                for q in snap["qrs"]:
                    if self._seen_before(q["n"], q["e"]):
                        continue
                    if geo.dist_point_poly((q["n"], q["e"]), self.zone) > 1.0:   # outside the search area
                        continue
                    event["qr"] = (q["n"], q["e"])
                    return True
                return False

            while True:
                res = self._fly(p, alt, on_tick=tick, timeout=120)
                if res != "interrupted":
                    break
                if event.pop("escape", False):
                    self._escape_red()
                    return "replan"
                if event.pop("replan", False):
                    self.fc.hold()
                    return "replan"
                spot = event.pop("qr", None)
                if spot:
                    self.fc.hold()
                    text, sig, pos, sim = self._inspect(spot, alt)
                    self.visited.append(pos)
                    self.scores.append((pos, sim))
                    if (text or sig is not None) and self.is_target(text, sig):
                        self.fc.say(f"MATCH - target code found (pattern {sim:.2f})")
                        self.per.save_frame("target")
                        return pos
                    self.fc.say(f"code no match (pattern {sim:.2f})")
                    return "replan"
        return None

    def deliver(self, pos, alt=None, release=True):
        d = self.cfg["delivery"]
        alt = alt or self.m["search_alt"]
        self.per.set_mode("down")
        self._fly(pos, alt, timeout=20)
        # centre on the code (bullseye), then go down to drop height while still centring
        for target_alt in (alt, self.m["drop_alt"]):
            good_since, t0 = None, time.time()
            while time.time() - t0 < 25:
                self.check()
                n, e = self.fc.ne()
                qs = [q for q in self.per.snapshot()["qrs"] if geo.dist((q["n"], q["e"]), pos) < 2.0]
                if qs:
                    pos = (qs[0]["n"], qs[0]["e"])
                dn, de = pos[0] - n, pos[1] - e
                err = math.hypot(dn, de)
                k = d["kp_center"]
                vn = max(-d["max_center_speed"], min(d["max_center_speed"], k * dn))
                ve = max(-d["max_center_speed"], min(d["max_center_speed"], k * de))
                vd = max(-0.8, min(0.8, 0.8 * (self.fc.alt - target_alt)))
                self.fc.vel_ne_cmd(vn, ve, vd)
                if err < d["center_tol_m"] and abs(self.fc.alt - target_alt) < self.m["alt_tol_m"]:
                    good_since = good_since or time.time()
                    if time.time() - good_since > d["center_hold_s"]:
                        break
                else:
                    good_since = None
                time.sleep(0.1)
        if not release:
            self.fc.say(f"TEST: over target at {self.fc.alt:.1f} m - would release here")
            self.per.save_frame("test_drop_point")
            self._hold(5.0)
            return
        self.fc.say(f"over target at {self.fc.alt:.1f} m - lowering")
        self.winch.deliver(lambda: (self.check(), self.fc.hold()))
        self.fc.say("payload lowered and released")

    def go_home_and_land(self):
        self.per.set_mode("off")
        self._fly(self.landing, self.m["home_alt"], timeout=40)
        self._hold(1.0)
        self.fc.set_mode("LAND")
        self.fc.say("LAND")
        t0 = time.time()
        while self.fc.armed and time.time() - t0 < 40:
            time.sleep(0.5)
        self.fc.say("landed")

    def return_lap(self):
        self._fly(self.fc.ne(), self.m["search_alt"], timeout=20)
        axis = geo.bearing(self.ret_entry, self.ret_exit)
        back = self.m["approach_back_m"]
        stand = (self.ret_entry[0] - back * math.cos(axis), self.ret_entry[1] - back * math.sin(axis))
        for p in geo.plan_around(self.fc.ne(), stand, self.nogo) or [stand]:   # keep clear of the red zone
            self._fly(p, self.m["search_alt"], timeout=60)
        off = self.align_banner(self.ret_entry, self.ret_exit, color="blue")
        self.corridor(self.ret_entry, self.ret_exit, off)
        self.go_home_and_land()

    # ---------------- test mode: start QR + destination QRs, no corridors ----------------
    def run_test(self, go_now=False):
        """Take off, read the start QR, search a box in front of the take-off point for the
        matching code, centre on it, descend to drop height, then fly back and land."""
        t = self.cfg["test"]
        self.landing = (0.0, 0.0)
        wps = self.fc.mission_points() if hasattr(self.fc, "mission_points") else None
        self.wait_start(go_now)
        self.takeoff()
        yaw0 = self.fc.yaw
        self.scan_start_qr()
        if t.get("use_waypoints") and wps and len(wps) >= 3:   # optional: search area drawn in Mission Planner
            self.zone = [geo.ne_from_latlon(self.fc.home[0], self.fc.home[1], *p) for p in wps]
            self.fc.say(f"TEST: search area from {len(wps)} waypoints")
        else:
            a, L, W = t["area_forward_m"], t["area_length_m"], t["area_width_m"] / 2
            pt = lambda f, r: geo.body_to_ne(f, r, yaw0)
            self.zone = [pt(a, -W), pt(a + L, -W), pt(a + L, W), pt(a, W)]
            self.fc.say(f"TEST: search box {t['area_length_m']:.0f}x{t['area_width_m']:.0f} m ahead")
        alt = t["search_alt"]
        self.per.set_mode("down")
        self._fly(self.fc.ne(), alt, timeout=20)
        hit = self.search(alt=alt)
        if hit:
            self.deliver(hit, alt=alt, release=t["deliver"])
        else:
            self.fc.say("TEST: target not found")
        self.go_home_and_land()

    # ---------------- whole mission ----------------
    def run(self, go_now=False, from_zone=False):
        self.load_geometry()
        if from_zone:                                      # restart from the delivery-zone start point
            self.load_target()
            axis = geo.bearing(self.ret_entry, self.ret_exit)
            self.landing = (self.ret_exit[0] + 3 * math.cos(axis), self.ret_exit[1] + 3 * math.sin(axis))
            self.wait_start(go_now)
            self.takeoff()
        else:
            self.wait_start(go_now)
            self.takeoff()
            self.scan_start_qr()
            off = self.align_banner(self.fwd_entry, self.fwd_exit)
            self.corridor(self.fwd_entry, self.fwd_exit, off)

        self.per.set_mode("down")
        self._fly(self.fc.ne(), self.m["search_alt"], timeout=20)
        hit = self.search()
        if hit:
            self.deliver(hit)
        else:
            self.fc.say("target not found - returning")
        self.return_lap()
