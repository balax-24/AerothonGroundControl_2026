# Aerothon Drone Web Platform Redesign

## Summary
Replace the current static medical-delivery demo with a React-based single-operator ground control website for Aerothon.

The system will be split into:
1. A `React` frontend for the operator dashboard.
2. A local integration backend on the laptop/server for browser-safe control, mission sync, telemetry fanout, logs, and Mission Planner interoperability.
3. Onboard Raspberry Pi services for SIYI A8 Mini video, YOLO/CV inference, QR decoding, GPS capture, and outbound telemetry/video streams.

The website will behave like a browser-based GCS, but all flight-critical writes will go through the backend bridge, not directly from the browser into Mission Planner. QR-detected coordinates will populate a mission draft automatically, then require operator confirmation before mission upload.

## Implementation Changes
### Product and UX
- Remove the storefront, cart, medicine, Firebase-auth, and customer-order flows entirely.
- Redesign the site as a bold operations dashboard with these main views:
  1. `Mission Control`: arm state, mode, GPS, battery, EKF/fix health, vehicle state, warnings, command actions.
  2. `Map and Waypoints`: live vehicle position, home, target, route, waypoint editor, mission status, geofence overlays.
  3. `Video and AI`: live SIYI feed, YOLO detections, detection history, CV snapshots, target lock cards.
  4. `Telemetry and Mission Planner Mirror`: full telemetry table, params/state from backend, mission events, messages, failsafe indicators.
  5. `Logs and Analytics`: mission timeline, detections, waypoint changes, QR scans, exportable evidence for judges.
- Keep the UX optimized for one operator on a laptop during demo day, with a secondary “presentation mode” as a later enhancement only if time remains.

### Technical Architecture
- Convert the frontend to a proper `React` app, preferably `Vite + React + TypeScript`.
- Use a Python backend, preferably `FastAPI`, because the repo already has Python and the drone/ML stack will integrate more naturally there.
- Replace the current single WebSocket with a structured backend API:
  - `WebSocket /ws/telemetry` for live vehicle state, mission progress, alerts.
  - `WebSocket /ws/video-events` for detections, QR events, CV outputs, stream metadata.
  - `REST /api/mission/*` for draft mission creation, waypoint confirmation, upload, start, pause, RTL, and logs.
  - `REST /api/system/*` for onboard service health, model status, camera link, and network status.
- Introduce a backend “mission bridge” service that:
  - Reads MAVLink telemetry from the autopilot or Mission Planner mirror stream.
  - Uploads confirmed waypoint missions using MAVLink mission protocol.
  - Mirrors Mission Planner-visible data into a normalized web schema.
  - Stores mission events and telemetry snapshots for the analytics view.
- Introduce an onboard Pi service layer that:
  - Captures SIYI A8 Mini stream.
  - Runs YOLO and other CV tasks onboard when enabled.
  - Runs A* path planning onboard or offboard depending on mode.
  - Decodes QR codes from the video stream or attached scan workflow.
  - Emits target coordinates and mission suggestions to the backend.
- Support onboard and offboard execution modes as explicit toggles:
  - `Onboard`: Pi runs YOLO + A* locally and sends results upstream.
  - `Offboard`: Pi streams frames/telemetry to laptop backend for inference/planning there.
  - Website clearly shows which mode is active and service latency.

### Core Behaviors
- Mission Planner detail mirroring:
  - Show live mode, arm status, battery, GPS, altitude, speed, heading, roll, pitch, messages, waypoint progress, home, target, and mission item list.
  - Show link health, last heartbeat, packet age, and backend connection state.
- Smart latitude/longitude capture:
  - QR payload parser extracts coordinates or target metadata.
  - If QR contains valid coordinates, backend creates a mission draft automatically.
  - Website highlights the draft on the map and mission list.
  - Operator confirms before upload; confirmed upload pushes waypoints through the backend bridge.
- Video and AI:
  - Live stream panel supports raw feed plus annotated detections.
  - Detection events include class, confidence, bounding box, timestamp, and optional geo-tag.
  - Analytics view stores detection history and mission evidence cards.
- A* planning:
  - Planner takes home, target, no-fly/blocked zones, and mission constraints.
  - Planned route is shown as a preview overlay before upload.
  - If planner cannot produce a route, the UI shows the failure reason and prevents upload.
- Full mission visibility:
  - Website keeps a mission timeline with states like draft, uploaded, active, paused, reached target, return, completed, aborted, failsafe.
  - Every operator action is logged with timestamp for demo traceability.

## Public Interfaces and Data Contracts
- Frontend state model should standardize around these entities:
  - `VehicleTelemetry`
  - `MissionDraft`
  - `MissionWaypoint`
  - `MissionExecutionState`
  - `DetectionEvent`
  - `QrScanEvent`
  - `SystemHealth`
  - `MissionLogEntry`
- `MissionWaypoint` should support at minimum:
  - id, lat, lon, alt, source (`manual|qr|planner|mp`), status, sequence
- `QrScanEvent` should support at minimum:
  - rawValue, parsedLat, parsedLon, timestamp, confidence, sourceFrameId
- `DetectionEvent` should support at minimum:
  - className, confidence, bbox, frameTime, optional lat/lon, streamSource
- Backend mission endpoints should treat QR import as “draft first, confirm second”; no direct upload on scan.

## Test Plan
- Frontend
  - Dashboard renders disconnected, connecting, live, degraded, and failsafe states correctly.
  - Map updates vehicle position and mission route without freezing.
  - QR-generated mission draft appears automatically and requires confirmation before upload.
  - Analytics screens handle empty, loading, and high-volume event states.
- Backend
  - MAVLink bridge parses live telemetry and mission progress correctly.
  - Mission upload endpoint converts confirmed draft waypoints into valid mission items.
  - QR parser rejects malformed payloads and accepts valid coordinate payloads.
  - WebSocket broadcasting remains stable when multiple frontend panels subscribe.
- Onboard integration
  - SIYI video ingestion works with stream disconnect/reconnect handling.
  - YOLO events continue in onboard and offboard modes.
  - A* planner returns route preview for valid inputs and clear errors for blocked inputs.
- End-to-end demo scenarios
  - Connect Pi + autopilot, receive telemetry, show website status.
  - Scan QR, auto-create mission draft, confirm, upload, and show waypoint list.
  - Start mission and verify mirrored progress on website.
  - Show live detections and post-mission analytics history.

## Assumptions and Defaults
- React conversion is full, not incremental; the existing `index.html` is treated as disposable prototype code.
- Python remains the integration/backend language because it fits MAVLink, CV, YOLO, and Pi workflows better than adding Node for backend control.
- “Automatically enter lat/long into Mission Planner” will be implemented as backend-mediated mission draft upload over MAVLink-compatible bridge behavior, not DOM-level automation of Mission Planner UI fields.
- Single-operator laptop workflow is the default demo target.
- Analytics-heavy presentation is prioritized after mission control and telemetry become reliable.
- Authentication is not a phase-1 priority unless Aerothon rules require multi-user access.

