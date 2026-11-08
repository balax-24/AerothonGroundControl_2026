"""N20 winch (300 rpm, 30 mm spool) driven by a TB6612FNG from Raspberry Pi 5 GPIO.

Default wiring (BCM numbers):
  PWMA -> GPIO12 (pin 32)   AIN1 -> GPIO23 (pin 16)   AIN2 -> GPIO24 (pin 18)   STBY -> GPIO25 (pin 22)
  VM   -> 6-12 V motor supply,  VCC -> Pi 3.3 V,  GND common with Pi
  Optional: a slack / payload-on-ground switch to GND on GPIO26 (pin 37) - internal pull-up.

Line speed at full PWM = 300 rpm * pi * 0.030 m = 0.47 m/s (less under load). Calibrate on the
bench with  python src/winch.py --calibrate  and set winch.line_speed_mps in config.yaml.
"""
import argparse
import logging
import time

log = logging.getLogger("winch")


class Winch:
    def __init__(self, c, dry_run=False):
        self.c, self.dry = c, dry_run
        self.paid_out = 0.0
        if dry_run:
            self.motor = self.stby = self.slack = None
            return
        from gpiozero import Button, Motor, OutputDevice
        self.stby = OutputDevice(c["stby_gpio"], initial_value=True)
        self.motor = Motor(forward=c["ain1_gpio"], backward=c["ain2_gpio"], enable=c["pwma_gpio"], pwm=True)
        self.slack = Button(c["slack_gpio"], pull_up=True) if c.get("slack_gpio") is not None else None

    def _run(self, direction, speed):
        if self.dry:
            return
        if (direction > 0) != bool(self.c.get("invert", False)):
            self.motor.forward(speed)
        else:
            self.motor.backward(speed)

    def stop(self):
        if not self.dry:
            self.motor.stop()

    def lower(self, metres, guard=None):
        """Pay out `metres` of line (or until the slack switch closes). guard() is called ~20 Hz and may raise."""
        c = self.c
        t_need = metres / (c["line_speed_mps"] * c["lower_speed"])
        t0 = time.time()
        self._run(+1, c["lower_speed"])
        reason = "length"
        try:
            while time.time() - t0 < t_need * 1.15:
                if guard:
                    guard()
                if self.slack is not None and self.slack.is_pressed and time.time() - t0 > 0.5 * t_need:
                    reason = "slack switch"
                    break
                if self.slack is None and time.time() - t0 >= t_need:
                    break
                time.sleep(0.05)
        finally:
            self.stop()
        self.paid_out = (time.time() - t0) * c["line_speed_mps"] * c["lower_speed"]
        log.info("Winch lowered %.2f m (%s)", self.paid_out, reason)
        return reason

    def reel_in(self, guard=None):
        c = self.c
        t_need = self.paid_out / (c["line_speed_mps"] * c["raise_speed"]) * 1.1 + 0.5
        t0 = time.time()
        self._run(-1, c["raise_speed"])
        try:
            while time.time() - t0 < t_need:
                if guard:
                    guard()
                time.sleep(0.05)
        finally:
            self.stop()
        self.paid_out = 0.0
        log.info("Winch reeled in")


if __name__ == "__main__":
    import os
    import sys
    import yaml
    logging.basicConfig(level=logging.INFO)
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(os.path.dirname(__file__), "..", "config.yaml"))
    ap.add_argument("--calibrate", action="store_true", help="run 5 s at lower_speed: measure the line paid out")
    ap.add_argument("--test", action="store_true", help="lower 1 m then reel in (PROPS OFF)")
    a = ap.parse_args()
    w = Winch(yaml.safe_load(open(a.config))["winch"])
    if a.calibrate:
        w._run(+1, w.c["lower_speed"])
        time.sleep(5)
        w.stop()
        print("Measure the line paid out, divide by (5 * lower_speed) -> line_speed_mps")
    elif a.test:
        w.lower(1.0)
        time.sleep(2)
        w.reel_in()
    else:
        sys.exit("use --calibrate or --test")
