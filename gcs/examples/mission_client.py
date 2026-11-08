"""Minimal mission-software client for the Ignite Knights 4.0 GCS.

Talks to the GCS over HTTP + WebSocket only; it never opens the flight controller itself.
Needs Python 3.10+ and `pip install websockets` (already present in the GCS venv).

    python mission_client.py --url http://ignite.local:8000 --token <GCS_TOKEN> --watch
    python mission_client.py --url http://127.0.0.1:8000 --token test --demo   # simulator only

--demo uploads a small mission, arms, takes off, flies it and reports a detection. It refuses to
run unless the GCS says its data source is SIMULATED or SITL.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
import urllib.error
import urllib.request
import uuid


class GcsError(RuntimeError):
    def __init__(self, status: int, detail):
        super().__init__(f"HTTP {status}: {detail}")
        self.status, self.detail = status, detail


class Gcs:
    def __init__(self, url: str, token: str, timeout: float = 15):
        self.url, self.token, self.timeout = url.rstrip("/"), token, timeout

    def call(self, method: str, path: str, body: dict | None = None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"X-GCS-Token": self.token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read()).get("detail")
            except Exception:
                detail = e.reason
            raise GcsError(e.code, detail) from None

    def status(self) -> dict:
        return self.call("GET", "/api/status")

    def guard(self) -> dict:
        """Fresh guard for ONE command: current session + link epoch + a new nonce."""
        st = self.status()
        return {"session_id": st["session_id"], "link_epoch": st["link"]["epoch"], "nonce": uuid.uuid4().hex, "confirm": True}

    def command(self, action: str, **kw) -> dict:
        r = self.call("POST", "/api/vehicle/command", {"action": action, **self.guard(), **kw})
        if not r.get("ok"):
            raise GcsError(200, r)   # the vehicle refused or did not answer (r["result"] says which)
        return r

    def upload(self, plan: dict, parts=("mission",)) -> dict:
        t0 = time.time()
        self.call("POST", "/api/vehicle/upload", {"plan": plan, "parts": list(parts), **self.guard()})
        end = t0 + 60
        while time.time() < end:                     # the upload runs in the background
            time.sleep(0.5)
            t = self.call("GET", "/api/vehicle/transfer")["status"]
            # ignore the previous transfer's result: only one that started after our request counts
            if (t.get("started") or 0) >= t0 - 1 and t["state"] in ("success", "failed", "cancelled"):
                if t["state"] != "success":
                    raise GcsError(200, t)
                return t
        raise TimeoutError("upload")

    def wait(self, pred, timeout: float, what: str) -> dict:
        end = time.time() + timeout
        while time.time() < end:
            st = self.status()
            if pred(st):
                return st
            time.sleep(0.5)
        raise TimeoutError(what)


async def watch(url: str, token: str, seconds: float) -> None:
    import websockets
    ws_url = url.replace("http", "ws", 1).rstrip("/") + f"/ws?token={token}"
    end = time.time() + seconds
    async with websockets.connect(ws_url) as ws:
        while time.time() < end:
            msg = json.loads(await ws.recv())
            if msg["type"] == "telemetry":
                v, f = msg["data"]["vehicle"], msg["data"]["fresh"]
                print(f"{v['mode']:>9} armed={v['armed']} alt={v['alt_rel']} m  pos_ok={f['position_valid']}  "
                      f"warnings={[w['code'] for w in msg['data']['warnings']]}")
            elif msg["type"] in ("event", "detection", "transfer"):
                print(msg["type"], json.dumps(msg["data"])[:160])


def demo(g: Gcs) -> None:
    st = g.status()
    if st["source"] not in ("SIMULATED", "SITL"):
        raise SystemExit(f"--demo only runs against the simulator or SITL, not {st['source']}")
    home = [st["vehicle"]["lat"], st["vehicle"]["lon"]]
    plan = g.call("POST", "/api/mission/template/skyscan", {"home": home, "heading_deg": 0})
    check = g.call("POST", "/api/mission/validate", plan)
    print("validate:", check["ok"], check["errors"], check.get("warnings"))
    print("upload:", g.upload(plan)["message"])
    g.command("mode", mode="GUIDED")
    g.command("arm")
    g.command("takeoff", alt=10)
    g.wait(lambda s: (s["vehicle"]["alt_rel"] or 0) > 8, 60, "takeoff")
    g.command("mission_start")
    g.wait(lambda s: s["vehicle"]["mode"] == "AUTO", 10, "AUTO")
    print("detection:", g.call("POST", "/api/detections", {"kind": "person", "value": "demo target", "note": "mission_client demo"}))
    g.command("rtl")
    print("RTL sent; watch the map.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--token", required=True)
    ap.add_argument("--watch", action="store_true", help="print live telemetry for 20 s")
    ap.add_argument("--demo", action="store_true", help="fly a short mission (simulator / SITL only)")
    a = ap.parse_args()
    gcs = Gcs(a.url, a.token)
    print("health:", gcs.call("GET", "/api/health"))
    if a.watch:
        asyncio.run(watch(a.url, a.token, 20))
    if a.demo:
        demo(gcs)
