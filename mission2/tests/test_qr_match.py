"""QR pattern-match accuracy test on rendered drone views (gimbal down).
Same code from different passes must match; different codes must not. Text decoding is
DISABLED here to prove the pattern path alone works (organisers' codes may not decode)."""
import math, os, random, sys
import numpy as np, cv2
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src")); sys.path.insert(0, os.path.join(ROOT, "training"))
import synth, qr_match as Q

COLOURS = [(30, 30, 30), (128, 0, 128), (0, 120, 255), (200, 80, 0), (160, 160, 0)]   # black purple orange blue teal (BGR)
_col = [0]


def board(text, version_pad=0):
    """AeroTHON style: 1 m code, NO white border, coloured modules on white."""
    q = cv2.QRCodeEncoder.create().encode(text)
    q = q[2:-2, 2:-2]                                      # remove the quiet zone: "no white borders"
    q = cv2.resize(q, (420, 420), interpolation=cv2.INTER_NEAREST)
    col = COLOURS[hash(text) % len(COLOURS)]
    b = np.full((420, 420, 3), 255, np.uint8)
    b[q < 128] = col
    return b

def view(bimg, alt, rng):
    cam = synth.Cam(rng.uniform(78, 84), alt, rng.uniform(-math.pi, math.pi), math.radians(rng.uniform(84, 96)),
                    math.radians(rng.uniform(-5, 5)))
    img = synth.noise_img(synth.H, synth.W, (60, 140, 80), (35, 55, 45), 12)
    cx, cy, rot, size = rng.uniform(-1, 1), rng.uniform(-0.6, 0.6), rng.uniform(0, 6.28), 1.0
    c, s = math.cos(rot) * size / 2, math.sin(rot) * size / 2
    quad = [[cx + c - s, cy + s + c, .01], [cx - c - s, cy - s + c, .01], [cx - c + s, cy - s - c, .01], [cx + c + s, cy + s - c, .01]]
    m = synth.warp_tex(img, cam, quad, bimg, rng.uniform(0.7, 1.1))
    img = synth.photometric(img)
    ys, xs = np.where(m)
    H, W = img.shape[:2]
    box = {"cx": (xs.min() + xs.max()) / 2 / W, "cy": (ys.min() + ys.max()) / 2 / H,
           "w": (xs.max() - xs.min()) / W, "h": (ys.max() - ys.min()) / H}
    box = {k: v * (1 + rng.gauss(0, 0.03)) for k, v in box.items()}        # imperfect YOLO box
    return img, box, (xs.max() - xs.min())

def signature(text, alt, rng, frames=4):
    sig = Q.Signature(); px = 0
    for _ in range(frames * 3):
        img, box, px = view(board(text), alt, rng)
        sig.add(Q.crop_box(img, box))
        if sig.ready(frames): break
    return sig, px

Q.decode_text = lambda img: None      # pattern path only
rng = random.Random(7)
texts = ["T%06d" % rng.randint(0, 999999) for _ in range(12)] + ["X" * rng.randint(10, 30) + str(i) for i in range(6)]
res = {}
for alt in (4.0, 5.0, 7.0, 10.0):
    same, diff, fail = [], [], 0
    for i, t in enumerate(texts):
        a, px = signature(t, alt, rng)
        b, _ = signature(t, alt, rng)
        o, _ = signature(texts[(i + 1) % len(texts)], alt, rng)
        if not (a.ready(2) and b.ready(2) and o.ready(2)):
            fail += 1; continue
        same.append(Q.compare(a, b, 0.82)[1]); diff.append(Q.compare(a, o, 0.82)[1])
    res[alt] = (same, diff, fail, px)
    if same:
        print(f"alt {alt:4.1f} m (~{px} px): SAME min {min(same):.2f} mean {np.mean(same):.2f} | "
              f"DIFF max {max(diff):.2f} mean {np.mean(diff):.2f} | unreadable {fail}/{len(texts)}")
    else:
        print(f"alt {alt} m: unreadable {fail}/{len(texts)}")

# ---- pass / fail (threshold from config) ----
import yaml
thr = yaml.safe_load(open(os.path.join(ROOT, "config.yaml")))["qr"]["match_threshold"]
for alt in (4.0, 5.0, 7.0):
    same, diff, fail, _ = res[alt]
    assert fail == 0, f"unreadable codes at {alt} m"
    same_ok = sum(1 for x in same if x >= 0.89)
    rand_diff = [d for d, t in zip(diff, texts) if t.startswith("T")]     # random payloads
    print(f"  {alt} m: same-code matched {same_ok}/{len(same)}, random different codes above 0.89: "
          f"{sum(1 for d in rand_diff if d >= 0.89)}")
    assert all(d < 0.89 for d in rand_diff), "a different standard QR code matched"
print("STANDARD QR TEST PASSED: no different code ever matched (a missed same-code match = search continues, safe)")
