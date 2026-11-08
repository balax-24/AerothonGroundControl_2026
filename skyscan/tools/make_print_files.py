"""Print files for a practice field (SAE AeroTHON 2026, organisers' Field Properties & Dimensions handout).

    python tools/make_print_files.py [out_dir]          (default: D:/Claude/Aerothon/print_v2)

Banner shops here measure in feet, so sizes are given in feet (the 1 m QR codes as 3.28 ft). Output:
    Mission2_Autonomous/   pattern codes like the organisers' sample (no white border), green entry + blue exit corridor boards, obstacle boards, start cards
    Mission1_Manual/       ground-zero target, observation boards
    Both_missions/         red zone, take-off pad
Each folder has its own ORDER_SHEET.pdf for the shop. Every file is a vector PDF at 1:1 size in
CMYK, plus a JPG copy. Each piece carries a small ID tag (e.g. M2-08) in its white border that
matches WHERE_EACH_BANNER_GOES.pdf (tools/make_field_plan.py).
"""
import os
import sys

import cv2
import numpy as np
import pymupdf

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from skyscan import pattern  # noqa: E402

MM = 72 / 25.4                       # PDF points per mm
INCH = 25.4
FT = 12 * INCH
OUT = sys.argv[1] if len(sys.argv) > 1 else "D:/Claude/Aerothon/print_v2"
DIRS = {"M2": "Mission2_Autonomous", "M1": "Mission1_Manual", "C": "Both_missions"}

# CMYK close to the organisers' colours; each sits inside the vision HSV ranges in config.yaml
# (green #00B140 hue ~73, blue #0000FF hue 100-130, red #FF0000 hue 0-6 / 172-180 in OpenCV units).
BLACK = (0.6, 0.4, 0.4, 1.0)         # rich black: deeper than K only on flex
WHITE = (0, 0, 0, 0)
GREEN = (1.0, 0.0, 0.64, 0.31)       # #00B140
RED = (0.0, 1.0, 1.0, 0.0)           # #FF0000
GREY = (0, 0, 0, 0.55)
TAG = (0, 0, 0, 0.3)
BLUE = (1.0, 0.8, 0.0, 0.0)          # #0000FF (pure C100 M100 prints violet)
YELLOW = (0.0, 0.1, 1.0, 0.0)

BANNER_BORDER = 1 * INCH             # handout: 1" white border on every foam board / banner
QR_M = 1.0                           # handout: QR print 1 m x 1 m, NO white border
SAMPLE_PNG = "D:/Claude/Aerothon/qr_sample/p10_img2.png"   # organisers' sample, handout slide 10
START_IS = 3                         # the start code is a copy of Q3 (any one of them works)

# (id, file name, w_ft, h_ft, qty, material, what it is) - filled in as files are made
ITEMS = []


def new_page(doc, w_mm, h_mm):
    return doc.new_page(width=w_mm * MM, height=h_mm * MM)


def rect(page, x, y, w, h, fill):
    page.draw_rect(pymupdf.Rect(x * MM, y * MM, (x + w) * MM, (y + h) * MM), color=None, fill=fill, width=0)


def text(page, x, y, s, size_mm, fill=GREY, font="hebo"):
    page.insert_text((x * MM, y * MM), s, fontsize=size_mm * MM / 0.72, fontname=font, color=fill)


def tag(page, w_mm, h_mm, ident, desc, size_mm=12):
    """Small ID tag in the bottom-left white border, so the team can match pieces to the guide."""
    text(page, size_mm * 0.6, h_mm - size_mm * 0.6, f"{ident}  {desc}", size_mm, TAG, "helv")


def code_images():
    """Q1 = the organisers' own sample (pattern only, no data); Q2-Q6 = codes in the same style
    (skyscan/pattern.demo_code). Grey 0 = ink, 2000 x 2000 px each."""
    imgs = []
    src = cv2.imread(SAMPLE_PNG, cv2.IMREAD_GRAYSCALE)
    if src is not None:
        _, bw = cv2.threshold(src, 200, 255, cv2.THRESH_BINARY_INV)
        ys, xs = np.nonzero(bw[30:-30, 30:-30])                # crop the slide's frame and shadow
        y0, y1, x0, x1 = ys.min() + 30, ys.max() + 30, xs.min() + 30, xs.max() + 30
        crop = cv2.resize(src[y0:y1 + 1, x0:x1 + 1], (2000, 2000), interpolation=cv2.INTER_CUBIC)
        imgs.append(np.where(crop < 170, 0, 255).astype(np.uint8))
    while len(imgs) < 6:
        imgs.append(np.where(pattern.demo_code(200 + len(imgs), 2000) < 170, 0, 255).astype(np.uint8))
    return imgs


