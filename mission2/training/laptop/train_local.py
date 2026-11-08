"""Ignite Knights 4.0 - YOLOv8n training on a Windows laptop with an NVIDIA GPU (RTX 4050).

REAL images: drone / FPV racing gates + QR codes, downloaded from Roboflow Universe (labelled, CC BY 4.0
mostly - credit "Roboflow Universe datasets" in your report).
SYNTHETIC images: AeroTHON objects at exact rulebook sizes (synth.py) incl. 1 m QR boards seen from 2.5-12 m.

Final classes:  0 obstacle   1 gate   2 gate_square   3 qr

Started by run_training.bat. Everything is written to .\\work\\  - result: .\\work\\aerothon_v8n_model.zip
"""
import argparse
import glob
import json
import os
import random
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")
OUT = os.path.join(WORK, "merged")
NAMES = ["obstacle", "gate", "gate_square", "qr"]

GATE_SETS = [  # real drone / FPV racing gate datasets (Roboflow Universe, checked 25 Oct 2026)
    "maksim-isayenka-6bugh/racing-gate", "maksim-isayenka-6bugh/racing-gate-pose",
    "catdetector-n8q8u/drone-racing-fp7h6", "droneracing-wbcho/drone-racing-w12mm",
    "research-l313b/gate-jdfhj", "airsim-gate/airsim-drone-gate", "lebeast/fpv-gate-detection-g5tsl",
    "therealspotter/fpv-gate-pose-detection", "gate-detection/gate-detection-skm4m",
    "aims-jfby6/drone-racing-wuatr", "aims-akfyb/drone-racing-okmii",
]
QR_SETS = [    # real QR code photos (many angles, distances, lighting)
    "lihang-xu/qr-code-oerhe", "krkkale-niversitesi-pnmrg/qr-code-ee1km",
    "class-akmwv/qr-code-80bee", "petrecognition/qr-code-g5n7b",
]
GATE_WORDS = ("gate", "ring", "hoop", "racing")
SQUARE_WORDS = ("square", "rect", "box", "tunnel")
SYN_MAP = {0: 0, 1: 1, 2: 1, 3: 2, 4: 1, 5: 3}   # synth: obstacle, ring, semicircle, square, hexagon, qr


def log(*a):
    print(time.strftime("[%H:%M:%S]"), *a, flush=True)


def copy_pair(img, lab, sp, prefix, remap, keypoint=False):
    lines = []
    if os.path.exists(lab):
        for ln in open(lab, encoding="utf-8", errors="ignore"):
            p = ln.split()
            if len(p) < 5:
                continue
            try:
                new = remap(int(float(p[0])))
            except ValueError:
                continue
            if new is None:
                continue
            if len(p) > 5 and not keypoint:                     # polygon -> box
                xs, ys = list(map(float, p[1::2])), list(map(float, p[2::2]))
                cx, cy, w, h = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys)
                lines.append(f"{new} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}")
            else:
                lines.append(f"{new} " + " ".join(p[1:5]))
    base = prefix + os.path.splitext(os.path.basename(img))[0][:80]
    ext = os.path.splitext(img)[1].lower()
    shutil.copy(img, os.path.join(OUT, "images", sp, base + ext))
    with open(os.path.join(OUT, "labels", sp, base + ".txt"), "w") as fh:
        fh.write("\n".join(lines) + ("\n" if lines else ""))
    return len(lines)


def download_real(api_key, stats, max_per_set):
    import yaml
    try:
        from roboflow import Roboflow
        rf = Roboflow(api_key=api_key)
    except Exception as e:
        log(f"Roboflow not reachable ({e}) - using only datasets already in work\\rf")
        rf = None
    for k, spec in enumerate(GATE_SETS + QR_SETS):
        is_qr = spec in QR_SETS
        ws, proj = spec.split("/")[:2]
        loc = os.path.join(WORK, "rf", f"{k:02d}_{proj}")
        try:
            if not os.path.exists(os.path.join(loc, "data.yaml")):
                if rf is None:
                    raise RuntimeError("not downloaded")
                project = rf.workspace(ws).project(proj)
                ver = max(int(v.version) for v in project.versions())
                log(f"download {spec} v{ver}")
                project.version(ver).download("yolov8", location=loc)
            kp = "pose" in proj or "keypoint" in proj
            y = yaml.safe_load(open(os.path.join(loc, "data.yaml"), encoding="utf-8"))
            src = y["names"] if isinstance(y["names"], list) else [y["names"][i] for i in sorted(y["names"])]
        except Exception as e:
            log(f"  SKIPPED {spec}: {e}")
            continue

        def remap(c, src=src, is_qr=is_qr):
            if c >= len(src):
                return None
            n = str(src[c]).lower()
            if is_qr:
                return 3 if "qr" in n else None
            if not any(w in n for w in GATE_WORDS):
                return None
            return 2 if any(w in n for w in SQUARE_WORDS) else 1

        imgs = []
        for split_dir, sp in (("train", "train"), ("valid", "val"), ("test", "test")):
            imgs += [(im, sp) for im in glob.glob(os.path.join(loc, split_dir, "images", "*"))]
        random.Random(k).shuffle(imgs)
        imgs = imgs[:max_per_set]                                  # keep sets balanced
        nb = 0
        for im, sp in imgs:
            lab = os.path.join(os.path.dirname(os.path.dirname(im)), "labels",
                               os.path.splitext(os.path.basename(im))[0] + ".txt")
            nb += copy_pair(im, lab, sp, f"rf{k:02d}_", remap, kp)
        key = "real_qr" if is_qr else "real_gate"
        stats[key + "_images"] += len(imgs)
        stats[key + "_boxes"] += nb
        stats["sources"].append({"dataset": spec, "images": len(imgs), "boxes": nb, "classes": src})
        log(f"  {spec}: {len(imgs)} images, {nb} boxes kept")


