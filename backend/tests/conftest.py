import os
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["GCS_NO_APP"] = "1"


def free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def sim_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("GCS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GCS_MODE", "sim")
    monkeypatch.setenv("GCS_TOKEN", "t0ken")
    monkeypatch.setenv("CAMERA_MODE", "off")
    monkeypatch.setenv("SIM_PORT", str(free_port()))
    monkeypatch.setenv("ALLOW_VEHICLE_COMMANDS", "true")
    from gcs.config import Settings
    return Settings()
