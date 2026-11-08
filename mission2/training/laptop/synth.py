"""Synthetic training images for ALL AeroTHON 2026 Track 1 field objects (rulebook dimensions).

Classes
  0 obstacle         Mission 2 corridor board 6 ft x 3.5 ft on short legs (box = board only)
  1 gate_ring        Air Gate, 4 ft diameter ring on 2 ft legs        (box = ring only)
  2 gate_semicircle  Semicircle arch gate, 3 ft wide x 4 ft high      (box = arch)
  3 gate_square      Open Tunnel 4x4 ft (1 ft deep) and rectangular air gates 4x4 / 4x5 ft on 1 ft legs
  4 gate_hexagon     Hexagon gate, 4 ft diagonal (2 ft sides) on 2 ft legs (box = hexagon only)
  5 qr               1 m QR boards on the ground seen from 2.5-12 m (gimbal down), with red zone,
                     bullseye mats and cones as distractors

Pinhole camera like the SIYI A8 mini (HFOV ~81 deg) at 960x540 (GCS relay size). Randomised:
pose/altitude/roll, distance 1-14 m, colours (blue foam, white fabric with red/blue checks, purple
branding), lighting, sun glare, shadows, blur, noise, JPEG, sky/grass/tarmac/indoor backgrounds,
distractors (cones, QR boards, banners, red zone, people-like posts). ~15 % images have no object.

    python training/synth.py --out data/synth --n 4000
"""
import argparse
import math
import os
import random

import cv2
import numpy as np

W, H = 960, 540
FT = 0.3048
NAMES = ["obstacle", "gate_ring", "gate_semicircle", "gate_square", "gate_hexagon", "qr"]


def rc(lo=0, hi=255):
    return tuple(int(random.uniform(lo, hi)) for _ in range(3))


def noise_img(h, w, base, var, scale):
    n = cv2.resize(np.random.rand(max(2, h // scale), max(2, w // scale)).astype(np.float32), (w, h),
                   interpolation=cv2.INTER_CUBIC)
    n = n + np.random.rand(h, w).astype(np.float32) * 0.3
    out = np.stack([base[c] + (n - 0.65) * var[c] for c in range(3)], -1)
    return np.clip(out, 0, 255).astype(np.uint8)


class Cam:
    def __init__(self, hfov_deg, alt, yaw, pitch, roll):
        self.f = (W / 2) / math.tan(math.radians(hfov_deg) / 2)
        self.pos = np.array([0.0, 0.0, alt])
        cy, sy, cp, sp, cr, sr = (math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch),
                                  math.cos(roll), math.sin(roll))
        self.R = (np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]]) @
                  np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]]) @
                  np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]]))

    def proj(self, pts):
        """world points (N,3) x fwd, y left, z up -> (N,2) pixels, depth (N,). None if behind."""
        b = (np.asarray(pts, float) - self.pos) @ self.R
        if np.any(b[:, 0] < 0.15):
            return None, None
        uv = np.stack([W / 2 - self.f * b[:, 1] / b[:, 0], H / 2 - self.f * b[:, 2] / b[:, 0]], 1)
        return uv, b[:, 0]


# ------------------------------------------------------------------ textures / colours
def gate_style():
    k = random.random()
    if k < 0.35:
        return ("solid", random.choice([(192, 112, 0), (200, 120, 20), (170, 90, 10), (210, 140, 40)]))  # blue BGR
    if k < 0.6:
        return ("checker", None)
    if k < 0.8:
        return ("solid", random.choice([(245, 245, 245), (230, 235, 240)]))
    return ("solid", rc(30, 250))


