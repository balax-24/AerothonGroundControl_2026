from __future__ import annotations

from backend.app.contracts import VehicleControlState, utc_now
from backend.app.services.mavlink_bridge import MavlinkBridgeService
from backend.app.services.logs import MissionLogService
from backend.app.services.telemetry import TelemetryService


class VehicleControlService:
    def __init__(self, telemetry_service: TelemetryService, log_service: MissionLogService, bridge_service: MavlinkBridgeService | None = None) -> None:
        self.telemetry_service = telemetry_service
        self.log_service = log_service
        self.bridge_service = bridge_service
        self.state = VehicleControlState(
            available_modes=["STABILIZE", "GUIDED", "AUTO", "LOITER", "RTL", "LAND"],
            current_mode=telemetry_service.get().flight_mode,
            last_command="Ground control ready",
        )

    def get_state(self) -> VehicleControlState:
        self.state.current_mode = self.telemetry_service.get().flight_mode
        return self.state

    def _log(self, message: str, metadata: dict | None = None) -> None:
        self.log_service.add("info", "operator", message, metadata or {})

    def arm(self) -> VehicleControlState:
        telemetry = self.telemetry_service.get()
        if self.bridge_service and self.bridge_service.arm():
            telemetry.last_message = "Vehicle armed through MAVLink bridge"
        telemetry.armed = True
        telemetry.mission_status = "Armed and ready"
        telemetry.timestamp = utc_now()
        self.state.last_command = "ARM"
        self._log("Vehicle armed from website")
        return self.get_state()

    def disarm(self) -> VehicleControlState:
        telemetry = self.telemetry_service.get()
        if self.bridge_service and self.bridge_service.disarm():
            telemetry.last_message = "Vehicle disarmed through MAVLink bridge"
        telemetry.armed = False
        telemetry.ground_speed = 0.0
        telemetry.mission_status = "Disarmed"
        telemetry.timestamp = utc_now()
        self.state.last_command = "DISARM"
        self._log("Vehicle disarmed from website")
        return self.get_state()

    def set_mode(self, mode: str) -> VehicleControlState:
        if mode not in self.state.available_modes:
            raise ValueError(f"Unsupported mode: {mode}")
        telemetry = self.telemetry_service.get()
        if self.bridge_service:
            self.bridge_service.set_mode(mode)
        telemetry.flight_mode = mode
        telemetry.last_message = f"Flight mode changed to {mode}"
        telemetry.timestamp = utc_now()
        self.state.current_mode = mode
        self.state.last_command = f"MODE:{mode}"
        self._log("Flight mode changed", {"mode": mode})
        return self.get_state()

    def takeoff(self, altitude_m: float) -> VehicleControlState:
        if altitude_m <= 0:
            raise ValueError("Takeoff altitude must be positive")
        telemetry = self.telemetry_service.get()
        if self.bridge_service:
            self.bridge_service.takeoff(altitude_m)
        telemetry.armed = True
        telemetry.flight_mode = "GUIDED"
        telemetry.altitude = altitude_m
        telemetry.ground_speed = max(telemetry.ground_speed, 3.0)
        telemetry.mission_status = f"Takeoff to {altitude_m:.1f}m"
        telemetry.last_message = "Takeoff command staged from website"
        telemetry.timestamp = utc_now()
        self.state.current_mode = "GUIDED"
        self.state.last_command = "TAKEOFF"
        self.state.takeoff_altitude = altitude_m
        self._log("Takeoff initiated", {"altitudeM": altitude_m})
        return self.get_state()

    def land(self) -> VehicleControlState:
        telemetry = self.telemetry_service.get()
        if self.bridge_service:
            self.bridge_service.land()
        telemetry.flight_mode = "LAND"
        telemetry.ground_speed = 1.5
        telemetry.mission_status = "Landing"
        telemetry.last_message = "Landing command staged from website"
        telemetry.timestamp = utc_now()
        self.state.current_mode = "LAND"
        self.state.last_command = "LAND"
        self._log("Landing initiated from website")
        return self.get_state()

    def hold(self) -> VehicleControlState:
        telemetry = self.telemetry_service.get()
        if self.bridge_service:
            self.bridge_service.hold()
        telemetry.flight_mode = "LOITER"
        telemetry.ground_speed = 0.0
        telemetry.mission_status = "Holding position"
        telemetry.last_message = "Loiter/hold command staged from website"
        telemetry.timestamp = utc_now()
        self.state.current_mode = "LOITER"
        self.state.last_command = "HOLD"
        self._log("Hold command issued from website")
        return self.get_state()

    def rtl(self) -> VehicleControlState:
        telemetry = self.telemetry_service.get()
        if self.bridge_service:
            self.bridge_service.rtl()
        telemetry.flight_mode = "RTL"
        telemetry.mission_status = "Return to launch"
        telemetry.last_message = "RTL command staged from website"
        telemetry.timestamp = utc_now()
        self.state.current_mode = "RTL"
        self.state.last_command = "RTL"
        self._log("RTL command issued from website")
        return self.get_state()

    def guided_goto(self, lat: float, lon: float, alt: float) -> VehicleControlState:
        telemetry = self.telemetry_service.get()
        if self.bridge_service:
            self.bridge_service.guided_goto(lat, lon, alt)
        telemetry.flight_mode = "GUIDED"
        telemetry.target = {"lat": lat, "lon": lon}
        telemetry.altitude = alt
        telemetry.ground_speed = max(telemetry.ground_speed, 5.0)
        telemetry.mission_status = "Guided goto active"
        telemetry.last_message = "Guided goto staged from website"
        telemetry.timestamp = utc_now()
        self.state.current_mode = "GUIDED"
        self.state.last_command = "GUIDED_GOTO"
        self.state.guided_target = {"lat": lat, "lon": lon, "alt": alt}
        self._log("Guided goto command issued", {"lat": lat, "lon": lon, "alt": alt})
        return self.get_state()
