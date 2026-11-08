"""MAVLink link to the CUAV X7+ (ArduCopter) — telemetry cache + GUIDED commands."""
import logging
import math
import os
import queue
import threading
import time

os.environ.setdefault("MAVLINK20", "1")       # mission_type (fence download) needs MAVLink2
from pymavlink import mavutil  # noqa: E402

from . import geo

log = logging.getLogger("fc")
ML = mavutil.mavlink

# SET_POSITION_TARGET type masks
_IGN_POS = 1 | 2 | 4
_IGN_VEL = 8 | 16 | 32
_IGN_ACC = 64 | 128 | 256
_IGN_YAW = 1024
_IGN_YAW_RATE = 2048
MASK_POS_YAW = _IGN_VEL | _IGN_ACC | _IGN_YAW_RATE
MASK_VEL_YAW = _IGN_POS | _IGN_ACC | _IGN_YAW_RATE
MASK_VEL = _IGN_POS | _IGN_ACC | _IGN_YAW | _IGN_YAW_RATE


class FC:
    def __init__(self, url, baud=921600):
        log.info("connecting to %s", url)
        self.m = mavutil.mavlink_connection(
            url, baud=baud, source_system=1,
            source_component=ML.MAV_COMP_ID_ONBOARD_COMPUTER, autoreconnect=True)
        self._lock = threading.Lock()
        self._st = {}
        self.mode = "UNKNOWN"
        self.armed = False
        self.home = None            # (lat, lon) of take-off
        self.last_hb = 0.0
        self._mq = queue.Queue()
        self._run = True
        self._rx = threading.Thread(target=self._rx_loop, daemon=True)
        self._tx = threading.Thread(target=self._hb_loop, daemon=True)

    # ---------------- background threads ----------------
    def start(self, timeout=30):
        self.m.wait_heartbeat(timeout=timeout)
        log.info("heartbeat from system %d", self.m.target_system)
        self._rx.start()
        self._tx.start()
        for msg_id, hz in ((ML.MAVLINK_MSG_ID_GLOBAL_POSITION_INT, 20),
                           (ML.MAVLINK_MSG_ID_LOCAL_POSITION_NED, 20),
                           (ML.MAVLINK_MSG_ID_ATTITUDE, 20),
                           (ML.MAVLINK_MSG_ID_RC_CHANNELS, 5),
                           (ML.MAVLINK_MSG_ID_SYS_STATUS, 2),
                           (ML.MAVLINK_MSG_ID_HOME_POSITION, 1),
                           (ML.MAVLINK_MSG_ID_GPS_RAW_INT, 2)):
            self.command(ML.MAV_CMD_SET_MESSAGE_INTERVAL, msg_id, 1e6 / hz)
        t0 = time.time()
        while self.get("GLOBAL_POSITION_INT") is None and time.time() - t0 < timeout:
            time.sleep(0.1)

    def stop(self):
        self._run = False

    def _rx_loop(self):
        while self._run:
            msg = self.m.recv_match(blocking=True, timeout=0.5)
            if msg is None:
                continue
            t = msg.get_type()
            if t == "BAD_DATA":
                continue
            if t == "HEARTBEAT":
                if msg.get_srcSystem() == self.m.target_system and msg.get_srcComponent() == 1:
                    self.mode = mavutil.mode_string_v10(msg)
                    self.armed = bool(msg.base_mode & ML.MAV_MODE_FLAG_SAFETY_ARMED)
                    self.last_hb = time.time()
                continue
            if t == "STATUSTEXT":
                log.info("FC: %s", msg.text)
            if t in ("MISSION_COUNT", "MISSION_ITEM_INT"):
                self._mq.put(msg)
            with self._lock:
                self._st[t] = (time.time(), msg)

    def _hb_loop(self):
        while self._run:
            self.m.mav.heartbeat_send(ML.MAV_TYPE_ONBOARD_CONTROLLER, ML.MAV_AUTOPILOT_INVALID, 0, 0, ML.MAV_STATE_ACTIVE)
            time.sleep(1.0)

    # ---------------- telemetry ----------------
    def get(self, name, max_age=None):
        with self._lock:
            v = self._st.get(name)
        if v is None:
            return None
        if max_age is not None and time.time() - v[0] > max_age:
            return None
        return v[1]

    @property
    def latlon(self):
        g = self.get("GLOBAL_POSITION_INT")
        return (g.lat / 1e7, g.lon / 1e7) if g else (None, None)

    @property
    def alt(self):
        g = self.get("GLOBAL_POSITION_INT")
        return g.relative_alt / 1000.0 if g else 0.0

    @property
    def yaw(self):
        a = self.get("ATTITUDE")
        return a.yaw if a else 0.0

    @property
    def vel_ne(self):
        g = self.get("GLOBAL_POSITION_INT")
        return (g.vx / 100.0, g.vy / 100.0) if g else (0.0, 0.0)

    def ne(self):
        """Position relative to the take-off point, metres."""
        lat, lon = self.latlon
        if lat is None or self.home is None:
            return 0.0, 0.0
        return geo.ne_from_latlon(self.home[0], self.home[1], lat, lon)

    def rc(self, ch):
        r = self.get("RC_CHANNELS")
        return getattr(r, f"chan{ch}_raw", 0) if r else 0

    def battery_v(self):
        s = self.get("SYS_STATUS")
        return s.voltage_battery / 1000.0 if s else 0.0

    def gps_ok(self):
        g = self.get("GPS_RAW_INT")
        return g is not None and g.fix_type >= 3

    # ---------------- items uploaded from Mission Planner ----------------
    def _wait_q(self, typ, timeout, mission_type, seq=None):
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                m = self._mq.get(timeout=0.2)
            except queue.Empty:
                continue
            if m.get_type() != typ or getattr(m, "mission_type", 0) != mission_type:
                continue
            if seq is not None and m.seq != seq:
                continue
            return m
        return None

    def download(self, mission_type):
        """Read the mission (0) or the fence (1) stored on the FC. Returns a list of items or None."""
        ts, tc = self.m.target_system, self.m.target_component
        while not self._mq.empty():
            self._mq.get_nowait()
        cnt = None
        for _ in range(3):
            self.m.mav.mission_request_list_send(ts, tc, mission_type)
            cnt = self._wait_q("MISSION_COUNT", 2.0, mission_type)
            if cnt is not None:
                break
        if cnt is None:
            return None
        items = []
        for seq in range(cnt.count):
            it = None
            for _ in range(3):
                self.m.mav.mission_request_int_send(ts, tc, seq, mission_type)
                it = self._wait_q("MISSION_ITEM_INT", 2.0, mission_type, seq)
                if it is not None:
                    break
            if it is None:
                return None
            items.append(it)
        self.m.mav.mission_ack_send(ts, tc, ML.MAV_MISSION_ACCEPTED, mission_type)
        return items

    def fence_polygon(self):
        """First inclusion polygon of the geofence as [(lat, lon)], or None."""
        items = self.download(ML.MAV_MISSION_TYPE_FENCE) or []
        verts = [(i.x / 1e7, i.y / 1e7) for i in items
                 if i.command == ML.MAV_CMD_NAV_FENCE_POLYGON_VERTEX_INCLUSION]
        if not verts:
            return None
        first = next(i for i in items if i.command == ML.MAV_CMD_NAV_FENCE_POLYGON_VERTEX_INCLUSION)
        return verts[:int(first.param1) or len(verts)]

    def mission_points(self):
        """Plain waypoints (after home) as [(lat, lon)], in order."""
        items = self.download(ML.MAV_MISSION_TYPE_MISSION) or []
        return [(i.x / 1e7, i.y / 1e7) for i in items
                if i.seq > 0 and i.command == ML.MAV_CMD_NAV_WAYPOINT and i.x != 0]

    # ---------------- commands ----------------
    def command(self, cmd, p1=0, p2=0, p3=0, p4=0, p5=0, p6=0, p7=0):
        self.m.mav.command_long_send(self.m.target_system, self.m.target_component, cmd, 0,
                                     p1, p2, p3, p4, p5, p6, p7)

    def say(self, text, severity=ML.MAV_SEVERITY_INFO):
        """Shows up in Mission Planner's Messages tab."""
        log.info(text)
        self.m.mav.statustext_send(severity, ("PI: " + text)[:50].encode())

    def set_mode(self, name, timeout=5):
        mapping = self.m.mode_mapping()
        if name not in mapping:
            raise RuntimeError(f"unknown mode {name}")
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.m.set_mode(mapping[name])
            time.sleep(0.4)
            if self.mode == name:
                return True
        return False

    def arm(self, timeout=10):
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.command(ML.MAV_CMD_COMPONENT_ARM_DISARM, 1)
            time.sleep(0.5)
            if self.armed:
                return True
        return False

    def takeoff(self, alt):
        self.command(ML.MAV_CMD_NAV_TAKEOFF, p7=alt)

    def goto_ne(self, n, e, alt, yaw=None):
        """Global position target (relative altitude) built from a local (n, e)."""
        lat, lon = geo.latlon_from_ne(self.home[0], self.home[1], n, e)
        mask = MASK_POS_YAW if yaw is not None else (MASK_POS_YAW | _IGN_YAW)
        self.m.mav.set_position_target_global_int_send(
            0, self.m.target_system, self.m.target_component,
            ML.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, mask,
            int(lat * 1e7), int(lon * 1e7), alt, 0, 0, 0, 0, 0, 0,
            yaw if yaw is not None else 0, 0)

    def vel_ne_cmd(self, vn, ve, vd, yaw=None):
        mask = MASK_VEL_YAW if yaw is not None else MASK_VEL
        self.m.mav.set_position_target_local_ned_send(
            0, self.m.target_system, self.m.target_component,
            ML.MAV_FRAME_LOCAL_NED, mask, 0, 0, 0, vn, ve, vd, 0, 0, 0,
            yaw if yaw is not None else 0, 0)

    def vel_body_cmd(self, fwd, left, alt_target, yaw, kp_alt=0.8, max_vz=0.8):
        """Body-frame velocity with altitude hold done here (vz from altitude error)."""
        vn, ve = geo.body_to_ne(fwd, -left, self.yaw)
        vd = max(-max_vz, min(max_vz, kp_alt * (self.alt - alt_target)))
        self.vel_ne_cmd(vn, ve, vd, yaw)

    def hold(self, yaw=None):
        self.vel_ne_cmd(0, 0, 0, yaw)

    def set_servo(self, ch, pwm):
        self.command(ML.MAV_CMD_DO_SET_SERVO, ch, pwm)

    def wait_alt(self, alt, tol=0.3, timeout=30, check=None):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if check:
                check()
            if abs(self.alt - alt) < tol:
                return True
            time.sleep(0.1)
        return False

    def fly_to(self, n, e, alt, yaw=None, tol=0.6, alt_tol=0.4, timeout=60, check=None, on_tick=None):
        """Send the target at 4 Hz until we are there. on_tick() returning True stops early."""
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
            if math.hypot(pn - n, pe - e) < tol and abs(self.alt - alt) < alt_tol:
                return "arrived"
        return "timeout"
