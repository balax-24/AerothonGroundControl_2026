from __future__ import annotations

from backend.app.contracts import MissionDraft, MissionExecutionState, MissionWaypoint, make_id, utc_now
from backend.app.services.logs import MissionLogService
from backend.app.services.mavlink_bridge import MavlinkBridgeService
from backend.app.services.planner import AStarPlanner
from backend.app.services.telemetry import TelemetryService


class MissionService:
    def __init__(
        self,
        telemetry_service: TelemetryService,
        log_service: MissionLogService,
        planner: AStarPlanner,
        bridge_service: MavlinkBridgeService | None = None,
    ) -> None:
        self.telemetry_service = telemetry_service
        self.log_service = log_service
        self.planner = planner
        self.bridge_service = bridge_service
        self.execution = MissionExecutionState(
            mission_id=None,
            status="idle",
            active_waypoint_index=None,
            progress_percent=0.0,
            started_at=None,
            updated_at=utc_now(),
        )
        self.current_draft = MissionDraft(
            id=make_id("mission"),
            name="Aerothon staging mission",
            status="draft",
            created_at=utc_now(),
            source="planner",
            waypoints=[],
            preview_path=[],
            target=None,
            notes=["Waiting for QR scan or manual target confirmation"],
        )
        self.blocked_zones = [
            {"lat": 13.0859, "lon": 80.2737, "radius": 0.0008},
            {"lat": 13.0864, "lon": 80.2751, "radius": 0.0006},
        ]

    def _compose_preview_path(self, points: list[dict[str, float]]) -> list[dict[str, float]]:
        if len(points) < 2:
            return points
        preview: list[dict[str, float]] = [points[0]]
        for start, goal in zip(points, points[1:]):
            route, error = self.planner.plan(start, goal, self.blocked_zones)
            if error or not route:
                preview.append(goal)
                continue
            preview.extend(route[1:])
        return preview

    def _build_waypoints(self, source: str, target: dict[str, float], alt: float = 30.0) -> list[MissionWaypoint]:
        home = self.telemetry_service.get().home
        return [
            MissionWaypoint(
                id=make_id("wp"),
                lat=home["lat"],
                lon=home["lon"],
                alt=0.0,
                source=source,
                status="planned",
                sequence=0,
            ),
            MissionWaypoint(
                id=make_id("wp"),
                lat=target["lat"],
                lon=target["lon"],
                alt=alt,
                source=source,
                status="planned",
                sequence=1,
            ),
            MissionWaypoint(
                id=make_id("wp"),
                lat=home["lat"],
                lon=home["lon"],
                alt=0.0,
                source=source,
                status="planned",
                sequence=2,
            ),
        ]

    def get_draft(self) -> MissionDraft:
        return self.current_draft

    def get_execution(self) -> MissionExecutionState:
        return self.execution

    def update_waypoints(self, waypoints_payload: list[dict[str, float]], source: str = "planner") -> MissionDraft:
        if len(waypoints_payload) < 2:
            raise ValueError("At least two waypoints are required")
        waypoints: list[MissionWaypoint] = []
        geo_points: list[dict[str, float]] = []
        for index, item in enumerate(waypoints_payload):
            waypoint = MissionWaypoint(
                id=item.get("id", make_id("wp")),
                lat=float(item["lat"]),
                lon=float(item["lon"]),
                alt=float(item.get("alt", 30.0)),
                source=source,
                status="planned",
                sequence=index,
            )
            waypoints.append(waypoint)
            geo_points.append({"lat": waypoint.lat, "lon": waypoint.lon})

        self.current_draft.waypoints = waypoints
        self.current_draft.preview_path = self._compose_preview_path(geo_points)
        self.current_draft.target = geo_points[1] if len(geo_points) > 1 else geo_points[0]
        self.current_draft.source = source
        self.current_draft.status = "planned"
        self.current_draft.notes = ["Waypoints edited from web map", "Awaiting operator confirmation"]
        self.telemetry_service.attach_waypoints(waypoints)
        self.log_service.add("info", "operator", "Mission waypoints updated from website", {"count": len(waypoints)})
        return self.current_draft

    def sync_from_vehicle(self) -> MissionDraft:
        if not self.bridge_service:
            raise ValueError("Vehicle mission sync is unavailable")
        waypoints = self.bridge_service.download_mission()
        if not waypoints:
            raise ValueError("No mission items were downloaded from the vehicle")
        geo_points = [{"lat": waypoint.lat, "lon": waypoint.lon} for waypoint in waypoints]
        self.current_draft = MissionDraft(
            id=make_id("mission"),
            name="Vehicle mission sync",
            status="uploaded",
            created_at=utc_now(),
            source="mp",
            waypoints=waypoints,
            preview_path=self._compose_preview_path(geo_points),
            target=geo_points[1] if len(geo_points) > 1 else geo_points[0],
            notes=["Downloaded from vehicle via MAVLink", "Synchronized into web mission editor"],
        )
        self.telemetry_service.attach_waypoints(waypoints)
        self.execution.mission_id = self.current_draft.id
        self.execution.status = "uploaded"
        self.execution.updated_at = utc_now()
        self.log_service.add("info", "mission", "Mission downloaded from vehicle", {"count": len(waypoints)})
        return self.current_draft

    def create_manual_draft(self, name: str, lat: float, lon: float, alt: float = 30.0) -> MissionDraft:
        target = {"lat": lat, "lon": lon}
        route, error = self.planner.plan(self.telemetry_service.get().home, target, self.blocked_zones)
        if error:
            raise ValueError(error)

        self.current_draft = MissionDraft(
            id=make_id("mission"),
            name=name,
            status="planned",
            created_at=utc_now(),
            source="manual",
            waypoints=self._build_waypoints("manual", target, alt),
            preview_path=route,
            target=target,
            notes=["Manual target waypoint created", "Awaiting operator confirmation"],
        )
        self.telemetry_service.attach_waypoints(self.current_draft.waypoints)
        self.log_service.add("info", "mission", "Manual mission draft created", {"missionId": self.current_draft.id})
        return self.current_draft

    def create_qr_draft(self, lat: float, lon: float, raw_value: str) -> MissionDraft:
        target = {"lat": lat, "lon": lon}
        route, error = self.planner.plan(self.telemetry_service.get().home, target, self.blocked_zones)
        if error:
            raise ValueError(error)

        self.current_draft = MissionDraft(
            id=make_id("mission"),
            name="QR-guided target acquisition",
            status="planned",
            created_at=utc_now(),
            source="qr",
            waypoints=self._build_waypoints("qr", target),
            preview_path=route,
            target=target,
            notes=[f"QR source: {raw_value}", "Draft generated automatically from scan"],
        )
        self.execution = MissionExecutionState(
            mission_id=self.current_draft.id,
            status="draft",
            active_waypoint_index=None,
            progress_percent=0.0,
            started_at=None,
            updated_at=utc_now(),
        )
        self.telemetry_service.attach_waypoints(self.current_draft.waypoints)
        self.telemetry_service.update_status("Draft ready", None, "QR mission draft queued for confirmation")
        self.log_service.add("info", "vision", "QR generated a mission draft", {"missionId": self.current_draft.id})
        return self.current_draft

    def confirm_draft(self) -> MissionDraft:
        self.current_draft.status = "confirmed"
        for waypoint in self.current_draft.waypoints:
            waypoint.status = "confirmed"
        self.execution.status = "draft"
        self.execution.updated_at = utc_now()
        self.log_service.add("info", "operator", "Mission draft confirmed", {"missionId": self.current_draft.id})
        return self.current_draft

    def upload_draft(self) -> MissionDraft:
        if self.bridge_service:
            self.bridge_service.upload_mission(self.current_draft.waypoints)
        self.current_draft.status = "uploaded"
        for waypoint in self.current_draft.waypoints:
            waypoint.status = "uploaded"
        self.execution = MissionExecutionState(
            mission_id=self.current_draft.id,
            status="uploaded",
            active_waypoint_index=0,
            progress_percent=5.0,
            started_at=None,
            updated_at=utc_now(),
        )
        self.telemetry_service.update_status("Mission uploaded", 0, "Mission uploaded to bridge queue")
        self.log_service.add("info", "mission", "Mission uploaded through bridge", {"missionId": self.current_draft.id})
        return self.current_draft

    def start_mission(self) -> MissionExecutionState:
        if self.bridge_service:
            self.bridge_service.start_mission()
        self.execution.status = "active"
        self.execution.started_at = self.execution.started_at or utc_now()
        self.execution.updated_at = utc_now()
        self.execution.active_waypoint_index = 1
        self.execution.progress_percent = 48.0
        self.telemetry_service.update_status("En route to target", 1, "Mission active")
        self.log_service.add("info", "mission", "Mission started", {"missionId": self.current_draft.id})
        return self.execution

    def pause_mission(self) -> MissionExecutionState:
        if self.bridge_service:
            self.bridge_service.pause_mission()
        self.execution.status = "paused"
        self.execution.updated_at = utc_now()
        self.telemetry_service.update_status("Mission paused", self.execution.active_waypoint_index, "Operator pause requested")
        self.log_service.add("warning", "operator", "Mission paused", {"missionId": self.current_draft.id})
        return self.execution

    def rtl(self) -> MissionExecutionState:
        if self.bridge_service:
            self.bridge_service.rtl()
        self.execution.status = "rtl"
        self.execution.active_waypoint_index = len(self.current_draft.waypoints) - 1
        self.execution.progress_percent = 78.0
        self.execution.updated_at = utc_now()
        self.telemetry_service.update_status("Return to launch", self.execution.active_waypoint_index, "RTL command staged")
        self.log_service.add("warning", "mission", "Return-to-launch requested", {"missionId": self.current_draft.id})
        return self.execution
