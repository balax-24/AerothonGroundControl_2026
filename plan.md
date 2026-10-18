# AeroTHON 2026 GCS: repository plan and status

This is the repository-specific plan the original `..\plan.md` asked for. The original plan is
left untouched one folder up. Feature-by-feature status is in `IMPLEMENTATION_STATUS.md`.

## Audit of `C:\Users\mithr\Downloads\Aerothon` (before any change)

Nothing in the existing folder was modified. Everything new lives in `GCS\`.

| Item | What it is | Verified facts |
| --- | --- | --- |
| `pi_manual.py` | Working single-file Pi panel (camera, gimbal, detection) | HTTP port 8080, token auth. Video: `rtsp://192.168.144.25:8554/main.264` relayed by ffmpeg (RTSP over TCP, scale 960, 15 fps, `-q:v 6`) as MJPEG. Gimbal: SIYI SDK over UDP 37260, commands 0x07/0x08/0x0c/0x0d/0x0f, speed cap 20, 0.45 s watchdog. MAVLink: CUAV X7 **USB** `/dev/serial/by-id/usb-ArduPilot_CUAV-X7_2E003A000E51333037343333-if00`, fallback `/dev/ttyACM0`, 115200. Person detection and QR in the browser. |
| `Start-Aerothon.ps1/.cmd` | Laptop launcher | SSH `ignite@ignite.local`, copies to `~/aerothon_manual`, netplan sets Pi `eth0` to `192.168.144.10/24`, writes `panel_token.txt`. |
| `Stop-Aerothon.ps1`, `*-Pi-Desktop.bat`, `README.txt` | Helpers for the above | Unchanged. |
| `MissionPlanner-master` (+ zip) | Mission Planner source, GPL-3.0 | Not used and no code copied. The GCS is a separate MAVLink client. |
| `panel_token.txt` | Secret | Not read and not copied. |
| Git | None | The folder is not a Git repository (see "Blockers"). |

**Differences from the original plan's assumptions**
- MAVLink currently reaches the Pi over the X7+ **USB** port, not a TELEM UART. The GCS probes the
  same USB devices first and also accepts `/dev/serial0`, `/dev/ttyAMA0` etc. via `MAVLINK_CONNECTION`.
  No `SERIALx` parameter was assumed or changed.
- `pi_manual.py` and the GCS both want the flight-controller port and the SIYI UDP port. Only one
  may run. `Deploy-GCS.ps1` stops `pi_manual.py` before starting the GCS, and the GCS refuses a
  serial port that another process already holds.

## Architecture

```text
SIYI A8 mini ─ RTSP 192.168.144.25:8554 ─┐   (same ffmpeg relay as pi_manual.py)
SIYI SDK UDP 37260 ──────────────────────┤
CUAV X7+ (ArduPilot) ─ USB/UART MAVLink ─┤
                                         ▼
               Raspberry Pi 5: one process, aerothon-gcs.service (port 8000)
               FastAPI + pymavlink (single MAVLink owner thread)
               ├─ telemetry state, freshness, warnings, events (SQLite)
               ├─ mission/fence/rally transfer (acks, retries, cancel)
               ├─ guarded commands + params (off by default, confirm + ack)
               ├─ camera relay + gimbal, detections log
               ├─ recorder (flights, track, tlog), mission clock
               ├─ Pi health (read-only) + allow-listed restart (admin token)
               └─ static React UI (frontend/dist), tile cache
                                         │ HTTP + WebSocket, token
                                         ▼
                        Laptop browser: Fly / Plan / Camera / Preflight / System / Logs / Settings
```

Modes: `live` (real X7+), `sitl` (external ArduPilot SITL), `sim` (built-in simulator speaking real
MAVLink over UDP, with fault injection). The top bar always shows LIVE, SITL or SIMULATED.

## Milestones

| Phase | Scope | State |
| --- | --- | --- |
| P0 | MAVLink owner, telemetry, heartbeat/stale/no-fix, map + track, existing SIYI feed in UI, simulator, token auth, tests | Done, tested in sim |
| P1 | Mission editor, validation, save/load/import/export, upload/download/clear with acks/retries/cancel, fence + red zones, Pi health, logs/events, guarded commands, params with backup | Done, tested in sim |
| P3 | Reliability: per-subsystem connection states, backoff retries, notifications, OFFLINE laptop mode, command replay guard, mission drafts, step-by-step deploy with failure categories and fallback | Done, tested without hardware (65 pytest, 23 browser checks, deploy script against a local SSH server) |
| P2 | Gimbal control, person detection + QR logging, mission clock, flight recorder + CSV/KML/GeoJSON, failsafe checklist, SkyScan template, tile cache, deploy scripts + systemd | Done, tested in sim (no hardware) |

## Next steps (hardware bench test, propellers OFF)

1. On the laptop: run `GCS\scripts\Run-Sim-Laptop.cmd` and practise the full workflow. `Run-GCS-Laptop.cmd` gives the OFFLINE laptop GCS that watches the Pi.
2. Run `GCS\scripts\Test-Pi.cmd`. It reports which step fails (name resolution, TCP, SSH login, service). If `ignite.local` does not resolve, use the Pi's IP (deploy menu option S).
3. Run `GCS\scripts\Deploy-GCS.cmd`. It stops `pi_manual.py`, installs the service, checks `/api/health` and opens the browser. On failure it keeps the laptop GCS available and offers retry.
4. Work through `docs\FAILURE_TESTING.md` on the bench (props off).
5. Bench, disarmed, props off, X7+ on USB:
   - Top bar shows LIVE and a heartbeat; GPS fix, battery and attitude update.
   - Unplug USB: "HEARTBEAT LOST" within 3 s, position marked stale; replug: recovers.
   - Camera panel shows the SIYI feed; pull the camera Ethernet: camera error shown separately from telemetry.
   - Gimbal buttons move the gimbal; stop/centre work.
   - Fetch parameters (Preflight page) and review the failsafe checklist. Change nothing yet.
   - Upload the mission, download it back, compare. Upload fence. Clear.
6. Only after the above: set `ALLOW_VEHICLE_COMMANDS=true` in `/home/ignite/aerothon_gcs/.env`,
   restart the service, and test arm/disarm with props off.
7. Field test with a safety pilot holding RC override.

## Blockers and open items

- **Nothing has been tested on the real X7+, Pi 5 or SIYI camera.** All results are from the built-in simulator and automated tests.
- Backups: `..\GCS_backups\GCS-v1-2026-10-18.zip` is v1 before the reliability upgrade.
  `..\GCS_backups\GCS-git-2026-10-18.bundle` holds the Git history (v1 baseline plus each upgrade step).
  To get a repository: `git clone ..\GCS_backups\GCS-git-2026-10-18.bundle GCS-repo`.
- Why `ignite.local` was unreachable could not be checked from here. The new deploy reports the step.
  Likely causes (not verified): laptop or Pi not on TP-Link_4530, Windows not resolving `.local` (mDNS),
  or SSH disabled on the Pi.
- Map tiles need internet the first time; tiles viewed once are cached on the Pi for offline use.
- The person detector (COCO-SSD) loads from a CDN, so the laptop needs internet for it; QR works offline.
- TELEM UART instead of USB would need the right `SERIALx` settings on the X7+, which were not inspected.
