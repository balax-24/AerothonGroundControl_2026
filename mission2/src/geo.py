"""Geofence, red-zone avoidance routing and search pattern. Rect = (n_min, e_min, n_max, e_max) metres."""
import math


def inflate(r, m):
    return (r[0] - m, r[1] - m, r[2] + m, r[3] + m)


def inside(p, r):
    return r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3]


def seg_hits_rect(p, q, r):
    """Liang-Barsky segment/rectangle intersection."""
    t0, t1 = 0.0, 1.0
    dn, de = q[0] - p[0], q[1] - p[1]
    for pk, qk in ((-dn, p[0] - r[0]), (dn, r[2] - p[0]), (-de, p[1] - r[1]), (de, r[3] - p[1])):
        if pk == 0:
            if qk < 0:
                return False
        else:
            t = qk / pk
            if pk < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return False
    return True


def _len(path):
    return sum(math.dist(a, b) for a, b in zip(path, path[1:]))


def route(p, q, nofly, margin):
    """Waypoints from p to q (excluding p) that never enter nofly inflated by margin."""
    if nofly is None:
        return [q]
    keep = inflate(nofly, margin)
    if inside(q, keep):
        raise ValueError(f"Target {q} is inside the red-zone keep-out")
    if not seg_hits_rect(p, q, keep):
        return [q]
    c = inflate(nofly, margin * 1.5)       # corners slightly outside keep-out
    corners = [(c[0], c[1]), (c[0], c[3]), (c[2], c[3]), (c[2], c[1])]  # ring order
    best = None
    for i, a in enumerate(corners):
        for path in ([p, a, q], [p, a, corners[(i + 1) % 4], q], [p, a, corners[(i - 1) % 4], q]):
            if all(not seg_hits_rect(u, v, keep) for u, v in zip(path, path[1:])):
                if best is None or _len(path) < _len(best):
                    best = path
    if best is None:
        raise ValueError("No safe route around red zone")
    return best[1:]


def lawnmower(area, spacing, nofly, margin):
    """Lanes along north inside area, lanes clipped out of the red-zone keep-out."""
    keep = inflate(nofly, margin) if nofly else None
    segs = []
    e = area[1] + spacing / 2
    flip = False
    while e <= area[3] - spacing / 2 + 1e-6:
        a, b = (area[0] + 1.0, e), (area[2] - 1.0, e)
        if keep and keep[1] <= e <= keep[3]:
            parts = []
            if keep[0] - 0.5 > a[0]:
                parts.append((a, (keep[0] - 0.5, e)))
            if keep[2] + 0.5 < b[0]:
                parts.append(((keep[2] + 0.5, e), b))
        else:
            parts = [(a, b)]
        if flip:
            parts = [(y, x) for x, y in reversed(parts)]
        segs.extend(parts)
        flip = not flip
        e += spacing
    pts = []
    for s in segs:
        pts.extend(s)
    return pts
