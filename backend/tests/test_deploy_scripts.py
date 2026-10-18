"""Deploy-script failure handling (PowerShell). Skipped when pwsh is not installed.

Covers the network-level failures that need no Pi: invalid input, DNS failure, TCP refused,
argument quoting for console-mode commands, and that no failure is ever reported as deployed.
SSH auth / install / service / health-gate cases need an SSH server; see docs/FAILURE_TESTING.md.
"""
import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

GCS = Path(__file__).resolve().parents[2]
PWSH = os.environ.get("PWSH") or shutil.which("pwsh")
pytestmark = pytest.mark.skipif(not PWSH, reason="pwsh not installed (set PWSH=/path/to/pwsh)")


@pytest.fixture()
def gcs_copy(tmp_path):
    # run against a copy so deploy_logs/ and settings never land in the real folder
    dst = tmp_path / "GCS"
    (dst / "scripts").mkdir(parents=True)
    for f in (GCS / "scripts").glob("*.ps1"):
        shutil.copy(f, dst / "scripts" / f.name)
    (dst / "frontend" / "dist").mkdir(parents=True)  # the deploy checks the built UI exists first
    (dst / "frontend" / "dist" / "index.html").write_text("<html></html>")
    return dst


def deploy(gcs_copy, *args, timeout=90):
    p = subprocess.run([PWSH, "-NoProfile", "-File", str(gcs_copy / "scripts" / "Deploy-GCS.ps1"), "-NonInteractive", *args],
                       capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + p.stderr


def closed_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def assert_not_deployed(code, out, step):
    assert code == 2, out
    assert f"Deploy stopped at step '{step}'" in out, out
    assert "Nothing was claimed as deployed" in out
    assert "Deploy finished" not in out


def test_parse_all_scripts():
    for f in (GCS / "scripts").glob("*.ps1"):
        cmd = ("$e=$null; [System.Management.Automation.Language.Parser]::ParseFile('%s',[ref]$null,[ref]$e) | Out-Null; "
               "if ($e) { $e | %% { $_.Message }; exit 1 }" % f)
        p = subprocess.run([PWSH, "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, f"{f.name}: {p.stdout}"


def test_invalid_host_rejected(gcs_copy):
    code, out = deploy(gcs_copy, "-PiHost", "bad host;rm -rf ~")
    assert_not_deployed(code, out, "settings")
    assert "not a valid hostname" in out


def test_dns_failure(gcs_copy):
    code, out = deploy(gcs_copy, "-PiHost", "no-such-pi.invalid")
    assert_not_deployed(code, out, "name resolution")
    assert "IP address" in out  # tells the user to enter the Pi's IP
    reports = list((gcs_copy / "deploy_logs").glob("deploy-*.txt"))
    assert reports and "FAILED at 'name resolution'" in reports[0].read_text()


def test_tcp_refused(gcs_copy):
    code, out = deploy(gcs_copy, "-PiHost", "127.0.0.1", "-SshPort", str(closed_port()))
    assert_not_deployed(code, out, "tcp")
    assert "TCP connection (refused)" in out


def test_check_only_never_deploys(gcs_copy):
    code, out = deploy(gcs_copy, "-CheckOnly", "-PiHost", "127.0.0.1", "-SshPort", str(closed_port()))
    assert code == 2 and "5/8" not in out


def test_console_mode_quoting_and_exit_code(tmp_path):
    script = tmp_path / "q.ps1"
    script.write_text(
        ". '%s'\n"
        "$cases = @('-p', 'a b', 'x\"y', 'end\\', 'a b\\', '', \"pkill -f '[p]y' && echo 'x y' || exit 11\")\n"
        "$r = Invoke-Native 'python3' (@('-c', 'import sys,json; print(json.dumps(sys.argv[1:]))') + $cases) -Console\n"
        "\"CODE=$($r.Code) TYPE=$($r.GetType().Name)\"\n"
        "$r2 = Invoke-Native 'sh' @('-c', 'exit 12') -Console\n"
        "\"CODE2=$($r2.Code)\"\n" % (GCS / "scripts" / "GcsCommon.ps1"))
    p = subprocess.run([PWSH, "-NoProfile", "-File", str(script)], capture_output=True, text=True, timeout=60)
    lines = p.stdout.splitlines()
    import json
    assert json.loads(lines[0]) == ["-p", "a b", 'x"y', "end\\", "a b\\", "", "pkill -f '[p]y' && echo 'x y' || exit 11"]
    assert "CODE=0 TYPE=PSCustomObject" in p.stdout  # program output must not leak into the result
    assert "CODE2=12" in p.stdout
