"""Image processing: the target codes (matched by pattern), the plain corridor banners, the red
zone, and pixel -> ground conversion.

Organisers' handout (25 Oct): the codes are "just the pattern", 1 m x 1 m, no white border, no
data. Their sample is NOT a standard QR code (thin-ring finders, no timing lines, a blank centre
box, a solid corner block) and does not decode, so codes are found and compared by pattern.py,
which only needs the three corner finder marks. Standard QR codes (our practice prints) work too.
"""
import math

import cv2
import numpy as np

from . import pattern

try:
    from pyzbar import pyzbar
except ImportError:  # lets --sim/--kinematic run on a laptop without zbar
    pyzbar = None


class Intrinsics:
    def __init__(self, width, height, hfov_deg):
        self.w, self.h = width, height
        self.fx = (width / 2) / math.tan(math.radians(hfov_deg) / 2)
        self.fy = self.fx
        self.cx, self.cy = width / 2, height / 2


# ---------------- target codes ----------------
def code_candidates(frame, px_per_m=None, code_m=1.0):
    """Squarish, roughly code-sized patches that are not grass: the organisers' codes are grey or
    black ink on white with no border, on a green field. Needs no finder detail, so it works from
    10 m where the thin finder rings are only 2-3 px. Returns [(u, v)] (full-image pixels)."""
    small = cv2.resize(frame, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 0, 70), (180, 70, 255))            # low saturation, not dark: paper
    side = (px_per_m or 110) * code_m / 2                            # expected side, half-size px
    k = max(3, int(side * 0.12)) | 1
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    n, lab, stats, cent = cv2.connectedComponentsWithStats(mask)
    out = []
    lo, hi = (0.45, 2.0) if px_per_m else (0.1, 12.0)
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if not lo * side * side < area < hi * side * side:
            continue
        if not 0.55 < w / max(h, 1) < 1.8 or area / float(w * h) < 0.45:
            continue
        out.append((cent[i][0] * 2, cent[i][1] * 2))
    return out


def find_qrs(frame, thorough=False, px_per_m=None):
    """All codes in view: [{"text": str|None, "uv": (u, v), "sig": array|None}].
    In flight (not thorough) only positions are needed: finder marks on a half-size image, plus
    plain code-sized paper patches (code_candidates) for when the finders are too small.
    Hovering (thorough): full size, plus the pattern signature, plus decoded text if a code
    happens to be a standard QR (organisers' codes carry no data, so text is usually None)."""
    # two views of the frame: brightness (best for grey / light inks) and the darkest channel
    # (best for coloured inks: yellow ink is dark only in blue). A code found in either counts.
    views = [cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), frame.min(axis=2)]
    gray = views[0]
    out = []
    if thorough:
        for img in views:
            for c in pattern.find_codes(img):
                if all(math.dist(c["uv"], o["uv"]) > 0.3 * o["side"] for o in out):
                    out.append({"text": None, "uv": c["uv"], "sig": pattern.signature(img, c), "side": c["side_px"]})
        if pyzbar is not None:
            for r in pyzbar.decode(gray, symbols=[pyzbar.ZBarSymbol.QRCODE]):
                uv = (r.rect.left + r.rect.width / 2, r.rect.top + r.rect.height / 2)
                txt = r.data.decode("utf-8", "replace").strip() or None
                near = [o for o in out if math.dist(o["uv"], uv) < 0.5 * o["side"]]
                if near:
                    near[0]["text"] = txt
                else:
                    out.append({"text": txt, "uv": uv, "sig": None, "side": float(max(r.rect.width, r.rect.height))})
    else:
        for img in views:
            small = cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
            for c in pattern.find_codes(small, min_hole_px=4):
                uv = (c["uv"][0] * 2, c["uv"][1] * 2)
                if all(math.dist(uv, o["uv"]) > 0.3 * o["side"] for o in out):
                    out.append({"text": None, "uv": uv, "sig": None, "side": c["side_px"] * 2})
        near = (px_per_m or 110) * 0.6
        for uv in code_candidates(frame, px_per_m):
            if all(math.dist(uv, o["uv"]) > near for o in out):
                out.append({"text": None, "uv": uv, "sig": None, "side": near / 0.6})
    return out


def sig_similarity(a, b):
    """0..1, see pattern.similarity (same code >= 0.94, different <= 0.78 on the bench)."""
    return pattern.similarity(a, b)


def same_code(target, text, sig, min_sim=0.80, use_text=True):
    """target = {"text": str|None, "sig": array|None}.
    The organisers' codes carry "no data" - if they decode at all, the text may be the same filler
    on every code. So text can only rule a code OUT; equal text still needs the pattern to agree
    when both patterns were read. use_text=False ignores text completely."""
    pattern_ok = sig_similarity(target.get("sig"), sig) >= min_sim
    if use_text and target.get("text") and text:
        if target["text"].strip() != text.strip():
            return False
        return pattern_ok if (target.get("sig") is not None and sig is not None) else True
    return pattern_ok


# ---------------- banners ----------------
def detect_banner(frame, cfg):
    """Plain banner (ground strip or the arch over the opening): green #00B140 at the entry
    corridor, blue #0000FF at the exit/return corridor (cfg hsv_low/high pick which). Picks the
    wide solid blob nearest the image centre. Returns (u, v, area_frac) or None."""
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array(cfg["hsv_low"]), np.array(cfg["hsv_high"]))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in cnts:
        x, y, bw, bh = cv2.boundingRect(c)
        area = bw * bh / float(w * h)
        if area < cfg["min_area_frac"] or bw < cfg["min_aspect"] * bh:
            continue
        if y == 0:                                       # touches the top edge: sky, not a banner
            continue
        fill = cv2.contourArea(c) / float(bw * bh)      # a banner is a solid rectangle, grass is not
        if fill < cfg.get("min_fill", 0.6):
            continue
        cand = (x + bw / 2, y + bh / 2, area)
        if best is None or abs(cand[0] - w / 2) < abs(best[0] - w / 2):
            best = cand
    return best


# ---------------- red zone ----------------
def red_mask(frame, cfg):
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    m1 = cv2.inRange(hsv, np.array(cfg["red_hsv1_low"]), np.array(cfg["red_hsv1_high"]))
    m2 = cv2.inRange(hsv, np.array(cfg["red_hsv2_low"]), np.array(cfg["red_hsv2_high"]))
    m = cv2.bitwise_or(m1, m2)
    return cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))


def detect_red(frame, cfg):
    """Returns (list of pixel polygons, fraction of red in the central box)."""
    h, w = frame.shape[:2]
    m = red_mask(frame, cfg)
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    polys = []
    for c in cnts:
        area = cv2.contourArea(c)
        if area / float(w * h) < cfg["red_min_area_frac"]:
            continue
        (_, _), (rw, rh), _ = cv2.minAreaRect(c)
        if rw * rh <= 0 or area / (rw * rh) < cfg.get("red_min_fill", 0.7):   # red zone = solid square
            continue
        approx = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
        polys.append([(float(p[0][0]), float(p[0][1])) for p in approx])
    cy0, cy1, cx0, cx1 = int(h * 0.4), int(h * 0.6), int(w * 0.4), int(w * 0.6)
    centre = m[cy0:cy1, cx0:cx1].mean() / 255.0
    return polys, centre


def pixel_to_ground(u, v, alt, intr, top_is_forward=True):
    """Downward camera: pixel -> (forward, right) metres from the point under the drone."""
    right = (u - intr.cx) / intr.fx * alt
    fwd = -(v - intr.cy) / intr.fy * alt
    if not top_is_forward:
        fwd, right = -fwd, -right
    return fwd, right
