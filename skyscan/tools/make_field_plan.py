"""WHERE_EACH_BANNER_GOES.pdf: which printed piece goes where on the practice fields.

    python tools/make_print_files.py      (first - this guide shows thumbnails of those files)
    python tools/make_field_plan.py [out_dir]          (default: D:/Claude/Aerothon/print_v2)

Every piece carries an ID tag (M2-08, C-01 ...) in its border (codes: on the back); the drawings
and tables use the same IDs. Sizes follow the organisers' handout of 25 Oct 2026.
"""
import glob
import os
import sys

import pymupdf

OUT = sys.argv[1] if len(sys.argv) > 1 else "D:/Claude/Aerothon/print_v2"
A4L = (842, 595)                        # landscape, points
INK, MUTED = (0.1, 0.1, 0.1), (0.45, 0.45, 0.45)
RED, GREEN, BLUE, ORANGE = (0.85, 0.1, 0.12), (0.0, 0.6, 0.27), (0.2, 0.4, 0.8), (0.95, 0.55, 0.2)
CALLOUT = (0.55, 0.1, 0.6)


def txt(p, x, y, s, size=9, col=INK, font="helv"):
    p.insert_text((x, y), s, fontsize=size, fontname=font, color=col)


def wrap(p, x, y, s, width_pt, size=7.6, lh=10, font="helv", col=INK):
    """Simple word wrap; returns the y below the text."""
    line = ""
    for word in s.split():
        trial = (line + " " + word).strip()
        if pymupdf.get_text_length(trial, fontname=font, fontsize=size) > width_pt and line:
            txt(p, x, y, line, size, col, font)
            y += lh
            line = word
        else:
            line = trial
    if line:
        txt(p, x, y, line, size, col, font)
        y += lh
    return y


def header(p, title, sub):
    txt(p, 36, 40, title, 15, INK, "hebo")
    wrap(p, 36, 57, sub, 770, 8.6, 11)


def thumb(p, rect, ident):
    """Small picture of the printed file with this ID (first match)."""
    files = sorted(glob.glob(os.path.join(OUT, "*", f"{ident}_*.pdf")))
    files = [f for f in files if "half" not in f] or files
    if not files:
        return
    src = pymupdf.open(files[0])
    p.show_pdf_page(rect, src, 0, keep_proportion=True)
    p.draw_rect(rect, color=(0.8, 0.8, 0.8), width=0.4)
    src.close()


class Plan:
    """Top view in metres. x = forward (away from take-off), y = left."""

    def __init__(self, p, x0, y0, scale):
        self.p, self.x0, self.y0, self.s = p, x0, y0, scale

    def pt(self, x, y):
        return pymupdf.Point(self.x0 + x * self.s, self.y0 - y * self.s)

    def rect(self, x, y, w, h, fill=None, col=INK, width=0.8, dashes=None):
        self.p.draw_rect(pymupdf.Rect(self.pt(x, y + h), self.pt(x + w, y)), color=col, fill=fill, width=width, dashes=dashes)

    def line(self, a, b, col=INK, width=1.6):
        self.p.draw_line(self.pt(*a), self.pt(*b), color=col, width=width)

    def label(self, x, y, s, size=7, col=INK, font="helv"):
        q = self.pt(x, y)
        self.p.insert_text((q.x, q.y), s, fontsize=size, fontname=font, color=col)

    def callout(self, x, y, ident, dx=0.0, dy=0.0):
        """Purple ID bubble at (x+dx, y+dy) with a leader line to (x, y)."""
        a, b = self.pt(x, y), self.pt(x + dx, y + dy)
        if dx or dy:
            self.p.draw_line(a, b, color=CALLOUT, width=0.6)
        w = pymupdf.get_text_length(ident, "hebo", 7) + 6
        r = pymupdf.Rect(b.x - w / 2, b.y - 6, b.x + w / 2, b.y + 5)
        self.p.draw_rect(r, color=CALLOUT, fill=(1, 1, 1), width=0.8)
        self.p.insert_text((r.x0 + 3, r.y1 - 2.5), ident, fontsize=7, fontname="hebo", color=CALLOUT)


