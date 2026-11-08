<p align="center">
  <img src="docs/images/ignite-logo.png" alt="Team Ignite Knights 4.0" width="160">
</p>

<h1 align="center">AeroTHON 2026 Ground Control and Mission Software</h1>

<p align="center">
  Team <b>Ignite Knights 4.0</b> · SAE AeroTHON 2026, Track 1: Rotorcraft Systems Challenge (UAS)<br>
  Theme: <i>Aerial Surveillance and Rapid Delivery</i>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-blue.svg" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/autopilot-ArduCopter-orange.svg" alt="ArduCopter">
  <img src="https://img.shields.io/badge/companion-Raspberry%20Pi%205-c51a4a.svg" alt="Raspberry Pi 5">
</p>

All the software for the team's quadcopter: a browser-based **ground control station** that runs on
the Raspberry Pi 5, the **Mission 2 autonomy** that flies the SkyScan course (QR search, green corridor,
payload delivery, obstacle corridor), the **YOLOv8n detector** it uses, and a **MATLAB Simscape** model
of the mission.

<p align="center">
  <img src="docs/images/gcs-fly-page.png" alt="GCS Fly page" width="49%">
  <img src="docs/images/gcs-setup-page.png" alt="GCS Setup page" width="49%">
</p>

## Hardware

| Part | Role |
| --- | --- |
| CUAV X7+ running ArduCopter | Flight controller |
| Raspberry Pi 5 (8 GB) | Companion computer: runs the GCS backend and the Mission 2 script |
| SIYI A8 mini | Gimbal camera (RTSP video over Ethernet, gimbal over the SIYI SDK) |
| Benewake TFmini-S on a 180° sweep servo | Corridor wall and obstacle ranging |
| N20 motor + TB6612 driver | Payload winch |
| Skydroid T12 | RC and long-range telemetry (Mission Planner link) |

```
SIYI A8 mini --RTSP / SIYI SDK (Ethernet)--+
                                           |   Raspberry Pi 5
CUAV X7+ --USB (GCS) / TELEM2 (Mission 2)--+-->  gcs/      browser GCS on :8000 (single MAVLink owner on USB)
TFmini-S + sweep servo, winch --GPIO/UART--+     mission2/ Mission 2 autonomy on TELEM2, talks to the GCS over HTTP
                                           v
                    Laptop browser on the same Wi-Fi: http://ignite.local:8000/?token=...
```

## Repository layout

| Folder | What it is |
| --- | --- |
| [`gcs/`](gcs/) | **Ignite Knights 4.0 GCS v1.1.** FastAPI + pymavlink backend, React + TypeScript + Leaflet frontend (built `dist/` committed so the Pi needs no Node), simulator, laptop launchers and Pi deploy scripts. See [`gcs/README.md`](gcs/README.md). |
| [`gcs/docs/v1.5/`](gcs/docs/v1.5/) | Documents for GCS v1.5 (Mission Planner feature set, bench test, mission-software API spec). The v1.5 source is not in this repository yet. |
| [`gcs/examples/`](gcs/examples/) | `mission_client.py`: minimal HTTP + WebSocket client for mission software. |
| [`mission2/`](mission2/) | **Mission 2 (SkyScan) autonomy, latest version.** State machine with safety guard, QR capture and pattern matching, corridor planner (camera + TFmini-S fusion), winch, YOLO detector, offline / Monte-Carlo / SITL tests. See [`mission2/README.md`](mission2/README.md). |
| [`mission2/models/`](mission2/models/) | Trained YOLOv8n detector (NCNN for the Pi, `.pt`) with its training report. |
| [`mission2/training/`](mission2/training/) | Synthetic data generator, Colab and laptop (RTX 4050) training, live screen / camera detector. |
| [`skyscan/`](skyscan/) | **SkyScan v1**: the first Mission 2 implementation (TELEM2 UART link, mavlink-router, systemd service) and the **Field Setup** app that writes the geofence, corridor waypoints and failsafes through Mission Planner. Tools for FC checks, parameter sets and print files. |
| [`simulation/`](simulation/) | MATLAB Simscape model of Mission 2 (`simscape/`) and its results (`results/`). |
| [`docs/`](docs/) | Mission walkthrough and Mission 2 visualisation pages, Pi 5 wiring diagram, screenshots. |
| [`legacy/web-gcs-v0/`](legacy/web-gcs-v0/) | The first web GCS prototype (May 2026), kept for reference. Superseded by `gcs/`. |

## Quick start

### Ground control station on a laptop (no drone needed)

Needs Python 3.11+ on Windows.

```bat
gcs\scripts\Run-GCS-Laptop.cmd     :: OFFLINE mode: mission editor, map, logs; nothing is sent to a vehicle
gcs\scripts\Run-Sim-Laptop.cmd     :: built-in MAVLink simulator, labelled SIMULATED everywhere
```

