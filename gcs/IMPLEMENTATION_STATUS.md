# Implementation status

Version 1.1.0 (reliability upgrade). Tests last run on 2026-10-18 on Linux:
- `cd backend && python -m pytest -q`: **65 passed** (Python 3.11, PowerShell 7.4.6 for the deploy-script tests).
- `cd frontend && node e2e/reliability.e2e.mjs`: **23/23 browser checks passed** (Chromium, laptop OFFLINE mode against a fake Pi).
- `Deploy-GCS.ps1` run by hand against a local OpenSSH server for 13 failure and success cases (see `docs/FAILURE_TESTING.md`).

The 42 original tests still pass. The browser UI was also checked end to end, using Playwright against the built-in simulator.
**No test of any kind was run on the real CUAV X7+, Raspberry Pi 5 or SIYI A8 mini.**

## Working and tested (simulator / automated)

| Feature | How it was tested |
| --- | --- |
| Single MAVLink owner thread; refuses a serial port held by another process | `test_link.py` |
| Telemetry parsing: mode, armed, GPS, battery, attitude, GCS/gimbal heartbeats ignored, sysid lock | `test_telemetry.py` |
| Heartbeat-loss detection and recovery; stale position marked stale; GPS no-fix explicit | `test_telemetry.py`, `test_heartbeat_loss_and_recovery`, UI check (link-drop fault) |
| LIVE / SITL / SIMULATED label | `test_status_is_labelled_simulated`, UI |
| Token auth on API and WebSocket | `test_auth_required` |
| Mission editor: add, drag, edit, reorder, delete; coordinate paste (decimal, DMS) | UI check, `test_parse_coordinates_decimal_and_dms` |
| Mission validation: bad coords, unsupported commands, empty plan, altitude, distance incl. RTL leg, fence/red-zone conflicts | `test_mission.py` |
| Save/load mission files; QGC `.waypoints` and JSON import/export | `test_mission_files_and_import`, `test_waypoints_file_roundtrip`, `test_json_roundtrip` |
| Upload/download/clear with acks, bounded retries under packet loss, cancel; failure shown, never false success | `test_mission_upload_download_roundtrip`, `test_upload_retries_under_packet_loss`, `test_upload_cancel`, `test_invalid_plan_is_not_uploaded` |
| Geofence + rally upload; red zones drawn on map | `test_fence_upload_and_failsafe_checklist`, UI |
| No auto-arm/auto-start; vehicle commands disabled by default, need confirmation, report COMMAND_ACK | `test_commands_disabled_by_default`, `test_commands_need_confirmation_and_report_ack` |
| Browser refresh sends no commands (commands only come from button + confirm dialog) | Code review + UI check |
| Failsafe checklist from fetched params | `test_fence_upload_and_failsafe_checklist` |
| System page read-only without admin token | `test_system_endpoint_is_read_only_without_admin` |
| Detection/QR logging with position, rejected without valid position | `test_detection_logging_uses_valid_position`, UI with a QR test image as video |
| Flight recorder (auto on arm), tlog, CSV/KML/GeoJSON export, mission clock | UI check in sim |
| Camera relay (ffmpeg MJPEG) using a test video source | UI check in sim |

## Reliability upgrade (v1.1.0), tested without hardware

| Feature | How it was tested |
| --- | --- |
| Separate state per subsystem (laptop backend, WebSocket, Pi SSH, Pi GCS service, MAVLink, camera, tiles, detector) with last success / last data times | `test_reliability.py`, browser check 10 |
| SSH reachable is not reported as MAVLink, MAVLink not as camera | `test_ssh_banner_means_reachable_but_login_untested`, `test_7_...` |
| Automatic retry with exponential backoff + jitter, reset on success, manual retry joins a running attempt | `test_backoff_...`, `test_10_...`, `test_manual_retry_skips_backoff_wait...` |
| WebSocket reconnect with bounded backoff and an 8 s stale-data watchdog | `test_9_...`, browser checks 16-19 |
| One notification manager: deduplicated toasts with counts, non-blocking dialog, dismiss keeps retrying, success toast on recovery | browser checks 1-9 |
| Laptop OFFLINE mode (no vehicle commands), simulator only on explicit switch, LIVE never switches | `test_12_...`, `test_live_backend_never_switches_to_simulator`, browser check 14 |
| Command guard: session id + link epoch + nonce; stale or repeated commands refused; buttons disabled when MAVLink is down/stale/unknown | `test_14_...`, browser checks 15, 17, 22 |
| Mission drafts kept in the browser through outages and reloads; browser / GCS / vehicle sync shown separately | browser checks 18, 20, 21 |
| Connection settings with validation, Test connection, Copy diagnostics without secrets | `test_connection_settings_validate...`, browser checks 11-13 |
| Deploy script: numbered steps, failure category, exit codes, report file, retry/wait/settings menu, laptop fallback, success only after the health check | `test_deploy_scripts.py` (pwsh) + manual sshd runs |
| Backend stops within ~4 s on Ctrl+C / `systemctl stop` even with a camera stream open (fixed a v1 hang) | `test_shutdown_is_bounded_with_open_camera_stream` |