def table(p, y, rows, ids_with_thumbs=True, row_h=44, after=None):
    """rows: (id, name, size, where). Thumbnail column on the left."""
    x_th, x_id, x_name, x_where = 36, 84, 128, 300
    txt(p, x_id, y, "ID", 8, INK, "hebo")
    txt(p, x_name, y, "Piece (size)", 8, INK, "hebo")
    txt(p, x_where, y, "Where it goes and how", 8, INK, "hebo")
    p.draw_line((36, y + 4), (806, y + 4), color=MUTED, width=0.5)
    y += 10
    thumbs = []
    for ident, name, size, where in rows:
        if ids_with_thumbs:
            thumbs.append((pymupdf.Rect(x_th, y, x_th + 40, y + row_h - 6), ident))
        txt(p, x_id, y + 10, ident, 8.5, CALLOUT, "hebo")
        yy = wrap(p, x_name, y + 10, name, 165, 7.8, 10, "hebo")
        txt(p, x_name, yy, size, 7.6, MUTED)
        wrap(p, x_where, y + 10, where, 500, 7.6, 10)
        y += row_h
        p.draw_line((36, y - 3), (806, y - 3), color=(0.88, 0.88, 0.88), width=0.4)
    if after:                          # more text below the table, also before the thumbnails
        y = after(y)
    for r, ident in thumbs:            # last: embedding other PDFs would disturb the page's fonts
        thumb(p, r, ident)
    return y


# ------------------------------------------------------------------ Mission 2
# Same geometry as config.yaml (organisers' handout, 25 Oct): x = forward from the take-off point,
# y = left. Entry corridor (green) on the left, exit corridor (blue, obstacles) on the right.
W, L, X0 = 3.5, 6.7, 2.0                    # corridor width (11.5 ft), wall length (22 ft), entry x
YF, YR = 2.2, -2.2                          # corridor centre lines
XE = X0 + L
OBST = ((7.2, YR + W / 2 - 0.535), (5.3, YR), (3.4, YR - W / 2 + 0.535))   # 3 boards, 3.5 ft wide
DZ = (12.0, -15.0, 40.0, 30.0)              # delivery zone x, y, length, width
QRS = ((17, -9), (46, -12), (22, 3), (34, 10), (44, 6), (28, -4))
RZ = (36.5, -11.0)                          # red zone corner (10 ft = 3.05 m square)
GREEN_C, BLUE_C = (0.0, 0.694, 0.251), (0.0, 0.0, 1.0)    # #00B140, #0000FF
RED_C = (1.0, 0.0, 0.0)                                    # #FF0000
GATE = (0.0, 0.45, 0.75)


