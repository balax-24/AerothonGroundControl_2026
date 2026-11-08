"""Independent connection state for every subsystem, with bounded, de-duplicated retries.

Subsystems tracked here (the browser tracks two more itself: its own link to this backend,
and the in-browser person detector):

  pi_ssh      Raspberry Pi reachability: name resolution + TCP + SSH banner (login is NOT tested)
  pi_service  The GCS service on the Pi answering /api/health
  mavlink     Flight-controller link (owned by MavLink; it retries itself with backoff)
  camera      SIYI video relay (owned by Video; it retries itself with backoff)
  tiles       Internet map tiles (falls back to the on-disk tile cache)

States: CONNECTED, CONNECTING, DEGRADED, DISCONNECTED, RETRYING, SIMULATED, ERROR.

Rules:
- One attempt at a time per subsystem. A manual retry while an attempt is running joins that
  attempt instead of opening a second connection; a manual retry while waiting for the next
  automatic attempt cancels the wait and runs now.
- Automatic retries use exponential backoff with jitter; success resets the backoff.
- A successful retry never enables or sends any vehicle command.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import random
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable

log = logging.getLogger("gcs.connectivity")

CONNECTED = "CONNECTED"
CONNECTING = "CONNECTING"
DEGRADED = "DEGRADED"
DISCONNECTED = "DISCONNECTED"
RETRYING = "RETRYING"
SIMULATED = "SIMULATED"
ERROR = "ERROR"
OK_STATES = {CONNECTED, DEGRADED, SIMULATED}

HOST_RE = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.?$")


def validate_host(value: str) -> str:
    """Accept a hostname (e.g. ignite.local) or an IPv4/IPv6 address. Never guesses an address."""
    v = (value or "").strip()
    if not v:
        raise ValueError("Pi host is empty")
    try:
        return str(ipaddress.ip_address(v.strip("[]")))
    except ValueError:
        pass
    if re.fullmatch(r"[0-9.]+", v):
        raise ValueError(f"'{v}' is not a valid IPv4 address")
    if not HOST_RE.match(v):
        raise ValueError(f"'{v}' is not a valid hostname or IP address")
    return v.rstrip(".")


def validate_port(value: Any, name: str = "port") -> int:
    try:
        p = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None
    if not 1 <= p <= 65535:
        raise ValueError(f"{name} must be 1-65535")
    return p


class Backoff:
    """Exponential backoff with +/- jitter. next() returns the delay before the next attempt."""

    def __init__(self, base: float = 1.0, maximum: float = 30.0, jitter: float = 0.25,
                 rng: Callable[[], float] = random.random) -> None:
        self.base = max(0.1, base)
        self.maximum = max(self.base, maximum)
        self.jitter = min(max(jitter, 0.0), 0.9)
        self.rng = rng
        self.n = 0

    def next(self) -> float:
        d = min(self.maximum, self.base * (2 ** self.n))
        self.n = min(self.n + 1, 30)
        d *= 1 + self.jitter * (2 * self.rng() - 1)
        return round(max(0.1, d), 2)

    def reset(self) -> None:
        self.n = 0


@dataclass
class Result:
    state: str
    detail: str = ""
    category: str = ""
    causes: list[str] = field(default_factory=list)
    info: dict[str, Any] = field(default_factory=dict)
    last_data: float | None = None  # last time real data arrived (heartbeat, frame...)


class Subsystem:
    """kind="active": the manager runs probe() on a schedule with backoff (Pi, tiles).
    kind="observed": the owning service reconnects itself; probe() only reads its state and
    kick() asks it to retry now (MAVLink, camera)."""

    def __init__(self, name: str, label: str, probe: Callable[[], Result], *, kind: str = "active",
                 kick: Callable[[], None] | None = None, interval_ok: float = 10.0, backoff: Backoff | None = None,
                 enabled: Callable[[], bool] = lambda: True, retry_wait: float = 6.0, actionable: bool = True) -> None:
        self.name, self.label, self.probe, self.kind, self.kick = name, label, probe, kind, kick
        self.interval_ok = interval_ok
        self.backoff = backoff or Backoff()
        self.enabled = enabled
        self.retry_wait = retry_wait
        self.actionable = actionable
        self.state = CONNECTING
        self.detail = "Not checked yet"
        self.category = ""
        self.causes: list[str] = []
        self.info: dict[str, Any] = {}
        self.last_ok: float | None = None
        self.last_data: float | None = None
        self.last_attempt: float | None = None
        self.last_change = time.time()
        self.attempts = 0
        self.failures = 0
        self.manual_retries = 0
        self.next_at = 0.0
        self.lock = threading.Lock()
        self.inflight: threading.Event | None = None

    def apply(self, r: Result, now: float) -> bool:
        changed = r.state != self.state or r.category != self.category
        if changed:
            self.last_change = now
        self.state, self.detail, self.category, self.causes, self.info = r.state, r.detail, r.category, r.causes, r.info
        if r.last_data:
            self.last_data = r.last_data
        if r.state in OK_STATES:
            self.last_ok = now
        return changed

    def snapshot(self, now: float) -> dict[str, Any]:
        enabled = self.enabled()
        waiting = self.kind == "active" and self.state not in OK_STATES and self.inflight is None and enabled
        return {"name": self.name, "label": self.label, "state": self.state, "detail": self.detail,
                "category": self.category, "causes": self.causes, "info": self.info, "enabled": enabled,
                "actionable": self.actionable and enabled, "kind": self.kind,
                "last_ok": self.last_ok, "last_data": self.last_data, "last_attempt": self.last_attempt,
                "last_change": self.last_change, "attempts": self.attempts, "failures": self.failures,
                "retrying": self.inflight is not None,
                "next_retry_in": round(max(0.0, self.next_at - now), 1) if waiting else self.info.get("next_retry_in")}


class ConnectionManager:
    def __init__(self, on_change: Callable[[Subsystem, str, str], None] | None = None, tick_s: float = 0.25) -> None:
        self.subs: dict[str, Subsystem] = {}
        self.on_change = on_change
        self.tick_s = tick_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def register(self, sub: Subsystem) -> Subsystem:
        self.subs[sub.name] = sub
        return sub

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="connection-manager", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def snapshot(self) -> list[dict[str, Any]]:
        now = time.time()
        return [s.snapshot(now) for s in self.subs.values()]

    def get(self, name: str) -> Subsystem:
        if name not in self.subs:
            raise KeyError(name)
        return self.subs[name]

    # ---------------------------------------------------------------- attempts
    def _record(self, sub: Subsystem, r: Result, now: float) -> None:
        prev_state, prev_cat = sub.state, sub.category
        if sub.apply(r, now) and self.on_change:
            try:
                self.on_change(sub, prev_state, prev_cat)
            except Exception:
                log.exception("on_change failed")

    def _attempt(self, sub: Subsystem, ev: threading.Event, manual: bool) -> None:
        try:
            now = time.time()
            sub.last_attempt = now
            sub.attempts += 1
            if sub.kind == "active":
                if sub.state not in OK_STATES:
                    self._record(sub, Result(RETRYING if sub.failures else CONNECTING,
                                             f"{'Retrying' if sub.failures else 'Connecting'}…", sub.category,
                                             sub.causes, sub.info), now)
                try:
                    r = sub.probe()
                except Exception as exc:  # a probe bug must not kill the manager
                    log.exception("probe %s failed", sub.name)
                    r = Result(ERROR, f"Check failed: {exc}", "internal")
            else:
                if sub.kick:
                    sub.kick()
                end = time.time() + sub.retry_wait
                r = sub.probe()
                while r.state not in OK_STATES and time.time() < end and not self._stop.is_set():
                    time.sleep(0.25)
                    r = sub.probe()
            now = time.time()
            self._record(sub, r, now)
            if r.state in OK_STATES:
                sub.failures = 0
                sub.backoff.reset()
                sub.next_at = now + sub.interval_ok
            else:
                sub.failures += 1
                sub.next_at = now + sub.backoff.next()
        finally:
            with sub.lock:
                sub.inflight = None
            ev.set()

    def _start_attempt(self, sub: Subsystem, manual: bool) -> tuple[threading.Event, bool]:
        with sub.lock:
            if sub.inflight is not None:
                return sub.inflight, True
            ev = threading.Event()
            sub.inflight = ev
        threading.Thread(target=self._attempt, args=(sub, ev, manual), name=f"retry-{sub.name}", daemon=True).start()
        return ev, False

    def retry_now(self, name: str, timeout: float | None = None) -> dict[str, Any]:
        """Run (or join) one bounded attempt now and return its real result."""
        sub = self.get(name)
        if not sub.enabled():
            return {**sub.snapshot(time.time()), "ok": False, "joined": False,
                    "message": f"{sub.label} is not monitored in this configuration"}
        sub.manual_retries += 1
        ev, joined = self._start_attempt(sub, manual=True)
        finished = ev.wait(timeout if timeout is not None else sub.retry_wait + 12)
        snap = sub.snapshot(time.time())
        ok = snap["state"] in OK_STATES
        msg = (f"{sub.label}: {snap['detail']}" if finished else f"{sub.label}: attempt still running")
        return {**snap, "ok": ok and finished, "joined": joined, "finished": finished, "message": msg}

    def _loop(self) -> None:
        while not self._stop.wait(self.tick_s):
            now = time.time()
            for sub in list(self.subs.values()):
                try:
                    if not sub.enabled():
                        r = sub.probe() if sub.kind == "observed" else None
                        if r is not None:
                            self._record(sub, r, now)
                        continue
                    if sub.kind == "observed":
                        if sub.inflight is None:
                            r = sub.probe()
                            self._record(sub, r, now)
                            if r.state in OK_STATES:
                                sub.failures = 0
                    elif sub.inflight is None and now >= sub.next_at:
                        self._start_attempt(sub, manual=False)
                except Exception:
                    log.exception("connection loop error for %s", sub.name)


# ---------------------------------------------------------------------- probes
def _resolve(host: str, port: int, timeout: float) -> list[tuple[int, str]]:
    """getaddrinfo with a timeout (it can block for a long time on .local names). IPv4 first."""
    out: dict[str, Any] = {}

    def run() -> None:
        try:
            out["r"] = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except Exception as exc:
            out["e"] = exc

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise TimeoutError(f"Name lookup for {host} took longer than {timeout:.0f} s")
    if "e" in out:
        raise out["e"]
    addrs: list[tuple[int, str]] = []
    for fam, _t, _p, _c, sa in out["r"]:
        item = (fam, sa[0])
        if item not in addrs:
            addrs.append(item)
    addrs.sort(key=lambda a: 0 if a[0] == socket.AF_INET else 1)
    return addrs


DNS_CAUSES = ["Laptop and Pi are not on the same Wi-Fi (TP-Link_4530)",
              "The Pi is off or still booting",
              "This computer cannot resolve .local names (mDNS). Use the Pi's IP address instead",
              "The hostname is mistyped"]


def probe_ssh(host: str, port: int = 22, timeout: float = 4.0) -> Result:
    try:
        addrs = _resolve(host, port, timeout)
    except (socket.gaierror, TimeoutError, UnicodeError) as exc:
        return Result(DISCONNECTED, f"Could not resolve {host}: {exc}", "dns", DNS_CAUSES)
    if not addrs:
        return Result(DISCONNECTED, f"{host} resolved to no addresses", "dns", DNS_CAUSES)
    errors = []
    refused = False
    for fam, ip in addrs:
        try:
            with socket.socket(fam, socket.SOCK_STREAM) as sock:
                sock.settimeout(timeout)
                sock.connect((ip, port) if fam == socket.AF_INET else (ip, port, 0, 0))
                try:
                    banner = sock.recv(128).split(b"\r\n")[0].decode(errors="replace")
                except socket.timeout:
                    banner = ""
            ips = [a[1] for a in addrs]
            if banner.startswith("SSH-"):
                return Result(CONNECTED, f"SSH server answered at {ip}:{port} ({banner}). Login is not tested here.",
                              "", [], {"resolved": ips, "address": ip, "banner": banner}, time.time())
            return Result(DEGRADED, f"{ip}:{port} accepts connections but sent no SSH banner",
                          "no_banner", ["Another service is using this port", "SSH is overloaded or stuck"],
                          {"resolved": ips, "address": ip})
        except ConnectionRefusedError:
            refused = True
            errors.append(f"{ip}: refused")
        except (socket.timeout, TimeoutError):
            errors.append(f"{ip}: timed out")
        except OSError as exc:
            errors.append(f"{ip}: {exc.strerror or exc}")
    ips = [a[1] for a in addrs]
    if refused:
        return Result(DISCONNECTED, f"{host} is reachable but refused SSH on port {port} ({'; '.join(errors)})",
                      "tcp_refused", ["SSH is disabled on the Pi (on the Pi: sudo systemctl enable --now ssh)",
                                      "Wrong SSH port"], {"resolved": ips})
    return Result(DISCONNECTED, f"No answer from {host} on port {port} ({'; '.join(errors)})", "tcp_timeout",
                  ["The Pi is off, booting, or on a different network",
                   "The name resolves to an old/IPv6 address. Try the Pi's IPv4 address",
                   "A firewall blocks port 22"], {"resolved": ips})


def probe_pi_service(host: str, port: int = 8000, timeout: float = 3.0) -> Result:
    url_host = f"[{host}]" if ":" in host else host
    url = f"http://{url_host}:{port}/api/health"
    try:
        _resolve(host, port, timeout)
    except (socket.gaierror, TimeoutError, UnicodeError) as exc:
        return Result(DISCONNECTED, f"Could not resolve {host}: {exc}", "dns", DNS_CAUSES)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "AeroTHON-GCS-probe"}), timeout=timeout) as r:
            body = json.loads(r.read(4096).decode())
        if not body.get("ok"):
            return Result(DEGRADED, f"{url} answered but reported not ok", "unhealthy")
        return Result(CONNECTED, f"Pi GCS {body.get('version', '?')} answering in {body.get('mode', '?')} mode",
                      "", [], {"url": f"http://{url_host}:{port}/", "version": body.get("version"),
                               "mode": body.get("mode")}, time.time())
    except urllib.error.HTTPError as exc:
        return Result(ERROR, f"{url} returned HTTP {exc.code}", "http_error", ["Another program is using this port"])
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, ConnectionRefusedError):
            return Result(DISCONNECTED, f"The Pi answered but nothing listens on port {port}", "service_stopped",
                          ["The aerothon-gcs service is stopped or crashed (on the Pi: sudo systemctl status aerothon-gcs)",
                           "The GCS was never deployed. Run Deploy-GCS.cmd",
                           "GCS_PORT on the Pi is not this port"])
        return Result(DISCONNECTED, f"No answer from {url}: {reason}", "timeout",
                      ["The Pi is off or on a different network", "A firewall blocks the port"])
    except (socket.timeout, TimeoutError):
        return Result(DISCONNECTED, f"No answer from {url} within {timeout:.0f} s", "timeout",
                      ["The Pi is busy or on a different network"])
    except (ValueError, OSError) as exc:
        return Result(ERROR, f"Unexpected answer from {url}: {exc}", "bad_response")


def probe_tiles(url: str, cached_tiles: Callable[[], int], timeout: float = 5.0) -> Result:
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "AeroTHON-GCS (connectivity check)"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status >= 400:
                raise urllib.error.HTTPError(url, r.status, "bad status", r.headers, None)
        return Result(CONNECTED, "Map tile server reachable", "", [], {"cached": cached_tiles()}, time.time())
    except Exception as exc:
        n = cached_tiles()
        causes = ["No internet on the computer running this backend", "Tile server blocked or down"]
        if n:
            return Result(DEGRADED, f"Tile server unreachable ({type(exc).__name__}). Showing {n} cached tiles only.",
                          "offline_cached", causes, {"cached": n})
        return Result(DISCONNECTED, f"Tile server unreachable ({type(exc).__name__}) and no tiles cached", "offline", causes, {"cached": 0})
