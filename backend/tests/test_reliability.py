"""Failure-injection tests for connection states, retries, fallbacks and command safety.

Everything here uses local fakes (sockets, a tiny HTTP server, the built-in simulator); no real
Pi, flight controller or camera is involved.
"""
import http.server
import os
import shutil
import socket
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gcs import connectivity as C
from gcs.main import create_app
from tests.conftest import free_port

H = {"X-GCS-Token": "t0ken"}


def wait(fn, timeout=10.0, step=0.1):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return None


def free_tcp_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class FakeSSH:
    """Accepts TCP connections and sends an SSH banner, like sshd before login."""

    def __init__(self, delay: float = 0.0) -> None:
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        self.delay = delay
        self.connections = 0
        self._stop = False
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while not self._stop:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            self.connections += 1
            time.sleep(self.delay)
            try:
                c.sendall(b"SSH-2.0-OpenSSH_9.2p1 Debian\r\n")
                c.close()
            except OSError:
                pass

    def close(self) -> None:
        self._stop = True
        self.sock.close()


class FakeHealth:
    """Minimal stand-in for the Pi GCS /api/health endpoint."""

    def __init__(self, port: int) -> None:
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                body = b'{"ok": true, "version": "1.1.0", "mode": "LIVE", "role": "pi"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


# ---------------------------------------------------------------------- unit: backoff + validation
def test_backoff_grows_caps_jitters_and_resets():
    b = C.Backoff(1.0, 8.0, jitter=0.0)
    assert [b.next() for _ in range(6)] == [1.0, 2.0, 4.0, 8.0, 8.0, 8.0]
    b.reset()
    assert b.next() == 1.0
    j = C.Backoff(2.0, 60.0, jitter=0.25)
    for _ in range(50):
        j.reset()
        assert 1.5 <= j.next() <= 2.5


def test_host_and_port_validation_never_guesses():
    assert C.validate_host("ignite.local") == "ignite.local"
    assert C.validate_host(" 192.168.0.42 ") == "192.168.0.42"
    assert C.validate_host("fe80::1") == "fe80::1"
    for bad in ("", "999.1.1.1", "ignite..local", "http://ignite.local", "rm -rf /", "a" * 300):
        with pytest.raises(ValueError):
            C.validate_host(bad)
    with pytest.raises(ValueError):
        C.validate_port(0)
    assert C.validate_port("2222") == 2222


# ---------------------------------------------------------------------- 1-4: Pi reachability layers
def test_1_dns_failure_is_reported_as_name_resolution():
    r = C.probe_ssh("ignite-does-not-exist.invalid", 22, timeout=4)
    assert r.state == C.DISCONNECTED and r.category == "dns"
    assert any("IP address" in c for c in r.causes)


def test_2_ssh_port_unreachable_is_refused_not_dns():
    r = C.probe_ssh("127.0.0.1", free_tcp_port(), timeout=2)
    assert r.state == C.DISCONNECTED and r.category == "tcp_refused"


def test_ssh_banner_means_reachable_but_login_untested():
    ssh = FakeSSH()
    try:
        r = C.probe_ssh("127.0.0.1", ssh.port, timeout=2)
        assert r.state == C.CONNECTED and "Login is not tested" in r.detail
    finally:
        ssh.close()


@pytest.fixture
def laptop_settings(sim_settings, monkeypatch):
    """A laptop backend in OFFLINE mode monitoring a fake Pi on localhost."""
    sim_settings.mode = "offline"
    sim_settings.role = "laptop"
    sim_settings.pi_host = "127.0.0.1"
    return sim_settings


