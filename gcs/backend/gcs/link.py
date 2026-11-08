"""The single MAVLink owner.

Exactly one thread in one process opens the flight-controller port. Every other module
(mission transfer, commands, parameters, recorder) talks to the vehicle through this
object: `subscribe()` for incoming messages and `send()` for outgoing ones.
"""
from __future__ import annotations

import logging
import os
import queue
import struct
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable

from pymavlink import mavutil

from .applog import Events
from .config import Settings
from .connectivity import Backoff
from .hub import Hub
from .telemetry import apply_message, empty_state, freshness

log = logging.getLogger("gcs.link")
mavlink = mavutil.mavlink

# message id -> interval (us). Same idea as pi_manual.py (SET_MESSAGE_INTERVAL), more messages.
STREAM_INTERVALS_US = {
    30: 100_000,     # ATTITUDE 10 Hz
    33: 200_000,     # GLOBAL_POSITION_INT 5 Hz
    74: 250_000,     # VFR_HUD 4 Hz
    24: 500_000,     # GPS_RAW_INT 2 Hz
    1: 1_000_000,    # SYS_STATUS 1 Hz
    42: 1_000_000,   # MISSION_CURRENT 1 Hz
    62: 500_000,     # NAV_CONTROLLER_OUTPUT 2 Hz
    147: 1_000_000,  # BATTERY_STATUS 1 Hz
    193: 1_000_000,  # EKF_STATUS_REPORT 1 Hz
    241: 2_000_000,  # VIBRATION 0.5 Hz
    65: 500_000,     # RC_CHANNELS 2 Hz
    36: 1_000_000,   # SERVO_OUTPUT_RAW 1 Hz
    132: 250_000,    # DISTANCE_SENSOR 4 Hz (if fitted)
}


