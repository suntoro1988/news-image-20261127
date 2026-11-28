#!/usr/bin/env python3
"""Render entry.png: Friday 27 November 2026's world news as one code-drawn front page.

Everything on the page is drawn here with Pillow primitives: the masthead, the
scene illustrations, the world map and the lists. The stories come from
news.json. Run `python3 draw.py` to rebuild entry.png; the output is
deterministic, so the same news.json always gives the same bytes.

The contest program (main.ts) only copies the finished entry.png, because the
grader runs with the standard library alone.
"""
import json
import math
import os
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
W = H = 1024
SS = 3  # supersampling factor for the vector scenes

FONT_DIR = "/usr/share/fonts/truetype/noto"
FONTS = {
    "serif-black": "NotoSerif-Black.ttf",
    "serif-bold": "NotoSerif-Bold.ttf",
    "serif": "NotoSerif-Regular.ttf",
    "serif-italic": "NotoSerif-Italic.ttf",
    "sans": "NotoSans-Regular.ttf",
    "sans-med": "NotoSans-Medium.ttf",
    "sans-semi": "NotoSans-SemiBold.ttf",
    "sans-bold": "NotoSans-Bold.ttf",
    "cond": "NotoSans-SemiCondensed.ttf",
    "cond-semi": "NotoSans-SemiCondensedSemiBold.ttf",
    "cond-bold": "NotoSans-SemiCondensedBold.ttf",
}
_font_cache = {}


def font(name, size):
    key = (name, size)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(os.path.join(FONT_DIR, FONTS[name]), size)
    return _font_cache[key]


# ---------------------------------------------------------------- palette
PAPER = (248, 244, 235)
PANEL = (255, 253, 248)
INK = (24, 24, 26)
SOFT = (92, 92, 98)
RULE = (40, 40, 44)
LIGHT_RULE = (200, 194, 182)
RED = (178, 34, 30)
NAVY = (28, 52, 92)

REGION_COLOURS = {
    "Asia-Pacific": (196, 120, 30),
    "South Asia": (214, 160, 40),
    "Middle East": (150, 60, 40),
    "Europe": (40, 80, 150),
    "Africa": (60, 130, 70),
    "North America": (160, 40, 60),
    "Latin America": (110, 70, 140),
    "World": (80, 80, 86),
}
STATUS_COLOURS = {
    "CONFIRMED": (36, 120, 70),
    "OFFICIAL": (28, 52, 92),
    "REPORTED": (40, 90, 160),
    "CLAIM": (178, 34, 30),
    "ONGOING": (170, 110, 20),
}


class FitError(Exception):
    """Raised when text does not fit. We never truncate text with an ellipsis."""


# ---------------------------------------------------------------- text helpers
def text_w(d, s, f):
    return d.textlength(s, font=f)


def wrap(d, text, f, width, max_lines):
    words = text.split()
    lines, cur = [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if text_w(d, trial, f) <= width:
            cur = trial
        else:
            if not cur:
                raise FitError("word too wide: %r" % w)
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        raise FitError("%r needs %d lines at %spx, only %d allowed" % (text, len(lines), f.size, max_lines))
    return lines


def fit_wrap(d, text, name, sizes, width, max_lines):
    """Try font sizes from largest to smallest; return (font, lines)."""
    last = None
    for size in sizes:
        f = font(name, size)
        try:
            return f, wrap(d, text, f, width, max_lines)
        except FitError as e:
            last = e
    raise last


def fit_line(d, text, name, sizes, width):
    f, lines = fit_wrap(d, text, name, sizes, width, 1)
    return f


def draw_lines(d, x, y, lines, f, fill, leading):
    for i, ln in enumerate(lines):
        d.text((x, y + i * leading), ln, font=f, fill=fill)
    return y + len(lines) * leading


def centred(d, cx, y, s, f, fill):
    d.text((cx - text_w(d, s, f) / 2, y), s, font=f, fill=fill)


def tag(d, x_right, y, label):
    """Status tag drawn right-aligned at x_right."""
    f = font("sans-bold", 9)
    col = STATUS_COLOURS[label]
    tw = text_w(d, label, f)
    x0 = x_right - tw - 10
    d.rectangle([x0, y, x_right, y + 14], outline=col, width=1, fill=PANEL)
    d.text((x0 + 5, y + 1), label, font=f, fill=col)
    return x0


def badge(d, x, y, s, bg, fg=(255, 255, 255), size=11, name="sans-bold"):
    f = font(name, size)
    tw = text_w(d, s, f)
    d.rectangle([x, y, x + tw + 10, y + size + 7], fill=bg)
    d.text((x + 5, y + 2), s, font=f, fill=fg)
    return x + tw + 10


def number_disc(d, cx, cy, n, r=10, bg=RED):
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=bg, outline=(255, 255, 255), width=2)
    f = font("sans-bold", 11 if n < 10 else 10)
    s = str(n)
    d.text((cx - text_w(d, s, f) / 2, cy - 8), s, font=f, fill=(255, 255, 255))


