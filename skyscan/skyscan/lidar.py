"""Benewake TFmini-S on an MG90S servo = a home-made 180° scanning rangefinder.

Every reading is stored in world (north, east) coordinates using the drone pose at the moment
it was taken, so the scan stays correct while the drone moves.
"""
import collections
import logging
import math
import threading
import time

log = logging.getLogger("lidar")


class TFminiS:
    """Reads 9-byte frames: 59 59 DistL DistH StrL StrH TempL TempH Sum."""

    def __init__(self, port, baud=115200, frame_rate_hz=500, min_strength=100, max_range=12.0):
        import serial
        self.ser = serial.Serial(port, baud, timeout=0.05)
        self.min_strength, self.max_range = min_strength, max_range
        self.buf = collections.deque(maxlen=4000)      # (t, dist_m or None)
        self._lock = threading.Lock()
        self._run = True
        self.set_frame_rate(frame_rate_hz)
        threading.Thread(target=self._loop, daemon=True).start()

    @staticmethod
    def _cmd(body):
        return bytes(body + [sum(body) & 0xFF])

    def set_frame_rate(self, hz):
        self.ser.write(self._cmd([0x5A, 0x06, 0x03, hz & 0xFF, (hz >> 8) & 0xFF]))
        time.sleep(0.05)

    def _loop(self):
        raw = bytearray()
        while self._run:
            raw += self.ser.read(256)
            while len(raw) >= 9:
                if raw[0] != 0x59 or raw[1] != 0x59:
                    del raw[0]
                    continue
                f = raw[:9]
                del raw[:9]
                if sum(f[:8]) & 0xFF != f[8]:
                    continue
                d = (f[2] | f[3] << 8) / 100.0
                s = f[4] | f[5] << 8
                ok = s >= self.min_strength and s != 65535 and 0.1 <= d <= self.max_range
                with self._lock:
                    self.buf.append((time.time(), d if ok else None))

    def window(self, t0, t1):
        with self._lock:
            return [d for t, d in self.buf if t0 <= t <= t1]

    def latest(self):
        with self._lock:
            return self.buf[-1] if self.buf else (0.0, None)


class LgpioServo:
    """MG90S on a Pi 5 GPIO using lgpio (50 Hz servo pulses)."""

    def __init__(self, gpio, pulse_min_us, pulse_max_us, trim_deg=0.0, invert=False):
        import lgpio
        self.lg = lgpio
        self.h = None
        for chip in (0, 4):                      # Pi 5 header is pinctrl-rp1 (gpiochip0 or 4 by kernel)
            try:
                h = lgpio.gpiochip_open(chip)
                if "rp1" in str(lgpio.gpio_get_chip_info(h)):
                    self.h = h
                    break
                lgpio.gpiochip_close(h)
            except Exception:
                pass
        if self.h is None:
            raise RuntimeError("Pi 5 GPIO chip (pinctrl-rp1) not found")
        self.gpio, self.pmin, self.pmax = gpio, pulse_min_us, pulse_max_us
        self.trim, self.invert = trim_deg, invert
        lgpio.gpio_claim_output(self.h, gpio)

    def set(self, angle_deg):
        a = (-angle_deg if self.invert else angle_deg) + self.trim
        a = max(-90.0, min(90.0, a))
        us = self.pmin + (a + 90.0) / 180.0 * (self.pmax - self.pmin)
        self.lg.tx_servo(self.h, self.gpio, int(us), 50)

    def off(self):
        self.lg.tx_servo(self.h, self.gpio, 0)


class Scan:
    """Shared store of recent world-frame points. Real and simulated scanners both fill it."""

    def __init__(self, keep_s=2.5):
        self.pts = collections.deque(maxlen=3000)     # (t, n, e)
        self.keep_s = keep_s
        self.sweeps = 0
        self._lock = threading.Lock()

    def add(self, t, n, e):
        with self._lock:
            self.pts.append((t, n, e))

    def end_sweep(self):
        with self._lock:
            self.sweeps += 1

    def recent(self, max_age=None):
        now = time.time()
        max_age = self.keep_s if max_age is None else max_age
        with self._lock:
            return [(n, e) for t, n, e in self.pts if now - t <= max_age]

    def clear(self):
        with self._lock:
            self.pts.clear()

    def body_points(self, pos_ne, yaw, max_age=None):
        """Recent points relative to the drone now: list of (forward, left)."""
        out = []
        c, s = math.cos(yaw), math.sin(yaw)
        for n, e in self.recent(max_age):
            dn, de = n - pos_ne[0], e - pos_ne[1]
            out.append((dn * c + de * s, -(-dn * s + de * c)))
        return out


class ServoScanner:
    """Steps the servo through -sweep..+sweep and back, sampling the TFmini at each step."""

    def __init__(self, tf, servo, pose_fn, scan, sweep_deg=90, step_deg=4, settle_s=0.012,
                 dwell_s=0.006, slow_settle_s=0.03):
        self.tf, self.servo, self.pose_fn, self.scan = tf, servo, pose_fn, scan
        n = int(sweep_deg // step_deg)
        up = [k * step_deg for k in range(-n, n + 1)]
        self.angles = up + up[-2:0:-1]
        self.settle, self.dwell, self.slow_settle = settle_s, dwell_s, slow_settle_s
        self.slow = False
        self.active = False
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        i = 0
        while True:
            if not self.active:
                time.sleep(0.05)
                continue
            a = self.angles[i]
            self.servo.set(a)
            time.sleep(self.slow_settle if self.slow else self.settle)
            t0 = time.time()
            time.sleep(self.dwell)
            vals = [d for d in self.tf.window(t0, time.time()) if d is not None]
            if vals:
                d = sorted(vals)[len(vals) // 2]
                n0, e0, yaw = self.pose_fn()
                h = yaw - math.radians(a)                 # +angle = left = anticlockwise
                self.scan.add(time.time(), n0 + d * math.cos(h), e0 + d * math.sin(h))
            i = (i + 1) % len(self.angles)
            if i == 0 or i == len(self.angles) // 2:
                self.scan.end_sweep()

    def start(self):
        self.active = True

    def stop(self):
        self.active = False
        self.servo.set(0)
