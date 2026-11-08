"""A tiny kinematic stand-in for the flight controller, so the whole mission logic can be run on
a laptop with no SITL: `python -m skyscan.main --kinematic --go`. Not a flight model."""
import logging
import math
import threading
import time

from . import geo

log = logging.getLogger("fakefc")


class FakeFC:
    def __init__(self, home=(12.9600000, 80.0600000), yaw_deg=90.0):
        self.home = None
        self._home = home
        self.n = self.e = 0.0
        self.z = 0.0                      # altitude up
        self._yaw = math.radians(yaw_deg)
        self.vn = self.ve = self.vz = 0.0
        self.mode, self.armed = "STABILIZE", False
        self._tgt = None                  # ("pos", n, e, alt, yaw) | ("vel", vn, ve, vd, yaw, t)
        self._lock = threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    # ---- interface used by the mission ----
    def start(self, timeout=0):
        pass

    @property
    def latlon(self):
        return geo.latlon_from_ne(self._home[0], self._home[1], self.n, self.e)

    @property
    def alt(self):
        return self.z

    @property
    def yaw(self):
        return self._yaw

    @property
    def vel_ne(self):
        return self.vn, self.ve

    def ne(self):
        if self.home is None:
            return 0.0, 0.0
        return geo.ne_from_latlon(self.home[0], self.home[1], *self.latlon)

    def rc(self, ch):
        return 1000

    def gps_ok(self):
        return True

    def battery_v(self):
        return 16.4

    def say(self, text, severity=6):
        log.info("SAY %s", text)

    def set_mode(self, name, timeout=5):
        self.mode = name
        if name in ("LAND", "RTL"):
            self._tgt = None
        return True

    def arm(self, timeout=10):
        self.armed = True
        return True

    def takeoff(self, alt):
        with self._lock:
            self._tgt = ("pos", self.n, self.e, alt, None)

    def goto_ne(self, n, e, alt, yaw=None):
        with self._lock:
            self._tgt = ("pos", n, e, alt, yaw)

    def vel_ne_cmd(self, vn, ve, vd, yaw=None):
        with self._lock:
            self._tgt = ("vel", vn, ve, vd, yaw, time.time())

    def vel_body_cmd(self, fwd, left, alt_target, yaw, kp_alt=0.8, max_vz=0.8):
        vn, ve = geo.body_to_ne(fwd, -left, self._yaw)
        vd = max(-max_vz, min(max_vz, kp_alt * (self.z - alt_target)))
        self.vel_ne_cmd(vn, ve, vd, yaw)

    def hold(self, yaw=None):
        self.vel_ne_cmd(0, 0, 0, yaw)

    def set_servo(self, ch, pwm):
        log.info("servo %d -> %d", ch, pwm)

    def wait_alt(self, alt, tol=0.3, timeout=30, check=None):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if check:
                check()
            if abs(self.z - alt) < tol:
                return True
            time.sleep(0.1)
        return False

    def fly_to(self, n, e, alt, yaw=None, tol=0.6, alt_tol=0.4, timeout=60, check=None, on_tick=None):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if check:
                check()
            self.goto_ne(n, e, alt, yaw)
            for _ in range(5):
                if on_tick and on_tick():
                    return "interrupted"
                time.sleep(0.05)
            pn, pe = self.ne()
            if math.hypot(pn - n, pe - e) < tol and abs(self.z - alt) < alt_tol:
                return "arrived"
        return "timeout"

    # ---- motion ----
    def _loop(self):
        dt = 0.05
        while True:
            time.sleep(dt)
            with self._lock:
                tgt = self._tgt
            vn = ve = vz = 0.0
            yaw_t = None
            if self.armed and self.mode == "GUIDED" and tgt:
                if tgt[0] == "pos":
                    _, n, e, alt, yaw_t = tgt
                    dn, de = n - self.n, e - self.e
                    d = math.hypot(dn, de)
                    v = min(2.5, d * 1.2)
                    if d > 1e-3:
                        vn, ve = dn / d * v, de / d * v
                    vz = max(-1.5, min(1.5, (alt - self.z) * 1.2))
                elif time.time() - tgt[5] < 3.0:
                    _, vn, ve, vd, yaw_t, _ = tgt
                    vz = -vd
            elif self.armed and self.mode == "LAND":
                vz = -0.7
            elif self.armed and self.mode == "RTL":
                if self.z < 11.9 and math.hypot(self.n, self.e) > 1:
                    vz = 1.5
                else:
                    d = math.hypot(self.n, self.e)
                    if d > 0.3:
                        vn, ve = -self.n / d * 2.5, -self.e / d * 2.5
                    else:
                        vz = -0.7
            # smooth like a real copter
            k = 0.25
            self.vn += (vn - self.vn) * k
            self.ve += (ve - self.ve) * k
            self.vz += (vz - self.vz) * k
            self.n += self.vn * dt
            self.e += self.ve * dt
            self.z = max(0.0, self.z + self.vz * dt)
            if yaw_t is not None:
                err = geo.wrap_pi(yaw_t - self._yaw)
                self._yaw = geo.wrap_pi(self._yaw + max(-1.5 * dt, min(1.5 * dt, err)))
            if self.armed and self.mode in ("LAND", "RTL") and self.z <= 0.01 and self.vz <= 0:
                self.armed = False
