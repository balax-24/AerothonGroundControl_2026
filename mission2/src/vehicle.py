"""MAVLink link between the Raspberry Pi 5 and the CUAV X7+ (ArduCopter).

Pi is on TELEM2 (SERIAL2) at 921600 baud, so the Skydroid T12/R12 keeps TELEM1.
All positions in this module are LOCAL NED metres relative to the point where
the script started (the take-off pad), NOT the EKF origin.
"""
import logging
import math
import threading
import time

from pymavlink import mavutil

M = mavutil.mavlink
log = logging.getLogger("vehicle")

# MAV_SENSOR_ORIENTATION values used by DISTANCE_SENSOR
FWD, RIGHT, LEFT, DOWN = 0, 2, 6, 25

MASK_POS_YAW = 0b0000100111111000      # use x,y,z + yaw
MASK_VEL_YAWRATE = 0b0000010111000111  # use vx,vy,vz + yaw_rate
FRAME_BODY_NED = 8                     # velocities relative to vehicle heading


class PilotTakeover(Exception):
    """Pilot switched mode on the T12 - script must stop commanding."""


class Vehicle:
    def __init__(self, url, baud=921600):
        log.info("Connecting to %s", url)
        self.m = mavutil.mavlink_connection(url, baud=baud, source_system=1,
                                            source_component=191, autoreconnect=True)
        hb = self.m.wait_heartbeat(timeout=30)
        if hb is None:
            raise RuntimeError("No heartbeat from flight controller")
        self.lock = threading.Lock()
        self.s = {"ranges": {}}
        self.last_hb = time.time()
        self.origin = None
        self._run = True
        threading.Thread(target=self._rx, daemon=True).start()
        self._request_streams()
        log.info("Connected: system %d", self.m.target_system)

    # ---------------- receive ----------------
    def _request_streams(self):
        rates = {33: 10, 32: 20, 30: 20, 132: 20, 1: 2, 24: 2}  # GPI, LPN, ATT, DIST, SYS, GPS
        for mid, hz in rates.items():
            self.m.mav.command_long_send(self.m.target_system, self.m.target_component,
                                         M.MAV_CMD_SET_MESSAGE_INTERVAL, 0,
                                         mid, int(1e6 / hz), 0, 0, 0, 0, 0)

    def _rx(self):
        while self._run:
            msg = self.m.recv_match(blocking=True, timeout=1)
            if msg is None:
                continue
            t = msg.get_type()
            now = time.time()
            with self.lock:
                if t == "HEARTBEAT":
                    if msg.get_srcSystem() == self.m.target_system and msg.get_srcComponent() == 1:
                        self.last_hb = now
                        self.s["mode"] = mavutil.mode_string_v10(msg)
                        self.s["armed"] = bool(msg.base_mode & M.MAV_MODE_FLAG_SAFETY_ARMED)
                elif t == "LOCAL_POSITION_NED":
                    self.s["pos"] = (msg.x, msg.y, msg.z)
                    self.s["pos_t"] = now
                elif t == "GLOBAL_POSITION_INT":
                    self.s["rel_alt"] = msg.relative_alt / 1000.0
                elif t == "ATTITUDE":
                    self.s["yaw"] = msg.yaw
                elif t == "DISTANCE_SENSOR":
                    d = msg.current_distance / 100.0
                    valid = msg.min_distance <= msg.current_distance < msg.max_distance
                    # out of range (too far) is reported as max -> treat as "clear to max"
                    if msg.current_distance >= msg.max_distance:
                        d, valid = msg.max_distance / 100.0, True
                    self.s["ranges"][msg.orientation] = (d, valid, now)
                elif t == "SYS_STATUS":
                    self.s["volt"] = msg.voltage_battery / 1000.0
                    self.s["batt_pct"] = msg.battery_remaining
                elif t == "GPS_RAW_INT":
                    self.s["fix"] = msg.fix_type
                    self.s["sats"] = msg.satellites_visible

    # ---------------- state ----------------
    def get(self, key, default=None):
        with self.lock:
            return self.s.get(key, default)

    def set_origin_here(self, timeout=90):
        """Waits for the EKF to give a position (GPS lock after power-up can take a minute)."""
        end = time.time() + timeout
        while self.get("pos") is None and time.time() < end:
            if int(time.time()) % 10 == 0:
                log.info("Waiting for EKF position (GPS lock)...")
            time.sleep(1)
        p = self.get("pos")
        if p is None:
            raise RuntimeError("No LOCAL_POSITION_NED after %d s (EKF not ready / no GPS)" % timeout)
        self.origin = p
        log.info("Origin set at EKF local %.2f %.2f %.2f", *p)

    def ne(self):
        """(north, east) metres from origin, or None if stale."""
        with self.lock:
            p, t = self.s.get("pos"), self.s.get("pos_t", 0)
        if p is None or time.time() - t > 0.5 or self.origin is None:
            return None
        return (p[0] - self.origin[0], p[1] - self.origin[1])

    def alt(self):
        return self.get("rel_alt")

    def yaw(self):
        return self.get("yaw")

    def range(self, orient, max_age=0.3):
        """Return distance in metres, or None if no fresh valid reading."""
        with self.lock:
            r = self.s["ranges"].get(orient)
        if r is None or not r[1] or time.time() - r[2] > max_age:
            return None
        return r[0]

    def has_sensor(self, orient):
        with self.lock:
            return orient in self.s["ranges"]

    def heartbeat_ok(self, max_age=2.0):
        return time.time() - self.last_hb < max_age

    # ---------------- commands ----------------
    def set_mode(self, name, timeout=5):
        mapping = self.m.mode_mapping()
        if name not in mapping:
            raise ValueError(f"Unknown mode {name}")
        end = time.time() + timeout
        while time.time() < end:
            self.m.set_mode(mapping[name])
            time.sleep(0.3)
            if self.get("mode") == name:
                return True
        raise RuntimeError(f"Mode change to {name} refused")

    def arm(self, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            self.m.arducopter_arm()
            time.sleep(0.5)
            if self.get("armed"):
                return True
        raise RuntimeError("Arming refused - check pre-arm messages in Mission Planner")

    def takeoff(self, alt):
        self.m.mav.command_long_send(self.m.target_system, self.m.target_component,
                                     M.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, 0, alt)

    def goto_ne(self, n, e, alt, yaw):
        o = self.origin
        self.m.mav.set_position_target_local_ned_send(
            0, self.m.target_system, self.m.target_component, M.MAV_FRAME_LOCAL_NED,
            MASK_POS_YAW, o[0] + n, o[1] + e, o[2] - alt, 0, 0, 0, 0, 0, 0, yaw, 0)

    def vel_body(self, vx, vy, vz=0.0, yaw_rate=0.0):
        """vx forward, vy right, vz DOWN (m/s). ArduPilot stops if not resent within ~3 s."""
        self.m.mav.set_position_target_local_ned_send(
            0, self.m.target_system, self.m.target_component, FRAME_BODY_NED,
            MASK_VEL_YAWRATE, 0, 0, 0, vx, vy, vz, 0, 0, 0, 0, yaw_rate)

    def hover(self):
        self.vel_body(0, 0, 0, 0)

    def set_servo(self, ch, pwm):
        self.m.mav.command_long_send(self.m.target_system, self.m.target_component,
                                     M.MAV_CMD_DO_SET_SERVO, 0, ch, pwm, 0, 0, 0, 0, 0)

    def statustext(self, text):
        self.m.mav.statustext_send(M.MAV_SEVERITY_WARNING, text[:49].encode())


def wrap_pi(a):
    return (a + math.pi) % (2 * math.pi) - math.pi
