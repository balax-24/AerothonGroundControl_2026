"""Built-in SIMULATED copter that speaks real MAVLink 2 over UDP.

It is a protocol simulator, not a flight-dynamics model: positions move kinematically so the
GCS (map, mission transfer, commands, parameters, failsafe display) can be exercised end to end
without hardware. Everything it produces is labelled SIMULATED by the GCS.

Run standalone (e.g. to try Mission Planner or the GCS against it):
    python -m gcs.sim_vehicle --port 14590
"""
from __future__ import annotations

import argparse
import math
import random
import socket
import threading
import time
from typing import Any

from . import geo  # noqa: F401  (sets MAVLink env via package import)
from pymavlink import mavutil

mavlink = mavutil.mavlink
ardupilotmega = mavutil.mavlink

MODES = {"STABILIZE": 0, "ALT_HOLD": 2, "AUTO": 3, "GUIDED": 4, "LOITER": 5, "RTL": 6, "LAND": 9,
         "POSHOLD": 16, "BRAKE": 17, "SMART_RTL": 21}
MODE_BY_NUM = {v: k for k, v in MODES.items()}
ARMABLE = {"STABILIZE", "ALT_HOLD", "LOITER", "GUIDED", "POSHOLD"}

P_INT8, P_INT16, P_INT32, P_REAL32 = 2, 4, 6, 9
DEFAULT_PARAMS: dict[str, tuple[float, int]] = {
    "SYSID_THISMAV": (1, P_INT16), "FRAME_CLASS": (1, P_INT8), "FRAME_TYPE": (1, P_INT8),
    "ARMING_CHECK": (1, P_INT32), "BATT_MONITOR": (4, P_INT8), "BATT_CAPACITY": (5200, P_INT32),
    "BATT_LOW_VOLT": (14.0, P_REAL32), "BATT_CRT_VOLT": (13.6, P_REAL32), "BATT_LOW_MAH": (0, P_INT32),
    "BATT_FS_LOW_ACT": (2, P_INT8), "BATT_FS_CRT_ACT": (1, P_INT8),
    "FS_GCS_ENABLE": (1, P_INT8), "FS_GCS_TIMEOUT": (5, P_REAL32), "FS_THR_ENABLE": (1, P_INT8),
    "FS_THR_VALUE": (975, P_INT16), "FS_EKF_ACTION": (1, P_INT8),
    "FENCE_ENABLE": (1, P_INT8), "FENCE_TYPE": (7, P_INT8), "FENCE_ACTION": (1, P_INT8),
    "FENCE_ALT_MAX": (30, P_REAL32), "FENCE_RADIUS": (150, P_REAL32), "FENCE_MARGIN": (2, P_REAL32),
    "RTL_ALT": (1500, P_INT32), "RTL_SPEED": (0, P_INT16), "LAND_SPEED": (50, P_INT16),
    "WPNAV_SPEED": (500, P_REAL32), "WPNAV_SPEED_UP": (250, P_REAL32), "WPNAV_SPEED_DN": (150, P_REAL32),
    "WP_YAW_BEHAVIOR": (2, P_INT8), "SERVO9_FUNCTION": (0, P_INT16), "SERVO9_MIN": (1100, P_INT16),
    "SERVO9_MAX": (1900, P_INT16), "SERIAL2_PROTOCOL": (2, P_INT8), "SERIAL2_BAUD": (57, P_INT32),
    "PILOT_SPEED_UP": (250, P_INT16), "ANGLE_MAX": (3000, P_INT16), "DISARM_DELAY": (10, P_INT8),
}


