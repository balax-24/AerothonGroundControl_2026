"""AeroTHON 2026 - YOLOv8n training on REAL (Roboflow Universe) + SYNTHETIC images. Run in Google Colab (T4 GPU).

Classes (final model):
  0 obstacle        Mission 2 corridor board
  1 gate            any real gate photo (square / ring / arch / hexagon / racing gate)
  2 gate_square     square / rectangular gate (the autonomous one)

Colab:
  Runtime -> Change runtime type -> T4 GPU
  !pip install -q ultralytics roboflow
  # upload this file + synth.py to Colab (Files panel), then:
  !python colab_train_v8n.py --api-key YOUR_ROBOFLOW_KEY

Roboflow key: roboflow.com -> sign in (free) -> Settings -> API Keys -> Private API key.
WORKSPACE/PROJECT/VERSION: on a Universe dataset page, the URL is universe.roboflow.com/WORKSPACE/PROJECT
and the version number is under "Dataset" / "Versions" (usually 1).
"""
import argparse
import glob
import json
import os
import random
import shutil
import zipfile

ap = argparse.ArgumentParser()
ap.add_argument("--api-key", required=True)
DEFAULT_RF = [  # real drone / FPV racing gate datasets on Roboflow Universe (checked 25 Oct 2026)
    "maksim-isayenka-6bugh/racing-gate", "maksim-isayenka-6bugh/racing-gate-pose",
    "catdetector-n8q8u/drone-racing-fp7h6", "droneracing-wbcho/drone-racing-w12mm",
    "research-l313b/gate-jdfhj", "airsim-gate/airsim-drone-gate", "lebeast/fpv-gate-detection-g5tsl",
    "therealspotter/fpv-gate-pose-detection", "gate-detection/gate-detection-skm4m",
    "aims-jfby6/drone-racing-wuatr", "aims-akfyb/drone-racing-okmii",
]
ap.add_argument("--rf", action="append", default=None,
                help="workspace/project[/version] (repeat). Default: the list above")
ap.add_argument("--synth", default="synth.zip")
ap.add_argument("--epochs", type=int, default=120)
ap.add_argument("--imgsz", type=int, default=640)
ap.add_argument("--square-words", default="square,rect,box,tunnel",
                help="source class names containing these words -> gate_square")
a = ap.parse_args()

OUT = "/content/merged"
NAMES = ["obstacle", "gate", "gate_square"]
for sp in ("train", "val", "test"):
    os.makedirs(f"{OUT}/images/{sp}", exist_ok=True)
    os.makedirs(f"{OUT}/labels/{sp}", exist_ok=True)
stats = {"real_images": 0, "real_boxes": 0, "synth_images": 0, "synth_boxes": 0}
sq_words = [w.strip().lower() for w in a.square_words.split(",")]


def copy_pair(img, lab, sp, prefix, remap, keypoint=False):
    lines = []
    if os.path.exists(lab):
        for ln in open(lab):
            p = ln.split()
            if len(p) < 5:
                continue
            new = remap(int(p[0]))
            if new is None:
                continue
            if len(p) > 5 and not keypoint:      # polygon label -> convert to box
                xs, ys = list(map(float, p[1::2])), list(map(float, p[2::2]))
                cx, cy, w, h = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys)
                lines.append(f"{new} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}")
            else:
                lines.append(f"{new} " + " ".join(p[1:5]))
    base = prefix + os.path.splitext(os.path.basename(img))[0]
    shutil.copy(img, f"{OUT}/images/{sp}/{base}{os.path.splitext(img)[1]}")
    open(f"{OUT}/labels/{sp}/{base}.txt", "w").write("\n".join(lines) + ("\n" if lines else ""))
    return len(lines)


# ---------------- real images from Roboflow Universe ----------------
from roboflow import Roboflow  # noqa: E402