def m2_layout(doc):
    p = doc.new_page(width=A4L[0], height=A4L[1])
    header(p, "Mission 2 (Autonomous) - where each piece goes (top view, to scale)",
           "Organisers' handout (25 Oct) sizes. Purple boxes = the ID on each printed piece. The drone flies out through the ENTRY corridor "
           "(green boards) and back through the EXIT corridor (blue boards, 3 obstacles). Move the codes and the red zone between runs - the "
           "organisers place them differently for every team.")
    P = Plan(p, 70, 300, 12.5)
    P.rect(-4, -16, 58, 32, None, MUTED, 0.6, "[4 3] 0")
    P.label(14.0, -15.6, "geofence = whole field: record 6-8 corners with the drone (Field Setup app -> Record)", 6.5, MUTED)
    P.rect(-0.61, -0.61, 1.22, 1.22, (0.95, 0.67, 0.53), INK, 0.6)
    P.callout(0, -0.61, "C-02", -0.5, -2.4)
    P.rect(0.5, -0.5, 1.0, 1.0, None, INK, 1.0)
    P.callout(1.0, 0.5, "M2-07", -2.4, 2.4)
    P.label(-3.7, -4.3, "take-off / landing", 6, MUTED)
    for yc in (YF, YR):
        for yw in (yc - W / 2, yc + W / 2):
            P.line((X0, yw), (XE, yw), INK, 2.0)
    P.label(X0 + 0.3, YF - 0.2, "ENTRY", 6.5, GREEN_C, "hebo")
    P.label(X0 + 0.3, YR - 0.2, "EXIT", 6.5, BLUE_C, "hebo")
    for ox, oy in OBST:
        P.rect(ox - 0.05, oy - 0.535, 0.1, 1.07, (0.5, 0.5, 0.5), INK, 0.8)
    P.callout(OBST[1][0], OBST[1][1] - 0.535, "M2-12", 0, -3.2)
    P.rect(X0 - 0.45, YF - W / 2, 0.3, W, GREEN_C, GREEN_C)
    P.line((X0, YF - W / 2), (X0, YF + W / 2), GREEN_C, 3.5)
    P.callout(X0 - 0.3, YF + W / 2, "M2-09", -1.6, 2.0)
    P.callout(X0, YF + W / 2, "M2-08", 1.4, 2.0)
    P.rect(XE + 0.15, YR - W / 2, 0.3, W, BLUE_C, BLUE_C)
    P.line((XE, YR - W / 2), (XE, YR + W / 2), BLUE_C, 3.5)
    P.callout(XE + 0.3, YR - W / 2, "M2-11", 1.6, -2.0)
    P.callout(XE, YR - W / 2, "M2-10", -1.4, -2.0)
    P.rect(*DZ, None, (0.2, 0.4, 0.8), 1.0, "[2 2] 0")
    P.label(DZ[0] + 0.4, DZ[1] + DZ[3] + 0.5, "delivery zone 40 x 30 m (131 x 98 ft)", 7, (0.2, 0.4, 0.8), "hebo")
    for i, (qx, qy) in enumerate(QRS, 1):
        P.rect(qx - 0.5, qy - 0.5, 1.0, 1.0, INK, INK)
        P.callout(qx + 0.5, qy + 0.5, f"M2-0{i}", 1.4, 1.0)
    P.rect(RZ[0], RZ[1], 3.05, 3.05, RED_C, RED_C)
    P.callout(RZ[0] + 3.05, RZ[1] + 3.05, "C-01", 1.6, 1.2)
    P.label(RZ[0], RZ[1] - 0.9, "red zone 10 x 10 ft", 6.5, RED_C, "hebo")
    P.line((0, -14.5), (5, -14.5), INK, 1.2)
    P.label(0, -15.4, "5 m (16 ft)", 7)
    y = 512
    for t in ["Entry corridor (forward lap, no obstacles): GREEN arch board M2-08 across the top of its take-off-side opening + GREEN ground board M2-09 on the ground in front of it.",
              "Exit corridor (return lap, 3 obstacle boards M2-12): BLUE arch board M2-10 across the top of its DELIVERY-side opening + BLUE ground board M2-11 in front of it.",
              "Then record the 4 corridor points and the fence with the Field Setup app - the drone flies the points you record, so the exact spacing above is not critical."]:
        y = wrap(p, 36, y, t, 770, 8.4, 11)


