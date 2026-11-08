"""Bridge to the Ignite Knights 4.0 GCS (port 8000) so both programs share ONE camera,
ONE gimbal owner and ONE timeline, without either touching the other's ports.

* Camera frames: GET /api/camera/stream (MJPEG) - Mission 2 never opens RTSP itself.
* Gimbal:       POST /api/gimbal/move|stop|center, closed loop on /api/camera/status attitude
                - Mission 2 never opens SIYI UDP 37260.
* Reporting:    POST /api/events (timeline) and /api/detections (map markers).
Token is read from the GCS .env (GCS_TOKEN=...) or the GCS_TOKEN environment variable.
"""
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request

import cv2
import numpy as np

log = logging.getLogger("gcs")


def load_token(token_file):
    if os.environ.get("GCS_TOKEN"):
        return os.environ["GCS_TOKEN"]
    path = os.path.expanduser(token_file)
    with open(path) as f:
        for line in f:
            if line.strip().startswith("GCS_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError(f"GCS_TOKEN not found in {path}")


class GcsApi:
    def __init__(self, url, token, timeout=3.0):
        self.url, self.token, self.timeout = url.rstrip("/"), token, timeout

    def _req(self, method, path, body=None, timeout=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"X-GCS-Token": self.token, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw else None

    def get(self, path):
        return self._req("GET", path)

    def post(self, path, body):
        return self._req("POST", path, body)

    def health(self):
        return self._req("GET", "/api/health")

    # reporting never raises: a GCS hiccup must never crash the flight logic
    def event(self, message, severity="info"):
        try:
            self.post("/api/events", {"message": f"[M2] {message}"[:300], "severity": severity})
        except Exception as e:
            log.debug("event post failed: %s", e)

    def detection(self, kind, value, note="", snapshot=True):
        try:
            self.post("/api/detections", {"kind": kind[:20], "value": value[:500], "note": note[:300],
                                          "snapshot": snapshot})
        except Exception as e:
            log.debug("detection post failed: %s", e)


class GcsCamera:
    """Reads the GCS MJPEG relay; keeps only the newest frame (same interface as camera.Camera)."""

    def __init__(self, api):
        self.api = api
        self.frame, self.t = None, 0.0
        self.lock = threading.Lock()
        self._run = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while self._run:
            try:
                req = urllib.request.Request(self.api.url + "/api/camera/stream",
                                             headers={"X-GCS-Token": self.api.token})
                with urllib.request.urlopen(req, timeout=5) as r:
                    buf = b""
                    while self._run:
                        chunk = r.read(16384)
                        if not chunk:
                            break
                        buf += chunk
                        end = buf.rfind(b"\xff\xd9")
                        if end < 0:
                            if len(buf) > 4_000_000:
                                buf = b""
                            continue
                        start = buf.rfind(b"\xff\xd8", 0, end)
                        if start >= 0:
                            img = cv2.imdecode(np.frombuffer(buf[start:end + 2], np.uint8), cv2.IMREAD_COLOR)
                            if img is not None:
                                with self.lock:
                                    self.frame, self.t = img, time.time()
                        buf = buf[end + 2:]
            except Exception as e:
                log.warning("GCS camera stream: %s - retrying", e)
                time.sleep(1)

    def latest(self, max_age=0.4):
        with self.lock:
            if self.frame is None or time.time() - self.t > max_age:
                return None
            return self.frame

    def latest_with_time(self, max_age=0.4):
        """(frame, receive_time) or (None, 0). Receive time excludes the GCS relay delay."""
        with self.lock:
            if self.frame is None or time.time() - self.t > max_age:
                return None, 0.0
            return self.frame, self.t

    def stop(self):
        self._run = False


class GcsGimbal:
    """Points the gimbal through the GCS (speed control, closed loop on reported attitude)."""

    def __init__(self, api, max_speed=20):
        self.api, self.max_speed = api, max_speed

    def _pitch(self):
        try:
            g = (self.api.get("/api/camera/status") or {}).get("gimbal") or {}
            att, age = g.get("attitude"), g.get("attitude_age")
            if att and age is not None and age < 1.0:
                return float(att["pitch"])
        except Exception:
            pass
        return None

    def set_angle(self, yaw_deg, pitch_deg, timeout=8.0):
        target = max(-90.0, min(25.0, pitch_deg))
        end = time.time() + timeout
        try:
            return self._set(yaw_deg, target, end)
        except Exception as e:
            log.error("gimbal via GCS failed: %s", e)
            return False

    def _set(self, yaw_deg, target, end):
        try:
            if abs(target) < 1 and abs(yaw_deg) < 1:
                self.api.post("/api/gimbal/center", {})
                time.sleep(2.0)
                return True
            while time.time() < end:
                p = self._pitch()
                if p is None:          # no attitude feedback: drive into the end stop
                    if target <= -85:
                        self.api.post("/api/gimbal/move", {"yaw": 0, "pitch": -self.max_speed})
                        time.sleep(0.25)
                        continue
                    break
                err = target - p
                if abs(err) < 2.0:
                    return True
                spd = max(-self.max_speed, min(self.max_speed, 1.5 * err))
                if abs(spd) < 3:
                    spd = 3 if spd > 0 else -3
                self.api.post("/api/gimbal/move", {"yaw": 0, "pitch": spd})
                time.sleep(0.15)
            return self._pitch() is not None and abs(target - self._pitch()) < 4
        finally:
            try:
                self.api.post("/api/gimbal/stop", {})
            except Exception:
                pass

    def forward(self):
        return self.set_angle(0, 0)

    def down(self):
        return self.set_angle(0, -90)
