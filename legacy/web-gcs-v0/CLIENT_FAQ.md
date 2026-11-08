# Aerothon Drone Web GCS FAQ

## 1. What is this project?

This project is a browser-based drone ground control system for Aerothon-style missions.  
It is designed so the operator can handle mission monitoring, QR target intake, route preview, telemetry review, vehicle control, and mission evidence from one website instead of switching between many tools.

## 2. Why is it built as a website instead of only using Mission Planner?

The website gives a cleaner and more presentation-friendly control surface for the operator and the client.  
Mission Planner is powerful, but it is a desktop-heavy tool with many advanced screens that are not always necessary for a demo, competition, or custom workflow.

This website focuses on:
- operator clarity
- mission visibility
- QR-driven mission drafting
- onboard/offboard workflow
- AI and detection visibility
- controlled browser-based actions

## 3. Does this replace Mission Planner completely?

It is built to act as the main operator dashboard and control surface for this project.

Right now it supports the main mission workflow through the website:
- telemetry viewing
- mission draft creation
- mission upload/start/pause/RTL flow
- direct vehicle commands
- waypoint sync/download
- core parameter read and update flow

Some advanced Mission Planner desktop features may still be broader or deeper than what is shown in the current web UI, but for this project the website is intended to be the main working interface.

## 4. Why does the website have separate sections instead of one crowded screen?

The UI is split into sections because drone operations involve different kinds of decisions:
- mission status decisions
- map and route decisions
- vehicle command decisions
- video and AI interpretation
- telemetry inspection
- logs and evidence review

Keeping these areas separated reduces operator confusion and makes the flow easier for a new user to understand.

## 5. Why is the Mission Control section at the top?

Mission Control is placed first because it answers the first questions an operator asks:
- Is the drone connected?
- Is it armed?
- What mode is it in?
- Is GPS healthy?
- Is the mission safe to continue?

That is why the most critical state is shown before map editing or AI panels.

## 6. Why is there a separate Map and Waypoints section?

Mission planning and route preview need more space than normal telemetry cards.  
The map section is separated so the user can clearly see:
- home
- vehicle
- target
- blocked zones
- waypoint sequence
- route preview

This also makes web waypoint editing easier to understand.

## 7. Why does the control panel use grouped cards?

The control panel is grouped so commands are easier to understand and safer to operate.

The groups are:
- flight controller connection
- vehicle actions
- flight modes
- takeoff
- guided goto

This avoids mixing connection setup with active-flight actions and reduces layout crowding on normal screens.

## 8. Why is the QR workflow draft-first instead of directly pushing coordinates into the mission?

QR data is useful, but it should not directly trigger a live mission upload without operator review.

The project uses a safer workflow:
1. QR is scanned or entered
2. coordinates are extracted
3. mission draft is created
4. route is previewed
5. operator confirms it
6. mission is uploaded and started

This is why the system is easier to trust in demo and competition use.

## 9. What kinds of QR values are supported?

The backend supports multiple coordinate text formats, including:
- comma-separated coordinates
- space-separated coordinates
- `TARGET=lat,lon`
- `COORDS:lat,lon`
- `LAT:... LON:...`
- `geo:lat,lon`
- map query links
- JSON with `lat/lon`
- nested JSON payloads with target coordinates

This makes the system more tolerant of different QR-generation methods.

## 10. Why are some features described as simulated or bridge-ready?

The project architecture is complete, but some real-world features depend on live hardware and live services.

Examples:
- real MAVLink telemetry depends on a real flight controller connection
- real SIYI video depends on the camera/video pipeline
- live YOLO detection depends on the actual model and frame pipeline
- automatic onboard/offboard failover depends on real health signals

So the website is already structured for the final workflow, but some live integrations depend on the actual drone stack being connected.

## 11. What is onboard mode?

Onboard mode means the Raspberry Pi on the drone is treated as the main execution layer.

Typical onboard responsibilities:
- camera stream handling
- QR detection
- YOLO inference
- telemetry forwarding
- local mission-related processing

