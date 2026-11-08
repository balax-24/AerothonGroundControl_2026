# Ignite Knights 4.0 GCS: Technical Specification for Mission Software Integration

Oct 25, 2026 · @Ignite Knights

## Purpose and scope

Mission software talks to the drone only through the GCS HTTP API on port 8000. It never opens the flight controller's serial port itself. Follow that rule and the two programs cannot fight over the vehicle.

"Mission software" here means a separate program written by the team for the AeroTHON task, for example person detection, target search or payload drop logic. It can run on the Pi 5 next to the GCS, or on the laptop. It reads telemetry, builds or changes the mission, asks the GCS to fly it, and reports what it found.

This spec describes GCS version 1.5.1 (Ignite Knights 4.0 build); `GET /api/health` reports the version. Every endpoint, field and error code below comes from the GCS source code. Each one was also checked against the built-in simulator.

## System architecture

One program on the Pi 5, the GCS backend, owns the flight controller link and the camera. The browser and your mission software are both clients of it.

&#91;embedded content: System architecture · Pi 5, X7+, SIYI, laptop\]

Mission software can also run on the laptop: it then uses `http://ignite.local:8000` instead of `127.0.0.1`, over the same Wi-Fi. Network facts: the Pi's camera Ethernet is 192.168.144.10/24 and the camera is 192.168.144.25. The GCS answers on port 8000 on every Pi interface.

## Integration rules

These rules keep the GCS and the mission software from working against each other. Breaking the first one causes the most failures.

| Rule | Why |
| --- | --- |
| Never open the X7+ serial port (`/dev/ttyACM*`, `/dev/serial/by-id/...`) or the SIYI SDK port 37260 | The GCS owns both. A second program on the port corrupts MAVLink for both, and the GCS refuses to open a port another process already holds |
| Send every vehicle action through `POST /api/vehicle/command`, `/api/vehicle/upload` or `/api/vehicle/payload` | These check the link, the geofence, red zones and altitude limits before anything reaches the drone |
| Build a fresh guard (session\_id, link\_epoch, new nonce) for every command | A command built before a GCS restart or link drop is refused with 409, so old decisions are never replayed |
| Read state from `/ws` (5 Hz) or `GET /api/status`, and check `fresh.position_valid` and `fresh.heartbeat_ok` before acting | Stale data looks valid unless you check its age |
| Treat `ok: false` in a 200 response as a failure | The HTTP call worked but the vehicle refused or did not answer; `result` says which |
| Never arm or take off on your own in competition | Arming stays a human decision. Gate any automatic step behind a person pressing a button in your software |
| Keep `GCS_TOKEN` in an environment variable or a file outside the code | It is the only thing protecting the API on the Wi-Fi; never commit it or print it |
| Post results with `POST /api/detections` and notes with `POST /api/events` | They then show on the GCS map and in its timeline, and are saved with the flight |

One thing is not provided: a raw MAVLink stream for other programs. If your software truly needs raw MAVLink (for example MAVSDK or DroneKit), ask for a MAVLink forward to be added to the GCS. Do not connect to the flight controller directly.

## Authentication, configuration and safety flags

Every request except `GET /api/health` needs the GCS token. Send it as the header `X-GCS-Token: <GCS_TOKEN>`, or as `?token=<GCS_TOKEN>` on the WebSocket URL.

| Item | Value |
| --- | --- |
| Base URL on the Pi | `http://ignite.local:8000`, or `http://<pi-ip>:8000` when `.local` names don't resolve |
| Base URL from software on the Pi itself | `http://127.0.0.1:8000` |
| Token | `GCS_TOKEN` in `~/aerothon_gcs/.env` on the Pi |
| Admin header (Pi reboot, service restart only) | `X-GCS-Admin: <GCS_ADMIN_TOKEN>`; mission software should not need it |
| Missing or wrong token | `401` on HTTP, close code `4401` on the WebSocket |

The safety flags in `.env` decide what the API accepts. All of them default to `false`. Restart the service after changing one (`sudo systemctl restart aerothon-gcs`). `GET /api/config` shows their current values.

