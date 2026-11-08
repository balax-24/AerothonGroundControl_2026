"""Read-only: compare the FC's parameters with the values in the README. Changes nothing.
Run: python3 tools/check_params.py [/dev/ttyACM0]"""
import sys
import time

import yaml

sys.path.insert(0, __file__.rsplit("tools", 1)[0])
from skyscan.mav import FC  # noqa: E402

WANT = {  # name: (recommended, why)
    "FRAME_CLASS": (1, "quad"), "FRAME_TYPE": (1, "X"),
    "GPS_TYPE": ((1, 9), "1 = auto (serial GPS), 9 = DroneCAN"), "CAN_P1_DRIVER": (1, "CAN bus for GPS"),
    "BATT_MONITOR": ((4, 8), "4 = analog PM, 8 = DroneCAN PM"), "BATT_CAPACITY": (5200, "4S 5200 mAh"),
    "BATT_LOW_VOLT": (14.0, "low battery level"), "BATT_FS_LOW_ACT": (2, "RTL on low battery"),
    "BATT_CRT_VOLT": (13.6, "critical level"), "BATT_FS_CRT_ACT": (1, "land on critical"),
    "FS_THR_ENABLE": (1, "RTL on RC loss"), "FS_GCS_ENABLE": (1, "RTL on telemetry loss"),
    "FENCE_ENABLE": (1, "geofence on"), "FENCE_TYPE": (7, "alt + circle + polygon"), "FENCE_ACTION": ((1, 3), "1 = RTL, 3 = SmartRTL/RTL"),
    "FENCE_ALT_MAX": (15, "ceiling"), "RTL_ALT": (1200, "12 m return height"),
    "WPNAV_SPEED": (250, "GUIDED move speed cm/s"), "LAND_SPEED": (50, "cm/s"),
    "SERVO9_FUNCTION": (0, "payload servo via DO_SET_SERVO"), "LOG_DISARMED": (0, ""),
    "SERIAL2_PROTOCOL": (2, "Pi on TELEM2 (later)"), "SERIAL2_BAUD": (921, "Pi on TELEM2 (later)"),
    "FLTMODE_CH": (5, "mode switch channel"),
}
SHOW = ["FLTMODE1", "FLTMODE2", "FLTMODE3", "FLTMODE4", "FLTMODE5", "FLTMODE6", "SERIAL1_PROTOCOL", "SERIAL1_BAUD",
        "BATT_VOLT_PIN", "BATT_CURR_PIN", "BATT_VOLT_MULT", "BATT_AMP_PERVLT", "ARMING_CHECK"]
MODES = {0: "Stabilize", 2: "AltHold", 3: "Auto", 4: "Guided", 5: "Loiter", 6: "RTL", 9: "Land", 16: "PosHold"}

cfg = yaml.safe_load(open(__file__.rsplit("tools", 1)[0] + "config.yaml", encoding="utf-8"))
fc = FC(sys.argv[1] if len(sys.argv) > 1 else cfg["connection"]["fc"], cfg["connection"]["baud"])
fc.start(timeout=15)


def read(name):
    for _ in range(3):
        fc.m.mav.param_request_read_send(fc.m.target_system, fc.m.target_component, name.encode(), -1)
        t0 = time.time()
        while time.time() - t0 < 1.5:
            p = fc.get("PARAM_VALUE")
            if p is not None and p.param_id.rstrip("\x00") == name:
                with fc._lock:
                    fc._st.pop("PARAM_VALUE", None)
                return p.param_value
            time.sleep(0.05)
    return None


print(f"{'parameter':18s} {'now':>9s} {'want':>7s}")
for k, (want, why) in WANT.items():
    v = read(k)
    wants = want if isinstance(want, tuple) else (want,)
    ok = v is not None and any(abs(v - w) < 1e-3 for w in wants)
    vs = "?" if v is None else (f"{v:g}")
    print(f"{k:18s} {vs:>9s} {'/'.join(f'{w:g}' for w in wants):>7s}  {'ok' if ok else '<-- ' + why}")
print()
for k in SHOW:
    v = read(k)
    extra = f"  ({MODES.get(int(v), '?')})" if v is not None and k.startswith("FLTMODE") and k != "FLTMODE_CH" else ""
    print(f"{k:18s} {'?' if v is None else f'{v:g}':>9s}{extra}")
fc.stop()
