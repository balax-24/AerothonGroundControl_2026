"""API + MAVLink protocol tests against the built-in SIMULATED vehicle (real MAVLink over UDP)."""
import time

import pytest
from fastapi.testclient import TestClient

from gcs import mission as M
from gcs.main import create_app

H = {"X-GCS-Token": "t0ken"}


def wait(fn, timeout=10.0, step=0.1):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return None


@pytest.fixture
def client(sim_settings):
    app = create_app(sim_settings)
    with TestClient(app) as c:
        assert wait(lambda: c.get("/api/status", headers=H).json()["fresh"]["heartbeat_ok"]), "no heartbeat from simulator"
        yield c


def guard(c):
    st = c.get("/api/status", headers=H).json()
    return {"session_id": st["session_id"], "link_epoch": st["link"]["epoch"]}


def transfer_done(c):
    st = c.get("/api/vehicle/transfer", headers=H).json()["status"]
    return st if st["state"] in ("success", "failed", "cancelled") else None


def test_auth_required(client):
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", headers={"X-GCS-Token": "wrong"}).status_code == 401
    assert client.get("/api/health").status_code == 200


def test_status_is_labelled_simulated(client):
    st = client.get("/api/status", headers=H).json()
    assert st["source"] == "SIMULATED"
    assert st["vehicle"]["mode"] == "STABILIZE" and st["vehicle"]["armed"] is False
    assert st["fresh"]["position_valid"]


def test_mission_upload_download_roundtrip(client):
    plan = M.skyscan_template([12.9716, 77.5946], 90)
    body = {"plan": plan.model_dump(), "parts": ["mission"], "confirm": True}
    assert client.post("/api/vehicle/upload", headers=H, json=dict(body, confirm=False)).status_code == 400
    r = client.post("/api/vehicle/upload", headers=H, json=body)
    assert r.status_code == 200, r.text
    st = wait(lambda: transfer_done(client))
    assert st and st["state"] == "success", st
    assert client.post("/api/vehicle/download", headers=H, json={"part": "mission"}).status_code == 200
    st = wait(lambda: transfer_done(client) if client.get("/api/vehicle/transfer", headers=H).json()["status"]["op"] == "download" else None)
    assert st["state"] == "success"
    down = client.get("/api/vehicle/transfer", headers=H).json()["mission"]["items"]
    assert [i["command"] for i in down] == [i.command for i in plan.items]
    # upload never starts the mission
    assert client.get("/api/status", headers=H).json()["vehicle"]["mode"] == "STABILIZE"


def test_invalid_plan_is_not_uploaded(client):
    plan = M.Plan(items=[M.MissionItem(command=16, lat=95, lon=0)])
    r = client.post("/api/vehicle/upload", headers=H, json={"plan": plan.model_dump(), "confirm": True})
    assert r.status_code == 422 and "errors" in r.json()["detail"]


def test_fence_upload_and_failsafe_checklist(client):
    fence = M.Fence(inclusion=[[12.9706, 77.5936], [12.9706, 77.5966], [12.9726, 77.5966], [12.9726, 77.5936]])
    plan = M.Plan(fence=fence)
    r = client.post("/api/vehicle/upload", headers=H, json={"plan": plan.model_dump(), "parts": ["fence"], "confirm": True})
    assert r.status_code == 200
    assert wait(lambda: transfer_done(client))["state"] == "success"
    client.post("/api/params/fetch", headers=H)
    assert wait(lambda: client.get("/api/params", headers=H).json()["status"]["state"] == "success", 15)
    checks = {c["key"]: c for c in client.get("/api/params/failsafe", headers=H).json()}
    assert checks["batt"]["status"] == "pass" and checks["link"]["status"] == "pass" and checks["fence"]["status"] == "pass"