| Flag | What it unlocks | Mission software needs it for |
| --- | --- | --- |
| `ALLOW_VEHICLE_COMMANDS` | `/api/vehicle/command`, `/api/vehicle/payload`, `/api/vehicle/aux` | Mode changes, arm, takeoff, goto, servo, RTL |
| `ALLOW_PARAM_WRITES` | `/api/params/set`, `/api/params/set-many` | Normally nothing during a mission |
| `ALLOW_FOLLOW_ME`, `ALLOW_SWARM` | Follow Me and formation streaming | Not needed |

Mission upload (`/api/vehicle/upload`) works without `ALLOW_VEHICLE_COMMANDS`, but starting the mission does not.

## REST API reference

All bodies are JSON (`Content-Type: application/json`). These are the endpoints mission software needs; the GCS has about 140 in total, and the full list with schemas is at `http://<pi>:8000/openapi.json`, and as a browsable page at `/docs` when the laptop has internet.

| Method and path | Body or query | Returns | Guard |
| --- | --- | --- | --- |
| `GET /api/health` | none (no token) | `{ok, version, mode, role, time}` | none |
| `GET /api/config` | none | Version, `commands_enabled`, flags, mode names, supported mission commands, limits | none |
| `GET /api/status` | none | The same object the WebSocket sends as `telemetry` | none |
| `POST /api/mission/validate` | a Plan | `{ok, errors[], warnings[]}` | none |
| `GET` / `PUT /api/mission/active` | none / a Plan | The plan shown on the GCS Plan page | none |
| `POST /api/mission/template/skyscan` | `{home:[lat,lon], heading_deg, corridor_start_m, corridor_length_m, delivery_offset_m, payload_servo, release_pwm}` | A ready AeroTHON Plan (not sent to the drone) | none |
| `POST /api/mission/survey/grid`, `/survey/circle` | survey settings | Mission items for review | none |
| `POST /api/vehicle/upload` | `{plan, parts:["mission","fence","rally"], confirm, armed_ack, session_id, link_epoch, nonce}` | `{ok, started}`; progress via `GET /api/vehicle/transfer` | optional, recommended |
| `GET /api/vehicle/transfer` | none | `status.state`: `running`, `success`, `failed`, `cancelled`, plus what the drone confirmed | none |
| `POST /api/vehicle/download` | `{part}` | Starts a read-back of the drone's mission | none |
| `POST /api/vehicle/command` | `{action, confirm, session_id, link_epoch, nonce, ...}` (section Commands) | `{ok, result, attempts}` | required |
| `POST /api/vehicle/payload` | `{action: camera_trigger, mount, mount_retract, mount_neutral, pitch, yaw, ...guard}` | `{ok, result}` | required |
| `POST /api/detections` | `{kind, value, note, snapshot}` | The saved detection with the drone's position at that moment | none |
| `GET /api/detections` | none | All detections, newest first | none |
| `POST /api/events` | `{message, severity: info, warning or error}` | The event, shown in the GCS timeline | none |
| `GET /api/camera/snapshot` | none | One JPEG frame from the SIYI camera | none |
| `GET /api/camera/stream` | none | MJPEG stream of the camera | none |
| `POST /api/elevation/profile` | points along a path | Ground height under the path | none |
| `GET /api/traffic` | none | Other aircraft (ADS-B) and other vehicles | none |

## Live telemetry stream (WebSocket)

Connect to `ws://<pi>:8000/ws?token=<GCS_TOKEN>` for everything live; there is no need to poll. Every message is JSON `{type, ts, data}`, where `ts` is Unix time in seconds.

| `type` | When | `data` |
| --- | --- | --- |
| `hello` | Once, on connect | `{version, source}` |
| `telemetry` | 5 times a second | The full status object (below), the same as `GET /api/status` |
| `event` | Each timeline entry | `{id, ts, severity, category, message, data}` |
| `detection` | Each new detection | The saved detection |
| `transfer` | Mission upload/download progress | `{op, state, mission_type, progress, total, message}` |
| `params` | Parameter fetch progress | `{state, received, total, message}` |
| `ping` | After 5 s with nothing else | none |

The fields mission software uses most, inside a `telemetry` message:

