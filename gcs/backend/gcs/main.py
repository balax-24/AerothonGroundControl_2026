"""FastAPI application: HTTP API, WebSocket telemetry and the built frontend.

Run:  python -m gcs.main      (or: uvicorn gcs.main:app --host 0.0.0.0 --port 8000)
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import re
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import connectivity as C
from . import mission as M
from . import pihealth
from .applog import ring, setup_logging
from .config import Settings, settings as default_settings
from .recorder import samples_csv, samples_geojson, samples_kml
from .runtime import Runtime
from .telemetry import DEFAULT_THRESHOLDS

log = logging.getLogger("gcs.api")
SAFE_NAME = re.compile(r"^[A-Za-z0-9 _.-]{1,80}$")
VERSION = "1.1.0"


class Confirm(BaseModel):
    confirm: bool = False


class Guard(BaseModel):
    """What the operator's screen showed when they confirmed. A command is refused if the backend
    restarted, the data source was switched, or the MAVLink link re-opened since then, so an old
    confirmation can never be replayed after a reconnect."""
    session_id: Optional[str] = None
    link_epoch: Optional[int] = None
    nonce: Optional[str] = None


class UploadReq(Guard):
    plan: M.Plan
    parts: list[str] = ["mission"]
    confirm: bool = False
    armed_ack: bool = False


class PartReq(Guard):
    part: str = "mission"
    confirm: bool = False


class CommandReq(Guard):
    action: str
    confirm: bool = False
    mode: Optional[str] = None
    alt: Optional[float] = None
    seq: Optional[int] = None
    servo: Optional[int] = None
    pwm: Optional[int] = None


class ParamSetReq(BaseModel):
    name: str
    value: float
    confirm: bool = False


class SaveReq(BaseModel):
    name: str
    plan: M.Plan


class ImportReq(BaseModel):
    filename: str
    text: str


class TemplateReq(BaseModel):
    home: list[float]
    heading_deg: float = 0
    corridor_start_m: float = 10
    corridor_length_m: float = 30
    delivery_offset_m: float = 15
    payload_servo: int = 9
    release_pwm: int = 1900


class TextReq(BaseModel):
    text: str


class DetectionReq(BaseModel):
    kind: str
    value: str
    note: str = ""
    snapshot: bool = False


class NoteReq(BaseModel):
    message: str
    severity: str = "info"


class ServiceReq(BaseModel):
    name: str
    confirm: bool = False


class GimbalMove(BaseModel):
    yaw: float = 0
    pitch: float = 0


class FaultReq(BaseModel):
    kind: str
    seconds: float = 10


class ConnSettingsReq(BaseModel):
    pi_host: Optional[str] = None
    pi_ssh_port: Optional[int] = None
    pi_gcs_port: Optional[int] = None


class ModeReq(BaseModel):
    mode: str
    confirm: bool = False


def create_app(s: Settings | None = None) -> FastAPI:
    s = s or default_settings
    setup_logging(s.data_dir)
    rt = Runtime(s)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        rt.hub.attach(asyncio.get_running_loop())
        rt.start()
        if s.token_was_generated:
            # Only a generated one-time token is printed; a configured GCS_TOKEN is never written to logs.
            print(f"GCS_TOKEN not set. One-time URL for this run: http://<pi-address>:{s.port}/?token={s.token}", flush=True)
        log.info("AeroTHON GCS %s ready in %s mode on port %s (open /?token=<GCS_TOKEN>)", VERSION, s.source_label, s.port)
        yield
        rt.stop()

    app = FastAPI(title="AeroTHON GCS", version=VERSION, lifespan=lifespan)
    app.state.rt = rt

    # ------------------------------------------------------------------ auth
    def auth(request: Request) -> None:
        tok = request.headers.get("x-gcs-token") or request.query_params.get("token") or ""
        import secrets as _s
        if not _s.compare_digest(tok, s.token):
            raise HTTPException(401, "Missing or invalid token. Open the GCS with ?token=<GCS_TOKEN>.")

    def admin(request: Request) -> None:
        if not s.admin_token:
            raise HTTPException(403, "Management actions are disabled (GCS_ADMIN_TOKEN is not set)")
        import secrets as _s
        if not _s.compare_digest(request.headers.get("x-gcs-admin", ""), s.admin_token):
            raise HTTPException(403, "Admin token required")

    A = [Depends(auth)]

    def need_link() -> None:
        if not rt.link.link_connected:
            raise HTTPException(409, "No MAVLink connection")
        if not rt.link.snapshot()["fresh"]["heartbeat_ok"]:
            raise HTTPException(409, "No current vehicle heartbeat")

    def need_confirm(c: bool) -> None:
        if not c:
            raise HTTPException(400, "This action needs explicit operator confirmation (confirm=true)")

    import collections as _collections
    seen_nonces: _collections.deque = _collections.deque(maxlen=500)
    nonce_lock = threading.Lock()

    def need_fresh(g: Guard, required: bool) -> None:
        """Reject a command confirmed against an older backend session or MAVLink link."""
        if g.session_id is None and g.link_epoch is None:
            if required:
                raise HTTPException(428, "Command must include session_id and link_epoch from the current status")
            return
        if g.session_id != rt.session_id:
            raise HTTPException(409, "The GCS restarted or the data source changed since this was confirmed. "
                                     "Check the vehicle state and issue the command again.")
        if g.link_epoch is not None and g.link_epoch != rt.link.reconnects:
            raise HTTPException(409, "The MAVLink link reconnected since this was confirmed. "
                                     "Check the vehicle state and issue the command again.")
        if g.nonce:
            with nonce_lock:
                if g.nonce in seen_nonces:
                    raise HTTPException(409, "This command was already sent once; it is not repeated.")
                seen_nonces.append(g.nonce)

    # ------------------------------------------------------------------ status/config
    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "version": VERSION, "mode": s.source_label, "role": s.role, "time": time.time()}

    @app.get("/api/config", dependencies=A)
    def config() -> dict:
        return {"version": VERSION, "mode": s.mode, "source": s.source_label,
                "commands_enabled": s.allow_vehicle_commands, "param_writes_enabled": allow_param_writes(),
                "management_enabled": bool(s.admin_token), "allowed_services": s.allowed_services,
                "thresholds": rt.thresholds, "threshold_defaults": DEFAULT_THRESHOLDS, "limits": rt.limits.model_dump(),
                "camera_mode": s.camera_mode, "camera_external_url": s.camera_external_url,
                "heartbeat_timeout_s": s.heartbeat_timeout_s, "stale_position_s": s.stale_position_s,
                "modes": rt.commands.mode_names(),
                "commands": {str(k): {"name": v[0], "position": v[1], "params": v[2]} for k, v in M.SUPPORTED_COMMANDS.items()},
                "sim_home": [s.sim_home_lat, s.sim_home_lon],
                "role": s.role, "mode_switch_allowed": s.mode_switch_allowed,
                "connection": connection_info()}

    def connection_info() -> dict:
        """Connection details safe to show in the browser: no tokens, passwords or keys."""
        cam = rt.camera
        return {**rt.conn_settings, "retry_base_s": s.retry_base_s, "retry_max_s": s.retry_max_s,
                "health_interval_s": s.health_interval_s,
                "mavlink_connection": "built-in simulator (UDP)" if s.mode == "sim" else (
                    "none (OFFLINE)" if s.mode == "offline" else s.mavlink_connection),
                "mavlink_baud": s.mavlink_baud, "mavlink_port": rt.link.port,
                "camera_mode": cam.mode, "camera_source": cam.source.split("@")[-1] if cam.mode == "builtin" else "",
                "camera_stream_path": "/api/camera/stream" if cam.video else "",
                "camera_off_reason": cam.off_reason, "gimbal": f"{s.siyi_ip}:{s.siyi_sdk_port}" if cam.gimbal else ""}

    def allow_param_writes() -> bool:
        import os
        return os.environ.get("ALLOW_PARAM_WRITES", "false").lower() in ("1", "true", "yes", "on")

    @app.get("/api/status", dependencies=A)
    def status() -> dict:
        return rt.status()

    @app.put("/api/settings/thresholds", dependencies=A)
    def put_thresholds(values: dict[str, float]) -> dict:
        return rt.set_thresholds(values)

    @app.put("/api/settings/limits", dependencies=A)
    def put_limits(values: dict[str, float]) -> dict:
        return rt.set_limits(values).model_dump()

    # ------------------------------------------------------------------ websocket
    @app.websocket("/ws")
    async def ws(websocket: WebSocket, token: str = Query("")) -> None:
        import secrets as _s
        if not _s.compare_digest(token, s.token):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        q = rt.hub.subscribe()
        try:
            await websocket.send_text(json.dumps({"type": "hello", "ts": time.time(),
                                                  "data": {"version": VERSION, "source": s.source_label}}, default=str))
            if rt.last_payload:
                await websocket.send_text(json.dumps({"type": "telemetry", "ts": time.time(), "data": rt.last_payload}, default=str))
            while True:
                try:
                    text = await asyncio.wait_for(q.get(), timeout=5)
                except asyncio.TimeoutError:
                    text = json.dumps({"type": "ping", "ts": time.time()})
                await websocket.send_text(text)
        except (WebSocketDisconnect, RuntimeError, ConnectionError):
            pass
        finally:
            rt.hub.unsubscribe(q)

    # ------------------------------------------------------------------ track / events / logs
    @app.get("/api/track", dependencies=A)
    def track(since: float = 0) -> dict:
        return {"points": rt.recorder.track_points(since)}

    @app.post("/api/track/clear", dependencies=A)
    def track_clear() -> dict:
        rt.recorder.clear_track()
        rt.events.add("info", "map", "Display track cleared")
        return {"ok": True}

    @app.get("/api/events", dependencies=A)
    def events(limit: int = 300, since_id: int = 0, category: Optional[str] = None) -> list:
        return rt.store.events(min(limit, 5000), since_id, category)

    @app.post("/api/events", dependencies=A)
    def add_note(req: NoteReq) -> dict:
        sev = req.severity if req.severity in ("info", "warning", "error") else "info"
        return rt.events.add(sev, "operator", req.message[:500])

    @app.get("/api/events/export", dependencies=A)
    def events_export() -> Response:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "iso_time", "ts", "severity", "category", "message"])
        for e in rt.store.events(100000):
            w.writerow([e["id"], time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e["ts"])), e["ts"], e["severity"], e["category"], e["message"]])
        return _download(buf.getvalue(), f"events-{time.strftime('%Y%m%d-%H%M%S')}.csv", "text/csv")

    @app.get("/api/logs", dependencies=A)
    def logs(since_id: int = 0, level: Optional[str] = None, limit: int = 500) -> list:
        return ring.tail(min(limit, 2000), since_id, level)

    @app.get("/api/logs/export", dependencies=A)
    def logs_export() -> Response:
        path = s.data_dir / "gcs.log"
        text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
        return _download(text, f"gcs-{time.strftime('%Y%m%d-%H%M%S')}.log", "text/plain")

    # ------------------------------------------------------------------ flights / tlogs
    @app.get("/api/flights", dependencies=A)
    def flights() -> list:
        return rt.store.flights()

    @app.post("/api/flights/record", dependencies=A)
    def flight_record(body: dict[str, str]) -> dict:
        if body.get("action") == "start":
            fid = rt.recorder.start_manual(body.get("note", ""))
            rt.events.add("info", "recorder", f"Manual recording #{fid} started")
            return {"ok": True, "flight_id": fid}
        rt.recorder.stop_manual()
        rt.events.add("info", "recorder", "Manual recording stopped")
        return {"ok": True}

    @app.get("/api/flights/{fid}/export", dependencies=A)
    def flight_export(fid: int, fmt: str = "csv") -> Response:
        samples = rt.store.samples(fid)
        name = f"flight-{fid}"
        if fmt == "kml":
            return _download(samples_kml(samples, name), name + ".kml", "application/vnd.google-earth.kml+xml")
        if fmt == "geojson":
            return _download(samples_geojson(samples, name), name + ".geojson", "application/geo+json")
        return _download(samples_csv(samples), name + ".csv", "text/csv")

    @app.get("/api/tlogs", dependencies=A)
    def tlogs() -> list:
        d = s.data_dir / "tlogs"
        return [{"name": p.name, "size": p.stat().st_size, "mtime": p.stat().st_mtime}
                for p in sorted(d.glob("*.tlog"), key=lambda p: p.stat().st_mtime, reverse=True)][:200]

    @app.get("/api/tlogs/{name}", dependencies=A)
    def tlog_get(name: str) -> FileResponse:
        return FileResponse(_safe_file(s.data_dir / "tlogs", name), filename=name, media_type="application/octet-stream")

    # ------------------------------------------------------------------ mission planning (local)
    @app.post("/api/mission/validate", dependencies=A)
    def validate(plan: M.Plan) -> dict:
        return M.validate_plan(plan, rt.limits)

    @app.get("/api/mission/active", dependencies=A)
    def active_get() -> dict:
        return rt.store.get_kv("active_plan") or M.Plan().model_dump()

    @app.put("/api/mission/active", dependencies=A)
    def active_put(plan: M.Plan) -> dict:
        rt.store.set_kv("active_plan", plan.model_dump())
        return {"ok": True}

    @app.get("/api/mission/files", dependencies=A)
    def files() -> list:
        d = s.data_dir / "missions"
        return [{"name": p.stem, "mtime": p.stat().st_mtime, "size": p.stat().st_size}
                for p in sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)]

    @app.post("/api/mission/files", dependencies=A)
    def file_save(req: SaveReq) -> dict:
        if not SAFE_NAME.match(req.name):
            raise HTTPException(400, "Use letters, numbers, space, dot, dash or underscore in the name")
        path = s.data_dir / "missions" / f"{req.name}.json"
        req.plan.name = req.name
        path.write_text(M.plan_to_json(req.plan), encoding="utf-8")
        rt.events.add("info", "mission", f"Saved mission file {path.name}")
        return {"ok": True, "name": req.name}

    @app.get("/api/mission/files/{name}", dependencies=A)
    def file_load(name: str) -> dict:
        path = _safe_file(s.data_dir / "missions", f"{name}.json")
        return M.plan_from_json(path.read_text(encoding="utf-8")).model_dump()

    @app.delete("/api/mission/files/{name}", dependencies=A)
    def file_delete(name: str) -> dict:
        path = _safe_file(s.data_dir / "missions", f"{name}.json")
        path.unlink()
        rt.events.add("info", "mission", f"Deleted mission file {path.name}")
        return {"ok": True}

    @app.post("/api/mission/export", dependencies=A)
    def mission_export(plan: M.Plan, fmt: str = "json") -> Response:
        base = re.sub(r"[^A-Za-z0-9_.-]", "_", plan.name or "mission")
        if fmt == "waypoints":
            return _download(M.to_waypoints_text(plan), base + ".waypoints", "text/plain")
        return _download(M.plan_to_json(plan), base + ".json", "application/json")

    @app.post("/api/mission/import", dependencies=A)
    def mission_import(req: ImportReq) -> dict:
        try:
            if req.filename.lower().endswith((".waypoints", ".txt", ".mission")) or req.text.startswith("QGC WPL"):
                plan = M.from_waypoints_text(req.text, Path(req.filename).stem)
            else:
                plan = M.plan_from_json(req.text)
        except Exception as exc:
            raise HTTPException(400, f"Could not import: {exc}")
        return plan.model_dump()

    @app.post("/api/mission/template/skyscan", dependencies=A)
    def template(req: TemplateReq) -> dict:
        if len(req.home) < 2:
            raise HTTPException(400, "home must be [lat, lon]")
        return M.skyscan_template(req.home, req.heading_deg, req.corridor_start_m, req.corridor_length_m,
                                  req.delivery_offset_m, payload_servo=req.payload_servo,
                                  release_pwm=req.release_pwm).model_dump()

    @app.post("/api/mission/parse-coordinates", dependencies=A)
    def parse_coords(req: TextReq) -> dict:
        try:
            return {"points": M.parse_coordinates_text(req.text)}
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    # ------------------------------------------------------------------ vehicle transfers
    @app.post("/api/vehicle/upload", dependencies=A)
    def upload(req: UploadReq) -> dict:
        need_confirm(req.confirm)
        need_link()
        need_fresh(req, required=False)
        if rt.transfer.busy():
            raise HTTPException(409, "Another transfer is running")
        parts = [p for p in req.parts if p in ("mission", "fence", "rally")]
        if not parts:
            raise HTTPException(400, "Nothing to upload")
        if rt.link.snapshot()["vehicle"]["armed"] and not req.armed_ack:
            raise HTTPException(409, "Vehicle is ARMED. Re-confirm with armed_ack=true to upload anyway.")
        result = M.validate_plan(req.plan, rt.limits) if "mission" in parts else {"ok": True, "errors": []}
        if not result["ok"]:
            raise HTTPException(422, {"message": "Plan failed validation", "errors": result["errors"]})
        rt.store.set_kv("active_plan", req.plan.model_dump())
        jobs = []
        if "mission" in parts:
            jobs.append(("mission", M.plan_to_mission_wire(req.plan)))
        if "fence" in parts:
            jobs.append(("fence", M.fence_to_wire(req.plan.fence)))
        if "rally" in parts:
            jobs.append(("rally", M.rally_to_wire(req.plan.rally)))

        def run() -> None:
            for name, wire in jobs:
                r = rt.transfer.upload(name, wire)
                if not r.get("ok"):
                    break
        threading.Thread(target=run, daemon=True).start()
        rt.events.add("info", "mission", f"Upload started: {', '.join(parts)}")
        return {"ok": True, "started": parts}

    @app.post("/api/vehicle/download", dependencies=A)
    def download(req: PartReq) -> dict:
        need_link()
        if req.part not in ("mission", "fence", "rally"):
            raise HTTPException(400, "part must be mission, fence or rally")
        if rt.transfer.busy():
            raise HTTPException(409, "Another transfer is running")
        threading.Thread(target=rt.transfer.download, args=(req.part,), daemon=True).start()
        return {"ok": True}

    @app.post("/api/vehicle/clear", dependencies=A)
    def clear(req: PartReq) -> dict:
        need_confirm(req.confirm)
        need_link()
        need_fresh(req, required=False)
        if req.part not in ("mission", "fence", "rally"):
            raise HTTPException(400, "part must be mission, fence or rally")
        threading.Thread(target=rt.transfer.clear, args=(req.part,), daemon=True).start()
        return {"ok": True}

    @app.post("/api/vehicle/transfer/cancel", dependencies=A)
    def cancel() -> dict:
        rt.transfer.cancel()
        return {"ok": True}

    @app.get("/api/vehicle/transfer", dependencies=A)
    def transfer_status() -> dict:
        out: dict[str, Any] = {"status": rt.transfer.status, "result": {k: v for k, v in rt.transfer.last_result.items() if k != "data"},
                               "confirmed": rt.transfer.copies_meta()}
        copies = rt.transfer.vehicle_copies
        if "mission" in copies:
            home, items = M.mission_wire_to_items(copies["mission"]) if copies["mission"] else (None, [])
            out["mission"] = {"home": home, "items": [i.model_dump() for i in items]}
        if "fence" in copies:
            out["fence"] = M.wire_to_fence(copies["fence"]).model_dump()
        if "rally" in copies:
            out["rally"] = [r.model_dump() for r in M.wire_to_rally(copies["rally"])]
        return out

    # ------------------------------------------------------------------ commands
    @app.post("/api/vehicle/command", dependencies=A)
    def command(req: CommandReq) -> dict:
        if not s.allow_vehicle_commands:
            raise HTTPException(403, "Vehicle commands are disabled. Set ALLOW_VEHICLE_COMMANDS=true in .env to enable.")
        need_confirm(req.confirm)
        need_link()
        need_fresh(req, required=True)
        c = rt.commands
        a = req.action
        rt.events.add("warning", "command", f"Operator requested: {a}" + (f" {req.mode}" if req.mode else ""))
        if a == "arm":
            return c.arm(True)
        if a == "disarm":
            return c.arm(False)
        if a == "mode":
            if not req.mode:
                raise HTTPException(400, "mode required")
            return c.set_mode(req.mode)
        if a == "rtl":
            return c.set_mode("RTL")
        if a == "land":
            return c.set_mode("LAND")
        if a == "loiter":
            return c.set_mode("LOITER")
        if a == "brake":
            return c.set_mode("BRAKE")
        if a == "takeoff":
            if req.alt is None or not 1 <= req.alt <= rt.limits.max_alt_m:
                raise HTTPException(400, f"Takeoff altitude must be 1..{rt.limits.max_alt_m} m")
            return c.takeoff(req.alt)
        if a == "mission_start":
            return c.mission_start()
        if a == "set_current":
            if req.seq is None or req.seq < 0:
                raise HTTPException(400, "seq required")
            return c.set_current(req.seq)
        if a == "servo":
            if req.servo is None or req.pwm is None or not (1 <= req.servo <= 16 and 800 <= req.pwm <= 2200):
                raise HTTPException(400, "servo 1-16 and pwm 800-2200 required")
            return c.servo(req.servo, req.pwm)
        if a == "gripper_release":
            return c.gripper(True)
        if a == "gripper_grab":
            return c.gripper(False)
        if a == "reboot":
            if rt.link.snapshot()["vehicle"]["armed"]:
                raise HTTPException(409, "Refusing to reboot an armed vehicle")
            return c.reboot_autopilot()
        raise HTTPException(400, f"Unknown action {a}")

    # ------------------------------------------------------------------ params
    @app.post("/api/params/fetch", dependencies=A)
    def params_fetch() -> dict:
        need_link()
        threading.Thread(target=rt.params.fetch_all, daemon=True).start()
        return {"ok": True}

    @app.get("/api/params", dependencies=A)
    def params_list() -> dict:
        return {"status": rt.params.status, "params": {k: v["value"] for k, v in sorted(rt.params.values.items())}}

    @app.get("/api/params/failsafe", dependencies=A)
    def params_failsafe() -> list:
        return rt.failsafes()

    @app.post("/api/params/set", dependencies=A)
    def params_set(req: ParamSetReq) -> dict:
        if not allow_param_writes():
            raise HTTPException(403, "Parameter writes are disabled. Set ALLOW_PARAM_WRITES=true in .env to enable.")
        need_confirm(req.confirm)
        need_link()
        if rt.link.snapshot()["vehicle"]["armed"]:
            raise HTTPException(409, "Refusing to change parameters while armed")
        return rt.params.set_param(req.name, req.value)

    @app.get("/api/params/backups", dependencies=A)
    def params_backups() -> list:
        d = s.data_dir / "params"
        return [p.name for p in sorted(d.glob("*.param"), key=lambda p: p.stat().st_mtime, reverse=True)][:100]

    @app.get("/api/params/backups/{name}", dependencies=A)
    def params_backup(name: str) -> FileResponse:
        return FileResponse(_safe_file(s.data_dir / "params", name), filename=name, media_type="text/plain")

    # ------------------------------------------------------------------ camera / gimbal
    @app.get("/api/camera/status", dependencies=A)
    def camera_status() -> dict:
        return rt.camera.status()

    @app.get("/api/camera/stream", dependencies=A)
    def camera_stream() -> StreamingResponse:
        if not rt.camera.video:
            raise HTTPException(404, "Built-in camera relay is not enabled")
        return StreamingResponse(rt.camera.video.frames_iter(), media_type="multipart/x-mixed-replace; boundary=frame",
                                 headers={"Cache-Control": "no-store"})

    @app.get("/api/camera/snapshot", dependencies=A)
    def camera_snapshot() -> Response:
        jpg = rt.camera.video.snapshot() if rt.camera.video else None
        if not jpg:
            raise HTTPException(404, "No camera frame available")
        return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.post("/api/camera/reconnect", dependencies=A)
    def camera_reconnect() -> dict:
        if rt.camera.video:
            rt.camera.video.reconnect()
            rt.events.add("info", "camera", "Camera relay reconnect requested")
        return {"ok": True}

    def gimbal():
        if not rt.camera.gimbal:
            raise HTTPException(404, "SIYI gimbal control is not enabled in this mode")
        return rt.camera.gimbal

    @app.post("/api/gimbal/move", dependencies=A)
    def gimbal_move(req: GimbalMove) -> dict:
        gimbal().move(req.yaw, req.pitch)
        return {"ok": True}

    @app.post("/api/gimbal/stop", dependencies=A)
    def gimbal_stop() -> dict:
        gimbal().stop_motion()
        return {"ok": True}

    @app.post("/api/gimbal/center", dependencies=A)
    def gimbal_center() -> dict:
        gimbal().center()
        return {"ok": True}

    @app.post("/api/gimbal/mode", dependencies=A)
    def gimbal_mode(body: dict[str, int]) -> dict:
        try:
            gimbal().mode(int(body.get("mode", 3)))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return {"ok": True}

    @app.post("/api/gimbal/zoom", dependencies=A)
    def gimbal_zoom(body: dict[str, float]) -> dict:
        try:
            gimbal().zoom(float(body.get("zoom", 1)))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return {"ok": True}

    # ------------------------------------------------------------------ detections / observations
    @app.post("/api/detections", dependencies=A)
    def detection_add(req: DetectionReq) -> dict:
        snap = rt.link.snapshot()
        v, fresh = snap["vehicle"], snap["fresh"]
        lat, lon = (v["lat"], v["lon"]) if fresh["position_valid"] else (None, None)
        shot = ""
        if req.snapshot and rt.camera.video:
            jpg = rt.camera.video.snapshot()
            if jpg:
                shot = f"{time.strftime('%Y%m%d-%H%M%S')}-{req.kind}.jpg"
                (s.data_dir / "snapshots" / shot).write_bytes(jpg)
        d = rt.store.add_detection(req.kind[:20], req.value[:500], lat, lon, v["alt_rel"] if lat is not None else None, req.note[:300], shot)
        rt.events.add("info", "detection", f"{req.kind}: {req.value[:120]}" + ("" if lat is not None else " (no valid position)"))
        rt.hub.publish("detection", d)
        return d

    @app.get("/api/detections", dependencies=A)
    def detections() -> list:
        return rt.store.detections()

    @app.delete("/api/detections", dependencies=A)
    def detections_clear() -> dict:
        rt.store.clear_detections()
        rt.events.add("info", "detection", "Detection log cleared")
        return {"ok": True}

    @app.get("/api/detections/export", dependencies=A)
    def detections_export() -> Response:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "iso_time", "kind", "value", "lat", "lon", "alt_rel", "note", "snapshot"])
        for d in reversed(rt.store.detections(100000)):
            w.writerow([d["id"], time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(d["ts"])), d["kind"], d["value"],
                        d["lat"], d["lon"], d["alt_rel"], d["note"], d["snapshot"]])
        return _download(buf.getvalue(), "detections.csv", "text/csv")

    @app.get("/api/snapshots/{name}", dependencies=A)
    def snapshot_file(name: str) -> FileResponse:
        return FileResponse(_safe_file(s.data_dir / "snapshots", name), media_type="image/jpeg")

    # ------------------------------------------------------------------ system / Pi
    @app.get("/api/system", dependencies=A)
    def system() -> dict:
        return pihealth.snapshot(s.allowed_services, rt.started)

    @app.post("/api/system/service/restart", dependencies=A + [Depends(admin)])
    def service_restart(req: ServiceReq) -> dict:
        need_confirm(req.confirm)
        rt.events.add("warning", "system", f"Service restart requested: {req.name}")
        r = pihealth.restart_service(req.name, s.allowed_services)
        rt.events.add("info" if r["ok"] else "error", "system", f"Restart {req.name}: {r['message']}")
        return r

    # ------------------------------------------------------------------ clock / sim
    @app.post("/api/clock", dependencies=A)
    def clock(body: dict[str, str]) -> dict:
        a = body.get("action")
        if a == "start":
            rt.clock.start()
        elif a == "stop":
            rt.clock.stop()
        elif a == "reset":
            rt.clock.reset()
        elif a in ("auto_on", "auto_off"):
            rt.clock.auto = a == "auto_on"
        else:
            raise HTTPException(400, "action must be start, stop, reset, auto_on or auto_off")
        rt.events.add("info", "clock", f"Mission clock: {a}")
        return rt.clock.status()

    @app.post("/api/sim/fault", dependencies=A)
    def sim_fault(req: FaultReq) -> dict:
        if s.mode != "sim" or rt.sim is None:
            raise HTTPException(409, "Fault injection exists only in SIMULATED mode")
        if req.kind not in ("link_drop", "gps_loss", "battery_low", "lossy", "clear"):
            raise HTTPException(400, "Unknown fault")
        rt.sim.inject(req.kind, max(1, min(req.seconds, 120)))
        rt.events.add("warning", "sim", f"Injected simulated fault: {req.kind}")
        return {"ok": True}

    # ------------------------------------------------------------------ connections / retry / diagnostics
    @app.get("/api/connections", dependencies=A)
    def connections() -> dict:
        return {"subsystems": rt.connections.snapshot(), "settings": connection_info(), "role": s.role,
                "mode": s.mode, "source": s.source_label, "mode_switch_allowed": s.mode_switch_allowed}

    @app.post("/api/connections/{name}/retry", dependencies=A)
    def connection_retry(name: str) -> dict:
        """One real, bounded connection attempt (or joins the one already running). Never sends a
        vehicle command and never enables commands."""
        if name not in rt.connections.subs:
            raise HTTPException(404, f"Unknown subsystem {name}")
        r = rt.connections.retry_now(name)
        rt.events.add("info" if r["ok"] else "warning", "connection",
                      f"Retry {r['label']}: {r['state']}" + (" (joined running attempt)" if r["joined"] else ""))
        return r

    @app.put("/api/connections/settings", dependencies=A)
    def connection_settings(req: ConnSettingsReq) -> dict:
        try:
            return rt.set_connection_settings(req.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.post("/api/connections/test", dependencies=A)
    def connection_test(req: ConnSettingsReq) -> dict:
        """Test a Pi address without saving it (DNS + TCP/SSH banner + GCS health), bounded by timeouts."""
        try:
            host = C.validate_host(req.pi_host or rt.conn_settings["pi_host"])
            ssh_port = C.validate_port(req.pi_ssh_port or rt.conn_settings["pi_ssh_port"], "SSH port")
            gcs_port = C.validate_port(req.pi_gcs_port or rt.conn_settings["pi_gcs_port"], "GCS port")
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        out = {}
        for name, r in (("pi_ssh", C.probe_ssh(host, ssh_port)), ("pi_service", C.probe_pi_service(host, gcs_port))):
            out[name] = {"state": r.state, "detail": r.detail, "category": r.category, "causes": r.causes, "info": r.info,
                         "ok": r.state in C.OK_STATES}
        return {"host": host, **out}

    @app.post("/api/mode", dependencies=A)
    def mode_switch(req: ModeReq) -> dict:
        need_confirm(req.confirm)
        try:
            return rt.switch_mode(req.mode)
        except PermissionError as exc:
            raise HTTPException(403, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.get("/api/diagnostics", dependencies=A)
    def diagnostics() -> PlainTextResponse:
        return PlainTextResponse(diagnostics_text())

    def diagnostics_text() -> str:
        import platform
        st = rt.status()
        cs = rt.conn_settings
        lines = [f"AeroTHON GCS diagnostics  {time.strftime('%Y-%m-%d %H:%M:%S')}",
                 f"version {VERSION} | mode {s.source_label} | role {s.role} | python {platform.python_version()} | {platform.platform()}",
                 f"Pi host {cs['pi_host'] or '(not monitored)'} | SSH port {cs['pi_ssh_port']} | GCS port {cs['pi_gcs_port']}",
                 f"vehicle commands {'enabled' if s.allow_vehicle_commands else 'disabled'} | retry {s.retry_base_s}-{s.retry_max_s} s", "",
                 "Subsystems:"]
        for c in st["connections"]:
            age = f", last OK {time.time() - c['last_ok']:.0f} s ago" if c["last_ok"] else ", never OK"
            lines.append(f"  {c['label']:<28} {c['state']:<12} {c['detail']}{age}"
                         + ("" if c["enabled"] else " [not monitored]"))
            for cause in c["causes"][:4] if c["state"] not in C.OK_STATES and c["enabled"] else []:
                lines.append(f"      possible cause: {cause}")
        lk = st["link"]
        lines += ["", f"MAVLink: port {lk['port'] or '-'} | connected {lk['connected']} | error {lk['error'] or '-'} | "
                      f"rx {lk['rx_rate']}/s | loss {lk['loss_pct']}% | reconnects {lk['reconnects']}",
                  "", "Recent warnings/errors:"]
        for r in ring.tail(25, 0, "warning"):
            lines.append(f"  {time.strftime('%H:%M:%S', time.localtime(r['ts']))} {r['level']:<7} {r['message'][:200]}")
        host = cs["pi_host"] or "ignite.local"
        lines += ["", "Commands to run on the laptop (PowerShell):",
                  f"  Resolve-DnsName {host}",
                  f"  ping -4 {host}",
                  f"  Test-NetConnection {host} -Port {cs['pi_ssh_port']}",
                  f"  ssh -4 -p {cs['pi_ssh_port']} ignite@{host} 'systemctl status aerothon-gcs --no-pager'",
                  "Commands to run on the Pi:",
                  "  sudo systemctl status aerothon-gcs --no-pager ; journalctl -u aerothon-gcs -n 80 --no-pager",
                  "  sudo systemctl enable --now ssh ; hostname -I"]
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------------ map tile cache
    # Tiles are fetched on demand while online and kept on disk, so a field area that was viewed
    # once stays available offline. No bulk pre-download (OSM tile usage policy).
    TILE_SOURCES = {
        "osm": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "esri": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    }

    @app.get("/api/tiles/{src}/{z}/{x}/{y}.png", dependencies=A)
    def tile(src: str, z: int, x: int, y: int) -> Response:
        if src not in TILE_SOURCES or not (0 <= z <= 20) or x < 0 or y < 0:
            raise HTTPException(404, "unknown tile")
        path = s.data_dir / "tiles" / src / str(z) / str(x) / f"{y}.png"
        if path.is_file():
            return Response(path.read_bytes(), media_type="image/png", headers={"Cache-Control": "max-age=86400", "X-Tile-Cache": "hit"})
        import urllib.request
        url = TILE_SOURCES[src].format(z=z, x=x, y=y)
        req = urllib.request.Request(url, headers={"User-Agent": f"AeroTHON-GCS/{VERSION} (student competition ground station)"})
        try:
            with urllib.request.urlopen(req, timeout=6) as r:
                data = r.read()
        except Exception as exc:
            rt.report_tile(False, str(exc))
            raise HTTPException(504, f"Tile not cached and upstream unavailable: {exc}")
        rt.report_tile(True)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=86400", "X-Tile-Cache": "miss"})

    # ------------------------------------------------------------------ frontend
    dist = s.frontend_dist
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> Response:
            if path.startswith(("api/", "ws")):
                raise HTTPException(404, "Not found")
            f = (dist / path).resolve()
            if path and f.is_file() and dist.resolve() in f.parents:
                return FileResponse(f)
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-store"})
    else:
        @app.get("/", include_in_schema=False)
        def no_frontend() -> PlainTextResponse:
            return PlainTextResponse("Backend is running. Frontend build not found: run `npm run build` in GCS/frontend.")

    return app


def _download(text: str, filename: str, media: str) -> Response:
    return Response(text, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _safe_file(base: Path, name: str) -> Path:
    if not SAFE_NAME.match(name) or ".." in name:
        raise HTTPException(400, "Invalid file name")
    path = (base / name).resolve()
    if base.resolve() not in path.parents or not path.is_file():
        raise HTTPException(404, "File not found")
    return path


app = create_app() if __name__ != "__main__" and not __import__("os").environ.get("GCS_NO_APP") else None  # type: ignore


def main() -> None:
    import uvicorn
    # The MJPEG stream never ends on its own and only stops when shutdown stops the camera, so open
    # streams are cut after 3 s instead of blocking Ctrl+C / systemctl stop indefinitely.
    uvicorn.run(app or create_app(), host=default_settings.host, port=default_settings.port, log_level="info",
                timeout_graceful_shutdown=3)


if __name__ == "__main__":
    main()