# ---------------------------------------------------------------- scene canvas
class Scene:
    """A supersampled tile; coordinates are fractions of the tile (0..1)."""

    def __init__(self, w, h, sky):
        self.w, self.h = w, h
        self.im = Image.new("RGB", (w * SS, h * SS), sky)
        self.d = ImageDraw.Draw(self.im)

    def P(self, x, y):
        return (x * self.w * SS, y * self.h * SS)

    def px(self, v):
        return v * SS

    def rect(self, x0, y0, x1, y1, fill, outline=None, width=0):
        a, b = self.P(x0, y0), self.P(x1, y1)
        self.d.rectangle([a, b], fill=fill, outline=outline, width=int(self.px(width)))

    def poly(self, pts, fill, outline=None, width=0):
        self.d.polygon([self.P(x, y) for x, y in pts], fill=fill, outline=outline,
                       width=int(self.px(width)) if outline else 0)

    def ell(self, cx, cy, rx, ry, fill, outline=None, width=0):
        a, b = self.P(cx - rx, cy - ry), self.P(cx + rx, cy + ry)
        self.d.ellipse([a, b], fill=fill, outline=outline, width=int(self.px(width)))

    def circ(self, cx, cy, r_px, fill, outline=None, width=0):
        x, y = self.P(cx, cy)
        r = self.px(r_px)
        self.d.ellipse([x - r, y - r, x + r, y + r], fill=fill, outline=outline,
                       width=int(self.px(width)))

    def line(self, pts, fill, width):
        self.d.line([self.P(x, y) for x, y in pts], fill=fill, width=int(self.px(width)), joint="curve")

    def arc(self, cx, cy, rx, ry, start, end, fill, width):
        a, b = self.P(cx - rx, cy - ry), self.P(cx + rx, cy + ry)
        self.d.arc([a, b], start, end, fill=fill, width=int(self.px(width)))

    def done(self):
        return self.im.resize((self.w, self.h), Image.LANCZOS)


def mix(c1, c2, t):
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(c1, c2))


def skyline(s, base, colour, seed=1, lit=(250, 214, 120)):
    """Row of buildings standing on y=base."""
    x = 0.0
    k = seed
    while x < 1.0:
        k = (k * 1103515245 + 12345) % 2147483648
        bw = 0.06 + (k % 7) * 0.012
        bh = 0.18 + (k % 11) * 0.03
        s.rect(x, base - bh, x + bw, base, colour)
        wy = base - bh + 0.04
        while wy < base - 0.05:
            wx = x + 0.012
            while wx < x + bw - 0.02:
                k = (k * 1103515245 + 12345) % 2147483648
                if k % 3:
                    s.rect(wx, wy, wx + 0.012, wy + 0.025, lit)
                wx += 0.024
            wy += 0.055
        x += bw + 0.008


def ground(s, y, colour):
    s.rect(0, y, 1, 1, colour)


# ---------------------------------------------------------------- scenes
def sc_parliament(s, a):
    """Hemicycle of seats coloured by bloc, a:{blocs:[[count,[r,g,b]],...]}."""
    s.rect(0, 0, 1, 1, (234, 238, 244))
    blocs = a.get("blocs") or [[60, [180, 40, 50]], [60, [30, 70, 140]]]
    total = sum(b[0] for b in blocs)
    colours = []
    for n, col in blocs:
        colours += [tuple(col)] * n
    rows = 6
    cx, cy = 0.5, 0.9
    # distribute seats over rows proportional to radius
    radii = [0.18 + i * 0.055 for i in range(rows)]
    weights = [r for r in radii]
    counts = [int(round(total * w / sum(weights))) for w in weights]
    counts[-1] += total - sum(counts)
    seats = []
    for r, n in zip(radii, counts):
        for j in range(n):
            ang = math.pi * (j + 0.5) / n
            seats.append((ang, r))
    seats.sort(key=lambda t: -t[0])
    aspect = s.w / s.h
    for (ang, r), col in zip(seats, colours):
        x = cx + math.cos(ang) * r / aspect * 1.9
        y = cy - math.sin(ang) * r * 1.9
        s.circ(x, y, 2.6, col)
    s.rect(0.44, 0.86, 0.56, 0.93, (60, 60, 66))


def sc_ballot(s, a):
    s.rect(0, 0, 1, 1, (226, 234, 242))
    s.rect(0.3, 0.42, 0.7, 0.92, (40, 70, 130))
    s.rect(0.3, 0.42, 0.7, 0.5, (30, 52, 100))
    s.rect(0.42, 0.44, 0.58, 0.47, (12, 20, 40))
    s.poly([(0.44, 0.1), (0.6, 0.12), (0.57, 0.46), (0.41, 0.44)], (255, 255, 255), outline=(120, 120, 120), width=1)
    s.line([(0.46, 0.26), (0.5, 0.32), (0.56, 0.2)], (30, 140, 70), 4)
    s.rect(0.36, 0.62, 0.64, 0.7, (255, 255, 255))


def sc_fire(s, a):
    s.rect(0, 0, 1, 1, (54, 40, 46))
    skyline(s, 0.86, (34, 26, 30), seed=7, lit=(120, 90, 60))
    for i, (cx, h) in enumerate([(0.42, 0.55), (0.55, 0.7), (0.66, 0.5)]):
        s.poly([(cx - 0.09, 0.86), (cx, 0.86 - h), (cx + 0.09, 0.86)], (232, 96, 30))
        s.poly([(cx - 0.05, 0.86), (cx, 0.86 - h * 0.6), (cx + 0.05, 0.86)], (250, 200, 60))
    for i in range(5):
        s.ell(0.3 + i * 0.12, 0.18 - (i % 2) * 0.05, 0.1, 0.07, (90, 84, 88))
    ground(s, 0.86, (30, 26, 28))


def sc_drone(s, a):
    s.rect(0, 0, 1, 1, (28, 38, 66))
    for i in range(14):
        s.circ((i * 0.137) % 1, (i * 0.31) % 0.5, 0.8, (210, 214, 230))
    skyline(s, 0.88, (18, 22, 36), seed=3)
    # incoming drone
    x, y = 0.3, 0.32
    s.poly([(x - 0.08, y), (x + 0.06, y - 0.02), (x + 0.08, y), (x + 0.06, y + 0.02)], (200, 200, 205))
    s.poly([(x - 0.02, y), (x + 0.02, y - 0.1), (x + 0.04, y)], (170, 170, 176))
    s.poly([(x - 0.02, y), (x + 0.02, y + 0.1), (x + 0.04, y)], (170, 170, 176))
    s.line([(x - 0.08, y), (x - 0.25, y + 0.05)], (240, 160, 80), 2)
    # interceptor trail and burst
    s.line([(0.85, 0.88), (0.78, 0.6), (0.62, 0.36)], (230, 230, 240), 2)
    s.circ(0.6, 0.34, 9, (250, 200, 80))
    s.circ(0.6, 0.34, 5, (255, 245, 210))


