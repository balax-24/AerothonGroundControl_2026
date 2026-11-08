"""QR pattern capture / compare / storage for SkyScan.

The organisers say the codes carry no useful data, so matching is done on the PATTERN:
  1. crop around the YOLO 'qr' box, threshold, find the code's 4 corners, warp to a square
  2. trim to the dark modules, put it upright using the 3 finder squares (missing one = bottom-right)
  3. sample a 64x64 grid; similarity = fraction of equal cells outside the parts every organiser code
     shares (corner finder squares, central frame), best of 4 rotations. Works for standard QR and for the
     organisers' QR-STYLE patterns (no timing pattern, big empty centre, no border, not decodable).
If both codes ALSO decode to text, text decides (equal -> match, different -> no match).
Every captured code is saved under data/qr/<session>/ for the jury / debrief.
"""
import json
import logging
import os
import time

import cv2
import numpy as np

log = logging.getLogger("qr")


def _order(pts):
    pts = np.asarray(pts, np.float32).reshape(-1, 2)
    s, d = pts.sum(1), np.diff(pts, axis=1).ravel()
    return np.float32([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]])


def _binarize(gray):
    g = cv2.GaussianBlur(gray, (3, 3), 0)
    _, b = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)   # dark modules = 255
    return b


def _quad_warp(gray, mask, S, min_frac):
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None
    c = max(cnts, key=cv2.contourArea)
    if cv2.contourArea(c) < min_frac * mask.shape[0] * mask.shape[1]:
        return None
    hull = cv2.convexHull(c)
    quad = cv2.approxPolyDP(hull, 0.04 * cv2.arcLength(hull, True), True)
    if len(quad) != 4:
        quad = cv2.boxPoints(cv2.minAreaRect(c))
    M = cv2.getPerspectiveTransform(_order(quad), np.float32([[0, 0], [S - 1, 0], [S - 1, S - 1], [0, S - 1]]))
    return cv2.warpPerspective(gray, M, (S, S), flags=cv2.INTER_LINEAR, borderValue=255)


def to_gray(img):
    """QR codes at AeroTHON are COLOURED (purple / orange / blue / teal) on white, no border.
    min(B, G, R): any saturated or dark module -> dark, only white -> bright."""
    return img.min(axis=2) if img.ndim == 3 else img


def _code_mask(crop_bgr):
    """Pixels that are NOT ground. Ground colour = median of the crop border (the YOLO crop is padded,
    so its border is grass / dirt). Works for black or coloured codes with no white border."""
    img = crop_bgr if crop_bgr.ndim == 3 else cv2.cvtColor(crop_bgr, cv2.COLOR_GRAY2BGR)
    lab = cv2.cvtColor(cv2.GaussianBlur(img, (5, 5), 0), cv2.COLOR_BGR2LAB).astype(np.float32)
    h, w = lab.shape[:2]
    bw = max(2, int(min(h, w) * 0.06))
    border = np.concatenate([lab[:bw].reshape(-1, 3), lab[-bw:].reshape(-1, 3),
                             lab[:, :bw].reshape(-1, 3), lab[:, -bw:].reshape(-1, 3)])
    g = np.median(border, 0)
    dist = np.sqrt(((lab - g) ** 2).sum(2))
    spread = np.percentile(np.sqrt(((border - g) ** 2).sum(1)), 90)       # how much the ground itself varies
    m = (dist > max(18.0, 2.0 * spread)).astype(np.uint8) * 255
    k = max(3, int(min(h, w) * 0.05) | 1)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    return m


