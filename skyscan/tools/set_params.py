"""Write a list of FC parameters and read each back to confirm.
Run: python3 tools/set_params.py /dev/ttyACM0 NAME=VALUE [NAME=VALUE ...]"""
import sys
import time

sys.path.insert(0, __file__.rsplit("tools", 1)[0])
from skyscan.mav import FC, ML  # noqa: E402

fc = FC(sys.argv[1])
fc.start(timeout=15)
time.sleep(1)


def read(name):
    for _ in range(3):
        with fc._lock:
            fc._st.pop("PARAM_VALUE", None)
        fc.m.mav.param_request_read_send(fc.m.target_system, fc.m.target_component, name.encode(), -1)
        t0 = time.time()
        while time.time() - t0 < 1.5:
            p = fc.get("PARAM_VALUE")
            if p is not None and p.param_id.rstrip("\x00") == name:
                return p.param_value
            time.sleep(0.05)
    return None


if fc.armed:
    sys.exit("FC is armed - not changing parameters")
for item in sys.argv[2:]:
    name, val = item.split("=")
    before = read(name)
    fc.m.mav.param_set_send(fc.m.target_system, fc.m.target_component, name.encode(), float(val),
                            ML.MAV_PARAM_TYPE_REAL32)
    time.sleep(0.4)
    after = read(name)
    ok = after is not None and abs(after - float(val)) < 1e-3
    print(f"{name:16s} {before!s:>8} -> {after!s:>8}   {'OK' if ok else 'FAILED'}")
fc.say("params updated by Pi")
fc.stop()