def sc_ship(s, a):
    s.rect(0, 0, 1, 0.6, (176, 206, 230))
    s.rect(0, 0.6, 1, 1, (36, 86, 140))
    for i in range(6):
        s.line([(i * 0.18, 0.75 + (i % 2) * 0.08), (i * 0.18 + 0.1, 0.75 + (i % 2) * 0.08)], (120, 170, 210), 2)
    s.poly([(0.18, 0.6), (0.82, 0.6), (0.74, 0.76), (0.24, 0.76)], (60, 60, 70))
    s.rect(0.3, 0.44, 0.44, 0.6, (230, 230, 232))
    s.rect(0.46, 0.5, 0.7, 0.6, (190, 70, 50))
    s.rect(0.34, 0.36, 0.38, 0.44, (60, 60, 70))
    if a.get("smoke"):
        for i in range(4):
            s.ell(0.56 + i * 0.07, 0.36 - i * 0.07, 0.06, 0.05, (80, 80, 86))


def sc_rocket(s, a):
    s.rect(0, 0, 1, 1, (16, 24, 52))
    for i in range(18):
        s.circ((i * 0.173) % 1, (i * 0.29) % 0.8, 0.8, (230, 230, 240))
    s.rect(0, 0.9, 1, 1, (40, 44, 52))
    s.rect(0.62, 0.3, 0.66, 0.9, (90, 90, 100))
    s.poly([(0.46, 0.18), (0.5, 0.06), (0.54, 0.18)], (220, 60, 50))
    s.rect(0.46, 0.18, 0.54, 0.62, (238, 238, 242))
    s.poly([(0.46, 0.5), (0.4, 0.64), (0.46, 0.62)], (180, 180, 190))
    s.poly([(0.54, 0.5), (0.6, 0.64), (0.54, 0.62)], (180, 180, 190))
    s.poly([(0.47, 0.62), (0.5, 0.86), (0.53, 0.62)], (250, 170, 50))
    s.poly([(0.485, 0.62), (0.5, 0.76), (0.515, 0.62)], (255, 240, 180))
    for i in range(5):
        s.ell(0.3 + i * 0.1, 0.92, 0.08, 0.05, (200, 200, 206))


def sc_court(s, a):
    s.rect(0, 0, 1, 1, (238, 230, 214))
    s.poly([(0.2, 0.3), (0.5, 0.1), (0.8, 0.3)], (190, 176, 150))
    s.rect(0.2, 0.3, 0.8, 0.36, (170, 156, 130))
    for i in range(5):
        x = 0.25 + i * 0.12
        s.rect(x, 0.36, x + 0.05, 0.78, (214, 204, 184))
    s.rect(0.16, 0.78, 0.84, 0.86, (170, 156, 130))
    # gavel
    s.line([(0.66, 0.72), (0.86, 0.56)], (110, 70, 40), 5)
    s.poly([(0.8, 0.46), (0.9, 0.56), (0.86, 0.6), (0.76, 0.5)], (90, 56, 30))


def sc_chart(s, a):
    up = a.get("up", True)
    s.rect(0, 0, 1, 1, (244, 246, 248))
    for i in range(1, 5):
        s.line([(0.08, i * 0.2), (0.95, i * 0.2)], (214, 218, 224), 1)
    pts = a.get("points") or ([0.75, 0.7, 0.72, 0.6, 0.62, 0.48, 0.42, 0.3] if up else
                              [0.3, 0.34, 0.32, 0.45, 0.42, 0.58, 0.62, 0.74])
    n = len(pts)
    path = [(0.08 + i * 0.87 / (n - 1), p) for i, p in enumerate(pts)]
    col = (30, 140, 80) if up else (200, 50, 40)
    s.poly(path + [(0.95, 0.95), (0.08, 0.95)], mix(col, (255, 255, 255), 0.8))
    s.line(path, col, 3)
    s.circ(path[-1][0], path[-1][1], 4, col)


def sc_shopping(s, a):
    s.rect(0, 0, 1, 1, (24, 24, 28))
    s.rect(0.06, 0.12, 0.94, 0.3, (200, 30, 40))
    for i, (x, col) in enumerate([(0.18, (240, 200, 60)), (0.42, (255, 255, 255)), (0.64, (230, 90, 70))]):
        s.rect(x, 0.46, x + 0.18, 0.9, col)
        s.arc(x + 0.09, 0.46, 0.05, 0.08, 180, 360, (60, 60, 60), 2)
    s.poly([(0.78, 0.5), (0.95, 0.5), (0.95, 0.66), (0.86, 0.75), (0.78, 0.66)], (250, 250, 250))
    s.circ(0.82, 0.55, 2, (24, 24, 28))


def sc_cricket(s, a):
    s.rect(0, 0, 1, 0.55, (176, 210, 236))
    s.rect(0, 0.55, 1, 1, (84, 150, 70))
    s.rect(0.36, 0.55, 0.64, 1, (200, 180, 120))
    for i in range(3):
        x = 0.46 + i * 0.04
        s.rect(x, 0.4, x + 0.015, 0.7, (240, 236, 220))
    s.rect(0.455, 0.38, 0.54, 0.4, (240, 236, 220))
    s.line([(0.2, 0.86), (0.32, 0.5)], (200, 170, 110), 7)
    s.circ(0.72, 0.42, 5, (190, 30, 30))