def fill_poly_tex(img, polys, style, shade):
    """polys: list of int32 contours (outer + holes, even-odd fill)."""
    mask = np.zeros(img.shape[:2], np.uint8)
    cv2.fillPoly(mask, polys, 255)          # fillPoly with several contours = even-odd -> holes stay empty
    if not mask.any():
        return mask
    x, y, w, h = cv2.boundingRect(mask)
    kind, col = style
    if kind == "checker":
        tex = np.full((h, w, 3), 245, np.uint8)
        sq = max(3, int(min(w, h) / random.uniform(8, 18)))
        c1 = random.choice([(40, 40, 210), (200, 80, 30), (150, 40, 150)])
        for yy in range(0, h, sq):
            for xx in range(0, w, sq):
                if ((xx // sq) + (yy // sq)) % 2 == 0 and random.random() < 0.8:
                    tex[yy:yy + sq, xx:xx + sq] = c1
    else:
        tex = np.full((h, w, 3), col, np.uint8)
    tex = np.clip(tex.astype(np.float32) * shade + np.random.normal(0, 5, tex.shape), 0, 255).astype(np.uint8)
    roi = img[y:y + h, x:x + w]
    m = mask[y:y + h, x:x + w] > 0
    roi[m] = tex[m]
    return mask


def board_tex():
    h, w = 366, 214
    t = np.full((h, w, 3), random.randint(215, 255), np.uint8)
    y = random.randint(25, 60)
    while y < h - 20:
        col = random.choice([(180, 90, 20), (200, 120, 0), (30, 30, 30), (40, 40, 200), rc(0, 200)])
        if random.random() < 0.6:
            cv2.putText(t, random.choice(["AEROTHON 2026", "AEROTHON", "SAEINDIA", "Branding", "Sponsors",
                                          "Logos", "2026", "SPONSOR"]),
                        (random.randint(5, 40), y), random.choice([0, 2, 3]), random.uniform(.45, .9), col,
                        random.randint(1, 3))
        else:
            x0 = random.randint(10, w - 80)
            cv2.rectangle(t, (x0, y - 20), (x0 + random.randint(40, 150), y + random.randint(0, 30)), col, -1)
        y += random.randint(35, 80)
    if random.random() < 0.7:
        cv2.rectangle(t, (4, 4), (w - 5, h - 5), rc(0, 120), random.randint(2, 8))
    return t


def warp_tex(img, cam, corners, tex, shade=1.0):
    uv, dep = cam.proj(corners)
    if uv is None or np.abs(uv).max() > 30000:
        return None
    th, tw = tex.shape[:2]
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [tw - 1, 0], [tw - 1, th - 1], [0, th - 1]]),
                                    np.float32(uv))
    warped = cv2.warpPerspective(tex, M, (W, H))
    mask = cv2.warpPerspective(np.full((th, tw), 255, np.uint8), M, (W, H), flags=cv2.INTER_NEAREST) > 0
    img[mask] = np.clip(warped[mask].astype(np.float32) * shade, 0, 255).astype(np.uint8)
    return mask


# ------------------------------------------------------------------ 3-D object outlines
def frame_points(kind, cx, cy, base_z, yaw, var):
    """Returns (outer, inner) loops of 3-D points for the gate frame, legs list, and class id."""
    th = random.uniform(0.07, 0.16)                  # frame band width (m)
    def place(local):      # local (u = horizontal across, v = up) -> world
        return [[cx - u * math.sin(yaw), cy + u * math.cos(yaw), base_z + v] for u, v in local]

    legs = []
    if kind == 1:          # ring 4 ft dia on 2 ft legs
        R = 4 * FT / 2 * var
        legh = 2 * FT * var
        n = 40
        outer = [(R * math.cos(t), legh + R + R * math.sin(t)) for t in np.linspace(0, 2 * math.pi, n, endpoint=False)]
        inner = [(x * (R - th) / R, legh + R + (y - legh - R) * (R - th) / R) for x, y in outer]
        legs = [(-R * 0.55, legh + R * 0.2), (R * 0.55, legh + R * 0.2)]
    elif kind == 2:        # semicircle arch 3 ft wide, 4 ft high (stretched arch on the ground)
        hw, ht = 3 * FT / 2 * var, 4 * FT * var
        n = 30
        ts = np.linspace(0, math.pi, n)
        outer = [(hw * math.cos(t), ht * math.sin(t) if t not in (0,) else 0) for t in ts]
        outer = [(hw, 0)] + [(hw * math.cos(t), (ht - hw) + hw * math.sin(t)) if True else 0 for t in ts] + [(-hw, 0)]
        inner = [(-hw + th, 0)] + [((hw - th) * math.cos(t), (ht - hw) + (hw - th) * math.sin(t))
                                   for t in reversed(ts)] + [(hw - th, 0)]
        outer = [(x, max(0.0, y)) for x, y in outer]
        inner = [(x, max(0.0, y)) for x, y in inner]
    elif kind == 3:        # square / rectangle
        w = 4 * FT * var
        h = random.choice([4 * FT, 4 * FT, 5 * FT]) * var
        legh = random.choice([0.0, 1 * FT]) * var
        outer = [(-w / 2 - th, legh), (w / 2 + th, legh), (w / 2 + th, legh + h + th), (-w / 2 - th, legh + h + th)]
        inner = [(-w / 2, legh + (th if legh > 0 else 0)), (w / 2, legh + (th if legh > 0 else 0)),
                 (w / 2, legh + h), (-w / 2, legh + h)]
        if legh == 0:      # open tunnel: no bottom bar -> inner opening reaches the ground
            inner = [(-w / 2, 0), (w / 2, 0), (w / 2, h), (-w / 2, h)]
        else:
            legs = [(-w / 2, legh), (w / 2, legh)]
    else:                  # hexagon 4 ft diagonal on 2 ft legs
        R = 4 * FT / 2 * var
        legh = 2 * FT * var
        outer = [(R * math.cos(a), legh + R + R * math.sin(a)) for a in np.radians(np.arange(0, 360, 60))]
        inner = [(x * (R - th) / R, legh + R + (y - legh - R) * (R - th) / R) for x, y in outer]
        legs = [(-R * 0.5, legh + R * 0.13), (R * 0.5, legh + R * 0.13)]
    leg3d = [place([(u, 0), (u, top)]) for u, top in legs]
    return place(outer), place(inner), leg3d


