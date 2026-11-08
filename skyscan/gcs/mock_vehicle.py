"""A pretend ArduCopter for testing the Field Setup app without a drone or Mission Planner.
It answers heartbeats, sends GPS/battery, stores parameters, and speaks the mission/fence protocol.
Run:  python gcs/mock_vehicle.py      then connect the app to  udpout:127.0.0.1:14561"""
import os
import random
import time

os.environ.setdefault("MAVLINK20", "1")
from pymavlink import mavutil  # noqa: E402

ML = mavutil.mavlink
m = mavutil.mavlink_connection("udpin:127.0.0.1:14561", source_system=1, source_component=1)
params = {"FLTMODE1": 5, "FLTMODE4": 13, "FLTMODE6": 3, "FS_GCS_ENABLE": 0, "FENCE_ENABLE": 1, "FENCE_TYPE": 7,
          "FENCE_ACTION": 3, "FENCE_ALT_MAX": 120, "FENCE_RADIUS": 300, "RTL_ALT": 1000, "BATT_LOW_VOLT": 13.0,
          "BATT_CRT_VOLT": 12.8, "BATT_FS_LOW_ACT": 2, "BATT_FS_CRT_ACT": 1, "FS_THR_ENABLE": 1, "SERVO9_FUNCTION": 0}
store = {0: [], 1: []}                       # mission_type -> list of (x, y, z, command, p1)
upload = None                                # (mtype, count, received dict)
lat0, lon0 = 12.9594141, 80.1992630
last = 0.0
print("mock vehicle on udp 14561")
while True:
    now = time.time()
    if now - last > 0.2:
        last = now
        m.mav.heartbeat_send(ML.MAV_TYPE_QUADROTOR, ML.MAV_AUTOPILOT_ARDUPILOTMEGA, 89, 5, ML.MAV_STATE_STANDBY)
        j = lambda: random.gauss(0, 0.000004)
        m.mav.global_position_int_send(int(now * 1000) % 2**32, int((lat0 + j()) * 1e7), int((lon0 + j()) * 1e7), 0, 0, 0, 0, 0, 16100)
        m.mav.gps_raw_int_send(int(now * 1e6), 3, int(lat0 * 1e7), int(lon0 * 1e7), 0, 85, 120, 0, 0, 14)
        m.mav.sys_status_send(0, 0, 0, 0, 15800, -1, -1, 0, 0, 0, 0, 0, 0)
    try:
        msg = m.recv_match(blocking=True, timeout=0.05)
    except ConnectionResetError:              # Windows: the app restarted, keep going
        continue
    if msg is None:
        continue
    t = msg.get_type()
    if t == "PARAM_REQUEST_READ":
        n = msg.param_id.rstrip("\x00")
        if n in params:
            m.mav.param_value_send(n.encode(), float(params[n]), ML.MAV_PARAM_TYPE_REAL32, len(params), 0)
    elif t == "PARAM_SET":
        n = msg.param_id.rstrip("\x00")
        params[n] = msg.param_value
        m.mav.param_value_send(n.encode(), float(params[n]), ML.MAV_PARAM_TYPE_REAL32, len(params), 0)
        print("param", n, "=", msg.param_value)
    elif t == "MISSION_REQUEST_LIST":
        items = store.get(msg.mission_type, [])
        n = len(items) + (1 if msg.mission_type == 0 else 0)
        m.mav.mission_count_send(255, 200, n, msg.mission_type)
    elif t == "MISSION_REQUEST_INT":
        mt = msg.mission_type
        items = ([(int(lat0 * 1e7), int(lon0 * 1e7), 0, 16, 0)] if mt == 0 else []) + store.get(mt, [])
        x, y, z, c, p1 = items[msg.seq]
        m.mav.mission_item_int_send(255, 200, msg.seq, 3, c, 0, 1, p1, 0, 0, 0, x, y, z, mt)
    elif t == "MISSION_COUNT":
        upload = (msg.mission_type, msg.count, {})
        if msg.count == 0:
            store[msg.mission_type] = []
            m.mav.mission_ack_send(255, 200, ML.MAV_MISSION_ACCEPTED, msg.mission_type)
        else:
            m.mav.mission_request_int_send(255, 200, 0, msg.mission_type)
    elif t == "MISSION_ITEM_INT" and upload:
        mt, cnt, got = upload
        got[msg.seq] = (msg.x, msg.y, msg.z, msg.command, msg.param1)
        if len(got) < cnt:
            m.mav.mission_request_int_send(255, 200, len(got), mt)
        else:
            seqs = [got[i] for i in range(cnt)]
            store[mt] = seqs[1:] if mt == 0 else seqs   # seq 0 = home on the mission list
            m.mav.mission_ack_send(255, 200, ML.MAV_MISSION_ACCEPTED, mt)
            print("stored", cnt, "items of type", mt)
            upload = None