def sc_football(s, a):
    s.rect(0, 0, 1, 1, (60, 140, 64))
    for i in range(6):
        if i % 2:
            s.rect(i / 6, 0, (i + 1) / 6, 1, (70, 152, 72))
    s.rect(0.05, 0.1, 0.95, 0.9, None, outline=(240, 240, 240), width=2)
    s.line([(0.5, 0.1), (0.5, 0.9)], (240, 240, 240), 2)
    s.ell(0.5, 0.5, 0.1, 0.18, None, outline=(240, 240, 240), width=2)
    s.circ(0.64, 0.56, 7, (255, 255, 255), outline=(30, 30, 30), width=1)


def sc_storm(s, a):
    s.rect(0, 0, 1, 1, (70, 82, 100))
    for i in range(5):
        s.ell(0.15 + i * 0.18, 0.22 + (i % 2) * 0.06, 0.16, 0.12, (110, 120, 136))
    for i in range(16):
        x = (i * 0.067) % 1
        s.line([(x, 0.38), (x - 0.04, 0.6)], (170, 190, 220), 1)
    s.poly([(0.56, 0.3), (0.5, 0.56), (0.56, 0.56), (0.5, 0.8), (0.64, 0.5), (0.58, 0.5), (0.62, 0.3)], (250, 220, 70))
    skyline(s, 0.95, (40, 46, 58), seed=5, lit=(200, 190, 140))


def sc_quake(s, a):
    s.rect(0, 0, 1, 1, (238, 234, 226))
    pts = []
    for i in range(41):
        x = 0.05 + i * 0.9 / 40
        amp = 0.03 if i < 12 or i > 30 else 0.32 * math.sin((i - 12) / 18 * math.pi)
        pts.append((x, 0.4 + (amp if i % 2 else -amp)))
    s.line(pts, (190, 40, 40), 2)
    s.rect(0, 0.72, 1, 1, (150, 120, 90))
    s.line([(0.3, 0.72), (0.4, 0.84), (0.36, 0.92), (0.46, 1.0)], (60, 40, 30), 3)


def sc_summit(s, a):
    s.rect(0, 0, 1, 1, (232, 232, 238))
    flags = a.get("flags") or [[[200, 30, 40], [255, 255, 255]], [[30, 60, 140], [255, 255, 255]]]
    for i, fl in enumerate(flags[:3]):
        x = 0.18 + i * (0.64 / max(1, len(flags[:3]) - 1)) if len(flags) > 1 else 0.5
        s.line([(x, 0.2), (x, 0.66)], (110, 110, 116), 2)
        bands = fl
        for j, col in enumerate(bands):
            s.rect(x, 0.2 + j * 0.16 / len(bands), x + 0.16, 0.2 + (j + 1) * 0.16 / len(bands), tuple(col))
    s.rect(0.12, 0.7, 0.88, 0.8, (120, 84, 50))
    s.rect(0.16, 0.8, 0.2, 0.98, (100, 70, 40))
    s.rect(0.8, 0.8, 0.84, 0.98, (100, 70, 40))
    # handshake
    s.ell(0.5, 0.6, 0.07, 0.06, (220, 180, 140))
    s.line([(0.3, 0.64), (0.45, 0.6)], (40, 50, 80), 7)
    s.line([(0.7, 0.64), (0.55, 0.6)], (60, 60, 64), 7)


def sc_protest(s, a):
    s.rect(0, 0, 1, 1, (226, 220, 210))
    for i in range(9):
        x = 0.06 + i * 0.11
        h = 0.5 + (i % 3) * 0.06
        s.circ(x + 0.03, 1 - h, 6, (70, 60, 60))
        s.rect(x, 1 - h + 0.06, x + 0.06, 1, (90, 80, 84))
    for i, x in enumerate([0.15, 0.48, 0.78]):
        s.line([(x + 0.05, 0.2), (x + 0.05, 0.5)], (110, 80, 50), 2)
        s.rect(x - 0.03, 0.08, x + 0.13, 0.28, (250, 250, 246), outline=(60, 60, 60), width=1)
        s.rect(x, 0.15, x + 0.1, 0.18, (190, 40, 40))


def sc_plane(s, a):
    s.rect(0, 0, 1, 1, (170, 205, 235))
    for i in range(3):
        s.ell(0.2 + i * 0.3, 0.75 - i * 0.12, 0.12, 0.05, (240, 244, 250))
    s.poly([(0.15, 0.5), (0.8, 0.44), (0.9, 0.47), (0.8, 0.52)], (240, 240, 244))
    s.poly([(0.45, 0.48), (0.6, 0.2), (0.66, 0.2), (0.58, 0.47)], (210, 212, 220))
    s.poly([(0.45, 0.49), (0.56, 0.74), (0.62, 0.74), (0.58, 0.5)], (190, 192, 200))
    s.poly([(0.18, 0.5), (0.14, 0.32), (0.2, 0.32), (0.26, 0.49)], (200, 40, 50))


def sc_energy(s, a):
    s.rect(0, 0, 1, 1, (216, 226, 236))
    s.rect(0, 0.84, 1, 1, (120, 130, 110))
    s.poly([(0.12, 0.84), (0.16, 0.3), (0.3, 0.3), (0.34, 0.84)], (170, 170, 176))
    s.poly([(0.38, 0.84), (0.42, 0.36), (0.56, 0.36), (0.6, 0.84)], (160, 160, 166))
    for i in range(3):
        s.ell(0.23 + i * 0.05, 0.22 - i * 0.06, 0.07, 0.05, (245, 245, 248))
    # pylon
    s.line([(0.74, 0.84), (0.8, 0.2), (0.86, 0.84)], (60, 60, 70), 2)
    s.line([(0.7, 0.34), (0.9, 0.34)], (60, 60, 70), 2)
    s.line([(0.72, 0.46), (0.88, 0.46)], (60, 60, 70), 2)


