#!/usr/bin/env bash
# Install / update the AeroTHON GCS on the Raspberry Pi. Safe to re-run.
# Usage (on the Pi):  bash ~/aerothon_gcs/scripts/install_pi.sh
set -euo pipefail
GCS_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$GCS_DIR"
echo "== AeroTHON GCS install in $GCS_DIR"

need_apt=()
python3 -c "import venv" 2>/dev/null || need_apt+=(python3-venv)
command -v ffmpeg >/dev/null || need_apt+=(ffmpeg)
if [ ${#need_apt[@]} -gt 0 ]; then
  echo "== Installing system packages: ${need_apt[*]}"
  sudo apt-get update && sudo apt-get install -y "${need_apt[@]}"
fi

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install --upgrade pip >/dev/null
.venv/bin/pip install -r backend/requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  token="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
  sed -i "s/^GCS_TOKEN=.*/GCS_TOKEN=${token}/" .env
  sed -i "s|^# GCS_DATA_DIR=.*|GCS_DATA_DIR=${GCS_DIR}/data|" .env
  chmod 600 .env
  echo "== Created .env with a new random GCS_TOKEN (GCS_MODE=live, vehicle commands disabled)"
fi

if ! id -nG "$USER" | grep -qw dialout; then
  echo "== Adding $USER to the dialout group for serial access (takes effect after reboot/re-login)"
  sudo usermod -aG dialout "$USER"
fi

unit=/etc/systemd/system/aerothon-gcs.service
tmp="$(mktemp)"
sed -e "s|__USER__|$USER|g" -e "s|__DIR__|$GCS_DIR|g" scripts/aerothon-gcs.service > "$tmp"
if ! sudo cmp -s "$tmp" "$unit" 2>/dev/null; then
  sudo install -m 644 "$tmp" "$unit"
  sudo systemctl daemon-reload
  echo "== Installed $unit"
fi
rm -f "$tmp"
sudo systemctl enable aerothon-gcs >/dev/null 2>&1 || true
echo "== Done. Start with: sudo systemctl restart aerothon-gcs ; logs: journalctl -u aerothon-gcs -f"
