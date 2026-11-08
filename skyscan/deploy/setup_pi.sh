#!/bin/bash
# One-time Raspberry Pi 5 setup for SkyScan. Run on the Pi:  bash ~/skyscan/deploy/setup_pi.sh
set -e
echo "== packages"
sudo apt-get update
sudo apt-get install -y python3-opencv python3-yaml python3-serial python3-lgpio python3-numpy python3-pip libzbar0t64 || sudo apt-get install -y libzbar0
pip3 install --user --break-system-packages pymavlink pyzbar opencv-python-headless   # OpenCV 5 from pip: needed for the newer QR detector

echo "== permissions (serial + GPIO)"
sudo usermod -aG dialout,gpio "$USER"

echo "== camera network: eth0 = 192.168.144.12/24 for the SIYI A8 Mini (never the default route)"
if ! nmcli -t -f NAME con show | grep -qx siyi; then
  sudo nmcli con add type ethernet ifname eth0 con-name siyi ipv4.method manual \
       ipv4.addresses 192.168.144.12/24 ipv4.never-default yes ipv6.method disabled
fi
sudo nmcli con up siyi || echo "   (camera not plugged in yet - fine)"

echo "== UARTs for later (TELEM2 on GPIO14/15, TFmini on UART2 GPIO4/5)"
CFG=/boot/firmware/config.txt
grep -q "^dtparam=uart0=on" $CFG || echo "dtparam=uart0=on" | sudo tee -a $CFG
grep -q "^dtoverlay=uart2-pi5" $CFG || echo "dtoverlay=uart2-pi5" | sudo tee -a $CFG
echo "   also run: sudo raspi-config -> Interface -> Serial: login shell NO, hardware YES"

echo "== checks"
python3 -c "import cv2, yaml, serial, numpy, pymavlink, pyzbar.pyzbar; print('python modules OK, OpenCV', cv2.__version__)"
ls /dev/ttyACM* 2>/dev/null && echo "   FC visible on USB" || echo "   FC not on USB right now"
echo "done - log out and back in (or reboot) so the new groups apply"
