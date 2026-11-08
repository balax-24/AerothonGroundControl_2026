"""Live AeroTHON detector from laptop camera or screen, with optional phone stream.

Examples:
  python screen_detect.py --camera 0 --stream
  python screen_detect.py --camera 0 --stream --port 8080 --imgsz 640
  python screen_detect.py --monitor 1

Open the printed http://<laptop-LAN-IP>:8080 URL on a phone on the same Wi-Fi.
Press q in the laptop preview to stop. Press s to save a frame, +/- to adjust
confidence, 1-4 to filter classes, and 0 to show all classes.
"""
import argparse
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import mss
import numpy as np
import torch
from ultralytics import YOLO

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("--model", default=os.path.join(HERE, "work", "runs", "v8n", "weights", "best.pt"))
ap.add_argument("--camera", type=int, help="webcam index; omit to watch screen")
ap.add_argument("--camera-width", type=int, default=1280)
ap.add_argument("--camera-height", type=int, default=720)
ap.add_argument("--monitor", type=int, default=1)
ap.add_argument("--region", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
ap.add_argument("--conf", type=float, default=0.40)
ap.add_argument("--imgsz", type=int, default=640)
ap.add_argument("--view-width", type=int, default=960)
ap.add_argument("--stream", action="store_true", help="serve annotated MJPEG to phone/browser")
ap.add_argument("--host", default="0.0.0.0", help="stream bind address")
ap.add_argument("--port", type=int, default=8080)
a = ap.parse_args()

if not os.path.exists(a.model):
    raise SystemExit(f"Model not found: {a.model}")
model = YOLO(a.model)
names = model.names
COL = {"obstacle": (0, 0, 255), "gate": (0, 200, 0), "gate_square": (255, 160, 0), "qr": (255, 0, 255)}
device = 0 if torch.cuda.is_available() else "cpu"
print(f"Model: {a.model} | device: {'CUDA' if device == 0 else 'CPU'} | imgsz: {a.imgsz}")
conf, only = a.conf, None
os.makedirs(os.path.join(HERE, "screen_tests"), exist_ok=True)

latest_jpeg = None
jpeg_lock = threading.Lock()
server = None

if a.stream:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in ("/", "/stream"):
                self.send_error(404)
                return
            if self.path == "/":
                page = ("<html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
                        "<title>AeroTHON Live</title></head><body style='margin:0;background:#111;color:white;text-align:center'>"
                        "<div style='padding:8px;font:16px sans-serif'>AeroTHON live detector</div>"
                        "<img src='/stream' style='width:100%;height:auto'></body></html>").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                return
            self.send_response(200)
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            try:
                while True:
                    with jpeg_lock:
                        jpg = latest_jpeg
                    if jpg is not None:
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
                    time.sleep(0.03)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer((a.host, a.port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        lan_ip = socket.gethostbyname(socket.gethostname())
    except OSError:
        lan_ip = "<laptop-LAN-IP>"
    print(f"Phone stream: http://{lan_ip}:{a.port}  (phone and laptop must share Wi-Fi)")

def paint_detections(frame, result):
    counts = {}
    for (x0, y0, x1, y1), c, p in zip(result.boxes.xyxy.tolist(), result.boxes.cls.tolist(), result.boxes.conf.tolist()):
        cls = int(c)
        if only is not None and cls != only:
            continue
        name = names[cls]
        counts[name] = counts.get(name, 0) + 1
        color = COL.get(name, (255, 255, 255))
        thick = max(2, frame.shape[1] // 500)
        cv2.rectangle(frame, (int(x0), int(y0)), (int(x1), int(y1)), color, thick)
        label = f"{name} {p:.2f}"
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.8, 2)
        top = max(0, int(y0) - th - 8)
        cv2.rectangle(frame, (int(x0), top), (int(x0) + tw + 6, top + th + 8), color, -1)
        cv2.putText(frame, label, (int(x0) + 3, top + th + 2), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    return counts

def open_camera():
    cap = cv2.VideoCapture(a.camera, cv2.CAP_DSHOW)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, a.camera_width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, a.camera_height)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    if not cap.isOpened():
        raise SystemExit(f"Could not open camera index {a.camera}. Try --camera 1 or close other apps using the camera.")
    return cap

cv2.namedWindow("AeroTHON detector", cv2.WINDOW_NORMAL)
fps = 0.0
try:
    if a.camera is not None:
        cap = open_camera()
        grabber = None
        print(f"Using camera {a.camera}; press q in preview to stop")
    else:
        cap = None
        grabber = mss.mss()
        area = ({"left": a.region[0], "top": a.region[1], "width": a.region[2], "height": a.region[3]}
                if a.region else grabber.monitors[a.monitor])
        print("Watching screen", area, "- press q in preview to stop")

    while True:
        loop_start = time.perf_counter()
        if cap is not None:
            ok, source = cap.read()
            if not ok:
                print("Camera frame read failed")
                break
            frame = cv2.flip(source, 1) if a.camera == 0 else source
        else:
            frame = cv2.cvtColor(np.array(grabber.grab(area)), cv2.COLOR_BGRA2BGR)

        infer_start = time.perf_counter()
        result = model.predict(frame, imgsz=a.imgsz, conf=conf, verbose=False, device=device)[0]
        if device == 0:
            torch.cuda.synchronize()
        infer_ms = (time.perf_counter() - infer_start) * 1000
        counts = paint_detections(frame, result)
        loop_ms = (time.perf_counter() - loop_start) * 1000
        instant_fps = 1000.0 / max(loop_ms, 1.0)
        fps = instant_fps if fps == 0 else 0.85 * fps + 0.15 * instant_fps
        hud = f"Infer {infer_ms:.1f} ms | Loop {fps:.1f} FPS | conf {conf:.2f} | " + ("  ".join(f"{k}:{v}" for k, v in counts.items()) or "no detections")
        if only is not None:
            hud += f" | only {names[only]}"
        cv2.rectangle(frame, (0, 0), (frame.shape[1], 34), (0, 0, 0), -1)
        cv2.putText(frame, hud, (8, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (255, 255, 255), 1)
        scale = min(1.0, a.view_width / frame.shape[1])
        view = cv2.resize(frame, None, fx=scale, fy=scale) if scale != 1.0 else frame
        cv2.imshow("AeroTHON detector", view)
        if a.stream:
            ok, encoded = cv2.imencode(".jpg", view, [cv2.IMWRITE_JPEG_QUALITY, 78])
            if ok:
                with jpeg_lock:
                    latest_jpeg = encoded.tobytes()

        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        if key == ord("s"):
            path = os.path.join(HERE, "screen_tests", time.strftime("det_%H%M%S.jpg"))
            cv2.imwrite(path, frame)
            print("saved", path)
        if key in (ord("+"), ord("=")):
            conf = min(0.95, conf + 0.05)
        if key == ord("-"):
            conf = max(0.05, conf - 0.05)
        if key == ord("0"):
            only = None
        if ord("1") <= key <= ord("4") and (key - ord("1")) in names:
            only = key - ord("1")
finally:
    if 'cap' in locals() and cap is not None:
        cap.release()
    if 'grabber' in locals() and grabber is not None:
        grabber.close()
    if server is not None:
        server.shutdown()
        server.server_close()
    cv2.destroyAllWindows()
