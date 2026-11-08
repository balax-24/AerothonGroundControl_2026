"""Real practice prints (Q1-Q6 + START = Q3, organiser QR-style, 1 m, no border) seen from the drone.
START must match Q3 and nothing else, at every height, rotation and lighting."""
import math, os, random, sys
import numpy as np, cv2
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src")); sys.path.insert(0, os.path.join(ROOT, "training"))
import synth, qr_match as Q, yaml
Q.decode_text = lambda img: None
thr = yaml.safe_load(open(os.path.join(ROOT, "config.yaml")))["qr"]["match_threshold"]
codes = {n: cv2.imread(os.path.join(ROOT, "tests", "qr_prints", n + ".png")) for n in ("Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "START")}
rng = random.Random(3)

def view(tex, alt):
    cam = synth.Cam(rng.uniform(78, 84), alt, rng.uniform(-math.pi, math.pi), math.radians(rng.uniform(84, 96)), math.radians(rng.uniform(-5, 5)))
    img = synth.noise_img(synth.H, synth.W, (rng.uniform(40, 90), rng.uniform(110, 170), rng.uniform(60, 120)), (35, 55, 45), 12)
    cx, cy, rot = rng.uniform(-1, 1), rng.uniform(-0.6, 0.6), rng.uniform(0, 6.28)
    c, s = math.cos(rot) * 0.5, math.sin(rot) * 0.5
    m = synth.warp_tex(img, cam, [[cx + c - s, cy + s + c, .01], [cx - c - s, cy - s + c, .01], [cx - c + s, cy - s - c, .01], [cx + c + s, cy + s - c, .01]], tex, rng.uniform(0.6, 1.1))
    img = synth.photometric(img)
    ys, xs = np.where(m); H, W = img.shape[:2]
    box = {"cx": (xs.min() + xs.max()) / 2 / W, "cy": (ys.min() + ys.max()) / 2 / H, "w": (xs.max() - xs.min()) / W, "h": (ys.max() - ys.min()) / H}
    return Q.crop_box(img, {k: v * (1 + rng.gauss(0, 0.03)) for k, v in box.items()}), xs.max() - xs.min()

def sig(name, alt, n=4):
    s = Q.Signature()
    for _ in range(n * 4):
        crop, px = view(codes[name], alt); s.add(crop)
        if s.ready(n): break
    return s, px

ok = True
for alt in (4.0, 5.0, 6.0, 7.0):
    team, px = sig("START", alt)
    res = {}
    for n in ("Q1", "Q2", "Q3", "Q4", "Q5", "Q6"):
        scores = []
        for _ in range(3):
            c, _ = sig(n, alt)
            scores.append(Q.similarity(team.grid(), c.grid()) if c.ready(2) and team.ready(2) else float("nan"))
        res[n] = scores
    q3 = min(res["Q3"]); others = max(max(v) for k, v in res.items() if k != "Q3")
    good = q3 >= thr and others < thr
    ok &= good
    print(f"alt {alt:.0f} m (~{px} px): START vs Q3 min {q3:.2f} | vs others max {others:.2f} | "
          + " ".join(f"{k}:{np.mean(v):.2f}" for k, v in res.items()) + ("  OK" if good else "  FAIL"))
print("REAL PRINT TEST", "PASSED" if ok else "FAILED", f"(threshold {thr})")
sys.exit(0 if ok else 1)
