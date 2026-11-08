from __future__ import annotations

from backend.app.contracts import SystemHealth


class SystemHealthService:
    def __init__(self) -> None:
        self.state = SystemHealth(
            processing_mode="onboard",
            failover_mode="auto",
            active_pipeline="onboard-primary",
            backend_connected=True,
            raspberry_pi_connected=True,
            wifi_dongle_connected=True,
            mavlink_connected=False,
            camera_connected=False,
            yolo_loaded=True,
            planner_ready=True,
            onboard_pipeline_healthy=True,
            offboard_pipeline_ready=True,
            video_latency_ms=245.0,
            telemetry_latency_ms=92.0,
            last_heartbeat_age_ms=999.0,
            warnings=["Awaiting MAVLink heartbeat", "Camera stream not attached"],
        )

    def get(self) -> SystemHealth:
        return self.state

    def report_mavlink_state(self, *, connected: bool, heartbeat_age_ms: float) -> SystemHealth:
        self.state.mavlink_connected = connected
        self.state.last_heartbeat_age_ms = heartbeat_age_ms
        if connected:
            self.state.backend_connected = True
        return self.state

    def _apply_mode_metrics(self) -> None:
        if self.state.processing_mode == "offboard":
            self.state.active_pipeline = "offboard-primary"
            self.state.video_latency_ms = 340.0
            self.state.telemetry_latency_ms = 125.0
        else:
            self.state.active_pipeline = "onboard-primary"
            self.state.video_latency_ms = 245.0
            self.state.telemetry_latency_ms = 92.0

    def _refresh_failover(self) -> None:
        self.state.warnings = [
            warning for warning in self.state.warnings if warning != "Onboard pipeline unavailable, switched to offboard fallback"
        ]

        should_fallback = (
            self.state.processing_mode == "onboard"
            and self.state.failover_mode == "auto"
            and self.state.offboard_pipeline_ready
            and (
                not self.state.onboard_pipeline_healthy
                or not self.state.raspberry_pi_connected
                or not self.state.wifi_dongle_connected
            )
        )

        if should_fallback:
            self.state.active_pipeline = "offboard-fallback"
            self.state.video_latency_ms = 365.0
            self.state.telemetry_latency_ms = 138.0
            self.state.warnings.insert(0, "Onboard pipeline unavailable, switched to offboard fallback")
            return

        self._apply_mode_metrics()

    def set_mode(self, processing_mode: str) -> SystemHealth:
        if processing_mode not in {"onboard", "offboard"}:
            raise ValueError("Invalid onboard mode")
        self.state.processing_mode = processing_mode
        self._refresh_failover()
        return self.state

    def set_failover_mode(self, failover_mode: str) -> SystemHealth:
        if failover_mode not in {"manual", "auto"}:
            raise ValueError("Invalid failover mode")
        self.state.failover_mode = failover_mode
        self._refresh_failover()
        return self.state

    def report_onboard_status(
        self,
        *,
        raspberry_pi_connected: bool | None = None,
        wifi_dongle_connected: bool | None = None,
        onboard_pipeline_healthy: bool | None = None,
        camera_connected: bool | None = None,
    ) -> SystemHealth:
        if raspberry_pi_connected is not None:
            self.state.raspberry_pi_connected = raspberry_pi_connected
        if wifi_dongle_connected is not None:
            self.state.wifi_dongle_connected = wifi_dongle_connected
        if onboard_pipeline_healthy is not None:
            self.state.onboard_pipeline_healthy = onboard_pipeline_healthy
        if camera_connected is not None:
            self.state.camera_connected = camera_connected

        self._refresh_failover()
        return self.state
