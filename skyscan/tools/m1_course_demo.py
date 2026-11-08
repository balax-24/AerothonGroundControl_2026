"""Mission 1 (manual) course demo on Mission Planner's simulator.

    python tools/m1_course_demo.py [--fc tcp:127.0.0.1:5762]

Mission 1 is flown by the pilot, so there is no autonomy to test. This flies the simulated drone
along the practice course from the organisers' handout (25 Oct), at each obstacle's real height,
so the team can see the line, the heights and the timing on Mission Planner's map before
practising it by hand. The course runs straight ahead of the drone's heading at start-up.

Course (metres ahead / left of the take-off point, height above ground):
  air gate (4 ft circle on 2 ft legs, centre 1.2 m) -> around the 10 x 10 ft red zone ->
  open tunnel (3 x 4 x 4 ft frames, 0.6 m) -> hover over the observation podium (3.5 m) ->
  2 hexagon gates (4 ft on 2 ft legs, 1.2 m) -> air-gate chicane (4 ft wide on 1 ft legs, 1.05 m)
  -> descend to the 1 m bullseye -> return lap at 3 m -> land on the take-off pad.
Positions are examples (same as WHERE_EACH_BANNER_GOES.pdf); the organisers set the real layout.
"""
import argparse
import math
import time

from pymavlink import mavutil

COURSE = [  # (ahead m, left m, height m, label, hover s)
    (2.3, 0.0, 1.22, "lining up with the air gate", 1.0),
    (5.6, 0.0, 1.22, "through the air gate (4 ft circle)", 0),
    (7.2, -2.8, 1.3, "keeping clear of the red zone", 0),
    (11.8, -2.8, 1.3, "past the red zone (10 x 10 ft)", 0),
    (12.6, 0.0, 0.65, "lining up with the open tunnel", 1.0),
    (17.4, 0.0, 0.65, "through the open tunnel (3 frames, 4 x 4 ft)", 0),
    (21.5, 2.5, 3.5, "observation podium - pilot reports what is on it", 5.0),
    (25.5, -1.5, 1.22, "lining up with hexagon gate 1", 0.5),
    (28.5, -1.5, 1.22, "through hexagon gate 1", 0),
    (30.0, 1.5, 1.22, "lining up with hexagon gate 2", 0),
    (32.0, 1.5, 1.22, "through hexagon gate 2", 0),
    (35.0, -1.4, 1.06, "chicane gate 1 (4 ft wide)", 0),
    (38.0, 1.4, 1.06, "chicane gate 2", 0),
    (41.0, -1.4, 1.06, "chicane gate 3", 0),
    (47.0, 0.0, 1.5, "over the bullseye", 1.0),
    (47.0, 0.0, 0.35, "payload at ground zero (1 m bullseye)", 2.0),
    (47.0, 0.0, 3.0, "climbing out for the return lap", 0),
    (47.0, -7.0, 3.0, "return lap", 0),
    (0.0, -7.0, 3.0, "return lap", 0),
    (0.0, 0.0, 3.0, "over the take-off pad", 0),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fc", default="tcp:127.0.0.1:5762")
    a = ap.parse_args()
    m = mavutil.mavlink_connection(a.fc)
    while True:                                   # the vehicle's heartbeat, not Mission Planner's own
        hb = m.recv_match(type="HEARTBEAT", blocking=True, timeout=15)
        if hb is None:
            raise SystemExit("no heartbeat - is Mission Planner's simulator running?")
        if hb.type != mavutil.mavlink.MAV_TYPE_GCS:
            m.target_system, m.target_component = hb.get_srcSystem(), hb.get_srcComponent()
            break
    say = lambda t: (print(t), m.mav.statustext_send(6, ("M1: " + t)[:50].encode()))

    def state():
        hb = None
        while hb is None:
            msg = m.recv_match(type="HEARTBEAT", blocking=True, timeout=5)
            if msg and msg.get_srcSystem() == m.target_system and msg.get_srcComponent() == 1:
                hb = msg
        return hb

    if state().base_mode & 128:
        raise SystemExit("the simulated drone is armed / flying - land and disarm it first")
    att = m.recv_match(type="ATTITUDE", blocking=True, timeout=5)
    yaw = att.yaw if att else 0.0
    lp = m.recv_match(type="LOCAL_POSITION_NED", blocking=True, timeout=5)
    n0, e0 = (lp.x, lp.y) if lp else (0.0, 0.0)
    c, s = math.cos(yaw), math.sin(yaw)
    ne = lambda f, l: (n0 + f * c + l * s, e0 + f * s - l * c)     # ahead / left -> north / east

    m.set_mode(m.mode_mapping()["GUIDED"])
    time.sleep(1)
    m.arducopter_arm()
    m.motors_armed_wait()
    say("Mission 1 course demo - take-off")
    m.mav.command_long_send(m.target_system, m.target_component, mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, 0, 1.22)
    time.sleep(6)

    def goto(n, e, h, label, hover):
        say(label)
        t0 = time.time()
        while time.time() - t0 < 25:
            m.mav.set_position_target_local_ned_send(0, m.target_system, m.target_component,
                                                     mavutil.mavlink.MAV_FRAME_LOCAL_NED, 0b0000101111111000,
                                                     n, e, -h, 0, 0, 0, 0, 0, 0, yaw, 0)
            p = m.recv_match(type="LOCAL_POSITION_NED", blocking=True, timeout=1)
            if p and math.hypot(p.x - n, p.y - e) < 0.4 and abs(-p.z - h) < 0.3:
                break
            time.sleep(0.1)
        if hover:
            time.sleep(hover)

    t_start = time.time()
    for f, l, h, label, hover in COURSE:
        goto(*ne(f, l), h, label, hover)
    say("landing on the take-off pad")
    m.set_mode(m.mode_mapping()["LAND"])
    while state().base_mode & 128:
        time.sleep(0.5)
    say("Mission 1 course demo done (shows the line and heights, not a lap time)")


if __name__ == "__main__":
    main()
