#!/bin/bash
# Raspberry Pi 5 (8 GB) setup - Raspberry Pi OS Bookworm 64-bit, Lite OR Desktop (Lite recommended:
# more CPU/RAM for the detector, no desktop stealing cycles). Run once:  bash pi_setup.sh
set -e
sudo apt update
sudo apt install -y python3-venv python3-dev libzbar0 libgl1 ffmpeg git

# 1) UART to X7+ TELEM2 on GPIO14/15 (pins 8 TX, 10 RX, 6 GND) -> /dev/ttyAMA0
sudo raspi-config nonint do_serial_cons 1      # no login shell on serial
sudo raspi-config nonint do_serial_hw 0        # enable UART hardware
grep -q "^dtparam=uart0=on" /boot/firmware/config.txt || echo "dtparam=uart0=on" | sudo tee -a /boot/firmware/config.txt
# TFmini-S on UART2 (GPIO4 TX pin 7, GPIO5 RX pin 29) -> /dev/ttyAMA2
grep -q "^dtoverlay=uart2-pi5" /boot/firmware/config.txt || echo "dtoverlay=uart2-pi5" | sudo tee -a /boot/firmware/config.txt

# 2) Network: NOT touched. The Ignite Knights GCS already configures eth0 (192.168.144.10)
#    for the SIYI camera. Mission 2 gets camera frames from the GCS, never directly.

# 3) Python environment
cd "$(dirname "$0")"
python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install ultralytics ncnn pymavlink opencv-python-headless pyzbar pyyaml numpy gpiozero lgpio pyserial
sudo usermod -aG dialout,gpio "$USER"
mkdir -p models logs data/raw

# 4) Keep the Pi 5 fast: active cooler + performance governor (thermal throttle = slow detector)
echo 'GOVERNOR="performance"' | sudo tee /etc/default/cpufrequtils >/dev/null || true
echo
echo "Done. REBOOT now (sudo reboot), then test:"
echo "  curl http://127.0.0.1:8000/api/health     (GCS must be running)"
echo "  ./venv/bin/python tests/test_offline.py"
echo "  ./venv/bin/python src/scanner_check.py      (props OFF: servo sweeps, prints distances)"
echo "  ./venv/bin/python src/winch.py --test        (props OFF: lowers 1 m, reels in)"
echo "  ./venv/bin/python src/mission.py --check"