def sc_health(s, a):
    s.rect(0, 0, 1, 1, (232, 242, 240))
    s.rect(0.38, 0.18, 0.62, 0.82, (200, 40, 50))
    s.rect(0.22, 0.38, 0.78, 0.62, (200, 40, 50))
    s.line([(0.1, 0.9), (0.3, 0.9), (0.36, 0.78), (0.42, 0.98), (0.48, 0.9), (0.9, 0.9)], (40, 120, 110), 2)


def sc_space(s, a):
    s.rect(0, 0, 1, 1, (14, 18, 40))
    for i in range(20):
        s.circ((i * 0.193) % 1, (i * 0.37) % 1, 0.8, (230, 230, 240))
    s.circ(0.72, 0.72, 34, (90, 130, 200))
    s.arc(0.72, 0.72, 0.3, 0.12, 200, 340, (220, 200, 150), 2)
    s.rect(0.26, 0.3, 0.34, 0.38, (220, 220, 226))
    s.rect(0.14, 0.32, 0.25, 0.36, (60, 90, 170))
    s.rect(0.35, 0.32, 0.46, 0.36, (60, 90, 170))


def sc_chip(s, a):
    s.rect(0, 0, 1, 1, (20, 60, 50))
    for i in range(9):
        y = 0.1 + i * 0.1
        s.line([(0.05, y), (0.3, y), (0.34, y + 0.04)], (60, 140, 110), 1)
        s.line([(0.95, y), (0.7, y), (0.66, y + 0.04)], (60, 140, 110), 1)
    s.rect(0.32, 0.22, 0.68, 0.78, (30, 30, 34))
    s.rect(0.38, 0.32, 0.62, 0.68, (60, 60, 66))


def sc_chess(s, a):
    s.rect(0, 0, 1, 1, (34, 40, 36))
    n = 8
    for i in range(n):
        for j in range(n):
            col = (232, 226, 206) if (i + j) % 2 == 0 else (110, 130, 96)
            s.rect(0.06 + i * 0.05, 0.12 + j * 0.095, 0.06 + (i + 1) * 0.05, 0.12 + (j + 1) * 0.095, col)
    for k, x in enumerate([0.56, 0.78]):
        s.rect(x, 0.32, x + 0.18, 0.66, (248, 248, 244))
        s.circ(x + 0.09, 0.45, 9, None, outline=(40, 40, 44), width=2)


def sc_war(s, a):
    s.rect(0, 0, 1, 1, (120, 116, 110))
    s.rect(0, 0.82, 1, 1, (84, 76, 66))
    for i, (x, h) in enumerate([(0.08, 0.36), (0.24, 0.5), (0.44, 0.3), (0.62, 0.46), (0.8, 0.34)]):
        s.poly([(x, 0.82), (x, 0.82 - h), (x + 0.06, 0.82 - h + 0.06), (x + 0.12, 0.82 - h), (x + 0.14, 0.82)], (70, 66, 64))
    for i in range(4):
        s.ell(0.5 + i * 0.06, 0.28 - i * 0.05, 0.09, 0.07, (60, 58, 58))
    s.circ(0.5, 0.48, 11, (240, 140, 50))
    s.circ(0.5, 0.48, 5, (255, 220, 120))


def sc_money(s, a):
    s.rect(0, 0, 1, 1, (236, 240, 230))
    for i in range(4):
        s.rect(0.1 + i * 0.03, 0.3 + i * 0.05, 0.6 + i * 0.03, 0.62 + i * 0.05, (120, 170, 120), outline=(60, 110, 70), width=1)
    s.ell(0.38, 0.6, 0.08, 0.1, None, outline=(60, 110, 70), width=2)
    for i in range(5):
        s.ell(0.78, 0.86 - i * 0.07, 0.12, 0.05, (220, 180, 60), outline=(160, 120, 30), width=1)


def sc_globe(s, a):
    s.rect(0, 0, 1, 1, (226, 236, 246))
    s.circ(0.5, 0.5, min(s.w, s.h) * 0.36, (70, 120, 190))
    s.ell(0.42, 0.42, 0.08, 0.14, (90, 160, 90))
    s.ell(0.6, 0.6, 0.07, 0.1, (90, 160, 90))


def sc_flood(s, a):
    s.rect(0, 0, 1, 1, (150, 160, 170))
    for i, x in enumerate([0.1, 0.4, 0.68]):
        s.rect(x, 0.36, x + 0.2, 0.7, (210, 190, 160))
        s.poly([(x - 0.02, 0.36), (x + 0.1, 0.22), (x + 0.22, 0.36)], (150, 70, 50))
    s.rect(0, 0.58, 1, 1, (90, 120, 150))
    for i in range(6):
        s.line([(i * 0.18, 0.66), (i * 0.18 + 0.1, 0.66)], (150, 180, 210), 2)


def sc_vote_count(s, a):
    """Two bars comparing blocs, a:{bars:[[value,[r,g,b]],...]}."""
    s.rect(0, 0, 1, 1, (238, 240, 244))
    bars = a.get("bars") or [[67, [30, 70, 140]], [64, [180, 40, 50]]]
    mx = max(b[0] for b in bars)
    n = len(bars)
    for i, (v, col) in enumerate(bars):
        x0 = 0.15 + i * 0.7 / n
        top = 0.9 - 0.7 * v / mx
        s.rect(x0, top, x0 + 0.5 / n, 0.9, tuple(col))
    if a.get("line") is not None:
        y = 0.9 - 0.7 * a["line"] / mx
        s.line([(0.08, y), (0.92, y)], (30, 30, 30), 1)