def draw_object(img, cam, obj):
    """Draws one object; returns (class, bbox) or None."""
    kind, cx, cy, yaw, var = obj["kind"], obj["x"], obj["y"], obj["yaw"], obj["var"]
    shade = random.uniform(0.6, 1.1)
    if kind == 0:
        bw, bh, leg = 3.5 * FT * var, 6 * FT * var, random.uniform(0.15, 0.45)
        dx, dy = math.sin(yaw) * bw / 2, math.cos(yaw) * bw / 2
        for side in (-0.35, 0.35):
            uv, _ = cam.proj([[cx + side * 2 * dx, cy - side * 2 * dy, 0], [cx + side * 2 * dx, cy - side * 2 * dy, leg]])
            if uv is not None:
                cv2.line(img, tuple(int(v) for v in uv[0]), tuple(int(v) for v in uv[1]), rc(20, 120), 2)
        corners = [[cx - dx, cy + dy, leg + bh], [cx + dx, cy - dy, leg + bh], [cx + dx, cy - dy, leg], [cx - dx, cy + dy, leg]]
        mask = warp_tex(img, cam, corners, board_tex(), shade)
    else:
        outer, inner, legs = frame_points(kind, cx, cy, 0.0, yaw, var)
        style = gate_style()
        for leg in legs:
            uv, dep = cam.proj(leg)
            if uv is not None:
                t = max(1, int(cam.f * 0.06 / dep.mean()))
                cv2.line(img, tuple(int(v) for v in uv[0]), tuple(int(v) for v in uv[1]), style[1] or (230, 230, 230), t)
        uo, _ = cam.proj(outer)
        ui, _ = cam.proj(inner)
        if uo is None or ui is None or np.abs(uo).max() > 30000:
            return None
        if kind == 3 and random.random() < 0.5:          # tunnel depth: draw back frame offset 1 ft
            back_o = [[p[0] + math.cos(yaw) * FT, p[1] + math.sin(yaw) * FT, p[2]] for p in outer]
            back_i = [[p[0] + math.cos(yaw) * FT, p[1] + math.sin(yaw) * FT, p[2]] for p in inner]
            bo, _ = cam.proj(back_o)
            bi, _ = cam.proj(back_i)
            if bo is not None and bi is not None:
                fill_poly_tex(img, [np.int32(bo), np.int32(bi)], style, shade * 0.8)
        mask = fill_poly_tex(img, [np.int32(uo), np.int32(ui)], style, shade) > 0
    if mask is None or not mask.any():
        return None
    return mask