def test_commands_need_confirmation_and_report_ack(client):
    assert client.post("/api/vehicle/command", headers=H, json={"action": "arm"}).status_code == 400
    g = guard(client)
    r = client.post("/api/vehicle/command", headers=H, json={"action": "mode", "mode": "AUTO", "confirm": True, **g}).json()
    assert r["ok"] is False and r["result"] == "MAV_RESULT_FAILED"  # no mission: vehicle refuses, GCS reports it
    r = client.post("/api/vehicle/command", headers=H, json={"action": "mode", "mode": "GUIDED", "confirm": True, **g}).json()
    assert r["ok"]
    r = client.post("/api/vehicle/command", headers=H, json={"action": "arm", "confirm": True, **g}).json()
    assert r["ok"]
    assert wait(lambda: client.get("/api/status", headers=H).json()["vehicle"]["armed"])
    r = client.post("/api/vehicle/command", headers=H, json={"action": "takeoff", "alt": 500, "confirm": True, **g})
    assert r.status_code == 400


def test_commands_disabled_by_default(sim_settings):
    sim_settings.allow_vehicle_commands = False
    with TestClient(create_app(sim_settings)) as c:
        r = c.post("/api/vehicle/command", headers=H, json={"action": "arm", "confirm": True})
        assert r.status_code == 403


def test_heartbeat_loss_and_recovery(client):
    rt = client.app.state.rt
    rt.sim.inject("link_drop", 4)
    assert wait(lambda: not client.get("/api/status", headers=H).json()["fresh"]["heartbeat_ok"], 8)
    st = client.get("/api/status", headers=H).json()
    assert any(w["code"] == "heartbeat_lost" for w in st["warnings"])
    assert wait(lambda: client.get("/api/status", headers=H).json()["fresh"]["heartbeat_ok"], 10)


def test_upload_retries_under_packet_loss(client):
    rt = client.app.state.rt
    rt.sim.inject("lossy", 60)
    plan = M.skyscan_template([12.9716, 77.5946], 0)
    client.post("/api/vehicle/upload", headers=H, json={"plan": plan.model_dump(), "confirm": True})
    st = wait(lambda: transfer_done(client), 60)
    assert st is not None
    # Either it succeeded after retries, or it failed explicitly. Never a silent success.
    assert st["state"] in ("success", "failed")
    if st["state"] == "success":
        assert "accepted" in st["message"].lower()


def test_upload_cancel(client):
    rt = client.app.state.rt
    rt.sim.inject("link_drop", 30)
    time.sleep(0.5)
    rt.transfer.vehicle_copies.clear()
    import threading
    th = threading.Thread(target=rt.transfer.upload, args=("mission", M.plan_to_mission_wire(M.skyscan_template([12.97, 77.59], 0)))).start()
    time.sleep(0.5)
    client.post("/api/vehicle/transfer/cancel", headers=H)
    st = wait(lambda: transfer_done(client), 5)
    assert st["state"] == "cancelled"
    rt.sim.inject("clear")


def test_mission_files_and_import(client):
    plan = M.skyscan_template([12.9716, 77.5946], 0)
    assert client.post("/api/mission/files", headers=H, json={"name": "../evil", "plan": plan.model_dump()}).status_code == 400
    assert client.post("/api/mission/files", headers=H, json={"name": "test1", "plan": plan.model_dump()}).json()["ok"]
    assert client.get("/api/mission/files/test1", headers=H).json()["items"][0]["command"] == 22
    txt = client.post("/api/mission/export?fmt=waypoints", headers=H, json=plan.model_dump()).text
    imp = client.post("/api/mission/import", headers=H, json={"filename": "a.waypoints", "text": txt}).json()
    assert len(imp["items"]) == len(plan.items)
    assert client.post("/api/mission/import", headers=H, json={"filename": "a.json", "text": "nope"}).status_code == 400
    assert client.get("/api/tlogs/..%2Fgcs.log", headers=H).status_code in (400, 404)


def test_system_endpoint_is_read_only_without_admin(client):
    s = client.get("/api/system", headers=H).json()
    assert "cpu_percent" in s and "mem_total" in s
    r = client.post("/api/system/service/restart", headers=H, json={"name": "aerothon-gcs", "confirm": True})
    assert r.status_code == 403


def test_detection_logging_uses_valid_position(client):
    d = client.post("/api/detections", headers=H, json={"kind": "qr", "value": "ZONE-7"}).json()
    assert d["lat"] is not None and d["value"] == "ZONE-7"
    assert client.get("/api/detections", headers=H).json()[0]["value"] == "ZONE-7"
