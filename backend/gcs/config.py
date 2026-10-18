"""Runtime configuration, read once from environment variables (and an optional .env file).

Nothing in here is a validated competition limit. Warning thresholds are operator
defaults and can be changed at runtime from the Settings page.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
GCS_DIR = BACKEND_DIR.parent


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader so we do not need python-dotenv on the Pi."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv(GCS_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


# Same candidates the existing pi_manual.py probes (CUAV X7+ USB), plus common Pi UARTs.
DEFAULT_SERIAL_CANDIDATES = [
    "/dev/serial/by-id/usb-ArduPilot_CUAV-X7_2E003A000E51333037343333-if00",
    "/dev/ttyACM0",
    "/dev/serial/by-id/usb-ArduPilot_CUAV-X7_2E003A000E51333037343333-if02",
    "/dev/ttyACM1",
]


@dataclass
class Settings:
    # "live"  = real flight controller (serial/UDP/TCP given by MAVLINK_CONNECTION or auto-detect)
    # "sitl"  = external ArduPilot SITL (MAVLINK_CONNECTION, e.g. tcp:127.0.0.1:5760)
    # "sim"   = built-in simulated vehicle, started by the backend. Always labelled SIMULATED.
    # "offline" = laptop GCS with no flight controller: planning, saved missions, logs, Pi monitoring.
    mode: str = field(default_factory=lambda: os.environ.get("GCS_MODE", "sim").lower())
    mavlink_connection: str = field(default_factory=lambda: os.environ.get("MAVLINK_CONNECTION", "auto"))
    mavlink_baud: int = field(default_factory=lambda: int(os.environ.get("MAVLINK_BAUD", "115200")))
    serial_candidates: list[str] = field(default_factory=lambda: [
        p for p in os.environ.get("MAVLINK_SERIAL_CANDIDATES", "").split(",") if p.strip()
    ] or list(DEFAULT_SERIAL_CANDIDATES))
    gcs_sysid: int = field(default_factory=lambda: int(os.environ.get("GCS_SYSID", "255")))
    gcs_compid: int = field(default_factory=lambda: int(os.environ.get("GCS_COMPID", "190")))
    # If false (default) arm / mode / mission start / RTL / servo buttons are refused by the API.
    allow_vehicle_commands: bool = field(default_factory=lambda: _bool("ALLOW_VEHICLE_COMMANDS", False))
    # If false the backend never sends MAV_CMD_SET_MESSAGE_INTERVAL (pi_manual.py did send these).
    request_stream_rates: bool = field(default_factory=lambda: _bool("REQUEST_STREAM_RATES", True))
    heartbeat_timeout_s: float = field(default_factory=lambda: _float("HEARTBEAT_TIMEOUT_S", 3.0))
    stale_position_s: float = field(default_factory=lambda: _float("STALE_POSITION_S", 3.0))

    host: str = field(default_factory=lambda: os.environ.get("GCS_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: int(os.environ.get("GCS_PORT", "8000")))
    # Access token for every API call. Generated per run if not set (printed at startup).
    token: str = field(default_factory=lambda: os.environ.get("GCS_TOKEN") or secrets.token_urlsafe(18))
    token_was_generated: bool = field(default_factory=lambda: not os.environ.get("GCS_TOKEN"))
    # Optional second secret for Pi management (service restart). Empty = management actions disabled.
    admin_token: str = field(default_factory=lambda: os.environ.get("GCS_ADMIN_TOKEN", ""))
    allowed_services: list[str] = field(default_factory=lambda: [
        s.strip() for s in os.environ.get("ALLOWED_SERVICES", "aerothon-gcs").split(",") if s.strip()
    ])

    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("GCS_DATA_DIR", str(GCS_DIR / "data"))))
    frontend_dist: Path = field(default_factory=lambda: Path(os.environ.get("GCS_FRONTEND_DIST", str(GCS_DIR / "frontend" / "dist"))))
    record_tlog: bool = field(default_factory=lambda: _bool("RECORD_TLOG", True))

    # Camera: "builtin" runs the same RTSP->MJPEG relay and SIYI UDP control as pi_manual.py,
    # "external" only embeds CAMERA_EXTERNAL_URL, "off" disables the camera module.
    camera_mode: str = field(default_factory=lambda: os.environ.get("CAMERA_MODE", "builtin").lower())
    siyi_ip: str = field(default_factory=lambda: os.environ.get("SIYI_IP", "192.168.144.25"))
    siyi_rtsp: str = field(default_factory=lambda: os.environ.get("SIYI_RTSP", ""))
    siyi_sdk_port: int = field(default_factory=lambda: int(os.environ.get("SIYI_SDK_PORT", "37260")))
    camera_external_url: str = field(default_factory=lambda: os.environ.get("CAMERA_EXTERNAL_URL", ""))
    camera_width: int = field(default_factory=lambda: int(os.environ.get("CAMERA_WIDTH", "960")))
    camera_fps: int = field(default_factory=lambda: int(os.environ.get("CAMERA_FPS", "15")))
    gimbal_max_speed: int = field(default_factory=lambda: int(os.environ.get("GIMBAL_MAX_SPEED", "20")))
    # Optional test source for camera relay in sim mode (any ffmpeg input). Empty = no video in sim.
    sim_video_source: str = field(default_factory=lambda: os.environ.get("SIM_VIDEO_SOURCE", ""))

    sim_home_lat: float = field(default_factory=lambda: _float("SIM_HOME_LAT", 12.9716))
    sim_home_lon: float = field(default_factory=lambda: _float("SIM_HOME_LON", 77.5946))
    sim_port: int = field(default_factory=lambda: int(os.environ.get("SIM_PORT", "14590")))

    # Where this backend runs. "pi" = on the Raspberry Pi next to the flight controller;
    # "laptop" = on the operator laptop (offline planning / simulator). Default follows the mode.
    role: str = field(default_factory=lambda: os.environ.get("GCS_ROLE", "").lower())
    # The Pi to monitor from the laptop (reachability + GCS service). Empty = not monitored.
    # Use the hostname by default; enter the Pi's LAN IP in Settings if .local names do not resolve.
    pi_host: str = field(default_factory=lambda: os.environ.get("PI_HOST", ""))
    pi_ssh_port: int = field(default_factory=lambda: int(os.environ.get("PI_SSH_PORT", "22")))
    pi_gcs_port: int = field(default_factory=lambda: int(os.environ.get("PI_GCS_PORT", "8000")))
    # Automatic reconnect: exponential backoff from RETRY_BASE_S up to RETRY_MAX_S, with jitter.
    retry_base_s: float = field(default_factory=lambda: _float("RETRY_BASE_S", 1.0))
    retry_max_s: float = field(default_factory=lambda: _float("RETRY_MAX_S", 30.0))
    health_interval_s: float = field(default_factory=lambda: _float("HEALTH_INTERVAL_S", 5.0))
    # Map tile connectivity check (HEAD request, at most once per TILE_CHECK_S while online)
    tile_check_url: str = field(default_factory=lambda: os.environ.get(
        "TILE_CHECK_URL", "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/0/0/0"))
    tile_check_s: float = field(default_factory=lambda: _float("TILE_CHECK_S", 60.0))

    def __post_init__(self) -> None:
        if self.mode not in ("live", "sitl", "sim", "offline"):
            self.mode = "sim"
        if self.role not in ("pi", "laptop"):
            self.role = "pi" if self.mode == "live" else "laptop"
        self.retry_base_s = min(max(self.retry_base_s, 0.2), 60.0)
        self.retry_max_s = min(max(self.retry_max_s, self.retry_base_s), 600.0)
        if not self.siyi_rtsp:
            self.siyi_rtsp = f"rtsp://{self.siyi_ip}:8554/main.264"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "missions").mkdir(exist_ok=True)
        (self.data_dir / "tlogs").mkdir(exist_ok=True)
        (self.data_dir / "params").mkdir(exist_ok=True)
        (self.data_dir / "snapshots").mkdir(exist_ok=True)

    @property
    def source_label(self) -> str:
        return {"live": "LIVE", "sitl": "SITL", "sim": "SIMULATED", "offline": "OFFLINE"}[self.mode]

    @property
    def mode_switch_allowed(self) -> bool:
        """Only a laptop backend without a real flight controller may switch OFFLINE <-> SIMULATED.
        A live/SITL backend never switches to simulated data."""
        return self.role == "laptop" and self.mode in ("offline", "sim")


settings = Settings()
