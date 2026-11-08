# Mission Planner features vs this GCS

Source compared: `MissionPlanner-master.zip` (uploaded 2026-10-18), views `FlightData`, `FlightPlanner`,
`InitialSetup`, `ConfigurationView/*`, `Controls`, `Log`, `Grid`, `Joystick`, `Swarm`, `Antenna`, `Radio`, `GeoRef`, `NoFly`, `Warnings`.

Mission Planner is GPL-3.0. Nothing is copied from it: features are rebuilt from the MAVLink and ArduPilot
documentation, the same way the rest of this GCS was written.

**Status 2026-10-18: Tier 1 and Tier 2 are done** (Tier 1: survey grid and circle, planning tools, offline maps, fly-here and flight actions, Status page, parameter editor. Tier 2: spoken alerts, flight modes, calibrations, motor test, KML/KMZ import, DataFlash download/review/graphs, flight replay). **v1.5.0 completes the remaining items** (see the end). **v1.4.0 added** gauges, servo/relay tab, exclusion circles, UTM entry, POIs, PID tuning, MAVFTP browser (read-only), joystick, ESC calibration and firmware upload. 

Legend: **Have** = already in the GCS. **Tier 1-3** = to build, in this order. **Not planned** = see the end.

## Flight Data screen
| Mission Planner | GCS | Plan |
|---|---|---|
| HUD, map, track, quick values | Have | |
| Arm/Disarm, Takeoff, Land, RTL, Start mission, Set mode, Brake, Servo, Gripper | Have (guarded) | |
| Loiter, Auto, Set WP / Resume mission, Change speed, Change altitude, Abort landing, Set home, Set mount | Have (v1.2) | |
| Fly to here (Guided click on map) | Have (v1.2) | |
| Messages tab (all STATUSTEXT) | Have (v1.2) | |
| Pre-arm checks, sensor health, EKF status, vibration | Have (v1.2) | |
| Status tab (every value), MAVLink inspector | Have (v1.2) | |
| Gauges (speed, alt, climb, battery) | Have (v1.4) | |
| Servo/Relay tab (toggle, low/high/trim) | Have (v1.4) | |
| Telemetry log playback (play/pause, 0.1x-10x) | Have (v1.3) | |
| DataFlash logs: download via MAVLink, review/graph, auto analysis | Have (v1.3) | |
| Tlog to KML / graph | KML/CSV/GeoJSON export of recorded flights | Have |
| Spoken alerts | Have (v1.3) | |
| Joystick / gamepad | Have (v1.4, `ALLOW_JOYSTICK`) | |
| Video, gimbal control | Have (SIYI) | |
| Scripts (Python in MP) | Lua scripts on the flight controller instead (v1.5) | Python runner not built (see end) |
| Transponder, Aux function, Payload tabs | Have (v1.5) | |

## Flight Plan screen
| Mission Planner | GCS | Plan |
|---|---|---|
| Waypoints add/insert/delete/drag, Takeoff/Land/RTL/Loiter/Jump/ROI/Delay, servo/gripper/winch | Have | |
| Spline waypoints, Loiter turns/time/unlimited | Have (v1.2) | |
| Draw polygon, Survey (Grid) with camera footprint, overlap, angle | Have (v1.2) | |
| Circle survey, WP circle, spline circle | Have (v1.2) | |
| Reverse WPs, modify all altitudes, measure distance, zoom to vehicle/mission/home | Have (v1.2) | |
| Prefetch map tiles for an area (offline field use) | Have (v1.2) | |
| Geofence inclusion/exclusion polygons and circles, upload/download | Have (exclusion circles v1.4) | |
| Rally points | Have | |
| Load/save .waypoints, JSON | Have | |
| KML/KMZ/SHP import (overlay, polygon) | Have (v1.3, KML/KMZ) | |
| Elevation graph, terrain altitude frame | Have (v1.5; elevation tiles need internet once) | |
| UTM coordinate entry | Have (v1.4) | |
| POI markers | Have (v1.4) | |

## Setup and configuration
| Mission Planner | GCS | Plan |
|---|---|---|
| Full parameter list: search, edit, descriptions, compare, load/save .param | Have (v1.2) | |
| Failsafe checklist | Have (read-only) | |
| Accelerometer calibration, level | Have (v1.3) | |
| Compass calibration (onboard), compass/motor | Have (v1.3) | |
| Radio calibration (RC input bars) | Have (v1.5) | |
| Servo output display | Have (v1.4, Status page) | |
| Flight modes (FLTMODE1-6) | Have (v1.3) | |
| Failsafe, battery monitor, frame type pages | Have (v1.5) | |
| Motor test | Have (v1.3, props off) | |
| ESC calibration | Have (v1.4) | |
| Firmware upload | Have (v1.4, `ALLOW_FIRMWARE_UPLOAD`) | |
| MAVFTP file browser, Lua scripts | Have (browser v1.4, Lua upload/remove v1.5) | |
| Simple/extended PID tuning | Have (v1.4) | |
| Mount, rangefinder, optical flow, airspeed, OSD, CAN pages | OSD editor, CAN node list, mount and terrain pages (v1.5); others via Params | |

## Former "not planned" list (v1.5, user asked for all of it)
- Built: SiK radio config, DroneCAN node list, OSD editor, ESP8266 / Bluetooth connections (connection strings, see README), formation flying (guarded, `ALLOW_SWARM`) and a multi-vehicle view, antenna tracker, FlightGear / X-Plane view, vehicle-type-aware frame pages (Copter, Heli, Plane, Rover settings shown when present), photo geotagging, ADS-B, Follow Me (guarded, `ALLOW_FOLLOW_ME`).
- Still not built: Mission Planner plugins and its Python scripting (tied to its .NET runtime; a Python runner here would be an unrestricted shell, so ArduPilot Lua scripts are supported instead), and its bundled no-fly-zone datasets (Mission Planner's own data, not for India; import your own KML/KMZ).
