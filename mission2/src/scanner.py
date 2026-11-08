"""TFmini-S on a 180-degree sweep servo, mounted 10-15 cm above the SIYI camera.

Stepped sweep (move -> settle -> read) so every reading has a KNOWN angle; a continuous sweep
smears the angle by the servo lag (at 360 deg/s, 50 ms lag = 18 deg = wrong wall distances).

Angles: 0 = straight ahead, +90 = LEFT, -90 = RIGHT (body frame, looking down from above).
Wiring (default):
  TFmini-S TX -> Pi 5 UART2 RX (GPIO5, pin 29), RX -> UART2 TX (GPIO4, pin 7), 5 V, GND
      /boot/firmware/config.txt:  dtoverlay=uart2-pi5      -> /dev/ttyAMA2, 115200 baud
  Servo signal -> GPIO18 (pin 12), servo powered from its own 5-6 V BEC (NOT the Pi 5 V pin)
"""
import logging
import math
import threading
import time
from collections import deque

log = logging.getLogger("scanner")


class TFminiS:
    """Reads 9-byte frames 0x59 0x59 Dist_L Dist_H Str_L Str_H Temp_L Temp_H Checksum."""

    def __init__(self, port, baud=115200):
        import serial
        self.ser = serial.Serial(port, baud, timeout=0.05)
        self.last = None            # (t, dist_m, strength)
        self.lock = threading.Lock()
        threading.Thread(target=self._rx, daemon=True).start()

    def _rx(self):
        buf = b""
        while True:
            buf += self.ser.read(64)
            while len(buf) >= 9:
                i = buf.find(b"\x59\x59")
                if i < 0:
                    buf = buf[-1:]
                    break
                if len(buf) - i < 9:
                    buf = buf[i:]
                    break
                f = buf[i:i + 9]
                buf = buf[i + 9:]
                if (sum(f[:8]) & 0xFF) != f[8]:
                    continue
                dist_cm = f[2] | (f[3] << 8)
                strength = f[4] | (f[5] << 8)
                with self.lock:
                    self.last = (time.time(), dist_cm / 100.0, strength)

    def read(self, newer_than):
        with self.lock:
            r = self.last
        if r is None or r[0] <= newer_than:
            return None
        t, d, s = r
        # TFmini-S: strength < 100 or == 65535 -> unreliable; 0.1-12 m valid range
        if s < 100 or s == 65535 or not (0.1 <= d <= 12.0):
            return (t, None)
        return (t, d)


class SweepServo:
    def __init__(self, gpio=18, min_us=500, max_us=2500, trim_deg=0.0, invert=False):
        from gpiozero import AngularServo
        self.s = AngularServo(gpio, min_angle=-90, max_angle=90,
                              min_pulse_width=min_us / 1e6, max_pulse_width=max_us / 1e6)
        self.trim, self.invert = trim_deg, invert

    def set(self, deg):
        a = (-deg if self.invert else deg) + self.trim
        self.s.angle = max(-90.0, min(90.0, a))


def sweep_sequence(angles_deg=None, front_every=3):
    """Back-and-forth sweep (10 deg steps: >= 2 hits on a board at 3 m) with a straight-ahead reading
    after every `front_every` angles, so the forward distance is never older than ~0.25 s."""
    a = angles_deg or list(range(-90, 91, 10))
    base = a + a[-2:0:-1]
    seq = []
    for i, ang in enumerate(base):
        seq.append(ang)
        if (i + 1) % front_every == 0 and ang != 0:
            seq.append(0)
    return seq


class Scanner:
    """Runs the sweep in a thread. Keeps the last ~3 s of (t, angle_rad, dist_m)."""

    def __init__(self, rf, servo, angles_deg=None, settle_s=0.045, mount_fwd_m=0.10):
        self.rf, self.servo = rf, servo
        self.sweep = sweep_sequence(angles_deg)
        self.settle = settle_s
        self.mount_fwd = mount_fwd_m
        self.pts = deque(maxlen=400)
        self.lock = threading.Lock()
        self.mode = "full"                             # "full" (+-90) or "front" (+-30, faster)
        self.last_ok = 0.0
        self._run = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        i = 0
        while self._run:
            seq = self.sweep if self.mode == "full" else [a for a in self.sweep if abs(a) <= 30]
            ang = seq[i % len(seq)]
            i += 1
            self.servo.set(ang)
            t_cmd = time.time()
            time.sleep(self.settle)
            r = self.rf.read(t_cmd + self.settle * 0.6)   # a reading taken after the servo settled
            if r is None:
                time.sleep(0.012)
                r = self.rf.read(t_cmd + self.settle * 0.6)
            if r is not None:
                t, d = r
                self.last_ok = t
                with self.lock:
                    self.pts.append((t, math.radians(ang), d))

    # --------------------------------------------------------------- queries
    def healthy(self, max_age=0.5):
        return time.time() - self.last_ok < max_age

    def points(self, since):
        with self.lock:
            return [p for p in self.pts if p[0] > since and p[2] is not None]

    def _sector(self, centre_deg, half_deg, max_age):
        now = time.time()
        c, h = math.radians(centre_deg), math.radians(half_deg)
        with self.lock:
            vals = [(t, d) for t, a, d in self.pts if abs(a - c) <= h and now - t <= max_age]
        if not vals:
            return None
        ds = [d for _, d in vals if d is not None]
        return min(ds) if ds else 12.0                 # all "no return" -> clear to max range

    def forward(self, max_age=0.8):
        return self._sector(0, 8, max_age)

    def left(self, max_age=1.2):
        return self._sector(90, 8, max_age)

    def right(self, max_age=1.2):
        return self._sector(-90, 8, max_age)

    def stop(self):
        self._run = False
        try:
            self.servo.set(0)
        except Exception:
            pass
