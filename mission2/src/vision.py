"""Perception for Mission 2.

* Banners / red zone: exact colours are published in the rulebook, so colour
  segmentation is used (deterministic, no training needed).
* QR codes: decoded with pyzbar (fallback OpenCV). Matching = same decoded payload
  as the team QR at take-off (the rulebook says QR has no coordinates, but it still
  encodes *some* payload; identical payload = identical pattern).
* Obstacles: YOLO11n trained on your own SIYI footage, exported to NCNN for the Pi 5.
All outputs are normalised image coordinates (0..1), cx right, cy down.
"""
import logging
import math

import cv2
import numpy as np

log = logging.getLogger("vision")

GREEN_ENTRY = "#00B140"
BLUE_EXIT = "#0000FF"
RED_ZONE = "#FF0000"


def hex_to_hsv(hexstr):
    h = hexstr.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return cv2.cvtColor(np.uint8([[[b, g, r]]]), cv2.COLOR_BGR2HSV)[0, 0]


class ColorBlob:
    def __init__(self, hexcolor, h_tol=10, s_min=110, v_min=60, min_area=0.003):
        self.h = int(hex_to_hsv(hexcolor)[0])
        self.h_tol, self.s_min, self.v_min, self.min_area = h_tol, s_min, v_min, min_area
        self.kernel = np.ones((5, 5), np.uint8)

    def mask(self, bgr):
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        lo, hi = self.h - self.h_tol, self.h + self.h_tol
        ranges = [(lo, hi)]
        if lo < 0:
            ranges = [(0, hi), (180 + lo, 179)]
        elif hi > 179:
            ranges = [(lo, 179), (0, hi - 180)]
        m = None
        for a, b in ranges:
            part = cv2.inRange(hsv, (a, self.s_min, self.v_min), (b, 255, 255))
            m = part if m is None else cv2.bitwise_or(m, part)
        return cv2.morphologyEx(m, cv2.MORPH_OPEN, self.kernel)

    def detect(self, bgr):
        m = self.mask(bgr)
        H, W = m.shape
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            return None
        c = max(cnts, key=cv2.contourArea)
        area = cv2.contourArea(c) / (W * H)
        if area < self.min_area:
            return None
        x, y, w, h = cv2.boundingRect(c)
        return {"cx": (x + w / 2) / W, "cy": (y + h / 2) / H, "w": w / W, "h": h / H, "area": area}

    def fraction_in_center(self, bgr, frac=0.3):
        m = self.mask(bgr)
        H, W = m.shape
        y0, y1 = int(H * (0.5 - frac / 2)), int(H * (0.5 + frac / 2))
        x0, x1 = int(W * (0.5 - frac / 2)), int(W * (0.5 + frac / 2))
        return float(np.count_nonzero(m[y0:y1, x0:x1])) / max(1, (y1 - y0) * (x1 - x0))


class QRReader:
    def __init__(self):
        try:
            from pyzbar import pyzbar
            self.zbar = pyzbar
        except Exception:  # libzbar0 missing
            self.zbar = None
            log.warning("pyzbar unavailable, using OpenCV QR only (sudo apt install libzbar0)")
        self.cv = cv2.QRCodeDetector()

    def read(self, bgr):
        H, W = bgr.shape[:2]
        out = []
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        if self.zbar is not None:
            for r in self.zbar.decode(gray, symbols=[self.zbar.ZBarSymbol.QRCODE]):
                x, y, w, h = r.rect
                out.append({"data": r.data.decode("utf-8", "replace"),
                            "cx": (x + w / 2) / W, "cy": (y + h / 2) / H, "size": max(w / W, h / H)})
        if not out:
            ok, datas, pts, _ = self.cv.detectAndDecodeMulti(gray)
            if ok:
                for d, p in zip(datas, pts):
                    if d:
                        xs, ys = p[:, 0], p[:, 1]
                        out.append({"data": d, "cx": float(xs.mean()) / W, "cy": float(ys.mean()) / H,
                                    "size": float(max(np.ptp(xs), np.ptp(ys))) / max(W, H)})
        return out


class Detector:
    """YOLOv8n (NCNN export) for obstacle / gate / gate_square / qr. One model, filter per call."""

    def __init__(self, model_path, conf=0.5, imgsz=640, classes=None):
        from ultralytics import YOLO
        self.model = YOLO(model_path, task="detect")
        self.conf, self.imgsz = conf, imgsz
        self.names = None
        self.classes = set(classes) if classes else None

    def detect(self, bgr, want=None, conf=None):
        r = self.model.predict(bgr, imgsz=self.imgsz, conf=conf or self.conf, verbose=False)[0]
        names = r.names
        self.names = set(names.values())
        want = set(want) if want else self.classes
        out = []
        for (cx, cy, w, h), c, p in zip(r.boxes.xywhn.tolist(), r.boxes.cls.tolist(), r.boxes.conf.tolist()):
            name = names[int(c)]
            if want is None or name in want:
                out.append({"cls": name, "cx": cx, "cy": cy, "w": w, "h": h, "conf": p})
        return out

    def has(self, name):
        if self.names is None:
            import numpy as np
            self.detect(np.zeros((64, 64, 3), np.uint8))
        return name in self.names


ObstacleDetector = Detector          # backwards compatible name


def ground_offset(cx, cy, alt, hfov_deg, vfov_deg):
    """Camera pointing straight down: pixel -> (forward_m, right_m) from the drone."""
    right = (cx - 0.5) * 2 * alt * math.tan(math.radians(hfov_deg) / 2)
    fwd = (0.5 - cy) * 2 * alt * math.tan(math.radians(vfov_deg) / 2)
    return fwd, right


def body_to_ne(fwd, right, yaw):
    return (fwd * math.cos(yaw) - right * math.sin(yaw),
            fwd * math.sin(yaw) + right * math.cos(yaw))
