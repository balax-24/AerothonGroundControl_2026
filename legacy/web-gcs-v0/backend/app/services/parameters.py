from __future__ import annotations

from backend.app.contracts import VehicleParameter
from backend.app.services.mavlink_bridge import MavlinkBridgeService
from backend.app.services.logs import MissionLogService


class ParameterService:
    def __init__(self, log_service: MissionLogService, bridge_service: MavlinkBridgeService | None = None) -> None:
        self.log_service = log_service
        self.bridge_service = bridge_service
        self.parameters = {
            "WPNAV_SPEED": VehicleParameter("WPNAV_SPEED", 850.0, "cm/s", "navigation", "Waypoint navigation speed"),
            "RTL_ALT": VehicleParameter("RTL_ALT", 1500.0, "cm", "safety", "Return-to-launch altitude"),
            "FENCE_ENABLE": VehicleParameter("FENCE_ENABLE", 1.0, "bool", "safety", "Fence enable state"),
            "BATT_LOW_VOLT": VehicleParameter("BATT_LOW_VOLT", 14.4, "V", "battery", "Low-voltage threshold"),
            "ANGLE_MAX": VehicleParameter("ANGLE_MAX", 3500.0, "cdeg", "attitude", "Maximum lean angle"),
            "LAND_SPEED": VehicleParameter("LAND_SPEED", 50.0, "cm/s", "landing", "Landing descent speed"),
        }

    def list(self) -> list[VehicleParameter]:
        if self.bridge_service:
            values = self.bridge_service.list_parameters(list(self.parameters.keys()))
            for name, value in values.items():
                if name in self.parameters:
                    self.parameters[name].value = value
        return list(self.parameters.values())

    def set(self, name: str, value: float) -> VehicleParameter:
        if name not in self.parameters:
            raise ValueError(f"Unknown parameter: {name}")
        if self.bridge_service:
            self.bridge_service.set_parameter(name, value)
        self.parameters[name].value = value
        self.log_service.add("info", "operator", "Vehicle parameter updated from website", {"name": name, "value": value})
        return self.parameters[name]