def test_4_pi_reachable_but_service_stopped_then_13_restored(laptop_settings):
    ssh = FakeSSH()
    gcs_port = free_tcp_port()
    laptop_settings.pi_ssh_port = ssh.port
    laptop_settings.pi_gcs_port = gcs_port
    health = None
    try:
        with TestClient(create_app(laptop_settings)) as c:
            def sub(name):
                return next(x for x in c.get("/api/connections", headers=H).json()["subsystems"] if x["name"] == name)
            assert wait(lambda: sub("pi_ssh")["state"] == "CONNECTED", 8)
            assert wait(lambda: sub("pi_service")["category"] == "service_stopped", 8)
            # the next automatic check knows SSH answers, so it says where the fault is
            assert wait(lambda: "reachable" in sub("pi_service")["detail"], 8)
            # The laptop UI stays fully usable while the Pi service is down
            assert c.get("/api/mission/files", headers=H).status_code == 200
            assert c.post("/api/mission/validate", headers=H, json={"items": []}).status_code == 200
            # Service comes back (network restored): an operator Retry reports the real result
            health = FakeHealth(gcs_port)
            r = c.post("/api/connections/pi_service/retry", headers=H).json()
            assert r["ok"] and r["state"] == "CONNECTED" and r["last_ok"]
            assert sub("pi_service")["failures"] == 0  # backoff reset after success
    finally:
        ssh.close()
        if health:
            health.close()


def test_connection_settings_validate_and_test_without_saving(laptop_settings):
    with TestClient(create_app(laptop_settings)) as c:
        assert c.put("/api/connections/settings", headers=H, json={"pi_host": "not a host!"}).status_code == 422
        assert c.put("/api/connections/settings", headers=H, json={"pi_ssh_port": 70000}).status_code == 422
        r = c.put("/api/connections/settings", headers=H, json={"pi_host": "192.168.0.50", "pi_ssh_port": 22}).json()
        assert r["pi_host"] == "192.168.0.50"
        t = c.post("/api/connections/test", headers=H, json={"pi_host": "127.0.0.1", "pi_ssh_port": free_tcp_port(),
                                                             "pi_gcs_port": free_tcp_port()}).json()
        assert t["pi_ssh"]["category"] == "tcp_refused" and not t["pi_ssh"]["ok"]
        assert c.get("/api/connections", headers=H).json()["settings"]["pi_host"] == "192.168.0.50"  # test did not save
        diag = c.get("/api/diagnostics", headers=H).text
        assert "192.168.0.50" in diag and "t0ken" not in diag


