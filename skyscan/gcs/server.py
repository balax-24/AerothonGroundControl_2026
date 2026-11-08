"""SkyScan Field Setup — a small web app next to Mission Planner.

It talks MAVLink to the drone through Mission Planner's "MAVLink Mirror" (Ctrl+F in Mission Planner),
so it uses the same T12 telemetry link Mission Planner already has. From the browser you enter only
what each mission needs; this backend writes it to the flight controller:
  * geofence polygon (both missions)
  * WP1-4 corridor points (+ optional delivery-zone corners) for Mission 2 (the Pi reads them from the FC)
  * a parameter preset per mission (flight modes, failsafes, fence limits, payload servo)

Run on the laptop:   python gcs/server.py            then open  http://localhost:8765
"""
import json
import math
import os
import queue
import statistics
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("MAVLINK20", "1")
from pymavlink import mavutil  # noqa: E402

ML = mavutil.mavlink
HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "field_profile.json")
EXPORTS = os.path.join(HERE, "exports")
PORT = 8765


class Link:
    """One MAVLink connection with a telemetry cache and queues for the mission/param protocols."""

    def __init__(self):
        self.m = None
        self.url = None
        self.err = None
        self.st = {}
        self.mode = "—"
        self.armed = False
        self.last_hb = 0.0
        self.q = queue.Queue()
        self.lock = threading.Lock()
        self.busy = threading.Lock()          # one upload/download at a time
        self.run = False
        self.pos_log = []                     # (t, lat, lon) for averaging

    # ---------- connection ----------
    def connect(self, url):
        _NAMES.clear()                      # a different FC may run different firmware
        self.close()
        self.err = None
        try:
            self.m = mavutil.mavlink_connection(url, source_system=255, source_component=200, autoreconnect=True)
        except Exception as e:                # bad URL / port in use
            self.err = str(e)
            self.m = None
            return False
        self.url = url
        self.run = True
        threading.Thread(target=self._rx, daemon=True).start()
        threading.Thread(target=self._hb, daemon=True).start()
        return True

    def close(self):
        self.run = False
        if self.m:
            try:
                self.m.close()
            except Exception:
                pass
        self.m = None
        self.last_hb = 0.0

    def _hb(self):
        while self.run and self.m:
            try:
                self.m.mav.heartbeat_send(ML.MAV_TYPE_GCS, ML.MAV_AUTOPILOT_INVALID, 0, 0, ML.MAV_STATE_ACTIVE)
            except Exception:
                pass
            time.sleep(1.0)

    def _rx(self):
        asked = False
        while self.run and self.m:
            try:
                msg = self.m.recv_match(blocking=True, timeout=0.5)
            except Exception as e:
                self.err = str(e)
                time.sleep(0.5)
                continue
            if msg is None:
                continue
            t = msg.get_type()
            if t == "BAD_DATA":
                continue
            if t == "HEARTBEAT" and msg.get_srcComponent() == 1 and msg.type != ML.MAV_TYPE_GCS:
                self.mode = mavutil.mode_string_v10(msg)
                self.armed = bool(msg.base_mode & ML.MAV_MODE_FLAG_SAFETY_ARMED)
                self.last_hb = time.time()
                self.err = None                   # link is fine again
                if not asked:                 # ask for the telemetry we show
                    asked = True
                    for mid, hz in ((ML.MAVLINK_MSG_ID_GLOBAL_POSITION_INT, 5), (ML.MAVLINK_MSG_ID_GPS_RAW_INT, 2),
                                    (ML.MAVLINK_MSG_ID_SYS_STATUS, 1)):
                        self.cmd(ML.MAV_CMD_SET_MESSAGE_INTERVAL, mid, 1e6 / hz)
            if t in ("MISSION_COUNT", "MISSION_ITEM_INT", "MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK",
                     "PARAM_VALUE"):
                self.q.put(msg)
            if t == "GLOBAL_POSITION_INT":
                self.pos_log.append((time.time(), msg.lat / 1e7, msg.lon / 1e7))
                if len(self.pos_log) > 600:
                    del self.pos_log[:100]
            with self.lock:
                self.st[t] = (time.time(), msg)

    def get(self, name):
        with self.lock:
            v = self.st.get(name)
        return v[1] if v else None

    def ok(self):
        return self.m is not None and time.time() - self.last_hb < 3.0

    def cmd(self, c, p1=0, p2=0, p3=0, p4=0, p5=0, p6=0, p7=0):
        self.m.mav.command_long_send(self.m.target_system or 1, 1, c, 0, p1, p2, p3, p4, p5, p6, p7)

    def status(self):
        g, gps, s = self.get("GLOBAL_POSITION_INT"), self.get("GPS_RAW_INT"), self.get("SYS_STATUS")
        return {
            "connected": self.ok(), "url": self.url, "error": self.err, "mode": self.mode, "armed": self.armed,
            "lat": g.lat / 1e7 if g else None, "lon": g.lon / 1e7 if g else None,
            "alt": g.relative_alt / 1000.0 if g else None, "heading": g.hdg / 100.0 if g and g.hdg != 65535 else None,
            "fix": gps.fix_type if gps else None, "sats": gps.satellites_visible if gps else None,
            "hdop": gps.eph / 100.0 if gps and gps.eph != 65535 else None,
            "batt": s.voltage_battery / 1000.0 if s and s.voltage_battery != 65535 else None,
        }

    # ---------- protocol helpers ----------
    def _drain(self):
        while not self.q.empty():
            self.q.get_nowait()

    def _wait(self, types, timeout, pred=lambda m: True):
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                m = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            if m.get_type() in types and pred(m):
                return m
        return None

    def record(self, seconds):
        t0 = time.time()
        time.sleep(seconds)
        pts = [(la, lo) for t, la, lo in list(self.pos_log) if t >= t0]
        if not pts:
            return None
        lat, lon = statistics.mean(p[0] for p in pts), statistics.mean(p[1] for p in pts)
        spread = max(math.hypot((p[0] - lat) * 111320, (p[1] - lon) * 111320 * math.cos(math.radians(lat))) for p in pts)
        return {"lat": round(lat, 7), "lon": round(lon, 7), "samples": len(pts), "spread_m": round(spread, 2)}

    def download(self, mtype):
        ts = self.m.target_system or 1
        self._drain()
        cnt = None
        for _ in range(3):
            self.m.mav.mission_request_list_send(ts, 1, mtype)
            cnt = self._wait(("MISSION_COUNT",), 2.0, lambda m: getattr(m, "mission_type", 0) == mtype)
            if cnt:
                break
        if cnt is None:
            raise RuntimeError("no reply to mission request (is MAVLink Mirror write access on?)")
        items = []
        for seq in range(cnt.count):
            it = None
            for _ in range(3):
                self.m.mav.mission_request_int_send(ts, 1, seq, mtype)
                it = self._wait(("MISSION_ITEM_INT",), 2.0, lambda m: m.seq == seq and getattr(m, "mission_type", 0) == mtype)
                if it:
                    break
            if it is None:
                raise RuntimeError(f"item {seq} not received")
            items.append(it)
        self.m.mav.mission_ack_send(ts, 1, ML.MAV_MISSION_ACCEPTED, mtype)
        return items

    def upload(self, items, mtype):
        """items: list of dicts (frame, command, p1..p4, lat, lon, alt). Standard MAVLink upload handshake."""
        ts = self.m.target_system or 1
        self._drain()
        self.m.mav.mission_count_send(ts, 1, len(items), mtype)
        sent, t_last = set(), time.time()
        while time.time() - t_last < 4.0:
            r = self._wait(("MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK"), 0.5,
                           lambda m: getattr(m, "mission_type", 0) == mtype)
            if r is None:
                if not sent:                       # nothing yet: repeat the count once a second
                    self.m.mav.mission_count_send(ts, 1, len(items), mtype)
                continue
            t_last = time.time()
            if r.get_type() == "MISSION_ACK":
                if r.type == ML.MAV_MISSION_ACCEPTED:
                    return True
                raise RuntimeError(f"rejected by FC (MAV_MISSION_RESULT {r.type})")
            it = items[r.seq]
            self.m.mav.mission_item_int_send(ts, 1, r.seq, it["frame"], it["command"], 0, 1,
                                             it.get("p1", 0), it.get("p2", 0), it.get("p3", 0), it.get("p4", 0),
                                             int(round(it["lat"] * 1e7)), int(round(it["lon"] * 1e7)),
                                             float(it.get("alt", 0)), mtype)
            sent.add(r.seq)
        raise RuntimeError("upload timed out")

    def param_get(self, name):
        for _ in range(3):
            self.m.mav.param_request_read_send(self.m.target_system or 1, 1, name.encode(), -1)
            r = self._wait(("PARAM_VALUE",), 1.5, lambda m: m.param_id.rstrip("\x00") == name)
            if r:
                return r.param_value
        return None

    def param_set(self, name, value):
        for _ in range(3):
            self.m.mav.param_set_send(self.m.target_system or 1, 1, name.encode(), float(value), ML.MAV_PARAM_TYPE_REAL32)
            r = self._wait(("PARAM_VALUE",), 1.5, lambda m: m.param_id.rstrip("\x00") == name)
            if r is not None:
                return r.param_value
        return None


