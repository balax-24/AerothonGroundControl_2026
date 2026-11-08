# Aerothon Drone Web GCS

Website made by **Balaharrish**.

This project is a browser-based drone ground control system for Aerothon-style missions. It is designed to reduce the need for using a separate desktop Mission Planner window by moving mission handling, telemetry, QR-guided targeting, direct vehicle control, and monitoring into a single website.

## What this project does

The website acts as a lightweight web-based GCS and supports:

- live telemetry display
- arm, disarm, mode change, takeoff, hold, land, and RTL from the website
- guided goto from the website
- mission draft creation from QR coordinates or manual input
- mission upload, mission start, and mission pause
- mission sync/download from the connected vehicle
- waypoint editing from the web map section
- parameter editing from the website
- live fetch of core parameter values from the vehicle when MAVLink is connected
- onboard and offboard processing mode awareness
- Raspberry Pi + Wi-Fi dongle onboard-primary architecture
- offboard fallback path when onboard services fail
- YOLO / CV event visualization
- analytics, logs, and system health monitoring

## Project structure

- `frontend/`
  React + TypeScript operator dashboard

- `backend/`
  FastAPI backend for mission APIs, telemetry, direct control, QR handling, MAVLink bridge, and system health

- `tests/`
  Python tests for QR parsing, route planning, mission flow, control services, and parameter behavior

The repository does not bundle Mission Planner source code. The web platform is designed to operate independently, while still mirroring Mission Planner style mission and telemetry workflows through the backend bridge.

## Main features

### 1. Single website operator workflow

This project is intended to let the operator use one website instead of constantly switching between:

- Mission Planner
- a separate telemetry page
- a separate AI page
- a separate mission page

The goal is a unified control surface in the browser.

### 2. Telemetry and mission visibility

The dashboard can show:

- latitude and longitude
- altitude
- ground speed
- heading
- roll and pitch
- battery and voltage
- GPS fix and satellite count
- armed state
- flight mode
- mission status
- active waypoint
- route preview
- system warnings

### 3. Web-native vehicle control

The website can issue:

- `Arm`
- `Disarm`
- `Mode change`
- `Takeoff`
- `Guided goto`
- `Hold`
- `Land`
- `RTL`

These actions go through the backend bridge layer.

### 4. Mission workflow

The mission flow supports:

- QR import
- manual target creation
- draft-first mission creation
- route planning
- waypoint editing
- mission upload
- mission start
- mission pause
- mission sync from vehicle

### 5. MAVLink bridge

The backend can operate in two styles:

- simulation fallback mode
- real MAVLink bridge mode

When real MAVLink mode is enabled and a vehicle is connected, the website can use the bridge for:

- real telemetry updates
- command dispatch
- mission upload
- mission download
- parameter updates
- parameter fetch for the core parameter set

### 6. Onboard / offboard architecture

The project models:

- `onboard-primary`
  Raspberry Pi + Wi-Fi dongle path is the preferred mission-processing path

- `offboard-primary`
  laptop/server performs the main work directly

- `offboard-fallback`
  offboard path takes over if onboard path fails and failover is enabled

## Tech stack

### Frontend

- React
- TypeScript
- Vite

### Backend

- FastAPI
- Uvicorn
- pymavlink

### Mission / control concepts

- MAVLink
- mission item upload/download
- QR-guided target drafting
- A* route planning

## Getting started

### 1. Clone the project

```bash
git clone <your-repo-url>
cd <your-project-folder>
```

### 2. Set up Python backend

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Start backend

Simple startup:

```bash
python3 -m uvicorn backend.app.main:app
```

Development startup:

```bash
python3 -m uvicorn backend.app.main:app --reload
```

### 4. Set up frontend

Open another terminal:

```bash
cd frontend
npm install
npm run dev
```

### 5. Open the website

Vite usually serves the app at a local address like:

```bash
http://127.0.0.1:5173
```

The backend usually runs at:

```bash
http://127.0.0.1:8000
```

## Real MAVLink mode

By default, the backend can fall back to simulation.

To use the real vehicle bridge:

```bash
export MAVLINK_ENABLED=1
export MAVLINK_CONNECTION=udpin:0.0.0.0:14550
export MAVLINK_BAUD=57600
uvicorn backend.app.main:app --reload
```

What these do:

- `MAVLINK_ENABLED=1`
  enables real MAVLink bridge mode

- `MAVLINK_CONNECTION=...`
  defines the MAVLink connection string

- `MAVLINK_BAUD=57600`
  sets baud for serial-style links when relevant

## Typical usage flow

1. Start backend
2. Start frontend
3. Open website
4. Connect flight controller if using real MAVLink
5. Check system health and telemetry
6. Import QR or create manual target
7. Review and edit waypoints on the web map
8. Confirm and upload mission
9. Start mission
10. Monitor telemetry, detections, and logs
11. Use hold, land, or RTL if needed

## Important current limitations

This project is strong as a web GCS workflow, but it is still not a complete one-to-one replacement for every Mission Planner desktop feature.

Still limited or incomplete areas include:

- full desktop Mission Planner parity
- full live camera rendering pipeline from SIYI feed in the browser
- full live QR extraction from real video frames
- full YOLO live model integration using the provided weights in one end-to-end path
- deeper parameter tree coverage beyond the core parameter set
- calibration and firmware-management style workflows

## Testing

Run backend tests:

```bash
pytest -q
```

Build frontend:

```bash
cd frontend
npm run build
```

## Terminal startup message

When the backend starts, it prints a project banner in the terminal so the user sees:

- project name
- website author
- backend URL
- frontend reminder
- MAVLink mode reminder

## 👤 Author
<div align="center">

Made with ❤️ by [Balaharish](https://balaharish.netlify.app)  
🔗 GitHub: [Balax-24](https://github.com/balax-24)  

</div>