def m2_corridor_detail(doc):
    p = doc.new_page(width=A4L[0], height=A4L[1])
    header(p, "Mission 2 - the corridor openings and the obstacles, close up",
           "Left: front views, what the drone sees as it arrives at each corridor opening (4 m out, 5 m up, camera tilted 25 deg down). "
           "Right: top view of the exit corridor with the obstacle boards. All sizes from the organisers' handout.")
    s = 46
    for k, (title, col, name, arch, ground) in enumerate((
            ("ENTRY corridor - take-off side opening", GREEN_C, "green #00B140", "M2-08", "M2-09"),
            ("EXIT corridor - delivery side opening", BLUE_C, "blue #0000FF", "M2-10", "M2-11"))):
        ox, oy = 60, 255 + k * 205
        txt(p, ox, oy - 2.44 * s - 46, title, 10, INK, "hebo")
        for xw in (0, W):
            p.draw_rect(pymupdf.Rect(ox + xw * s - 3, oy - 2.44 * s, ox + xw * s + 3, oy), color=INK, fill=(0.85, 0.85, 0.85))
        p.draw_line((ox - 25, oy), (ox + W * s + 25, oy), color=INK, width=1.2)
        a = pymupdf.Rect(ox - 3, oy - 2.44 * s - 0.457 * s, ox + W * s + 3, oy - 2.44 * s)
        p.draw_rect(a, color=(0.7, 0.7, 0.7), fill=(1, 1, 1), width=0.5)
        p.draw_rect(pymupdf.Rect(a.x0 + 1.2, a.y0 + 1.2, a.x1 - 1.2, a.y1 - 1.2), color=None, fill=col)
        g = pymupdf.Rect(ox - 3, oy + 6, ox + W * s + 3, oy + 6 + 0.305 * s)
        p.draw_rect(g, color=(0.7, 0.7, 0.7), fill=(1, 1, 1), width=0.5)
        p.draw_rect(pymupdf.Rect(g.x0 + 1.2, g.y0 + 1.2, g.x1 - 1.2, g.y1 - 1.2), color=None, fill=col)
        tx = ox + W * s + 34
        txt(p, tx, oy - 2.44 * s - 10, f"{arch}  {name} arch board 11.5 x 1.5 ft", 7.5, CALLOUT, "hebo")
        txt(p, tx, oy - 2.44 * s + 1, "across the TOP of the opening, tied to the", 7.2)
        txt(p, tx, oy - 2.44 * s + 11, "two wall ends, colour facing out", 7.2)
        txt(p, tx, oy + 14, f"{ground}  {name} ground board 11.5 x 1 ft", 7.5, CALLOUT, "hebo")
        txt(p, tx, oy + 25, "flat on the ground at the opening, long side", 7.2)
        txt(p, tx, oy + 35, "across, pegged at the eyelets", 7.2)
        txt(p, ox + 8, oy - 1.0 * s, "walls 8 ft (2.44 m)", 7, MUTED)
        txt(p, ox + 8, oy - 0.25 * s, "11.5 ft (3.5 m) between walls", 7, MUTED)
    S = 44
    ox, oy = 480, 150
    txt(p, ox, oy - 14, "EXIT corridor, top view (drone flies right -> left on the way home)", 9, INK, "hebo")
    p.draw_line((ox, oy), (ox + L * S, oy), color=INK, width=2.2)
    p.draw_line((ox, oy + W * S), (ox + L * S, oy + W * S), color=INK, width=2.2)
    for ox_m, oy_m in OBST:
        x = ox + (ox_m - X0) * S
        yc = oy + (YR + W / 2 - oy_m) * S
        p.draw_rect(pymupdf.Rect(x - 3, yc - 0.535 * S, x + 3, yc + 0.535 * S), color=INK, fill=(0.45, 0.45, 0.45))
    p.draw_rect(pymupdf.Rect(ox + L * S + 4, oy, ox + L * S + 4 + 0.3 * S, oy + W * S), color=None, fill=BLUE_C)
    txt(p, ox + L * S - 40, oy + W * S + 14, "blue boards here", 7, BLUE_C, "hebo")
    txt(p, ox, oy + W * S + 14, "take-off side", 7, MUTED)
    y = oy + W * S + 36
    for t in ["M2-12: three boards 3.5 ft wide x 6 ft tall (1.07 x 1.83 m), standing upright on their feet, flat face across the corridor.",
              "Practise all three cases: against the left wall, dead centre (leaves 1.21 m each side - the hardest), against the right wall. "
              "The drone needs about 1.0 m to pass (0.88 m prop tip to tip).",
              "Space them 1.5-2.5 m apart along the 22 ft corridor. The organisers' sketch also shows them staggered.",
              "Fly height in the corridors is 1.4 m (below the 8 ft walls and the 6 ft boards, so the rangefinder sees them) - confirm at registration."]:
        y = wrap(p, ox, y, t, 340, 7.6, 10)
    y = 552
    for t in ["Every board has a 1 inch white border (handout). The arch boards sit on top of the 8 ft walls, so the drone sees them above the opening while it lines up from 5 m.",
              "Colours from the handout: green #00B140, blue #0000FF, red zone #FF0000 - the drone's colour detectors are tuned to these."]:
        y = wrap(p, 36, y, t, 770, 8.4, 11)


