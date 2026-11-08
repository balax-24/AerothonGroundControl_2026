from backend.app.services.logs import MissionLogService
from backend.app.services.mavlink_bridge import MavlinkBridgeService
from backend.app.services.parameters import ParameterService
from backend.app.services.system import SystemHealthService
from backend.app.services.telemetry import TelemetryService


def test_parameter_update_changes_value() -> None:
    service = ParameterService(MissionLogService())

    parameter = service.set("RTL_ALT", 1800.0)

    assert parameter.value == 1800.0


def test_unknown_parameter_raises_error() -> None:
    service = ParameterService(MissionLogService())

    try:
        service.set("UNKNOWN_PARAM", 1.0)
    except ValueError as exc:
        assert "Unknown parameter" in str(exc)
    else:
        raise AssertionError("Expected ValueError for unknown parameter")


def test_parameter_list_uses_bridge_cache_when_available() -> None:
    bridge = MavlinkBridgeService(TelemetryService(), SystemHealthService(), MissionLogService())
    bridge.parameter_cache = {"RTL_ALT": 1800.0}
    service = ParameterService(MissionLogService(), bridge)

    parameters = {item.name: item for item in service.list()}

    assert parameters["RTL_ALT"].value == 1800.0