SCENES = {
    "parliament": sc_parliament, "ballot": sc_ballot, "fire": sc_fire, "drone": sc_drone,
    "ship": sc_ship, "rocket": sc_rocket, "court": sc_court, "chart": sc_chart,
    "shopping": sc_shopping, "cricket": sc_cricket, "football": sc_football, "storm": sc_storm,
    "quake": sc_quake, "summit": sc_summit, "protest": sc_protest, "plane": sc_plane,
    "energy": sc_energy, "health": sc_health, "space": sc_space, "chip": sc_chip,
    "chess": sc_chess, "war": sc_war, "money": sc_money, "globe": sc_globe, "flood": sc_flood,
    "bars": sc_vote_count,
}


def render_scene(art, w, h):
    kind = art["kind"]
    if kind not in SCENES:
        raise KeyError("unknown scene kind %r" % kind)
    s = Scene(w, h, (255, 255, 255))
    SCENES[kind](s, art)
    return s.done()


# ---------------------------------------------------------------- world map
# Rough continent outlines as (longitude, latitude) pairs, drawn by hand for
# a small locator map. They are deliberately simple shapes.
CONTINENTS = [
    # North America
    [(-168, 66), (-160, 71), (-140, 70), (-125, 72), (-95, 72), (-80, 73), (-62, 66), (-56, 52),
     (-66, 45), (-75, 38), (-81, 31), (-80, 25), (-84, 30), (-90, 29), (-97, 27), (-97, 22),
     (-87, 21), (-88, 16), (-83, 10), (-79, 8), (-85, 12), (-92, 15), (-105, 20), (-110, 24),
     (-117, 32), (-124, 40), (-124, 48), (-133, 56), (-146, 60), (-158, 57), (-165, 61)],
    # Greenland
    [(-55, 60), (-44, 60), (-20, 70), (-18, 78), (-30, 83), (-60, 82), (-70, 77), (-55, 70)],
    # South America
    [(-79, 8), (-72, 12), (-62, 10), (-52, 5), (-35, -6), (-39, -15), (-48, -26), (-58, -36),
     (-65, -42), (-68, -52), (-74, -52), (-73, -40), (-71, -28), (-70, -18), (-76, -14),
     (-81, -5), (-79, 2)],
    # Europe
    [(-9, 37), (-9, 43), (-2, 44), (-5, 48), (2, 51), (8, 54), (8, 57), (5, 62), (14, 67),
     (25, 71), (40, 68), (45, 67), (60, 69), (60, 50), (48, 45), (40, 47), (36, 45), (28, 41),
     (24, 38), (20, 40), (16, 38), (12, 42), (8, 44), (3, 43), (-2, 37)],
    # Great Britain and Ireland
    [(-5, 50), (1, 51), (2, 53), (-1, 55), (-2, 58), (-5, 58), (-4, 55), (-3, 53)],
    [(-10, 52), (-6, 52), (-6, 55), (-10, 54)],
    # Africa
    [(-17, 15), (-16, 22), (-10, 30), (-6, 36), (10, 37), (11, 33), (20, 31), (32, 31),
     (34, 28), (38, 22), (43, 12), (51, 12), (44, 1), (40, -5), (40, -15), (35, -24),
     (32, -29), (20, -35), (17, -29), (12, -17), (13, -6), (9, 0), (9, 4), (2, 6), (-8, 4),
     (-13, 8)],
    # Madagascar
    [(44, -16), (50, -15), (50, -24), (45, -25)],
    # Asia (with Arabia and India)
    [(28, 41), (36, 36), (35, 31), (34, 28), (39, 22), (43, 13), (52, 16), (58, 22), (56, 26),
     (50, 30), (57, 26), (62, 25), (67, 24), (72, 21), (77, 8), (80, 13), (80, 16), (87, 21),
     (92, 22), (94, 17), (98, 16), (99, 8), (103, 2), (104, 10), (109, 12), (108, 17),
     (106, 21), (110, 21), (117, 23), (121, 29), (122, 31), (120, 36), (122, 40), (126, 38),
     (129, 35), (130, 42), (135, 43), (142, 47), (141, 53), (136, 55), (143, 59), (155, 60),
     (163, 62), (180, 66), (180, 70), (150, 72), (130, 72), (105, 78), (80, 74), (60, 69),
     (60, 50), (48, 45), (40, 47), (36, 45)],
    # Japan
    [(130, 31), (135, 34), (140, 35), (142, 40), (141, 45), (139, 41), (136, 36), (131, 34)],
    # Sri Lanka
    [(80, 6), (82, 7), (81, 9), (79.8, 8)],
    # Sumatra, Borneo, Java strip, Philippines, New Guinea
    [(95, 5), (98, 4), (106, -6), (102, -5), (96, 1)],
    [(109, 1), (114, 4), (118, 6), (119, 1), (116, -4), (110, -3)],
    [(105, -6), (115, -8), (114, -8.8), (106, -7.5)],
    [(120, 18), (122, 17), (124, 12), (126, 7), (122, 7), (121, 13)],
    [(131, -1), (141, -3), (150, -6), (148, -10), (141, -9), (137, -5)],
    # Australia
    [(114, -22), (122, -18), (130, -12), (136, -12), (137, -16), (142, -11), (146, -19),
     (153, -26), (151, -34), (146, -39), (140, -38), (135, -34), (131, -31), (124, -34),
     (115, -34)],
    # New Zealand
    [(172.6, -34.5), (175, -37), (178.5, -37.7), (176, -41.5), (174.5, -41.2)],
    [(172.7, -40.6), (174.3, -41.7), (171, -45.5), (166.5, -46.2), (168, -44)],
]


