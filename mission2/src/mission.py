#!/usr/bin/env python3
"""AeroTHON 2026 Mission 2 (SkyScan) - autonomous mission for Pi 5 + CUAV X7+ + SIYI A8 mini.

Sequence: preflight -> takeoff -> capture + STORE the team QR pattern -> forward corridor ->
lane search at 10 m: YOLO finds every QR -> fly over each new one, verify at 5 m against the stored
pattern (all codes and scores saved under data/qr/) -> on a MATCH centre on it, lower the payload with
the N20 winch, line slack releases the hook, reel in -> return corridor (TFmini-S sweep + camera
obstacle avoidance) -> land on pad.

SAFETY: the pilot can take over at ANY time by switching mode on the T12
(e.g. LOITER/ALT_HOLD). The script detects the mode change and stops commanding.
On any fault the script commands BRAKE then LOITER - it never "pushes on".

Usage:
  python src/mission.py --print-position          # walk the field, read N/E coordinates
  python src/mission.py --check                   # all preflight checks, no arming
  python src/mission.py --fly                     # real mission: type START, then arm + take off in the GCS
  python src/mission.py --fly --sitl --no-camera  # ArduPilot SITL test of navigation/safety
"""
import argparse
import logging
import math
import os
import sys
import time
from collections import Counter

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geo  # noqa: E402
import qr_match  # noqa: E402
from corridor import CorridorPilot  # noqa: E402
from vehicle import DOWN, FWD, LEFT, RIGHT, PilotTakeover, Vehicle, wrap_pi  # noqa: E402

log = logging.getLogger("mission")
HZ = 15


class Abort(Exception):
    pass


