"""Mission, geofence and rally data model, validation and file formats.

Mission items mirror MAVLink MISSION_ITEM_INT. Only the commands listed in SUPPORTED_COMMANDS
can be uploaded; anything else is rejected by validation instead of being sent blindly.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any, Optional

from pydantic import BaseModel, Field

from . import geo

MAV_FRAME_GLOBAL = 0
MAV_FRAME_MISSION = 2
MAV_FRAME_GLOBAL_RELATIVE_ALT = 3
MAV_FRAME_GLOBAL_TERRAIN_ALT = 10

# command id -> (name, needs position, param labels)
SUPPORTED_COMMANDS: dict[int, tuple[str, bool, list[str]]] = {
    16: ("WAYPOINT", True, ["Hold (s)", "Accept radius (m)", "Pass radius (m)", "Yaw (deg)"]),
    17: ("LOITER_UNLIM", True, ["", "", "Radius (m)", "Yaw (deg)"]),
    18: ("LOITER_TURNS", True, ["Turns", "", "Radius (m)", ""]),
    19: ("LOITER_TIME", True, ["Time (s)", "", "Radius (m)", ""]),
    20: ("RETURN_TO_LAUNCH", False, ["", "", "", ""]),
    21: ("LAND", True, ["Abort alt (m)", "Precision land", "", "Yaw (deg)"]),
    22: ("TAKEOFF", False, ["Pitch", "", "", "Yaw (deg)"]),
    82: ("SPLINE_WAYPOINT", True, ["Hold (s)", "", "", ""]),
    93: ("NAV_DELAY", False, ["Delay (s)", "Hour", "Minute", "Second"]),
    112: ("CONDITION_DELAY", False, ["Delay (s)", "", "", ""]),
    114: ("CONDITION_DISTANCE", False, ["Distance (m)", "", "", ""]),
    115: ("CONDITION_YAW", False, ["Angle (deg)", "Speed (deg/s)", "Direction (-1/1)", "Relative (0/1)"]),
    177: ("DO_JUMP", False, ["Item #", "Repeat", "", ""]),
    178: ("DO_CHANGE_SPEED", False, ["Type (1=ground)", "Speed (m/s)", "Throttle", ""]),
    181: ("DO_SET_RELAY", False, ["Relay #", "On/Off", "", ""]),
    183: ("DO_SET_SERVO", False, ["Servo #", "PWM", "", ""]),
    201: ("DO_SET_ROI", True, ["ROI mode", "", "", ""]),
    205: ("DO_MOUNT_CONTROL", False, ["Pitch (deg)", "Roll (deg)", "Yaw (deg)", ""]),
    211: ("DO_GRIPPER", False, ["Gripper #", "Action (0=release,1=grab)", "", ""]),
    42600: ("DO_WINCH", False, ["Instance", "Action", "Length (m)", "Rate (m/s)"]),
}
COMMAND_IDS = {v[0]: k for k, v in SUPPORTED_COMMANDS.items()}
NAV_COMMANDS = {16, 17, 18, 19, 20, 21, 22, 82, 93}

FENCE_RETURN_POINT = 5000
FENCE_POLYGON_INCLUSION = 5001
FENCE_POLYGON_EXCLUSION = 5002
FENCE_CIRCLE_INCLUSION = 5003
FENCE_CIRCLE_EXCLUSION = 5004
RALLY_POINT = 5100


class MissionItem(BaseModel):
    command: int = 16
    frame: int = MAV_FRAME_GLOBAL_RELATIVE_ALT
    param1: float = 0
    param2: float = 0
    param3: float = 0
    param4: float = 0
    lat: float = 0
    lon: float = 0
    alt: float = 10
    autocontinue: int = 1
    label: str = ""


class Zone(BaseModel):
    name: str = "Red zone"
    points: list[list[float]] = Field(default_factory=list)


class Circle(BaseModel):
    lat: float
    lon: float
    radius: float


class Fence(BaseModel):
    inclusion: list[list[float]] = Field(default_factory=list)
    exclusions: list[Zone] = Field(default_factory=list)
    circle: Optional[Circle] = None
    return_point: Optional[list[float]] = None


class RallyPoint(BaseModel):
    lat: float
    lon: float
    alt: float = 10


class Plan(BaseModel):
    name: str = "mission"
    home: Optional[list[float]] = None  # [lat, lon, alt]
    items: list[MissionItem] = Field(default_factory=list)
    fence: Fence = Field(default_factory=Fence)
    rally: list[RallyPoint] = Field(default_factory=list)
    cruise_speed: float = 5.0
    notes: str = ""


class Limits(BaseModel):
    max_alt_m: float = 30.0       # operator limit (configurable), not a rulebook figure
    min_alt_m: float = 1.0
    max_leg_m: float = 1000.0
    max_items: int = 200


def _valid_latlon(lat: float, lon: float) -> bool:
    return (-90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)
            and not math.isnan(lat) and not math.isnan(lon))


def validate_plan(plan: Plan, limits: Limits | None = None) -> dict[str, Any]:
    """Return {"ok": bool, "errors": [...], "warnings": [...], "summary": {...}}.

    Errors block upload. Warnings are shown in the pre-upload summary.
    """
    limits = limits or Limits()
    errors: list[str] = []
    warnings: list[str] = []
    items = plan.items
    if not items:
        errors.append("Mission has no items")
    if len(items) > limits.max_items:
        errors.append(f"Too many items ({len(items)} > {limits.max_items})")

    positions: list[tuple[int, float, float, float]] = []
    home_ok = bool(plan.home and len(plan.home) >= 2 and _valid_latlon(plan.home[0], plan.home[1]))
    route_pts: list[tuple[int, float, float, float]] = []  # positions plus the return leg of RTL
    first_nav = None
    for i, it in enumerate(items, start=1):
        if it.command not in SUPPORTED_COMMANDS:
            errors.append(f"Item {i}: unsupported command {it.command}")
            continue
        name, needs_pos, _ = SUPPORTED_COMMANDS[it.command]
        if it.frame not in (MAV_FRAME_GLOBAL, MAV_FRAME_GLOBAL_RELATIVE_ALT, MAV_FRAME_GLOBAL_TERRAIN_ALT, MAV_FRAME_MISSION):
            errors.append(f"Item {i} ({name}): unsupported frame {it.frame}")
        for p in ("param1", "param2", "param3", "param4", "lat", "lon", "alt"):
            v = getattr(it, p)
            if v is None or math.isnan(v) or math.isinf(v):
                errors.append(f"Item {i} ({name}): {p} is not a number")
        if it.command in NAV_COMMANDS and first_nav is None:
            first_nav = it.command
        if needs_pos:
            if not _valid_latlon(it.lat, it.lon):
                errors.append(f"Item {i} ({name}): invalid latitude/longitude {it.lat}, {it.lon}")
                continue
            positions.append((i, it.lat, it.lon, it.alt))
            route_pts.append((i, it.lat, it.lon, it.alt))
        if it.command == 20 and home_ok:
            route_pts.append((i, plan.home[0], plan.home[1], route_pts[-1][3] if route_pts else 0.0))
        if it.command in (16, 17, 18, 19, 22, 82):
            if it.frame == MAV_FRAME_GLOBAL_RELATIVE_ALT and it.alt < limits.min_alt_m and it.command != 22:
                warnings.append(f"Item {i} ({name}): altitude {it.alt} m is below {limits.min_alt_m} m")
            if it.alt > limits.max_alt_m:
                errors.append(f"Item {i} ({name}): altitude {it.alt} m exceeds operator limit {limits.max_alt_m} m")
            if it.alt < 0 and it.frame == MAV_FRAME_GLOBAL_RELATIVE_ALT:
                errors.append(f"Item {i} ({name}): negative relative altitude")
        if it.command == 22 and it.alt <= 0:
            errors.append(f"Item {i} (TAKEOFF): takeoff altitude must be above 0 m")
        if it.command == 177:
            target = int(it.param1)
            if target < 1 or target > len(items) or target == i:
                errors.append(f"Item {i} (DO_JUMP): target item {target} is out of range")
        if it.command == 183 and not (500 <= it.param2 <= 2500):
            errors.append(f"Item {i} (DO_SET_SERVO): PWM {it.param2} outside 500-2500")
        if it.command == 178 and not (0 < it.param2 <= 30):
            errors.append(f"Item {i} (DO_CHANGE_SPEED): speed {it.param2} m/s outside 0-30")

    if items and first_nav is not None and first_nav != 22:
        warnings.append("First navigation item is not TAKEOFF. A copter starting on the ground needs TAKEOFF first.")
    if items and items[-1].command not in (20, 21):
        warnings.append("Mission does not end with RETURN_TO_LAUNCH or LAND.")

    # leg distances
    route = [(0, plan.home[0], plan.home[1], 0.0)] if home_ok else []
    route += route_pts
    total = 0.0
    for a, b in zip(route, route[1:]):
        d = geo.haversine_m(a[1], a[2], b[1], b[2])
        total += d
        if d > limits.max_leg_m:
            warnings.append(f"Leg to item {b[0]} is {d:.0f} m (over {limits.max_leg_m:.0f} m)")
        if d < 0.5 and a[0] != 0 and abs(a[3] - b[3]) < 0.5:
            warnings.append(f"Items {a[0]} and {b[0]} are at the same position and altitude")

    # geofence / red zone checks
    fence = plan.fence
    if len(fence.inclusion) >= 3:
        for i, lat, lon, _ in positions:
            if not geo.point_in_polygon(lat, lon, fence.inclusion):
                errors.append(f"Item {i} is outside the geofence")
    for zone in fence.exclusions:
        if len(zone.points) < 3:
            continue
        for i, lat, lon, _ in positions:
            if geo.point_in_polygon(lat, lon, zone.points):
                errors.append(f"Item {i} is inside restricted zone '{zone.name}'")
        for a, b in zip(route, route[1:]):
            if geo.segment_crosses_polygon((a[1], a[2]), (b[1], b[2]), zone.points):
                warnings.append(f"Leg to item {b[0]} crosses restricted zone '{zone.name}'")
    if fence.inclusion and len(fence.inclusion) < 3:
        errors.append("Geofence polygon needs at least 3 points")
    for zone in fence.exclusions:
        if 0 < len(zone.points) < 3:
            errors.append(f"Restricted zone '{zone.name}' needs at least 3 points")

    speed = plan.cruise_speed if plan.cruise_speed > 0 else 5.0
    hold = sum(it.param1 for it in items if it.command in (16, 19, 82, 93, 112))
    climb_time = sum(abs(b[3] - a[3]) / 2.5 for a, b in zip(route, route[1:]))
    summary = {
        "items": len(items),
        "nav_items": sum(1 for it in items if it.command in NAV_COMMANDS),
        "distance_m": round(total, 1),
        "est_time_s": round(total / speed + hold + climb_time, 0),
        "max_alt_m": max((it.alt for it in items if it.command in (16, 17, 18, 19, 22, 82)), default=0),
        "commands": sorted({SUPPORTED_COMMANDS[it.command][0] for it in items if it.command in SUPPORTED_COMMANDS}),
        "fence_vertices": len(fence.inclusion),
        "restricted_zones": len([z for z in fence.exclusions if len(z.points) >= 3]),
        "rally_points": len(plan.rally),
    }
    return {"ok": not errors, "errors": errors, "warnings": warnings, "summary": summary}


# ---------------------------------------------------------------------------
# Conversion to/from MAVLink wire items (dicts with MISSION_ITEM_INT fields)
# ---------------------------------------------------------------------------
def plan_to_mission_wire(plan: Plan) -> list[dict]:
    """ArduPilot expects seq 0 to be home. We send home (or the first position) as seq 0."""
    home = plan.home
    if not home:
        first = next((it for it in plan.items if SUPPORTED_COMMANDS.get(it.command, ("", False))[1]), None)
        home = [first.lat, first.lon, 0] if first else [0, 0, 0]
    wire = [dict(command=16, frame=MAV_FRAME_GLOBAL, param1=0, param2=0, param3=0, param4=0,
                 x=int(round(home[0] * 1e7)), y=int(round(home[1] * 1e7)),
                 z=float(home[2] if len(home) > 2 else 0), autocontinue=1)]
    for it in plan.items:
        wire.append(dict(command=it.command, frame=it.frame, param1=it.param1, param2=it.param2,
                         param3=it.param3, param4=it.param4, x=int(round(it.lat * 1e7)),
                         y=int(round(it.lon * 1e7)), z=float(it.alt), autocontinue=it.autocontinue))
    return wire


def mission_wire_to_items(wire: list[dict]) -> tuple[Optional[list[float]], list[MissionItem]]:
    home = None
    items: list[MissionItem] = []
    for i, w in enumerate(wire):
        lat, lon = w["x"] / 1e7, w["y"] / 1e7
        if i == 0:
            home = [lat, lon, w["z"]]
            continue
        items.append(MissionItem(command=w["command"], frame=w["frame"], param1=w["param1"], param2=w["param2"],
                                 param3=w["param3"], param4=w["param4"], lat=lat, lon=lon, alt=w["z"],
                                 autocontinue=w.get("autocontinue", 1)))
    return home, items


def fence_to_wire(fence: Fence) -> list[dict]:
    wire: list[dict] = []

    def item(cmd: int, p1: float, lat: float, lon: float) -> dict:
        return dict(command=cmd, frame=MAV_FRAME_GLOBAL, param1=p1, param2=0, param3=0, param4=0,
                    x=int(round(lat * 1e7)), y=int(round(lon * 1e7)), z=0.0, autocontinue=0)

    if fence.return_point:
        wire.append(item(FENCE_RETURN_POINT, 0, fence.return_point[0], fence.return_point[1]))
    if len(fence.inclusion) >= 3:
        for p in fence.inclusion:
            wire.append(item(FENCE_POLYGON_INCLUSION, len(fence.inclusion), p[0], p[1]))
    for zone in fence.exclusions:
        if len(zone.points) >= 3:
            for p in zone.points:
                wire.append(item(FENCE_POLYGON_EXCLUSION, len(zone.points), p[0], p[1]))
    if fence.circle:
        wire.append(item(FENCE_CIRCLE_INCLUSION, fence.circle.radius, fence.circle.lat, fence.circle.lon))
    return wire


def wire_to_fence(wire: list[dict]) -> Fence:
    fence = Fence()
    i = 0
    zone_n = 0
    while i < len(wire):
        w = wire[i]
        cmd = w["command"]
        lat, lon = w["x"] / 1e7, w["y"] / 1e7
        if cmd in (FENCE_POLYGON_INCLUSION, FENCE_POLYGON_EXCLUSION):
            n = max(1, int(w["param1"]))
            pts = [[x["x"] / 1e7, x["y"] / 1e7] for x in wire[i:i + n]]
            if cmd == FENCE_POLYGON_INCLUSION and not fence.inclusion:
                fence.inclusion = pts
            else:
                zone_n += 1
                fence.exclusions.append(Zone(name=f"Zone {zone_n}" if cmd == FENCE_POLYGON_EXCLUSION else "Inclusion",
                                             points=pts))
            i += n
            continue
        if cmd == FENCE_CIRCLE_INCLUSION:
            fence.circle = Circle(lat=lat, lon=lon, radius=w["param1"])
        elif cmd == FENCE_RETURN_POINT:
            fence.return_point = [lat, lon]
        i += 1
    return fence


def rally_to_wire(rally: list[RallyPoint]) -> list[dict]:
    return [dict(command=RALLY_POINT, frame=MAV_FRAME_GLOBAL_RELATIVE_ALT, param1=0, param2=0, param3=0, param4=0,
                 x=int(round(r.lat * 1e7)), y=int(round(r.lon * 1e7)), z=float(r.alt), autocontinue=0) for r in rally]


def wire_to_rally(wire: list[dict]) -> list[RallyPoint]:
    return [RallyPoint(lat=w["x"] / 1e7, lon=w["y"] / 1e7, alt=w["z"]) for w in wire if w["command"] == RALLY_POINT]


# ---------------------------------------------------------------------------
# Files: native JSON and QGC WPL 110 (.waypoints, Mission Planner compatible)
# ---------------------------------------------------------------------------
def to_waypoints_text(plan: Plan) -> str:
    lines = ["QGC WPL 110"]
    for seq, w in enumerate(plan_to_mission_wire(plan)):
        lines.append("\t".join(str(v) for v in [
            seq, 1 if seq == 0 else 0, w["frame"], w["command"],
            f"{w['param1']:.8f}", f"{w['param2']:.8f}", f"{w['param3']:.8f}", f"{w['param4']:.8f}",
            f"{w['x'] / 1e7:.8f}", f"{w['y'] / 1e7:.8f}", f"{w['z']:.6f}", w["autocontinue"]]))
    return "\n".join(lines) + "\n"


def from_waypoints_text(text: str, name: str = "imported") -> Plan:
    rows = [r for r in text.strip().splitlines() if r.strip()]
    if not rows or not rows[0].startswith("QGC WPL"):
        raise ValueError("Not a QGC WPL waypoint file")
    wire = []
    for r in rows[1:]:
        f = re.split(r"\s+", r.strip())
        if len(f) < 12:
            raise ValueError(f"Bad waypoint line: {r!r}")
        wire.append(dict(frame=int(f[2]), command=int(f[3]), param1=float(f[4]), param2=float(f[5]),
                         param3=float(f[6]), param4=float(f[7]), x=int(round(float(f[8]) * 1e7)),
                         y=int(round(float(f[9]) * 1e7)), z=float(f[10]), autocontinue=int(float(f[11]))))
    home, items = mission_wire_to_items(wire)
    if home and home[0] == 0 and home[1] == 0:
        home = None
    return Plan(name=name, home=home, items=items)


def parse_coordinates_text(text: str) -> list[list[float]]:
    """Parse organiser-supplied fence coordinates: one 'lat, lon' (or 'lat lon') pair per line.

    Also accepts degrees-minutes-seconds like 12°58'17.8"N 77°35'40.6"E.
    """
    pts: list[list[float]] = []
    dms = re.compile(r"(\d+)[°\s]+(\d+)['\s]+([\d.]+)\"?\s*([NSEW])", re.I)
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = dms.findall(line)
        if len(m) == 2:
            vals = []
            for d, mi, s, h in m:
                v = int(d) + int(mi) / 60 + float(s) / 3600
                vals.append(-v if h.upper() in "SW" else v)
            pts.append(vals)
            continue
        nums = re.findall(r"-?\d+(?:\.\d+)?", line)
        if len(nums) >= 2:
            lat, lon = float(nums[0]), float(nums[1])
            if not _valid_latlon(lat, lon):
                raise ValueError(f"Invalid coordinate: {line}")
            pts.append([lat, lon])
    return pts


def plan_to_json(plan: Plan) -> str:
    return json.dumps({"format": "aerothon-gcs-plan", "version": 1, "plan": plan.model_dump()}, indent=2)


def plan_from_json(text: str) -> Plan:
    data = json.loads(text)
    if isinstance(data, dict) and "plan" in data:
        data = data["plan"]
    return Plan.model_validate(data)


# ---------------------------------------------------------------------------
# Rulebook Mission 2 skeleton (SkyScan). A starting point to edit, not a solution.
# ---------------------------------------------------------------------------
def skyscan_template(home: list[float], heading_deg: float, corridor_start_m: float = 10.0,
                     corridor_length_m: float = 30.0, delivery_offset_m: float = 15.0,
                     qr_alt: float = 5.0, corridor_alt: float = 3.0, scan_alt: float = 10.0, drop_alt: float = 5.0,
                     payload_servo: int = 9, release_pwm: int = 1900) -> Plan:
    """Build an editable mission following the Mission 2 altitudes in section 4.2.4:
    take off to 5 m, move ~1 m and scan the start QR, descend to ~3 m through the corridor,
    climb to 10 m over the delivery zone, descend to 5 m to drop, climb to 10 m, return
    through the corridor and land. Positions are placeholders along `heading_deg` from home;
    move them to the surveyed field coordinates before flying."""
    lat0, lon0 = home[0], home[1]
    h = math.radians(heading_deg)

    def along(dist: float) -> tuple[float, float]:
        return geo.offset(lat0, lon0, dist * math.cos(h), dist * math.sin(h))

    qr = along(1.0)
    c_in = along(corridor_start_m)
    c_out = along(corridor_start_m + corridor_length_m)
    deliv = along(corridor_start_m + corridor_length_m + delivery_offset_m)
    items = [
        MissionItem(command=22, alt=qr_alt, label="Take off to QR scan altitude"),
        MissionItem(command=16, lat=qr[0], lon=qr[1], alt=qr_alt, param1=3, label="Move ~1 m, scan start QR"),
        MissionItem(command=16, lat=c_in[0], lon=c_in[1], alt=qr_alt, label="Corridor entrance (green banner)"),
        MissionItem(command=16, lat=c_in[0], lon=c_in[1], alt=corridor_alt, label="Descend to corridor altitude"),
        MissionItem(command=16, lat=c_out[0], lon=c_out[1], alt=corridor_alt, label="Corridor exit"),
        MissionItem(command=16, lat=deliv[0], lon=deliv[1], alt=scan_alt, param1=3, label="Delivery zone scan altitude"),
        MissionItem(command=16, lat=deliv[0], lon=deliv[1], alt=drop_alt, param1=2, label="Target QR (edit) at drop altitude"),
        MissionItem(command=183, param1=payload_servo, param2=release_pwm, label="Release payload (check servo/PWM)"),
        MissionItem(command=112, param1=2, label="Wait for release"),
        MissionItem(command=16, lat=deliv[0], lon=deliv[1], alt=scan_alt, label="Climb after delivery"),
        MissionItem(command=16, lat=c_out[0], lon=c_out[1], alt=scan_alt, label="Return lap: corridor end"),
        MissionItem(command=16, lat=c_out[0], lon=c_out[1], alt=corridor_alt, label="Descend into corridor"),
        MissionItem(command=16, lat=c_in[0], lon=c_in[1], alt=corridor_alt, label="Corridor entrance"),
        MissionItem(command=16, lat=lat0, lon=lon0, alt=qr_alt, label="Back to take-off point"),
        MissionItem(command=21, lat=lat0, lon=lon0, alt=0, label="Land at take-off point"),
    ]
    return Plan(name="skyscan-mission2", home=[lat0, lon0, 0], items=items, cruise_speed=3.0,
                notes="Generated from the AeroTHON 2026 Mission 2 profile. Placeholder geometry: "
                      "move every waypoint to surveyed field coordinates and confirm servo/PWM on the bench.")