| Field | Meaning and unit |
| --- | --- |
| `source` | `LIVE`, `SITL`, `SIMULATED` or `OFFLINE`. Refuse to run competition logic unless it is `LIVE` |
| `session_id`, `link.epoch` | Copy both into every command's guard |
| `link.connected`, `fresh.heartbeat_ok` | MAVLink link up, and a heartbeat within the last 3 s |
| `fresh.position_valid`, `fresh.position_age` | Position is fresh (within 3 s); age in seconds |
| `vehicle.lat`, `vehicle.lon` | Degrees (WGS84) |
| `vehicle.alt_rel`, `vehicle.alt_msl` | Metres above home, metres above sea level |
| `vehicle.heading`, `vehicle.groundspeed`, `vehicle.climb` | Degrees, m/s, m/s |
| `vehicle.roll`, `vehicle.pitch`, `vehicle.yaw` | Degrees |
| `vehicle.armed`, `vehicle.mode` | true or false; mode name such as `GUIDED`, `AUTO`, `RTL` |
| `vehicle.wp_current`, `vehicle.wp_dist`, `vehicle.mission_total` | Current mission item, metres to it, items on the drone |
| `vehicle.battery_v`, `vehicle.battery_pct` | Volts, percent |
| `vehicle.gps_fix`, `vehicle.satellites`, `vehicle.hdop` | 3 or more means a 3D fix |
| `vehicle.rangefinder_m`, `vehicle.obstacle_min_m` | Metres, when those sensors exist |
| `geo.inside_exclusion`, `geo.outside_fence` | The drone is in a red zone or outside the fence |
| `warnings[]` | `{level: critical, warning or info, code, message}`; stop automatic actions while any `critical` is present |
| `clock.remaining_s` | Seconds left in the 15-minute mission slot |
| `transfer.state` | Mission transfer state |

A value can be `null` when the drone has not sent it yet. If the socket closes, reconnect with a backoff of 1 to 10 s; the first message after a reconnect is a full `telemetry` snapshot.

## Mission format and upload flow

