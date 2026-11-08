# Implementation status

Version 1.5.0 (Mission Planner features including the former "not planned" list, guarded Follow Me and formation flying). Tests last run on 2026-10-18 on Linux:
- `cd backend && python -m pytest -q`: **122 passed** (Python 3.11, PowerShell 7.4.6 for the deploy-script tests).
- `cd frontend && node e2e/reliability.e2e.mjs`: **23/23 browser checks passed** (Chromium, laptop OFFLINE mode against a fake Pi).
- `cd frontend && node e2e/features.e2e.mjs`: **49/49 browser checks passed** (Chromium, built-in simulator with a second simulated drone).
- **Real ArduPilot SITL** (ArduCopter 4.5.7 built from source, `GCS_MODE=sitl` over TCP): link, 1390-parameter fetch, parameter write with backup, mission / fence (polygon + circle red zones) / rally upload and download round-trips, command guards, GUIDED arm, takeoff, fly-here (red zone and fence refusals), change altitude, RTL, land, a full AUTO mission with DO_SET_SERVO, health and pre-arm, MAVLink inspector, DataFlash download (byte-identical), MAVFTP, gyro/baro calibration and a browser smoke test all passed. It found one bug (an autopilot reboot over TCP did not bump the link epoch, so an old confirmation could be replayed); fixed and re-tested against SITL. SITL also showed five smaller problems, now fixed and covered by `test_sitl_fixes.py` (not re-run in SITL): a false "Heartbeat lost" while a DataFlash log downloads, battery alarms that assumed a 4S pack (now the autopilot's BATT_LOW_VOLT / BATT_CRT_VOLT, else 3.5 / 3.4 V per cell with the cell count guessed from the highest voltage, and "No flight battery connected" on USB power), stale pre-arm messages, an unknown parameter answered with HTTP 200, and backup files that could overwrite each other within one second.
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

## Mission Planner style features (v1.2.0), tested in the simulator

| Feature | How it was tested |
| --- | --- |
| Survey grid over a drawn polygon (camera footprint, overlap, angle, overshoot, inset, start corner, speed, distance trigger, camera down) | `test_survey.py`, browser check `features.e2e.mjs` 1-2 |
| Circle and multi-ring circle survey, spline option | `test_survey.py` |
| Measure tool, reverse waypoints (keeps takeoff/landing), set all altitudes, insert after selection, zoom to home | Typecheck + manual UI in sim |
| Offline map download for the plan area or current view (zoom range, estimate, cap 4000 tiles, throttled, cancel) | `test_tiles.py` against a local fake tile server |
| Fly here (right-click / long-press on the Fly map), change altitude, change speed, Loiter, Auto/resume, set waypoint, set home, relay | `test_flight_actions.py`, browser checks 10-11 |
| Fly here refused when disarmed, below/above the altitude limits, inside a red zone or outside the geofence | `test_goto_requires_armed...`, `test_goto_refuses_red_zone_and_outside_fence` |
| Status page: pre-arm state and "Run pre-arm checks", sensor health, EKF variances, vibration and clipping, RC inputs, servo outputs | `test_vehicle_health.py`, browser check 3 |
| Messages tab (autopilot only, severity filter, search) and MAVLink inspector (every message, rate, fields) | `test_vehicle_health.py`, browser checks 4-5 |
| Parameter editor: search name/description, documented units, range, options, bitmask; edit several then write once | `test_param_editor.py`, browser checks 6-9 |
| Parameter descriptions from ArduPilot `apm.pdef.xml` (download or upload) or a Mission Planner metadata XML | `test_parse_pdef_and_mp_formats` (handwritten fixtures; the build environment could not reach the ArduPilot server) |
| Load a `.param` file (MP, MAVProxy or QGC format), compare with the vehicle, write only the selected rows; save `.param` | `test_param_file_formats_and_compare`, `test_meta_upload_compare_export_and_bulk_write` |
| Multi-parameter write: one backup first, each value confirmed by the vehicle's echo, refused while armed or with writes disabled | `test_meta_upload_compare_export_and_bulk_write` |
| Spoken alerts (browser speech): new warnings, critical ones repeated, arm/disarm, mode, battery steps, autopilot errors; off by default, top-bar toggle | Browser check (toggle); speech output itself not verifiable headless |
| Flight-mode slots FLTMODE1-6 with the live switch position highlighted; written through the backed-up multi-parameter write | `test_flight_modes_follow_params_and_switch`, browser check |
| Accelerometer 6-position calibration driven by the autopilot's position requests; level, barometer, gyro | `test_full_accel_calibration_walks_six_positions`, browser check |
| Onboard compass calibration with progress, fitness, accept/cancel | `test_compass_calibration_reports_progress_and_result`, browser check |
| Motor test: props-off checkbox + typed PROPS OFF, max 30 % throttle and 5 s, refused while armed | `test_motor_test_guards`, browser checks |
| KML/KMZ import: each polygon/line/point can become geofence, red zone, survey area or waypoints | `test_kml.py`, browser check (imported zone then refused fly-here into it) |
| DataFlash logs: list and download over MAVLink with gap re-requests, open a .bin from the laptop, quick review (modes, ERR, vibration, battery, GPS) and graphs | `test_dflogs.py` (byte-exact download after a dropped chunk), browser checks |
| Replay of recorded flights on a map with a slider and 0.5x-10x speed | Browser check |

| Gauges (speed, altitude, climb, battery) on the Fly page | Browser check (four live gauges) |
| Circular red zones (FENCE_CIRCLE_EXCLUSION both ways), leg-crossing and fly-here checks against circles | `test_mission.py` |
| UTM conversion and entry, UTM in pasted coordinates, points of interest saved with the plan | `test_utm_roundtrip_and_paste`, browser check |
| Servo / relay tab (low / trim / high, motor outputs need PROPS OFF) | Browser check (outputs listed) |
| PID tuning panel (ATC / PSC / INS / MOT groups, multi-write with backup) | Browser check (panel lists gains); writes use the tested multi-parameter path |
| MAVFTP file browser and download (read-only, refused while armed) | `test_mavftp.py`, browser check (SD card listed from the simulator) |
| Joystick: MANUAL_CONTROL at 10 Hz, 0.5 s dead-man, throttle-low enable, one owner, flag off by default | `test_joystick.py` (simulator); browser check only that it stays locked with the flag off. **No real gamepad was used.** |
| ESC calibration (props off + typed PROPS OFF, ESC_CALIBRATION=3 then cancel to 0) | Browser check against the simulator's parameter. **The power-up calibration itself was not run on ESCs.** |
| Firmware upload (.apj parse, board id check before erase, erase, program, CRC verify, reboot, link released and restarted) | `test_firmware.py` against an **emulated bootloader**; browser check that a bad file is rejected and upload stays disabled in SIM. **Never run on a real flight controller.** |

| ADS-B traffic on the map and list, proximity warning (1000 m / 150 m), advisory only | `test_traffic_switch_and_formation` (simulated airliner), browser checks |
| Other vehicles on the link (read-only list and map) and switching which vehicle is controlled (link epoch bumps, parameters cleared) | `test_traffic_switch_and_formation`, browser check |
| Formation flying (`ALLOW_SWARM`): leader + follower slots, ≥ 5 m separation, GUIDED-only, never arms, red-zone/fence/altitude check per target, 1 s dead-man | `test_traffic_switch_and_formation` (two simulated drones: follower reached its slot, stopped 1 s after the keep-alive stopped) |
| Follow Me (`ALLOW_FOLLOW_ME`): browser location, accuracy ≤ 15 m, jump > 30 m stops, GUIDED-only, 1 s dead-man | `test_follow_me_streams_and_stops` (simulator). **No real phone/laptop GPS was used.** |
| Photo geotagging (EXIF GPS written, original EXIF kept, time zone + clock offset, ZIP download) | `test_geotag_*` (synthetic JPEGs, both byte orders), browser check (tab). **No real camera photos were used.** |
| Antenna tracker angles and MAVLink forwarding; FlightGear / X-Plane view output | `test_bridges_forward_and_view`, `test_look_angles`, browser check (packets sent). **Not run with a real tracker, FlightGear or X-Plane.** |
| Elevation graph and terrain-following data (TERRAIN_REQUEST answered from SRTM-based tiles) | `test_elevation_*` (synthetic tile), browser check (graph drawn with real tiles downloaded in the build environment). **Terrain following not flown, not tested in SITL.** |
| SiK radio configuration (AT commands, remote first, read-back) | `test_sik_read_and_write_remote_first` against an emulated radio pair. **No real radio.** |
| DroneCAN node list (CAN forwarding, NodeStatus decode) | `test_nodestatus_*`, simulator nodes, browser check. **No real CAN bus.** |
| Lua script upload / remove over MAVFTP | `test_lua_aux_payload_can_and_reboot_guard`, browser check (list) |
| Aux functions (allow-list), camera trigger, MAVLink gimbal | Same test + browser check |
| Vehicle configuration pages (battery, failsafe, frame/vehicle type, transponder, terrain, scripting, CAN, mount), OSD layout editor, radio calibration | Browser checks (OSD item moved and written); writes use the tested multi-parameter path |
| Video recording on the Pi (5-minute .mkv segments, disk guard, auto on arm) | `test_video_recording_sim_source` (ffmpeg test source). **Not run with the SIYI stream.** |
| Pi reboot (admin token, typed REBOOT, Pi role only, refused while armed) | Guard tested; the reboot itself was not run |
| Person detection works offline (TF.js + COCO-SSD shipped in the app) | Headless browser with every CDN request blocked found 2 people in a test photo |

Not run for these features: any of it on the real X7+ (calibrations, motor test, log download speed over the radio and real log formats included) (pre-arm messages, EKF, vibration, parameter metadata for the exact firmware), the ArduPilot metadata download (blocked in the build environment), and real tile servers.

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

- Person detection now ships with the app (about 20 MB, works offline). It is an operator aid only and was not checked on real camera video.
- SITL mode was run against real ArduPilot SITL 4.5.7 (see the top of this file); Plane / Rover SITL was not run.
- The `GCS` folder is now a Git repository (history included). There is no remote (GitHub) configured.

## Not implemented

- Mission Planner plugins and its Python scripting (tied to Mission Planner's .NET runtime; a Python runner in the GCS would be an unrestricted shell). Lua scripts on the flight controller are supported instead.
- Mission Planner's bundled no-fly-zone datasets (its own data, not for India); import your own KML/KMZ zones.
- (Pi reboot is now available behind GCS_ADMIN_TOKEN, typed REBOOT and a sudoers rule; see README.)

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