# ---------------------------------------------------------------------- 10: repeated Retry clicks
def test_10_repeated_retry_never_runs_parallel_attempts():
    calls, active, peak = [], [0], [0]
    lock = threading.Lock()

    def slow_probe():
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            calls.append(time.time())
        time.sleep(0.6)
        with lock:
            active[0] -= 1
        return C.Result(C.DISCONNECTED, "still down", "tcp_timeout")

    m = C.ConnectionManager()
    m.register(C.Subsystem("pi_ssh", "Pi", slow_probe, backoff=C.Backoff(30, 60, 0)))
    results = []
    threads = [threading.Thread(target=lambda: results.append(m.retry_now("pi_ssh", timeout=5))) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 1, "two connection attempts ran at the same time"
    assert len(calls) <= 2  # one attempt, plus at most one started after the first finished
    assert sum(1 for r in results if r["joined"]) >= 4
    assert all(r["finished"] and not r["ok"] and r["state"] == "DISCONNECTED" for r in results)


def test_manual_retry_skips_backoff_wait_and_success_resets_it():
    state = {"up": False}
    m = C.ConnectionManager(tick_s=0.05)
    sub = m.register(C.Subsystem("x", "X", lambda: C.Result(C.CONNECTED if state["up"] else C.DISCONNECTED, "",
                                                            "" if state["up"] else "down"),
                                 backoff=C.Backoff(100, 200, 0)))
    m.start()
    try:
        assert wait(lambda: sub.failures == 1, 3)
        assert sub.next_at - time.time() > 50  # long automatic backoff scheduled
        state["up"] = True
        r = m.retry_now("x", timeout=3)  # does not wait 100 s
        assert r["ok"] and sub.failures == 0 and sub.backoff.n == 0
    finally:
        m.stop()


# ---------------------------------------------------------------------- 5-6: MAVLink states
def test_5_backend_up_but_no_heartbeat_then_vehicle_appears(sim_settings):
    from gcs.sim_vehicle import SimVehicle
    port = free_port()
    sim_settings.mode = "live"
    sim_settings.role = "pi"
    sim_settings.mavlink_connection = f"udpin:127.0.0.1:{port}"
    with TestClient(create_app(sim_settings)) as c:
        def mav():
            return next(x for x in c.get("/api/connections", headers=H).json()["subsystems"] if x["name"] == "mavlink")
        assert wait(lambda: mav()["category"] == "no_heartbeat", 5)
        assert c.get("/api/health").json()["ok"]  # backend itself is fine
        # commands are refused without a heartbeat even with confirmation
        st = c.get("/api/status", headers=H).json()
        r = c.post("/api/vehicle/command", headers=H, json={"action": "arm", "confirm": True,
                                                            "session_id": st["session_id"], "link_epoch": st["link"]["epoch"]})
        assert r.status_code == 409
        sim = SimVehicle(12.97, 77.59, port).start()  # stands in for a flight controller starting to talk
        try:
            assert wait(lambda: mav()["state"] == "CONNECTED", 8)
        finally:
            sim.stop()


def test_6_mavlink_disconnect_and_reconnect_states(sim_settings):
    with TestClient(create_app(sim_settings)) as c:
        def mav():
            return next(x for x in c.get("/api/connections", headers=H).json()["subsystems"] if x["name"] == "mavlink")
        assert wait(lambda: mav()["state"] == "SIMULATED", 8)
        c.app.state.rt.sim.inject("link_drop", 3)
        assert wait(lambda: mav()["category"] == "heartbeat_lost", 6)
        assert mav()["state"] == "DISCONNECTED"
        assert wait(lambda: mav()["state"] == "SIMULATED", 8)


# ---------------------------------------------------------------------- 7-8: camera and tiles independent
def test_7_camera_down_while_telemetry_works_and_8_tiles_offline(sim_settings):
    sim_settings.camera_mode = "builtin"
    sim_settings.siyi_rtsp = f"rtsp://127.0.0.1:{free_tcp_port()}/main.264"
    with TestClient(create_app(sim_settings)) as c:
        def subs():
            return {x["name"]: x for x in c.get("/api/connections", headers=H).json()["subsystems"]}
        assert wait(lambda: subs()["mavlink"]["state"] == "SIMULATED", 8)
        assert wait(lambda: subs()["camera"]["state"] in ("DISCONNECTED", "RETRYING", "ERROR")
                    and subs()["camera"]["info"]["attempts"] >= 2, 10)
        assert subs()["mavlink"]["state"] == "SIMULATED"  # camera failure does not touch telemetry
        assert c.get("/api/status", headers=H).json()["fresh"]["heartbeat_ok"]
        r = c.post("/api/connections/camera/retry", headers=H).json()
        assert r["finished"] and not r["ok"] and r["state"] != "CONNECTED"
        # map tiles: offline with no cache, tile proxy answers 504 and the state says so
        assert wait(lambda: subs()["tiles"]["state"] == "DISCONNECTED", 8)
        assert c.get("/api/tiles/osm/1/0/0.png", headers=H).status_code in (504,)
        assert subs()["mavlink"]["state"] == "SIMULATED"


# ---------------------------------------------------------------------- 12: explicit simulator switch
def test_12_simulator_only_by_explicit_switch_on_laptop(laptop_settings):
    laptop_settings.pi_host = ""
    with TestClient(create_app(laptop_settings)) as c:
        st = c.get("/api/status", headers=H).json()
        assert st["source"] == "OFFLINE" and not st["link"]["connected"]
        old_session = st["session_id"]
        assert c.post("/api/mode", headers=H, json={"mode": "sim"}).status_code == 400  # needs confirmation
        r = c.post("/api/mode", headers=H, json={"mode": "sim", "confirm": True}).json()
        assert r["changed"] and r["source"] == "SIMULATED"
        assert wait(lambda: c.get("/api/status", headers=H).json()["fresh"]["heartbeat_ok"], 8)
        st = c.get("/api/status", headers=H).json()
        assert st["source"] == "SIMULATED" and st["session_id"] != old_session
        assert wait(lambda: next(x for x in c.get("/api/status", headers=H).json()["connections"]
                                 if x["name"] == "mavlink")["state"] == "SIMULATED", 5)
        # a confirmation made in OFFLINE mode cannot be replayed into the simulator
        r = c.post("/api/vehicle/command", headers=H, json={"action": "arm", "confirm": True, "session_id": old_session,
                                                            "link_epoch": st["link"]["epoch"]})
        assert r.status_code == 409
        assert c.post("/api/mode", headers=H, json={"mode": "offline", "confirm": True}).json()["source"] == "OFFLINE"


def test_live_backend_never_switches_to_simulator(sim_settings):
    sim_settings.mode = "live"
    sim_settings.role = "pi"
    sim_settings.mavlink_connection = f"udpin:127.0.0.1:{free_port()}"
    with TestClient(create_app(sim_settings)) as c:
        r = c.post("/api/mode", headers=H, json={"mode": "sim", "confirm": True})
        assert r.status_code == 403
        assert c.get("/api/status", headers=H).json()["source"] == "LIVE"


# ---------------------------------------------------------------------- 14: no replay after restart
def test_14_restart_and_reconnect_never_replay_commands(sim_settings):
    with TestClient(create_app(sim_settings)) as c:
        assert wait(lambda: c.get("/api/status", headers=H).json()["fresh"]["heartbeat_ok"], 8)
        st = c.get("/api/status", headers=H).json()
        g = {"session_id": st["session_id"], "link_epoch": st["link"]["epoch"]}
        assert c.post("/api/vehicle/command", headers=H, json={"action": "arm", "confirm": True}).status_code == 428
        ok = c.post("/api/vehicle/command", headers=H, json={"action": "mode", "mode": "GUIDED", "confirm": True,
                                                             "nonce": "n-1", **g})
        assert ok.status_code == 200
        dup = c.post("/api/vehicle/command", headers=H, json={"action": "mode", "mode": "GUIDED", "confirm": True,
                                                              "nonce": "n-1", **g})
        assert dup.status_code == 409  # the same command is never sent twice
        stale = c.post("/api/vehicle/command", headers=H, json={"action": "mode", "mode": "GUIDED", "confirm": True,
                                                                "session_id": g["session_id"], "link_epoch": g["link_epoch"] - 1})
        assert stale.status_code == 409  # confirmed before the link reconnected
    # backend restart: a new session id; the old confirmation is rejected, nothing is sent on startup
    restarted = time.time()
    with TestClient(create_app(sim_settings)) as c2:
        assert wait(lambda: c2.get("/api/status", headers=H).json()["fresh"]["heartbeat_ok"], 8)
        st2 = c2.get("/api/status", headers=H).json()
        assert st2["session_id"] != g["session_id"]
        assert st2["vehicle"]["mode"] == "STABILIZE" and st2["vehicle"]["armed"] is False
        r = c2.post("/api/vehicle/command", headers=H, json={"action": "arm", "confirm": True, **g})
        assert r.status_code == 409
        cmds = [e for e in c2.get("/api/events", headers=H).json() if e["category"] == "command" and e["ts"] >= restarted]
        assert cmds == []


def test_9_websocket_close_and_reconnect(sim_settings):
    with TestClient(create_app(sim_settings)) as c:
        for _ in range(2):  # close, then a new socket works again
            with c.websocket_connect("/ws?token=t0ken") as ws:
                assert ws.receive_json()["type"] == "hello"
        with pytest.raises(Exception):
            with c.websocket_connect("/ws?token=bad") as ws:
                ws.receive_json()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_shutdown_is_bounded_with_open_camera_stream(tmp_path):
    """Ctrl+C / systemctl stop must not hang while a browser holds the MJPEG stream open."""
    import signal
    import subprocess
    import sys
    import urllib.request
    port = free_port()
    env = {**os.environ, "GCS_MODE": "sim", "GCS_HOST": "127.0.0.1", "GCS_PORT": str(port), "GCS_TOKEN": "t",
           "GCS_DATA_DIR": str(tmp_path), "CAMERA_MODE": "builtin", "SIM_VIDEO_SOURCE": "testsrc=size=160x120:rate=5",
           "SIM_PORT": str(free_port()), "GCS_NO_APP": "1"}
    p = subprocess.Popen([sys.executable, "-m", "gcs.main"], cwd=Path(__file__).resolve().parents[1], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        stream = None
        for _ in range(40):
            try:
                stream = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/camera/stream?token=t", timeout=5)
                if stream.read(200):
                    break
            except OSError:
                time.sleep(0.5)
        assert stream is not None, "camera stream never answered"
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=12)  # graceful shutdown is capped at 3 s
    finally:
        if p.poll() is None:
            p.kill()
