"""Pattern codes: anything with three square "finder" marks in its corners, like the organisers'
sample (handout 25 Oct: "just the pattern", no data, 1 m x 1 m, no white border).

The sample is NOT a standard QR code: its finders have a thin outer ring and a small centre
square, there are no timing lines, there is a big blank box in the middle and a solid block in
one corner, and it does not decode. So nothing here relies on the QR standard:

  1. find finder marks: a white square hole with one solid dark square centred inside it
     (works for the sample's thin rings and for standard QR finders, and survives the outer
     ring being joined to neighbouring blocks);
  2. group three marks that form an L (two equal sides at ~90 deg); the corner mark is
     top-left and the turn direction fixes top-right / bottom-left, so the code's rotation on
     the ground is undone without guessing;
  3. warp the code into its own square frame and binarise it = the signature;
  4. compare two signatures: register one onto the other (ECC, perspective), then a Dice score
     of the dark cells on a G x G grid outside the finder corners.
"""
import itertools
import math

import cv2
import numpy as np

G = 40                      # signature grid (cells per side)
_PX = 5                     # warp pixels per cell
_CORNER = 0.30              # finder corners left out of the compare (fraction of the side)
_EDGE = 0.65                # finder centre -> code edge, in hole sides (sample 0.6, QR 0.7)


