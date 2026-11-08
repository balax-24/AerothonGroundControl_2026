"""Flight recording (SQLite samples + breadcrumb track), mission clock and export formats."""
from __future__ import annotations

import csv
import io
import json
import threading
import time
from collections import deque
from typing import Any

from .store import SAMPLE_COLUMNS, Store


class MissionClock:
    """Rulebook: each team has a 15-minute window, starting when throttle is raised for takeoff.
    Auto-start fires on the first sign of takeoff while armed (climb or altitude), and the
    operator can start/stop/reset it manually. Display only: it never commands the vehicle."""

    def __init__(self, limit_s: float = 900) -> None:
        self.limit_s = limit_s
        self.running = False
        self.started_at: float | None = None
        self.accumulated = 0.0
        self.auto = True
        self.auto_started = False
        self.lock = threading.Lock()

    def start(self) -> None:
        with self.lock:
            if not self.running:
                self.running = True
                self.started_at = time.time()

    def stop(self) -> None:
        with self.lock:
            if self.running and self.started_at:
                self.accumulated += time.time() - self.started_at
            self.running = False
            self.started_at = None

    def reset(self) -> None:
        with self.lock:
            self.running = False
            self.started_at = None
            self.accumulated = 0.0
            self.auto_started = False

    def elapsed(self) -> float:
        with self.lock:
            run = time.time() - self.started_at if self.running and self.started_at else 0.0
            return self.accumulated + run

    def observe(self, vehicle: dict[str, Any], fresh: bool) -> str | None:
        """Auto start/stop from telemetry. Returns an event message when it changes state."""
        if not self.auto or not fresh:
            return None
        armed = bool(vehicle.get("armed"))
        alt = vehicle.get("alt_rel") or 0.0
        climb = vehicle.get("climb") or 0.0
        if armed and not self.running and not self.auto_started and (alt > 0.5 or climb > 0.3):
            self.start()
            self.auto_started = True
            return "Mission clock started (takeoff detected)"
        if not armed and self.running and self.auto_started:
            self.stop()
            return f"Mission clock stopped at {self.elapsed():.0f}s (disarmed)"
        return None

    def status(self) -> dict[str, Any]:
        el = self.elapsed()
        return {"running": self.running, "elapsed_s": round(el, 1), "limit_s": self.limit_s,
                "remaining_s": round(self.limit_s - el, 1), "auto": self.auto}


class Recorder:
    def __init__(self, store: Store, source: str) -> None:
        self.store = store
        self.source = source
        self.flight_id: int | None = None
        self.disarmed_since: float | None = None
        self.track: deque = deque(maxlen=20000)
        self.manual = False
        self.lock = threading.Lock()

    def clear_track(self) -> None:
        with self.lock:
            self.track.clear()

    def track_points(self, since: float = 0.0) -> list[list[float]]:
        with self.lock:
            return [p for p in self.track if p[3] > since]

    def start_manual(self, note: str = "") -> int:
        self.manual = True
        if self.flight_id is None:
            self.flight_id = self.store.start_flight(self.source, note or "manual")
        return self.flight_id

    def stop_manual(self) -> None:
        self.manual = False
        if self.flight_id is not None:
            self.store.end_flight(self.flight_id)
            self.flight_id = None

    def observe(self, v: dict[str, Any], position_valid: bool, now: float) -> str | None:
        msg = None
        armed = bool(v.get("armed"))
        if armed and self.flight_id is None:
            self.flight_id = self.store.start_flight(self.source, "auto (armed)")
            msg = f"Flight recording #{self.flight_id} started"
        if not armed and self.flight_id is not None and not self.manual:
            self.disarmed_since = self.disarmed_since or now
            if now - self.disarmed_since > 5:
                self.store.end_flight(self.flight_id)
                msg = f"Flight recording #{self.flight_id} stopped"
                self.flight_id = None
                self.disarmed_since = None
        elif armed:
            self.disarmed_since = None
        if position_valid:
            pt = [v["lat"], v["lon"], v.get("alt_rel") or 0.0, now]
            with self.lock:
                last = self.track[-1] if self.track else None
                if not last or abs(last[0] - pt[0]) > 2e-6 or abs(last[1] - pt[1]) > 2e-6 or abs(last[2] - pt[2]) > 0.3:
                    self.track.append(pt)
        if self.flight_id is not None:
            row = {c: v.get(c) for c in SAMPLE_COLUMNS}
            row["heading"] = v.get("heading")
            row["wp_seq"] = v.get("wp_current")
            row["armed"] = 1 if armed else 0
            if not position_valid:
                row["lat"] = row["lon"] = None
            self.store.add_sample(self.flight_id, now, row)
        return msg


def samples_csv(samples: list[dict]) -> str:
    buf = io.StringIO()
    cols = ["ts", "iso_time"] + SAMPLE_COLUMNS
    w = csv.writer(buf)
    w.writerow(cols)
    for s in samples:
        w.writerow([s["ts"], time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(s["ts"]))] + [s.get(c) for c in SAMPLE_COLUMNS])
    return buf.getvalue()


def samples_kml(samples: list[dict], name: str) -> str:
    coords = " ".join(f"{s['lon']:.7f},{s['lat']:.7f},{(s['alt_rel'] or 0):.1f}" for s in samples if s.get("lat") is not None)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>{name}</name>
<Style id="t"><LineStyle><color>ff00a5ff</color><width>3</width></LineStyle></Style>
<Placemark><name>{name}</name><styleUrl>#t</styleUrl><LineString><altitudeMode>relativeToGround</altitudeMode>
<coordinates>{coords}</coordinates></LineString></Placemark></Document></kml>
"""


def samples_geojson(samples: list[dict], name: str) -> str:
    coords = [[s["lon"], s["lat"], s.get("alt_rel") or 0] for s in samples if s.get("lat") is not None]
    return json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": name}, "geometry": {"type": "LineString", "coordinates": coords}}]})