def m2_table(doc):
    p = doc.new_page(width=A4L[0], height=A4L[1])
    header(p, "Mission 2 - every piece, where it goes",
           "Codes and the red zone lie flat. Peg or weigh only the edges - never cover the pattern or the colour. Codes have NO white border, by the handout.")
    rows = [("C-02", "Take-off / landing pad", "4 x 4 ft (folder Both_missions)", "Flat (the organisers' podium is 4 x 4 ft, 6 in high). The drone takes off and must land back here."),
            ("M2-07", "START code", "1 m x 1 m, no border", "Flat at the take-off point, 1 m (3.3 ft) in front of the pad, any rotation. It has Q3's pattern, so Q3 is the target - lay an M2-13 card over it to practise another target."),
            ("M2-08", "Green arch board + M2-09 green ground board", "11.5 x 1.5 ft and 11.5 x 1 ft", "ENTRY corridor, take-off side opening: arch across the top of the walls, ground board flat in front of the opening."),
            ("M2-10", "Blue arch board + M2-11 blue ground board", "11.5 x 1.5 ft and 11.5 x 1 ft", "EXIT corridor, delivery side opening (where the drone comes back in): arch across the top, ground board flat in front."),
            ("M2-12", "Obstacle boards  (x3)", "3.5 x 6 ft each", "Standing upright inside the EXIT corridor only, 1.5-2.5 m apart: one against each wall and one in the middle (see page 2)."),
            ("M2-01", "Codes Q1-Q6  (M2-01 ... M2-06)", "1 m x 1 m each, no border", "Q1 is the organisers' own SAMPLE, Q2-Q6 are in the same style. Use 5 in the delivery zone (the handout says 5), at least 4 m apart and 1.5 m from the zone edge and the red zone. Any rotation. Move them every run."),
            ("C-01", "Red zone", "10 x 10 ft + 1 in border", "Flat inside the delivery zone, at least 2 m from any code, ideally between codes so the drone has to fly around it. Move it every run."),
            ("M2-13a", "Start cards Q1-Q6 (optional)", "0.61 m (2 ft) each", "Lay one over the START code to change which code is the target.")]
    table(p, 80, rows, row_h=50)