# ------------------------------------------------------------------ scene
def scene(args):
    cam = Cam(random.uniform(74, 88), random.uniform(0.8, 3.5), math.radians(random.uniform(-25, 25)),
              math.radians(random.uniform(-15, 10)), math.radians(random.uniform(-10, 10)))
    img = np.zeros((H, W, 3), np.uint8)
    # sky
    if random.random() < 0.85:
        top = np.array([random.uniform(170, 245), random.uniform(120, 200), random.uniform(50, 130)])
        bot = np.array(rc(190, 255), float)
    else:                                             # indoor / overcast
        top = bot = np.array(rc(90, 200), float)
    img[:] = (top + (bot - top) * np.linspace(0, 1, H)[:, None, None]).astype(np.uint8)
    if random.random() < 0.5:
        cl = noise_img(H, W, (235, 235, 235), (70, 70, 70), 64)
        a = (cv2.cvtColor(cl, cv2.COLOR_BGR2GRAY) > random.randint(205, 235)).astype(np.float32)[..., None] * 0.7
        img = (img * (1 - a) + cl * a).astype(np.uint8)
    # ground: everything below the projected horizon
    yaw_w = math.atan2(cam.R[1, 0], cam.R[0, 0])
    hz, _ = cam.proj([[math.cos(yaw_w) * 400 + s * -math.sin(yaw_w), math.sin(yaw_w) * 400 + s * math.cos(yaw_w), 0]
                      for s in (-1000, 1000)])
    gk = random.random()
    gbase = ((random.uniform(40, 80), random.uniform(110, 170), random.uniform(60, 110)) if gk < 0.6 else
             (random.uniform(60, 100), random.uniform(120, 160), random.uniform(130, 170)) if gk < 0.8 else
             (random.uniform(80, 140),) * 3)
    ground = noise_img(H, W, gbase, (35, 55, 45), random.choice([8, 16, 32]))
    if hz is not None:
        yy, xx = np.mgrid[0:H, 0:W]
        (x0, y0), (x1, y1) = hz
        below = (yy - y0) * (x1 - x0) - (xx - x0) * (y1 - y0) > 0
        if x1 < x0:
            below = ~below
        if random.random() < 0.7:                    # tree/building line on the horizon
            for xc in range(0, W, random.randint(5, 14)):
                t = (xc - x0) / (x1 - x0 + 1e-9)
                yh = int(y0 + t * (y1 - y0))
                cv2.rectangle(img, (xc, yh - random.randint(3, 35)), (xc + 14, yh + 1), rc(20, 90), -1)
        img[below] = ground[below]
    # corridor walls (Mission 2 look) sometimes
    walls = random.random() < 0.4
    half, dl = 11.5 * FT / 2, random.uniform(-0.9, 0.9)
    if walls:
        half, dl = 11.5 * FT / 2, random.uniform(-0.9, 0.9)
        x0w = random.uniform(0.3, 1.5)                 # walls must start in front of the camera
        v = random.randint(200, 250)
        wt = noise_img(128, 256, (v, v, v), (12, 12, 12), 32)
        for side in (+1, -1):
            yw = side * half - dl
            warp_tex(img, cam, [[x0w + 12, yw, 2.44], [x0w, yw, 2.44], [x0w, yw, 0], [x0w + 12, yw, 0]], wt,
                     random.uniform(.75, 1.05))
    # distractors
    for _ in range(random.randint(0, 4)):
        d, y = random.uniform(1.5, 15), random.uniform(-5, 5)
        k = random.random()
        if k < 0.3:      # cone
            uv, _ = cam.proj([[d, y, 0], [d, y, 0.45]])
            if uv is not None:
                r = max(2, int(abs(uv[0, 1] - uv[1, 1]) * 0.35))
                cv2.fillPoly(img, [np.int32([[uv[0, 0] - r, uv[0, 1]], [uv[0, 0] + r, uv[0, 1]], uv[1]])],
                             random.choice([(0, 120, 255), (0, 200, 255), (40, 40, 220)]))
        elif k < 0.5:    # QR board on ground
            q = cv2.cvtColor(cv2.resize(np.random.choice([0, 255], (25, 25)).astype(np.uint8), (200, 200),
                                        interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR)
            warp_tex(img, cam, [[d + 1, y + .5, .01], [d + 1, y - .5, .01], [d, y - .5, .01], [d, y + .5, .01]], q)
        elif k < 0.7:    # banner / red zone mat
            col = random.choice([(64, 177, 0), (255, 0, 0), (0, 0, 255)])
            z = random.choice([0.01, 2.4])
            hgt = 0.45 if z > 1 else 0.01
            pts = ([[d, y + 1.7, z + .45], [d, y - 1.7, z + .45], [d, y - 1.7, z], [d, y + 1.7, z]] if z > 1 else
                   [[d + 1.5, y + 1.5, .01], [d + 1.5, y - 1.5, .01], [d, y - 1.5, .01], [d, y + 1.5, .01]])
            warp_tex(img, cam, pts, np.full((40, 400, 3), col, np.uint8))
        else:            # person-like post / pole
            uv, dep = cam.proj([[d, y, 0], [d, y, random.uniform(1.4, 1.8)]])
            if uv is not None:
                cv2.line(img, tuple(int(v) for v in uv[0]), tuple(int(v) for v in uv[1]), rc(10, 200),
                         max(2, int(cam.f * 0.35 / dep.mean())))

    # objects
    objs = []
    if random.random() > args.neg:
        n = random.choice([1, 1, 1, 2, 2, 3])
        d = random.uniform(1.2, 6.0)
        for _ in range(n):
            kind = random.choices(range(5), weights=[0.3, 0.175, 0.175, 0.175, 0.175])[0]
            ylat = (random.uniform(-half + 0.6, half - 0.6) - dl) if walls else random.uniform(-3, 3)
            if walls:
                kind = 0 if random.random() < 0.7 else kind      # corridors mostly hold boards
            objs.append({"kind": kind, "x": d, "y": ylat,
                         "yaw": math.radians(random.uniform(-35, 35)), "var": random.uniform(0.93, 1.07)})
            d += random.uniform(1.0, 5.0)
    # painter's order far -> near; an id map records which object owns each pixel at the end,
    # so an object hidden behind a nearer one is labelled by what is really visible (or dropped)
    idmap = np.full((H, W), -1, np.int16)
    drawn = {}
    objs = sorted(objs, key=lambda o: -o["x"])
    for i, o in enumerate(objs):
        m = draw_object(img, cam, o)
        if m is not None:
            idmap[m] = i
            drawn[i] = int(m.sum())
    labels = []
    for i, total in drawn.items():
        vis = idmap == i
        n = int(vis.sum())
        if n < 120 or n < 0.45 * total:
            continue
        ys, xs = np.where(vis)
        x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
        if (x1 - x0) < 8 or (y1 - y0) < 8:
            continue
        labels.append((objs[i]["kind"], ((x0 + x1) / 2 / W, (y0 + y1) / 2 / H, (x1 - x0 + 1) / W, (y1 - y0 + 1) / H)))

    # photometric
    f = img.astype(np.float32) * random.uniform(0.55, 1.35) + random.uniform(-35, 35)
    f *= np.array([random.uniform(0.88, 1.12) for _ in range(3)])
    if random.random() < 0.3:
        gx, gy = random.randint(0, W), random.randint(0, H // 2)
        yy, xx = np.mgrid[0:H, 0:W]
        f += (np.exp(-((xx - gx) ** 2 + (yy - gy) ** 2) / (2 * random.uniform(80, 300) ** 2)) * random.uniform(60, 160))[..., None]
    if random.random() < 0.3:
        x0 = random.randint(0, W)
        f[:, x0:x0 + random.randint(100, 400)] *= random.uniform(0.5, 0.8)
    f += np.random.normal(0, random.uniform(1, 7), f.shape)
    img = np.clip(f, 0, 255).astype(np.uint8)
    if random.random() < 0.4:
        k = random.choice([3, 5, 7, 9])
        ker = np.zeros((k, k), np.float32)
        ker[k // 2, :] = 1.0 / k
        img = cv2.filter2D(img, -1, ker if random.random() < .5 else ker.T)
    img = cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, random.randint(45, 95)])[1], 1)
    return img, labels


