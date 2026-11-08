"""SIYI A8 Mini video relay and gimbal control.

Ported from the team's working pi_manual.py without changing the working path:
  * video: ffmpeg pulls RTSP (rtsp://192.168.144.25:8554/main.264 over TCP) and re-encodes to
    MJPEG at 960 px / 15 fps; the browser receives multipart/x-mixed-replace (plays everywhere).
  * gimbal: SIYI SDK frames over UDP to 192.168.144.25:37260 (0x07 rotate, 0x08 center,
    0x0c mode, 0x0d attitude, 0x0f zoom), speed capped and a watchdog that stops motion.
Camera health is reported separately from MAVLink health. Gimbal "available" means the SIYI
SDK answered, never just that video works.
"""
from __future__ import annotations

import logging
import shutil
import socket
import struct
import subprocess
import threading
import time
from typing import Any

from .config import Settings
from .connectivity import Backoff

log = logging.getLogger("gcs.camera")
WATCHDOG_SECONDS = 0.45


def crc16(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def siyi_frame(command: int, payload: bytes = b"", sequence: int = 0) -> bytes:
    # SIYI SDK frame: 55 66, ctrl, payload length, sequence, command, payload, CRC16-CCITT.
    body = b"\x55\x66\x01" + struct.pack("<H", len(payload)) + struct.pack("<H", sequence) + bytes([command]) + payload
    return body + struct.pack("<H", crc16(body))


class Video:
    def __init__(self, source: str, width: int, fps: int, backoff: Backoff | None = None) -> None:
        self.source = source
        self.width = width
        self.fps = fps
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.jpeg: bytes | None = None
        self.last_frame = 0.0
        self.frames = 0
        self.error = "Waiting for camera stream"
        self.restarts = 0
        self.clients = 0
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._kick = threading.Event()
        # Reconnect with exponential backoff + jitter; reconnect() (operator Retry) skips the wait.
        self.backoff = backoff or Backoff(1.0, 30.0)
        self.phase = "idle"   # idle | connecting | streaming | waiting | error
        self.category = ""
        self.attempts = 0
        self.next_retry_at: float | None = None
        self.started_at = 0.0

    def start(self) -> None:
        threading.Thread(target=self._run, name="video-relay", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._kick.set()
        self._kill()

    def reconnect(self) -> None:
        """Restart the relay now (operator Retry). A healthy stream is left alone."""
        self.backoff.reset()
        if self.status()["ok"]:
            return
        self._kick.set()
        self._kill()

    def _kill(self) -> None:
        p = self._proc
        if p:
            try:
                p.kill()
            except Exception:
                pass

    def _cmd(self) -> list[str]:
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error"]
        if self.source.startswith("rtsp://"):
            cmd += ["-rtsp_transport", "tcp"]
        if self.source.startswith(("testsrc", "smptebars")):
            cmd += ["-re", "-f", "lavfi"]
        elif self.source.lower().endswith((".png", ".jpg", ".jpeg")):
            cmd += ["-re", "-loop", "1", "-framerate", str(self.fps)]  # still image as a test feed (e.g. a QR code)
        cmd += ["-i", self.source, "-an", "-vf", f"scale={self.width}:-2", "-r", str(self.fps), "-f", "mjpeg", "-q:v", "6", "pipe:1"]
        return cmd

    def _wait_retry(self) -> None:
        delay = self.backoff.next()
        self.phase = "waiting" if self.phase != "error" else "error"
        self.next_retry_at = time.time() + delay
        self._kick.wait(delay)
        self.next_retry_at = None

    def _run(self) -> None:
        self.started_at = time.time()
        while not self._stop.is_set():
            self._kick.clear()
            self.attempts += 1
            if not shutil.which("ffmpeg"):
                # Re-checked on every attempt, so installing ffmpeg and pressing Retry works.
                with self.lock:
                    self.error = "ffmpeg is not installed (sudo apt install ffmpeg)"
                self.phase, self.category = "error", "ffmpeg_missing"
                self._wait_retry()
                continue
            self.phase, self.category = "connecting", ""
            try:
                self._proc = p = subprocess.Popen(self._cmd(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
                buf = bytearray()
                while not self._stop.is_set():
                    chunk = p.stdout.read(4096) if p.stdout else b""
                    if not chunk:
                        err = (p.stderr.read(2000).decode(errors="replace").strip() if p.stderr else "")
                        err = err.splitlines()[-1] if err else ""
                        raise RuntimeError("Stream ended" + (f": {err}" if err else ""))
                    buf.extend(chunk)
                    while True:
                        start = buf.find(b"\xff\xd8")
                        end = buf.find(b"\xff\xd9", start + 2) if start >= 0 else -1
                        if start < 0 or end < 0:
                            if len(buf) > 8_000_000:
                                del buf[:-2]
                            break
                        jpg = bytes(buf[start:end + 2])
                        del buf[:end + 2]
                        with self.cond:
                            self.jpeg = jpg
                            self.last_frame = time.time()
                            self.frames += 1
                            self.error = ""
                            self.cond.notify_all()
                        if self.phase != "streaming":
                            self.phase = "streaming"
                            self.backoff.reset()
            except Exception as exc:
                with self.lock:
                    self.error = str(exc)[:300]
                self.category = "stream_failed"
                self.restarts += 1
                self._kill()
                try:
                    self._proc and self._proc.wait(timeout=2)
                except Exception:
                    pass
                if self._stop.is_set():
                    break
                if not self._kick.is_set():
                    self._wait_retry()

    def status(self) -> dict[str, Any]:
        with self.lock:
            age = time.time() - self.last_frame if self.jpeg else None
            return {"ok": age is not None and age < 3, "frame_age": None if age is None else round(age, 2),
                    "error": self.error, "frames": self.frames, "restarts": self.restarts, "clients": self.clients,
                    "source": self.source.split("@")[-1], "phase": self.phase, "category": self.category,
                    "attempts": self.attempts, "last_frame": self.last_frame or None,
                    "next_retry_in": round(max(0.0, self.next_retry_at - time.time()), 1) if self.next_retry_at else None}

    def frames_iter(self):
        """Yield multipart MJPEG chunks for one HTTP client."""
        seen = 0.0
        with self.lock:
            self.clients += 1
        try:
            while not self._stop.is_set():
                with self.cond:
                    self.cond.wait_for(lambda: self.last_frame != seen, timeout=1.0)
                    jpg, stamp = self.jpeg, self.last_frame
                if jpg and stamp != seen:
                    seen = stamp
                    yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode()
                           + b"\r\n\r\n" + jpg + b"\r\n")
        finally:
            with self.lock:
                self.clients -= 1

    def snapshot(self) -> bytes | None:
        with self.lock:
            return self.jpeg


class Gimbal:
    def __init__(self, ip: str, port: int, max_speed: int) -> None:
        self.target = (ip, port)
        self.max_speed = max_speed
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", 0))
        self.sock.settimeout(0.25)
        self.lock = threading.Lock()
        self.status_lock = threading.Lock()
        self.last_motion = 0.0
        self.active = False
        self.seq = 0
        self.alive = True
        self.last_tx = 0.0
        self.last_command: int | None = None
        self.last_ack = 0.0
        self.last_ack_command: int | None = None
        self.ack_result: int | None = None
        self.zoom_requested: float | None = None
        self.zoom_ack_result: int | None = None
        self.zoom_ack = 0.0
        self.send_error = ""
        self.attitude: dict | None = None
        self.attitude_updated = 0.0
        self.last_attitude_request = 0.0
        self.last_rx = 0.0

    def start(self) -> None:
        threading.Thread(target=self._receive, name="siyi-rx", daemon=True).start()
        threading.Thread(target=self._watchdog, name="siyi-watchdog", daemon=True).start()

    def stop(self) -> None:
        self.alive = False
        try:
            self.sock.close()
        except Exception:
            pass

    def send(self, cmd: int, payload: bytes = b"") -> None:
        with self.lock:
            self.seq = (self.seq + 1) & 0xFFFF
            packet = siyi_frame(cmd, payload, self.seq)
        try:
            self.sock.sendto(packet, self.target)
            with self.status_lock:
                self.last_tx = time.time()
                if cmd != 0x0D:
                    self.last_command = cmd
                self.send_error = ""
        except OSError as exc:
            with self.status_lock:
                self.send_error = str(exc)
            raise

    def _receive(self) -> None:
        while self.alive:
            try:
                packet, _addr = self.sock.recvfrom(512)
            except socket.timeout:
                continue
            except OSError:
                return
            if len(packet) < 10 or packet[:2] != b"\x55\x66":
                continue
            size = int.from_bytes(packet[3:5], "little")
            end = 8 + size
            if len(packet) != end + 2 or crc16(packet[:end]) != int.from_bytes(packet[end:end + 2], "little"):
                continue
            cmd = packet[7]
            payload = packet[8:end]
            with self.status_lock:
                self.last_rx = time.time()
            if (packet[2] & 0x02) and cmd == 0x07 and payload:
                with self.status_lock:
                    self.last_ack = time.time()
                    self.last_ack_command = cmd
                    self.ack_result = payload[0]
            elif (packet[2] & 0x02) and cmd == 0x0F and payload:
                with self.status_lock:
                    self.zoom_ack = time.time()
                    self.zoom_ack_result = payload[0]
            elif (packet[2] & 0x02) and cmd == 0x0D and len(payload) >= 6:
                yaw, pitch, roll = struct.unpack_from("<hhh", payload)
                with self.status_lock:
                    self.attitude = {"yaw": yaw / 10.0, "pitch": pitch / 10.0, "roll": roll / 10.0}
                    self.attitude_updated = time.time()

    def status(self) -> dict[str, Any]:
        now = time.time()

        def age(t: float) -> float | None:
            return round(now - t, 2) if t else None

        with self.status_lock:
            return {"sdk_responding": bool(self.last_rx) and now - self.last_rx < 2,
                    "last_rx_age": age(self.last_rx), "last_command": self.last_command,
                    "ack_result": self.ack_result, "ack_age": age(self.last_ack), "tx_age": age(self.last_tx),
                    "send_error": self.send_error, "zoom_requested": self.zoom_requested,
                    "zoom_ack_result": self.zoom_ack_result, "zoom_ack_age": age(self.zoom_ack),
                    "attitude": self.attitude, "attitude_age": age(self.attitude_updated),
                    "max_speed": self.max_speed, "target": f"{self.target[0]}:{self.target[1]}"}

    def move(self, yaw: float, pitch: float) -> None:
        yaw_i = max(-self.max_speed, min(self.max_speed, int(yaw)))
        pitch_i = max(-self.max_speed, min(self.max_speed, int(pitch)))
        self.send(0x07, struct.pack("bb", yaw_i, pitch_i))
        self.last_motion = time.monotonic()
        self.active = yaw_i != 0 or pitch_i != 0

    def stop_motion(self) -> None:
        self.move(0, 0)

    def center(self) -> None:
        self.stop_motion()
        self.send(0x08, b"\x01")

    def mode(self, value: int) -> None:
        if value not in (3, 4, 5):  # lock, follow, FPV
            raise ValueError("invalid gimbal mode")
        self.send(0x0C, bytes([value]))

    def zoom(self, multiple: float) -> None:
        multiple = float(multiple)
        if not 1.0 <= multiple <= 6.0:
            raise ValueError("A8 Mini zoom must be between 1x and 6x")
        whole = int(multiple)
        fraction = int(round((multiple - whole) * 10))
        if fraction == 10:
            whole += 1
            fraction = 0
        with self.status_lock:
            self.zoom_requested = whole + fraction / 10
            self.zoom_ack_result = None
            self.zoom_ack = 0.0
        self.send(0x0F, bytes([whole, fraction]))

    def _watchdog(self) -> None:
        while self.alive:
            if time.monotonic() - self.last_attitude_request >= 0.25:
                try:
                    self.send(0x0D)
                except OSError:
                    pass
                self.last_attitude_request = time.monotonic()
            if self.active and time.monotonic() - self.last_motion > WATCHDOG_SECONDS:
                try:
                    self.stop_motion()
                except OSError:
                    self.active = False
            time.sleep(0.08)


class Camera:
    def __init__(self, s: Settings) -> None:
        self.s = s
        self.mode = s.camera_mode
        self.off_reason = "CAMERA_MODE=off" if self.mode == "off" else ""
        if s.mode == "offline" and self.mode == "builtin":
            # The SIYI camera sits on the Pi's Ethernet; a laptop OFFLINE backend cannot reach it.
            self.mode = "off"
            self.off_reason = "OFFLINE mode: live video is relayed by the Pi GCS"
        self.video: Video | None = None
        self.gimbal: Gimbal | None = None
        source = s.siyi_rtsp
        if s.mode == "sim" and s.sim_video_source:
            source = s.sim_video_source
        self.source = source
        if self.mode == "builtin":
            self.video = Video(source, s.camera_width, s.camera_fps, Backoff(s.retry_base_s, s.retry_max_s))
            if not (s.mode == "sim" and s.sim_video_source):
                self.gimbal = Gimbal(s.siyi_ip, s.siyi_sdk_port, s.gimbal_max_speed)

    def start(self) -> None:
        if self.video:
            self.video.start()
        if self.gimbal:
            self.gimbal.start()

    def stop(self) -> None:
        if self.video:
            self.video.stop()
        if self.gimbal:
            self.gimbal.stop()

    def status(self) -> dict[str, Any]:
        return {"mode": self.mode, "off_reason": self.off_reason,
                "simulated_source": self.s.mode == "sim" and bool(self.s.sim_video_source),
                "external_url": self.s.camera_external_url if self.mode == "external" else "",
                "video": self.video.status() if self.video else None,
                "gimbal": self.gimbal.status() if self.gimbal else None}
