from backend.app.services.control import VehicleControlService
from backend.app.services.logs import MissionLogService
from backend.app.services.telemetry import TelemetryService


def build_service() -> VehicleControlService:
    return VehicleControlService(TelemetryService(), MissionLogService())


def test_arm_and_mode_commands_update_state() -> None:
    service = build_service()

    service.disarm()
    state = service.arm()
    assert state.last_command == "ARM"

    guided = service.set_mode("GUIDED")

    assert guided.current_mode == "GUIDED"


def test_guided_goto_updates_target() -> None:
    service = build_service()

    state = service.guided_goto(13.0881, 80.2777, 30.0)

    assert state.guided_target is not None
    assert state.guided_target["lat"] == 13.0881
    assert state.current_mode == "GUIDED"
