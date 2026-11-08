"""Payload lowering. The mechanism (servo + spring) is still being built, so the motion is a
configurable list of servo steps: each step = [pwm, seconds]. Example for a continuous-rotation
servo on a spool: lower = [[1300, 9.0], [1500, 0]], raise = [[1700, 10.0], [1500, 0]].
For a positional servo that releases a spring-loaded reel: lower = [[1900, 8.0]], raise = [...].

The organisers' payload has its own hook/hole. Rule: lower it from 5 m, release only on the
ground while hovering, and bring back anything that is not a plain rope."""
import logging
import time

log = logging.getLogger("winch")


class Winch:
    def __init__(self, fc, cfg):
        self.fc, self.c = fc, cfg

    def _steps(self, steps, tick):
        for pwm, seconds in steps:
            self.fc.set_servo(self.c["channel"], int(pwm))
            t0, last = time.time(), time.time()
            while time.time() - t0 < float(seconds):
                tick()
                if time.time() - last > 1.0:               # repeat in case a command is lost
                    self.fc.set_servo(self.c["channel"], int(pwm))
                    last = time.time()
                time.sleep(0.1)

    def deliver(self, tick):
        """tick() is called ~10 Hz so the mission keeps holding position and checking safety."""
        log.info("lowering")
        self._steps(self.c["lower"], tick)
        t0 = time.time()
        while time.time() - t0 < self.c["release_wait_s"]:
            tick()
            time.sleep(0.1)
        log.info("raising")
        self._steps(self.c["raise"], tick)
        self.stop()

    def stop(self):
        self.fc.set_servo(self.c["channel"], int(self.c["pwm_idle"]))
