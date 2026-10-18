# AeroTHON 2026 GCS

Browser-based ground control station for the team's CUAV X7+ (ArduPilot) quadcopter with a Raspberry Pi 5 companion and a SIYI A8 Mini camera. One Python backend on the Pi owns the flight-controller link, relays the camera and serves the web app. The laptop only needs a browser.

```
SIYI A8 Mini --RTSP/Ethernet 192.168.144.25--+
                                             |    Raspberry Pi 5 (aerothon-gcs service, port 8000)
CUAV X7+ (ArduPilot) --USB or TELEM UART-----+--> single MAVLink owner -> telemetry, missions, params, commands
                                             |    ffmpeg RTSP -> MJPEG relay, SIYI SDK (UDP 37260)
                                             |    Pi health, logs, SQLite, tlog recording
                                             v
                         Laptop browser on the same Wi-Fi: http://ignite.local:8000/?token=...
```

The existing camera panel (`..\pi_manual.py`, `..\Start-Aerothon.cmd`) is untouched and still works on its own. The GCS reuses its exact camera path (same RTSP URL, same ffmpeg MJPEG settings, same SIYI SDK commands and speed cap) but **the two must not run at the same time**, because both open the flight-controller port. `Deploy-GCS` stops `pi_manual.py`, and the GCS refuses to open a serial port that another process already holds.

## Quick start

### 1. Practice on the laptop (no hardware)
Needs Python 3.11+ on Windows ("Add to PATH" in the installer). Double-click **`scripts\Run-Sim-Laptop.cmd`**. The browser opens with a purple **SIMULATED** badge and frame. The simulated copter speaks real MAVLink, so you can plan, upload, arm, fly AUTO, and inject failures (link drop, GPS loss, low battery, packet loss) from the Fly page.

### 2. Deploy to the Pi
1. Pi and laptop on the same Wi-Fi (`TP-Link_4530`), camera Ethernet connected, CUAV X7+ plugged into the Pi.
2. Double-click **`scripts\Deploy-GCS.cmd`**. It packs this folder, copies it to `~/aerothon_gcs` on the Pi, installs Python packages in a venv, installs the `aerothon-gcs` systemd service (starts at boot), sets the camera Ethernet address the same way `Start-Aerothon.ps1` does, and opens the browser. Enter the Pi password when SSH asks (an SSH key avoids repeated prompts).
3. The address with the token is saved in `gcs_url.txt` (ignored by git). `scripts\Open-GCS.cmd` opens it again.
4. Stop with `scripts\Stop-GCS.ps1`. Go back to the old panel any time with `..\Start-Aerothon.cmd` (stop the GCS first).

First deployment creates `~/aerothon_gcs/.env` on the Pi with `GCS_MODE=live`, a random `GCS_TOKEN`, and **vehicle commands and parameter writes disabled**. Edit it with `nano ~/aerothon_gcs/.env`, then `sudo systemctl restart aerothon-gcs`.

### Manual commands (Pi)
```bash
bash ~/aerothon_gcs/scripts/install_pi.sh          # install / update
sudo systemctl restart aerothon-gcs                 # start / restart
journalctl -u aerothon-gcs -f                       # live log
curl http://localhost:8000/api/health               # backend alive?
```

## Configuration (`.env`)
See `.env.example` for every option. The important ones:

| Setting | Default | Meaning |
|---|---|---|
| `GCS_MODE` | `live` on Pi | `live` real FC, `sitl` external ArduPilot SITL, `sim` built-in simulator. Shown as LIVE / SITL / SIMULATED everywhere. |
| `MAVLINK_CONNECTION` | `auto` | `auto` probes the same CUAV X7+ USB ports as `pi_manual.py`. For TELEM UART use e.g. `/dev/ttyAMA0` (verify which device!) and set `MAVLINK_BAUD`. SITL: `tcp:127.0.0.1:5760`. |
| `ALLOW_VEHICLE_COMMANDS` | `false` | Enables arm / mode / takeoff / mission start / RTL / land / servo buttons. Each still needs a confirmation dialog, dangerous ones need a typed word. |
| `ALLOW_PARAM_WRITES` | `false` | Enables parameter edits (backup first, typed confirmation, refused while armed, reported only after the FC echoes the value). |
| `GCS_TOKEN` | random | Required by every API call and the WebSocket. Keep the URL private. |
| `GCS_ADMIN_TOKEN` | empty | Enables the allow-listed service restart on the System page. |
| `CAMERA_MODE` | `builtin` | `builtin` relay + gimbal, `external` embed `CAMERA_EXTERNAL_URL`, `off`. |
| `REQUEST_STREAM_RATES` | `true` | Sends `SET_MESSAGE_INTERVAL` for telemetry rates (pi_manual.py did the same). |