A mission is a Plan: JSON that the GCS checks, converts to MAVLink mission items and sends to the X7+. Do not put home in `items`: the GCS sends `home` (or the first waypoint's position) as item 0 for you.

```json
{
  "name": "skyscan",
  "home": [12.9716, 77.5946, 0],
  "cruise_speed": 5.0,
  "items": [
    {"command": 22, "alt": 10},
    {"command": 16, "lat": 12.97180, "lon": 77.59460, "alt": 10, "param1": 0},
    {"command": 183, "param1": 9, "param2": 1900},
    {"command": 20}
  ],
  "fence": {"inclusion": [[lat, lon], ...], "exclusions": [{"name": "Red zone", "points": [[lat, lon], ...]}],
            "circle": null, "return_point": null},
  "rally": [{"lat": 0, "lon": 0, "alt": 10}],
  "pois": [], "notes": ""
}
```

Each item has `command`, `frame` (default 3, altitude relative to home), `param1` to `param4`, `lat`, `lon`, `alt` (metres), `autocontinue` and an optional `label`. A red zone can also be a circle: `{"name", "center": [lat, lon], "radius": m}`.

Supported commands (the list is also in `GET /api/config` under `commands`):

| Group | Commands (id) |
| --- | --- |
| Navigation | WAYPOINT 16, SPLINE\_WAYPOINT 82, TAKEOFF 22, LAND 21, RETURN\_TO\_LAUNCH 20, LOITER\_UNLIM 17, LOITER\_TURNS 18, LOITER\_TIME 19, LOITER\_TO\_ALT 31, NAV\_DELAY 93, PAYLOAD\_PLACE 94 |
| Conditions | CONDITION\_DELAY 112, CONDITION\_CHANGE\_ALT 113, CONDITION\_DISTANCE 114, CONDITION\_YAW 115 |
| Payload and camera | DO\_SET\_SERVO 183, DO\_REPEAT\_SERVO 184, DO\_SET\_RELAY 181, DO\_REPEAT\_RELAY 182, DO\_GRIPPER 211, DO\_WINCH 42600, DO\_DIGICAM\_CONTROL 203, DO\_SET\_CAM\_TRIGG\_DIST 206, DO\_MOUNT\_CONTROL 205, DO\_SET\_ROI 201, DO\_SET\_ROI\_NONE 197, IMAGE\_START\_CAPTURE 2000, IMAGE\_STOP\_CAPTURE 2001, VIDEO\_START\_CAPTURE 2500, VIDEO\_STOP\_CAPTURE 2501 |
| Flow and other | DO\_JUMP 177, DO\_CHANGE\_SPEED 178, DO\_SET\_HOME 179, DO\_LAND\_START 189, DO\_FENCE\_ENABLE 207, DO\_SET\_RESUME\_REPEAT\_DIST 215, DO\_AUX\_FUNCTION 218 |

Upload in this order:

1. `POST /api/mission/validate` with the Plan. Stop if `ok` is false; `errors` names each bad item. Errors block the upload: an altitude above 30 m, more than 200 items, a bad position, a waypoint outside the fence or inside a red zone. `warnings` do not block: a leg over 1000 m or crossing a red zone, no TAKEOFF first, no RTL or LAND at the end, an altitude under 1 m. The limits are changed with `PUT /api/settings/limits`.
2. `POST /api/vehicle/upload` with `{plan, parts: ["mission"], confirm: true, session_id, link_epoch, nonce}`. Add `"fence"` and `"rally"` to `parts` to send those too. A failed check returns 422 with the same `errors`.
3. Watch `GET /api/vehicle/transfer` (or `transfer` messages on the WebSocket). Only a transfer whose `started` is after your request counts. Done when `state` is `success`; `message` reads, for example, "Vehicle accepted 16 items".
4. Optional: `POST /api/vehicle/download` with `{part: "mission"}`, then read `mission` from `GET /api/vehicle/transfer` to confirm what the drone holds.

The upload is refused while the drone is armed unless `armed_ack: true` is sent. Use that only when the team really means to change the mission in flight. A successful upload also becomes the plan shown on the GCS Plan page, so the operator always sees what your software sent.

## Commands, guards and error codes

Every command is one `POST /api/vehicle/command` with an `action`, `confirm: true` and a fresh guard. Read `session_id` and `link.epoch` from the newest status, and make a new random `nonce` each time.

```json
{"action": "goto", "lat": 12.97195, "lon": 77.59471, "alt": 12,
 "confirm": true, "session_id": "c18335b459a1e61a", "link_epoch": 1, "nonce": "9f2c0d1e4b"}
```

| `action` | Extra fields | What the GCS checks first |
| --- | --- | --- |
| `mode` | `mode` (a name from `GET /api/config` `modes`) | Mode exists for this vehicle |
| `guided`, `auto`, `loiter`, `brake`, `rtl`, `land` | none | none |
| `arm`, `disarm` | none | ArduPilot's own pre-arm checks |
| `takeoff` | `alt` (m) | 1 m to the altitude limit (30 m by default) |
| `mission_start` | none | A mission on the drone |
| `set_current` | `seq` | seq ≥ 0 |
| `goto` | `lat`, `lon`, `alt` | Armed, altitude within limits, not in a red zone, not outside the fence |
| `change_alt` | `alt` | Armed, altitude within limits |
| `change_speed` | `speed` (m/s) | 0.5 to 20 |
| `servo` | `servo` (1 to 16), `pwm` (800 to 2200) | Range |
| `relay` | `relay` (0 to 5), `on` | Range |
| `gripper_release`, `gripper_grab` | none | none |
| `set_home` | `lat`, `lon`, `alt`, or none for the current position | Not moved while armed |
| `reboot` | none | Disarmed |

A 200 reply is `{ok, result, attempts}`. `result` is the autopilot's answer, for example `MAV_RESULT_ACCEPTED`, `MAV_RESULT_FAILED`, `NO_ACK` (no answer after 3 tries) or `UNKNOWN_MODE`. The GCS has only sent the command; confirm the effect in telemetry (for example `vehicle.mode` or `alt_rel`).

| HTTP | Meaning | What your software should do |
| --- | --- | --- |
| 400 | Bad or missing field, or `confirm` missing | Fix the request |
| 401 | Missing or wrong token | Check `GCS_TOKEN` |
| 403 | `ALLOW_VEHICLE_COMMANDS` is off | Ask the operator; do not retry |
| 409 | No link or heartbeat; GCS restarted or link reconnected since your guard; nonce already used; armed; target in a red zone or outside the fence; another transfer running | Read fresh status, decide again, then send with a new guard |
| 422 | Mission failed validation | Fix the items listed in `detail.errors` |
| 428 | Guard missing | Add `session_id` and `link_epoch` |

Errors come back as `{"detail": "<reason>"}`; for 422 `detail` is `{message, errors}`. Never retry a 409 with the same body: the guard exists so a decision made on old data is not carried out.

## Camera, detection and payload interfaces

Take camera frames from the GCS, and report what you find back to it. The camera, the gimbal and the payload stay under the GCS so the operator sees everything in one place.

| Need | Use | Notes |
| --- | --- | --- |
| Frames for your own detector | `GET /api/camera/stream` (MJPEG, 960 px wide, 15 fps) or `GET /api/camera/snapshot` (one JPEG) | Same token header. Works while the GCS page also shows video |
| Full-resolution video | `rtsp://192.168.144.25:8554/main.264` from the Pi | Possible, but untested with two readers at once; try it on the bench first |
| Point the gimbal | `POST /api/gimbal/move` `{yaw, pitch}` (speed, clamped), `/api/gimbal/stop`, `/api/gimbal/center`, `/api/gimbal/zoom` `{zoom: 1 to 6}` | SIYI SDK through the GCS; do not open UDP 37260 yourself |
| Gimbal through the autopilot | `POST /api/vehicle/payload` `{action: "mount", pitch: -90 to 30, yaw: -180 to 180, ...guard}` | Needs `ALLOW_VEHICLE_COMMANDS` |
| Take a photo through the autopilot | `POST /api/vehicle/payload` `{action: "camera_trigger", ...guard}` |  |
| Drop the payload now | `POST /api/vehicle/command` `{action: "servo", servo: 9, pwm: 1900, ...guard}` or `gripper_release` | Servo 9 and 1900 are the template defaults; use your wiring |
| Drop at a planned point | A `DO_SET_SERVO` (183) item in the mission | The safest way: it is checked and shown on the map before flight |
| Report a find | `POST /api/detections` `{kind: "person", value: "conf 0.91", note: "", snapshot: true}` | The GCS stamps the drone's position and altitude, saves a camera frame when `snapshot` is true, and puts a marker on the map |
| Log a note | `POST /api/events` `{message, severity}` | Shows in the GCS timeline and flight log |

`kind` is cut at 20 characters, `value` at 500 and `note` at 300. A detection made while the position is stale is saved with `lat` and `lon` as null, so check `fresh.position_valid` first if you need a location. The person detection built into the GCS page runs in the browser and is separate from your software.

## Testing and integration checklist

Build and test the mission software against the simulator first, then ArduPilot SITL, and only then the real drone with the propellers off. The API is the same in all three; only `source` changes.

| Stage | How to run the GCS | Base URL |
| --- | --- | --- |
| Built-in simulator | `scripts\Run-Sim-Laptop.cmd` on the laptop | `http://127.0.0.1:8000`, token in the opened address after `?token=`, also saved in `data-laptop\laptop_token.txt` |
| ArduPilot SITL | `GCS_MODE=sitl`, `MAVLINK_CONNECTION=tcp:127.0.0.1:5760` in `.env` | as above |
| Real drone | The GCS service on the Pi 5 | `http://ignite.local:8000` or `http://<pi-ip>:8000` |

A working example is in the GCS folder: `docs\examples\mission_client.py`. It needs Python 3.10+ and `pip install websockets`.

- `python mission_client.py --url http://127.0.0.1:8000 --token <token> --watch` prints live telemetry for 20 s.
- `--demo` builds the AeroTHON template mission, validates and uploads it, switches to GUIDED, arms, takes off to 10 m, starts the mission, posts a detection and sends RTL. It refuses to run unless `source` is `SIMULATED` or `SITL`. It ran to the end against the built-in simulator on 2026-10-25.

Before the first flight with your software:

- [ ] The software never opens the X7+ serial port or UDP 37260
- [ ] The token comes from an environment variable or file, not the source code
- [ ] Every command uses a fresh guard, and a 409 makes the software re-read status instead of retrying
- [ ] `ok: false` replies are treated as failures
- [ ] Automatic actions stop while `source` is not `LIVE`, `fresh.heartbeat_ok` is false, `fresh.position_valid` is false, or a `critical` warning is present
- [ ] Arming and takeoff need a person to press a button in your software
- [ ] Every mission passes `/api/mission/validate` with no errors before upload
- [ ] Detections are posted to `/api/detections` and appear on the GCS map
- [ ] The software survives a GCS restart and a WebSocket drop, and reconnects on its own
- [ ] The full run works in the simulator, then in SITL, then on the bench with propellers off