class MavLink:
    def __init__(self, settings: Settings, events: Events, hub: Hub) -> None:
        self.s = settings
        self.events = events
        self.hub = hub
        self.conn: Any = None
        self.port = ""
        self.link_connected = False
        self.link_error = "Not started"
        self.state = empty_state()
        self.state_lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.subs: list[tuple[frozenset, queue.Queue]] = []
        self.subs_lock = threading.Lock()
        self.listeners: list[Callable[[str, dict, int, int], None]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.rx_count = 0
        self.rx_rate = 0.0
        self._rate_window: list[float] = []
        self.tlog_path: Path | None = None
        self._tlog = None
        self.connected_since: float | None = None
        self.reconnects = 0
        self._last_home_request = 0.0
        self._rates_requested_for: int | None = None
        # Reconnect handling: exponential backoff with jitter; request_retry() skips the wait.
        self.backoff = Backoff(settings.retry_base_s, settings.retry_max_s)
        self._wake = threading.Event()
        self._reopen = threading.Event()
        self.phase = "idle"          # idle | disabled | connecting | open | waiting
        self.next_retry_at: float | None = None
        self.attempts = 0
        self.failures = 0
        self.last_rx: float | None = None

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self.s.mode == "offline":
            self.phase = "disabled"
            self.link_error = "OFFLINE mode: this GCS has no flight-controller connection"
            return
        self._stop.clear()
        self._wake.clear()
        self._thread = threading.Thread(target=self._run, name="mavlink-owner", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=6)
        self._thread = None
        self._close()
        self.link_connected = False
        self.phase = "idle"

    def restart(self) -> None:
        """Used by an explicit operator mode switch (OFFLINE <-> SIMULATED). Starts from a clean state
        so nothing from the previous source is shown as current."""
        self.stop()
        self.reset_vehicle_state()
        self.backoff.reset()
        self.failures = 0
        self.next_retry_at = None
        self.link_error = "Starting"
        self.port = ""
        self.start()

    def request_retry(self) -> None:
        """Operator pressed Retry: try now instead of waiting for the backoff. If a port is open but
        the vehicle is silent, close and re-probe it. Never sends any vehicle command."""
        if self.phase == "disabled":
            return
        self.backoff.reset()
        if self.link_connected and not self.snapshot()["fresh"]["heartbeat_ok"]:
            self._reopen.set()
        self._wake.set()

    # ------------------------------------------------------------------ pub/sub
    def subscribe(self, types: Iterable[str]) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=1000)
        with self.subs_lock:
            self.subs.append((frozenset(types), q))
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self.subs_lock:
            self.subs = [s for s in self.subs if s[1] is not q]

    def add_listener(self, fn: Callable[[str, dict, int, int], None]) -> None:
        self.listeners.append(fn)

    # ------------------------------------------------------------------ sending
    @property
    def target(self) -> tuple[int, int]:
        with self.state_lock:
            return (self.state["sysid"] or 1, self.state["compid"] or 1)

    def send(self, fn: Callable[[Any], None]) -> None:
        """fn receives the MAVLink encoder (conn.mav). Raises if no link is open."""
        with self.write_lock:
            if self.conn is None:
                raise ConnectionError("No MAVLink connection")
            fn(self.conn.mav)

    # ------------------------------------------------------------------ state
    def snapshot(self) -> dict[str, Any]:
        now = time.time()
        with self.state_lock:
            st = dict(self.state)
        fresh = freshness(st, now, self.s.heartbeat_timeout_s, self.s.stale_position_s)
        loss = 0.0
        conn = self.conn
        if conn is not None:
            total = getattr(conn, "mav_count", 0) + getattr(conn, "mav_loss", 0)
            loss = round(100.0 * getattr(conn, "mav_loss", 0) / total, 1) if total else 0.0
        return {
            "source": self.s.source_label,
            "mode": self.s.mode,
            "link": {"connected": self.link_connected, "port": self.port, "error": self.link_error,
                     "rx_rate": round(self.rx_rate, 1), "rx_count": self.rx_count, "loss_pct": loss,
                     "connected_since": self.connected_since, "reconnects": self.reconnects,
                     "epoch": self.reconnects, "phase": self.phase, "attempts": self.attempts,
                     "failures": self.failures, "last_rx": self.last_rx,
                     "next_retry_in": round(max(0.0, self.next_retry_at - now), 1) if self.next_retry_at else None,
                     "tlog": self.tlog_path.name if self.tlog_path else None},
            "vehicle": st,
            "fresh": fresh,
            "now": now,
        }

    def reset_vehicle_state(self) -> None:
        with self.state_lock:
            self.state = empty_state()

    # ------------------------------------------------------------------ internals
    def _connection_candidates(self) -> list[str]:
        if self.s.mode == "sim":
            return [f"udpin:127.0.0.1:{self.s.sim_port}"]
        c = self.s.mavlink_connection
        if c and c != "auto":
            return [c]
        seen: list[str] = []
        for p in self.s.serial_candidates:
            if os.path.exists(p):
                real = os.path.realpath(p)
                if real not in [os.path.realpath(x) for x in seen]:
                    seen.append(p)
        return seen

    @staticmethod
    def port_users(dev: str) -> list[str]:
        """Other processes that already have this serial device open (Linux /proc scan).
        Used to enforce a single UART owner, e.g. if the old pi_manual.py is still running."""
        try:
            target = os.path.realpath(dev)
            me = os.getpid()
            users = []
            for pid in os.listdir("/proc"):
                if not pid.isdigit() or int(pid) == me:
                    continue
                fd_dir = f"/proc/{pid}/fd"
                try:
                    for fd in os.listdir(fd_dir):
                        if os.path.realpath(os.path.join(fd_dir, fd)) == target:
                            with open(f"/proc/{pid}/cmdline", "rb") as f:
                                cmd = f.read().replace(b"\0", b" ").decode(errors="replace").strip()
                            users.append(f"PID {pid} ({cmd[:80]})")
                            break
                except (PermissionError, FileNotFoundError, ProcessLookupError):
                    continue
            return users
        except Exception:
            return []

    def _open(self) -> Any:
        cands = self._connection_candidates()
        if not cands:
            self.link_error = "No serial device found (checked: " + ", ".join(self.s.serial_candidates) + ")"
            return None
        for dev in cands:
            try:
                is_net = dev.startswith(("udp", "tcp"))
                if not is_net:
                    users = self.port_users(dev)
                    if users:
                        self.link_error = f"{dev} is already open by {', '.join(users)}. Stop it first (one MAVLink owner)."
                        continue
                conn = mavutil.mavlink_connection(dev, baud=self.s.mavlink_baud, source_system=self.s.gcs_sysid,
                                                  source_component=self.s.gcs_compid, autoreconnect=dev.startswith("tcp"))
                if is_net:
                    self.port = dev
                    return conn
                # Serial: only keep the port if a vehicle heartbeat arrives (same probe idea as pi_manual.py).
                hb = conn.wait_heartbeat(timeout=4)
                if hb is not None:
                    self.port = dev
                    return conn
                conn.close()
                self.link_error = f"{dev}: no heartbeat within 4 s"
            except Exception as exc:  # serial busy, permission denied, unplugged...
                self.link_error = f"{dev}: {exc}"
                log.warning("MAVLink open failed on %s: %s", dev, exc)
        return None

    def _close(self) -> None:
        with self.write_lock:
            conn, self.conn = self.conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        if self._tlog:
            try:
                self._tlog.close()
            except Exception:
                pass
            self._tlog = None

    def _open_tlog(self) -> None:
        if not self.s.record_tlog:
            return
        name = time.strftime("%Y%m%d-%H%M%S") + f"-{self.s.mode}.tlog"
        self.tlog_path = self.s.data_dir / "tlogs" / name
        self._tlog = open(self.tlog_path, "ab")

    def _wait_retry(self) -> None:
        delay = self.backoff.next()
        self.phase = "waiting"
        self.next_retry_at = time.time() + delay
        self._wake.wait(delay)
        self._wake.clear()
        self.next_retry_at = None

    def _run(self) -> None:
        while not self._stop.is_set():
            self.phase = "connecting"
            self.attempts += 1
            conn = self._open()
            if conn is None:
                self.failures += 1
                if self.link_connected:
                    self.events.add("error", "link", f"MAVLink link lost: {self.link_error}")
                self.link_connected = False
                if self._stop.is_set():
                    break
                self._wait_retry()
                continue
            self.phase = "open"
            self.failures = 0
            self.backoff.reset()
            self._reopen.clear()
            self._wake.clear()
            with self.write_lock:
                self.conn = conn
            self.link_connected = True
            self.link_error = ""
            self.connected_since = time.time()
            self.reconnects += 1
            self._rates_requested_for = None
            self._open_tlog()
            self.events.add("info", "link", f"MAVLink port open: {self.port} ({self.s.source_label})")
            is_serial = not self.port.startswith(("udp", "tcp"))
            last_rx = time.time()
            last_hb_tx = 0.0
            try:
                while not self._stop.is_set():
                    now = time.time()
                    if self._reopen.is_set():
                        self._reopen.clear()
                        raise ConnectionError("Operator retry: re-opening a silent link")
                    if now - last_hb_tx >= 1.0:
                        last_hb_tx = now
                        self.send(lambda mav: mav.heartbeat_send(mavlink.MAV_TYPE_GCS, mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0))
                        self._periodic(now)
                    msg = conn.recv_match(blocking=True, timeout=0.2)
                    if msg is None:
                        if is_serial and now - last_rx > 10:
                            raise ConnectionError("No data from serial port for 10 s, re-probing")
                        continue
                    last_rx = time.time()
                    self._handle(msg)
            except Exception as exc:
                self.link_error = str(exc)
                log.warning("MAVLink loop error: %s", exc)
            finally:
                self._close()
                self.link_connected = False
                if not self._stop.is_set():
                    self.events.add("error", "link", f"MAVLink port closed: {self.link_error or 'unknown'}")
                    self.failures += 1
                    self._wait_retry()

    def _periodic(self, now: float) -> None:
        # rx rate over a 5 s window
        self._rate_window = [t for t in self._rate_window if now - t < 5]
        self.rx_rate = len(self._rate_window) / 5.0
        with self.state_lock:
            sysid = self.state["sysid"]
            autopilot = self.state["autopilot"]
            home_known = self.state["home_lat"] is not None
            hb = self.state["last_heartbeat"]
        if sysid is None or hb is None or now - hb > self.s.heartbeat_timeout_s:
            return
        if self.s.request_stream_rates and self._rates_requested_for != sysid and autopilot == mavlink.MAV_AUTOPILOT_ARDUPILOTMEGA:
            self._rates_requested_for = sysid
            for msg_id, interval in STREAM_INTERVALS_US.items():
                self.send(lambda mav, m=msg_id, i=interval: mav.command_long_send(
                    sysid, 1, mavlink.MAV_CMD_SET_MESSAGE_INTERVAL, 0, m, i, 0, 0, 0, 0, 0))
            self.events.add("info", "link", "Requested telemetry message rates (SET_MESSAGE_INTERVAL)")
        if now - self._last_home_request > (30 if home_known else 5):
            self._last_home_request = now
            self.send(lambda mav: mav.command_long_send(sysid, 1, mavlink.MAV_CMD_REQUEST_MESSAGE, 0,
                                                        mavlink.MAVLINK_MSG_ID_HOME_POSITION, 0, 0, 0, 0, 0, 0))

    def _handle(self, msg: Any) -> None:
        mtype = msg.get_type()
        if mtype == "BAD_DATA":
            return
        now = time.time()
        self.rx_count += 1
        self.last_rx = now
        self._rate_window.append(now)
        if self._tlog:
            try:
                self._tlog.write(struct.pack(">Q", int(now * 1e6)) + msg.get_msgbuf())
            except Exception:
                pass
        sysid, compid = msg.get_srcSystem(), msg.get_srcComponent()
        d = msg.to_dict()
        with self.state_lock:
            evs = apply_message(self.state, mtype, d, sysid, compid, now)
            vehicle_sysid = self.state["sysid"]
        for e in evs:
            self.events.add(e["severity"], e["category"], e["message"])
        if vehicle_sysid is not None and sysid != vehicle_sysid:
            return
        with self.subs_lock:
            subs = list(self.subs)
        for types, q in subs:
            if mtype in types:
                try:
                    q.put_nowait((mtype, d, sysid, compid))
                except queue.Full:
                    pass
        for fn in self.listeners:
            try:
                fn(mtype, d, sysid, compid)
            except Exception:
                log.exception("listener failed")
