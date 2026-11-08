# Bench test: Pi 5 + CUAV X7+ + SIYI A8 Mini

**Propellers OFF for every step.** The drone stays on the bench, disarmed unless a step says otherwise.
Do the steps in order. Tick each one. If a step fails, stop there, and send Claude the step number, what you saw, and the file or screenshot named in that step.

What you need: the laptop, the Pi 5 with its power supply, the drone with the X7+ connected to the Pi by USB, the SIYI camera on the Pi's Ethernet port, the RC transmitter, a charged flight battery, and the Wi-Fi network `TP-Link_4530`.

## A. Pi 5 setup (only if the Pi 5 has a fresh SD card)

- [ ] A1. In Raspberry Pi Imager choose **Raspberry Pi OS (64-bit)** (Lite is fine). In its settings set hostname `ignite`, username `ignite` with your password, Wi-Fi `TP-Link_4530`, and **enable SSH** (password authentication). Write the card and boot the Pi.
- [ ] A2. Wait two minutes, then double-click `scripts\Test-Pi.cmd` on the laptop. Every line up to "SSH login" should say OK. The GCS health line will fail; that is expected before the first deploy.
  - If it fails: send the whole window text (or the newest file in `deploy_logs\`).

## B. Deploy

- [ ] B1. Double-click `scripts\Deploy-GCS.cmd`. All 8 steps should say OK and the browser opens the GCS.
  - The first time, SSH shows the Pi's fingerprint and asks to accept it. Type `yes`. That is normal for a new Pi.
  - If it fails: send the step number and the newest file in `deploy_logs\`.
- [ ] B2. In the GCS, the top bar shows **LIVE** (not SIMULATED), and the link chip goes green within 10 seconds.
- [ ] B3. Open **System**. CPU temperature, throttling ("none"), disk and Wi-Fi are filled in. On a Pi 5 with the official 27 W supply there should be no under-voltage warning.

## C. Telemetry (USB power only, no flight battery yet)

- [ ] C1. **Fly** page: the attitude indicator moves when you tilt the drone by hand, and the heading changes when you turn it.
- [ ] C2. The warnings show **"No flight battery connected"** as information, not as a red battery alarm.
- [ ] C3. Take the drone outside or near a window. GPS goes to 3D fix and the drone appears on the map at the right place. Satellites at least 8, HDOP under 2.
- [ ] C4. **Status** page: the sensor list shows all present sensors as healthy. Note any red ones.
- [ ] C5. Pre-arm messages: only current ones are listed, and the list clears once the checks pass.

## D. Setup pages (writes need `ALLOW_PARAM_WRITES=true`)

On the Pi, edit `~/aerothon_gcs/.env`, set `ALLOW_PARAM_WRITES=true`, then `sudo systemctl restart aerothon-gcs`. Set it back to `false` when the bench test is finished.

- [ ] D1. **Params**: fetch all parameters. The count matches what the X7+ has (about 1000+), with no errors.
- [ ] D2. **Setup**, radio calibration panel: the bars move with each stick and switch. Do the radio calibration; the result shows each channel's min, max and trim before writing.
- [ ] D3. **Setup**, flight modes panel: the mode switch on the transmitter highlights the right row. Set the modes you want and write them.
- [ ] D4. **Setup**, calibration panels: accelerometer (6 positions), compass, then level. Each one reports success.
- [ ] D5. **Setup**, failsafe and battery parameter groups: check that RC loss, battery and GCS failsafes are set the way the team wants. Set BATT_LOW_VOLT and BATT_CRT_VOLT for your pack; the GCS then uses those exact limits.

## E. With the flight battery (still no propellers)

- [ ] E1. Connect the flight battery. The battery voltage appears and "No flight battery connected" goes away. The voltage matches a multimeter within 0.2 V.
- [ ] E2. **Setup**, motor test (props OFF): each motor spins in the order the page shows, in the right direction. Note any motor that is wrong.
- [ ] E3. Arm and disarm from the transmitter. The GCS shows ARMED / DISARMED within a second, and the Pi refuses parameter writes while armed.
- [ ] E4. Optional, only if the team wants GCS commands: set `ALLOW_VEHICLE_COMMANDS=true`, restart the service, and arm and disarm from the Fly page. Each command asks for a typed confirmation. Set it back afterwards if you do not want it in the competition.

## F. Camera

- [ ] F1. **Camera** page: live video within 5 seconds. Gimbal up/down and zoom work.
- [ ] F2. Person detection: stand in front of the camera. A box appears around you. This works without internet.
- [ ] F3. Video recording: start, wait 30 seconds, stop. The file appears in the list and plays on the laptop after download.

## G. Failure checks (from docs\FAILURE_TESTING.md)

- [ ] G1. Unplug the X7+ USB cable for 10 seconds, then plug it back. The GCS shows the link lost, then reconnects by itself. No restart needed.
- [ ] G2. Turn the laptop Wi-Fi off for 10 seconds and back on. The page reconnects by itself and telemetry continues.
- [ ] G3. Unplug the camera Ethernet for 10 seconds. Video stops with a message and comes back by itself. Telemetry is not affected.
- [ ] G4. Turn the transmitter off (battery connected, disarmed). The RC-failsafe message appears in the GCS.
- [ ] G5. **Logs > DataFlash**: download the newest log. While it downloads the GCS says telemetry is paused, not "Heartbeat lost". The log opens in the log viewer afterwards.

## H. Finish

- [ ] H1. Optional: **System > Reboot Pi** (type REBOOT). It only works when `GCS_ADMIN_TOKEN` is set in `.env` and the sudoers rule from the README is installed. The Pi comes back and the GCS reconnects within about 2 minutes.
- [ ] H2. Set `ALLOW_PARAM_WRITES=false` again (and `ALLOW_VEHICLE_COMMANDS` the way the team wants it) and restart the service.
- [ ] H3. Send Claude the list of ticked and failed steps.

Nothing in this checklist has been run on the real hardware yet. Before today it was tested only in the simulator and in ArduPilot SITL.
