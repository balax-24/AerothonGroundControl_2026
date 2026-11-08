"""Wires every service together and runs the telemetry publish loop."""
from __future__ import annotations

import logging
import secrets
import threading
import time
from typing import Any

from . import connectivity as C
from . import geo
from .applog import Events
from .camera import Camera
from .config import Settings
from .hub import Hub
from .link import MavLink
from .mission import Fence, Limits, Plan, wire_to_fence
from .ops import Commands, MissionTransfer, Params, failsafe_checklist
from .recorder import MissionClock, Recorder
from .store import Store
from .telemetry import DEFAULT_THRESHOLDS, compute_warnings

log = logging.getLogger("gcs.runtime")


class Runtime:
    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self.started = time.time()
        self.store = Store(settings.data_dir / "gcs.sqlite3")
        self.hub = Hub()
        self.events = Events(self.store, self.hub)
        self.link = MavLink(settings, self.events, self.hub)
        self.transfer = MissionTransfer(self.link, self.events, self.hub)
        self.commands = Commands(self.link, self.events)
        self.params = Params(self.link, self.events, self.hub, settings.data_dir / "params")
        self.camera = Camera(settings)
        self.clock = MissionClock()
        self.recorder = Recorder(self.store, settings.source_label)
        self.sim = None
        self._stop = threading.Event()
        self._active_warnings: set[str] = set()
        self.last_payload: dict[str, Any] = {}
        th = dict(DEFAULT_THRESHOLDS)
        th.update(self.store.get_kv("thresholds", {}) or {})
        self.thresholds = th
        self.clock.limit_s = float(th["mission_time_s"])
        self.limits = Limits(**(self.store.get_kv("limits", {}) or {}))
        # Changes whenever this backend starts or the data source is switched. Commands must quote it,
        # so a confirmation dialog opened before a restart/switch can never be replayed afterwards.
        self.session_id = secrets.token_hex(8)
        self._mode_lock = threading.Lock()
        saved = self.store.get_kv("connection_settings", {}) or {}
        self.conn_settings = {"pi_host": saved.get("pi_host", settings.pi_host),
                              "pi_ssh_port": int(saved.get("pi_ssh_port", settings.pi_ssh_port)),
                              "pi_gcs_port": int(saved.get("pi_gcs_port", settings.pi_gcs_port))}
        self.connections = C.ConnectionManager(on_change=self._connection_changed)
        self._register_connections()

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self.s.mode == "sim":
            from .sim_vehicle import SimVehicle
            self.sim = SimVehicle(self.s.sim_home_lat, self.s.sim_home_lon, self.s.sim_port).start()
            self.events.add("warning", "system", "SIMULATED vehicle started: data shown is not from real hardware")
        self.link.start()
        self.camera.start()
        self.connections.start()
        threading.Thread(target=self._loop, name="telemetry-publisher", daemon=True).start()
        self.events.add("info", "system", f"GCS backend started in {self.s.source_label} mode; vehicle commands "
                                          f"{'ENABLED' if self.s.allow_vehicle_commands else 'disabled'}")

    def stop(self) -> None:
        self._stop.set()
        try:
            self.events.add("info", "system", "GCS backend shutting down")
        except Exception:
            pass
        if self.recorder.flight_id is not None:
            self.store.end_flight(self.recorder.flight_id)
        self.connections.stop()
        self.link.stop()
        self.camera.stop()
        if self.sim:
            self.sim.stop()
        self.store.close()

    # ------------------------------------------------------------------ fence used for live checks
    def active_fence(self) -> dict | None:
        """Prefer the fence confirmed on the vehicle; otherwise the working plan's fence (labelled)."""
        wire = self.transfer.vehicle_copies.get("fence")
        if wire:
            return wire_to_fence(wire).model_dump() | {"origin": "vehicle"}
        plan = self.store.get_kv("active_plan")
        if plan and plan.get("fence"):
            f = Fence.model_validate(plan["fence"]).model_dump()
            if f["inclusion"] or f["exclusions"] or f["circle"]:
                return f | {"origin": "plan (not confirmed on vehicle)"}
        return None

    def fence_on_vehicle(self) -> bool | None:
        wire = self.transfer.vehicle_copies.get("fence")
        if wire is None:
            return None
        return any(w["command"] == 5001 for w in wire)

    def failsafes(self) -> list[dict]:
        return failsafe_checklist(self.params.flat(), self.fence_on_vehicle())

    def set_thresholds(self, values: dict[str, Any]) -> dict:
        for k, v in values.items():
            if k in DEFAULT_THRESHOLDS and isinstance(v, (int, float)):
                self.thresholds[k] = float(v)
        self.store.set_kv("thresholds", self.thresholds)
        self.clock.limit_s = float(self.thresholds["mission_time_s"])
        self.events.add("info", "settings", "Warning thresholds updated", values)
        return self.thresholds

    def set_limits(self, values: dict[str, Any]) -> Limits:
        self.limits = Limits(**(self.limits.model_dump() | values))
        self.store.set_kv("limits", self.limits.model_dump())
        return self.limits

    # ------------------------------------------------------------------ status payload
    def status(self) -> dict[str, Any]:
        snap = self.link.snapshot()
        v = snap["vehicle"]
        fence = self.active_fence()
        g = geo.evaluate_position(v["lat"] if snap["fresh"]["position_valid"] else None, v["lon"], fence)
        clock = self.clock.status()
        warnings = compute_warnings(v, snap["fresh"], self.thresholds, snap["link"]["connected"], g, clock)
        if self.s.mode == "offline":  # no flight controller by design: not an alarm
            warnings = [w for w in warnings if w["code"] != "no_link"]
        home_dist = None
        if snap["fresh"]["position_valid"] and v["home_lat"] is not None:
            home_dist = round(geo.haversine_m(v["lat"], v["lon"], v["home_lat"], v["home_lon"]), 1)
        return {**snap, "geo": g, "fence_origin": fence.get("origin") if fence else None, "clock": clock,
                "warnings": warnings, "home_distance_m": home_dist,
                "recording": self.recorder.flight_id, "transfer": self.transfer.status,
                "camera": self.camera.status(), "params": self.params.status,
                "commands_enabled": self.s.allow_vehicle_commands, "session_id": self.session_id,
                "role": self.s.role, "connections": self.connections.snapshot(),
                "vehicle_copies": self.transfer.copies_meta()}

    def _loop(self) -> None:
        last_rec = 0.0
        while not self._stop.wait(0.2):
            try:
                st = self.status()
                now = st["now"]
                v = st["vehicle"]
                hb_ok = st["fresh"]["heartbeat_ok"]
                msg = self.clock.observe(v, hb_ok)
                if msg:
                    self.events.add("info", "clock", msg)
                if now - last_rec >= 0.5:
                    last_rec = now
                    if hb_ok:
                        msg = self.recorder.observe(v, st["fresh"]["position_valid"], now)
                        if msg:
                            self.events.add("info", "recorder", msg)
                codes = {w["code"] for w in st["warnings"] if w["level"] == "critical"}
                for w in st["warnings"]:
                    if w["level"] == "critical" and w["code"] not in self._active_warnings:
                        self.events.add("error", "warning", w["message"])
                for code in self._active_warnings - codes:
                    self.events.add("info", "warning", f"Cleared: {code}")
                self._active_warnings = codes
                self.last_payload = st
                self.hub.publish("telemetry", st)
            except Exception:
                log.exception("telemetry loop error")

    # ------------------------------------------------------------------ connections
    def _register_connections(self) -> None:
        s = self.s
        bo = lambda: C.Backoff(s.retry_base_s, s.retry_max_s)  # noqa: E731
        pi_monitored = lambda: s.role == "laptop" and bool(self.conn_settings["pi_host"])  # noqa: E731
        self.connections.register(C.Subsystem(
            "pi_ssh", "Raspberry Pi (SSH)", self._probe_pi_ssh, interval_ok=max(s.health_interval_s, 10.0),
            backoff=bo(), enabled=pi_monitored, retry_wait=0))
        self.connections.register(C.Subsystem(
            "pi_service", "Pi GCS service", self._probe_pi_service, interval_ok=s.health_interval_s,
            backoff=bo(), enabled=pi_monitored, retry_wait=0))
        self.connections.register(C.Subsystem(
            "mavlink", "Flight controller (MAVLink)", self._probe_mavlink, kind="observed",
            kick=lambda: self.link.request_retry(), retry_wait=6.0, enabled=lambda: s.mode != "offline"))
        self.connections.register(C.Subsystem(
            "camera", "SIYI camera video", self._probe_camera, kind="observed",
            kick=lambda: self.camera.video.reconnect() if self.camera.video else None, retry_wait=8.0,
            enabled=lambda: self.camera.mode == "builtin"))
        self.connections.register(C.Subsystem(
            "tiles", "Map tiles (internet)", self._probe_tiles, interval_ok=s.tile_check_s,
            backoff=C.Backoff(max(5.0, s.retry_base_s), max(120.0, s.retry_max_s)), retry_wait=0, actionable=True))

    def _probe_pi_ssh(self) -> C.Result:
        if self.s.role == "pi":
            return C.Result(C.CONNECTED, "This GCS backend runs on the Pi")
        return C.probe_ssh(self.conn_settings["pi_host"], self.conn_settings["pi_ssh_port"])

    def _probe_pi_service(self) -> C.Result:
        if self.s.role == "pi":
            return C.Result(C.CONNECTED, "This GCS backend is the Pi service", last_data=time.time())
        r = C.probe_pi_service(self.conn_settings["pi_host"], self.conn_settings["pi_gcs_port"])
        ssh = self.connections.subs.get("pi_ssh")
        if r.category == "service_stopped" and ssh and ssh.state == C.CONNECTED:
            r.detail = "The Pi is reachable (SSH answers) but the GCS service is not running"
        return r

    def _probe_mavlink(self) -> C.Result:
        if self.s.mode == "offline":
            return C.Result(C.DISCONNECTED, "OFFLINE mode: no flight controller. Use the Pi GCS for live data, "
                                            "or switch to the simulator.", "offline")
        snap = self.link.snapshot()
        lk, fr = snap["link"], snap["fresh"]
        sim = self.s.mode == "sim"
        last_hb = snap["vehicle"].get("last_heartbeat")
        info = {"port": lk["port"], "source": snap["source"], "rx_rate": lk["rx_rate"], "loss_pct": lk["loss_pct"],
                "attempts": lk["attempts"], "next_retry_in": lk["next_retry_in"], "epoch": lk["epoch"]}
        causes_no_port = ["Flight controller USB cable unplugged or the X7+ is not powered",
                          "Another program holds the port (old pi_manual.py, Mission Planner, mavproxy)",
                          "The user is not in the dialout group (log out/in after install)"]
        if not lk["connected"]:
            state = C.RETRYING if lk["phase"] == "connecting" and lk["failures"] else (
                C.CONNECTING if lk["phase"] in ("connecting", "idle") else C.DISCONNECTED)
            cat = "busy" if "already open" in (lk["error"] or "") else "no_device" if "No serial device" in (lk["error"] or "") else "no_link"
            return C.Result(state, lk["error"] or "Connecting…", cat, causes_no_port, info)
        if last_hb is None:
            return C.Result(C.DISCONNECTED, f"Port {lk['port']} is open but no vehicle heartbeat has arrived",
                            "no_heartbeat", ["Wrong port or baud rate", "The flight controller is still booting",
                                             "MAVLink is not enabled on this port"], info)
        if not fr["heartbeat_ok"]:
            return C.Result(C.DISCONNECTED, f"Heartbeat lost {fr['heartbeat_age']:.0f} s ago"
                            + (" (simulated link)" if sim else ""), "heartbeat_lost",
                            ["Cable or telemetry link interrupted", "Flight controller rebooting or unpowered"],
                            info | {"simulated": sim}, last_hb)
        if sim:
            return C.Result(C.SIMULATED, "Built-in simulator: data is NOT from the real aircraft", "", [], info, last_hb)
        if lk["loss_pct"] > 10:
            return C.Result(C.DEGRADED, f"Heartbeat OK but {lk['loss_pct']}% packet loss", "lossy",
                            ["Loose cable or electrical noise", "Telemetry radio at range limit"], info, last_hb)
        return C.Result(C.CONNECTED, f"Heartbeat OK on {lk['port']} ({snap['source']})", "", [], info, last_hb)

    def _probe_camera(self) -> C.Result:
        cam = self.camera
        if cam.mode != "builtin" or not cam.video:
            reason = cam.off_reason or ("External player: not monitored by the GCS" if cam.mode == "external" else "Camera off")
            return C.Result(C.DISCONNECTED, reason, "disabled")
        v = cam.video.status()
        simulated = self.s.mode == "sim" and bool(self.s.sim_video_source)
        info = {"source": v["source"], "frames": v["frames"], "restarts": v["restarts"], "attempts": v["attempts"],
                "next_retry_in": v["next_retry_in"], "gimbal_sdk": bool(cam.gimbal and cam.gimbal.status()["sdk_responding"])}
        last = v["last_frame"]
        if v["ok"]:
            return C.Result(C.SIMULATED if simulated else C.CONNECTED,
                            ("Simulated test video" if simulated else f"Video OK ({v['source']})"), "", [], info, last)
        causes = ["Camera Ethernet cable unplugged or camera unpowered",
                  "Pi Ethernet address is not 192.168.144.10 (Deploy-GCS sets it)",
                  "Another program is reading the RTSP stream"]
        if v["category"] == "ffmpeg_missing":
            return C.Result(C.ERROR, v["error"], "ffmpeg_missing", ["ffmpeg is not installed (sudo apt install ffmpeg)"], info, last)
        if v["frame_age"] is not None and v["frame_age"] < 15:
            return C.Result(C.DEGRADED, f"Video stalled for {v['frame_age']:.0f} s", "stalled", causes, info, last)
        if v["phase"] == "connecting":
            return C.Result(C.RETRYING if v["attempts"] > 1 else C.CONNECTING, "Connecting to the camera stream…",
                            "", causes, info, last)
        return C.Result(C.DISCONNECTED, v["error"] or "No video", "no_video", causes, info, last)

    def _probe_tiles(self) -> C.Result:
        return C.probe_tiles(self.s.tile_check_url, self._cached_tiles)

    def _cached_tiles(self) -> int:
        root = self.s.data_dir / "tiles"
        n = 0
        if root.is_dir():
            for _ in root.rglob("*.png"):
                n += 1
                if n >= 5000:
                    break
        return n

    def report_tile(self, ok_upstream: bool, detail: str = "") -> None:
        """Called by the tile proxy: a real upstream failure/success updates the map state at once."""
        sub = self.connections.subs["tiles"]
        if ok_upstream and sub.state != C.CONNECTED:
            sub.next_at = 0  # confirm with a proper check soon
        elif not ok_upstream and sub.state == C.CONNECTED:
            n = self._cached_tiles()
            self.connections._record(sub, C.Result(C.DEGRADED if n else C.DISCONNECTED,
                                                   f"Tile download failed: {detail[:120]}", "offline_cached" if n else "offline",
                                                   ["No internet on the computer running this backend"], {"cached": n}), time.time())
            sub.next_at = time.time() + sub.backoff.next()

    def _connection_changed(self, sub: C.Subsystem, prev_state: str, prev_cat: str) -> None:
        """Log each failure episode once (not every retry) and each recovery once."""
        if not sub.enabled() or sub.state in (C.CONNECTING, C.RETRYING):
            return
        key = (sub.state, sub.category)
        last = getattr(sub, "_logged", None)
        if key == last:
            return
        ok_now = sub.state in C.OK_STATES
        if ok_now and (last is None or last[0] in C.OK_STATES):
            sub._logged = key  # first OK or OK->OK change (e.g. DEGRADED->CONNECTED) is not an event
            if last is not None and last[0] != sub.state:
                self.events.add("info", "connection", f"{sub.label}: {sub.state} ({sub.detail})")
            return
        sub._logged = key
        if ok_now:
            self.events.add("info", "connection", f"{sub.label}: recovered, {sub.state} ({sub.detail})")
        else:
            self.events.add("warning", "connection", f"{sub.label}: {sub.state} ({sub.detail})")

    def set_connection_settings(self, values: dict[str, Any]) -> dict[str, Any]:
        new = dict(self.conn_settings)
        if "pi_host" in values:
            new["pi_host"] = C.validate_host(values["pi_host"]) if str(values["pi_host"]).strip() else ""
        if "pi_ssh_port" in values:
            new["pi_ssh_port"] = C.validate_port(values["pi_ssh_port"], "SSH port")
        if "pi_gcs_port" in values:
            new["pi_gcs_port"] = C.validate_port(values["pi_gcs_port"], "GCS port")
        self.conn_settings = new
        self.store.set_kv("connection_settings", new)
        for name in ("pi_ssh", "pi_service"):
            sub = self.connections.subs[name]
            sub.backoff.reset()
            sub.failures = 0
            sub.next_at = 0
        self.events.add("info", "settings", f"Connection settings saved: Pi {new['pi_host'] or '(not monitored)'} "
                                            f"SSH {new['pi_ssh_port']} GCS {new['pi_gcs_port']}")
        return new

    # ------------------------------------------------------------------ explicit mode switch (laptop only)
    def switch_mode(self, target: str) -> dict[str, Any]:
        """OFFLINE <-> SIMULATED only, on a laptop backend. Never touches a real flight controller:
        a live/SITL backend refuses (see Settings.mode_switch_allowed)."""
        if not self.s.mode_switch_allowed:
            raise PermissionError("This backend is connected to a real flight controller (or SITL); "
                                  "it never switches to simulated data. Run the laptop simulator instead.")
        if target not in ("offline", "sim"):
            raise ValueError("mode must be offline or sim")
        with self._mode_lock:
            if target == self.s.mode:
                return {"mode": self.s.mode, "source": self.s.source_label, "changed": False}
            old = self.s.source_label
            if self.recorder.flight_id is not None:
                self.store.end_flight(self.recorder.flight_id)
                self.recorder.flight_id = None
            self.link.stop()
            if self.sim:
                self.sim.stop()
                self.sim = None
            self.camera.stop()
            self.transfer.vehicle_copies.clear()
            self.transfer.copies_info.clear()
            self.s.mode = target
            self.session_id = secrets.token_hex(8)
            self.recorder.source = self.s.source_label
            self.recorder.clear_track()
            if target == "sim":
                from .sim_vehicle import SimVehicle
                self.sim = SimVehicle(self.s.sim_home_lat, self.s.sim_home_lon, self.s.sim_port).start()
            self.link.restart()
            self.camera = Camera(self.s)
            self.camera.start()
            self.connections.subs["mavlink"].failures = 0
            self.events.add("warning", "system", f"Operator switched data source {old} -> {self.s.source_label}"
                            + (": data shown is NOT from real hardware" if target == "sim" else ""))
            return {"mode": self.s.mode, "source": self.s.source_label, "changed": True}