def draw_code(page, x0, y0, size, img):
    """Vector copy of a binary code image: its ink outlines as filled polygons (even-odd, so the
    finder holes and the centre box stay white)."""
    s = size / img.shape[0]
    cnts, _ = cv2.findContours((img == 0).astype(np.uint8) * 255, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    sh = page.new_shape()
    for c in cnts:
        c = cv2.approxPolyDP(c, 1.5, True).reshape(-1, 2)
        if len(c) < 3:
            continue
        sh.draw_polyline([pymupdf.Point((x0 + x * s) * MM, (y0 + y * s) * MM) for x, y in c] + [pymupdf.Point((x0 + c[0][0] * s) * MM, (y0 + c[0][1] * s) * MM)])
    sh.finish(color=None, fill=BLACK, even_odd=True, closePath=True)
    sh.commit()


def save(doc, group, ident, name, w_ft, h_ft, qty, material, what, jpg_dpi=100):
    folder = os.path.join(OUT, DIRS[group])
    os.makedirs(folder, exist_ok=True)
    base = f"{ident}_{name}_{w_ft:g}x{h_ft:g}ft"
    doc.save(os.path.join(folder, base + ".pdf"), deflate=True)
    pix = doc[0].get_pixmap(dpi=jpg_dpi)
    pix.set_dpi(jpg_dpi, jpg_dpi)
    pix.save(os.path.join(folder, base + ".jpg"), jpg_quality=92)
    doc.close()
    ITEMS.append({"group": group, "id": ident, "file": base, "w": w_ft, "h": h_ft, "qty": qty,
                  "material": material, "what": what})


def qr_sheet(group, ident, name, img, label, code_mm, what, qty=1, material="Flex, matte"):
    """Just the code, edge to edge, exactly `code_mm` square: the handout says no white border.
    The ID goes on the back (see the order sheet), not on the code."""
    doc = pymupdf.open()
    p = new_page(doc, code_mm, code_mm)
    rect(p, 0, 0, code_mm, code_mm, WHITE)
    draw_code(p, 0, 0, code_mm, img)
    side_ft = round(code_mm / FT, 2)
    save(doc, group, ident, name, side_ft, side_ft, qty, material, f"{what} - write {ident} {label} on the back")


def banner(group, ident, name, w_ft, h_ft, fill, what, qty):
    doc = pymupdf.open()
    w, h = w_ft * FT, h_ft * FT
    p = new_page(doc, w, h)
    rect(p, 0, 0, w, h, WHITE)
    rect(p, BANNER_BORDER, BANNER_BORDER, w - 2 * BANNER_BORDER, h - 2 * BANNER_BORDER, fill)
    tag(p, w, h, ident, what, 11)
    save(doc, group, ident, name, w_ft, h_ft, qty, "Flex, matte, eyelets at the corners", what)


RZ_FT = 10 + 2 / 12                   # 10 ft red + 1" white border each side = 10 ft 2 in


def red_zone_page(doc, x_from_ft, w_ft):
    """The red zone (10 x 10 ft red + 1" white border), or a vertical slice of it."""
    side, edge = RZ_FT * FT, 1 * INCH
    p = new_page(doc, w_ft * FT, side)
    x0 = -x_from_ft * FT
    rect(p, 0, 0, w_ft * FT, side, WHITE)
    rect(p, x0 + edge, edge, 10 * FT, 10 * FT, RED)
    return p


def red_zone():
    what = 'Red zone, 10 x 10 ft red #FF0000 + 1" white border'
    side = round(RZ_FT, 2)
    doc = pymupdf.open()
    red_zone_page(doc, 0, RZ_FT)
    save(doc, "C", "C-01", "red_zone_FULL", side, side, 1, "Flex, matte, eyelets", what, jpg_dpi=30)
    half = RZ_FT / 2
    for part, x in (("LEFT_half", 0), ("RIGHT_half", half)):   # if the machine can't print 10 ft wide
        doc = pymupdf.open()
        red_zone_page(doc, x, half)
        save(doc, "C", "C-01", f"red_zone_{part}", round(half, 2), side, 1, "Flex, matte (only if 10 ft can't be printed in one piece)",
             f"Red zone {part.replace('_', ' ').lower()} (alternative to the full piece)", jpg_dpi=30)


def obstacle_board(w_ft=3.5, h_ft=6, qty=3):
    """Handout: 3 static obstacles inside the exit corridor, 3.5 ft wide x 6 ft tall boards on stands."""
    what = "Exit-corridor obstacle board (stand it upright on 2 feet)"
    doc = pymupdf.open()
    w, h = w_ft * FT, h_ft * FT
    p = new_page(doc, w, h)
    rect(p, 0, 0, w, h, WHITE)
    rect(p, 0, 0, w, 20, BLUE)
    rect(p, 0, h - 20, w, 20, BLUE)
    for i, line in enumerate(("AEROTHON 2026", "Branding", "Sponsor logos")):
        text(p, w * 0.12, h * 0.35 + i * 150, line, 70, BLUE)
    tag(p, w, h, "M2-12", what, 11)
    save(doc, "M2", "M2-12", "obstacle_board", w_ft, h_ft, qty, "Sunboard / foam board (rigid), on a stand", what)


def bullseye(side_ft=3.5):
    """Handout: red/white bullseye, 1 m across, for the Mission 1 payload placement zone."""
    what = "Mission 1 payload placement zone (red/white bullseye, 1 m across)"
    doc = pymupdf.open()
    side = side_ft * FT
    p = new_page(doc, side, side)
    rect(p, 0, 0, side, side, WHITE)
    c = pymupdf.Point(side / 2 * MM, side / 2 * MM)
    for r_mm, col in ((500, RED), (400, WHITE), (300, RED), (200, WHITE), (100, RED)):
        p.draw_circle(c, r_mm * MM, color=None, fill=col, width=0)
    tag(p, side, side, "M1-01", what, 14)
    save(doc, "M1", "M1-01", "ground_zero_target", side_ft, side_ft, 1, "Flex, matte", what)


def helipad(side_ft=4):
    what = "Take-off / landing pad (handout: podium 4 x 4 ft, 6 in high)"
    doc = pymupdf.open()
    side = side_ft * FT
    p = new_page(doc, side, side)
    rect(p, 0, 0, side, side, (0, 0, 0, 0.85))
    p.draw_circle(pymupdf.Point(side / 2 * MM, side / 2 * MM), 0.42 * side * MM, color=WHITE, width=25 * MM, fill=None)
    for x in (0.33, 0.59):
        rect(p, x * side, 0.27 * side, 0.08 * side, 0.46 * side, WHITE)
    rect(p, 0.33 * side, 0.46 * side, 0.34 * side, 0.08 * side, WHITE)
    text(p, 10, side - 10, "C-02  take-off / landing pad", 12, (0, 0, 0, 0.45), "helv")
    save(doc, "C", "C-02", "takeoff_pad", side_ft, side_ft, 1, "Flex, matte", what)


def observation_boards(w_ft=2, h_ft=3):
    """Mission 1 practice: the pilot calls out colour, shape and count from the FPV view."""
    rng = np.random.default_rng(2026)
    cols = {"red": RED, "blue": BLUE, "yellow": YELLOW, "green": GREEN, "black": BLACK}
    w, h = w_ft * FT, h_ft * FT
    answers = []
    for b in range(6):
        name = f"OBS-{chr(65 + b)}"
        doc = pymupdf.open()
        p = new_page(doc, w, h)
        rect(p, 0, 0, w, h, WHITE)
        kinds = rng.choice(["circle", "square", "triangle"], size=rng.integers(1, 3), replace=False)
        placed, desc = [], []
        for k in kinds:
            cname = rng.choice(list(cols))
            n = int(rng.integers(1, 5))
            desc.append(f"{n} {cname} {k}{'s' if n > 1 else ''}")
            for _ in range(n):
                s = 130
                for _try in range(300):
                    x, y = rng.uniform(40, w - 40 - s), rng.uniform(80, h - 60 - s)
                    if all(abs(x - a) > s + 25 or abs(y - b2) > s + 25 for a, b2 in placed):
                        placed.append((x, y))
                        break
                col = cols[cname]
                if k == "circle":
                    p.draw_circle(pymupdf.Point((x + s / 2) * MM, (y + s / 2) * MM), s / 2 * MM, color=None, fill=col, width=0)
                elif k == "square":
                    rect(p, x, y, s, s, col)
                else:
                    pts = [pymupdf.Point((x + s / 2) * MM, y * MM), pymupdf.Point((x + s) * MM, (y + s) * MM), pymupdf.Point(x * MM, (y + s) * MM)]
                    p.draw_polyline(pts + [pts[0]], color=None, fill=col, width=0, closePath=True)
        ident = f"M1-{b + 2:02d}"
        text(p, 25, 50, name, 25, GREY, "helv")
        tag(p, w, h, ident, f"{name} observation board", 10)
        save(doc, "M1", ident, f"observation_board_{name}", w_ft, h_ft, 1, "Sunboard (rigid) or flex on a stand", f"Observation board {name}")
        answers.append(f"{name} ({ident}): " + ", ".join(desc))
    with open(os.path.join(OUT, DIRS["M1"], "observation_boards_ANSWER_KEY.txt"), "w", encoding="utf-8") as f:
        f.write("Answer key - keep it away from the pilot and co-pilot.\n\n" + "\n".join(answers) + "\n")


def order_sheet(group, title, intro):
    items = [i for i in ITEMS if i["group"] == group]
    doc = pymupdf.open()
    p = doc.new_page(width=842, height=595)
    put = lambda x, y, s, size=9, font="helv", col=(0.1, 0.1, 0.1): p.insert_text((x, y), s, fontsize=size, fontname=font, color=col)
    put(36, 44, f"Flex printing order - {title}", 15, "hebo")
    put(36, 62, "Team Ignite Knights 4.0 - SAE AeroTHON 2026 practice field. Print every file at 100 % (actual size). Do not resize, crop or add margins.", 9)
    put(36, 76, intro, 9)
    cols = [62, 270, 72, 40, 60, 300]
    y = 102
    rows = [["ID", "File (PDF; a JPG copy is next to it)", "Size (ft)", "Qty", "Sq ft", "Material / finish"]]
    total = 0.0
    for i in items:
        sq = i["w"] * i["h"] * i["qty"]
        alt = "only if" in i["material"]
        if not alt:
            total += sq
        rows.append([i["id"], i["file"] + ".pdf", f"{i['w']:g} x {i['h']:g}", str(i["qty"]), f"{sq:g}" + (" (alt)" if alt else ""), i["material"]])
    for k, r in enumerate(rows):
        x = 36
        for w, c in zip(cols, r):
            put(x, y, c, 7.8, "hebo" if k == 0 else "helv")
            x += w
        if k == 0:
            p.draw_line((36, y + 4), (36 + sum(cols), y + 4), color=(0.5, 0.5, 0.5), width=0.5)
        y += 13
    y += 8
    put(36, y, f"Total about {total:g} sq ft of flex.", 10, "hebo")
    y += 20
    for s in ["Finish: MATTE flex, no lamination. Glossy flex reflects the sun into the drone's camera.",
              "Colours: green #00B140 (C100 M0 Y64 K31); blue #0000FF (C100 M80 Y0 K0); red #FF0000 (C0 M100 Y100 K0); black = rich black C60 M40 Y40 K100.",
              "Keep the 1 inch white borders on the boards and the red zone. QR codes: NO border, print edge to edge. Eyelets: 4 corners on the boards and the red zone.",
              "Each piece has a small grey ID (e.g. M2-08) in its border - please leave it, we use it to set the field up."]:
        put(36, y, s, 9)
        y += 14
    doc.save(os.path.join(OUT, DIRS[group], f"ORDER_SHEET_{DIRS[group]}.pdf"))
    doc.close()


def main():
    os.makedirs(OUT, exist_ok=True)
    mods = code_images()
    # ---- Mission 2: autonomous ----
    for i, m in enumerate(mods, 1):
        qr_sheet("M2", f"M2-{i:02d}", f"QR_Q{i}", m, f"Q{i}", QR_M * 1000,
                 "Destination code Q1 = the organisers' SAMPLE" if i == 1 else f"Destination code Q{i} (organisers' style)")
    qr_sheet("M2", "M2-07", "QR_START", mods[START_IS - 1], "START", QR_M * 1000, f"Start QR code (same pattern as Q{START_IS})")
    banner("M2", "M2-08", "green_arch", 11.5, 1.5, GREEN, "Green board - across the top of the ENTRY corridor opening", 1)
    banner("M2", "M2-09", "green_ground", 11.5, 1, GREEN, "Green board - on the ground at the ENTRY corridor opening", 1)
    banner("M2", "M2-10", "blue_arch", 11.5, 1.5, BLUE, "Blue board - across the top of the EXIT corridor opening", 1)
    banner("M2", "M2-11", "blue_ground", 11.5, 1, BLUE, "Blue board - on the ground at the EXIT corridor opening", 1)
    obstacle_board()
    for i, m in enumerate(mods, 1):          # optional: smaller start codes, to change the target between runs
        qr_sheet("M2", f"M2-13{chr(96 + i)}", f"start_card_Q{i}", m, f"START=Q{i}", 610,
                 f"Optional start card = Q{i} (to change the target)", material="Flex or sunboard (optional)")
    # ---- Mission 1: manual ----
    bullseye()
    observation_boards()
    # ---- both missions ----
    red_zone()
    helipad()

    order_sheet("M2", "Mission 2 (Autonomous)", "Codes are pattern-only (like the organisers' sample), exactly 1 m x 1 m (3.28 ft), NO white border - do not add one. Boards: plain colour, 1 inch white border.")
    order_sheet("M1", "Mission 1 (Manual)", "Ground-zero target and the observation boards for the manual course.")
    order_sheet("C", "Both missions", "One red zone and one take-off pad - used on both fields. Print the red zone as ONE 10 ft 2 in square piece, or as two halves if the machine can't.")
    for i in ITEMS:
        print(f"{DIRS[i['group']]}/{i['file']}.pdf")


if __name__ == "__main__":
    main()