def _finder_marks(bw, min_area):
    """bw: uint8, dark = 255. Returns [(cx, cy, hole_side)] for each finder-like mark."""
    cnts, hier = cv2.findContours(bw, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if hier is None:
        return []
    hier = hier[0]
    depth = np.zeros(len(cnts), int)
    for i in range(len(cnts)):
        p, d = hier[i][3], 0
        while p >= 0:
            d += 1
            p = hier[p][3]
        depth[i] = d
    out = []
    for h in range(len(cnts)):
        if depth[h] % 2 == 0 or hier[h][2] < 0:          # holes (odd depth) with something inside
            continue
        a_h = cv2.contourArea(cnts[h])
        if a_h < min_area:
            continue
        (_, _), (rw, rh), _ = cv2.minAreaRect(cnts[h])
        if rw < 1 or rh < 1 or not 0.6 < rw / rh < 1.67 or a_h / (rw * rh) < 0.78:
            continue
        kids = []
        k = hier[h][2]
        while k >= 0:
            if cv2.contourArea(cnts[k]) > 0.02 * a_h:
                kids.append(k)
            k = hier[k][0]
        if len(kids) != 1 or hier[kids[0]][2] >= 0:        # exactly one solid square inside
            continue
        c = cnts[kids[0]]
        a_c = cv2.contourArea(c)
        if not 0.07 < a_c / a_h < 0.6:
            continue
        (_, _), (cw, ch), _ = cv2.minAreaRect(c)
        if cw < 1 or ch < 1 or not 0.6 < cw / ch < 1.67 or a_c / (cw * ch) < 0.72:
            continue
        mh, mc = cv2.moments(cnts[h]), cv2.moments(c)
        if mh["m00"] <= 0 or mc["m00"] <= 0:
            continue
        hx, hy = mh["m10"] / mh["m00"], mh["m01"] / mh["m00"]
        cx, cy = mc["m10"] / mc["m00"], mc["m01"] / mc["m00"]
        side = math.sqrt(a_h)
        if math.hypot(cx - hx, cy - hy) > 0.2 * side:
            continue
        out.append((cx, cy, side))
    # the same mark can come from two threshold passes: keep one
    keep = []
    for m in sorted(out, key=lambda m: -m[2]):
        if all(math.hypot(m[0] - k[0], m[1] - k[1]) > 0.5 * k[2] for k in keep):
            keep.append(m)
    return keep


def _triplets(marks):
    """Greedy: best L-shaped triples first, each mark used once. Returns [(A, B, C)] with
    A = corner (top-left of the code), B = top-right, C = bottom-left."""
    cands = []
    for tri in itertools.combinations(range(len(marks)), 3):
        sides = [marks[i][2] for i in tri]
        if max(sides) / min(sides) > 1.6:
            continue
        s = sum(sides) / 3
        for ai in range(3):
            a = marks[tri[ai]]
            b, c = (marks[tri[j]] for j in range(3) if j != ai)
            u = (b[0] - a[0], b[1] - a[1])
            v = (c[0] - a[0], c[1] - a[1])
            lu, lv = math.hypot(*u), math.hypot(*v)
            if lu < 1 or lv < 1 or not 0.75 < lu / lv < 1.33:
                continue
            if not 2.0 < (lu + lv) / 2 / s < 10:
                continue
            ang = math.degrees(math.acos(max(-1, min(1, (u[0] * v[0] + u[1] * v[1]) / (lu * lv)))))
            if abs(ang - 90) > 20:
                continue
            if u[0] * v[1] - u[1] * v[0] < 0:                 # image y points down: B is clockwise of C
                b, c = c, b
            cands.append((abs(ang - 90) / 20 + abs(lu / lv - 1), a, b, c, tri))
    cands.sort(key=lambda t: t[0])
    used, out = set(), []
    for _, a, b, c, tri in cands:
        if used.isdisjoint(tri):
            used.update(tri)
            out.append((a, b, c))
    return out


def find_codes(gray, min_hole_px=6):
    """All pattern codes in a grey image. Returns [{"uv": centre, "A": , "B": , "C": , "side_px": }]."""
    min_area = min_hole_px * min_hole_px
    blk = max(15, (min(gray.shape[:2]) // 12) | 1)
    # the organisers' finder rings are thin (~3 % of the code) and blur thinner still: sharpen,
    # then local thresholds at two scales, plus a global one
    sharp = cv2.addWeighted(gray, 2.0, cv2.GaussianBlur(gray, (0, 0), 2.0), -1.0, 0)
    passes = [cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, blk, 8),
              cv2.adaptiveThreshold(sharp, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 3),
              cv2.adaptiveThreshold(sharp, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 4),
              cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]]
    marks = []
    for bw in passes:
        marks += _finder_marks(bw, min_area)
    marks = _finder_dedup(marks)
    out = []
    for a, b, c in _triplets(marks):
        s = (a[2] + b[2] + c[2]) / 3
        d = (math.hypot(b[0] - a[0], b[1] - a[1]) + math.hypot(c[0] - a[0], c[1] - a[1])) / 2
        e = _EDGE * s
        side = d + 2 * e
        k = e / side
        uv = ((b[0] + c[0]) / 2, (b[1] + c[1]) / 2)        # code centre (the margins are symmetric)
        out.append({"uv": uv, "A": a[:2], "B": b[:2], "C": c[:2], "k": k, "side_px": side})
    return out


def _finder_dedup(marks):
    keep = []
    for m in sorted(marks, key=lambda m: -m[2]):
        if all(math.hypot(m[0] - k[0], m[1] - k[1]) > 0.5 * k[2] for k in keep):
            keep.append(m)
    return keep


def signature(gray, code):
    """The code in its own frame (rotation on the ground undone): S x S float32, 1 = dark."""
    k, S = code["k"], G * _PX
    src = np.float32([code["A"], code["B"], code["C"]])
    dst = np.float32([[k * S, k * S], [(1 - k) * S, k * S], [k * S, (1 - k) * S]])
    M = cv2.getAffineTransform(src, dst)
    warp = cv2.warpAffine(gray, M, (S, S), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    warp = cv2.GaussianBlur(warp, (3, 3), 0)
    # local threshold (block ~ 4 modules): a shadow across part of the code must not turn it dark
    bw = cv2.adaptiveThreshold(warp, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, (S // 5) | 1, 6)
    return bw.astype(np.float32) / 255.0


_MASK = None
_ECC = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-4)


def _mask():
    """Grid cells that are compared: everything except the 3 finder corners and the outer ring."""
    global _MASK
    if _MASK is None:
        m = np.ones((G, G), bool)
        c = int(round(_CORNER * G))
        m[:c, :c] = m[:c, -c:] = m[-c:, :c] = False
        m[0, :] = m[-1, :] = m[:, 0] = m[:, -1] = False
        _MASK = m
    return _MASK


def _is_sig(a):
    return a is not None and np.ndim(a) == 2 and np.shape(a)[0] == np.shape(a)[1] == G * _PX


def similarity(a, b):
    """0..1 (1 = identical). b is first registered onto a with a perspective warp (ECC), because
    three finder points cannot capture camera tilt; then the dark cells outside the finder corners
    are compared (Dice). Bench (tools/test_pattern_match.py): same code >= 0.94, different <= 0.78."""
    if not (_is_sig(a) and _is_sig(b)):
        return 0.0
    a = np.asarray(a, np.float32)
    b = np.asarray(b, np.float32)
    S = a.shape[0]
    try:
        _, W = cv2.findTransformECC(cv2.GaussianBlur(a, (0, 0), 2), cv2.GaussianBlur(b, (0, 0), 2),
                                    np.eye(3, dtype=np.float32), cv2.MOTION_HOMOGRAPHY, _ECC, None, 5)
        b = cv2.warpPerspective(b, W, (S, S), flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP,
                                borderMode=cv2.BORDER_REPLICATE)
    except cv2.error:
        pass                                               # no convergence: compare as warped
    ga = cv2.resize(a, (G, G), interpolation=cv2.INTER_AREA)[_mask()]
    gb = cv2.resize(b, (G, G), interpolation=cv2.INTER_AREA)[_mask()]
    den = float((ga * ga).sum() + (gb * gb).sum())
    return 2.0 * float((ga * gb).sum()) / den if den > 0 else 0.0


def medoid(sigs, n=5):
    """Of several readings of one code, the one that agrees best with the others."""
    sigs = [s for s in sigs if _is_sig(s)][-n:]
    if len(sigs) <= 2:
        return sigs[-1] if sigs else None
    score = [sum(similarity(a, b) for b in sigs if b is not a) for a in sigs]
    return sigs[int(np.argmax(score))]


def demo_code(seed, size=600, ink=90):
    """A code in the style of the organisers' sample (thin-ring finders, sparse blocks, blank
    centre box, solid corner block), size x size grey on white, no border. Used by the simulator,
    the bench test and the practice prints."""
    rng = np.random.default_rng(seed)
    img = np.full((size, size), 255, np.uint8)
    n = 20
    m = size / n
    occ = np.zeros((n, n), bool)
    occ[:6, :6] = occ[:6, -6:] = occ[-6:, :6] = True
    bx0, by0, bx1, by1 = 6, 7, 15, 13                      # centre box (modules)
    occ[by0 - 1:by1 + 1, bx0 - 1:bx1 + 1] = True
    sb = int(rng.integers(4, 7))                           # solid corner block
    occ[-sb:, -sb:] = True
    for y in range(n):
        for x in range(n):
            if not occ[y, x] and rng.random() < 0.24:
                cv2.rectangle(img, (int(x * m), int(y * m)), (int((x + 1) * m) - 1, int((y + 1) * m) - 1), ink, -1)
    cv2.rectangle(img, (int(size - sb * m), int(size - sb * m)), (size - 1, size - 1), ink, -1)
    cv2.rectangle(img, (int(bx0 * m), int(by0 * m)), (int(bx1 * m), int(by1 * m)), ink, max(3, int(0.45 * m)))
    for fx, fy in ((0, 0), (n - 5.5, 0), (0, n - 5.5)):
        x0, y0, sd = fx * m, fy * m, 5.5 * m
        cv2.rectangle(img, (int(x0), int(y0)), (int(x0 + sd), int(y0 + sd)), ink, -1)
        t = 0.6 * m
        cv2.rectangle(img, (int(x0 + t), int(y0 + t)), (int(x0 + sd - t), int(y0 + sd - t)), 255, -1)
        c = 2.2 * m
        cv2.rectangle(img, (int(x0 + sd / 2 - c / 2), int(y0 + sd / 2 - c / 2)),
                      (int(x0 + sd / 2 + c / 2), int(y0 + sd / 2 + c / 2)), ink, -1)
    return img