class SimVehicle:
    def __init__(self, home_lat: float = 12.9716, home_lon: float = 77.5946, gcs_port: int = 14590,
                 host: str = "127.0.0.1") -> None:
        self.addr = (host, gcs_port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(0.02)
        self.sock.bind(("127.0.0.1", 0))
        self.mav = mavlink.MAVLink(self, srcSystem=1, srcComponent=1)
        self.mav.robust_parsing = True
        self.rx = mavlink.MAVLink(None, srcSystem=255, srcComponent=0)
        self.rx.robust_parsing = True
        self.home = [home_lat, home_lon, 920.0]
        self.lat, self.lon, self.alt = home_lat, home_lon, 0.0
        self.vn = self.ve = self.vd = 0.0
        self.yaw = 0.0
        self.armed = False
        self.mode = "STABILIZE"
        self.batt_pct = 100.0
        self.mah = 0.0
        self.gps_fix = 3
        self.sats = 14
        self.params = {k: list(v) for k, v in DEFAULT_PARAMS.items()}
        self.missions: dict[int, list[dict]] = {0: [], 1: [], 2: []}
        self.upload: dict[str, Any] | None = None
        self.current = 0
        self.target: list[float] | None = None
        self.hold_until = 0.0
        self.item_started = False
        self.speed = 5.0
        self.jump_counts: dict[int, int] = {}
        self.last_gcs_hb = 0.0
        self.gcs_failsafe = False
        self.batt_failsafe = False
        self.fence_breached = False
        self.faults: dict[str, float] = {}
        self.landed_since = time.time()
        self.boot = time.time()
        self.servo = [1500] * 16
        self._stop = threading.Event()
        self.thread: threading.Thread | None = None

    # pymavlink "file" interface
    def write(self, buf: bytes) -> None:
        if self.fault("link_drop"):
            return
        if self.fault("lossy") and random.random() < 0.25:
            return
        try:
            self.sock.sendto(buf, self.addr)
        except OSError:
            pass

    def fault(self, name: str) -> bool:
        until = self.faults.get(name)
        return until is not None and time.time() < until

    def inject(self, name: str, seconds: float = 10.0) -> None:
        if name == "clear":
            self.faults.clear()
            return
        if name == "battery_low":
            self.batt_pct = min(self.batt_pct, 24.0)
            return
        self.faults[name] = time.time() + seconds
        if name in ("link_drop", "gps_loss", "lossy"):
            self.text(4 if name != "link_drop" else 6, f"SIM fault injected: {name} for {seconds:.0f}s")

    def start(self) -> "SimVehicle":
        self.thread = threading.Thread(target=self.run, name="sim-vehicle", daemon=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self.thread:
            self.thread.join(timeout=2)
        self.sock.close()

    # ------------------------------------------------------------------ helpers
    def text(self, severity: int, msg: str) -> None:
        self.mav.statustext_send(severity, msg.encode()[:50])

    def ack(self, cmd: int, result: int) -> None:
        self.mav.command_ack_send(cmd, result)

    def time_boot_ms(self) -> int:
        return int((time.time() - self.boot) * 1000)

    def voltage(self) -> float:
        return 13.2 + 3.6 * self.batt_pct / 100.0

    def set_mode(self, name: str, reason: str = "") -> None:
        if name != self.mode:
            self.mode = name
            if reason:
                self.text(4, reason)
            if name == "AUTO":
                self.item_started = False
            if name in ("RTL", "SMART_RTL"):
                self.target = None

    # ------------------------------------------------------------------ main loop
    def run(self) -> None:
        last = time.time()
        sched: dict[str, float] = {}

        def due(key: str, period: float) -> bool:
            now = time.time()
            if now - sched.get(key, 0) >= period:
                sched[key] = now
                return True
            return False

        while not self._stop.is_set():
            try:
                data, _ = self.sock.recvfrom(4096)
                if not self.fault("link_drop") and not (self.fault("lossy") and random.random() < 0.25):
                    for m in self.rx.parse_buffer(data) or []:
                        self.handle(m)
            except socket.timeout:
                pass
            except OSError:
                if self._stop.is_set():
                    return
            now = time.time()
            dt = now - last
            if dt < 0.05:
                continue
            last = now
            try:
                self.tick(now, dt, due)
            except Exception as exc:  # keep the simulator alive; report the problem
                print("SIM tick error:", exc)

    def tick(self, now: float, dt: float, due) -> None:
        if True:
            self.physics(dt)
            if due("hb", 1.0):
                self.send_heartbeat()
            if due("att", 0.1):
                self.mav.attitude_send(self.time_boot_ms(), math.radians(self.vn * 2) * 0.1, math.radians(-self.ve) * 0.02,
                                       math.radians(self.yaw if self.yaw <= 180 else self.yaw - 360), 0, 0, 0)
            if due("pos", 0.2):
                lat, lon = (self.lat, self.lon) if self.gps_fix >= 3 else (0, 0)
                self.mav.global_position_int_send(self.time_boot_ms(), int(lat * 1e7), int(lon * 1e7),
                                                  int((self.home[2] + self.alt) * 1000), int(self.alt * 1000),
                                                  int(self.vn * 100), int(self.ve * 100), int(self.vd * 100), int(self.yaw * 100))
            if due("vfr", 0.25):
                gs = math.hypot(self.vn, self.ve)
                self.mav.vfr_hud_send(gs, gs, int(self.yaw) % 360, 55 if self.alt > 0.2 else (15 if self.armed else 0),
                                      self.home[2] + self.alt, -self.vd)
            if due("gps", 0.5):
                fix = 1 if self.fault("gps_loss") else 3
                self.gps_fix = fix
                self.mav.gps_raw_int_send(int(now * 1e6), fix, int(self.lat * 1e7), int(self.lon * 1e7),
                                          int((self.home[2] + self.alt) * 1000), 70 if fix == 3 else 9999, 90, 0, 0,
                                          4 if fix < 3 else self.sats)
            if due("sys", 1.0):
                cur = 1200 if self.alt > 0.2 else (300 if self.armed else 50)
                sensors = 0x3FFFFF
                self.mav.sys_status_send(sensors, sensors, sensors, 250, int(self.voltage() * 1000), cur,
                                         int(self.batt_pct), 0, 0, 0, 0, 0, 0)
                self.mav.battery_status_send(0, 0, 0, 2500, [int(self.voltage() * 250)] * 4 + [65535] * 6, cur,
                                             int(self.mah), -1, int(self.batt_pct))
                self.mav.ekf_status_report_send(0x1FF if self.gps_fix >= 3 else 0x7, 0.1, 0.1, 0.1, 0.1, 0.0)
                total = len(self.missions[0])
                self.mav.mission_current_send(self.current, total)
            if due("nav", 0.5) and self.target:
                d = geo.haversine_m(self.lat, self.lon, self.target[0], self.target[1])
                b = geo.bearing_deg(self.lat, self.lon, self.target[0], self.target[1])
                self.mav.nav_controller_output_send(0, 0, int(b), int(b), int(min(d, 65535)), 0, 0, 0)
            if due("rc", 0.5):
                self.mav.rc_channels_send(self.time_boot_ms(), 8, *([1500] * 4 + [1100] * 4 + [65535] * 10), 230)
                self.mav.servo_output_raw_send(int(now * 1e6) & 0xFFFFFFFF, 0, *([1600 if self.armed else 1000] * 4 + self.servo[4:8]),
                                               *self.servo[8:16])
            if due("vib", 2.0):
                self.mav.vibration_send(int(now * 1e6), 8 + random.random(), 9 + random.random(), 12 + random.random(), 0, 0, 0)
            if due("dist", 0.25):
                self.send_obstacle()

    def send_heartbeat(self) -> None:
        base = mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED | mavlink.MAV_MODE_FLAG_STABILIZE_ENABLED
        if self.armed:
            base |= mavlink.MAV_MODE_FLAG_SAFETY_ARMED
        state = mavlink.MAV_STATE_ACTIVE if self.armed else mavlink.MAV_STATE_STANDBY
        self.mav.heartbeat_send(mavlink.MAV_TYPE_QUADROTOR, mavlink.MAV_AUTOPILOT_ARDUPILOTMEGA, base,
                                MODES[self.mode], state)

    def send_obstacle(self) -> None:
        """Forward 'rangefinder': distance to the nearest restricted-zone edge from the uploaded fence."""
        best = 40.0
        for poly in self.exclusion_polygons():
            d = geo.distance_to_polygon_edge_m(self.lat, self.lon, poly)
            if d is not None:
                best = min(best, d)
        self.mav.distance_sensor_send(self.time_boot_ms(), 20, 4000, int(best * 100), 0, 1, 0, 0)

    def exclusion_polygons(self) -> list[list[list[float]]]:
        polys, items, i = [], self.missions[1], 0
        while i < len(items):
            it = items[i]
            n = max(1, int(it["param1"]))
            if it["command"] in (5001, 5002):
                if it["command"] == 5002:
                    polys.append([[x["x"] / 1e7, x["y"] / 1e7] for x in items[i:i + n]])
                i += n
            else:
                i += 1
        return polys

    def inclusion_polygon(self) -> list[list[float]] | None:
        items = self.missions[1]
        for i, it in enumerate(items):
            if it["command"] == 5001:
                n = int(it["param1"])
                return [[x["x"] / 1e7, x["y"] / 1e7] for x in items[i:i + n]]
        return None

    # ------------------------------------------------------------------ physics / autopilot
    def fly_towards(self, lat: float, lon: float, alt: float, dt: float, speed: float | None = None) -> bool:
        speed = speed or self.speed
        d = geo.haversine_m(self.lat, self.lon, lat, lon)
        dz = alt - self.alt
        if d > 0.3:
            b = math.radians(geo.bearing_deg(self.lat, self.lon, lat, lon))
            step = min(d, speed * dt)
            self.vn, self.ve = math.cos(b) * step / dt, math.sin(b) * step / dt
            self.lat, self.lon = geo.offset(self.lat, self.lon, self.vn * dt, self.ve * dt)
            self.yaw = math.degrees(b) % 360
        else:
            self.vn = self.ve = 0.0
        if abs(dz) > 0.1:
            vz = max(-1.5, min(2.5, dz))
            self.alt += vz * dt
            self.vd = -vz
        else:
            self.vd = 0.0
        return d <= 1.0 and abs(dz) <= 0.3

    def descend(self, dt: float, rate: float = 1.0) -> None:
        self.vn = self.ve = 0.0
        self.alt = max(0.0, self.alt - rate * dt)
        self.vd = rate if self.alt > 0 else 0.0
        if self.alt <= 0.05 and self.armed:
            self.armed = False
            self.text(6, "Land complete, disarmed")
            if self.mode in ("LAND", "RTL", "SMART_RTL", "AUTO"):
                self.set_mode("LAND")

    def physics(self, dt: float) -> None:
        if self.armed:
            drain = 0.35 if self.alt > 0.2 else 0.03
            self.batt_pct = max(0.0, self.batt_pct - drain * dt)
            self.mah += (12 if self.alt > 0.2 else 3) * dt / 3.6
        # failsafes (simplified copies of ArduCopter behaviour)
        if self.armed and self.alt > 0.5:
            if self.params["FS_GCS_ENABLE"][0] and self.last_gcs_hb and time.time() - self.last_gcs_hb > self.params["FS_GCS_TIMEOUT"][0]:
                if not self.gcs_failsafe:
                    self.gcs_failsafe = True
                    self.set_mode("RTL", "GCS Failsafe")
            else:
                self.gcs_failsafe = False
            if not self.batt_failsafe and self.voltage() <= self.params["BATT_LOW_VOLT"][0] and self.params["BATT_FS_LOW_ACT"][0] in (2, 3, 6):
                self.batt_failsafe = True
                self.set_mode("RTL", "Battery Failsafe: RTL")
            poly = self.inclusion_polygon()
            if self.params["FENCE_ENABLE"][0] and poly and not geo.point_in_polygon(self.lat, self.lon, poly):
                if not self.fence_breached:
                    self.fence_breached = True
                    self.set_mode("RTL", "Fence Breach: polygon")
            elif self.params["FENCE_ENABLE"][0] and self.alt > self.params["FENCE_ALT_MAX"][0] + 1 and not self.fence_breached:
                self.fence_breached = True
                self.set_mode("RTL", "Fence Breach: altitude")
        if not self.armed:
            self.vn = self.ve = self.vd = 0.0
            return
        if self.mode == "GUIDED":
            if self.target:
                self.fly_towards(self.target[0], self.target[1], self.target[2], dt)
        elif self.mode in ("RTL", "SMART_RTL"):
            rtl_alt = max(self.alt, self.params["RTL_ALT"][0] / 100.0)
            if geo.haversine_m(self.lat, self.lon, self.home[0], self.home[1]) > 1.0:
                if self.alt < rtl_alt - 0.3:
                    self.fly_towards(self.lat, self.lon, rtl_alt, dt)
                else:
                    self.fly_towards(self.home[0], self.home[1], self.alt, dt)
            else:
                self.descend(dt)
        elif self.mode == "LAND":
            self.descend(dt)
        elif self.mode == "AUTO":
            self.auto_step(dt)
        else:  # manual-ish modes: hold position (no pilot input in sim)
            self.vn = self.ve = self.vd = 0.0

    def auto_step(self, dt: float) -> None:
        items = self.missions[0]
        if self.current < 1:
            self.current = 1
        if self.current >= len(items):
            self.vn = self.ve = 0.0
            return
        it = items[self.current]
        cmd = it["command"]
        lat, lon, alt = it["x"] / 1e7, it["y"] / 1e7, it["z"]
        if not self.item_started:
            self.item_started = True
            self.hold_until = 0.0
            self.target = [lat or self.lat, lon or self.lon, alt]
        done = False
        if cmd == 22:  # TAKEOFF
            self.target = [self.lat, self.lon, alt]
            done = self.fly_towards(self.lat, self.lon, alt, dt)
        elif cmd in (16, 82, 19, 17, 18):
            if lat == 0 and lon == 0:
                lat, lon = self.lat, self.lon
            arrived = self.fly_towards(lat, lon, alt, dt)
            if arrived:
                if cmd == 17:
                    return
                hold = it["param1"] if cmd in (16, 82, 19) else 0
                if not self.hold_until:
                    self.hold_until = time.time() + hold
                done = time.time() >= self.hold_until
        elif cmd == 21:  # LAND
            if lat or lon:
                if geo.haversine_m(self.lat, self.lon, lat, lon) > 1.0:
                    self.fly_towards(lat, lon, self.alt, dt)
                    return
            self.descend(dt)
            return
        elif cmd == 20:  # RTL
            self.set_mode("RTL")
            return
        elif cmd in (112, 93):
            if not self.hold_until:
                self.hold_until = time.time() + it["param1"]
            done = time.time() >= self.hold_until
        elif cmd == 178:
            if it["param2"] > 0:
                self.speed = it["param2"]
            done = True
        elif cmd == 183:
            idx = int(it["param1"]) - 1
            if 0 <= idx < 16:
                self.servo[idx] = int(it["param2"])
            self.text(6, f"Servo {int(it['param1'])} set to {int(it['param2'])}")
            done = True
        elif cmd == 177:
            count = self.jump_counts.get(self.current, 0)
            if it["param2"] < 0 or count < it["param2"]:
                self.jump_counts[self.current] = count + 1
                self.current = int(it["param1"])
                self.item_started = False
                return
            done = True
        else:
            done = True
        if done:
            self.mav.mission_item_reached_send(self.current)
            self.current += 1
            self.item_started = False
            if self.current >= len(items):
                self.text(6, "Mission complete, holding")

    # ------------------------------------------------------------------ incoming
    def handle(self, m: Any) -> None:
        t = m.get_type()
        if t == "HEARTBEAT":
            if m.type == mavlink.MAV_TYPE_GCS:
                self.last_gcs_hb = time.time()
        elif t == "COMMAND_LONG":
            self.handle_command(m)
        elif t == "SET_MODE":
            self.handle_mode(MODE_BY_NUM.get(m.custom_mode), m.custom_mode, None)
        elif t == "PARAM_REQUEST_LIST":
            threading.Thread(target=self.send_all_params, daemon=True).start()
        elif t == "PARAM_REQUEST_READ":
            names = list(self.params)
            name = m.param_id.rstrip("\x00") if m.param_index < 0 else (names[m.param_index] if 0 <= m.param_index < len(names) else None)
            if name in self.params:
                self.send_param(name)
        elif t == "PARAM_SET":
            name = m.param_id.rstrip("\x00")
            if name in self.params:
                self.params[name][0] = m.param_value
                self.send_param(name)
        elif t == "MISSION_COUNT":
            mt = m.mission_type
            self.upload = {"type": mt, "count": m.count, "items": [None] * m.count, "next": 0, "last": time.time()}
            if m.count == 0:
                self.missions[mt] = []
                self.mav.mission_ack_send(255, 0, mavlink.MAV_MISSION_ACCEPTED, mt)
                self.upload = None
            else:
                self.mav.mission_request_int_send(255, 0, 0, mt)
        elif t in ("MISSION_ITEM_INT", "MISSION_ITEM"):
            up = self.upload
            if not up or m.mission_type != up["type"]:
                return
            if m.seq != up["next"]:
                self.mav.mission_request_int_send(255, 0, up["next"], up["type"])
                return
            x, y = (m.x, m.y) if t == "MISSION_ITEM_INT" else (int(m.x * 1e7), int(m.y * 1e7))
            up["items"][m.seq] = dict(command=m.command, frame=m.frame, param1=m.param1, param2=m.param2,
                                      param3=m.param3, param4=m.param4, x=x, y=y, z=m.z, autocontinue=m.autocontinue)
            up["next"] += 1
            if up["next"] >= up["count"]:
                mt = up["type"]
                items = up["items"]
                if mt == 0 and items:
                    items[0] = dict(items[0], x=int(self.home[0] * 1e7), y=int(self.home[1] * 1e7), z=self.home[2])
                bad = next((i for i in items if mt == 0 and i["command"] not in (16, 17, 18, 19, 20, 21, 22, 82, 93, 112, 114, 115,
                                                                                   177, 178, 181, 183, 201, 205, 211, 42600)), None)
                if bad:
                    self.mav.mission_ack_send(255, 0, mavlink.MAV_MISSION_UNSUPPORTED, mt)
                else:
                    self.missions[mt] = items
                    if mt == 0:
                        self.current = 0 if not self.armed else self.current
                    self.mav.mission_ack_send(255, 0, mavlink.MAV_MISSION_ACCEPTED, mt)
                    self.text(6, f"Received {len(items)} {['mission', 'fence', 'rally'][mt]} items")
                self.upload = None
            else:
                self.mav.mission_request_int_send(255, 0, up["next"], up["type"])
        elif t == "MISSION_REQUEST_LIST":
            self.mav.mission_count_send(255, 0, len(self.missions[m.mission_type]), m.mission_type)
        elif t in ("MISSION_REQUEST_INT", "MISSION_REQUEST"):
            items = self.missions[m.mission_type]
            if 0 <= m.seq < len(items):
                it = items[m.seq]
                self.mav.mission_item_int_send(255, 0, m.seq, it["frame"], it["command"], 1 if m.seq == self.current else 0,
                                               it["autocontinue"], it["param1"], it["param2"], it["param3"], it["param4"],
                                               it["x"], it["y"], it["z"], m.mission_type)
            else:
                self.mav.mission_ack_send(255, 0, mavlink.MAV_MISSION_INVALID_SEQUENCE, m.mission_type)
        elif t == "MISSION_CLEAR_ALL":
            self.missions[m.mission_type] = []
            self.mav.mission_ack_send(255, 0, mavlink.MAV_MISSION_ACCEPTED, m.mission_type)
        elif t == "MISSION_SET_CURRENT":
            self.current = m.seq
            self.item_started = False

    def send_param(self, name: str) -> None:
        names = list(self.params)
        value, ptype = self.params[name]
        self.mav.param_value_send(name.encode(), float(value), ptype, len(names), names.index(name))

    def send_all_params(self) -> None:
        for name in list(self.params):
            self.send_param(name)
            time.sleep(0.005)

    def handle_mode(self, name: str | None, num: int, cmd: int | None) -> None:
        if name is None:
            if cmd:
                self.ack(cmd, mavlink.MAV_RESULT_UNSUPPORTED)
            return
        if name == "AUTO" and not self.missions[0][1:]:
            self.text(3, "Mode change to AUTO failed: no mission")
            if cmd:
                self.ack(cmd, mavlink.MAV_RESULT_FAILED)
            return
        self.set_mode(name)
        if name == "GUIDED":
            self.target = [self.lat, self.lon, self.alt]
        if cmd:
            self.ack(cmd, mavlink.MAV_RESULT_ACCEPTED)

    def handle_command(self, m: Any) -> None:
        c = m.command
        if c == mavlink.MAV_CMD_COMPONENT_ARM_DISARM:
            if m.param1 == 1:
                if self.armed:
                    self.ack(c, mavlink.MAV_RESULT_ACCEPTED)
                elif self.mode not in ARMABLE:
                    self.text(3, f"Arm: Mode not armable ({self.mode})")
                    self.ack(c, mavlink.MAV_RESULT_FAILED)
                elif self.gps_fix < 3:
                    self.text(3, "PreArm: GPS 1: Bad fix")
                    self.ack(c, mavlink.MAV_RESULT_FAILED)
                else:
                    self.armed = True
                    self.home = [self.lat, self.lon, self.home[2]]
                    self.batt_failsafe = self.fence_breached = self.gcs_failsafe = False
                    self.ack(c, mavlink.MAV_RESULT_ACCEPTED)
            else:
                if self.alt > 0.5 and m.param2 != 21196:
                    self.text(3, "Disarm: vehicle is flying")
                    self.ack(c, mavlink.MAV_RESULT_FAILED)
                else:
                    self.armed = False
                    self.ack(c, mavlink.MAV_RESULT_ACCEPTED)
        elif c == mavlink.MAV_CMD_DO_SET_MODE:
            num = int(m.param2)
            self.handle_mode(MODE_BY_NUM.get(num), num, c)
        elif c == mavlink.MAV_CMD_NAV_TAKEOFF:
            if self.mode != "GUIDED" or not self.armed:
                self.ack(c, mavlink.MAV_RESULT_FAILED)
            else:
                self.target = [self.lat, self.lon, m.param7]
                self.ack(c, mavlink.MAV_RESULT_ACCEPTED)
        elif c == mavlink.MAV_CMD_MISSION_START:
            if not self.armed or not self.missions[0][1:]:
                self.ack(c, mavlink.MAV_RESULT_FAILED)
            else:
                self.current = 1
                self.item_started = False
                self.set_mode("AUTO")
                self.ack(c, mavlink.MAV_RESULT_ACCEPTED)
        elif c == mavlink.MAV_CMD_DO_SET_MISSION_CURRENT:
            self.current = int(m.param1)
            self.item_started = False
            self.ack(c, mavlink.MAV_RESULT_ACCEPTED)
        elif c in (mavlink.MAV_CMD_SET_MESSAGE_INTERVAL,):
            self.ack(c, mavlink.MAV_RESULT_ACCEPTED)
        elif c == mavlink.MAV_CMD_REQUEST_MESSAGE:
            if int(m.param1) == mavlink.MAVLINK_MSG_ID_HOME_POSITION:
                self.mav.home_position_send(int(self.home[0] * 1e7), int(self.home[1] * 1e7), int(self.home[2] * 1000),
                                            0, 0, 0, [1, 0, 0, 0], 0, 0, 0)
                self.ack(c, mavlink.MAV_RESULT_ACCEPTED)
            else:
                self.ack(c, mavlink.MAV_RESULT_UNSUPPORTED)
        elif c == mavlink.MAV_CMD_DO_SET_SERVO:
            idx = int(m.param1) - 1
            if 0 <= idx < 16:
                self.servo[idx] = int(m.param2)
                self.ack(c, mavlink.MAV_RESULT_ACCEPTED)
            else:
                self.ack(c, mavlink.MAV_RESULT_DENIED)
        elif c == mavlink.MAV_CMD_DO_GRIPPER:
            self.ack(c, mavlink.MAV_RESULT_ACCEPTED)
        elif c == mavlink.MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN:
            if self.armed:
                self.ack(c, mavlink.MAV_RESULT_DENIED)
            else:
                self.ack(c, mavlink.MAV_RESULT_ACCEPTED)
                self.text(6, "SIM reboot (simulated)")
        else:
            self.ack(c, mavlink.MAV_RESULT_UNSUPPORTED)


def main() -> None:
    ap = argparse.ArgumentParser(description="AeroTHON GCS simulated MAVLink copter (SIMULATED data only)")
    ap.add_argument("--port", type=int, default=14590, help="UDP port the GCS listens on (udpin)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--lat", type=float, default=12.9716)
    ap.add_argument("--lon", type=float, default=77.5946)
    args = ap.parse_args()
    sim = SimVehicle(args.lat, args.lon, args.port, args.host).start()
    print(f"SIMULATED vehicle sending MAVLink to udp {args.host}:{args.port}. Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        sim.stop()


if __name__ == "__main__":
    main()
