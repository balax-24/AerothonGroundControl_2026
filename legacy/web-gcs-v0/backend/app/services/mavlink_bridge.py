from __future__ import annotations

import os
import threading
import time
from math import degrees

from pymavlink import mavutil

from backend.app.contracts import MissionWaypoint
from backend.app.services.logs import MissionLogService
from backend.app.services.system import SystemHealthService
from backend.app.services.telemetry import TelemetryService


class MavlinkBridgeService:
    def __init__(
        self,
        telemetry_service: TelemetryService,
        system_service: SystemHealthService,
        log_service: MissionLogService,
    ) -> None:
        self.telemetry_service = telemetry_service
        self.system_service = system_service
        self.log_service = log_service
        self.connection_string = os.getenv("MAVLINK_CONNECTION", "udpin:0.0.0.0:14550")
        self.baud_rate = int(os.getenv("MAVLINK_BAUD", "57600"))
        self.enabled = os.getenv("MAVLINK_ENABLED", "0") == "1"
        self.master = None
        self.lock = threading.Lock()
        self.last_heartbeat_at: float | None = None
        self._mission_pause_requested = False
        self.parameter_cache: dict[str, float] = {}

    def configure(self, *, connection_string: str | None = None, baud_rate: int | None = None, enabled: bool | None = None) -> None:
        if connection_string:
            self.connection_string = connection_string
        if baud_rate:
            self.baud_rate = baud_rate
        if enabled is not None:
            self.enabled = enabled

    def connect(self) -> bool:
        if not self.enabled or self.master is not None:
            return self.master is not None

        try:
            kwargs = {"baud": self.baud_rate} if self.connection_string.startswith("/dev/") or self.connection_string.lower().startswith("com") else {}
            master = mavutil.mavlink_connection(self.connection_string, **kwargs)
            master.wait_heartbeat(timeout=8)
        except Exception as exc:
            self.log_service.add("warning", "system", "MAVLink connection unavailable; using simulation fallback", {"error": str(exc)})
            self.system_service.report_mavlink_state(connected=False, heartbeat_age_ms=9999.0)
            return False

        self.master = master
        self.last_heartbeat_at = time.monotonic()
        self.system_service.report_mavlink_state(connected=True, heartbeat_age_ms=0.0)
        self.log_service.add("info", "system", "Connected to MAVLink bridge", {"connection": self.connection_string})
        return True

    def disconnect(self) -> None:
        if self.master is None:
            return
        try:
            self.master.close()
        except Exception:
            pass
        self.master = None
        self.system_service.report_mavlink_state(connected=False, heartbeat_age_ms=9999.0)

    def is_connected(self) -> bool:
        return self.master is not None

    def status(self) -> dict[str, object]:
        return {
            "enabled": self.enabled,
            "connected": self.is_connected(),
            "connectionString": self.connection_string,
            "baudRate": self.baud_rate,
        }

    def _mode_mapping(self) -> dict[str, int]:
        if self.master is None:
            return {}
        try:
            return self.master.mode_mapping() or {}
        except Exception:
            return {}

    def _set_mode(self, mode: str) -> bool:
        if self.master is None:
            return False
        mapping = self._mode_mapping()
        if mode not in mapping:
            raise ValueError(f"Unsupported mode: {mode}")
        self.master.set_mode(mapping[mode])
        return True

    def _command_long(self, command: int, *params: float) -> bool:
        if self.master is None:
            return False
        self.master.mav.command_long_send(
            self.master.target_system,
            self.master.target_component,
            command,
            0,
            *(list(params) + [0.0] * (7 - len(params))),
        )
        return True

    def poll(self) -> bool:
        if self.master is None and self.enabled:
            self.connect()
        if self.master is None:
            return False

        updated = False
        while True:
            msg = self.master.recv_match(blocking=False)
            if not msg:
                break
            updated = True
            msg_type = msg.get_type()
            telemetry = self.telemetry_service.get()

            if msg_type == "HEARTBEAT":
                self.last_heartbeat_at = time.monotonic()
                telemetry.armed = bool(msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
                mode = mavutil.mode_string_v10(msg)
                if mode:
                    telemetry.flight_mode = mode
            elif msg_type == "GLOBAL_POSITION_INT":
                telemetry.latitude = msg.lat / 1e7
                telemetry.longitude = msg.lon / 1e7
                telemetry.altitude = msg.relative_alt / 1000.0
                telemetry.heading = (msg.hdg / 100.0) if msg.hdg != 65535 else telemetry.heading
            elif msg_type == "ATTITUDE":
                telemetry.roll = degrees(msg.roll)
                telemetry.pitch = degrees(msg.pitch)
            elif msg_type == "VFR_HUD":
                telemetry.ground_speed = msg.groundspeed
            elif msg_type == "GPS_RAW_INT":
                telemetry.gps_fix = msg.fix_type
                telemetry.satellites_visible = msg.satellites_visible
            elif msg_type == "SYS_STATUS":
                telemetry.battery_percent = msg.battery_remaining if msg.battery_remaining >= 0 else telemetry.battery_percent
                telemetry.voltage = msg.voltage_battery / 1000.0 if msg.voltage_battery > 0 else telemetry.voltage
            elif msg_type == "STATUSTEXT":
                text = bytes(msg.text).decode(errors="ignore").strip("\x00 ") if isinstance(msg.text, (bytes, bytearray)) else str(msg.text)
                telemetry.last_message = text

        heartbeat_age_ms = 9999.0
        if self.last_heartbeat_at is not None:
            heartbeat_age_ms = max(0.0, (time.monotonic() - self.last_heartbeat_at) * 1000.0)
        self.system_service.report_mavlink_state(connected=True, heartbeat_age_ms=heartbeat_age_ms)
        self.telemetry_service.mark_live("Live MAVLink telemetry" if updated else self.telemetry_service.get().last_message)
        return True

    def arm(self) -> bool:
        if self.master is None:
            return False
        with self.lock:
            self.master.arducopter_arm()
        return True

    def disarm(self) -> bool:
        if self.master is None:
            return False
        with self.lock:
            self.master.arducopter_disarm()
        return True

    def set_mode(self, mode: str) -> bool:
        if self.master is None:
            return False
        with self.lock:
            return self._set_mode(mode)

    def takeoff(self, altitude_m: float) -> bool:
        if self.master is None:
            return False
        with self.lock:
            self._set_mode("GUIDED")
            self._command_long(mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, altitude_m)
        return True

    def land(self) -> bool:
        if self.master is None:
            return False
        with self.lock:
            self._set_mode("LAND")
        return True

    def hold(self) -> bool:
        if self.master is None:
            return False
        with self.lock:
            if "LOITER" in self._mode_mapping():
                self._set_mode("LOITER")
            elif "HOLD" in self._mode_mapping():
                self._set_mode("HOLD")
        return True

    def rtl(self) -> bool:
        if self.master is None:
            return False
        with self.lock:
            self._set_mode("RTL")
        return True

    def guided_goto(self, lat: float, lon: float, alt: float) -> bool:
        if self.master is None:
            return False
        with self.lock:
            self._set_mode("GUIDED")
            self.master.mav.mission_item_int_send(
                self.master.target_system,
                self.master.target_component,
                0,
                mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
                mavutil.mavlink.MAV_CMD_NAV_WAYPOINT,
                2,
                1,
                0,
                0,
                0,
                0,
                int(lat * 1e7),
                int(lon * 1e7),
                alt,
            )
        return True

    def upload_mission(self, waypoints: list[MissionWaypoint]) -> bool:
        if self.master is None:
            return False
        with self.lock:
            self.master.waypoint_clear_all_send()
            time.sleep(0.1)
            self.master.waypoint_count_send(len(waypoints))
            sent = 0
            deadline = time.monotonic() + 10
            while sent < len(waypoints) and time.monotonic() < deadline:
                msg = self.master.recv_match(type=["MISSION_REQUEST", "MISSION_REQUEST_INT"], blocking=True, timeout=1)
                if not msg:
                    continue
                seq = int(msg.seq)
                waypoint = waypoints[seq]
                self.master.mav.mission_item_int_send(
                    self.master.target_system,
                    self.master.target_component,
                    waypoint.sequence,
                    mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
                    mavutil.mavlink.MAV_CMD_NAV_WAYPOINT,
                    0,
                    1,
                    0,
                    0,
                    0,
                    0,
                    int(waypoint.lat * 1e7),
                    int(waypoint.lon * 1e7),
                    waypoint.alt,
                )
                sent += 1
        return True

    def download_mission(self) -> list[MissionWaypoint]:
        if self.master is None:
            return []
        with self.lock:
            self.master.mav.mission_request_list_send(self.master.target_system, self.master.target_component)
            count_msg = self.master.recv_match(type=["MISSION_COUNT"], blocking=True, timeout=3)
            if not count_msg:
                return []
            count = int(count_msg.count)
            waypoints: list[MissionWaypoint] = []
            for seq in range(count):
                self.master.mav.mission_request_int_send(self.master.target_system, self.master.target_component, seq)
                item = self.master.recv_match(type=["MISSION_ITEM_INT", "MISSION_ITEM"], blocking=True, timeout=2)
                if not item:
                    continue
                if item.get_type() == "MISSION_ITEM_INT":
                    lat = item.x / 1e7
                    lon = item.y / 1e7
                    alt = float(item.z)
                else:
                    lat = float(item.x)
                    lon = float(item.y)
                    alt = float(item.z)
                waypoints.append(
                    MissionWaypoint(
                        id=f"mp_{seq}",
                        lat=lat,
                        lon=lon,
                        alt=alt,
                        source="mp",
                        status="uploaded",
                        sequence=seq,
                    )
                )
            return waypoints

    def start_mission(self) -> bool:
        if self.master is None:
            return False
        with self.lock:
            self._set_mode("AUTO")
            self._command_long(mavutil.mavlink.MAV_CMD_MISSION_START, 0, 0)
        return True

    def pause_mission(self) -> bool:
        if self.master is None:
            return False
        with self.lock:
            self._command_long(mavutil.mavlink.MAV_CMD_DO_PAUSE_CONTINUE, 0)
            if "LOITER" in self._mode_mapping():
                self._set_mode("LOITER")
        self._mission_pause_requested = True
        return True

    def list_parameters(self, names: list[str] | None = None) -> dict[str, float]:
        if self.master is None:
            return dict(self.parameter_cache)
        names = names or list(self.parameter_cache.keys())
        results: dict[str, float] = {}
        with self.lock:
            for name in names:
                encoded = name.encode("ascii", errors="ignore")[:16]
                encoded = encoded + b"\x00" * (16 - len(encoded))
                self.master.mav.param_request_read_send(
                    self.master.target_system,
                    self.master.target_component,
                    encoded,
                    -1,
                )
                msg = self.master.recv_match(type=["PARAM_VALUE"], blocking=True, timeout=1.2)
                if not msg:
                    continue
                param_id = bytes(msg.param_id).decode(errors="ignore").strip("\x00 ")
                results[param_id] = float(msg.param_value)
        if results:
            self.parameter_cache.update(results)
        return dict(self.parameter_cache)

    def set_parameter(self, name: str, value: float) -> bool:
        if self.master is None:
            return False
        encoded = name.encode("ascii", errors="ignore")[:16]
        encoded = encoded + b"\x00" * (16 - len(encoded))
        with self.lock:
            self.master.mav.param_set_send(
                self.master.target_system,
                self.master.target_component,
                encoded,
                float(value),
                mavutil.mavlink.MAV_PARAM_TYPE_REAL32,
            )
        self.parameter_cache[name] = value
        return True
