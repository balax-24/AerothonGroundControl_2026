#!/usr/bin/env bash
# Practice on any Linux/macOS machine with the built-in SIMULATED vehicle (no hardware needed).
set -euo pipefail
GCS_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$GCS_DIR"
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q -r backend/requirements.txt
export GCS_MODE=sim GCS_PORT="${GCS_PORT:-8000}" GCS_TOKEN="${GCS_TOKEN:-$(python3 -c 'import secrets;print(secrets.token_urlsafe(12))')}"
export CAMERA_MODE="${CAMERA_MODE:-builtin}" SIM_VIDEO_SOURCE="${SIM_VIDEO_SOURCE:-testsrc=size=1280x720:rate=15}"
export ALLOW_VEHICLE_COMMANDS="${ALLOW_VEHICLE_COMMANDS:-true}" GCS_DATA_DIR="${GCS_DATA_DIR:-$GCS_DIR/data-sim}"
echo "Open: http://localhost:${GCS_PORT}/?token=${GCS_TOKEN}   (SIMULATED data)"
cd backend && exec ../.venv/bin/python -m gcs.main
