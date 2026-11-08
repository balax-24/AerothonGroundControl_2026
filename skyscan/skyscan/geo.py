"""Flat-earth geometry helpers. All local positions are (north, east) metres."""
import heapq
import math

R_EARTH = 6378137.0


def ne_from_latlon(lat0, lon0, lat, lon):
    n = math.radians(lat - lat0) * R_EARTH
    e = math.radians(lon - lon0) * R_EARTH * math.cos(math.radians(lat0))
    return n, e


def latlon_from_ne(lat0, lon0, n, e):
    lat = lat0 + math.degrees(n / R_EARTH)
    lon = lon0 + math.degrees(e / (R_EARTH * math.cos(math.radians(lat0))))
    return lat, lon


def resolve_point(spec, home_lat, home_lon):
    """Config point {ne:[n,e]} or {latlon:[lat,lon]} -> local (n, e)."""
    if spec is None:
        return None
    if "ne" in spec:
        return float(spec["ne"][0]), float(spec["ne"][1])
    if "latlon" in spec:
        return ne_from_latlon(home_lat, home_lon, float(spec["latlon"][0]), float(spec["latlon"][1]))
    raise ValueError(f"point needs 'ne' or 'latlon': {spec}")


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def bearing(a, b):
    """Heading in radians (0 = north, clockwise) from a to b."""
    return math.atan2(b[1] - a[1], b[0] - a[0])


def wrap_pi(a):
    while a > math.pi:
        a -= 2 * math.pi
    while a < -math.pi:
        a += 2 * math.pi
    return a


def body_to_ne(fwd, right, yaw):
    return (fwd * math.cos(yaw) - right * math.sin(yaw),
            fwd * math.sin(yaw) + right * math.cos(yaw))


def ne_to_body(dn, de, yaw):
    """Returns (forward, left)."""
    fwd = dn * math.cos(yaw) + de * math.sin(yaw)
    right = -dn * math.sin(yaw) + de * math.cos(yaw)
    return fwd, -right


def point_in_poly(p, poly):
    x, y = p
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y):
            x_cross = (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi
            if x < x_cross:
                inside = not inside
        j = i
    return inside


def dist_point_segment(p, a, b):
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def dist_point_poly(p, poly):
    """0 inside, else distance to the nearest edge."""
    if point_in_poly(p, poly):
        return 0.0
    return min(dist_point_segment(p, poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly)))


def convex_hull(points):
    pts = sorted(set((round(x, 3), round(y, 3)) for x, y in points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def shrink_poly(poly, inset):
    """Pull each vertex toward the centroid by `inset` metres (good enough for convex zones)."""
    cn = sum(p[0] for p in poly) / len(poly)
    ce = sum(p[1] for p in poly) / len(poly)
    out = []
    for n, e in poly:
        d = math.hypot(n - cn, e - ce)
        k = max(0.0, (d - inset) / d) if d > 0 else 0.0
        out.append((cn + (n - cn) * k, ce + (e - ce) * k))
    return out


def clip_halfplane(poly, origin, heading):
    """Keep the part of the polygon lying ahead of `origin` along `heading` (Sutherland–Hodgman)."""
    c, s = math.cos(heading), math.sin(heading)
    ahead = lambda p: (p[0] - origin[0]) * c + (p[1] - origin[1]) * s
    out = []
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        da, db = ahead(a), ahead(b)
        if da >= 0:
            out.append(a)
        if (da >= 0) != (db >= 0):
            t = da / (da - db)
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def lawnmower(poly, spacing, inset, start_near):
    """Back-and-forth lanes parallel to the polygon's longest edge."""
    best = max(range(len(poly)), key=lambda i: dist(poly[i], poly[(i + 1) % len(poly)]))
    th = bearing(poly[best], poly[(best + 1) % len(poly)])
    c, s = math.cos(th), math.sin(th)
    to_uv = lambda p: (p[0] * c + p[1] * s, -p[0] * s + p[1] * c)
    to_ne = lambda u, v: (u * c - v * s, u * s + v * c)
    uv = [to_uv(p) for p in poly]
    vmin, vmax = min(p[1] for p in uv) + inset, max(p[1] for p in uv) - inset
    lanes_v = []
    v = vmin
    while v <= vmax + 1e-6:
        lanes_v.append(v)
        v += spacing
    if lanes_v and vmax - lanes_v[-1] > spacing * 0.35:
        lanes_v.append(vmax)
    lanes = []
    for v in lanes_v:
        us = []
        for i in range(len(uv)):
            (u1, v1), (u2, v2) = uv[i], uv[(i + 1) % len(uv)]
            if (v1 - v) * (v2 - v) <= 0 and v1 != v2:
                us.append(u1 + (u2 - u1) * (v - v1) / (v2 - v1))
        if len(us) >= 2:
            a, b = min(us) + inset, max(us) - inset
            if b > a:
                lanes.append((to_ne(a, v), to_ne(b, v)))
    # four possible orderings; take the one starting nearest to us
    options = []
    for rev_lanes in (False, True):
        seq = lanes[::-1] if rev_lanes else lanes[:]
        for flip_first in (False, True):
            pts = []
            for k, (a, b) in enumerate(seq):
                fwd = (k % 2 == 0) != flip_first
                pts += [a, b] if fwd else [b, a]
            if pts:
                options.append(pts)
    if not options:
        return []
    return min(options, key=lambda pts: dist(pts[0], start_near))


class NoGo:
    def __init__(self, poly, margin):
        self.poly = poly
        self.margin = margin

    def violates(self, p, extra=0.0):
        return dist_point_poly(p, self.poly) < self.margin + extra


def segment_clear(a, b, zones, step=0.4, extra=0.0, skip_start=1.0):
    """True if the segment keeps out of every zone's margin (the first metre is ignored so a
    drone that is already close to a margin can still plan its way out)."""
    L = dist(a, b)
    n = max(1, int(L / step))
    for i in range(n + 1):
        t = i / n
        if t * L < skip_start:
            continue
        p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        if any(z.violates(p, extra) for z in zones):
            return False
    return True


def plan_around(a, b, zones, bounds=None):
    """Shortest path a->b that keeps clear of all no-go zones (visibility graph)."""
    if segment_clear(a, b, zones):
        return [b]
    nodes = [a, b]
    for z in zones:
        pad = z.margin + 0.8
        ns = [p[0] for p in z.poly]
        es = [p[1] for p in z.poly]
        for n in (min(ns) - pad, max(ns) + pad):
            for e in (min(es) - pad, max(es) + pad):
                q = (n, e)
                if bounds is None or point_in_poly(q, bounds):
                    nodes.append(q)
    N = len(nodes)
    best = {0: 0.0}
    prev = {}
    pq = [(0.0, 0)]
    while pq:
        d0, i = heapq.heappop(pq)
        if i == 1:
            break
        if d0 > best.get(i, 1e18):
            continue
        for j in range(N):
            if j == i or not segment_clear(nodes[i], nodes[j], zones):
                continue
            nd = d0 + dist(nodes[i], nodes[j])
            if nd < best.get(j, 1e18):
                best[j] = nd
                prev[j] = i
                heapq.heappush(pq, (nd, j))
    if 1 not in prev:
        return None
    path, k = [], 1
    while k != 0:
        path.append(nodes[k])
        k = prev[k]
    return path[::-1]