def make_synth(n, stats):
    root = os.path.join(WORK, "synth")
    if not os.path.exists(os.path.join(root, "data.yaml")):
        log(f"generating {n} synthetic images (4 parallel jobs) ...")
        jobs = [subprocess.Popen([sys.executable, os.path.join(HERE, "synth.py"), "--out", root,
                                  "--n", str(n // 4), "--seed", str(sd), "--topdown", "0.35"]) for sd in (1, 2, 3, 4)]
        for j in jobs:
            j.wait()
    for sp in ("train", "val", "test"):
        for img in glob.glob(os.path.join(root, "images", sp, "*.jpg")):
            lab = os.path.join(root, "labels", sp, os.path.splitext(os.path.basename(img))[0] + ".txt")
            stats["synth_boxes"] += copy_pair(img, lab, sp, "syn_", lambda c: SYN_MAP.get(c))
            stats["synth_images"] += 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--api-key", required=True)
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--synth", type=int, default=4000)
    ap.add_argument("--max-per-set", type=int, default=1200)
    ap.add_argument("--name", default="v8n", help="run name -> work/runs/<name> (use a new name per run)")
    ap.add_argument("--weights", default="yolov8n.pt", help="start weights, e.g. work/runs/v8n/weights/best.pt")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--reuse-data", action="store_true", help="skip download/merge, reuse work/merged")
    a = ap.parse_args()

    import torch
    dev = 0 if torch.cuda.is_available() else "cpu"
    log("GPU:", torch.cuda.get_device_name(0) if dev == 0 else "NONE - training on CPU will be very slow")
    if a.reuse_data and os.path.exists(os.path.join(OUT, "data.yaml")):
        log("reusing existing work/merged dataset")
        return train(a, dev, {"reused": True})
    if os.path.exists(OUT):
        shutil.rmtree(OUT)
    for sp in ("train", "val", "test"):
        os.makedirs(os.path.join(OUT, "images", sp))
        os.makedirs(os.path.join(OUT, "labels", sp))
    stats = {"real_gate_images": 0, "real_gate_boxes": 0, "real_qr_images": 0, "real_qr_boxes": 0,
             "synth_images": 0, "synth_boxes": 0, "sources": []}
    download_real(a.api_key, stats, a.max_per_set)
    make_synth(a.synth, stats)
    with open(os.path.join(OUT, "data.yaml"), "w") as fh:
        fh.write(f"path: {OUT}\ntrain: images/train\nval: images/val\ntest: images/test\nnames:\n" +
                 "".join(f"  {i}: {n}\n" for i, n in enumerate(NAMES)))
    for sp in ("train", "val", "test"):
        stats[f"{sp}_images"] = len(os.listdir(os.path.join(OUT, "images", sp)))
    log("DATASET", json.dumps({k: v for k, v in stats.items() if k != "sources"}))
    train(a, dev, stats)


def train(a, dev, stats):
    from ultralytics import YOLO
    model = YOLO(a.weights)
    model.train(data=os.path.join(OUT, "data.yaml"), imgsz=a.imgsz, epochs=a.epochs, patience=15, batch=a.batch,
                device=dev, workers=4, project=os.path.join(WORK, "runs"), name=a.name, exist_ok=True, seed=a.seed,
                hsv_h=0.015, hsv_s=0.6, hsv_v=0.4, degrees=8, translate=0.1, scale=0.5, fliplr=0.5,
                mosaic=1.0, close_mosaic=10, mixup=0.05, amp=True)
    wdir = os.path.join(WORK, "runs", a.name)
    best = YOLO(os.path.join(wdir, "weights", "best.pt"))
    report = {"dataset": stats, "model": "YOLOv8n", "imgsz": a.imgsz, "epochs_max": a.epochs}
    for sp in ("val", "test"):
        m = best.val(data=os.path.join(OUT, "data.yaml"), split=sp, imgsz=a.imgsz, conf=0.25, device=dev,
                     project=os.path.join(WORK, "runs"), name=f"eval_{a.name}_{sp}", exist_ok=True)
        report[sp] = {"precision": round(float(m.box.mp), 3), "recall": round(float(m.box.mr), 3),
                      "mAP50": round(float(m.box.map50), 3), "mAP50_95": round(float(m.box.map), 3),
                      "per_class": {m.names[int(c)]: {"P": round(float(p), 3), "R": round(float(r), 3),
                                                      "mAP50": round(float(x), 3)}
                                    for c, p, r, x in zip(m.box.ap_class_index, m.box.p, m.box.r, m.box.ap50)}}
    json.dump(report, open(os.path.join(wdir, "report.json"), "w"), indent=2)
    log("REPORT\n" + json.dumps({k: v for k, v in report.items() if k != "dataset"}, indent=2))
    for fmt in ("ncnn", "onnx"):
        try:
            best.export(format=fmt, imgsz=a.imgsz)
        except Exception as e:
            log(f"export {fmt} failed: {e}")
    shutil.make_archive(os.path.join(WORK, f"aerothon_{a.name}_model"), "zip", wdir)
    log(r"DONE -> work\aerothon_v8n_model.zip  (weights\best.pt, weights\best_ncnn_model, report.json, plots)")
    log(r"Copy weights\best_ncnn_model to the Pi:  ~/aerothon_m2/models/best_ncnn_model")


if __name__ == "__main__":
    main()
