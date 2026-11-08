from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:10]}"


@dataclass
class MissionWaypoint:
    id: str
    lat: float
    lon: float
    alt: float
    source: Literal["manual", "qr", "planner", "mp"]
    status: Literal["draft", "planned", "confirmed", "uploaded", "active", "reached"]
    sequence: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MissionDraft:
    id: str
    name: str
    status: Literal["draft", "planned", "confirmed", "uploaded", "active", "paused", "rtl", "completed", "aborted", "failsafe"]
    created_at: str
    source: Literal["manual", "qr", "planner", "mp"]
    waypoints: list[MissionWaypoint] = field(default_factory=list)
    preview_path: list[dict[str, float]] = field(default_factory=list)
    target: dict[str, float] | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["waypoints"] = [waypoint.to_dict() for waypoint in self.waypoints]
        return payload


@dataclass
class MissionExecutionState:
    mission_id: str | None
    status: Literal["idle", "draft", "uploaded", "active", "paused", "rtl", "completed", "aborted", "failsafe"]
    active_waypoint_index: int | None
    progress_percent: float
    started_at: str | None
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DetectionEvent:
    id: str
    class_name: str
    confidence: float
    bbox: dict[str, float]
    frame_time: str
    stream_source: str
    lat: float | None = None
    lon: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class QrScanEvent:
    id: str
    raw_value: str
    parsed_lat: float | None
    parsed_lon: float | None
    timestamp: str
    confidence: float
    source_frame_id: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SystemHealth:
    processing_mode: Literal["onboard", "offboard"]
    failover_mode: Literal["manual", "auto"]
    active_pipeline: Literal["onboard-primary", "offboard-primary", "offboard-fallback"]
    backend_connected: bool
    raspberry_pi_connected: bool
    wifi_dongle_connected: bool
    mavlink_connected: bool
    camera_connected: bool
    yolo_loaded: bool
    planner_ready: bool
    onboard_pipeline_healthy: bool
    offboard_pipeline_ready: bool
    video_latency_ms: float
    telemetry_latency_ms: float
    last_heartbeat_age_ms: float
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MissionLogEntry:
    id: str
    timestamp: str
    level: Literal["info", "warning", "critical"]
    category: Literal["mission", "telemetry", "vision", "system", "operator"]
    message: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class VehicleControlState:
    available_modes: list[str]
    current_mode: str
    last_command: str
    guided_target: dict[str, float] | None = None
    takeoff_altitude: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class VehicleParameter:
    name: str
    value: float
    unit: str
    category: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class VehicleTelemetry:
    timestamp: str
    latitude: float
    longitude: float
    altitude: float
    ground_speed: float
    heading: float
    roll: float
    pitch: float
    battery_percent: float
    voltage: float
    gps_fix: int
    satellites_visible: int
    armed: bool
    flight_mode: str
    mission_status: str
    ekf_ok: bool
    link_quality: float
    last_message: str
    home: dict[str, float]
    target: dict[str, float] | None = None
    active_waypoint_index: int | None = None
    mission_waypoints: list[MissionWaypoint] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["mission_waypoints"] = [waypoint.to_dict() for waypoint in self.mission_waypoints]
        return payload