def draw_map(d, img, box, pins):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    lon0, lon1, lat0, lat1 = -170, 185, 78, -50

    def proj(lon, lat):
        return ((lon - lon0) / (lon1 - lon0) * w * SS, (lat0 - lat) / (lat0 - lat1) * h * SS)

    tile = Image.new("RGB", (w * SS, h * SS), (214, 228, 238))
    td = ImageDraw.Draw(tile)
    for lat in (-30, 0, 30, 60):
        yy = proj(0, lat)[1]
        td.line([(0, yy), (w * SS, yy)], fill=(196, 212, 226), width=SS)
    for poly in CONTINENTS:
        td.polygon([proj(lo, la) for lo, la in poly], fill=(236, 230, 214), outline=(150, 140, 120))
    img.paste(tile.resize((w, h), Image.LANCZOS), (x0, y0))
    d.rectangle(box, outline=RULE, width=1)
    placed = []
    for n, lon, lat in pins:
        px, py = proj(lon, lat)
        px, py = x0 + px / SS, y0 + py / SS
        # nudge pins that would sit on top of one another
        for qx, qy in placed:
            if abs(px - qx) < 15 and abs(py - qy) < 15:
                py += 15 if py < qy else -15
                if abs(py - qy) < 15:
                    px += 15
        px = min(max(px, x0 + 10), x1 - 10)
        py = min(max(py, y0 + 10), y1 - 10)
        placed.append((px, py))
        number_disc(d, px, py, n, r=8)


# ---------------------------------------------------------------- page
M = 16  # outer margin


def story_list(news):
    return news["leads"] + news["cards"] + news["briefs"]


def tally(news, key):
    out = {}
    for s in story_list(news):
        out[s[key]] = out.get(s[key], 0) + 1
    return sorted(out.items(), key=lambda kv: (-kv[1], kv[0]))


