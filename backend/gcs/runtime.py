"""Wires every service together and runs the telemetry publish loop."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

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

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self.s.mode == "sim":
            from .sim_vehicle import SimVehicle
            self.sim = SimVehicle(self.s.sim_home_lat, self.s.sim_home_lon, self.s.sim_port).start()
            self.events.add("warning", "system", "SIMULATED vehicle started: data shown is not from real hardware")
        self.link.start()
        self.camera.start()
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
        home_dist = None
        if snap["fresh"]["position_valid"] and v["home_lat"] is not None:
            home_dist = round(geo.haversine_m(v["lat"], v["lon"], v["home_lat"], v["home_lon"]), 1)
        return {**snap, "geo": g, "fence_origin": fence.get("origin") if fence else None, "clock": clock,
                "warnings": warnings, "home_distance_m": home_dist,
                "recording": self.recorder.flight_id, "transfer": self.transfer.status,
                "camera": self.camera.status(), "params": self.params.status,
                "commands_enabled": self.s.allow_vehicle_commands}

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
