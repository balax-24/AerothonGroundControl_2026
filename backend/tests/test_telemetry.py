"""Telemetry parsing, staleness and warnings (pure functions, no hardware)."""
import math

from gcs.telemetry import DEFAULT_THRESHOLDS, apply_message, compute_warnings, empty_state, freshness

HB = dict(type=2, autopilot=3, base_mode=0x81 | 0x40, custom_mode=5, system_status=4, mavlink_version=3)


def test_heartbeat_sets_mode_armed_and_events():
    st = empty_state()
    ev = apply_message(st, "HEARTBEAT", HB, 1, 1, now=100.0)
    assert st["sysid"] == 1 and st["mode"] == "LOITER" and st["armed"] is True
    assert ev == []  # first heartbeat: no "change" events
    ev = apply_message(st, "HEARTBEAT", dict(HB, base_mode=0x01, custom_mode=6), 1, 1, now=101.0)
    msgs = [e["message"] for e in ev]
    assert "DISARMED" in msgs and any("LOITER -> RTL" in m for m in msgs)


def test_gcs_and_gimbal_heartbeats_are_not_the_vehicle():
    st = empty_state()
    apply_message(st, "HEARTBEAT", dict(HB, type=6, autopilot=8), 255, 190, now=1)  # another GCS
    apply_message(st, "HEARTBEAT", dict(HB, type=26), 1, 154, now=1)  # gimbal
    assert st["sysid"] is None and st["last_heartbeat"] is None


def test_other_system_ids_are_ignored_after_lock():
    st = empty_state()
    apply_message(st, "HEARTBEAT", HB, 1, 1, now=1)
    apply_message(st, "VFR_HUD", dict(airspeed=0, groundspeed=9, heading=10, throttle=1, alt=1, climb=0), 2, 1, now=2)
    assert st["groundspeed"] is None


def test_global_position_zero_is_not_a_location():
    st = empty_state()
    apply_message(st, "HEARTBEAT", HB, 1, 1, now=1)
    apply_message(st, "GLOBAL_POSITION_INT", dict(time_boot_ms=1, lat=0, lon=0, alt=0, relative_alt=0, vx=0, vy=0, vz=0, hdg=65535), 1, 1, now=2)
    assert st["lat"] is None and st["last_position"] is None
    apply_message(st, "GLOBAL_POSITION_INT", dict(time_boot_ms=1, lat=129716000, lon=775946000, alt=920500, relative_alt=12340,
                                                  vx=0, vy=0, vz=0, hdg=9000), 1, 1, now=3)
    assert math.isclose(st["lat"], 12.9716) and st["alt_rel"] == 12.34 and st["alt_msl"] == 920.5 and st["heading"] == 90


def test_sys_status_unknown_values_are_none():
    st = empty_state()
    apply_message(st, "HEARTBEAT", HB, 1, 1, now=1)
    apply_message(st, "SYS_STATUS", dict(voltage_battery=65535, current_battery=-1, battery_remaining=-1, load=500, drop_rate_comm=0,
                                         onboard_control_sensors_present=0, onboard_control_sensors_enabled=0,
                                         onboard_control_sensors_health=0), 1, 1, now=2)
    assert st["battery_v"] is None and st["battery_a"] is None and st["battery_pct"] is None


def test_gps_and_statustext():
    st = empty_state()
    apply_message(st, "HEARTBEAT", HB, 1, 1, now=1)
    apply_message(st, "GPS_RAW_INT", dict(fix_type=1, satellites_visible=255, eph=65535, alt=0), 1, 1, now=2)
    assert st["gps_fix_name"] == "No fix" and st["satellites"] is None and st["hdop"] is None
    ev = apply_message(st, "STATUSTEXT", dict(severity=2, text="PreArm: GPS 1: Bad fix\x00\x00"), 1, 1, now=3)
    assert ev[0]["severity"] == "error" and ev[0]["message"] == "PreArm: GPS 1: Bad fix"


def test_freshness_marks_stale_data():
    st = empty_state()
    apply_message(st, "HEARTBEAT", HB, 1, 1, now=100)
    apply_message(st, "GLOBAL_POSITION_INT", dict(time_boot_ms=1, lat=129716000, lon=775946000, alt=0, relative_alt=0, vx=0, vy=0, vz=0, hdg=0), 1, 1, now=100)
    f = freshness(st, 101, 3, 3)
    assert f["heartbeat_ok"] and f["position_valid"] and not f["position_stale"]
    f = freshness(st, 110, 3, 3)
    assert not f["heartbeat_ok"] and not f["position_valid"] and f["position_stale"]


def test_warnings_heartbeat_gps_battery():
    st = empty_state()
    th = dict(DEFAULT_THRESHOLDS)
    assert compute_warnings(st, freshness(st, 0, 3, 3), th, link_connected=False)[0]["code"] == "no_link"
    apply_message(st, "HEARTBEAT", HB, 1, 1, now=100)
    apply_message(st, "GPS_RAW_INT", dict(fix_type=3, satellites_visible=5, eph=300, alt=0), 1, 1, now=100)
    apply_message(st, "SYS_STATUS", dict(voltage_battery=13500, current_battery=1000, battery_remaining=15, load=0, drop_rate_comm=0,
                                         onboard_control_sensors_present=0, onboard_control_sensors_enabled=0,
                                         onboard_control_sensors_health=0), 1, 1, now=100)
    codes = {w["code"] for w in compute_warnings(st, freshness(st, 100.5, 3, 3), th, True)}
    assert {"gps_weak", "gps_hdop", "battery_critical_v", "battery_critical_pct"} <= codes
    codes = {w["code"] for w in compute_warnings(st, freshness(st, 110, 3, 3), th, True)}
    assert "heartbeat_lost" in codes


def test_warnings_geo_and_timer():
    st = empty_state()
    apply_message(st, "HEARTBEAT", HB, 1, 1, now=1)
    w = compute_warnings(st, freshness(st, 1, 3, 3), DEFAULT_THRESHOLDS, True,
                         geo={"inside_exclusion": "R1", "outside_fence": True, "near_exclusion_m": 0, "fence_margin_m": 0},
                         timer={"running": True, "remaining_s": 60})
    codes = {x["code"] for x in w}
    assert {"red_zone", "fence_breach", "timer"} <= codes
