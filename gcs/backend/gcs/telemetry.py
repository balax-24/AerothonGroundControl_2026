"""Normalised telemetry state built from MAVLink messages.

`apply_message` is a pure function (dict in, dict out) so it can be unit tested without
hardware. Fields are None until the vehicle actually reports them: nothing is invented.
"""
from __future__ import annotations

import math
import time
from typing import Any

from pymavlink import mavutil

GPS_FIX_NAMES = {0: "No GPS", 1: "No fix", 2: "2D fix", 3: "3D fix", 4: "DGPS", 5: "RTK float", 6: "RTK fixed",
                 7: "Static", 8: "PPP"}
MAV_STATE_NAMES = {0: "UNINIT", 1: "BOOT", 2: "CALIBRATING", 3: "STANDBY", 4: "ACTIVE", 5: "CRITICAL",
                   6: "EMERGENCY", 7: "POWEROFF", 8: "FLIGHT_TERMINATION"}
SEVERITY_NAMES = {0: "emergency", 1: "alert", 2: "critical", 3: "error", 4: "warning", 5: "notice", 6: "info", 7: "debug"}

# Messages from these MAV_TYPEs are not "the vehicle" (GCS, gimbal, camera, onboard controller...).
NON_VEHICLE_TYPES = {6, 18, 26, 27, 30, 31, 32, 33}


def empty_state() -> dict[str, Any]:
    return {
        "sysid": None, "compid": None, "vehicle_type": None, "autopilot": None,
        "mode": None, "mode_id": None, "armed": None, "system_status": None,
        "last_heartbeat": None, "last_message": None, "last_position": None, "last_gps": None,
        "last_attitude": None, "last_battery": None,
        "lat": None, "lon": None, "alt_msl": None, "alt_rel": None,
        "gps_fix": None, "gps_fix_name": None, "satellites": None, "hdop": None, "gps_alt": None,
        "groundspeed": None, "airspeed": None, "heading": None, "climb": None, "throttle": None,
        "roll": None, "pitch": None, "yaw": None,
        "battery_v": None, "battery_a": None, "battery_pct": None, "battery_mah": None,
        "home_lat": None, "home_lon": None, "home_alt": None,
        "wp_current": None, "mission_total": None, "wp_reached": None, "wp_dist": None, "nav_bearing": None,
        "rangefinder_m": None, "rangefinder_ts": None, "obstacle_min_m": None, "obstacle_ts": None,
        "ekf_flags": None, "ekf_ok": None, "vibration": None,
        "rc_rssi": None, "sensors_health": None, "sensors_present": None, "sensors_enabled": None,
        "load_pct": None, "drop_rate_comm": None, "servo": None, "rc_channels": None,
        "time_boot_ms": None,
    }


def _mode_name(vehicle_type: int | None, custom_mode: int, base_mode: int) -> str:
    if not base_mode & mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED:
        return f"BASE({base_mode})"
    mapping = mavutil.mode_mapping_bynumber(vehicle_type if vehicle_type is not None else 2)
    if mapping and custom_mode in mapping:
        return mapping[custom_mode]
    return f"MODE({custom_mode})"