Not run: Windows PowerShell 5.1 and the `.cmd` launchers on Windows, the interactive deploy menu (R/W/S/L/D/C keys), password and sudo prompts, and every case against the real Pi.

## Implemented but not hardware-tested

- Live connection to the X7+ over USB (same device paths and baud as `pi_manual.py`).
- SIYI RTSP relay and gimbal control (ported from `pi_manual.py`, which is known to work, but not re-run in the GCS).
- Arm, mode change, takeoff, mission start, RTL/land, servo/gripper commands on real ArduPilot.
- Parameter write with backup and read-back verification (off by default).
- Pi health: CPU, temperature, throttling, RAM, disk, uptime, network, Wi-Fi, services, logs (tested on Linux, not on a Pi 5).
- Allow-listed service restart (needs `GCS_ADMIN_TOKEN` and the sudoers rule in README).
- `install_pi.sh` and the systemd service on a real Pi. The deploy and laptop scripts ran under PowerShell 7 on Linux only, not on Windows.
- Map tile cache (the build environment blocked tile servers, so only the offline path was seen).

## Partial

- Person detection uses COCO-SSD in the laptop browser and loads it from a CDN (needs internet). It is an operator aid only and was not checked on real camera video.
- SITL mode (`GCS_MODE=sitl`) uses the same code as live, but was not run against real ArduPilot SITL; only the built-in simulator was used.
- Git: history exists in the build copy and is delivered as `GCS_backups\GCS-git-2026-10-18.bundle` (see `plan.md`); the `GCS` folder itself is not a Git repository.

## Not implemented

- Full Mission Planner parity (survey grids, terrain following, log analysis, firmware upload).
- Video recording to disk on the Pi (snapshots only).
- Multiple vehicles.
- Reboot of the Pi from the UI (deliberately left out; only an allow-listed service restart exists). An autopilot reboot command exists but is behind `ALLOW_VEHICLE_COMMANDS`, needs confirmation and is refused while armed.

## Original plan acceptance checklist

| Item | Status |
| --- | --- |
| Clean startup instructions work | Written (README); laptop sim launcher tested on Linux only |
| Real and simulated data visibly distinguished | Tested (sim) |
| Heartbeat loss detected within configured timeout | Tested (sim) |
| Stale telemetry marked stale | Tested (sim) |
| GPS no-fix state explicit | Tested |
| Camera and telemetry failures reported separately | Tested (sim) |
| Browser refresh does not trigger flight commands | Tested (sim) |
| Waypoints created, edited, reordered, removed | Tested (sim UI) |
| Invalid coordinates and unsupported commands rejected | Tested |
| Mission file save/load | Tested |
| Upload/download handles acks and timeouts | Tested (sim) |
| Failure clearly shown, no false success | Tested (sim) |
| No auto-arm or auto-start after upload | Tested |
| Initial tests in SITL, then disarmed bench testing | Simulator done; **bench test still to do** |
| Pi CPU, RAM, temperature, disk, uptime | Implemented, not run on the Pi |
| Network/service status and recent logs | Implemented, not run on the Pi |
| Management endpoints authenticated | Tested |
| No unrestricted shell or arbitrary command endpoint | Code review: none exists |
| Restart requires deliberate confirmation | Implemented (typed confirmation + admin token) |
| Known-good revision backed up | v1 zip in `..\GCS_backups\` plus a Git bundle with both versions |
| App starts after reboot | systemd service written, not run on the Pi |
| Live video and telemetry simultaneously | Tested in sim only |
| Camera-loss and telemetry-loss demos understood | Fault injection available in sim; hardware demo to do |
| Operator checklist and limitations documented | README + Preflight page |
