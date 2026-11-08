"""Live camera view in a browser, with QR detection drawn on top.
Run on the Pi:  python3 tools/live_view.py      then open  http://<pi-ip>:8080
Buttons: gimbal down / forward, "store start QR" (the biggest code in view becomes the target),
after which every code shows its pattern similarity and MATCH / no match."""
import http.server
import socketserver
import sys
import threading
import time

import cv2
import numpy as np
import yaml

sys.path.insert(0, __file__.rsplit("tools", 1)[0])
from skyscan import vision  # noqa: E402
from skyscan.camera import RTSPCamera, SiyiGimbal  # noqa: E402

cfg = yaml.safe_load(open(__file__.rsplit("tools", 1)[0] + "config.yaml", encoding="utf-8"))
gimbal = SiyiGimbal(cfg["camera"]["gimbal_ip"], cfg["camera"]["gimbal_port"])
gimbal.ensure_1080p()
cam = RTSPCamera(cfg["camera"]["rtsp"])
state = {"qrs": [], "red": [], "ref": None, "ms": 0, "pitch": None}
lock = threading.Lock()
MIN_SIM = cfg["target"]["min_similarity"]
USE_TEXT = cfg["target"].get("use_text", True)


def detector():
    last = 0
    while True:
        f, ts = cam.latest()
        if f is None or ts == last:
            time.sleep(0.02)
            continue
        last = ts
        t0 = time.time()
        with lock:
            comparing = state["ref"] is not None
        qrs = vision.find_qrs(f, thorough=comparing)      # patterns only come from a thorough read
        red, _ = vision.detect_red(f, cfg["search"])
        with lock:
            state.update(qrs=qrs, red=red, ms=int(1000 * (time.time() - t0)))


def annotated():
    f, _ = cam.latest()
    if f is None:
        return None
    f = f.copy()
    with lock:
        qrs, red, ref, ms = state["qrs"], state["red"], state["ref"], state["ms"]
    for p in red:
        cv2.polylines(f, [np.array(p, np.int32)], True, (0, 0, 255), 4)
    for q in qrs:
        u, v = int(q["uv"][0]), int(q["uv"][1])
        if ref is not None:
            sim = vision.sig_similarity(ref["sig"], q["sig"])
            match = vision.same_code(ref, q["text"], q["sig"], MIN_SIM, USE_TEXT)
            col = (0, 220, 0) if match else (0, 165, 255)
            label = f"{'MATCH' if match else 'no match'}  {sim:.2f}"
        else:
            col, label = (255, 200, 0), (q["text"] or "QR (pattern)")
        cv2.circle(f, (u, v), 28, col, 5)
        cv2.putText(f, label, (u + 34, v + 10), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 6)
        cv2.putText(f, label, (u + 34, v + 10), cv2.FONT_HERSHEY_SIMPLEX, 1.1, col, 2)
    h, w = f.shape[:2]
    info = f"{w}x{h}  QR {len(qrs)}  red {len(red)}  {ms} ms/frame  target: {'stored' if ref else 'none'}"
    cv2.putText(f, info, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 6)
    cv2.putText(f, info, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 2)
    return cv2.resize(f, (960, 540), interpolation=cv2.INTER_AREA)


PAGE = b"""<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<title>SkyScan camera</title><style>body{background:#0d1318;color:#e3eaef;font-family:system-ui;margin:0;padding:12px}
img{width:100%;max-width:960px;display:block;border:1px solid #26333e}button{font:inherit;margin:8px 6px 0 0;padding:8px 14px;
background:#1a242d;color:#e3eaef;border:1px solid #3a4a57;border-radius:4px;cursor:pointer}#m{color:#8a9ba8}</style>
<h3 style="margin:0 0 8px">SIYI A8 Mini - live</h3><img src="/stream">
<div><button onclick="go('down')">Gimbal down</button><button onclick="go('fwd')">Gimbal forward</button>
<button onclick="go('ref')">Store start QR (biggest in view)</button><button onclick="go('clear')">Clear target</button>
<span id=m></span></div><script>function go(c){fetch('/'+c).then(r=>r.text()).then(t=>m.textContent=t)}</script>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _text(self, s):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(s.encode())

    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE)
        elif self.path == "/down":
            gimbal.set_attitude(0, -90)
            self._text("gimbal down")
        elif self.path == "/fwd":
            gimbal.set_attitude(0, 0)
            self._text("gimbal forward")
        elif self.path == "/ref":
            f, _ = cam.latest()
            qrs = [q for q in (vision.find_qrs(f, thorough=True) if f is not None else []) if q["sig"] is not None]
            if not qrs:
                return self._text("no QR code in view (or its pattern could not be read)")
            best = qrs[0]
            with lock:
                state["ref"] = {"text": best["text"], "sig": best["sig"]}
            self._text(f"start QR stored ({'text: ' + best['text'] if best['text'] else 'pattern only'})")
        elif self.path == "/clear":
            with lock:
                state["ref"] = None
            self._text("target cleared")
        elif self.path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            try:
                while True:
                    img = annotated()
                    if img is None:
                        time.sleep(0.1)
                        continue
                    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg.tobytes() + b"\r\n")
                    time.sleep(0.07)
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            self.send_error(404)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


threading.Thread(target=detector, daemon=True).start()
print("live view on http://0.0.0.0:8080", flush=True)
Server(("0.0.0.0", 8080), Handler).serve_forever()