# ------------------------------------------------------------------ Mission 1
def m1_layout(doc):
    p = doc.new_page(width=A4L[0], height=A4L[1])
    header(p, "Mission 1 (Manual) - suggested practice course (top view)",
           "Order from the organisers' slide: air gate, red zone, open tunnel, observation zone, double hexagon gate, gate chicane, payload delivery, "
           "then the return lap to the start. Gates and tunnel frames are built (PVC), not printed; sizes from the handout.")
    P = Plan(p, 115, 300, 13)
    P.rect(-6.5, -6.5, 1.52, 1.52, (0.75, 0.0, 0.0))
    P.label(-6.6, -7.3, "pilot stage 5 x 5 ft, 2.5 ft high", 6.3)
    P.rect(-0.61, -0.61, 1.22, 1.22, (0.95, 0.67, 0.53), INK, 0.6)
    P.callout(0, 0.61, "C-02", 0, 1.6)
    P.p.draw_circle(P.pt(4, 0), 0.61 * 13, color=GATE, width=2)
    P.label(3.0, 1.2, "air gate 4 ft", 6.5)
    P.rect(8.0, -1.6, 3.05, 3.05, RED_C, RED_C)
    P.callout(11.05, 1.45, "C-01", 1.0, 1.4)
    for x in (13.5, 15, 16.5):
        P.rect(x - 0.15, -0.61, 0.3, 1.22, None, GATE, 1.6)
    P.label(13.0, 1.2, "open tunnel 4 x 4 ft x3", 6.5)
    P.rect(20.6, 1.6, 1.83, 1.83, (0.95, 0.95, 0.95), INK, 0.8)
    P.label(19.4, 4.0, "observation podium 6 x 6 ft", 6.5)
    P.callout(21.5, 1.6, "M1-02", 0, -1.4)
    for x, y in ((27, -1.5), (31, 1.5)):
        P.rect(x - 0.15, y - 0.61, 0.3, 1.22, None, GATE, 1.6)
    P.label(26.0, 2.6, "hexagon gates 4 ft x2", 6.5)
    for x, y in ((35, -1.4), (38, 1.4), (41, -1.4)):
        P.rect(x - 0.15, y - 0.61, 0.3, 1.22, None, GATE, 1.6)
    P.label(35.0, 2.6, "air gates 4 ft wide x 4-5 ft", 6.5)
    P.p.draw_circle(P.pt(47, 0), 0.5 * 13, color=RED_C, fill=(1, 1, 1), width=3)
    P.p.draw_circle(P.pt(47, 0), 0.1 * 13, color=RED_C, fill=RED_C)
    P.callout(47, -0.5, "M1-01", 0, -1.6)
    P.line((0, -9), (5, -9), INK, 1.2)
    P.label(0, -9.8, "5 m (16 ft)", 7)


def m1_table(doc):
    p = doc.new_page(width=A4L[0], height=A4L[1])
    header(p, "Mission 1 - every piece, where it goes", "")
    rows = [("C-02", "Take-off / landing pad", "4 x 4 ft (folder Both_missions)", "Flat at the start, in front of the pilot stage. Take off and do the final landing here."),
            ("M1-01", "Payload placement bullseye", "1 m red/white rings on 3.5 x 3.5 ft", "Flat at the end of the course. The payload goes on the red centre. Peg the corners."),
            ("M1-02", "Observation boards OBS-A ... OBS-F  (M1-02 ... M1-07)", "2 x 3 ft each", "On or beside a 6 x 6 ft, 1.5 ft high platform, out of the pilot's direct view. Use 3 per run and swap. The co-pilot reads colour, shape and count from the FPV screen; check against observation_boards_ANSWER_KEY.txt."),
            ("C-01", "Red zone", "10 x 10 ft + 1 in border", "Flat beside the course after the air gate, so the pilot has to route around it. The same piece as Mission 2.")]

    def built(y):
        y += 10
        txt(p, 36, y, "Built, not printed (sizes from the handout):", 9, INK, "hebo")
        y += 14
        for t in ["Air gate: 4 ft circle on 2 ft legs.   Semicircle gate: 4 ft high, 3 ft wide.   Hexagon gates (x2): 4 ft across, 2 ft sides, on 2 ft legs.",
                  "Air gates (chicane): 4 ft wide, 4 ft and 5 ft tall openings, on 1 ft legs.   Open tunnel (x3): 4 x 4 ft frames, 1 ft deep branding board on top.",
                  "Pilot stage 5 x 5 ft, 2.5 ft high.   Observation podium 6 x 6 ft, 1.5 ft high.   Take-off podium 4 x 4 ft, 6 in high."]:
            y = wrap(p, 36, y, t, 770, 8.4, 12)
        return y

    table(p, 80, rows, row_h=56, after=built)


def main():
    doc = pymupdf.open()
    m2_layout(doc)
    m2_corridor_detail(doc)
    m2_table(doc)
    m1_layout(doc)
    m1_table(doc)
    doc.save(os.path.join(OUT, "WHERE_EACH_BANNER_GOES.pdf"))
    doc.close()
    print("WHERE_EACH_BANNER_GOES.pdf")


if __name__ == "__main__":
    main()