## What is on each page
- **Top bar**: data source badge, backend / MAVLink / camera health shown separately with ages, armed state, mode, GPS, battery, flight-recording indicator, the **15-minute mission clock** (rulebook slot; auto-starts at takeoff, manual start/stop/reset) and all warnings.
- **Fly**: map with vehicle, breadcrumb track, home, mission on vehicle (purple dashed), geofence (green), red zones (red), QR/observation markers. Camera, attitude indicator, telemetry, actions, recent events. Stale values are greyed and struck through; no position is drawn without a valid fix.
- **Plan**: click to add waypoints, drag to move, table editing, reorder, delete, undo (Ctrl+Z). Insert TAKEOFF, LOITER_TIME, DO_SET_SERVO / DO_GRIPPER (payload), DELAY, speed, yaw, LAND, RTL. Live validation (coordinates, altitude limits, command support, DO_JUMP targets, PWM range, geofence, red zones, legs crossing red zones). Geofence and red zones from pasted organiser coordinates (decimal or DMS) or clicks. **Mission 2 (SkyScan) skeleton** generator using the rulebook altitudes (5 m QR scan, 3 m corridor, 10 m scan, 5 m drop, return, land). Save/load on the Pi, import/export JSON and Mission Planner `.waypoints`. Upload mission / fence / rally with a summary dialog, progress, retries, cancel, and success only after the vehicle's ACK. Download and "use vehicle copy". Uploading never starts the mission.
- **Camera**: big video with reconnect and full screen, QR scanner (works offline; decoded codes are logged with time, position and a snapshot), optional person detection and **gimbal-only** tracking (ported from pi_manual.py: 20% speed cap, 6% deadband, stops after 1 s lost), D-pad / arrow keys, lock / follow / FPV, zoom 1-6x, Mission 1 observation logger.
- **Preflight**: failsafe checks read from parameters for rulebook 5.4 item 6 (RTL on low battery, RTL on datalink loss, geofence), plus RTL altitude, arming checks and EKF failsafe. Operator checklist. Parameter list with backups and optional confirmed editing.
- **System**: Pi CPU, load, temperature, under-voltage / throttling flags, RAM, disk, uptime, GCS process, ffmpeg, interfaces, Wi-Fi signal, default route, MAVLink and camera link status, services.
- **Logs**: event timeline (CSV export, operator notes), application log (download), flight recordings (auto on arm; CSV / KML / GeoJSON export) and raw `.tlog` files for Mission Planner / MAVExplorer. The rulebook asks teams to record flight data and share it with the jury after Mission 2.
- **Settings**: warning thresholds and mission validation limits. These are operator defaults, not validated competition limits.

## Safety model
- Nothing is sent to the vehicle on startup or page load except a 1 Hz GCS heartbeat, telemetry-rate requests and home-position requests. No auto-arm, auto-takeoff or auto mission start, ever.
- The GCS heartbeat means ArduPilot's GCS failsafe (`FS_GCS_ENABLE`) will trigger if the GCS stops while flying. That is the rulebook's "RTL on datalink loss". Know this before closing the GCS mid-flight.
- Commands are off by default, need confirmation, report the real `COMMAND_ACK` result, and never use the force-arm / force-disarm magic value. ArduPilot pre-arm checks and failsafes stay in charge.
- Missions are validated before upload and only reported as uploaded after `MISSION_ACK` accepted. Bounded retries (5 per step, 1.5 s timeout), cancel supported.
- No shell or arbitrary command endpoint. Pi management is read-only unless `GCS_ADMIN_TOKEN` is set, and then only `systemctl restart` of names in `ALLOWED_SERVICES` (needs a sudoers rule such as `ignite ALL=(root) NOPASSWD: /usr/bin/systemctl restart aerothon-gcs`).
- All API calls and the WebSocket require the token. Keep the GCS on the trusted LAN; do not port-forward it.

