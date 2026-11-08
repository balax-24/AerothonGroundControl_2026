"""SIYI A8 Mini: RTSP video grabber and gimbal control over the SIYI SDK (UDP 37260)."""
import logging
import os
import socket
import struct
import threading
import time

log = logging.getLogger("camera")


class RTSPCamera:
    """Keeps only the newest frame so the vision code never works on stale images."""

    def __init__(self, url):
        import cv2
        self.cv2 = cv2
        os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS",
                              "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay|max_delay;0")
        self.url = url
        self.frame = None
        self.stamp = 0.0
        self.count = 0
        self._lock = threading.Lock()
        self._run = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        cap = None
        while self._run:
            if cap is None or not cap.isOpened():
                cap = self.cv2.VideoCapture(self.url, self.cv2.CAP_FFMPEG)
                cap.set(self.cv2.CAP_PROP_BUFFERSIZE, 1)
                if not cap.isOpened():
                    log.warning("RTSP not open, retrying")
                    time.sleep(1.0)
                    continue
                log.info("RTSP stream open")
            ok, f = cap.read()
            if not ok:
                log.warning("RTSP read failed, reconnecting")
                cap.release()
                cap = None
                time.sleep(0.5)
                continue
            with self._lock:
                self.frame, self.stamp = f, time.time()
                self.count += 1

    def latest(self, max_age=0.5):
        with self._lock:
            if self.frame is None or time.time() - self.stamp > max_age:
                return None, 0.0
            return self.frame, self.stamp

    def stop(self):
        self._run = False


def _crc16(data: bytes) -> int:
    """CRC16-CCITT (XModem, poly 0x1021, init 0) as used by the SIYI SDK."""
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


class SiyiGimbal:
    CMD_CENTER = 0x08
    CMD_SET_ATTITUDE = 0x0E

    def __init__(self, ip, port=37260):
        self.addr = (ip, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(0.3)
        self.seq = 0
        self.pitch_deg = None

    def _send(self, cmd, payload=b""):
        hdr = struct.pack("<BBBHHB", 0x55, 0x66, 0x01, len(payload), self.seq, cmd)
        pkt = hdr + payload
        pkt += struct.pack("<H", _crc16(pkt))
        self.seq = (self.seq + 1) & 0xFFFF
        self.sock.sendto(pkt, self.addr)
        try:
            return self.sock.recv(64)
        except socket.timeout:
            return None

    def set_attitude(self, yaw_deg, pitch_deg):
        """Pitch: 0 = forward, -90 = straight down (A8 Mini range +25 to -90)."""
        pitch_deg = max(-90.0, min(25.0, pitch_deg))
        ack = self._send(self.CMD_SET_ATTITUDE, struct.pack("<hh", int(yaw_deg * 10), int(pitch_deg * 10)))
        self.pitch_deg = pitch_deg
        return ack is not None

    def stream_resolution(self, stream=1):
        """Main stream (1) encoding as (width, height, kbps), or None. SDK cmd 0x20."""
        r = self._send(0x20, bytes([stream]))
        if not r or len(r) < 16 or r[7] != 0x20:
            return None
        _, _, w, h, kbps = struct.unpack("<BBHHH", r[8:16])
        return w, h, kbps

    def ensure_1080p(self):
        """The A8 Mini ships streaming 1280x720. For reading QR codes from 10 m we want 1080p.
        SDK cmd 0x21: stream type, codec (2 = H265), width, height, bitrate kbps, reserved."""
        cur = self.stream_resolution()
        if cur and cur[:2] == (1920, 1080):
            return True
        self._send(0x21, struct.pack("<BBHHHB", 1, 2, 1920, 1080, 4000, 0))
        time.sleep(3.0)
        cur = self.stream_resolution()
        log.info("camera main stream now %s", cur)
        return bool(cur and cur[:2] == (1920, 1080))

    def look_down(self, settle=1.0):
        for _ in range(3):
            self.set_attitude(0, -90)
            time.sleep(0.1)
        time.sleep(settle)

    def look_forward(self, settle=1.0):
        for _ in range(3):
            self.set_attitude(0, 0)
            time.sleep(0.1)
        time.sleep(settle)
