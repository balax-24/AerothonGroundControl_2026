from __future__ import annotations

import math
import time

from backend.app.contracts import VehicleTelemetry, utc_now


class TelemetryService:
    def __init__(self) -> None:
        self._phase = 0.0
        self._last_tick = time.monotonic()
        self._live_link = False
        self.state = VehicleTelemetry(
            timestamp=utc_now(),
            latitude=13.0827,
            longitude=80.2707,
            altitude=18.0,
            ground_speed=8.5,
            heading=52.0,
            roll=1.4,
            pitch=-0.8,
            battery_percent=84.0,
            voltage=15.8,
            gps_fix=4,
            satellites_visible=17,
            armed=True,
            flight_mode="AUTO",
            mission_status="Draft ready",
            ekf_ok=True,
            link_quality=0.91,
            last_message="Waiting for mission confirmation",
            home={"lat": 13.0827, "lon": 80.2707},
            target={"lat": 13.0875, "lon": 80.2765},
        )

    def get(self) -> VehicleTelemetry:
        return self.state

    def attach_waypoints(self, waypoints) -> None:
        self.state.mission_waypoints = list(waypoints)
        if self.state.mission_waypoints:
            first = self.state.mission_waypoints[-1]
            self.state.target = {"lat": first.lat, "lon": first.lon}

    def mark_live(self, message: str | None = None) -> None:
        self._live_link = True
        self.state.timestamp = utc_now()
        if message:
            self.state.last_message = message

    def mark_simulation(self) -> None:
        self._live_link = False

    def update_status(self, status: str, active_waypoint_index: int | None = None, message: str | None = None) -> None:
        self.state.timestamp = utc_now()
        self.state.mission_status = status
        self.state.active_waypoint_index = active_waypoint_index
        if message:
            self.state.last_message = message

    def tick(self) -> VehicleTelemetry:
        if self._live_link:
            self.state.timestamp = utc_now()
            return self.state

        now = time.monotonic()
        delta = now - self._last_tick
        self._last_tick = now
        self._phase += delta
        self.state.timestamp = utc_now()
        self.state.heading = (self.state.heading + delta * 4.5) % 360
        self.state.roll = math.sin(self._phase * 0.8) * 5
        self.state.pitch = math.cos(self._phase * 0.7) * 4
        self.state.altitude = 18 + math.sin(self._phase * 0.4) * 2
        self.state.ground_speed = 8.5 + math.sin(self._phase * 0.9) * 1.2
        self.state.link_quality = max(0.55, min(0.99, self.state.link_quality + math.sin(self._phase * 0.3) * 0.01))
        self.state.last_message = "Simulation fallback active"
        return self.state