LINK = Link()


# ---------- building what goes to the FC ----------
def fence_items(points):
    n = len(points)
    return [{"frame": ML.MAV_FRAME_GLOBAL, "command": ML.MAV_CMD_NAV_FENCE_POLYGON_VERTEX_INCLUSION,
             "p1": n, "lat": p["lat"], "lon": p["lon"], "alt": 0} for p in points]


def mission_items(home, points, alt):
    """Seq 0 is the home slot (ArduPilot overwrites it). WP1.. are data for the Pi, never flown in AUTO."""
    items = [{"frame": ML.MAV_FRAME_GLOBAL, "command": ML.MAV_CMD_NAV_WAYPOINT, "lat": home["lat"], "lon": home["lon"], "alt": 0}]
    for p in points:
        items.append({"frame": ML.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, "command": ML.MAV_CMD_NAV_WAYPOINT,
                      "lat": p["lat"], "lon": p["lon"], "alt": alt})
    return items


def export_files(data):
    """Mission Planner files as a backup: QGC WPL 110 waypoints, and the fence as .waypoints + .poly."""
    os.makedirs(EXPORTS, exist_ok=True)
    tag = f"mission{data['mission']}_{time.strftime('%Y%m%d_%H%M')}"
    out = {}
    fence = data.get("fence") or []
    if fence:
        lines = ["QGC WPL 110"]
        for i, p in enumerate(fence):
            lines.append(f"{i}\t0\t0\t5001\t{len(fence)}\t0\t0\t0\t{p['lat']:.7f}\t{p['lon']:.7f}\t0\t1")
        out[f"{tag}_fence.waypoints"] = "\n".join(lines) + "\n"
        out[f"{tag}_fence.poly"] = "#saved by SkyScan Field Setup\n" + "".join(f"{p['lat']:.7f} {p['lon']:.7f}\n" for p in fence + fence[:1])
    wps = data.get("waypoints") or []
    if wps:
        home = data.get("home") or wps[0]
        lines = ["QGC WPL 110", f"0\t1\t0\t16\t0\t0\t0\t0\t{home['lat']:.7f}\t{home['lon']:.7f}\t0\t1"]
        for i, p in enumerate(wps, start=1):
            lines.append(f"{i}\t0\t3\t16\t0\t0\t0\t0\t{p['lat']:.7f}\t{p['lon']:.7f}\t{data.get('wp_alt', 5)}\t1")
        out[f"{tag}_corridor_points.waypoints"] = "\n".join(lines) + "\n"
    for name, text in out.items():
        with open(os.path.join(EXPORTS, name), "w", encoding="utf-8") as f:
            f.write(text)
    return sorted(out)