class Mission:
    def __init__(self, cfg, veh, cam=None, gimbal=None, obstacle_det=None, sitl=False, gcs=None,
                 scanner=None, winch=None):
        self.c, self.v, self.cam, self.gimbal, self.det = cfg, veh, cam, gimbal, obstacle_det
        self.sitl, self.gcs = sitl, gcs
        self.scan, self.winch = scanner, winch
        self.store = qr_match.QRStore(cfg["qr"].get("store_dir", "data/qr"))
        self.team_sig = None
        self.checked = []                       # ground positions of QR codes already verified
        from vision import BLUE_EXIT, GREEN_ENTRY, RED_ZONE, ColorBlob, QRReader
        self.qr = QRReader()
        self.green, self.blue, self.red = ColorBlob(GREEN_ENTRY), ColorBlob(BLUE_EXIT), ColorBlob(RED_ZONE)
        self.team_code = None
        self.t_start = None
        sf = cfg["safety"]
        self.area, self.nofly, self.nofly_margin = sf["flight_area"], sf["red_zone"], sf["red_zone_margin"]

    def note(self, msg, severity="info"):
        """Log locally AND show in the GCS timeline."""
        (log.error if severity == "error" else log.warning if severity == "warning" else log.info)(msg)
        if self.gcs:
            self.gcs.event(msg, severity)

    # ------------------------------------------------------------------ safety
    def guard(self):
        v, sf = self.v, self.c["safety"]
        if not v.heartbeat_ok():
            raise Abort("lost heartbeat from flight controller")
        mode = v.get("mode")
        if mode != "GUIDED":
            raise PilotTakeover(f"mode is {mode}")
        if not v.get("armed"):
            raise Abort("vehicle disarmed")
        volt = v.get("volt")
        if volt and volt < sf["min_batt_volt"] and not self.sitl:
            raise Abort(f"battery low {volt:.1f} V")
        if self.t_start and time.time() - self.t_start > sf["max_mission_s"]:
            raise Abort("mission time limit")
        ne = v.ne()
        if ne is None:
            raise Abort("position estimate lost")
        if not geo.inside(ne, self.area):
            raise Abort(f"outside flight area at {ne[0]:.1f},{ne[1]:.1f}")
        if geo.inside(ne, self.nofly):
            raise Abort("inside RED ZONE")
        return ne

    def frame(self, max_age=0.4):
        if self.cam is None:
            return None
        return self.cam.latest(max_age)

    @staticmethod
    def img(frame):
        return getattr(frame, "img", frame)

    # forward / side distances: TFmini-S sweep (Pi) if fitted, else FC rangefinders
    def r_fwd(self):
        return self.scan.forward() if self.scan else self.v.range(FWD)

    def r_left(self):
        return self.scan.left() if self.scan else self.v.range(LEFT)

    def r_right(self):
        return self.scan.right() if self.scan else self.v.range(RIGHT)

    def sleep_tick(self, t0):
        dt = 1.0 / HZ - (time.time() - t0)
        if dt > 0:
            time.sleep(dt)

    # ------------------------------------------------------------------ preflight
    def preflight(self, need_camera=True):
        v, c = self.v, self.c
        problems = []
        end = time.time() + 10
        while time.time() < end and (v.get("pos") is None or v.get("fix") is None):
            time.sleep(0.2)
        if (v.get("fix") or 0) < 3:
            problems.append(f"GPS fix {v.get('fix')} (need 3D)")
        if (v.get("sats") or 0) < c["safety"]["min_sats"] and not self.sitl:
            problems.append(f"only {v.get('sats')} satellites")
        if v.get("pos") is None:
            problems.append("no local position (EKF not ready)")
        if self.scan is not None:
            t_end = time.time() + 4                       # one full sweep both ways
            while time.time() < t_end and not (self.scan.healthy() and self.r_left() is not None
                                               and self.r_right() is not None):
                time.sleep(0.2)
            if not self.scan.healthy():
                problems.append("TFmini-S: no readings (UART2 / power / dtoverlay=uart2-pi5?)")
            elif self.r_left() is None or self.r_right() is None or self.r_fwd() is None:
                problems.append("TFmini-S sweep incomplete - servo not reaching +-90 deg?")
        else:
            if v.range(FWD, 1.0) is None:
                problems.append("forward rangefinder: no data (RNGFND1_ORIENT=0?)")
            side_ok = v.range(LEFT, 1.0) is not None and v.range(RIGHT, 1.0) is not None
            if not side_ok and c["corridor"]["require_side_rangefinders"]:
                problems.append("no side distance sensing - fit the TFmini-S sweep (scanner:) or side rangefinders")
        if self.winch is None:
            problems.append("winch not configured")
        if need_camera:
            if self.frame(1.5) is None:
                problems.append("no camera frames from SIYI RTSP")
            if self.det is None:
                problems.append("YOLO model not loaded (models/best_ncnn_model)")
            elif not self.det.has("obstacle") or not self.det.has("qr"):
                problems.append(f"model is missing classes: has {sorted(self.det.names or [])}, needs obstacle + qr")
        volt = v.get("volt")
        if volt and volt < c["safety"]["min_batt_volt"] + 1.0 and not self.sitl:
            problems.append(f"battery {volt:.1f} V too low to start")
        # geometry sanity
        for name, cor in c["corridors"].items():
            for p in (cor["entry"], cor["exit"]):
                if not geo.inside(p, self.area):
                    problems.append(f"corridor {name} point {p} outside flight area")
        if self.nofly and geo.seg_hits_rect(c["corridors"]["return"]["exit"], (0, 0),
                                            geo.inflate(self.nofly, self.nofly_margin)):
            log.info("note: return path will route around red zone")
        cc = c["corridor"]
        limit = cc["width"] / 2 - cc["drone_radius"] - cc["wall_margin"]
        if limit < 0.3:
            problems.append(f"corridor too narrow for drone: lateral freedom only {limit:.2f} m")
        for p in problems:
            log.error("PREFLIGHT: %s", p)
        if not problems:
            log.info("PREFLIGHT: all checks passed")
        return problems

    # ------------------------------------------------------------------ primitives
    def goto(self, target, alt, yaw=None, tol=None, timeout=60, check_forward=True):
        """Fly to (n, e) at alt, routing around the red zone. Hovers if anything appears ahead."""
        tol = tol or self.c["flight"]["wp_tol"]
        ne = self.guard()
        legs = geo.route(ne, tuple(target), self.nofly, self.nofly_margin)
        for wp in legs:
            if not geo.inside(wp, self.area):
                raise Abort(f"waypoint {wp} outside flight area")
            hdg = yaw if yaw is not None else math.atan2(wp[1] - ne[1], wp[0] - ne[0])
            t_end = time.time() + timeout
            while True:
                t0 = time.time()
                ne = self.guard()
                dist = math.dist(ne, wp)
                alt_err = abs((self.v.alt() or 0) - alt)
                if dist < tol and alt_err < 0.4:
                    break
                if time.time() > t_end:
                    raise Abort(f"timeout reaching {wp}")
                r = self.r_fwd()
                if check_forward and r is not None and r < self.c["safety"]["fwd_stop_dist"] \
                        and dist > r and abs(wrap_pi(hdg - (self.v.yaw() or 0))) < 0.5:
                    raise Abort(f"unexpected object {r:.1f} m ahead during transit")
                if dist > 1.5 and yaw is None:   # face direction of travel so the rangefinder looks ahead
                    hdg = math.atan2(wp[1] - ne[1], wp[0] - ne[0])
                self.v.goto_ne(wp[0], wp[1], alt, hdg)
                self.sleep_tick(t0)
            ne = wp

    def hold(self, target, alt, seconds, yaw=None):
        end = time.time() + seconds
        while time.time() < end:
            t0 = time.time()
            self.guard()
            self.v.goto_ne(target[0], target[1], alt, yaw if yaw is not None else (self.v.yaw() or 0))
            self.sleep_tick(t0)

    # ------------------------------------------------------------------ QR primitives
    def qr_boxes(self, frame):
        """All QR codes in the frame: YOLO 'qr' class (finds small codes at 10 m), pyzbar fallback."""
        im = self.img(frame)
        if self.det is not None and self.det.has("qr"):
            return self.det.detect(im, want=["qr"], conf=self.c["qr"]["det_conf"])
        return [{"cls": "qr", "cx": q["cx"], "cy": q["cy"], "w": q["size"], "h": q["size"] * 16 / 9, "conf": 1.0}
                for q in self.qr.read(im)]

    def box_ground(self, box, ne, alt, yaw):
        from vision import body_to_ne, ground_offset
        fw, rt = ground_offset(box["cx"], box["cy"], alt, self.c["camera"]["hfov_deg"], self.c["camera"]["vfov_deg"])
        dn, de = body_to_ne(fw, rt, yaw)
        return (ne[0] + dn, ne[1] + de)

    def collect_signature(self, target=None, seconds=5.0, need=4, hold_at=None, alt=None):
        """Hover and build a pattern signature of the code nearest `target` (or the image centre)."""
        sig = qr_match.Signature()
        poss = []
        end = time.time() + seconds
        while time.time() < end and not sig.ready(need):
            t0 = time.time()
            ne = self.guard()
            if hold_at is not None:
                self.v.goto_ne(hold_at[0], hold_at[1], alt, self.v.yaw() or 0.0)
            f = self.frame()
            if f is not None:
                h, yaw = self.v.alt() or alt, self.v.yaw() or 0.0
                boxes = self.qr_boxes(f)
                if boxes:
                    if target is not None:
                        b = min(boxes, key=lambda bx: math.dist(self.box_ground(bx, ne, h, yaw), target))
                        if math.dist(self.box_ground(b, ne, h, yaw), target) > 2.0:
                            b = None
                    else:
                        b = min(boxes, key=lambda bx: (bx["cx"] - .5) ** 2 + (bx["cy"] - .5) ** 2)
                    if b is not None and sig.add(qr_match.crop_box(self.img(f), b)):
                        poss.append(self.box_ground(b, ne, h, yaw))
            self.sleep_tick(t0)
        pos = (sum(p[0] for p in poss) / len(poss), sum(p[1] for p in poss) / len(poss)) if poss else None
        return sig, pos

    def centre_on_qr(self, target, alt, timeout=10.0):
        """Visual servo: move until the code is under the drone (< tol m) for 1 s. Returns refined position."""
        tol = self.c["qr"]["centre_tol_m"]
        good_since, pos = None, target
        end = time.time() + timeout
        while time.time() < end:
            t0 = time.time()
            ne = self.guard()
            f = self.frame()
            h, yaw = self.v.alt() or alt, self.v.yaw() or 0.0
            if f is not None:
                boxes = self.qr_boxes(f)
                if boxes:
                    b = min(boxes, key=lambda bx: math.dist(self.box_ground(bx, ne, h, yaw), pos))
                    g = self.box_ground(b, ne, h, yaw)
                    if math.dist(g, pos) < 2.0:
                        pos = (0.7 * pos[0] + 0.3 * g[0], 0.7 * pos[1] + 0.3 * g[1])
                        if math.dist(ne, g) < tol:
                            good_since = good_since or time.time()
                            if time.time() - good_since > 1.0:
                                return pos
                        else:
                            good_since = None
            self.v.goto_ne(pos[0], pos[1], alt, 0.0)
            self.sleep_tick(t0)
        if self.cam is None:
            return pos
        raise Abort("could not centre over the QR code")

    # ------------------------------------------------------------------ phases
    def takeoff(self):
        """Competition: a PERSON arms and takes off from the GCS (GUIDED, takeoff ~3-4 m).
        The script only starts once it sees GUIDED + armed + airborne. SITL/tests arm themselves."""
        alt = self.c["flight"]["cruise_alt"]
        if self.sitl:
            self.v.set_mode("GUIDED")
            self.v.arm()
            self.v.takeoff(alt)
        else:
            self.note("Waiting for operator: GCS -> GUIDED, Arm, Takeoff 4 m")
            end = time.time() + 600
            while not (self.v.get("mode") == "GUIDED" and self.v.get("armed") and (self.v.alt() or 0) > 2.5):
                if time.time() > end:
                    raise SystemExit("operator did not take off within 10 min - mission not started")
                time.sleep(0.2)
            self.note("Airborne in GUIDED - Mission 2 taking control")
        self.t_start = time.time()
        end = time.time() + 30
        while (self.v.alt() or 0) < alt * 0.92:
            ne = self.guard()
            if not self.sitl:
                self.v.goto_ne(ne[0], ne[1], alt, self.v.yaw() or 0)
            if time.time() > end:
                raise Abort("climb timeout")
            time.sleep(0.1)

    def scan_team_qr(self):
        """Capture the team QR at the take-off point and STORE its pattern (+ text if it decodes)."""
        tq = self.c["team_qr"]
        if self.gimbal and not self.gimbal.down():
            self.note("gimbal did not confirm straight-down", "warning")
        self.goto(tq["pos"], tq["scan_alt"], yaw=0.0)
        if self.cam is None:
            self.note("no camera (SITL): team QR capture skipped", "warning")
            return
        sig, pos = self.collect_signature(target=tuple(tq["pos"]), seconds=tq["timeout_s"],
                                          need=tq["frames"], hold_at=tuple(tq["pos"]), alt=tq["scan_alt"])
        if not sig.ready(tq["frames"]):
            sig, pos = self.collect_signature(seconds=tq["timeout_s"], need=tq["frames"],
                                              hold_at=tuple(tq["pos"]), alt=tq["scan_alt"])
        if not sig.ready(tq["frames"]) or sig.consistency() < 0.9:
            raise Abort(f"could not capture team QR ({len(sig.grids)} good frames, "
                        f"consistency {sig.consistency():.2f})")
        self.team_sig = sig
        rec = self.store.save_team(sig, pos)
        self.note(f"Team QR stored: {sig.grid().shape[0]}x{sig.grid().shape[0]} modules, "
                  f"text={rec['text']!r}, {len(sig.grids)} frames -> {self.store.dir}")
        self.v.statustext("Team QR stored")

    def align_banner(self, blob, seconds=6.0):
        """Use the coloured entry/exit banner to remove GPS lateral error before entering."""
        if self.cam is None:
            return
        end = time.time() + seconds
        good = 0
        while time.time() < end:
            t0 = time.time()
            self.guard()
            f = self.frame()
            b = blob.detect(f) if f is not None else None
            if b is None:
                self.v.hover()
            else:
                err = b["cx"] - 0.5
                if abs(err) < 0.04:
                    good += 1
                    if good > 8:
                        break
                self.v.vel_body(0, max(-0.25, min(0.25, 1.2 * err)), 0, 0)
            self.sleep_tick(t0)
        self.v.hover()

    def fly_corridor(self, name):
        cor = self.c["corridors"][name]
        cc = dict(self.c["corridor"])
        cc["expect_obstacles"] = cor["expect_obstacles"]
        alt = self.c["flight"]["corridor_alt"]
        if self.gimbal and not self.gimbal.forward():
            raise Abort("gimbal did not point forward - obstacle camera unusable")
        entry, exit_ = tuple(cor["entry"]), tuple(cor["exit"])
        yaw = math.atan2(exit_[1] - entry[1], exit_[0] - entry[0])
        approach = (entry[0] - 2.5 * math.cos(yaw), entry[1] - 2.5 * math.sin(yaw))
        self.goto(approach, alt, yaw=yaw, tol=0.4)
        self.hold(approach, alt, 1.5, yaw)
        self.align_banner(self.green if name == "forward" else self.blue)
        if cor["expect_obstacles"] and self.det is None:
            raise Abort("obstacle corridor needs the obstacle model")
        pilot = CorridorPilot(entry, exit_, cc)
        self.note(f"Corridor {name}: {pilot.L:.1f} m, obstacles={cor['expect_obstacles']}")
        last = ""
        scan_t = time.time() - 1.5                       # include the sweep taken while aligning
        if self.scan:
            self.scan.mode = "full"
        while True:
            t0 = time.time()
            ne = self.guard()
            f, f_t = (self.cam.latest_with_time(0.6) if (cor["expect_obstacles"] and self.cam) else (None, 0.0))
            if cor["expect_obstacles"] and f is None:
                self.v.hover()
                last = "stop:camera stale"
                self.sleep_tick(t0)
                continue
            obstacles = self.det.detect(self.img(f), want=["obstacle"]) if f is not None else []
            # frame age = relay delay (measured on bench) + time since received (incl. YOLO)
            age = (time.time() - f_t + self.c["camera"].get("relay_latency_s", 0.25)) if f is not None else 0.0
            scan = None
            if self.scan:
                scan = self.scan.points(scan_t)
                if scan:
                    scan_t = max(p[0] for p in scan)
            vx, vy, yr, status = pilot.step(self.guard(), self.v.yaw(), self.r_fwd(),
                                            self.r_left(), self.r_right(), obstacles, obs_age=age, scan=scan)
            if status != last:
                log.info("corridor[%s] %s", name, status)
                last = status
            if status == "done":
                self.v.hover()
                return
            if status.startswith("abort"):
                raise Abort(f"corridor {name}: {status}")
            self.v.vel_body(vx, vy, 0, yr)
            self.sleep_tick(t0)

    def search(self):
        """Lane search at search_alt. Every new QR seen is verified at verify_alt; returns the match position."""
        f, s = self.c["flight"], self.c["search"]
        if self.gimbal and not self.gimbal.down():
            self.note("gimbal did not confirm straight-down", "warning")
        path = geo.lawnmower(s["area"], s["lane_spacing"], self.nofly, self.nofly_margin)
        cands = []
        i = 0
        while i < len(path):
            cand = self.goto_scanning(path[i], f["search_alt"], cands)
            if cand is None:
                i += 1                                       # lane point reached
                continue
            hit = self.verify(cand)
            if hit is not None:
                return hit
            # not ours: carry on with the same lane point (climbs back while moving)
        if self.cam is None and self.sitl:
            return ((s["area"][0] + s["area"][2]) / 2, (s["area"][1] + s["area"][3]) / 2 - 6)
        raise Abort(f"matching QR not found ({len(self.checked)} codes checked)")

    def goto_scanning(self, wp, alt, cands):
        """Fly towards wp; return a new (unchecked) QR position as soon as one is confirmed in 2+ frames."""
        q = self.c["qr"]
        ne = self.guard()
        for leg in geo.route(ne, tuple(wp), self.nofly, self.nofly_margin):
            t_end = time.time() + 90
            while True:
                t0 = time.time()
                ne = self.guard()
                if math.dist(ne, leg) < self.c["flight"]["wp_tol"]:
                    break
                if time.time() > t_end:
                    raise Abort("search leg timeout")
                fr = self.frame()
                if fr is not None:
                    h, yaw = self.v.alt() or alt, self.v.yaw() or 0.0
                    if abs(h - alt) < 1.5:                       # only map codes from the search height
                        for b in self.qr_boxes(fr):
                            g = self.box_ground(b, ne, h, yaw)
                            if not geo.inside(g, geo.inflate(self.c["search"]["area"], 1.0)):
                                continue
                            if any(math.dist(g, c) < q["same_code_m"] for c in self.checked):
                                continue
                            c = next((c for c in cands if math.dist(c["pos"], g) < q["same_code_m"]), None)
                            if c is None:
                                cands.append({"pos": g, "n": 1})
                            else:
                                c["n"] += 1
                                c["pos"] = ((c["pos"][0] * (c["n"] - 1) + g[0]) / c["n"],
                                            (c["pos"][1] * (c["n"] - 1) + g[1]) / c["n"])
                                if c["n"] >= q["sightings"]:
                                    cands.remove(c)
                                    self.v.hover()
                                    return c["pos"]
                d = math.dist(ne, leg)
                step = min(d, self.c["search"]["lookahead_m"])   # slow enough that codes are sharp
                tgt = (ne[0] + (leg[0] - ne[0]) / d * step, ne[1] + (leg[1] - ne[1]) / d * step)
                self.v.goto_ne(tgt[0], tgt[1], alt, 0.0)
                self.sleep_tick(t0)
        return None

    def verify(self, pos):
        """Fly over the candidate, descend to verify_alt, compare with the stored team pattern."""
        q, f = self.c["qr"], self.c["flight"]
        if geo.inside(pos, geo.inflate(self.nofly, self.nofly_margin)):
            self.note("QR candidate inside red-zone keep-out: skipped", "warning")
            self.checked.append(pos)
            return None
        self.note(f"QR seen at N{pos[0]:.1f} E{pos[1]:.1f} - verifying")
        self.goto(pos, f["verify_alt"], yaw=0.0, check_forward=False)
        if self.cam is None:                                 # SITL navigation test
            self.checked.append(pos)
            return pos
        try:
            pos = self.centre_on_qr(pos, f["verify_alt"])
        except Abort as e:                                   # not a reason to end the mission
            self.note(f"QR at N{pos[0]:.1f} E{pos[1]:.1f}: {e} - skipped", "warning")
            self.checked.append(pos)
            return None
        sig, gpos = self.collect_signature(target=pos, seconds=q["verify_s"], need=q["verify_frames"],
                                           hold_at=pos, alt=f["verify_alt"])
        self.checked.append(gpos or pos)
        if not sig.ready(2):
            self.note(f"QR at N{pos[0]:.1f} E{pos[1]:.1f} unreadable - skipped", "warning")
            return None
        match, score, how = qr_match.compare(self.team_sig, sig, q["match_threshold"], q["match_threshold_std"])
        thr = q["match_threshold"] if how == "pattern" else q["match_threshold_std"]
        if not match and how != "text" and score > thr - q["recheck_band"]:
            self.note(f"QR at N{pos[0]:.1f} E{pos[1]:.1f}: score {score:.2f} close to {thr} - second, longer look")
            sig2, gpos2 = self.collect_signature(target=pos, seconds=q["verify_s"] * 2, need=q["verify_frames"] * 2,
                                                 hold_at=pos, alt=f["verify_alt"])
            if sig2.ready(2):
                sig, gpos = sig2, (gpos2 or gpos)
                match, score, how = qr_match.compare(self.team_sig, sig, q["match_threshold"], q["match_threshold_std"])
        rec = self.store.save_candidate(sig, gpos or pos, score, match, how)
        self.note(f"QR {rec['name']} at N{pos[0]:.1f} E{pos[1]:.1f}: score {score:.2f} ({how}) -> "
                  f"{'MATCH' if match else 'no match'}", "info" if match else "warning")
        if self.gcs:
            self.gcs.detection("qr_match" if match else "qr_checked", f"score {score:.2f} {how}",
                               rec["name"], snapshot=True)
        return (gpos or pos) if match else None

    def deliver(self, target):
        f, w = self.c["flight"], self.c["winch"]
        if geo.inside(target, geo.inflate(self.nofly, self.nofly_margin)):
            raise Abort("target inside red zone keep-out")
        self.goto(target, f["drop_alt"], yaw=0.0, tol=self.c["qr"]["centre_tol_m"], check_forward=False)
        if self.cam is not None:
            target = self.centre_on_qr(target, f["drop_alt"])
        self.hold(target, f["drop_alt"], 1.0, 0.0)
        alt = self.v.alt() or f["drop_alt"]

        def keep():                                          # called by the winch ~20 Hz
            self.guard()
            self.v.goto_ne(target[0], target[1], f["drop_alt"], 0.0)

        length = alt - w["hook_below_drone_m"] + w["extra_line_m"]
        self.note(f"Lowering payload {length:.1f} m at N{target[0]:.1f} E{target[1]:.1f}")
        try:
            self.winch.lower(length, guard=keep)
            self.hold(target, f["drop_alt"], w["slack_wait_s"], 0.0)    # line slack -> hook releases
            self.note("Payload on ground - reeling in")
            self.winch.reel_in(guard=keep)
        finally:
            self.winch.stop()
        self.v.statustext("Payload delivered")
        self.note("Payload delivered")

    def land_home(self):
        self.goto((0.0, 0.0), self.c["flight"]["cruise_alt"])
        self.hold((0.0, 0.0), self.c["flight"]["cruise_alt"], 2.0)
        self.v.set_mode("LAND")
        self.note("Landing on pad")

    def run(self):
        try:
            self.takeoff()
            self.scan_team_qr()
            self.goto(self.c["corridors"]["forward"]["entry"], self.c["flight"]["corridor_alt"])
            self.fly_corridor("forward")
            target = self.search()
            self.deliver(target)
            if self.gimbal and not self.gimbal.forward():
                raise Abort("gimbal did not point forward")
            self.goto(self.c["corridors"]["return"]["entry"], self.c["flight"]["cruise_alt"])
            self.fly_corridor("return")
            self.land_home()
            self.note("MISSION COMPLETE")
        except PilotTakeover as e:
            self.note(f"PILOT TOOK OVER ({e}) - Mission 2 stopped commanding", "warning")
        except Abort as e:
            self.note(f"ABORT: {e}", "error")
            self.safe_stop(str(e))
        except Exception as e:  # any bug -> stop safely, never keep flying blind
            log.exception("UNEXPECTED ERROR")
            self.note(f"ABORT: software error {e}", "error")
            self.safe_stop(f"error {e}")

    def safe_stop(self, why):
        sf = self.c["safety"]
        try:
            self.v.statustext(f"ABORT {why}")
            self.v.hover()
            self.v.set_mode(sf["abort_mode"])
            time.sleep(1.5)
            self.v.set_mode(sf["then_mode"])
            log.error("Vehicle in %s - PILOT TAKE CONTROL", sf["then_mode"])
        except Exception:
            log.exception("could not change mode - PILOT TAKE CONTROL NOW")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(os.path.dirname(__file__), "..", "config.yaml"))
    ap.add_argument("--fly", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--print-position", action="store_true")
    ap.add_argument("--sitl", action="store_true", help="connect to udp:127.0.0.1:14551")
    ap.add_argument("--no-camera", action="store_true")
    args = ap.parse_args()

    os.makedirs("logs", exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.FileHandler(time.strftime("logs/mission_%Y%m%d_%H%M%S.log"))])
    cfg = yaml.safe_load(open(args.config))
    url = "udp:127.0.0.1:14551" if args.sitl else cfg["mavlink"]["url"]
    veh = Vehicle(url, cfg["mavlink"]["baud"])
    time.sleep(2)
    veh.set_origin_here()

    if args.print_position:
        while True:
            ne = veh.ne()
            print(f"N {ne[0]:7.2f}  E {ne[1]:7.2f}  sats {veh.get('sats')}" if ne else "no position", flush=True)
            time.sleep(0.5)

    cam = gimbal = det = gcs = None
    g = cfg["gcs"]
    try:
        from gcs_client import GcsApi, GcsCamera, GcsGimbal, load_token
        gcs = GcsApi(g["url"], load_token(g["token_file"]))
        log.info("GCS: %s", gcs.health())
    except Exception as e:
        if not args.sitl:
            sys.exit(f"Cannot reach the Ignite Knights GCS at {g['url']}: {e} - start the GCS first")
        log.warning("GCS not reachable (%s) - SITL run without GCS", e)
        gcs = None
    if not args.no_camera:
        from vision import Detector
        if gcs is None:
            sys.exit("camera needs the GCS (frames come from /api/camera/stream)")
        cam = GcsCamera(gcs)
        gimbal = GcsGimbal(gcs, g.get("gimbal_speed", 20))
        m = cfg["model"]
        if os.path.exists(m["path"]):
            det = Detector(m["path"], m["conf"], m["imgsz"], m["classes"])
        time.sleep(3)
    if args.no_camera:
        if not args.sitl:
            sys.exit("--no-camera is only allowed with --sitl")
        log.warning("NAVIGATION TEST ONLY: no camera, obstacle avoidance and side checks disabled")
        cfg["corridor"]["require_side_rangefinders"] = False
        for cor in cfg["corridors"].values():
            cor["expect_obstacles"] = False
    scanner = None
    sc = cfg["scanner"]
    if sc.get("enabled") and not args.sitl:
        from scanner import Scanner, SweepServo, TFminiS
        scanner = Scanner(TFminiS(sc["port"], sc["baud"]),
                          SweepServo(sc["servo_gpio"], sc["servo_min_us"], sc["servo_max_us"], sc["servo_trim_deg"],
                                     sc["servo_invert"]),
                          sc["angles_deg"], sc["settle_s"], sc["mount_fwd_m"])
    from winch import Winch
    winch = Winch(cfg["winch"], dry_run=args.sitl)
    mission = Mission(cfg, veh, cam, gimbal, det, sitl=args.sitl, gcs=gcs, scanner=scanner, winch=winch)
    problems = mission.preflight(need_camera=not args.no_camera)
    if args.check or not args.fly:
        sys.exit(1 if problems else 0)
    if problems:
        log.error("Refusing to fly: fix preflight problems first")
        sys.exit(1)
    if not args.sitl:
        ok = input("Props on, area clear, pilot ready on T12 with LOITER switch? Type START: ")
        if ok.strip() != "START":
            sys.exit("cancelled")
        print("Now arm and take off from the GCS (GUIDED, takeoff 4 m). Mission 2 starts when airborne.")
    mission.run()


if __name__ == "__main__":
    main()
