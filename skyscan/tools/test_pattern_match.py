"""Stress test of the pattern-code matcher (skyscan/pattern.py) on the organisers' style of code.

    python tools/test_pattern_match.py [sample.png] [--views 20] [--save out_dir]

Codes: the organisers' SAMPLE (handout slide 10) plus look-alikes in the same style (thin-ring
finders, sparse blocks, blank centre box, solid corner block). Each is rendered on grass at
random rotation, size, tilt, blur, noise, lighting and JPEG quality, like camera frames from
5-10 m. Prints detection rate, same-code and different-code similarity, and the threshold gap.
"""
import argparse
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from skyscan import pattern, vision  # noqa: E402

R = 600                                   # code master image size (px)


def lookalike(seed):
    return pattern.demo_code(seed, R)


def load_sample(path):
    s = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    if s is None:
        return None
    # crop to the code itself (the slide adds a frame and drop shadow)
    _, bw = cv2.threshold(s, 200, 255, cv2.THRESH_BINARY_INV)
    ys, xs = np.nonzero(bw[30:-30, 30:-30])
    y0, y1, x0, x1 = ys.min() + 30, ys.max() + 30, xs.min() + 30, xs.max() + 30
    return cv2.resize(s[y0:y1 + 1, x0:x1 + 1], (R, R), interpolation=cv2.INTER_AREA)


def grass(h, w, rng):
    base = np.zeros((h, w, 3), np.float32)
    base[:] = rng.uniform([40, 110, 50], [90, 180, 110])
    noise = cv2.GaussianBlur(rng.normal(0, 25, (h, w)).astype(np.float32), (0, 0), 2)
    base += noise[..., None] * np.array([0.6, 1.0, 0.6], np.float32)
    return base


HARD = False


def render(code, rng, side_px=None, frame=(720, 1280)):
    h, w = frame
    side = side_px or (rng.uniform(70, 130) if HARD else rng.uniform(95, 260))   # 1 m code from 13 ... 5 m
    ang = rng.uniform(0, 2 * np.pi)
    cx, cy = rng.uniform(0.3, 0.7) * w, rng.uniform(0.3, 0.7) * h
    sq = np.float32([[0, 0], [R, 0], [R, R], [0, R]])
    corners = np.float32([[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]]) * side
    rot = np.float32([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
    dst = corners @ rot.T + [cx, cy]
    dst += rng.normal(0, 0.025 * side, dst.shape)          # tilt / perspective
    H = cv2.getPerspectiveTransform(sq, dst.astype(np.float32))
    img = grass(h, w, rng)
    warped = cv2.warpPerspective(cv2.cvtColor(code, cv2.COLOR_GRAY2BGR).astype(np.float32), H, (w, h), flags=cv2.INTER_AREA)
    mask = cv2.warpPerspective(np.ones((R, R), np.float32), H, (w, h))[..., None]
    img = img * (1 - mask) + warped * mask
    gx = np.linspace(rng.uniform(0.6, 1.0), rng.uniform(0.85, 1.25), w)[None, :, None]   # uneven light
    img = img * gx * rng.uniform(0.7, 1.15)
    if HARD:                                               # the drone's own shadow across the code
        sh = np.ones((h, w), np.float32)
        cv2.ellipse(sh, (int(cx + rng.uniform(-0.4, 0.4) * side), int(cy + rng.uniform(-0.4, 0.4) * side)),
                    (int(0.45 * side), int(0.3 * side)), rng.uniform(0, 180), 0, 360, 0.45, -1)
        img = img * cv2.GaussianBlur(sh, (0, 0), 0.08 * side)[..., None]
    img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.4, 2.0 if HARD else 1.4))
    img += rng.normal(0, rng.uniform(2, 8), img.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(60, 92))])
    return cv2.imdecode(enc, cv2.IMREAD_COLOR), (cx, cy), side


def best_sig(frame, where):
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    codes = pattern.find_codes(gray)
    if not codes:
        return None
    c = min(codes, key=lambda c: np.hypot(c["uv"][0] - where[0], c["uv"][1] - where[1]))
    if np.hypot(c["uv"][0] - where[0], c["uv"][1] - where[1]) > 30:
        return None
    return pattern.signature(gray, c)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sample", nargs="?", default="D:/Claude/Aerothon/qr_sample/p10_img2.png")
    ap.add_argument("--views", type=int, default=20)
    ap.add_argument("--lookalikes", type=int, default=7)
    ap.add_argument("--save")
    ap.add_argument("--hard", action="store_true", help="small codes (high), more blur, drone shadow")
    a = ap.parse_args()
    global HARD
    HARD = a.hard
    rng = np.random.default_rng(7)
    codes = []
    s = load_sample(a.sample)
    if s is not None:
        codes.append(("SAMPLE", s))
    codes += [(f"L{i}", lookalike(100 + i)) for i in range(a.lookalikes)]
    refs, views, miss = {}, {}, {}
    for name, img in codes:
        f, uv, _ = render(img, rng, side_px=200)          # the start code, read from ~5-6 m
        refs[name] = best_sig(f, uv)
        views[name], miss[name] = [], 0
        for v in range(a.views):
            f, uv, side = render(img, rng)
            if a.save and v < 3:
                os.makedirs(a.save, exist_ok=True)
                cv2.imwrite(os.path.join(a.save, f"{name}_{v}.jpg"), f)
            sg = best_sig(f, uv)
            if sg is None:
                miss[name] += 1
            else:
                views[name].append((sg, side))
    same, diff = [], []
    for n in refs:
        if refs[n] is None:
            print(f"{n}: reference NOT read")
            continue
        for m in views:
            for sg, side in views[m]:
                (same if m == n else diff).append(pattern.similarity(refs[n], sg))
    tot = sum(len(v) + miss[k] for k, v in views.items())
    print(f"detected {tot - sum(miss.values())}/{tot} views   misses per code: {miss}")
    same, diff = np.array(same), np.array(diff)
    print(f"same code : n={len(same)} min {same.min():.3f}  p5 {np.percentile(same, 5):.3f}  median {np.median(same):.3f}")
    print(f"different : n={len(diff)} max {diff.max():.3f}  p95 {np.percentile(diff, 95):.3f}  median {np.median(diff):.3f}")
    print(f"gap (same min - diff max): {same.min() - diff.max():+.3f}   suggested threshold {(same.min() + diff.max()) / 2:.3f}")


if __name__ == "__main__":
    main()
