"""Illustrated heads for the stick bodies: skin-tone face, ears, brows, dot eyes, and drawn hair with warm rim light.

A cast entry picks its look: skin=r,g,b  style=quiff|waves|curls|topbun|pigtails|ponytail|bob|thin  hair=r,g,b
plus glasses in acc and age=old for lines on the face. Heads are drawn facing right in units of the head radius,
then mirrored, tinted for the design, and cached.
"""
import math
from functools import lru_cache

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

INK = (24, 18, 20)
Q = 3            # supersampling
C = 2.1          # canvas half-size in head radii


def _spline(pts, closed=True, n=14):
    """Catmull-Rom through the points."""
    P = [np.array(p, float) for p in pts]
    m = len(P)
    out = []
    for i in range(m if closed else m - 1):
        g = (lambda k: P[k % m]) if closed else (lambda k: P[min(max(k, 0), m - 1)])
        a, b, c, d = g(i - 1), g(i), g(i + 1), g(i + 2)
        for s in np.linspace(0, 1, n, endpoint=False):
            out.append(tuple(0.5 * (2 * b + (c - a) * s + (2 * a - 5 * b + 4 * c - d) * s * s + (3 * b - a - 3 * c + d) * s ** 3)))
    if not closed:
        out.append(tuple(P[-1]))
    return out


class _Pen:
    def __init__(self, R):
        self.k = R * Q
        n = int(2 * C * self.k)
        self.im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im)
        self.lw = max(3, int(0.062 * self.k))

    def pt(self, p):
        return ((p[0] + C) * self.k, (p[1] + C) * self.k)

    def fill(self, pts, col, ink=True):
        q = [self.pt(p) for p in pts]
        if ink:
            self.d.line(q + q[:2], fill=INK + (255,), width=self.lw * 2, joint="curve")
        self.d.polygon(q, fill=tuple(col) + (255,))

    def line(self, pts, col, w, taper=False):
        q = [self.pt(p) for p in pts]
        n = len(q)
        for i, a in enumerate(q):  # round brush, optionally thinning toward both ends
            r = w * self.k / 2 * ((0.35 + 0.65 * math.sin(math.pi * (i + 0.5) / n)) if taper else 1)
            self.d.ellipse([a[0] - r, a[1] - r, a[0] + r, a[1] + r], fill=tuple(col) + (255,))
            if i:
                self.d.line([q[i - 1], a], fill=tuple(col) + (255,), width=max(1, int(r * 2)))

    def oval(self, x, y, rx, ry, col, ink=False):
        a, b = self.pt((x - rx, y - ry)), self.pt((x + rx, y + ry))
        if ink:
            self.d.ellipse([a[0] - self.lw, a[1] - self.lw, b[0] + self.lw, b[1] + self.lw], fill=INK + (255,))
        self.d.ellipse([a[0], a[1], b[0], b[1]], fill=tuple(col) + (255,))


def _mix(a, b, k):
    return tuple(int(a[i] * (1 - k) + b[i] * k) for i in range(3))


def _bez(p0, p1, p2, n=22):
    return [((1 - s) ** 2 * p0[0] + 2 * s * (1 - s) * p1[0] + s * s * p2[0], (1 - s) ** 2 * p0[1] + 2 * s * (1 - s) * p1[1] + s * s * p2[1])
            for s in np.linspace(0, 1, n)]