def render(news):
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    stories = story_list(news)
    n_total = len(stories)
    regions = tally(news, "region")
    fields = tally(news, "field")
    for s in stories:
        if s["region"] not in REGION_COLOURS:
            raise KeyError("region %r has no colour" % s["region"])
        if "status" in s and s["status"] not in STATUS_COLOURS:
            raise KeyError("status %r unknown" % s["status"])

    # ---- masthead: the day is the headline
    f = font("sans-bold", 12)
    kicker = news["kicker"]
    centred(d, W / 2, 10, kicker, f, RED)
    tf = fit_line(d, news["title"], "serif-black", [64, 62, 60, 58], W - 2 * M)
    centred(d, W / 2, 20, news["title"], tf, INK)
    d.line([(M, 104), (W - M, 104)], fill=RULE, width=3)
    d.line([(M, 108), (W - M, 108)], fill=RULE, width=1)
    df, dlines = fit_wrap(d, news["deck"], "serif-italic", [16, 15], W - 2 * M - 40, 2)
    for i, ln in enumerate(dlines):
        centred(d, W / 2, 113 + i * 20, ln, df, (50, 50, 54))

    # ---- count strip
    y = 158
    boxes = [
        (str(n_total), "STORIES, ALL FROM FRI 27 NOV"),
        (str(len(regions)), "REGIONS"),
        (str(len(fields)), "FIELDS"),
        (news["sources_count"], "NEWS OUTLETS CITED"),
    ]
    bw = (W - 2 * M - 3 * 10) / 4
    for i, (num, lab) in enumerate(boxes):
        bx = M + i * (bw + 10)
        d.rectangle([bx, y, bx + bw, y + 30], fill=PANEL, outline=RULE, width=1)
        nf = font("serif-bold", 22)
        lf = font("sans-bold", 11)
        nw = text_w(d, num, nf)
        total = nw + 8 + text_w(d, lab, lf)
        sx = bx + (bw - total) / 2
        d.text((sx, y + 1), num, font=nf, fill=RED)
        d.text((sx + nw + 8, y + 9), lab, font=lf, fill=INK)
    y += 36
    # region bar
    x = M
    span = W - 2 * M
    for reg, cnt in regions:
        seg = span * cnt / n_total
        d.rectangle([x, y, x + seg, y + 7], fill=REGION_COLOURS[reg])
        x += seg
    y += 10
    rf = font("sans-med", 11)
    label = "  ·  ".join("%s %d" % (r, c) for r, c in regions)
    rf = fit_line(d, label, "sans-med", [11, 10.5, 10], span)
    centred(d, W / 2, y, label, rf, SOFT)

    # ---- three leads
    y = 218
    colw = (W - 2 * M - 2 * 14) / 3
    ill_h = 100
    for i, s in enumerate(news["leads"]):
        x = M + i * (colw + 14)
        ill = render_scene(s["art"], int(colw), ill_h)
        img.paste(ill, (int(x), y))
        d.rectangle([int(x), y, int(x) + int(colw) - 1, y + ill_h - 1], outline=RULE, width=1)
        number_disc(d, x + 16, y + 16, i + 1, r=11)
        if s.get("badge"):
            bf = font("sans-bold", 12)
            bwid = text_w(d, s["badge"], bf) + 12
            badge(d, x + colw - bwid - 8, y + 8, s["badge"], RED, size=12)
        hy = y + ill_h + 6
        hf, hl = fit_wrap(d, s["head"], "serif-bold", [20, 19, 18], colw, 2)
        hy = draw_lines(d, x, hy, hl, hf, INK, hf.size + 4)
        kf, kl = fit_wrap(d, s["deck"], "serif", [13, 12.5], colw, 2)
        if len(hl) == 1:
            kf, kl = fit_wrap(d, s["deck"], "serif", [13, 12.5], colw, 3)
        hy = draw_lines(d, x, hy + 2, kl, kf, (52, 52, 56), 17)
        sy = y + ill_h + 6 + 2 * 24 + 2 + 2 * 17 + 3
        sf = font("sans-semi", 10)
        d.text((x, sy), ("SOURCE: " + s["src"]).upper(), font=sf, fill=SOFT)
        tag(d, x + colw, sy - 1, s["status"])

    # ---- ten cards
    y0 = 434
    cols = 5
    cw = (W - 2 * M - (cols - 1) * 8) / cols
    ch = 100
    for k, s in enumerate(news["cards"]):
        r, c = divmod(k, cols)
        x = M + c * (cw + 8)
        y = y0 + r * (ch + 8)
        d.rectangle([int(x), y, int(x + cw), y + ch], fill=PANEL, outline=LIGHT_RULE, width=1)
        ih = 44
        ill = render_scene(s["art"], int(cw) - 1, ih)
        img.paste(ill, (int(x) + 1, y + 1))
        number_disc(d, x + 12, y + 12, k + 4, r=9)
        if s.get("badge"):
            bf = font("sans-bold", 10)
            bwid = text_w(d, s["badge"], bf) + 10
            badge(d, x + cw - bwid - 4, y + 4, s["badge"], RED, size=10)
        hf, hl = fit_wrap(d, s["head"], "sans-bold", [12.5, 12, 11.5], cw - 10, 2)
        draw_lines(d, x + 5, y + ih + 4, hl, hf, INK, hf.size + 3)
        sf = font("sans-semi", 9)
        d.text((x + 5, y + ch - 15), s["src"].upper(), font=sf, fill=SOFT)
        tag(d, x + cw - 4, y + ch - 17, s["status"])

    # ---- timeline (UTC)
    y = 648
    d.text((M, y), "THE DAY IN UTC", font=font("sans-bold", 12), fill=RED)
    d.line([(M + 110, y + 8), (W - M, y + 8)], fill=RED, width=1)
    tl = news["timeline"]
    per = 3
    tw_ = (W - 2 * M) / per
    for i, (stamp, text) in enumerate(tl):
        r, c = divmod(i, per)
        tx = M + c * tw_
        ty = y + 16 + r * 16
        sf = font("sans-bold", 11)
        d.text((tx, ty), stamp, font=sf, fill=NAVY)
        ef = fit_line(d, text, "sans", [11.5, 11, 10.5], tw_ - text_w(d, stamp, sf) - 16)
        d.text((tx + text_w(d, stamp, sf) + 6, ty), text, font=ef, fill=INK)

    # ---- map + briefs
    y = 700
    mw = 372
    d.rectangle([M, y, M + mw, y + 190], fill=PANEL, outline=RULE, width=1)
    d.text((M + 6, y + 3), "WHERE IT HAPPENED — STORIES 1–13", font=font("sans-bold", 11), fill=INK)
    pins = []
    for i, s in enumerate(news["leads"] + news["cards"]):
        pins.append((i + 1, s["lon"], s["lat"]))
    draw_map(d, img, (M + 4, y + 19, M + mw - 4, y + 186), pins)

    bx = M + mw + 16
    bwid = W - M - bx
    first = 4 + len(news["cards"])
    last = n_total
    d.text((bx, y), "ALSO ON FRIDAY 27 NOVEMBER — STORIES %d–%d" % (first, last), font=font("sans-bold", 12), fill=RED)
    d.line([(bx, y + 17), (W - M, y + 17)], fill=RED, width=1)
    briefs = news["briefs"]
    rows = (len(briefs) + 1) // 2
    colw2 = (bwid - 14) / 2
    lead_px = 15
    for i, b in enumerate(briefs):
        c, r = divmod(i, rows)
        tx = bx + c * (colw2 + 14)
        ty = y + 22 + r * lead_px
        nf = font("sans-bold", 10.5)
        num = "%d." % (first + i)
        d.text((tx, ty), num, font=nf, fill=RED)
        line = "%s — %s" % (b["text"], b["src"])
        ef = fit_line(d, line, "cond", [11.5, 11, 10.5], colw2 - 24)
        d.text((tx + 22, ty), line, font=ef, fill=INK)

    # ---- date check
    y = 896
    d.rectangle([M, y, W - M, y + 72], fill=(244, 236, 226), outline=RULE, width=1)
    d.text((M + 8, y + 4), "DATE CHECK — LEFT OUT BECAUSE THEY ARE NOT 27 NOVEMBER NEWS",
           font=font("sans-bold", 12), fill=RED)
    dc = news["datecheck"]
    if len(dc) > 9:
        raise FitError("date check holds at most 9 items")
    ncol = 3
    cwid = (W - 2 * M - 20) / ncol
    for i, (story, when) in enumerate(dc):
        c, r = divmod(i, 3)
        tx = M + 10 + c * cwid
        ty = y + 22 + r * 15
        line = "×  %s — %s" % (story, when)
        ef = fit_line(d, line, "cond", [11, 10.5, 10], cwid - 8)
        d.text((tx, ty), line, font=ef, fill=(60, 50, 46))

    # ---- footer
    y = 973
    ff = fit_line(d, news["footer"], "serif-italic", [13, 12.5, 12], W - 2 * M)
    centred(d, W / 2, y, news["footer"], ff, INK)
    lf = fit_line(d, news["legend"], "sans", [9.5, 9], W - 2 * M)
    centred(d, W / 2, y + 19, news["legend"], lf, SOFT)
    d.line([(M, y + 34), (W - M, y + 34)], fill=RULE, width=1)
    bf = font("sans-bold", 10)
    centred(d, W / 2, y + 37, news["signoff"], bf, SOFT)
    return img


def main():
    src = os.path.join(HERE, "news.json")
    out = os.path.join(HERE, "entry.png")
    if len(sys.argv) > 1:
        src = sys.argv[1]
    if len(sys.argv) > 2:
        out = sys.argv[2]
    with open(src, encoding="utf-8") as fh:
        news = json.load(fh)
    img = render(news)
    img.save(out, format="PNG", optimize=True)
    size = os.path.getsize(out)
    if size > 1048576:
        raise SystemExit("entry.png is %d bytes, over the 1 MiB limit" % size)
    print("wrote %s (%d bytes, %d stories)" % (out, size, len(story_list(news))))


if __name__ == "__main__":
    main()