def apply_message(state: dict[str, Any], mtype: str, m: dict[str, Any], sysid: int, compid: int,
                  now: float | None = None) -> list[dict]:
    """Update `state` in place from one decoded MAVLink message (as a dict of fields).

    Returns a list of event dicts (statustext, mode change, arm change) for the event log.
    Only messages from the tracked vehicle system id are applied.
    """
    now = time.time() if now is None else now
    events: list[dict] = []

    if mtype == "HEARTBEAT":
        if m.get("type") in NON_VEHICLE_TYPES:
            return events
        if m.get("autopilot") == mavutil.mavlink.MAV_AUTOPILOT_INVALID:
            return events
        if state["sysid"] is None:
            state["sysid"] = sysid
            state["compid"] = compid
        if sysid != state["sysid"]:
            return events
        armed = bool(m["base_mode"] & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
        mode = _mode_name(m.get("type"), m["custom_mode"], m["base_mode"])
        if state["armed"] is not None and armed != state["armed"]:
            events.append({"severity": "warning", "category": "vehicle", "message": "ARMED" if armed else "DISARMED"})
        if state["mode"] is not None and mode != state["mode"]:
            events.append({"severity": "info", "category": "vehicle", "message": f"Mode {state['mode']} -> {mode}"})
        state.update({"vehicle_type": m.get("type"), "autopilot": m.get("autopilot"), "mode": mode,
                      "mode_id": m["custom_mode"], "armed": armed,
                      "system_status": MAV_STATE_NAMES.get(m.get("system_status"), str(m.get("system_status"))),
                      "last_heartbeat": now, "last_message": now})
        return events

    if state["sysid"] is not None and sysid != state["sysid"]:
        return events
    state["last_message"] = now

    if mtype == "GLOBAL_POSITION_INT":
        lat, lon = m["lat"] / 1e7, m["lon"] / 1e7
        # ArduPilot sends 0,0 before it has a position estimate. Do not treat that as a location.
        if lat == 0 and lon == 0:
            state.update({"lat": None, "lon": None})
        else:
            state.update({"lat": lat, "lon": lon, "last_position": now})
        state["alt_msl"] = round(m["alt"] / 1000.0, 2)
        state["alt_rel"] = round(m["relative_alt"] / 1000.0, 2)
        if m.get("hdg", 65535) != 65535:
            state["heading"] = round(m["hdg"] / 100.0, 1)
        state["time_boot_ms"] = m.get("time_boot_ms")
    elif mtype == "GPS_RAW_INT":
        fix = m["fix_type"]
        sats = m["satellites_visible"]
        state.update({"gps_fix": fix, "gps_fix_name": GPS_FIX_NAMES.get(fix, str(fix)),
                      "satellites": None if sats == 255 else sats,
                      "hdop": None if m["eph"] == 65535 else round(m["eph"] / 100.0, 2),
                      "gps_alt": m["alt"] / 1000.0, "last_gps": now})
    elif mtype == "ATTITUDE":
        state.update({"roll": round(math.degrees(m["roll"]), 1), "pitch": round(math.degrees(m["pitch"]), 1),
                      "yaw": round(math.degrees(m["yaw"]) % 360, 1), "last_attitude": now})
    elif mtype == "VFR_HUD":
        state.update({"groundspeed": round(m["groundspeed"], 2), "airspeed": round(m["airspeed"], 2),
                      "heading": m["heading"], "climb": round(m["climb"], 2), "throttle": m["throttle"]})
    elif mtype == "SYS_STATUS":
        v = m["voltage_battery"]
        a = m["current_battery"]
        pct = m["battery_remaining"]
        state.update({"battery_v": None if v in (65535, 0xFFFF) or v <= 0 else round(v / 1000.0, 2),
                      "battery_a": None if a < 0 else round(a / 100.0, 2),
                      "battery_pct": None if pct < 0 else pct,
                      "load_pct": round(m["load"] / 10.0, 1),
                      "drop_rate_comm": round(m["drop_rate_comm"] / 100.0, 2),
                      "sensors_present": m["onboard_control_sensors_present"],
                      "sensors_enabled": m["onboard_control_sensors_enabled"],
                      "sensors_health": m["onboard_control_sensors_health"],
                      "last_battery": now})
    elif mtype == "BATTERY_STATUS":
        if m.get("current_consumed", -1) >= 0:
            state["battery_mah"] = m["current_consumed"]
    elif mtype == "HOME_POSITION":
        state.update({"home_lat": m["latitude"] / 1e7, "home_lon": m["longitude"] / 1e7,
                      "home_alt": m["altitude"] / 1000.0})
    elif mtype == "MISSION_CURRENT":
        state["wp_current"] = m["seq"]
        total = m.get("total")
        if total is not None and total != 65535:
            state["mission_total"] = total
    elif mtype == "MISSION_ITEM_REACHED":
        state["wp_reached"] = m["seq"]
        events.append({"severity": "info", "category": "mission", "message": f"Reached waypoint {m['seq']}"})
    elif mtype == "NAV_CONTROLLER_OUTPUT":
        state.update({"wp_dist": m["wp_dist"], "nav_bearing": m["nav_bearing"]})
    elif mtype == "DISTANCE_SENSOR":
        dist = m["current_distance"] / 100.0
        # orientation 25 = downward (rangefinder for altitude); others treated as obstacle sensors
        if m.get("orientation") == 25:
            state.update({"rangefinder_m": dist, "rangefinder_ts": now})
        elif m["min_distance"] <= m["current_distance"] <= m["max_distance"]:
            prev = state["obstacle_min_m"]
            fresh = state["obstacle_ts"] is not None and now - state["obstacle_ts"] < 0.5
            state["obstacle_min_m"] = min(dist, prev) if (fresh and prev is not None) else dist
            state["obstacle_ts"] = now
    elif mtype == "OBSTACLE_DISTANCE":
        vals = [d for d in m["distances"] if 0 < d < 65535 and m["min_distance"] <= d <= m["max_distance"]]
        if vals:
            state.update({"obstacle_min_m": min(vals) / 100.0, "obstacle_ts": now})
    elif mtype == "EKF_STATUS_REPORT":
        flags = m["flags"]
        state["ekf_flags"] = flags
        # attitude | horiz vel | vert vel | horiz pos abs | vert pos abs
        state["ekf_ok"] = (flags & 0x1F) == 0x1F and not (flags & 0x400)
    elif mtype == "VIBRATION":
        state["vibration"] = [round(m["vibration_x"], 1), round(m["vibration_y"], 1), round(m["vibration_z"], 1)]
    elif mtype == "RADIO_STATUS":
        state["rc_rssi"] = m["rssi"]
    elif mtype == "RC_CHANNELS":
        state["rc_channels"] = [m.get(f"chan{i}_raw") for i in range(1, min(m.get("chancount", 8), 16) + 1)]
        if m.get("rssi", 255) != 255:
            state["rc_rssi"] = m["rssi"]
    elif mtype == "SERVO_OUTPUT_RAW":
        state["servo"] = [m.get(f"servo{i}_raw") for i in range(1, 17) if m.get(f"servo{i}_raw") is not None]
    elif mtype == "STATUSTEXT":
        sev = SEVERITY_NAMES.get(m["severity"], "info")
        text = m["text"]
        if isinstance(text, bytes):
            text = text.decode(errors="replace")
        text = text.rstrip("\x00")
        mapped = "error" if sev in ("emergency", "alert", "critical", "error") else ("warning" if sev == "warning" else "info")
        events.append({"severity": mapped, "category": "autopilot", "message": text})
    return events


def freshness(state: dict[str, Any], now: float, heartbeat_timeout: float, stale_position: float) -> dict[str, Any]:
    """Ages and staleness flags. Stale data is reported as stale, never as current."""
    def age(key: str) -> float | None:
        ts = state.get(key)
        return None if ts is None else round(now - ts, 2)

    hb_age = age("last_heartbeat")
    pos_age = age("last_position")
    return {
        "heartbeat_age": hb_age,
        "message_age": age("last_message"),
        "position_age": pos_age,
        "attitude_age": age("last_attitude"),
        "gps_age": age("last_gps"),
        "battery_age": age("last_battery"),
        "heartbeat_ok": hb_age is not None and hb_age <= heartbeat_timeout,
        "position_valid": state.get("lat") is not None and pos_age is not None and pos_age <= stale_position,
        "position_stale": state.get("lat") is not None and (pos_age is None or pos_age > stale_position),
    }


DEFAULT_THRESHOLDS = {
    "battery_low_v": 14.0,       # operator default for 4S; set to your pack. Not a validated limit.
    "battery_critical_v": 13.6,
    "battery_low_pct": 30,
    "battery_critical_pct": 20,
    "min_satellites": 8,
    "max_hdop": 2.0,
    "obstacle_warn_m": 2.0,
    "max_alt_rel_m": 30.0,
    "fence_margin_m": 5.0,
    "mission_time_s": 900,       # 15-minute slot from the rulebook (sections 4.2.2-4.2.4)
    "mission_time_warn_s": 120,
}


def compute_warnings(state: dict[str, Any], fresh: dict[str, Any], th: dict[str, Any], link_connected: bool,
                     geo: dict[str, Any] | None = None, timer: dict[str, Any] | None = None) -> list[dict]:
    """Operator warnings. Each has a level (critical/warning/info), a code and a message."""
    w: list[dict] = []

    def add(level: str, code: str, msg: str) -> None:
        w.append({"level": level, "code": code, "message": msg})

    if not link_connected:
        add("critical", "no_link", "No MAVLink connection")
    elif state.get("last_heartbeat") is None:
        add("warning", "no_heartbeat", "Link open, waiting for vehicle heartbeat")
    elif not fresh["heartbeat_ok"]:
        add("critical", "heartbeat_lost", f"Heartbeat lost ({fresh['heartbeat_age']:.0f}s ago)")

    if state.get("last_heartbeat") is not None:
        if state.get("gps_fix") is None:
            add("warning", "no_gps_data", "No GPS data received")
        elif state["gps_fix"] < 3:
            add("critical" if state.get("armed") else "warning", "gps_no_fix", f"GPS: {state.get('gps_fix_name')}")
        else:
            sats = state.get("satellites")
            hdop = state.get("hdop")
            if sats is not None and sats < th["min_satellites"]:
                add("warning", "gps_weak", f"Weak GPS: {sats} satellites")
            if hdop is not None and hdop > th["max_hdop"]:
                add("warning", "gps_hdop", f"Weak GPS: HDOP {hdop}")
        if fresh["position_stale"]:
            add("warning", "position_stale", "Position data is stale")
        v = state.get("battery_v")
        pct = state.get("battery_pct")
        if v is not None:
            if v <= th["battery_critical_v"]:
                add("critical", "battery_critical_v", f"Battery critical {v:.2f} V")
            elif v <= th["battery_low_v"]:
                add("warning", "battery_low_v", f"Battery low {v:.2f} V")
        if pct is not None:
            if pct <= th["battery_critical_pct"]:
                add("critical", "battery_critical_pct", f"Battery critical {pct}%")
            elif pct <= th["battery_low_pct"]:
                add("warning", "battery_low_pct", f"Battery low {pct}%")
        if state.get("ekf_ok") is False:
            add("warning", "ekf", "EKF not healthy")
        alt = state.get("alt_rel")
        if alt is not None and alt > th["max_alt_rel_m"]:
            add("warning", "altitude", f"Above operator altitude limit ({alt:.1f} m > {th['max_alt_rel_m']} m)")
        obs = state.get("obstacle_min_m")
        if obs is not None and state.get("obstacle_ts") and fresh.get("message_age") is not None:
            if obs < th["obstacle_warn_m"]:
                add("critical", "obstacle", f"Obstacle {obs:.1f} m")

    if geo:
        if geo.get("inside_exclusion"):
            add("critical", "red_zone", f"Inside restricted zone: {geo['inside_exclusion']}")
        elif geo.get("near_exclusion_m") is not None and geo["near_exclusion_m"] < th["fence_margin_m"]:
            add("warning", "red_zone_near", f"{geo['near_exclusion_m']:.1f} m from a restricted zone")
        if geo.get("outside_fence"):
            add("critical", "fence_breach", "Outside geofence")
        elif geo.get("fence_margin_m") is not None and geo["fence_margin_m"] < th["fence_margin_m"]:
            add("warning", "fence_near", f"{geo['fence_margin_m']:.1f} m from geofence edge")

    if timer and timer.get("running"):
        remaining = timer.get("remaining_s", 0)
        if remaining <= 0:
            add("critical", "timer", "Mission time slot exceeded")
        elif remaining <= th["mission_time_warn_s"]:
            add("warning", "timer", f"{int(remaining)}s left in mission slot")
    return w