# ------------------------------------------------------------------ top-down QR scenes (Mission 2 search)
def organiser_code(n=None):
    """AeroTHON organiser style (rulebook SAMPLE): 3 finder squares, random modules, big empty
    frame in the centre, NO white border, black (sometimes coloured) on white."""
    n = n or random.choice([25, 29, 33, 37])
    g = (np.random.rand(n, n) < random.uniform(0.35, 0.5))
    def finder(r, c):
        g[r:r + 8, c:c + 8] = False
        g[r:r + 7, c:c + 7] = True
        g[r + 1:r + 6, c + 1:c + 6] = False
        g[r + 2:r + 5, c + 2:c + 5] = True
    g[:8, :8] = g[:8, -8:] = g[-8:, :8] = False
    finder(0, 0); finder(0, n - 7); finder(n - 7, 0)
    g[:7, :7] = g[:7, :7]
    r0, r1, c0, c1 = int(n * .32), int(n * .68), int(n * .22), int(n * .78)
    g[r0:r1, c0:c1] = False                               # empty centre frame
    g[r0, c0:c1] = g[r1 - 1, c0:c1] = True
    g[r0:r1, c0] = g[r0:r1, c1 - 1] = True
    if random.random() < 0.5:                             # big dark block near the free corner (like the sample)
        k = random.randint(3, 6)
        g[n - k - 1:n - 1, n - k - 1:n - 1] = True
    px = 420 // n
    img = cv2.resize((~g).astype(np.uint8) * 255, (n * px, n * px), interpolation=cv2.INTER_NEAREST)
    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if random.random() < 0.25:
        img[img[..., 0] < 128] = random.choice([(128, 0, 128), (0, 120, 255), (200, 80, 0), (160, 160, 0)])
    if random.random() < 0.4:                             # 'SAMPLE'-like text in the frame sometimes
        cv2.putText(img, random.choice(["SAMPLE", "Q", "AT26", ""]), (int(c0 * px + 10), int((r0 + r1) / 2 * px)),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (30, 30, 30), 3)
    return img


