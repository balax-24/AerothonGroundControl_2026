# SkyScan Field Setup

A small app on the laptop, next to Mission Planner. You enter only what each mission needs, and it writes
it to the drone through Mission Planner's link (the T12 telemetry):

| Mission | You enter | Written to the flight controller |
|---|---|---|
| 1 · Manual | Geofence points, payload release switch channel | Geofence, manual preset: Loiter / AltHold / RTL, failsafes, payload servo follows the switch (SERVO9 = RCIN) |
| 2 · Autonomous | Geofence points, the 4 corridor points (optional delivery-zone corners) | Geofence, waypoints WP1–4 (the Pi reads them), autonomous preset: Loiter / Guided / RTL, failsafes, SERVO9 = 0 |

Points can be **recorded with the drone's GPS** (10 s average, with the spread shown), typed in, or pasted as a list.
A live map and a list of checks catch mistakes (swapped corridor points, points outside the fence, too few satellites)
before anything is written. After writing, the app reads everything back and confirms it matches.

## Start it

Double-click **`Start Field Setup.bat`**, or run `python gcs/server.py` and open <http://localhost:8765>.
It needs Python with `pymavlink` (already installed on this laptop).

## Connect through Mission Planner

1. Connect Mission Planner to the drone as usual (T12 COM port).
2. In Mission Planner press **Ctrl+F**, then choose **MAVLink Mirror** → **TCP Host**, port **14550**, tick **Write access**, and press **Go**.
3. In the app, the address is `tcp:127.0.0.1:14550`. Press **Connect**. The chips show link, mode, GPS and battery.

Other ways to connect, if you ever need them:
- through the Pi's mavlink-router: `udpin:0.0.0.0:14550`
- straight to a telemetry COM port: `COM5`, which only works if Mission Planner isn't using that port

## After writing

Mission Planner keeps its own copy of the plan. To see what was written, open the **Plan** screen and press **Read**
(waypoints), then go to the Fence view and press **Download**. Don't press **Write** in Mission Planner afterwards,
or it sends its old copy back.

**Export Mission Planner files** saves the same data as `.waypoints` / `.poly` files in `gcs/exports/` as a backup.
Your entries are saved automatically in `gcs/field_profile.json`.

## Practising with Mission Planner's simulator (SITL)

Tested on 17 Oct 2026 against Mission Planner's own ArduCopter simulator. Both missions' geofence, waypoints and every
parameter were written and read back correctly, and the Pi's code read the same fence and WP1–4 back from it.

1. Mission Planner → **Simulation** tab → **Multirotor** (Windows may ask about a firewall rule for `ArduCopter.exe`; allow it).
   Mission Planner connects to the simulator on its own.
2. Connect this app **one** of two ways:
   - **Like on the field (recommended practice):** Ctrl+F → MAVLink Mirror → TCP Host 14550 + Write access, then connect
     the app to `tcp:127.0.0.1:14550`. This is exactly what you will do with the real drone.
   - **Directly to the simulator:** `tcp:127.0.0.1:5762` (the simulator's second port; Mission Planner keeps 5760). If it refuses, use the mirror.
3. Fill in points (or press **Record** — the simulated drone sits still, so every recording is the home point), write, read back.
   In Mission Planner's Plan screen press **Read** / Fence **Download** to see them on the map.

Note: Mission Planner's simulator runs **ArduCopter 4.7**, the drone runs **4.3.5**. A few parameters were renamed in 4.7
(e.g. `RTL_ALT` in cm became `RTL_ALT_M` in metres). The app always shows the 4.3.5 names and converts automatically,
so the log shows lines like `RTL_ALT (as RTL_ALT_M = 12) = 1200 ✓` on the simulator. On the real drone it writes `RTL_ALT` directly.

## Testing without Mission Planner

`python gcs/mock_vehicle.py` starts a pretend drone. Connect the app to `udpout:127.0.0.1:14561`.
