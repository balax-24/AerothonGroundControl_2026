"""Raspberry Pi / host health. Read-only metrics plus allow-listed service actions.

No shell is ever used: every subprocess call is a fixed argv list, and service names must be
in ALLOWED_SERVICES. Restart needs the admin token and explicit confirmation, and is audit-logged.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

import psutil

SERVICE_RE = re.compile(r"^[A-Za-z0-9@._-]{1,64}$")


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except Exception:
        return None


def cpu_temperature() -> float | None:
    raw = _read("/sys/class/thermal/thermal_zone0/temp")
    if raw and raw.lstrip("-").isdigit():
        return round(int(raw) / 1000.0, 1)
    try:
        temps = psutil.sensors_temperatures()  # type: ignore[attr-defined]
        for entries in temps.values():
            if entries:
                return round(entries[0].current, 1)
    except Exception:
        pass
    return None


def throttled() -> dict[str, Any] | None:
    """Raspberry Pi firmware throttling flags (under-voltage etc.) via vcgencmd, if present."""
    exe = shutil.which("vcgencmd")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "get_throttled"], capture_output=True, text=True, timeout=2).stdout.strip()
        val = int(out.split("=")[1], 16)
    except Exception:
        return None
    flags = {0: "under-voltage now", 1: "frequency capped now", 2: "throttled now", 3: "soft temp limit now",
             16: "under-voltage occurred", 17: "frequency capping occurred", 18: "throttling occurred",
             19: "soft temp limit occurred"}
    return {"raw": hex(val), "active": [n for b, n in flags.items() if val & (1 << b) and b < 16],
            "history": [n for b, n in flags.items() if val & (1 << b) and b >= 16]}


def wifi_signal() -> dict[str, Any] | None:
    raw = _read("/proc/net/wireless")
    if not raw:
        return None
    for line in raw.splitlines()[2:]:
        parts = line.split()
        if len(parts) >= 4:
            try:
                return {"iface": parts[0].rstrip(":"), "link": float(parts[2].rstrip(".")), "level_dbm": float(parts[3].rstrip("."))}
            except ValueError:
                continue
    return None


def interfaces() -> list[dict[str, Any]]:
    out = []
    stats = psutil.net_if_stats()
    io = psutil.net_io_counters(pernic=True)
    for name, addrs in psutil.net_if_addrs().items():
        if name == "lo":
            continue
        ipv4 = [a.address for a in addrs if a.family == socket.AF_INET]
        st = stats.get(name)
        c = io.get(name)
        out.append({"name": name, "ipv4": ipv4, "up": bool(st and st.isup), "speed_mbps": st.speed if st else None,
                    "rx_bytes": c.bytes_recv if c else None, "tx_bytes": c.bytes_sent if c else None})
    return out


def default_route() -> str | None:
    raw = _read("/proc/net/route")
    if not raw:
        return None
    for line in raw.splitlines()[1:]:
        f = line.split()
        if len(f) > 2 and f[1] == "00000000":
            gw = int(f[2], 16)
            return f"{socket.inet_ntoa(gw.to_bytes(4, 'little'))} via {f[0]}"
    return None


def service_state(name: str) -> str:
    if not SERVICE_RE.match(name):
        return "invalid-name"
    exe = shutil.which("systemctl")
    if not exe:
        return "no-systemd"
    try:
        return subprocess.run([exe, "is-active", name], capture_output=True, text=True, timeout=3).stdout.strip() or "unknown"
    except Exception as exc:
        return f"error: {exc}"


def restart_service(name: str, allowed: list[str]) -> dict[str, Any]:
    if name not in allowed or not SERVICE_RE.match(name):
        return {"ok": False, "message": f"Service '{name}' is not in the allow-list"}
    exe = shutil.which("systemctl")
    sudo = shutil.which("sudo")
    if not exe or not sudo:
        return {"ok": False, "message": "systemctl/sudo not available on this host"}
    # sudo -n: never prompt. Requires a sudoers rule for exactly these commands (see README).
    r = subprocess.run([sudo, "-n", exe, "restart", name], capture_output=True, text=True, timeout=30)
    return {"ok": r.returncode == 0, "message": (r.stderr or r.stdout).strip()[:300] or "restarted"}


def snapshot(allowed_services: list[str], process_start: float) -> dict[str, Any]:
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(str(Path.home()))
    try:
        load = os.getloadavg()
    except (OSError, AttributeError):
        load = None
    proc = psutil.Process()
    ffmpeg = [p.info for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]) if p.info["name"] == "ffmpeg"]
    model = _read("/proc/device-tree/model")
    return {
        "hostname": socket.gethostname(),
        "model": model.replace("\x00", "") if model else platform.machine(),
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu_percent": psutil.cpu_percent(interval=None),
        "cpu_per_core": psutil.cpu_percent(interval=None, percpu=True),
        "cpu_count": psutil.cpu_count(),
        "load": [round(x, 2) for x in load] if load else None,
        "temp_c": cpu_temperature(),
        "throttled": throttled(),
        "mem_total": vm.total, "mem_used": vm.total - vm.available, "mem_percent": vm.percent,
        "disk_total": disk.total, "disk_used": disk.used, "disk_percent": disk.percent,
        "uptime_s": round(time.time() - psutil.boot_time()),
        "gcs_uptime_s": round(time.time() - process_start),
        "gcs_cpu_percent": proc.cpu_percent(interval=None),
        "gcs_rss": proc.memory_info().rss,
        "ffmpeg": [{"pid": f["pid"], "rss": f["memory_info"].rss if f.get("memory_info") else None} for f in ffmpeg],
        "interfaces": interfaces(),
        "default_route": default_route(),
        "wifi": wifi_signal(),
        "services": [{"name": s, "state": service_state(s)} for s in allowed_services],
        "time": time.time(),
    }