def qr_board():
    """60 %: organiser-style code (no border). 40 %: a real QR code (random payload), with or without border."""
    if random.random() < 0.6:
        return organiser_code()
    enc = cv2.QRCodeEncoder.create()
    txt = random.choice(["", "TEAM", "AT2026", "IGNITE", "SKYSCAN", "ZONE"]) + str(random.randint(0, 10 ** random.randint(1, 30)))
    q = enc.encode(txt)
    if random.random() < 0.6:
        q = q[2:-2, 2:-2]                                 # no quiet zone ("no white borders")
    q = cv2.resize(q, (400, 400), interpolation=cv2.INTER_NEAREST)
    board = cv2.cvtColor(q, cv2.COLOR_GRAY2BGR)
    if random.random() < 0.3:                       # printed on coloured / off-white sheet
        board = np.clip(board.astype(np.float32) * np.array([random.uniform(.8, 1), random.uniform(.8, 1),
                                                              random.uniform(.8, 1)]), 0, 255).astype(np.uint8)
    return board


def topdown_scene(args):
    alt = random.uniform(2.5, 12.0)
    cam = Cam(random.uniform(74, 88), alt, math.radians(random.uniform(-180, 180)),
              math.radians(random.uniform(78, 98)), math.radians(random.uniform(-7, 7)))   # +90 = looking straight down
    # ground fills the view
    gk = random.random()
    gbase = ((random.uniform(40, 80), random.uniform(110, 170), random.uniform(60, 110)) if gk < 0.6 else
             (random.uniform(60, 100), random.uniform(120, 160), random.uniform(130, 170)) if gk < 0.8 else
             (random.uniform(80, 140),) * 3)
    img = noise_img(H, W, gbase, (35, 55, 45), random.choice([6, 12, 24]))
    # ground footprint of the view (approx) for placing things
    half = alt * math.tan(math.radians(45))
    def ground_quad(cx, cy, size, rot):
        c, s_ = math.cos(rot) * size / 2, math.sin(rot) * size / 2
        return [[cx + c - s_, cy + s_ + c, 0.01], [cx - c - s_, cy - s_ + c, 0.01],
                [cx - c + s_, cy - s_ - c, 0.01], [cx + c + s_, cy + s_ - c, 0.01]]
    # red zone (10 ft, white border) and bullseye mats sometimes
    if random.random() < 0.35:
        rz = np.full((110, 110, 3), (255, 255, 255), np.uint8)
        rz[4:106, 4:106] = (0, 0, 255)
        warp_tex(img, cam, ground_quad(random.uniform(-half, half), random.uniform(-half, half), 3.05,
                                       random.uniform(0, 3.2)), rz)
    for _ in range(random.randint(0, 2)):          # bullseye targets 1 m
        b = np.full((200, 200, 3), 255, np.uint8)
        for r, col in ((100, (0, 0, 230)), (75, (255, 255, 255)), (50, (0, 0, 230)), (25, (255, 255, 255)), (10, (0, 0, 230))):
            cv2.circle(b, (100, 100), r, col, -1)
        warp_tex(img, cam, ground_quad(random.uniform(-half, half), random.uniform(-half, half), 1.0, 0), b)
    for _ in range(random.randint(0, 6)):          # cones / clutter
        uv, _ = cam.proj([[random.uniform(-half, half), random.uniform(-half, half), 0.0]])
        if uv is not None and 0 <= uv[0, 0] < W and 0 <= uv[0, 1] < H:
            r = max(2, int(cam.f * 0.15 / alt))
            cv2.circle(img, (int(uv[0, 0]), int(uv[0, 1])), r, random.choice([(0, 120, 255), (0, 200, 255), (200, 50, 50),
                                                                             (40, 40, 220), (200, 0, 200)]), -1)
    labels = []
    idmap = np.full((H, W), -1, np.int16)
    n = 0 if random.random() < args.neg else random.randint(1, 6)
    placed = []
    for i in range(n):
        for _ in range(20):
            cx, cy = random.uniform(-half * 1.1, half * 1.1), random.uniform(-half * 0.7, half * 0.7)
            if all(math.hypot(cx - a, cy - b) > 2.0 for a, b in placed):
                break
        placed.append((cx, cy))
        size = random.uniform(0.95, 1.05)                         # 1 m x 1 m print
        m = warp_tex(img, cam, ground_quad(cx, cy, size, random.uniform(0, 2 * math.pi)), qr_board(),
                     random.uniform(0.7, 1.1))
        if m is not None:
            idmap[m] = i
    for i in range(n):
        vis = idmap == i
        if vis.sum() < 60:
            continue
        ys, xs = np.where(vis)
        x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
        if (x1 - x0) < 6 or (y1 - y0) < 6 or x0 <= 0 and x1 >= W - 1:
            continue
        labels.append((5, ((x0 + x1) / 2 / W, (y0 + y1) / 2 / H, (x1 - x0 + 1) / W, (y1 - y0 + 1) / H)))
    return img, labels