def _lock(pen, p0, p1, p2, w, col, blunt=False):
    """one lock of hair: a tapering curve with ink outline and lighter / darker strands."""
    c = _bez(p0, p1, p2)
    left, right = [], []
    for i, p in enumerate(c):
        a, b = c[max(0, i - 1)], c[min(len(c) - 1, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy) or 1
        s = i / (len(c) - 1)
        r = w / 2 * ((1 - s ** 2.2) if not blunt else (1 - 0.5 * s ** 3)) * (0.42 + 0.85 * math.sin(math.pi * min(0.62, s * 1.1 + 0.02)))
        left.append((p[0] - dy / L * r, p[1] + dx / L * r)); right.append((p[0] + dy / L * r, p[1] - dx / L * r))
    pen.fill(left + right[::-1], col)
    hi, lo = _mix(col, (255, 236, 214), 0.26), _mix(col, (0, 0, 0), 0.4)
    for off, cc in ((-0.5, lo), (0.12, hi), (0.5, hi)):
        seg = [(c[i][0] + (left[i][0] - c[i][0]) * off * 1.3, c[i][1] + (left[i][1] - c[i][1]) * off * 1.3) for i in range(3, 18)]
        pen.line(seg, cc, 0.028 if cc is hi else 0.034, taper=True)


def _curl(pen, x, y, r, col, turn=0.0):
    pen.oval(x, y, r, r, col, ink=True)
    hi, lo = _mix(col, (255, 236, 214), 0.28), _mix(col, (0, 0, 0), 0.42)
    for k, cc in ((0.72, hi), (0.44, lo), (0.2, hi)):
        pen.line([(x + r * k * math.cos(turn + a), y + r * k * math.sin(turn + a)) for a in np.linspace(0, 4.2, 26)], cc, 0.032, taper=True)


# back = drawn behind the face, front = over the forehead.  (p0, p1, p2, width) locks; coordinates in head radii.
def _hair_back(pen, style, col):
    dark = _mix(col, (0, 0, 0), 0.25)
    if style in ("quiff", "waves", "thin"):
        if style != "thin":
            pen.fill(_spline([(-0.98, 0.1), (-1.06, -0.4), (-0.8, -0.98), (-0.1, -1.2), (0.6, -1.06), (0.9, -0.6), (0.6, 0.0), (-0.4, 0.3)]), dark)
        locks = {"quiff": [((-0.8, -0.1), (-1.15, 0.1), (-0.95, 0.42), 0.34), ((-0.85, -0.45), (-1.3, -0.3), (-1.2, 0.08), 0.36)],
                 "waves": [((-0.75, 0.0), (-1.2, 0.15), (-1.05, 0.55), 0.38), ((-0.85, -0.4), (-1.42, -0.2), (-1.28, 0.22), 0.42), ((-0.8, -0.7), (-1.4, -0.75), (-1.42, -0.28), 0.42)],
                 "thin": [((-0.7, -0.35), (-1.2, -0.3), (-1.18, 0.12), 0.36), ((-0.7, -0.05), (-1.18, 0.1), (-1.08, 0.46), 0.34), ((-0.68, 0.2), (-1.0, 0.35), (-0.9, 0.62), 0.26)]}[style]
        for L in locks:
            _lock(pen, *L, col)
    elif style == "curls":
        for x, y, r, t in ((-0.98, 0.3, 0.27, 1), (-1.12, -0.12, 0.3, 2), (-1.04, -0.56, 0.31, 0), (-0.72, -0.94, 0.32, 3), (-0.24, -1.12, 0.32, 1), (0.28, -1.1, 0.31, 2), (0.72, -0.86, 0.28, 4)):
            _curl(pen, x, y, r, col, t)
    elif style == "topbun":
        pen.oval(-0.22, -1.36, 0.42, 0.36, col, ink=True)
        for a in (-0.2, 0.05, 0.28):
            pen.line(_bez((-0.55, -1.36 + a), (-0.2, -1.66 + a * 1.4), (0.12, -1.32 + a)), _mix(col, (255, 236, 214), 0.26) if a else _mix(col, (0, 0, 0), 0.4), 0.034, taper=True)
        pen.fill(_spline([(-0.98, 0.18), (-1.04, -0.42), (-0.74, -0.98), (-0.05, -1.14), (0.62, -0.98), (0.9, -0.5), (0.5, 0), (-0.4, 0.3)]), dark)
    elif style in ("pigtails", "ponytail"):
        pen.fill(_spline([(-0.98, 0.18), (-1.06, -0.42), (-0.78, -1.0), (-0.05, -1.17), (0.64, -1.0), (0.92, -0.5), (0.5, 0), (-0.4, 0.3)]), dark)
        if style == "pigtails":
            for L in (((-0.9, -0.42), (-1.62, -0.62), (-1.6, 0.34), 0.5), ((-0.92, -0.32), (-1.42, -0.2), (-1.24, 0.5), 0.34)):
                _lock(pen, *L, col)
            pen.oval(-1.02, -0.44, 0.13, 0.13, (240, 190, 70), ink=True)
        else:
            for L in (((-0.85, 0.1), (-1.5, 0.3), (-1.18, 1.05), 0.46), ((-0.85, 0.05), (-1.25, 0.35), (-0.95, 0.95), 0.3)):
                _lock(pen, *L, col)
    elif style == "bob":
        pen.fill(_spline([(-0.92, 0.72), (-1.2, 0.2), (-1.14, -0.5), (-0.74, -1.04), (-0.02, -1.2), (0.68, -1.0), (0.98, -0.5), (0.96, 0.2), (0.5, 0.2), (-0.4, 0.8)]), dark)
        for L in (((-0.9, -0.5), (-1.42, 0.0), (-1.02, 0.78), 0.44), ((-0.8, -0.2), (-1.12, 0.2), (-0.72, 0.8), 0.34)):
            _lock(pen, *L, col)


def _hair_front(pen, style, col):
    F = {
        "quiff": [((-0.72, -0.3), (-0.98, -0.75), (-0.55, -1.15), 0.4), ((-0.5, -0.5), (-0.7, -1.15), (-0.05, -1.45), 0.44), ((-0.15, -0.56), (-0.25, -1.2), (0.5, -1.4), 0.46),
                  ((0.2, -0.58), (0.3, -1.12), (0.98, -1.18), 0.42), ((0.5, -0.56), (0.7, -0.9), (1.12, -0.82), 0.32), ((-0.78, -0.35), (-0.78, 0.0), (-0.62, 0.16), 0.24)],
        "waves": [((-0.8, -0.5), (-0.98, 0.0), (-0.68, 0.3), 0.32), ((-0.3, -1.0), (-1.05, -1.05), (-1.08, -0.2), 0.5), ((-0.3, -0.92), (-0.75, -0.75), (-0.76, -0.14), 0.4),
                  ((-0.5, -0.9), (-0.3, -1.55), (0.52, -1.3), 0.5), ((-0.45, -0.84), (0.25, -1.42), (0.98, -0.92), 0.5), ((-0.4, -0.76), (0.4, -1.1), (0.94, -0.42), 0.44)],
        "thin": [((-0.6, -0.72), (-0.1, -1.12), (0.5, -0.88), 0.16), ((-0.55, -0.66), (-0.05, -0.96), (0.42, -0.72), 0.13)],
        "topbun": [((-0.2, -1.08), (-0.95, -0.85), (-0.9, 0.08), 0.42), ((-0.18, -1.08), (-0.6, -0.86), (-0.74, -0.26), 0.36), ((-0.2, -1.1), (0.1, -0.86), (0.62, -0.56), 0.36), ((-0.18, -1.12), (0.6, -1.05), (0.9, -0.36), 0.38)],
        "pigtails": [((-0.1, -1.1), (-0.95, -0.95), (-0.86, -0.1), 0.44), ((-0.1, -1.08), (-0.6, -0.8), (-0.46, -0.32), 0.36), ((0.0, -1.1), (-0.12, -0.7), (0.04, -0.34), 0.36), ((0.05, -1.1), (0.4, -0.8), (0.46, -0.38), 0.36),
                     ((0.08, -1.1), (0.85, -0.95), (0.86, -0.28), 0.4)],
        "ponytail": [((0.12, -1.08), (-0.9, -1.0), (-0.84, 0.16), 0.46), ((0.1, -1.06), (-0.5, -0.86), (-0.64, -0.28), 0.38), ((0.1, -1.08), (0.75, -0.98), (0.92, -0.05), 0.38), ((0.1, -1.05), (0.5, -0.8), (0.74, -0.4), 0.3)],
        "bob": [((0.2, -1.1), (-0.95, -1.05), (-0.88, 0.2), 0.46), ((0.18, -1.08), (-0.45, -0.86), (-0.6, -0.26), 0.4), ((0.12, -1.08), (0.0, -0.75), (-0.12, -0.36), 0.36), ((0.16, -1.1), (0.86, -1.0), (0.94, 0.14), 0.42), ((0.15, -1.06), (0.52, -0.8), (0.6, -0.4), 0.34)],
    }.get(style, [])
    if style == "curls":
        for x, y, r, t in ((-0.86, 0.02, 0.2, 2), (-0.74, -0.5, 0.29, 1), (-0.36, -0.78, 0.3, 3), (0.08, -0.84, 0.29, 0), (0.5, -0.74, 0.27, 2), (0.82, -0.46, 0.2, 4)):
            _curl(pen, x, y, r, col, t)
    for L in F:
        _lock(pen, *L, col)


def _face(pen, expr, old, hair, glasses, brow_k):
    ex, ey = (0.1, 0.6), 0.08
    bc = _mix(hair, (30, 22, 22), 0.35) if not old else _mix(hair, (90, 86, 90), 0.4)
    bw = 0.105 if brow_k else 0.07
    # brows: (inner lift, outer lift, height)
    inn, out, h = {"sad": (-0.13, 0.07, 0.0), "angry": (0.13, -0.09, 0.05), "wide": (-0.03, -0.02, -0.13), "happy": (0.0, 0.05, -0.07), "closed": (-0.05, 0.05, 0.02),
                   "wry": (0.1, -0.02, 0.0)}.get(expr, (0.0, 0.03, 0.0))
    for k, x in enumerate(ex):
        s = 1 if k == 0 else -1          # inner end points to the middle of the face
        i2, o2, h2 = (inn, out, h) if not (expr == "wry" and k == 1) else (-0.1, 0.03, -0.12)
        y = ey - 0.33 + h2
        pen.line(_bez((x - s * 0.17, y + o2), (x, y - 0.07 + (i2 + o2) / 2), (x + s * 0.15, y + i2)), bc, bw, taper=True)
        if expr == "happy":
            pen.line(_bez((x - 0.14, ey + 0.05), (x, ey - 0.15), (x + 0.14, ey + 0.05)), INK, 0.062)
        elif expr == "closed":
            pen.line(_bez((x - 0.13, ey), (x, ey + 0.13), (x + 0.13, ey)), INK, 0.055)
        else:
            r = 0.12 if expr == "wide" else 0.1
            pen.oval(x, ey, r, r * 1.18, INK)
            pen.oval(x + 0.03, ey - 0.045, 0.024, 0.026, (250, 246, 240))
    if old:
        line = (150, 96, 72)
        for x, s in ((-0.08, -1), (0.79, 1)):
            for j in (-1, 0, 1):
                pen.line([(x, ey + 0.06 + j * 0.05), (x + s * 0.09, ey + 0.08 + j * 0.1)], line, 0.02)
        pen.line(_bez((0.06, -0.5), (0.35, -0.56), (0.62, -0.49)), line, 0.02, taper=True)
        pen.line(_bez((0.1, 0.42), (0.02, 0.52), (0.08, 0.64)), line, 0.022, taper=True)
        pen.line(_bez((0.62, 0.42), (0.7, 0.52), (0.62, 0.62)), line, 0.022, taper=True)
    if glasses:
        for x in ex:
            pen.line([(x + 0.21 * math.cos(a), ey + 0.02 + 0.2 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 60)], (70, 58, 62), 0.034)
        pen.line([(ex[0] + 0.2, ey), (ex[1] - 0.2, ey)], (70, 58, 62), 0.032)
        pen.line([(ex[0] - 0.2, ey), (-0.72, ey - 0.03)], (70, 58, 62), 0.032)


@lru_cache(maxsize=160)
def head(design, R, face, expr, skin, style, hair, glasses=False, old=False, tilt=0, soft_brow=False):
    """RGBA head sprite; the head centre is the sprite centre."""
    pen = _Pen(R)
    _hair_back(pen, style, hair)
    shape = _spline([(-0.82, -0.42), (-0.84, 0.08), (-0.68, 0.6), (-0.22, 0.95), (0.3, 0.97), (0.74, 0.66), (0.92, 0.12), (0.88, -0.42), (0.42, -0.9), (-0.32, -0.92)])
    pen.oval(-0.84, 0.16, 0.2, 0.25, skin, ink=True)
    pen.line(_bez((-0.9, 0.06), (-0.78, 0.14), (-0.88, 0.28)), _mix(skin, (120, 50, 30), 0.45), 0.035, taper=True)
    pen.fill(shape, skin)
    # soft volume: shade under the hair and at the back, warm rim light along the jaw
    n = pen.im.size[0]
    m = Image.new("L", (n, n), 0)
    ImageDraw.Draw(m).polygon([pen.pt(p) for p in shape], fill=255)
    small = m.resize((n // 4, n // 4)).filter(ImageFilter.GaussianBlur(0.17 * pen.k / 4)).resize((n, n))
    edge = ImageChops.multiply(m, ImageChops.invert(small))
    yy = np.linspace(-C, C, n, dtype=np.float32)[:, None]
    xx = np.linspace(-C, C, n, dtype=np.float32)[None, :]
    e = np.asarray(edge, np.float32) / 255
    mk = np.asarray(m, np.float32) / 255
    arr = np.asarray(pen.im, np.float32).copy()
    shade = mk * np.clip(0.30 * np.clip(-0.12 - yy, 0, 0.6) / 0.6 + 0.22 * np.clip(-0.35 - xx, 0, 0.5) / 0.5, 0, 1)
    arr[..., :3] *= (1 - shade)[..., None]
    rim = np.clip(e * 2.6, 0, 1) * np.clip((yy + 0.2) / 0.7, 0, 1)
    arr[..., :3] += (np.array([255, 226, 160], np.float32) - arr[..., :3]) * (rim * 0.62)[..., None]
    pen.im = Image.fromarray(arr.clip(0, 255).astype(np.uint8), "RGBA"); pen.d = ImageDraw.Draw(pen.im)
    _face(pen, expr, old, hair, glasses, not soft_brow)
    _hair_front(pen, style, hair)
    im = pen.im
    if face < 0:
        im = im.transpose(Image.FLIP_LEFT_RIGHT)
    if tilt:
        im = im.rotate(-tilt, Image.BICUBIC)
    if design in ("NIGHT", "RETRO"):
        a = im.split()[3]
        arr = np.asarray(im.convert("RGB"), np.float32)
        if design == "NIGHT":
            arr = arr * np.array([0.90, 0.93, 0.98], np.float32) + np.array([0, 2, 6], np.float32)
        else:  # monochrome tube: lift the dark hair off the black set
            g = arr @ np.array([0.3, 0.59, 0.11], np.float32)
            arr = np.repeat((34 + 0.86 * g)[..., None], 3, 2)
        im = Image.merge("RGBA", (*Image.fromarray(arr.clip(0, 255).astype(np.uint8)).split(), a))
    sz = int(2 * C * R)
    return im.resize((sz, sz), Image.LANCZOS)
