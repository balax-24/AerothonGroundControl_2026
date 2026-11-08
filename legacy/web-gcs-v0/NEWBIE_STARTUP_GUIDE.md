# Newbie Startup Guide

This guide is for someone starting the project for the first time.

It explains:
- what command to run
- what that command does in one line
- the correct order to start backend and frontend

## 1. Open the project folder

```bash
cd your-project-folder
```

What it does: moves your terminal into the project folder.

## 2. Create Python virtual environment

```bash
python3 -m venv .venv
```

What it does: creates an isolated Python environment for this project.

## 3. Activate Python virtual environment

```bash
source .venv/bin/activate
```

What it does: turns on the project Python environment so installed packages stay local to this project.

## 4. Install Python backend requirements

```bash
pip install -r requirements.txt
```

What it does: installs FastAPI, pymavlink, uvicorn, and other Python packages required for the backend.

## 5. Start the Python backend

Option A: simple startup

```bash
python3 -m uvicorn backend.app.main:app
```

What it does: starts the backend server for telemetry, mission APIs, QR handling, and control APIs.

Option B: development startup

```bash
uvicorn backend.app.main:app --reload
```

What it does: starts the backend in development mode with auto-reload when Python files change.

## 6. Open a new terminal for frontend

```bash
cd frontend
```

What it does: moves into the frontend folder where the React app lives.

## 7. Install frontend packages

```bash
npm install
```

What it does: installs React, Vite, TypeScript, and other frontend packages.

## 8. Start the frontend

```bash
npm run dev
```

What it does: starts the React website in development mode.

## 9. Open the website

Usually Vite shows a local address like:

```bash
http://127.0.0.1:5173
```

What it does: opens the website dashboard in your browser.

## 10. Default backend address

The frontend expects the backend at:

```bash
http://127.0.0.1:8000
```

What it does: this is the API address the frontend uses for telemetry, mission, QR, and vehicle control.

## 11. If you want real MAVLink instead of simulation

Run these before starting the backend:

```bash
export MAVLINK_ENABLED=1
export MAVLINK_CONNECTION=udpin:0.0.0.0:14550
export MAVLINK_BAUD=57600
```

What each one does:
- `MAVLINK_ENABLED=1`: turns on real MAVLink bridge mode
- `MAVLINK_CONNECTION=...`: tells backend which MAVLink connection string to use
- `MAVLINK_BAUD=57600`: sets the baud rate for serial-type links

Then start backend:

```bash
python3 -m uvicorn backend.app.main:app --reload
```

What it does: starts backend with real MAVLink bridge enabled.

## 12. Correct startup order

Follow this order:

1. Open project root
2. Create `.venv` if not already created
3. Activate `.venv`
4. Install Python requirements
5. Start backend
6. Open new terminal
7. Go to `frontend/`
8. Install npm packages
9. Start frontend
10. Open website in browser

## 13. Quick full startup summary

Backend terminal:

```bash
cd your-project-folder
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.app.main:app --reload
```

Frontend terminal:

```bash
cd your-project-folder/frontend
npm install
npm run dev
```

## 14. Optional test commands

Run backend tests:

```bash
cd your-project-folder
pytest -q
```

What it does: runs the Python test suite.

Build frontend for production:

```bash
cd your-project-folder/frontend
npm run build
```

What it does: creates a production-ready frontend build.

## 15. If something is already installed

If `.venv` already exists:
- you do not need to create it again

If `node_modules` already exists:
- you usually do not need to run `npm install` again unless packages changed

## 16. Very short version

Backend:

```bash
cd your-project-folder
source .venv/bin/activate
uvicorn backend.app.main:app --reload
```

Frontend:

```bash
cd your-project-folder/frontend
npm run dev
```

## 17. Recently completed mission upgrades

These are already implemented in the current project:

- mission sync and download from the connected vehicle
- waypoint editing directly from the web map section
- real fetch of core parameter values from the vehicle when MAVLink is connected

End of guide.