def photometric(img):
    f = img.astype(np.float32) * random.uniform(0.6, 1.3) + random.uniform(-30, 30)
    f *= np.array([random.uniform(0.9, 1.1) for _ in range(3)])
    if random.random() < 0.3:
        x0 = random.randint(0, W)
        f[:, x0:x0 + random.randint(100, 400)] *= random.uniform(0.55, 0.85)
    f += np.random.normal(0, random.uniform(1, 6), f.shape)
    img = np.clip(f, 0, 255).astype(np.uint8)
    if random.random() < 0.35:
        k = random.choice([3, 5, 7])
        ker = np.zeros((k, k), np.float32)
        ker[k // 2, :] = 1.0 / k
        img = cv2.filter2D(img, -1, ker if random.random() < .5 else ker.T)
    return cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, random.randint(50, 95)])[1], 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/synth")
    ap.add_argument("--n", type=int, default=4000)
    ap.add_argument("--neg", type=float, default=0.15)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--topdown", type=float, default=0.3, help="fraction of top-down QR search images")
    args = ap.parse_args()
    random.seed(args.seed)
    np.random.seed(args.seed)
    for sp in ("train", "val", "test"):
        os.makedirs(f"{args.out}/images/{sp}", exist_ok=True)
        os.makedirs(f"{args.out}/labels/{sp}", exist_ok=True)
    counts = [0] * len(NAMES)
    for i in range(args.n):
        r = i / args.n
        sp = "train" if r < 0.8 else "val" if r < 0.95 else "test"
        if random.random() < args.topdown:
            img, labels = topdown_scene(args)
            img = photometric(img)
        else:
            img, labels = scene(args)
        cv2.imwrite(f"{args.out}/images/{sp}/s{args.seed}_{i:05d}.jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        with open(f"{args.out}/labels/{sp}/s{args.seed}_{i:05d}.txt", "w") as fh:
            for k, b in labels:
                fh.write("%d %.6f %.6f %.6f %.6f\n" % ((k,) + b))
                counts[k] += 1
        if i % 500 == 0:
            print(f"{i}/{args.n}", dict(zip(NAMES, counts)), flush=True)
    with open(f"{args.out}/data.yaml", "w") as fh:
        fh.write(f"path: {os.path.abspath(args.out)}\ntrain: images/train\nval: images/val\ntest: images/test\nnames:\n")
        for i, n in enumerate(NAMES):
            fh.write(f"  {i}: {n}\n")
    print("done:", args.n, "images", dict(zip(NAMES, counts)))


if __name__ == "__main__":
    main()