# Parameters renamed in newer ArduCopter (4.7 changed several to SI units). The app always uses the 4.3.5 names,
# which the drone runs; Mission Planner's built-in SITL is 4.7, so there we fall back to the new name.
RENAMED = {"RTL_ALT": ("RTL_ALT_M", 0.01)}         # old name: (new name, new value = old value * scale)
_NAMES = {}


def fc_name(name):
    """(name the connected FC actually has, scale) - or (None, 1) if it has neither."""
    if name not in _NAMES:
        if LINK.param_get(name) is not None:
            _NAMES[name] = (name, 1.0)
        elif name in RENAMED and LINK.param_get(RENAMED[name][0]) is not None:
            _NAMES[name] = RENAMED[name]
        else:
            return None, 1.0
    return _NAMES[name]


def read_param(name):
    real, scale = fc_name(name)
    if real is None:
        return None
    v = LINK.param_get(real)
    return None if v is None else round(v / scale, 6)


def do_upload(data):
    """data = {mission, fence:[{lat,lon}], waypoints:[{lat,lon}], wp_alt, params:{NAME: value}, clear_mission}"""
    steps = []
    if not LINK.ok():
        raise RuntimeError("not connected to the drone")
    if LINK.armed:
        raise RuntimeError("drone is ARMED - disarm before changing setup")
    with LINK.busy:
        fence = data.get("fence") or []
        if fence:
            LINK.upload(fence_items(fence), ML.MAV_MISSION_TYPE_FENCE)
            steps.append(f"Geofence: {len(fence)} points written")
        wps = data.get("waypoints") or []
        if wps or data.get("clear_mission"):
            st = LINK.status()
            home = {"lat": st["lat"] or wps[0]["lat"], "lon": st["lon"] or wps[0]["lon"]} if (wps or st["lat"]) else {"lat": 0, "lon": 0}
            LINK.upload(mission_items(home, wps, data.get("wp_alt", 5)), ML.MAV_MISSION_TYPE_MISSION)
            steps.append(f"Waypoints: {len(wps)} written" if wps else "Old waypoints cleared")
        for name, val in (data.get("params") or {}).items():
            if not isinstance(val, (int, float)):
                steps.append(f"{name} skipped")
                continue
            real, scale = fc_name(name)
            if real is None:
                steps.append(f"{name} ✗ (not on this firmware)")
                continue
            got = LINK.param_set(real, float(val) * scale)
            got = None if got is None else got / scale
            ok = got is not None and abs(got - float(val)) < 1e-3
            label = name if real == name else f"{name} (as {real} = {float(val) * scale:g})"
            steps.append(f"{label} = {val:g} {'✓' if ok else '✗ (FC kept ' + str(got) + ')'}")
    return steps


