"""Single-owner enforcement: a device already opened by another process is detected."""
import subprocess
import sys
import time

from gcs.link import MavLink


def test_port_users_detects_other_process(tmp_path):
    dev = tmp_path / "fake_tty"
    dev.write_text("")
    p = subprocess.Popen([sys.executable, "-c", f"f=open({str(dev)!r});import time;time.sleep(30)"])
    try:
        for _ in range(50):
            users = MavLink.port_users(str(dev))
            if users:
                break
            time.sleep(0.1)
        assert users and f"PID {p.pid}" in users[0]
    finally:
        p.kill()
    assert MavLink.port_users(str(tmp_path / "nothing")) == []