def rectify(crop_bgr):
    """Return a tight, square grayscale image of the code (any rotation), or None."""
    gray = to_gray(crop_bgr)
    h0, w0 = gray.shape
    if min(h0, w0) < 24:
        return None
    up = 400.0 / max(h0, w0)
    if up > 1:
        crop_bgr = cv2.resize(crop_bgr, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
        gray = to_gray(crop_bgr)
    S = 320
    mask = _code_mask(crop_bgr)
    code = _quad_warp(gray, mask, S, 0.06)
    if code is None:
        return None
    # tighten: trim any ground left at the edges (rows/cols that are mostly ground-coloured)
    sb = _binarize(code)
    ys, xs = np.where(sb > 0)
    if len(xs) < 50:
        return None
    x0, x1, y0, y1 = np.percentile(xs, 0.3), np.percentile(xs, 99.7), np.percentile(ys, 0.3), np.percentile(ys, 99.7)
    if (x1 - x0) > 0.8 * S and (y1 - y0) > 0.8 * S:
        code = code[int(y0):int(y1) + 1, int(x0):int(x1) + 1]
    if min(code.shape) < 20:
        return None
    return cv2.resize(code, (S, S), interpolation=cv2.INTER_AREA)


def _finder_score(b, corner):
    """How much the corner block looks like a finder (dark ring, light ring, dark core)."""
    n = b.shape[0]
    f = int(round(n * 7 / 25))
    blk = {0: b[:f, :f], 1: b[:f, -f:], 2: b[-f:, -f:], 3: b[-f:, :f]}[corner].astype(np.float32) / 255
    r = f / 7
    yy, xx = np.mgrid[0:f, 0:f]
    dist = np.maximum(abs(yy - f / 2 + .5), abs(xx - f / 2 + .5)) / r     # Chebyshev, in modules
    ideal = np.where(dist < 1.5, 1.0, np.where(dist < 2.5, 0.0, 1.0))
    return 1.0 - float(np.abs(blk - ideal).mean())


def _modules(b):
    """Estimate the module count N (21, 25, ... 57) from the top-left finder (7 modules wide)."""
    S = b.shape[0]
    best, best_err = None, 1e9
    for v in range(1, 11):
        n = 17 + 4 * v
        m = S / n
        # sample module centres and score how "binary" the samples are + finder fit
        c = ((np.arange(n) + 0.5) * m).astype(int).clip(0, S - 1)
        grid = b[np.ix_(c, c)] > 127
        ideal = np.ones((7, 7), bool)
        ideal[1:6, 1:6] = False
        ideal[2:5, 2:5] = True
        err = sum(float((g != ideal).mean()) for g in (grid[:7, :7], grid[:7, -7:][:, ::-1], grid[-7:, :7][::-1, :]))
        # timing pattern (row/col 6 between finders) alternates dark/light
        row = grid[6, 8:n - 8]
        if len(row):
            alt = np.array([(i % 2) == 0 for i in range(len(row))])
            err += float((row != alt).mean())
        if err < best_err:
            best, best_err = n, err
    return best, best_err


def canonical(rect_gray):
    """Module grid (N x N bool, dark = True), upright (finders TL, TR, BL), plus orientation confidence."""
    b = _binarize(rect_gray)
    fits = []
    for k in range(4):                                  # finders must sit at TL, TR, BL
        r = np.rot90(b, k)
        n, err = _modules(r)
        fits.append((err, k, n))
    fits.sort()
    err, k, n = fits[0]
    margin = fits[1][0] - err                           # how much better the best orientation fits
    best = np.rot90(b, k)
    S = best.shape[0]
    m = S / n
    # average a small window around each module centre (robust to blur / slight misalignment)
    f = cv2.resize(best.astype(np.float32), (n * 5, n * 5), interpolation=cv2.INTER_AREA)
    grid = f.reshape(n, 5, n, 5)[:, 1:4, :, 1:4].mean((1, 3)) > 127
    return grid, (margin, err)


G = 64
_FREE = np.ones((G, G), bool)
_c = int(G * 0.27)                                   # finder squares: same on every code, in all 4 corners
_FREE[:_c, :_c] = _FREE[:_c, -_c:] = _FREE[-_c:, :_c] = _FREE[-_c:, -_c:] = False
_CORNERS_ONLY = _FREE.copy()
_FREE[int(G * .30):int(G * .70), int(G * .25):int(G * .75)] = False   # central frame/logo area (organiser style)


def _has_centre_frame(g):
    """Organiser-style code: a big empty (light) rectangle in the middle."""
    inner = g[int(G * .38):int(G * .62), int(G * .33):int(G * .67)]
    return inner.mean() < 0.15


def free_grid(rect_gray):
    """64x64 bool (dark = True) of the straightened code; no assumptions about QR versions."""
    b = _binarize(rect_gray)
    return cv2.resize(b, (G, G), interpolation=cv2.INTER_AREA) > 127


def _data_mask(n):
    mk = np.ones((n, n), bool)
    mk[:8, :8] = mk[:8, -8:] = mk[-8:, :8] = False          # finders + separators
    mk[6, :] = mk[:, 6] = False                              # timing patterns
    return mk


def similarity(g1, g2):
    """Fraction of equal cells outside the parts every code shares (finders, central frame),
    best of the 4 rotations (codes on the ground can lie any way round)."""
    if g1.shape != g2.shape:
        return 0.0
    mask = _FREE if (_has_centre_frame(g1) and _has_centre_frame(g2)) else _CORNERS_ONLY
    return max(float((g1 == np.rot90(g2, k))[mask].mean()) for k in range(4))


def decode_text(img_bgr):
    try:
        from pyzbar import pyzbar
        r = pyzbar.decode(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr,
                          symbols=[pyzbar.ZBarSymbol.QRCODE])
        if r:
            return r[0].data.decode("utf-8", "replace")
    except Exception:
        pass
    try:
        t, _, _ = cv2.QRCodeDetector().detectAndDecode(img_bgr)
        return t or None
    except Exception:
        return None


def crop_box(frame, box, pad=0.25):
    """box: dict with normalised cx, cy, w, h (YOLO)."""
    H, W = frame.shape[:2]
    w, h = box["w"] * W * (1 + 2 * pad), box["h"] * H * (1 + 2 * pad)
    s = max(w, h)
    x0, y0 = int(box["cx"] * W - s / 2), int(box["cy"] * H - s / 2)
    x0, y0 = max(0, x0), max(0, y0)
    return frame[y0:min(H, y0 + int(s)), x0:min(W, x0 + int(s))]


class Signature:
    """Accumulates frames of one code; the pattern is the majority of the largest group of frames that
    agree with each other (a bad first frame, glare or a passing shadow cannot poison it)."""

    AGREE = 0.80

    def __init__(self):
        self.all, self.texts, self.best_img, self.best_px = [], [], None, 0
        self.grids = []                                   # the agreeing group
        self.mgrids = []                                  # standard-QR module grids (if it is a real QR)

    def add(self, crop_bgr):
        if crop_bgr is None or crop_bgr.size == 0 or min(crop_bgr.shape[:2]) < 24:
            return False
        try:
            rect = rectify(crop_bgr)
        except cv2.error:
            return False
        if rect is None:
            return False
        g = free_grid(rect)
        if not 0.2 < g.mean() < 0.8:                       # not a plausible code (glare / ground only)
            return False
        self.all.append(g)
        self._regroup()
        try:
            mg, (margin, err) = canonical(rect)
            if margin >= 0.15 and err <= 0.5:              # finders + timing fit: a standard QR code
                self.mgrids.append(mg)
        except Exception:
            pass
        t = decode_text(crop_bgr)
        if t:
            self.texts.append(t)
        if crop_bgr.shape[0] > self.best_px:
            self.best_img, self.best_px = crop_bgr.copy(), crop_bgr.shape[0]
        return True

    def _regroup(self):
        best = []
        for ref in self.all:
            grp = []
            for g in self.all:
                r = max((np.rot90(g, k) for k in range(4)), key=lambda x: (x == ref)[_FREE].mean())
                if (r == ref)[_FREE].mean() >= self.AGREE:
                    grp.append(r)
            if len(grp) > len(best):
                best = grp
        self.grids = best

    def ready(self, n=3):
        return len(self.grids) >= n

    def grid(self):
        return np.mean(np.stack(self.grids), 0) > 0.5

    def text(self):
        return max(set(self.texts), key=self.texts.count) if self.texts else None

    def module_grid(self):
        """Majority module grid if most frames saw a standard QR of one size, else None."""
        if len(self.mgrids) < max(2, len(self.grids) // 2):
            return None
        sizes = [m.shape[0] for m in self.mgrids]
        n = max(set(sizes), key=sizes.count)
        same = [m for m in self.mgrids if m.shape[0] == n]
        if len(same) < 2:
            return None
        ref = same[0]
        mk = _data_mask(n)
        al = [max((np.rot90(m, k) for k in range(4)), key=lambda x: (x == ref)[mk].mean()) for m in same]
        return np.mean(np.stack(al), 0) > 0.5

    def consistency(self):
        if len(self.grids) < 2:
            return 1.0
        g = self.grid()
        return float(np.mean([(x == g)[_FREE].mean() for x in self.grids]))


def module_similarity(g1, g2):
    if g1.shape != g2.shape:
        return 0.0
    mk = _data_mask(g1.shape[0])
    return max(float((g1 == np.rot90(g2, k))[mk].mean()) for k in range(4))


def compare(team, cand, threshold, threshold_std=0.89):
    """-> (match: bool, score: float, how: str)
    text (both decode) > standard-QR modules (both real QR) > free pattern (organiser style)."""
    tt, ct = team.text(), cand.text()
    if tt and ct:
        return (tt == ct), (1.0 if tt == ct else 0.0), "text"
    tm, cm = team.module_grid(), cand.module_grid()
    if tm is not None and cm is not None:
        sc = module_similarity(tm, cm)
        return sc >= threshold_std, sc, "modules"
    sc = similarity(team.grid(), cand.grid())
    return sc >= threshold, sc, "pattern"


class QRStore:
    def __init__(self, root="data/qr"):
        self.dir = os.path.join(root, time.strftime("%Y%m%d_%H%M%S"))
        os.makedirs(self.dir, exist_ok=True)
        self.n = 0
        self.index = []

    def _save(self, name, sig, extra):
        if sig.best_img is not None:
            cv2.imwrite(os.path.join(self.dir, f"{name}.jpg"), sig.best_img)
        cv2.imwrite(os.path.join(self.dir, f"{name}_pattern.png"), sig.grid().astype(np.uint8) * 255)
        rec = {"name": name, "time": time.strftime("%H:%M:%S"), "text": sig.text(), "frames": len(sig.grids),
               "consistency": round(sig.consistency(), 3), **extra}
        self.index.append(rec)
        json.dump(self.index, open(os.path.join(self.dir, "index.json"), "w"), indent=2)
        return rec

    def save_team(self, sig, pos):
        np.save(os.path.join(self.dir, "team_grid.npy"), sig.grid())
        return self._save("team", sig, {"pos": pos})

    def save_candidate(self, sig, pos, score, match, how):
        self.n += 1
        return self._save(f"cand_{self.n:02d}", sig, {"pos": pos, "score": round(score, 3), "match": match,
                                                      "method": how})
