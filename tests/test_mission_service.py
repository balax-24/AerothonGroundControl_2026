from backend.app.services.logs import MissionLogService
from backend.app.services.mission import MissionService
from backend.app.services.planner import AStarPlanner
from backend.app.services.telemetry import TelemetryService


def build_service() -> MissionService:
    return MissionService(TelemetryService(), MissionLogService(), AStarPlanner(grid_step=0.00025))


def test_qr_draft_requires_confirmation_before_upload() -> None:
    service = build_service()

    draft = service.create_qr_draft(13.0875, 80.2765, "TARGET=13.0875,80.2765")

    assert draft.status == "planned"
    assert service.get_execution().status == "draft"

    confirmed = service.confirm_draft()
    uploaded = service.upload_draft()

    assert confirmed.status == "uploaded"
    assert uploaded.status == "uploaded"


def test_start_and_rtl_update_execution_state() -> None:
    service = build_service()
    service.create_manual_draft("Demo", 13.0878, 80.2772)
    service.confirm_draft()
    service.upload_draft()

    active = service.start_mission()
    assert active.status == "active"

    rtl = service.rtl()

    assert rtl.status == "rtl"


def test_update_waypoints_rebuilds_draft() -> None:
    service = build_service()

    draft = service.update_waypoints(
        [
            {"lat": 13.0827, "lon": 80.2707, "alt": 0},
            {"lat": 13.0868, "lon": 80.2759, "alt": 30},
            {"lat": 13.0879, "lon": 80.2771, "alt": 28},
            {"lat": 13.0827, "lon": 80.2707, "alt": 0},
        ]
    )

    assert len(draft.waypoints) == 4
    assert draft.notes[0] == "Waypoints edited from web map"
    assert len(draft.preview_path) >= 4
