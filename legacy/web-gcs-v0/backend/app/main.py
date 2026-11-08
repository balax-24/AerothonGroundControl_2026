from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from backend.app.services.event_bus import EventBus
from backend.app.services.control import VehicleControlService
from backend.app.services.logs import MissionLogService
from backend.app.services.mavlink_bridge import MavlinkBridgeService
from backend.app.services.mission import MissionService
from backend.app.services.parameters import ParameterService
from backend.app.services.planner import AStarPlanner
from backend.app.services.qr import QrService
from backend.app.services.system import SystemHealthService
from backend.app.services.telemetry import TelemetryService
from backend.app.services.vision import VisionService

event_bus = EventBus()
telemetry_service = TelemetryService()
log_service = MissionLogService()
planner = AStarPlanner()
qr_service = QrService()
system_service = SystemHealthService()
vision_service = VisionService()
bridge_service = MavlinkBridgeService(telemetry_service, system_service, log_service)
mission_service = MissionService(telemetry_service, log_service, planner, bridge_service)
control_service = VehicleControlService(telemetry_service, log_service, bridge_service)
parameter_service = ParameterService(log_service, bridge_service)


def print_startup_banner() -> None:
    print(
        """
============================================================
 AEROTHON DRONE WEB GCS
 Website made by Balaharrish
 Single-website drone control, telemetry, mission, and AI ops
============================================================
 Backend API: http://127.0.0.1:8000
 Frontend UI: start with `npm run dev` inside `frontend/`
 MAVLink mode: set MAVLINK_ENABLED=1 for real vehicle bridge
============================================================
""".strip()
    )


async def background_broadcast_loop() -> None:
    while True:
        live_link = bridge_service.poll()
        if not live_link:
            telemetry_service.mark_simulation()
        telemetry = telemetry_service.tick().to_dict()
        telemetry["execution"] = mission_service.get_execution().to_dict()
        await event_bus.publish("telemetry", telemetry)

        detection = vision_service.tick().to_dict()
        await event_bus.publish(
            "video-events",
            {
                "type": "detection",
                "payload": detection,
            },
        )
        await asyncio.sleep(1.0)


@asynccontextmanager
async def lifespan(_: FastAPI):
    print_startup_banner()
    bridge_service.connect()
    loop = asyncio.create_task(background_broadcast_loop())
    try:
        yield
    finally:
        loop.cancel()
        bridge_service.disconnect()


app = FastAPI(title="Aerothon Ground Control API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/dashboard/bootstrap")
async def dashboard_bootstrap() -> dict:
    return {
        "telemetry": telemetry_service.get().to_dict(),
        "missionDraft": mission_service.get_draft().to_dict(),
        "missionExecution": mission_service.get_execution().to_dict(),
        "detections": [entry.to_dict() for entry in vision_service.list()],
        "logs": [entry.to_dict() for entry in log_service.list()],
        "systemHealth": system_service.get().to_dict(),
        "controlState": control_service.get_state().to_dict(),
        "parameters": [entry.to_dict() for entry in parameter_service.list()],
        "blockedZones": mission_service.blocked_zones,
    }


@app.get("/api/system/health")
async def system_health() -> dict:
    return system_service.get().to_dict()