## Ports and addresses
| What | Where |
|---|---|
| GCS web + API + WebSocket | Pi `:8000` (`GCS_PORT`) |
| Old camera panel (pi_manual.py) | Pi `:8080`, only when started with Start-Aerothon |
| SIYI A8 Mini RTSP | `rtsp://192.168.144.25:8554/main.264` (Pi eth0 = 192.168.144.10/24) |
| SIYI SDK (gimbal) | UDP `192.168.144.25:37260` |
| Simulator | UDP `127.0.0.1:14590` (sim mode only) |

## Hardware notes (check before flying)
- `pi_manual.py` reads MAVLink over the **CUAV X7+ USB** port (`/dev/serial/by-id/usb-ArduPilot_CUAV-X7_...-if00`), not a TELEM UART. The GCS `auto` mode uses the same ports. To use TELEM instead: confirm the Pi UART device, wiring (TX/RX crossed, common ground, 3.3 V levels), and the matching ArduPilot `SERIALx_PROTOCOL` / `SERIALx_BAUD` from the CUAV X7+ port map before changing anything. Do not assume `SERIAL2`.
- The Pi user must be in the `dialout` group (install script adds it; reboot once).
- Bench-test with propellers off: telemetry, mission upload/download, failsafe readout, payload servo PWM.
- Map tiles are cached on the Pi as you view them. Open the field area once while online so the map works offline at the venue.
- Person detection downloads TensorFlow.js from a CDN (needs internet on the laptop, as before). QR decoding works offline.

## Development
```bash
# backend
cd backend && python3 -m venv ../.venv && ../.venv/bin/pip install -r requirements-dev.txt
GCS_MODE=sim GCS_TOKEN=dev ../.venv/bin/python -m gcs.main        # http://localhost:8000/?token=dev
../.venv/bin/python -m pytest -q                                  # 42 tests, uses the simulator
python -m gcs.sim_vehicle --port 14590                            # standalone simulated vehicle

# frontend (Node 18+)
cd frontend && npm install
npm run dev     # http://localhost:5173/?token=dev, proxies to the backend on :8000
npm run build   # writes frontend/dist, which the backend serves (dist is shipped, the Pi needs no Node)
```

## Troubleshooting
| Symptom | Check |
|---|---|
| "MAVLink: no link", error says port already open | Another process holds the port, usually `pi_manual.py`: `pkill -f pi_manual.py`. |
| "No serial device found" | USB cable / FC powered? `ls /dev/serial/by-id/`. Set `MAVLINK_CONNECTION` explicitly. |
| Link up but "waiting for heartbeat" | Wrong baud or port protocol (TELEM), or wrong `/dev` node. |
| Camera "no video" | Camera powered and on eth0? `ping 192.168.144.25`. ffmpeg installed? Error text is shown on the camera panel. |
| SIYI SDK "no reply" | UDP 37260 reachable? Video can work while gimbal control does not. |
| Map grey with "tiles unavailable" | No internet and the area was never cached. Telemetry and planning still work. |
| Page says "Bad token" | Use the URL from `gcs_url.txt` / Deploy output. |
| Backend log | `journalctl -u aerothon-gcs -n 100` or Logs page, or `data/gcs.log`. |

## Folder layout
```
GCS/
  backend/gcs/        config, link (MAVLink owner), telemetry, ops (missions/commands/params),
                      mission (model/validation/files), geo, camera (SIYI), pihealth, recorder,
                      store (SQLite), runtime, main (FastAPI), sim_vehicle
  backend/tests/      pytest suite (simulator-based protocol tests included)
  frontend/src/       React + TypeScript + Leaflet UI;  frontend/dist = built app
  scripts/            Deploy-GCS / Stop-GCS / Open-GCS / Run-Sim-Laptop (Windows), install_pi.sh, systemd unit
  .env.example        configuration template (copy to .env, never commit .env)
  plan.md             project plan and status for this folder
  IMPLEMENTATION_STATUS.md
```

Mission Planner source in `..\MissionPlanner-master` was not copied or modified (GPL-3.0). This GCS is a separate MAVLink client.