The Raspberry Pi is expected to communicate through the connected Wi-Fi dongle/network path.

## 12. What is offboard mode?

Offboard mode means the laptop or ground-side backend takes over processing tasks that would otherwise run onboard.

Typical offboard responsibilities:
- fallback mission processing
- route planning
- detection processing
- telemetry display
- browser-based control workflows

This gives the system resilience when onboard services are unavailable or degraded.

## 13. Why support both onboard and offboard?

The dual-mode design is useful because field systems can fail in partial ways.

Examples:
- Raspberry Pi service crash
- weak onboard processing
- camera or inference pipeline delay
- unstable onboard network conditions

By supporting offboard fallback, the operator still has a workable path instead of losing the whole mission workflow.

## 14. If onboard fails, what happens?

The intended behavior is:
- onboard health becomes degraded or disconnected
- system state marks the onboard path as failed or unavailable
- offboard path becomes the active processing path
- the website continues showing telemetry, mission state, and control access through the backend path

This is why the architecture was designed with explicit onboard/offboard state rather than only a visual toggle.

## 15. Why does the website still show system health and bridge state?

Because the user needs to know whether the data is:
- simulated
- backend bridged
- connected to the vehicle
- degraded
- falling back from onboard to offboard

Without this visibility, the operator may think a live control path exists when it does not.

## 16. Why are there both telemetry and logs?

Telemetry shows the current live state.  
Logs show what happened over time.

This distinction matters because:
- telemetry helps operate now
- logs help explain what happened before
- judges or clients may need mission evidence
- debugging is easier with event history

## 17. Why is there a separate Video and AI section?

Video and AI information are visually different from route planning and flight control.

This section is separated so the operator can focus on:
- live feed context
- detections
- QR-triggered mission input
- evidence snapshots

without mixing it with flight command buttons.

## 18. Why is there a parameter section in the website?

Parameters are part of vehicle tuning and status awareness.  
The website includes a parameter section so the operator does not have to leave the browser for common configuration review and updates.

This is especially useful when the goal is a single-website workflow.

## 19. Why are there both sync and edit actions for waypoints?

They serve different purposes:
- sync gets the current mission state from the vehicle or bridge
- edit changes the mission draft or map-side route

Keeping them separate avoids confusion between “read from vehicle” and “change mission”.

## 20. Why does the interface not auto-run everything instantly?

Because drone operations should be visible and reviewable.

The project prefers:
- confirmation before risky actions
- clear mission states
- explicit upload/start flow
- visible control context

This makes the system safer and easier to explain to a client.

## 21. Is the frontend layout intentional?

Yes.  
The layout is intentionally arranged around operator priority:
- top: mission-critical state
- middle: planning and control
- lower sections: video, telemetry detail, parameters, analytics

This keeps the “fly the mission” tasks higher than the “inspect history” tasks.

## 22. Why was the control layout adjusted?

The control section uses grouped cards and wrapping layouts so it stays readable on common laptop screens and does not collapse into overlapping controls.

That matters because this project is expected to be used in real demos, not only on wide designer screens.

## 23. Is this project beginner-friendly?

Yes, compared to raw mission tooling.

The project includes:
- startup documentation
- workflow documentation
- capability documentation
- a simplified control website
- grouped mission steps

This makes it easier for a new operator, teammate, or client reviewer to understand the system.

## 24. What should the client understand most clearly?

The most important points are:
- this is a single-website drone operations platform
- it supports QR-to-coordinate mission drafting
- it supports mission planning and direct control workflows
- it is designed for onboard plus offboard operation
- it can continue through an offboard fallback path
- some features become fully live only when real drone hardware is connected

## 25. What is the shortest explanation of the whole system?

This project is a browser-based Aerothon drone control platform that combines telemetry, mission planning, QR target intake, direct vehicle control, route preview, system health, and mission evidence in one website, with support for onboard Raspberry Pi processing and offboard fallback processing.