def do_read(param_names):
    if not LINK.ok():
        raise RuntimeError("not connected to the drone")
    with LINK.busy:
        fence = LINK.download(ML.MAV_MISSION_TYPE_FENCE)
        mission = LINK.download(ML.MAV_MISSION_TYPE_MISSION)
        params = {n: read_param(n) for n in param_names}
    return {
        "fence": [{"lat": i.x / 1e7, "lon": i.y / 1e7} for i in fence if i.command == ML.MAV_CMD_NAV_FENCE_POLYGON_VERTEX_INCLUSION],
        "waypoints": [{"lat": i.x / 1e7, "lon": i.y / 1e7} for i in mission if i.seq > 0 and i.command == ML.MAV_CMD_NAV_WAYPOINT],
        "params": params,
    }


# ---------- HTTP ----------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if self.path == "/api/status":
            return self._send(200, LINK.status())
        if self.path == "/api/profile":
            if os.path.exists(PROFILE):
                with open(PROFILE, encoding="utf-8") as f:
                    return self._send(200, json.load(f))
            return self._send(200, {})
        if self.path.startswith("/exports/"):
            p = os.path.join(EXPORTS, os.path.basename(self.path))
            if os.path.exists(p):
                with open(p, "rb") as f:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Disposition", f"attachment; filename={os.path.basename(p)}")
                    self.end_headers()
                    return self.wfile.write(f.read())
        self._send(404, {"error": "not found"})

    def do_POST(self):
        try:
            d = self._body()
            if self.path == "/api/connect":
                ok = LINK.connect(d["url"])
                return self._send(200 if ok else 400, {"ok": True} if ok else {"error": LINK.err})
            if self.path == "/api/disconnect":
                LINK.close()
                return self._send(200, {"ok": True})
            if self.path == "/api/record":
                if not LINK.ok():
                    return self._send(400, {"error": "not connected to the drone"})
                r = LINK.record(float(d.get("seconds", 10)))
                return self._send(200 if r else 400, r or {"error": "no GPS positions received"})
            if self.path == "/api/upload":
                return self._send(200, {"steps": do_upload(d)})
            if self.path == "/api/read":
                return self._send(200, do_read(d.get("params", [])))
            if self.path == "/api/profile":
                with open(PROFILE, "w", encoding="utf-8") as f:
                    json.dump(d, f, indent=1)
                return self._send(200, {"ok": True})
            if self.path == "/api/export":
                return self._send(200, {"files": export_files(d)})
            self._send(404, {"error": "not found"})
        except Exception as e:
            self._send(400, {"error": str(e)})


if __name__ == "__main__":
    print(f"SkyScan Field Setup on http://localhost:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