@app.post("/api/system/mode/{mode}")
async def set_mode(mode: str) -> dict:
    try:
        state = system_service.set_mode(mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_service.add("info", "system", f"Execution mode changed to {mode}")
    return state.to_dict()


@app.post("/api/system/failover/{mode}")
async def set_failover_mode(mode: str) -> dict:
    try:
        state = system_service.set_failover_mode(mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_service.add("info", "system", f"Failover mode changed to {mode}")
    return state.to_dict()


@app.post("/api/system/onboard-status")
async def report_onboard_status(payload: dict) -> dict:
    state = system_service.report_onboard_status(
        raspberry_pi_connected=payload.get("raspberryPiConnected"),
        wifi_dongle_connected=payload.get("wifiDongleConnected"),
        onboard_pipeline_healthy=payload.get("onboardPipelineHealthy"),
        camera_connected=payload.get("cameraConnected"),
    )
    log_service.add("info", "system", "Onboard status updated", payload)
    return state.to_dict()


@app.get("/api/system/mavlink")
async def mavlink_status() -> dict:
    return bridge_service.status()


@app.post("/api/system/mavlink/connect")
async def mavlink_connect(payload: dict) -> dict:
    bridge_service.configure(
        connection_string=payload.get("connectionString"),
        baud_rate=int(payload["baudRate"]) if payload.get("baudRate") else None,
        enabled=True,
    )
    connected = bridge_service.connect()
    return {"bridgeStatus": bridge_service.status(), "connected": connected}


@app.post("/api/system/mavlink/disconnect")
async def mavlink_disconnect() -> dict:
    bridge_service.disconnect()
    bridge_service.configure(enabled=False)
    return {"bridgeStatus": bridge_service.status(), "connected": False}


@app.get("/api/mission/draft")
async def get_mission_draft() -> dict:
    return mission_service.get_draft().to_dict()


@app.post("/api/mission/draft/manual")
async def create_manual_mission(payload: dict) -> dict:
    try:
        draft = mission_service.create_manual_draft(
            name=payload.get("name", "Manual mission"),
            lat=float(payload["lat"]),
            lon=float(payload["lon"]),
            alt=float(payload.get("alt", 30.0)),
        )
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=f"Missing field: {exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await event_bus.publish("telemetry", {"missionDraft": draft.to_dict()})
    return draft.to_dict()


@app.post("/api/mission/draft/waypoints")
async def update_mission_waypoints(payload: dict) -> dict:
    try:
        draft = mission_service.update_waypoints(list(payload["waypoints"]), source=str(payload.get("source", "planner")))
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=f"Missing field: {exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await event_bus.publish("telemetry", {"missionDraft": draft.to_dict()})
    return {"missionDraft": draft.to_dict()}


@app.post("/api/mission/sync-from-vehicle")
async def sync_mission_from_vehicle() -> dict:
    try:
        draft = mission_service.sync_from_vehicle()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await event_bus.publish("telemetry", {"missionDraft": draft.to_dict(), "missionExecution": mission_service.get_execution().to_dict()})
    return {"missionDraft": draft.to_dict(), "missionExecution": mission_service.get_execution().to_dict()}


@app.post("/api/mission/qr-import")
async def qr_import(payload: dict) -> dict:
    qr_event = qr_service.parse(
        raw_value=str(payload.get("rawValue", "")),
        source_frame_id=str(payload.get("sourceFrameId", "manual-frame")),
        confidence=float(payload.get("confidence", 0.9)),
    )
    if qr_event.parsed_lat is None or qr_event.parsed_lon is None:
        raise HTTPException(status_code=400, detail="QR payload did not contain valid coordinates")

    draft = mission_service.create_qr_draft(qr_event.parsed_lat, qr_event.parsed_lon, qr_event.raw_value)
    event_payload = {
        "type": "qr",
        "payload": qr_event.to_dict(),
        "missionDraft": draft.to_dict(),
    }
    await event_bus.publish("video-events", event_payload)
    return {
        "qrEvent": qr_event.to_dict(),
        "missionDraft": draft.to_dict(),
    }


@app.post("/api/mission/confirm")
async def confirm_mission() -> dict:
    draft = mission_service.confirm_draft()
    return {"missionDraft": draft.to_dict()}


@app.post("/api/mission/upload")
async def upload_mission() -> dict:
    draft = mission_service.upload_draft()
    return {"missionDraft": draft.to_dict(), "missionExecution": mission_service.get_execution().to_dict()}


@app.post("/api/mission/start")
async def start_mission() -> dict:
    execution = mission_service.start_mission()
    return {"missionExecution": execution.to_dict()}


@app.post("/api/mission/pause")
async def pause_mission() -> dict:
    execution = mission_service.pause_mission()
    return {"missionExecution": execution.to_dict()}


@app.post("/api/mission/rtl")
async def rtl_mission() -> dict:
    execution = mission_service.rtl()
    return {"missionExecution": execution.to_dict()}


@app.get("/api/mission/logs")
async def mission_logs() -> list[dict]:
    return [entry.to_dict() for entry in log_service.list()]


@app.get("/api/vehicle/control-state")
async def vehicle_control_state() -> dict:
    return control_service.get_state().to_dict()


@app.post("/api/vehicle/arm")
async def arm_vehicle() -> dict:
    return {"controlState": control_service.arm().to_dict(), "telemetry": telemetry_service.get().to_dict()}


@app.post("/api/vehicle/disarm")
async def disarm_vehicle() -> dict:
    return {"controlState": control_service.disarm().to_dict(), "telemetry": telemetry_service.get().to_dict()}


@app.post("/api/vehicle/mode")
async def set_vehicle_mode(payload: dict) -> dict:
    try:
        state = control_service.set_mode(str(payload["mode"]))
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=f"Missing field: {exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"controlState": state.to_dict(), "telemetry": telemetry_service.get().to_dict()}


@app.post("/api/vehicle/takeoff")
async def takeoff_vehicle(payload: dict) -> dict:
    try:
        state = control_service.takeoff(float(payload.get("altitudeM", 15.0)))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"controlState": state.to_dict(), "telemetry": telemetry_service.get().to_dict()}


@app.post("/api/vehicle/land")
async def land_vehicle() -> dict:
    return {"controlState": control_service.land().to_dict(), "telemetry": telemetry_service.get().to_dict()}


@app.post("/api/vehicle/hold")
async def hold_vehicle() -> dict:
    return {"controlState": control_service.hold().to_dict(), "telemetry": telemetry_service.get().to_dict()}


@app.post("/api/vehicle/rtl")
async def vehicle_rtl() -> dict:
    return {"controlState": control_service.rtl().to_dict(), "telemetry": telemetry_service.get().to_dict()}


@app.post("/api/vehicle/guided-goto")
async def guided_goto_vehicle(payload: dict) -> dict:
    try:
        state = control_service.guided_goto(
            lat=float(payload["lat"]),
            lon=float(payload["lon"]),
            alt=float(payload.get("alt", 25.0)),
        )
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=f"Missing field: {exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"controlState": state.to_dict(), "telemetry": telemetry_service.get().to_dict()}


@app.get("/api/vehicle/parameters")
async def vehicle_parameters() -> list[dict]:
    return [entry.to_dict() for entry in parameter_service.list()]


@app.post("/api/vehicle/parameters/{name}")
async def set_vehicle_parameter(name: str, payload: dict) -> dict:
    try:
        parameter = parameter_service.set(name, float(payload["value"]))
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=f"Missing field: {exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"parameter": parameter.to_dict(), "parameters": [entry.to_dict() for entry in parameter_service.list()]}


@app.websocket("/ws/telemetry")
async def telemetry_ws(websocket: WebSocket) -> None:
    await websocket.accept()
    queue = event_bus.subscribe("telemetry")
    await websocket.send_json(
        {
            "telemetry": telemetry_service.get().to_dict(),
            "missionDraft": mission_service.get_draft().to_dict(),
            "missionExecution": mission_service.get_execution().to_dict(),
            "systemHealth": system_service.get().to_dict(),
            "controlState": control_service.get_state().to_dict(),
        }
    )
    try:
        while True:
            payload = await queue.get()
            await websocket.send_json(payload)
    except WebSocketDisconnect:
        event_bus.unsubscribe("telemetry", queue)


@app.websocket("/ws/video-events")
async def video_events_ws(websocket: WebSocket) -> None:
    await websocket.accept()
    queue = event_bus.subscribe("video-events")
    try:
        while True:
            payload = await queue.get()
            await websocket.send_json(payload)
    except WebSocketDisconnect:
        event_bus.unsubscribe("video-events", queue)
