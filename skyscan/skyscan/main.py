"""Entry point.

  python3 -m skyscan.main                         full Mission 2, waits for the RC start switch
  python3 -m skyscan.main --test --fc /dev/ttyACM0  QR test: start QR + destination QRs only
                                                  (no corridors, no rangefinder needed)
  python3 -m skyscan.main --kinematic --go [--test]   laptop: toy flight model + simulated sensors
  python3 -m skyscan.main --sim --go              ArduPilot SITL with simulated sensors
"""
import argparse
import logging
import os
import sys
import time

import yaml

from . import geo
from .lidar import Scan
from .mission import Abort, Mission, PilotTookOver
from .winch import Winch


class NullScanner:
    """Stand-in when no rangefinder is fitted (test mode)."""
    slow = False

    def start(self):
        pass

    def stop(self):
        pass


def setup_logging():
    d = os.path.join(os.path.dirname(__file__), "..", "logs", time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(os.path.join(d, "frames"), exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)-9s %(message)s",
                        handlers=[logging.FileHandler(os.path.join(d, "mission.log")), logging.StreamHandler(sys.stdout)])
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(os.path.dirname(__file__), "..", "config.yaml"))
    ap.add_argument("--sim", action="store_true", help="SITL + simulated camera and rangefinder")
    ap.add_argument("--kinematic", action="store_true", help="no SITL: built-in toy flight model + simulated sensors")
    ap.add_argument("--test", action="store_true", help="QR test mode: start QR + destination QRs, no corridors")
    ap.add_argument("--fc", help="override connection.fc, e.g. /dev/ttyACM0 for USB")
    ap.add_argument("--go", action="store_true", help="start immediately, no RC switch")
    ap.add_argument("--config-geometry", action="store_true",
                    help="testing: ignore the FC's waypoints and fence, use config.yaml geometry (matches the simulator's world)")
    ap.add_argument("--from-zone", action="store_true",
                    help="restart from the delivery-zone start point using the stored start-QR target")
    args = ap.parse_args()
    if args.kinematic:
        args.sim = True

    logdir = setup_logging()
    log = logging.getLogger("main")
    with open(args.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    if args.kinematic:
        from .fakefc import FakeFC
        fc = FakeFC()
    else:
        from .mav import FC
        url = args.fc or (cfg["connection"]["sim_fc"] if args.sim else cfg["connection"]["fc"])
        fc = FC(url, cfg["connection"]["baud"])
    fc.start()
    while not fc.gps_ok():
        log.info("waiting for GPS 3D fix")
        time.sleep(1)
    time.sleep(2)
    fc.home = fc.latlon
    log.info("take-off point %.7f %.7f", *fc.home)

    scan = Scan()
    pose = lambda: (*fc.ne(), fc.yaw)
    if args.sim:
        from .sim import SimPerception, SimScanner, World
        world = World(cfg, fc.home)
        fwd = geo.body_to_ne(cfg["mission"]["qr_forward_m"], 0, fc.yaw)
        world.start_qr.update(n=fwd[0], e=fwd[1])
        if args.test:                                       # small test field ahead of the drone
            world.qrs = []
            for q in cfg["sim"]["test_qrs"]:
                dn, de = geo.body_to_ne(q["fwd_right"][0], q["fwd_right"][1], fc.yaw)
                world.qrs.append({"text": q["text"], "n": dn, "e": de})
            world.red = []
        per = SimPerception(world, fc, cfg)
        scanner = NullScanner() if args.test else SimScanner(world, pose, scan, cfg["servo"]["sweep_deg"], cfg["servo"]["step_deg"])
    else:
        from .camera import RTSPCamera, SiyiGimbal
        from .perception import RealPerception
        gimbal = SiyiGimbal(cfg["camera"]["gimbal_ip"], cfg["camera"]["gimbal_port"])
        if not gimbal.ensure_1080p():                     # set before opening the stream
            log.warning("camera stream is not 1080p - QR reading from 10 m will be weaker")
        cam = RTSPCamera(cfg["camera"]["rtsp"])
        per = RealPerception(cam, gimbal, fc, cfg, frame_dir=os.path.join(logdir, "frames"))
        if args.test:
            scanner = NullScanner()
        else:
            from .lidar import LgpioServo, ServoScanner, TFminiS
            l, s = cfg["lidar"], cfg["servo"]
            tf = TFminiS(l["port"], l["baud"], l["frame_rate_hz"], l["min_strength"], l["max_range"])
            servo = LgpioServo(s["gpio"], s["pulse_min_us"], s["pulse_max_us"], s["trim_deg"], s["invert"])
            scanner = ServoScanner(tf, servo, pose, scan, s["sweep_deg"], s["step_deg"], s["settle_s"], s["dwell_s"],
                                   s["slow_settle_s"])
        t0 = time.time()
        while time.time() - t0 < 10 and cam.latest()[0] is None:
            time.sleep(0.2)
        if cam.latest()[0] is None:
            fc.say("camera stream missing", 3)
            log.error("no camera frames - fix before flying")
            return 1

    winch = Winch(fc, cfg["winch"])
    mission = Mission(fc, per, scanner, scan, winch, cfg)
    mission.config_geometry = args.config_geometry
    try:
        if args.test:
            mission.run_test(go_now=args.go)
        else:
            mission.run(go_now=args.go, from_zone=args.from_zone)
        log.info("mission complete")
    except PilotTookOver as e:
        log.warning("pilot took over (%s) - script stopped, no more commands", e)
    except Abort as e:
        fc.say(f"ABORT: {e} - RTL", 2)
        winch.stop()
        fc.set_mode("RTL")
    except Exception:
        log.exception("unexpected error")
        fc.say("PI ERROR - RTL", 2)
        winch.stop()
        fc.set_mode("RTL")
    finally:
        try:
            scanner.stop()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
