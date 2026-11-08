# Ignite Knights 4.0: AeroTHON 2026 Mission 2 (SkyScan) Autonomy

Raspberry Pi 5 (8 GB, Pi OS Bookworm 64-bit Lite or Desktop) + CUAV X7+ (ArduCopter) + SIYI A8 mini +
**TFmini-S on a 180° sweep servo** (10–15 cm above the camera) + **N20 winch on a TB6612** + YOLOv8n.

## What it does

1. **Preflight:** GPS, EKF, TFmini-S sweep, camera, YOLO model (must have `obstacle` + `qr`), winch and battery. It refuses to fly if anything is missing.
2. Operator arms and takes off from the GCS. Mission 2 takes over once the drone is in GUIDED and airborne.
3. **Team QR, captured and STORED** at the take-off point (gimbal down, 5 m). The code is straightened from its corners, turned upright using its 3 finder squares, and read module by module. Its image, pattern and text (if it decodes) are saved to `data/qr/<time>/`.
4. **Forward corridor** (green #00B140): banner alignment, then the sweep measures both walls and the drone flies centred.
5. **Search** the 40×30 m zone in 10 m lanes at **10 m**. YOLO finds every QR. Each new code gets a **fly-over, descend to 5 m, centre, and pattern compare** with the stored team code. Every checked code is saved with its score. Red zone + 2 m is never entered.
6. **Only on a MATCH** (score ≥ 0.90, or identical decoded text): centre to within 0.2 m, hold 5 m, **winch lowers the payload**, the line goes slack and the hook releases, then it reels in.
7. **Return corridor** (blue #0000FF): 3 boards. The camera (YOLO) and the TFmini-S sweep both map them; a predictive planner keeps the drone centre ≥ 0.75 m from every board.
8. Back to the pad and LAND.

**Pilot takeover:** flip the T12 to LOITER at any moment. The script sees the mode change and stops commanding immediately.
**Any fault** (lost link, stale camera/scan, gap too small, geofence, battery, timeout, code error) triggers **BRAKE, then LOITER**, and the pilot takes over. A QR that can't be read or centred is skipped, not forced.

## How it works with the Ignite Knights 4.0 GCS

The two programs are **separate** but share one consistent setup, so they never confuse each other:

| | GCS (unchanged) | Mission 2 |
|---|---|---|
| Flight controller link | X7+ **USB** (`MAVLINK_CONNECTION=auto`) | X7+ **TELEM2** via Pi UART `/dev/ttyAMA0` (its own port) |
| MAVLink ID | sysid 255 | sysid 1, component 191 (onboard computer) |
| SIYI camera (RTSP) | owns it | reads frames from `GET /api/camera/stream` |
| SIYI gimbal (UDP 37260) | owns it | points it via `/api/gimbal/*` |
| Network eth0 192.168.144.10 | configures it | does not touch it |
| Arming / takeoff | **operator presses the buttons** | waits until GUIDED + armed + airborne, then takes over |
| Timeline / map | shows everything | posts every phase, ABORT and QR match to `/api/events` and `/api/detections` |

Rules that keep it safe:
* Never set the GCS `MAVLINK_CONNECTION` to `/dev/ttyAMA0`. That port belongs to Mission 2.
* During the run, do not send goto/mode commands from the GCS. A mode change from the GCS (or T12) **is** the takeover. Mission 2 stops instantly, which is correct.
* Draw the red zone as a **fence exclusion** on the GCS Plan page and upload the fence. ArduPilot then enforces it too, a third layer under Mission 2's own geofence.
* Flight flow: start the GCS, then run `src/mission.py --fly` and type START. In the GCS, press GUIDED, Arm, Takeoff 4 m. Mission 2 starts and the GCS timeline shows `[M2]` messages.

## Honest limits

* **The model is only as good as its training images.** It's trained on real gate and QR photos (Roboflow Universe) plus synthetic AeroTHON objects. Re-shoot the real boards and codes at the venue on 29 Oct (`src/capture.py`) and retrain that night if you can.
* **Centred obstacle:** if a board stands in the middle of the corridor, each gap is ~1.2 m and the drone needs ~1.5 m. It **stops and hands over** rather than squeeze through. Ask on 29 Oct whether flying over is allowed.
* **Drone size:** the planner assumes a 0.50 m prop-tip radius (1.0 m tip to tip, from the 670 mm wheelbase change). If yours is smaller (your walkthrough says 0.88 m), measure it and set `corridor.drone_radius`. Don't go below the real value.
* **RC failsafe:** an RC loss triggers RTL, which aborts the run. That's safe, but fix the T12 link first.

## Folder

```
config.yaml               all field coordinates and tuning  <- edit on event day
ardupilot_params.parm     X7+ params (ports, fence, failsafes); no FC rangefinder
pi_setup.sh               one-time Pi 5 setup (UART0 to FC, UART2 to TFmini-S)
src/mission.py            the mission (state machine + safety guard)
src/qr_match.py           QR capture / rectify / pattern compare / storage
src/scanner.py            TFmini-S stepped 180 deg sweep         src/scanner_check.py  bench test
src/winch.py              N20 + TB6612 winch (calibrate / test)
src/corridor.py           corridor planner (camera + scan fusion), simulation-tested
src/vehicle.py            MAVLink link     src/gcs_client.py  camera/gimbal/events via the GCS
src/vision.py             YOLO detector, colour banners    src/geo.py  geofence, routing, lanes
training/laptop/          run_training.bat + train_local.py + synth.py  (YOLOv8n on the RTX 4050)
tests/                    offline tests, QR accuracy, corridor Monte-Carlo, ArduPilot SITL mission
```

## Step 1: Hardware and wiring (Pi 5, BCM numbers)

| Part | Connection |
|---|---|
| X7+ TELEM2 | GPIO14 TX (pin 8) to RX, GPIO15 RX (pin 10) to TX, GND. 921600 baud |
| TFmini-S | TX to GPIO5 (pin 29), RX to GPIO4 (pin 7), 5 V, GND → `/dev/ttyAMA2` (`dtoverlay=uart2-pi5`) |
| Sweep servo | signal on GPIO18 (pin 12); power from its **own 5–6 V BEC**, GND common |
| TB6612 (winch) | PWMA GPIO12 (pin 32), AIN1 GPIO23 (pin 16), AIN2 GPIO24 (pin 18), STBY GPIO25 (pin 22), VCC 3.3 V, VM motor supply |
| Optional slack switch | GPIO26 (pin 37) to GND, then set `winch.slack_gpio: 26` |
| A8 mini | Ethernet to the Pi (configured by the GCS) |

* Power the Pi from a separate **5 V 5 A BEC**, and fit the Pi 5 active cooler.
* The TFmini-S scan plane is corridor altitude + ~0.12 m. At `corridor_alt: 1.4` it hits both the 8 ft walls and the 6 ft boards.

## Step 2: Pi setup and bench checks (props OFF)

```bash
cd ~/aerothon_m2 && bash pi_setup.sh && sudo reboot
./venv/bin/python tests/test_offline.py      # ALL 16 TESTS PASSED
./venv/bin/python tests/test_qr_prints.py    # QR pattern accuracy on your real prints
./venv/bin/python src/scanner_check.py       # hold a board left / front / right: the right numbers change
./venv/bin/python src/winch.py --calibrate   # 5 s at lower_speed: measure the line, set winch.line_speed_mps
./venv/bin/python src/winch.py --test        # lowers 1 m, reels in
```

Check that `servo_trim_deg` makes 0° point straight ahead, and that +90° points **left** (otherwise set `servo_invert: true`). Then load `ardupilot_params.parm` in Mission Planner, reboot the X7+, and run `src/mission.py --check`.

## Step 3: Train the model on the laptop (RTX 4050)

The model trained on 25 Oct is already in `models/` (see `models/README.md`). To retrain, double-click `training/laptop/run_training.bat` (see its README.txt). It uses real gate and QR photos plus 4,000 synthetic images and trains YOLOv8n in about 2–3 h. Copy `weights\best_ncnn_model` to the Pi as `~/aerothon_m2/models/best_ncnn_model`. Run `tests/bench_pi.py` on the Pi; you need ≥ 8 FPS.

## Step 4: Calibrate (required)

* **Camera FOV:** put a board exactly 4.0 m away with the gimbal level. Then `vfov = 2*atan(1.83 / (2*4.0*h_box))` and `hfov = 2*atan(1.07 / (2*4.0*w_box))`, where `h_box`/`w_box` are the box size as a fraction of the image. Set both in `camera:` and `corridor:`.
* **Camera delay:** film a phone stopwatch through the GCS video next to the real phone; the difference goes in `camera.relay_latency_s`.
* **Winch:** `line_speed_mps` from `--calibrate`. Check the hook releases when the line goes slack.

## What has been tested (25 Oct 2026)

| Test | Result |
|---|---|
| Offline unit + mission-flow tests (`tests/test_offline.py`) | 16/16 pass |
| **QR, your friend's REAL practice prints** (`tests/test_qr_prints.py`): START vs Q1–Q6, 4–7 m, any rotation, light | START↔Q3 **0.91–0.96**; every other code **≤ 0.70**; threshold 0.82 |
| QR, standard borderless coloured codes (`tests/test_qr_match.py`) | a different code **never** matched |
| Corridor Monte-Carlo, TFmini sweep + camera, 200 runs per case (`tests/sim_corridor.py`) | **0 collisions in every case**; 200/200 complete with 0.15–0.8 s camera delay or 60 % missed detections; camera blind → 187/200, the rest stop safely |
| **ArduCopter 4.5 SITL, full mission, 6 layouts**, real prints in the field, camera delay 0.35–0.6 s (`tests/sitl_mission.py`) | **0 collisions** (min prop tip 0.26 m); **6/6 payloads on the correct code (0.03–0.06 m)**, 17/17 decoys rejected; 5/6 complete, 1 safe stop (boards too tightly staggered for a 0.25 m prop margin) |
| Real drone / camera / TFmini / winch / trained model | **NOT tested yet** – next step |

## Step 7: Test ladder (do not skip a rung)

1. **SITL on a laptop**: install ArduPilot SITL, then run `sim_vehicle.py -v ArduCopter --out udp:127.0.0.1:14551`. Set `RNGFND1_TYPE 100`, `RNGFND1_ORIENT 0`, reboot. Then run `python src/mission.py --fly --sitl --no-camera`. Watch the whole route on the map: red-zone detour, lanes, return. Test pilot takeover by switching to LOITER mid-run.
2. **Props OFF, on the bench**: run `--check`, walk the obstacle in front of the camera and watch the log. Check that the winch and release servos move in the right order.
3. **Props ON, open field, NO obstacles, 1.5 m altitude**: run the forward corridor only, with the pilot's finger on the LOITER switch.
4. **Foam/cardboard obstacles** (not metal) in the mock corridor at slow `v_max: 0.3`.
5. Full mission on the mock field. Only then move to the real event.

## Step 8: Event day (29 Oct layout announcement)

Power the drone (disarmed). Run `src/mission.py --print-position` and walk to each point: corridor entries/exits, red zone corners, search area corners, team QR. Type the N/E values into `config.yaml`. Then run `--check` and fly.

## Safety checklist before every autonomous flight

- [ ] `--check` passes with zero problems
- [ ] T12 linked, LOITER on a switch, pilot holding the transmitter
- [ ] Geofence enabled, battery fully charged
- [ ] Props tight, payload hook closed
- [ ] Nobody within 10 m
