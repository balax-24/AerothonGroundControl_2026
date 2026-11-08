# SkyScan: Mission 2 autonomy (Team Ignite Knights 4.0)

The Raspberry Pi 5 flies AeroTHON 2026 Mission 2 through the CUAV X7+ (ArduCopter 4.3.5, GUIDED mode).
To see the plan in 3D, open the [SkyScan Mission Walkthrough](https://claude.ai/artifact/BvbU1H7KBtAnq6HUaGV7zb).

```
take-off 5 m → start QR (gimbal down, hover, store its pattern) → gimbal −25°, find green banner,
strafe until centred → 2 m → green corridor (TFmini-S scan, stay centred) → 10 m, gimbal down
→ lawn-mower search (hover 1.5 s on every QR, compare pattern · red zone = no-go · out within 3 s)
→ match → centre on the bullseye → 5 m → lower payload, release on ground, raise
→ 10 m → return corridor banner → 2 m → corridor with obstacles (stop, settle, scan, gap,
   sidestep, settle, re-scan) → take-off point → LAND
```

## What changed after the SAE touchpoint call

| Organisers said | What the code does now |
|---|---|
| QR codes carry **no data**. Match the **pattern** (standard 1 m black codes, 3" white border) | Stores the start code's text **and** its perspective-corrected pattern. Same text = match, otherwise pattern similarity ≥ 0.75 (tested: same code ≥ 0.81, different codes ≤ 0.67) |
| Banners are **plain green**, no text: on the ground in front of the correct opening and as a 1 ft arch on top. The wrong opening is red, orange or blue | Detects a solid wide green rectangle and ignores text. The gimbal tilts −25° from 5 m so both banners are in view |
| Corridor is **5–6 ft wide**, not 3.5 m. Fly **under 8 ft**. Length 10 m or 5 m | `corridor.width: 1.65`, `corridor_alt: 2.0`, slower (0.5 m/s), 4 cm gap search, 0.25 m/s sidesteps. Length comes from the surveyed points |
| Exit corridor obstacles are side projections covering 30–40 % of the width | Gap finder works inside a 1.65 m corridor: it needs about 1.0 m free for the 0.88 m drone. See the risk note below |
| One red zone, 10 ft × 10 ft, on the ground. Exit within 10 s | 1.5 m margin around it, 3 s escape |
| Geofence covers the **whole field**, teams record it themselves | The Pi **reads the fence and the corridor points from the FC** (entered in Mission Planner). The search area = fence beyond the forward-corridor exit |
| Payload supplied with its own hook. **Lower** it from 5 m, release on the ground, bring back anything that isn't a plain rope | Winch is a list of servo steps, ready for your servo + spring mechanism |
| A second start point exists if the corridor fails (with penalty) | `--from-zone` restarts there using the target pattern saved from the start-QR scan |

## Pi ↔ FC link: UART on TELEM2

The Pi talks to the X7+ over **TELEM2 → Pi GPIO14/15** (`/dev/ttyAMA0`, 921600 baud). This is sturdier than USB: it has a locking JST-GH plug and doesn't back-power the FC.

| X7+ TELEM2 pin (JST-GH 6) | Pi 5 header |
|---|---|
| 1 VCC 5 V | **do not connect** (both boards have their own power) |
| 2 TX | GPIO15 / RXD (pin 10) |
| 3 RX | GPIO14 / TXD (pin 8) |
| 4 CTS, 5 RTS | not connected (`BRD_SER2_RTSCTS 0`) |
| 6 GND | GND (pin 6) |

Both sides use 3.3 V logic, so they connect directly. Check the pin order on the cable against the CUAV X7+ manual before plugging in.
TELEM1 stays on the **Skydroid T12 receiver** (Mission Planner link).

## How Mission Planner, the FC and the Pi share data

```
Mission Planner (laptop) ── T12 transmitter ~~radio~~ T12 receiver ── X7+ TELEM1
                                                                         │
                                       X7+ stores the fence + waypoints you write from Mission Planner
                                                                         │
                                                             X7+ TELEM2 ── Pi (skyscan script)
Pi ── Wi-Fi ── Archer C6 (ground) : SSH, log download, optional second ground station
```
The Pi never needs to reach Mission Planner directly. Mission Planner writes to the FC over the T12 link, and the Pi reads the same data back from the FC.
The datalink failsafe (`FS_GCS_ENABLE`) watches the T12 telemetry link, which is the long-range one, so a Wi-Fi drop cannot trigger an RTL.

1. On the field, record the points (escorted). Read Lat/Lng from Mission Planner while the drone sits on each point.
   Or SSH into the Pi over the Archer Wi-Fi and run `python tools/mark_point.py forward_entry` (stop the skyscan service first, because only one program can open the UART).
2. In Mission Planner **Plan**, type these as **waypoints**:
   - **WP1** forward-corridor entry (centre of the green-banner opening, take-off side)
   - **WP2** forward-corridor exit (delivery-zone side)
   - **WP3** return-corridor entry (centre of the green-banner opening, delivery-zone side)
   - **WP4** return-corridor exit (take-off side)
   - *(optional)* **WP5–WP8** delivery-zone corners. If you leave these out, the zone is worked out from the fence.

   Click **Write WPs**. The FC only stores them. **Never switch to AUTO**, because these are data for the Pi, not a flight plan.
3. Under **Plan → Fence**, enter the organisers' geofence points as an *inclusion polygon* and click **Write**.
4. Power-cycle or restart the script. In the **Messages** tab, Mission Planner shows
   `PI: corridors from Mission Planner waypoints` and `PI: fence 8 pts, zone 4 pts`. If it says `config.yaml`, the Pi did not find the waypoints.

`config.yaml → geometry` is only the fallback.

## Wiring

| From | To |
|---|---|
| X7+ TELEM2 TX / RX / GND | Pi GPIO15 (RX) / GPIO14 (TX) / GND → `/dev/ttyAMA0` |
| X7+ TELEM1 | Skydroid T12 receiver (telemetry to Mission Planner) |
| TFmini-S TX (green) / RX (white) | Pi GPIO5 (RX) / GPIO4 (TX) → `/dev/ttyAMA2` |
| TFmini-S 5V / GND | XY-3606 5.2 V / GND |
| MG90S scanner servo signal | Pi GPIO18 |
| MG90S 5V / GND | XY-3606 5.2 V / GND, with a 1000 µF cap across them at the servo |
| SIYI A8 Mini Ethernet | Pi Ethernet port |
| Payload spool servo (360° MG90S) signal | X7+ output 9 (SERVO9). Servo power from its own 5 V BEC |
| All grounds | Common |

## 1. Pi setup (Raspberry Pi OS Bookworm 64-bit)

```bash
sudo raspi-config        # Interface → Serial: login shell NO, serial hardware YES
```
Add to `/boot/firmware/config.txt`:
```
dtparam=uart0=on
dtoverlay=uart2-pi5
```
After a reboot, `/dev/ttyAMA0` (GPIO14/15) goes to the FC and `/dev/ttyAMA2` (GPIO4/5) to the TFmini-S.
Install:
```bash
sudo apt update
sudo apt install -y python3-opencv python3-yaml python3-serial python3-lgpio python3-numpy libzbar0 python3-pip git
pip install --break-system-packages pymavlink pyzbar
```
Copy this folder to `/home/pi/skyscan`.

**Network.** The camera sits on 192.168.144.x and the Wi-Fi on the Archer C6 network:
```bash
sudo nmcli con mod "Wired connection 1" ipv4.method manual ipv4.addresses 192.168.144.12/24
sudo nmcli dev wifi connect "<Archer 5 GHz SSID>" password "<password>"
```
On the Archer C6, run this network on **5 GHz only**, because the T12 radio uses 2.4 GHz. Give the laptop a DHCP reservation.

**mavlink-router (optional).** You don't need it, because Mission Planner uses the T12 link.
Add it only if you want a second ground station watching over the Archer Wi-Fi: build it from <https://github.com/mavlink-router/mavlink-router>,
use `deploy/main.conf`, and set `connection.fc: udp:127.0.0.1:14551`.

**Auto-start (optional).** Copy `deploy/skyscan.service` to `/etc/systemd/system/`, then run `sudo systemctl enable skyscan`.

## 2. Flight controller parameters (ArduCopter 4.3.5)

| Parameter | Value | Why |
|---|---|---|
| FRAME_CLASS / FRAME_TYPE | 1 / 1 | Quad X |
| SERIAL2_PROTOCOL / SERIAL2_BAUD / BRD_SER2_RTSCTS | 2 / 921 / 0 | MAVLink2 to the Pi on TELEM2, no flow control |
| SERIAL1_* | leave as set for the T12 receiver | Mission Planner telemetry link |
| CAN_P1_DRIVER, CAN_D1_PROTOCOL | 1, 1 | NEO 3 Pro on DroneCAN |
| GPS_TYPE | 9 | DroneCAN GPS (4.3 name) |
| BATT_MONITOR / BATT_VOLT_PIN / BATT_CURR_PIN | 4 / 16 / 17 | Analog power module on Power A, then calibrate VOLT_MULT and AMP_PERVLT |
| BATT_CAPACITY | 5200 | |
| BATT_LOW_VOLT / BATT_FS_LOW_ACT | 14.0 / 2 | RTL on low battery (inspection 6.1) |
| BATT_CRT_VOLT / BATT_FS_CRT_ACT | 13.6 / 1 | Land on critical battery |
| FS_THR_ENABLE / FS_THR_VALUE | 1 / 975 | RTL on RC loss. Set the T12 receiver failsafe to "no signal" or throttle low |
| FS_GCS_ENABLE | 1 | RTL on datalink loss (inspection 6.2). It watches the T12 telemetry link (5 s timeout in 4.3). Keep Mission Planner connected through the run |
| FENCE_ENABLE / FENCE_TYPE / FENCE_ACTION | 1 / 7 / 1 | Altitude + circle + polygon, RTL on breach (inspection 6.3) |
| FENCE_ALT_MAX / FENCE_RADIUS / FENCE_MARGIN | 15 / 80 / 2 | Adjust to the field |
| RTL_ALT | 1200 | Climb to 12 m before returning, above the 8–10 ft walls |
| WPNAV_SPEED / WPNAV_SPEED_UP / WPNAV_SPEED_DN | 250 / 150 / 100 | Speed of GUIDED position moves |
| LAND_SPEED | 50 | |
| FLTMODE_CH and FLTMODE1–6 | 5 · Stabilize, AltHold, Loiter, Guided, RTL, Land | **No AUTO** on the switch. The pilot can take over at any time |
| SERVO9_FUNCTION / MIN / TRIM / MAX | 0 / 1000 / 1500 / 2000 | Payload servo, driven by DO_SET_SERVO |
| LOG_DISARMED | 0 | Logs per flight for the jury |

GUIDED velocity commands time out after 3 s by themselves, so if the Pi freezes, the drone stops and holds.
Stay on 4.3.5 for the event. Upgrading now would mean re-tuning and re-testing.

**Taking over.** As soon as the mode switch leaves GUIDED, the script stops sending commands and exits. Any manual intervention costs points, but it is always allowed.

## Payload lowering mechanism (to build)

Rules (rulebook + touchpoint):
- The payload is **supplied by the organisers**: 10 × 5 × 5 cm, 100 g, with its own hook or hole. The drawing has not been sent yet.
- Hover at 5 m, **lower** it, release only **once it is on the ground**, and bring back anything that isn't a plain rope.

Suggested build, a "servo + spring" design that the code already supports:
1. **Spool:** a 360° (continuous) MG90S turning a 3D-printed spool about 40 mm in diameter, carrying 5 m of braided fishing line (20–30 lb).
   That's about 0.13 m per turn and about 0.2 m/s, so roughly 24 s down and 24 s up. The torque is far more than 100 g needs.
2. **Hook:** the spring slack-latch from your design report, hung on the end of the line. The payload's weight keeps it closed.
   When the payload sits on the ground the line goes slack, the spring opens the latch, and the payload drops free. Then the hook is reeled back in, which satisfies "bring back the subsystem".
3. **Lock:** at the top, the hook pulls up into a cone on the drone so it can't swing in flight. Add a small spring or friction washer on the spool so it can't unwind in transit.
4. **Wiring:** servo signal to X7+ output 9, power from its own 5 V BEC. Set `winch.lower` and `winch.raise` (PWM, seconds) from a bench test.
   Mark the line at 4.6 m, which is just touching the ground from 5 m.

Print the hook so it fits the organisers' payload hole once they send the drawing. Until then, design it so the hook tip is easy to change.

## 3. Calibration (at home, this week)

- **Servo direction.** Run `python tools/test_scanner.py` with a box on the drone's left. It must appear at **positive** angles; if not, set `servo.invert: true`.
- **Camera FOV.** Hover at 5 m over a printed code of known size `s`. Measure its width in pixels `w` in a saved frame of width `W`. Then `hfov_deg = 2·atan(W·s / (2·w·5))`.
- **Image orientation.** With the gimbal down, an object in front of the drone must be at the top of the image. If not, set `camera.image_top_is_forward: false`.
- **Colours.** Once the organisers share the RGB codes, print a green and a red sheet and tune `banner.hsv_*` and `search.red_hsv*` with `tools/test_camera.py`.
- **Payload servo.** Find the PWM values and times that lower about 4.6 m and raise again. Put them in `winch.lower` / `winch.raise`.

## 4. Testing ladder (in order)

1. Laptop: `python -m skyscan.main --kinematic --go` runs the whole mission on a toy model with simulated sensors.
2. ArduPilot SITL: `python -m skyscan.main --sim --go` tests the real MAVLink commands.
3. Bench, props off: `test_tfmini.py`, `test_scanner.py`, `test_camera.py`, the payload servo, the RC start switch, and the GUIDED → Loiter takeover.
4. Field: build a **5.5 ft wide mock corridor** with poles and sheets, and add a foam-board projection 30–40 % wide.
   Print files (sizes in whole feet for the banner shop) are made by `python tools/make_print_files.py`, in
   `D:\Claude\Aerothon\print\Mission2_Autonomous`, `Mission1_Manual` and `Both_missions`, each with its own
   ORDER_SHEET. `python tools/make_field_plan.py` then makes `WHERE_EACH_BANNER_GOES.pdf` (needs `pip install segno pymupdf`).
   Fly the stages separately, then the full mission, with a pilot on the mode switch.

Each run writes `logs/<date_time>/mission.log` and key camera frames. Hand these over with the FC dataflash log.

## ⚠️ Risks to raise at the next touchpoint (around 17 Oct)

1. **Obstacle height is unclear.** The call said both "2–2.5 ft max height" and "scattered walls covering 30–40 % of the width".
   - If they are only 2–3 ft tall, the drone at 2 m simply flies over them, and the side scan sees only the walls.
   - If they are as tall as the walls, a 30 % projection leaves about 1.15 m and a 40 % projection about 1.0 m of a 1.65 m corridor. The drone needs about 1.0 m (0.88 m tip to tip plus 6 cm each side), so 40 % in a 5 ft corridor will not fit.
   - **Ask them directly, and send the wheelbase (551.5 mm) and the tip-to-tip span (~880 mm).**
2. **Altitude in the corridor is on the barometer** (±0.5 m). Flying at 2 m between 8 ft walls and over 2–3 ft obstacles leaves about 1 m of margin either way. Test it in the mock corridor.

## Design change requests: due **before 24 Oct**, signed by the faculty advisor, plus hard copies

Every deviation needs a form, electronics included:
1. Wi-Fi: RTL8812AU dongle removed; TP-Link Archer C6 used as a ground access point (Pi built-in Wi-Fi on board).
2. Scanning rangefinder added: TFmini-S on an MG90S servo, read by the Pi.
3. Payload: servo + spring lowering mechanism (Mission 2 requires lowering, not dropping).
4. Power module: CUAV HV PM → CubePilot Power Brick Mini, if you fit it.
5. Phase wires 15 → 18 AWG, if you change them.
6. Pi ↔ FC link on TELEM2 (UART), with Mission Planner telemetry through the T12 on TELEM1.
7. **New take-off weight**, measured on a scale.

Also remember: send the wheelbase to the organisers, bring printed copies of the report and the 2D drawing (dimensions are checked to ±10 mm), and bring spare 3D-printed parts.
