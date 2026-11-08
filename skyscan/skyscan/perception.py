"""Turns camera frames into mission facts in world (north, east) coordinates.

Both RealPerception (SIYI camera) and sim.SimPerception publish the same snapshot dict:
  qrs        [{"text": str|None, "sig": array|None, "n", "e"}]   codes seen on the ground
  red        [[(n, e), ...]]                                   red areas seen on the ground
  red_centre float                                             share of red under the drone (0..1)
  banner     float | None                                      green banner bearing error, rad (+ = right)
"""
import logging
import math
import os
import threading
import time

from . import geo

log = logging.getLogger("vision")


def empty_snapshot():
    return {"t": 0.0, "qrs": [], "red": [], "red_centre": 0.0, "banner": None}


class RealPerception:
    def __init__(self, cam, gimbal, fc, cfg, frame_dir=None):
        from . import vision
        self.v = vision
        self.cam, self.gimbal, self.fc, self.cfg = cam, gimbal, fc, cfg
        self.mode = "off"
        self.thorough = False
        self.intr = None
        self.snap = empty_snapshot()
        self._lock = threading.Lock()
        self.frame_dir = frame_dir
        self._last_save = 0.0
        threading.Thread(target=self._loop, daemon=True).start()

    banner_color = "green"                              # "green" = entry corridor, "blue" = exit corridor

    def set_mode(self, mode, pitch=None):
        """mode: off | down | forward. pitch overrides the gimbal angle (deg, 0 = level)."""
        if pitch is None:
            pitch = -90.0 if mode == "down" else 0.0
        if mode != "off":
            for _ in range(3):
                self.gimbal.set_attitude(0, pitch)
                time.sleep(0.1)
            time.sleep(0.8)
        self.mode = mode
        with self._lock:
            self.snap = empty_snapshot()

    def snapshot(self):
        with self._lock:
            return dict(self.snap)

    def save_frame(self, tag, frame=None):
        if not self.frame_dir:
            return
        if frame is None:
            frame, _ = self.cam.latest(max_age=1.0)
        if frame is not None:
            import cv2
            cv2.imwrite(os.path.join(self.frame_dir, f"{time.strftime('%H%M%S')}_{tag}.jpg"), frame)

    def _loop(self):
        last_stamp = 0.0
        while True:
            if self.mode == "off":
                time.sleep(0.05)
                continue
            frame, stamp = self.cam.latest()
            if frame is None or stamp == last_stamp:
                time.sleep(0.01)
                continue
            last_stamp = stamp
            if self.intr is None or self.intr.w != frame.shape[1]:
                self.intr = self.v.Intrinsics(frame.shape[1], frame.shape[0], self.cfg["camera"]["hfov_deg"])
            n0, e0 = self.fc.ne()
            alt, yaw = max(self.fc.alt, 0.5), self.fc.yaw
            snap = empty_snapshot()
            snap["t"] = stamp
            if self.mode == "down":
                top = self.cfg["camera"]["image_top_is_forward"]

                def to_ne(u, v):
                    f, r = self.v.pixel_to_ground(u, v, alt, self.intr, top)
                    dn, de = geo.body_to_ne(f, r, yaw)
                    return n0 + dn, e0 + de

                for q in self.v.find_qrs(frame, self.thorough, px_per_m=self.intr.fx / alt):
                    n, e = to_ne(*q["uv"])
                    snap["qrs"].append({"text": q["text"], "sig": q["sig"], "n": n, "e": e})
                polys, centre = self.v.detect_red(frame, self.cfg["search"])
                snap["red"] = [[to_ne(u, v) for u, v in p] for p in polys]
                snap["red_centre"] = centre
                if (snap["qrs"] or polys) and time.time() - self._last_save > 2.0:
                    self._last_save = time.time()
                    self.save_frame("qr" if snap["qrs"] else "red", frame)
            else:
                bc = dict(self.cfg["banner"])
                if self.banner_color == "blue":            # exit/return corridor banner
                    bc["hsv_low"], bc["hsv_high"] = bc["blue_hsv_low"], bc["blue_hsv_high"]
                b = self.v.detect_banner(frame, bc)
                if b is not None:
                    snap["banner"] = math.atan((b[0] - self.intr.cx) / self.intr.fx)
            with self._lock:
                self.snap = snap