Deploying to the Pi, configuration (`.env`) and every page of the UI are described in
[`gcs/README.md`](gcs/README.md). Vehicle commands and parameter writes are **off by default**.

Development setup:

```bash
cd gcs/backend && python3 -m venv ../.venv && ../.venv/bin/pip install -r requirements-dev.txt
GCS_MODE=sim GCS_TOKEN=dev ../.venv/bin/python -m gcs.main     # http://localhost:8000/?token=dev
../.venv/bin/python -m pytest -q

cd ../frontend && npm install && npm run dev                    # http://localhost:5173/?token=dev
```

### Mission 2 autonomy on the Pi

```bash
cd ~/aerothon_m2 && bash pi_setup.sh && sudo reboot   # copy mission2/ to ~/aerothon_m2 first
./venv/bin/python tests/test_offline.py               # offline unit and mission-flow tests
./venv/bin/python src/mission.py --check              # preflight: GPS, EKF, sweep, camera, model, winch, battery
```

Follow the test ladder in [`mission2/README.md`](mission2/README.md) (SITL, then props off, then
open field) before any autonomous flight. Flipping the T12 to LOITER hands control back to the pilot
at any moment.

### Retrain the detector

Double-click `mission2/training/laptop/run_training.bat` on a laptop with an NVIDIA GPU. It downloads
the Roboflow datasets (asks for your Roboflow API key), generates synthetic AeroTHON images and trains
YOLOv8n. See [`mission2/models/README.md`](mission2/models/README.md) for the current model.

### Simulation

Open MATLAB with Simulink and Simscape Multibody in `simulation/simscape/` and run `skyscan_run`. It
builds `SkyScanMission.slx` on the first run, shows the flight in Mechanics Explorer and writes the
report figures to `simulation/simscape/results/`. The figures and PDF report from the last run are in
[`simulation/results/`](simulation/results/).

<p align="center">
  <img src="simulation/results/01_SkyScan_Mission2_3D_trajectory.png" alt="Simscape Mission 2 trajectory" width="70%">
</p>

## Test status

As recorded in each component's own documentation:

| Component | Tested with | Result |
| --- | --- | --- |
| GCS v1.1 backend | `pytest` (simulator, reliability, deploy scripts), 18 Oct 2026 | 65 passed |
| GCS v1.1 browser UI | `frontend/e2e/reliability.e2e.mjs` (Chromium, OFFLINE mode against a fake Pi) | 23/23 checks |
| Mission 2 | `tests/test_offline.py`, 25 Oct 2026 | 16/16 |
| Mission 2 corridor | `tests/sim_corridor.py`, 200 Monte-Carlo runs per case | 0 collisions |
| Mission 2 full mission | ArduCopter 4.5 SITL, 6 layouts (`tests/sitl_mission.py`) | 6/6 payloads on the correct QR, 5/6 complete, 1 safe stop |
| Detector | Dataset test split | mAP50 0.970 |
| **Real hardware** | CUAV X7+, Pi 5, SIYI A8 mini, TFmini-S, winch | **Not tested yet** |

## Safety

- Nothing is armed, launched or started automatically. Vehicle commands need confirmation and report
  the autopilot's real `COMMAND_ACK`.
- The GCS and Mission 2 use **separate flight-controller ports** (USB and TELEM2) and never fight over
  the vehicle. A mode change from the GCS or the T12 stops Mission 2 immediately.
- Any Mission 2 fault (lost link, stale camera or scan, geofence, battery, timeout) triggers BRAKE,
  then LOITER, and the pilot takes over.
- Keep the GCS on the trusted LAN. Never commit `.env`, `gcs_url.txt` or token files (they are in
  `.gitignore`).

## Not in this repository

Kept out on purpose (size, privacy or someone else's copyright):

- Datasets and training runs (about 2.5 GB; `run_training.bat` downloads and rebuilds them) and the
  Ultralytics base weights (downloaded automatically).
- Organiser documents (rulebook, field dimensions) and the touchpoint meeting recording.
- The technical design report, because it contains team members' personal contact details.
- Printable banner and QR PDFs (regenerate with `skyscan/tools/make_print_files.py`), camera test
  photos and the MathWorks service-host installer.
- The Mission Planner source (GPL-3.0). It was never used as a base. The GCS is a separate MAVLink client.

## License

Code and documentation in this repository are released under the [MIT License](LICENSE).

Third-party components keep their own licences:
- **Ultralytics YOLO** (training scripts and the trained weights in `mission2/models/`) is AGPL-3.0.
- **Roboflow Universe** datasets used for training each have their own licence (listed in
  `mission2/models/training_report/report.json`).
- The GCS loads **TensorFlow.js** and **COCO-SSD** (Apache-2.0) from a CDN at runtime.
- Python and npm dependencies are listed in `gcs/backend/requirements.txt`, `gcs/frontend/package.json`,
  `skyscan/requirements.txt` and `mission2/pi_setup.sh`.