rf = Roboflow(api_key=a.api_key)
GATE_WORDS = ("gate", "ring", "hoop", "racing")
for k, spec in enumerate(a.rf or DEFAULT_RF):
    parts = spec.strip("/").split("/")
    ws, proj = parts[0], parts[1]
    try:
        project = rf.workspace(ws).project(proj)
        ver = int(parts[2]) if len(parts) > 2 else max(int(v.version) for v in project.versions())
        kp = "keypoint" in str(getattr(project, "type", "")).lower()
        print(f"Downloading {ws}/{proj} v{ver} ({'keypoint' if kp else 'detect'}) ...")
        ds = project.version(ver).download("yolov8", location=f"/content/rf{k}")
    except Exception as e:
        print(f"  SKIPPED {spec}: {e}")
        continue
    import yaml
    y = yaml.safe_load(open(f"{ds.location}/data.yaml"))
    src = y["names"] if isinstance(y["names"], list) else [y["names"][i] for i in sorted(y["names"])]
    print("  source classes:", src)

    def remap(c, src=src):
        if c >= len(src):
            return None
        n = str(src[c]).lower()
        if not any(w in n for w in GATE_WORDS):
            return None                          # flags, stop signs, colours, people: not a gate
        return 2 if any(w in n for w in sq_words) else 1

    for split_dir, sp in (("train", "train"), ("valid", "val"), ("test", "test")):
        for img in glob.glob(f"{ds.location}/{split_dir}/images/*"):
            lab = img.replace("/images/", "/labels/").rsplit(".", 1)[0] + ".txt"
            stats["real_boxes"] += copy_pair(img, lab, sp, f"rf{k}_", remap, kp)
            stats["real_images"] += 1

# ---------------- synthetic (generated here by synth.py, or from synth.zip) ----------------
if not os.path.exists(a.synth) and os.path.exists("synth.py"):
    import subprocess
    print("Generating synthetic images with synth.py (2 parallel jobs) ...")
    jobs = [subprocess.Popen(["python", "synth.py", "--out", "/content/synth/ds", "--n", "1500", "--seed", str(sd)])
            for sd in (1, 2)]
    for j in jobs:
        j.wait()
    a.synth = None
if a.synth is None or os.path.exists(a.synth):
    if a.synth:
        zipfile.ZipFile(a.synth).extractall("/content/synth")
    SYN = {0: 0, 1: 1, 2: 1, 3: 2, 4: 1}        # obstacle, ring->gate, semi->gate, square, hexagon->gate
    root = glob.glob("/content/synth/**/images", recursive=True)[0].rsplit("/images", 1)[0]
    for sp in ("train", "val", "test"):
        for img in glob.glob(f"{root}/images/{sp}/*.jpg"):
            lab = img.replace("/images/", "/labels/").rsplit(".", 1)[0] + ".txt"
            stats["synth_boxes"] += copy_pair(img, lab, sp, "syn_", lambda c: SYN.get(c))
            stats["synth_images"] += 1
print("real : synthetic =", stats["real_images"], ":", stats["synth_images"])

open(f"{OUT}/data.yaml", "w").write(
    f"path: {OUT}\ntrain: images/train\nval: images/val\ntest: images/test\nnames:\n" +
    "".join(f"  {i}: {n}\n" for i, n in enumerate(NAMES)))
print("DATASET:", json.dumps(stats))

# ---------------- train YOLOv8n ----------------
from ultralytics import YOLO  # noqa: E402

model = YOLO("yolov8n.pt")
model.train(data=f"{OUT}/data.yaml", imgsz=a.imgsz, epochs=a.epochs, patience=30, batch=32,
            project="/content/runs", name="v8n", exist_ok=True,
            hsv_h=0.015, hsv_s=0.6, hsv_v=0.4, degrees=8, translate=0.1, scale=0.5, fliplr=0.5,
            mosaic=1.0, close_mosaic=15, mixup=0.05)
best = YOLO("/content/runs/v8n/weights/best.pt")
report = {"dataset": stats}
for sp in ("val", "test"):
    try:
        m = best.val(data=f"{OUT}/data.yaml", split=sp, imgsz=a.imgsz, conf=0.25)
    except Exception as e:
        print("skip", sp, e)
        continue
    report[sp] = {"precision": round(float(m.box.mp), 3), "recall": round(float(m.box.mr), 3),
                  "mAP50": round(float(m.box.map50), 3), "mAP50_95": round(float(m.box.map), 3),
                  "per_class": {m.names[int(c)]: {"P": round(float(p), 3), "R": round(float(r), 3),
                                                  "mAP50": round(float(x), 3)}
                                for c, p, r, x in zip(m.box.ap_class_index, m.box.p, m.box.r, m.box.ap50)}}
json.dump(report, open("/content/runs/v8n/report.json", "w"), indent=2)
print("REPORT", json.dumps(report, indent=2))
best.export(format="ncnn", imgsz=a.imgsz)
shutil.make_archive("/content/aerothon_v8n_model", "zip", "/content/runs/v8n")
print("DONE -> download /content/aerothon_v8n_model.zip (best.pt, best_ncnn_model, report.json, plots)")
