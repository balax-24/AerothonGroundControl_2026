"""Small geodesy helpers (flat-earth approximation, fine for a competition field)."""
from __future__ import annotations

import math
from typing import Iterable, Sequence

EARTH_R = 6371008.8


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(a))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def offset(lat: float, lon: float, north_m: float, east_m: float) -> tuple[float, float]:
    dlat = north_m / EARTH_R
    dlon = east_m / (EARTH_R * math.cos(math.radians(lat)))
    return lat + math.degrees(dlat), lon + math.degrees(dlon)


def _to_xy(lat0: float, lon0: float, lat: float, lon: float) -> tuple[float, float]:
    x = math.radians(lon - lon0) * EARTH_R * math.cos(math.radians(lat0))
    y = math.radians(lat - lat0) * EARTH_R
    return x, y


def point_in_polygon(lat: float, lon: float, poly: Sequence[Sequence[float]]) -> bool:
    """Ray casting. poly is a list of [lat, lon] vertices (not closed)."""
    inside = False
    n = len(poly)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        yi, xi = poly[i][0], poly[i][1]
        yj, xj = poly[j][0], poly[j][1]
        if (yi > lat) != (yj > lat):
            x_cross = (xj - xi) * (lat - yi) / (yj - yi) + xi
            if lon < x_cross:
                inside = not inside
        j = i
    return inside


def distance_to_polygon_edge_m(lat: float, lon: float, poly: Sequence[Sequence[float]]) -> float | None:
    if len(poly) < 2:
        return None
    best = math.inf
    pts = [_to_xy(lat, lon, p[0], p[1]) for p in poly]
    for i in range(len(pts)):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % len(pts)]
        dx, dy = bx - ax, by - ay
        seg = dx * dx + dy * dy
        t = 0.0 if seg == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / seg))
        px, py = ax + t * dx, ay + t * dy
        best = min(best, math.hypot(px, py))
    return best


def path_length_m(points: Iterable[Sequence[float]]) -> float:
    total = 0.0
    prev = None
    for p in points:
        if prev is not None:
            total += haversine_m(prev[0], prev[1], p[0], p[1])
        prev = p
    return total


def segment_crosses_polygon(a: Sequence[float], b: Sequence[float], poly: Sequence[Sequence[float]], samples: int = 40) -> bool:
    """Coarse check: does the straight leg a->b pass through the polygon?"""
    for i in range(samples + 1):
        t = i / samples
        lat = a[0] + (b[0] - a[0]) * t
        lon = a[1] + (b[1] - a[1]) * t
        if point_in_polygon(lat, lon, poly):
            return True
    return False


def evaluate_position(lat: float | None, lon: float | None, fence: dict | None) -> dict:
    """Where is the vehicle relative to the geofence and the restricted (red) zones?"""
    out = {"inside_exclusion": None, "near_exclusion_m": None, "outside_fence": False, "fence_margin_m": None}
    if lat is None or lon is None or not fence:
        return out
    inclusion = fence.get("inclusion") or []
    if len(inclusion) >= 3:
        inside = point_in_polygon(lat, lon, inclusion)
        out["outside_fence"] = not inside
        out["fence_margin_m"] = round(distance_to_polygon_edge_m(lat, lon, inclusion) or 0.0, 1) if inside else 0.0
    circle = fence.get("circle")
    if circle and circle.get("radius"):
        d = haversine_m(lat, lon, circle["lat"], circle["lon"])
        if d > circle["radius"]:
            out["outside_fence"] = True
        margin = max(0.0, circle["radius"] - d)
        out["fence_margin_m"] = round(margin if out["fence_margin_m"] is None else min(margin, out["fence_margin_m"]), 1)
    nearest = None
    for zone in fence.get("exclusions") or []:
        pts = zone.get("points") or []
        if len(pts) < 3:
            continue
        if point_in_polygon(lat, lon, pts):
            out["inside_exclusion"] = zone.get("name") or "red zone"
        d = distance_to_polygon_edge_m(lat, lon, pts)
        if d is not None and (nearest is None or d < nearest):
            nearest = d
    out["near_exclusion_m"] = None if nearest is None else round(nearest, 1)
    return out
