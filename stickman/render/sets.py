"""Location set library. Each set is drawn fresh per scene with the scene's time, weather and mood,
so the background changes with the story while the design treatment stays locked.

A set function draws into a Painter and returns a list of light specs:
  ("pool", cx, cy, rx, ry, rgb, k)   soft elliptical light
  ("cone", x_top, y_top, x_bot, y_bot, w_top, w_bot, rgb, k)
  ("rect", x0, y0, x1, y1, rgb, k)   window / screen glow
"""
import math
import numpy as np
from .style import W, H, GROUND, SS, TIME_SKY, clamp

GY = GROUND
WARM = (255, 200, 120)
COOL = (140, 190, 255)


def _rng(seed):
    return np.random.default_rng(seed)


# --------------------------------------------------------------------------- shared pieces
def sky(P, y0, y1, x0=0, x1=W, seed=1, skyline=True, stars=True, orb=True, clouds=True):
    top, bot = TIME_SKY[P.time]
    if P.weather in ("rain", "fog", "snow"):
        top = tuple(int(c * 0.6 + 70 * 0.4) for c in top)
        bot = tuple(int(c * 0.6 + 90 * 0.4) for c in bot)
    n = 36
    for i in range(n):
        k = i / (n - 1)
        c = tuple(int(top[j] * (1 - k) + bot[j] * k) for j in range(3))
        P.R(x0, y0 + (y1 - y0) * i / n, x1, y0 + (y1 - y0) * (i + 1) / n + 1, c, ol=False)
    r = _rng(seed)
    if stars and P.time == "night" and P.weather == "clear":
        for _ in range(int((x1 - x0) * (y1 - y0) / 9000)):
            sx, sy = r.uniform(x0, x1), r.uniform(y0, y0 + (y1 - y0) * 0.7)
            s = r.uniform(1.2, 3.0)
            P.E(sx - s, sy - s, sx + s, sy + s, (255, 255, 240) if not P.retro else (150, 150, 150), ol=False, raw=True)
    lights = []
    if orb and P.weather != "fog":
        ox, oy = x0 + (x1 - x0) * 0.22, y0 + (y1 - y0) * 0.22
        rad = 46 if (x1 - x0) > 600 else 18
        if P.time == "night":
            col = (225, 232, 245)
        elif P.time in ("dusk", "dawn"):
            col = (255, 180, 110); oy = y0 + (y1 - y0) * 0.62
        else:
            col = (255, 244, 200)
        if P.retro:
            P.d.ellipse([(ox - rad) * SS, (oy - rad) * SS, (ox + rad) * SS, (oy + rad) * SS], outline=(150, 150, 150, 255), width=3 * SS)
        else:
            P.E(ox - rad, oy - rad, ox + rad, oy + rad, col, ol=False, raw=True)
            lights.append(("pool", ox, oy, rad * 3.2, rad * 3.2, col, 0.22))
    if clouds and P.weather in ("clear", "fog") and P.time != "night":
        for _ in range(4):
            cx, cy = r.uniform(x0, x1), r.uniform(y0 + 40, y0 + (y1 - y0) * 0.5)
            for k in range(4):
                w = r.uniform(60, 120)
                P.E(cx + k * 50 - w / 2, cy - w * 0.25 + (k % 2) * 10, cx + k * 50 + w / 2, cy + w * 0.25, (235, 235, 245), ol=False)
    if P.weather in ("rain", "snow"):
        for _ in range(6):
            cx, cy = r.uniform(x0, x1), r.uniform(y0, y0 + (y1 - y0) * 0.4)
            for k in range(5):
                w = r.uniform(90, 160)
                P.E(cx + k * 60 - w / 2, cy - w * 0.25, cx + k * 60 + w / 2, cy + w * 0.3, (110, 115, 130), ol=False)
    if skyline:
        lights += city_skyline(P, x0, x1, y1, seed=seed + 7, hmin=80, hmax=330)
    return lights


def city_skyline(P, x0, x1, base, seed=3, hmin=60, hmax=260, lit_p=None):
    r = _rng(seed)
    x = x0 - 10
    lights = []
    lit_p = lit_p if lit_p is not None else (0.35 if P.time in ("night", "dusk") else 0.06)
    while x < x1:
        bw, bh = int(r.integers(50, 120)), int(r.integers(hmin, hmax))
        shade = r.uniform(0.7, 1.0)
        P.R(x, base - bh, x + bw, base, tuple(int(c * shade) for c in (60, 72, 100)), ol=True)
        if r.random() < 0.3:  # antenna / water tank detail
            P.LN([(x + bw / 2, base - bh), (x + bw / 2, base - bh - 30)], (60, 72, 100), 3)
        for wy in range(base - bh + 14, base - 12, 22):
            for wx in range(x + 8, x + bw - 12, 18):
                if r.random() < lit_p:
                    if P.retro:
                        P.d.rectangle([wx * SS, wy * SS, (wx + 7) * SS, (wy + 9) * SS], fill=(90, 90, 90, 255))
                    else:
                        P.R(wx, wy, wx + 8, wy + 10, (255, 214, 140) if P.time in ("night", "dusk") else (170, 200, 230), ol=False, raw=P.time in ("night", "dusk"))
        x += bw + int(r.integers(0, 14))
    return lights


def floor(P, y0, kind="boards", col=(120, 86, 60), y1=H):
    P.R(-10, y0, W + 10, y1, col, ol=True)
    dark = tuple(int(c * 0.66) for c in col)
    vx = W / 2
    if kind == "boards":
        for x in range(-600, W + 700, 90):  # perspective lines
            P.LN([(vx + (x - vx) * 0.35, y0), (x, y1)], dark, 2)
        y, step = y0 + 10, 14
        while y < y1:
            P.LN([(0, y), (W, y)], dark, 2)
            step *= 1.18; y += step
    elif kind == "tiles":
        for x in range(-800, W + 900, 120):
            P.LN([(vx + (x - vx) * 0.3, y0), (x, y1)], dark, 2)
        y, step = y0 + 12, 18
        while y < y1:
            P.LN([(0, y), (W, y)], dark, 2)
            step *= 1.22; y += step
    elif kind == "street":
        P.R(-10, y0, W + 10, y0 + 70, (110, 110, 118))  # kerb/sidewalk
        for x in range(0, W, 120):
            P.LN([(x, y0), (x - 10, y0 + 70)], dark, 2)
        P.R(-10, y0 + 70, W + 10, y1, (58, 60, 68))
        for x in range(-200, W + 300, 260):  # lane dashes in perspective
            P.R(x, y0 + 230, x + 120, y0 + 244, (220, 210, 150), ol=False)
    elif kind == "grass":
        r = _rng(9)
        for _ in range(260):
            gx, gy = r.uniform(0, W), r.uniform(y0 + 6, y1)
            hgt = 6 + (gy - y0) * 0.03
            P.LN([(gx, gy), (gx + r.uniform(-4, 4), gy - hgt)], tuple(int(c * 1.25) for c in col), 2)
    elif kind == "sand":
        r = _rng(5)
        for _ in range(140):
            gx, gy = r.uniform(0, W), r.uniform(y0 + 6, y1)
            P.E(gx, gy, gx + 4, gy + 2, dark, ol=False)
    elif kind == "rock":
        r = _rng(12)
        for _ in range(30):
            gx, gy = r.uniform(0, W), r.uniform(y0 + 20, y1)
            s = r.uniform(20, 70)
            P.PG([(gx, gy), (gx + s, gy - s * 0.3), (gx + s * 1.6, gy + s * 0.2), (gx + s * 0.6, gy + s * 0.5)], dark)
    P.LN([(-10, y0), (W + 10, y0)], tuple(int(c * 0.5) for c in col), 4)


def window(P, x, y, w, h, seed=2, curtain=(150, 70, 70), blinds=False):
    lights = []
    if not P.retro:
        sky(P, y, y + h, x, x + w, seed=seed, skyline=False, clouds=False)
        city_skyline(P, x, x + w, y + h, seed=seed, hmin=30, hmax=int(h * 0.6))
    else:
        P.d.rectangle([x * SS, y * SS, (x + w) * SS, (y + h) * SS], fill=(6, 6, 8, 255))
        city_skyline(P, x, x + w, y + h, seed=seed, hmin=30, hmax=int(h * 0.6))
    fc = (230, 225, 215)
    for box in ([x - 8, y - 8, x + w + 8, y + 4], [x - 8, y + h - 4, x + w + 8, y + h + 8], [x - 8, y, x + 4, y + h],
                [x + w - 4, y, x + w + 8, y + h], [x + w / 2 - 4, y, x + w / 2 + 4, y + h], [x, y + h / 2 - 3, x + w, y + h / 2 + 3]):
        P.R(*box, fc, ol=P.retro)
    P.R(x - 24, y + h + 4, x + w + 24, y + h + 18, fc)
    if blinds:
        for yy in range(int(y) + 10, int(y + h * 0.45), 12):
            P.LN([(x, yy), (x + w, yy)], (200, 200, 190), 3)
    elif curtain:
        P.LN([(x - 50, y - 24), (x + w + 50, y - 24)], (60, 50, 50), 5)
        for side in (0, 1):
            cx0 = x - 46 if side == 0 else x + w + 6
            P.PG([(cx0, y - 24), (cx0 + 40, y - 24), (cx0 + 34 + (10 if side == 0 else -10), y + h + 40), (cx0 - 4, y + h + 40)], curtain)
            for k in range(1, 3):
                P.LN([(cx0 + k * 13, y - 20), (cx0 + k * 13 + (3 if side == 0 else -3), y + h + 36)], tuple(int(c * 0.7) for c in curtain), 2)
    if P.time in ("day", "dawn", "dusk"):
        col = (255, 220, 170) if P.time != "day" else (220, 235, 255)
        lights.append(("cone", x + w / 2, y + h / 2, x + w / 2 + 120, GY + 60, w * 0.5, w * 1.2, col, 0.18))
    return lights


def wall(P, y0, col, stripe=None, pattern="stripe"):
    P.R(-10, y0, W + 10, GY, col, ol=False)
    if P.retro:
        P.LN([(-10, y0), (W + 10, y0)], 0, 2)
        for x in range(60, W, 120):
            P.LN([(x, y0 + 4), (x, y0 + 14)], 0, 2)
        return
    stripe = stripe or tuple(int(c * 0.9) for c in col)
    if pattern == "stripe":
        for x in range(20, W, 54):
            P.R(x, y0, x + 22, GY, stripe, ol=False)
            for yd in range(y0 + 30, GY - 20, 60):
                P.E(x + 34, yd, x + 42, yd + 8, stripe, ol=False)
    elif pattern == "brick":
        for i, yy in enumerate(range(y0, GY, 34)):
            P.LN([(0, yy), (W, yy)], stripe, 2)
            off = (i % 2) * 40
            for xx in range(off, W, 80):
                P.LN([(xx, yy), (xx, yy + 34)], stripe, 2)
    elif pattern == "panel":
        for xx in range(0, W, 180):
            P.R(xx + 14, y0 + 40, xx + 166, GY - 200, stripe, ol=False)
        P.R(-10, GY - 170, W + 10, GY - 160, stripe, ol=False)
    P.R(-10, GY - 22, W + 10, GY, tuple(int(c * 1.15) for c in col))  # baseboard


def frame_pic(P, x, y, w, h, inner=(70, 90, 120)):
    P.R(x, y, x + w, y + h, (150, 110, 70))
    P.R(x + 8, y + 8, x + w - 8, y + h - 8, inner, ol=False)
    P.PG([(x + 12, y + h - 12), (x + w * 0.4, y + h * 0.45), (x + w * 0.62, y + h * 0.7), (x + w * 0.75, y + h * 0.5), (x + w - 12, y + h - 12)], (90, 140, 100), ol=False)


def clock(P, x, y, r=34, hour=3):
    P.E(x - r, y - r, x + r, y + r, (235, 230, 220))
    a = math.radians(hour * 30)
    P.LN([(x, y), (x, y - r * 0.65)], (40, 40, 40), 4)
    P.LN([(x, y), (x + r * 0.45 * math.sin(a), y - r * 0.45 * math.cos(a))], (40, 40, 40), 4)


def plant(P, x, base, healthy=True, s=1.0):
    P.PG([(x - 34 * s, base - 70 * s), (x + 34 * s, base - 70 * s), (x + 26 * s, base), (x - 26 * s, base)], (180, 100, 70))
    leaf = (80, 160, 90) if healthy else (140, 130, 70)
    for a in ((-60, -30, 0, 30, 60) if healthy else (-50, 10, 50)):
        rr = math.radians(a)
        L = (110 if healthy else 50) * s
        ex, ey = x + L * 0.8 * math.sin(rr), base - 70 * s - L * math.cos(rr) + (0 if healthy else 30 * s)
        P.LN([(x, base - 70 * s), (ex, ey)], (50, 110, 60) if healthy else (100, 100, 60), 5 * s)
        P.E(ex - 22 * s, ey - 12 * s, ex + 22 * s, ey + 12 * s, leaf)


def desk(P, x, w=340, base=GY, laptop=False, monitor=False, papers=0):
    P.R(x, base - 200, x + w, base - 184, (150, 105, 70))
    P.R(x + 14, base - 184, x + 30, base, (120, 84, 56)); P.R(x + w - 30, base - 184, x + w - 14, base, (120, 84, 56))
    P.R(x + w - 140, base - 184, x + w - 30, base - 110, (135, 95, 64))
    P.E(x + w - 92, base - 152, x + w - 78, base - 140, (200, 180, 120))
    lights = []
    if monitor:
        mx = x + w * 0.5
        P.R(mx - 90, base - 330, mx + 90, base - 220, (40, 44, 56))
        P.R(mx - 80, base - 322, mx + 80, base - 228, (110, 170, 230), ol=False)
        P.R(mx - 8, base - 220, mx + 8, base - 200, (60, 60, 70))
        lights.append(("pool", mx, base - 270, 220, 160, (120, 180, 255), 0.25))
    if laptop:
        P.PG([(x + 40, base - 200), (x + 150, base - 200), (x + 160, base - 206), (x + 30, base - 206)], (150, 150, 160))
        P.PG([(x + 46, base - 206), (x + 140, base - 206), (x + 132, base - 290), (x + 54, base - 290)], (60, 64, 80))
    for i in range(papers):
        P.R(x + w - 120 + i * 3, base - 206 - i * 5, x + w - 40 + i * 3, base - 200 - i * 5, (240, 236, 224), ol=False)
    return lights


def chair(P, x, base=GY, face=1):
    s = face
    P.R(min(x - 60 * s, x + 38 * s), base - 118, max(x - 60 * s, x + 38 * s), base - 104, (110, 80, 60))
    P.R(x - 62 * s if s > 0 else x + 48, base - 270, x - 48 * s if s > 0 else x + 62, base, (100, 72, 54))
    P.R(x + 26 * s if s > 0 else x - 38, base - 104, x + 38 * s if s > 0 else x - 26, base, (100, 72, 54))


def bookshelf(P, x, w=170, h=420, base=GY, seed=4):
    P.R(x, base - h, x + w, base, (120, 84, 56))
    cols = [(190, 70, 60), (70, 110, 170), (220, 180, 80), (90, 150, 110), (160, 90, 150), (230, 230, 220), (80, 80, 90)]
    r = _rng(seed)
    for yb in range(base - h + 14, base - 20, 100):
        P.LN([(x, yb + 86), (x + w, yb + 86)], (90, 62, 42), 4)
        bx = x + 10
        while bx < x + w - 24:
            bw, bh = int(r.integers(14, 26)), int(r.integers(55, 80))
            P.R(bx, yb + 86 - bh, bx + bw, yb + 86, cols[int(r.integers(len(cols)))]); bx += bw + 3


def lamp_post(P, x, base=GY + 40, on=True):
    P.R(x - 6, base - 420, x + 6, base, (60, 64, 76))
    P.LN([(x, base - 420), (x + 50, base - 440)], (60, 64, 76), 8)
    P.PG([(x + 30, base - 444), (x + 80, base - 444), (x + 70, base - 424), (x + 40, base - 424)], (240, 220, 160) if on else (90, 90, 90))
    if on and P.time in ("night", "dusk"):
        return [("cone", x + 55, base - 424, x + 55, base + 30, 20, 220, WARM, 0.45)]
    return []


def tree(P, x, base, s=1.0, seed=1, bare=False):
    r = _rng(seed)
    P.PG([(x - 14 * s, base), (x + 14 * s, base), (x + 8 * s, base - 200 * s), (x - 8 * s, base - 200 * s)], (110, 80, 60))
    P.LN([(x, base - 150 * s), (x - 60 * s, base - 230 * s)], (110, 80, 60), 8 * s)
    P.LN([(x, base - 170 * s), (x + 70 * s, base - 250 * s)], (110, 80, 60), 8 * s)
    if bare:
        return
    leaf = (70, 140, 80) if P.time != "dusk" else (150, 120, 70)
    for _ in range(9):
        cx, cy = x + r.uniform(-110, 110) * s, base - r.uniform(200, 330) * s
        rr = r.uniform(50, 85) * s
        P.E(cx - rr, cy - rr, cx + rr, cy + rr, tuple(int(c * r.uniform(0.85, 1.1)) for c in leaf))


def bench(P, x, base=GY):
    P.R(x, base - 70, x + 260, base - 58, (150, 105, 70))
    P.R(x, base - 130, x + 260, base - 112, (150, 105, 70))
    for lx in (x + 20, x + 230):
        P.R(lx, base - 58, lx + 12, base, (70, 70, 80))


# --------------------------------------------------------------------------- locations
def loc_bedroom(P, sc):
    L = []
    wall(P, 470, (92, 96, 120))
    L += window(P, 600, 560, 260, 240, seed=sc.get("seed", 2))
    frame_pic(P, 140, 580, 130, 100)
    clock(P, 360, 610, hour=sc.get("clock", 2))
    P.PG([(880, 620), (1000, 630), (990, 790), (870, 780)], (200, 90, 80))
    P.R(60, GY - 250, 94, GY, (120, 84, 60), r=8)
    P.R(80, GY - 70, 520, GY - 10, (120, 84, 60))
    P.R(86, GY - 118, 516, GY - 66, (225, 225, 230), r=12)
    P.PG([(230, GY - 124), (516, GY - 124), (526, GY - 40), (240, GY - 40)], (90, 120, 180))
    P.R(106, GY - 150, 210, GY - 112, (240, 240, 240), r=16)
    P.R(560, GY - 120, 640, GY, (140, 100, 70))
    P.PG([(570, GY - 140), (614, GY - 140), (604, GY - 176), (580, GY - 176)], (210, 200, 180))
    P.LABEL(300, GY + 40, "bed")
    floor(P, GY, "boards")
    P.E(560, GY + 40, 1000, GY + 110, (150, 70, 70))
    L.append(("pool", 592, GY - 170, 200, 160, WARM, 0.35 if P.time == "night" else 0.1))
    return L


def loc_apartment(P, sc):
    L = []
    wall(P, 470, (110, 100, 96), pattern="panel")
    L += window(P, 120, 560, 240, 260, seed=sc.get("seed", 5), blinds=True, curtain=None)
    # kitchen counter + cabinets
    P.R(560, GY - 220, 1060, GY, (160, 150, 140))
    P.R(560, GY - 232, 1060, GY - 216, (200, 196, 190))
    for xx in range(570, 1060, 122):
        P.R(xx, GY - 200, xx + 110, GY - 20, (150, 140, 130)); P.E(xx + 90, GY - 120, xx + 98, GY - 112, (220, 200, 150))
    for xx in range(570, 1060, 122):
        P.R(xx, 560, xx + 110, 720, (150, 140, 130))
    P.R(720, GY - 300, 790, GY - 232, (230, 230, 230)); P.R(820, GY - 262, 860, GY - 232, (220, 120, 90))
    P.LN([(940, GY - 232), (940, GY - 320), (980, GY - 320)], (180, 180, 190), 6)
    # table
    P.R(140, GY - 160, 460, GY - 146, (150, 105, 70))
    P.R(160, GY - 146, 172, GY, (120, 84, 56)); P.R(428, GY - 146, 440, GY, (120, 84, 56))
    P.LABEL(300, GY + 40, "kitchen")
    floor(P, GY, "tiles", (150, 140, 130))
    L.append(("pool", 300, 520, 300, 160, WARM, 0.3))
    return L


def loc_office(P, sc):
    L = []
    wall(P, 460, (120, 126, 136), pattern="panel")
    for i, x in enumerate((70, 400, 730)):
        L += window(P, x, 520, 280, 300, seed=11 + i, curtain=None, blinds=True)
    L += desk(P, 60, 360, monitor=True, papers=4)
    L += desk(P, 640, 360, monitor=True, papers=1)
    chair(P, 250); chair(P, 820)
    P.R(470, GY - 170, 560, GY, (170, 170, 175))  # water cooler / bin
    P.R(480, GY - 260, 550, GY - 170, (170, 210, 240))
    P.LABEL(540, GY + 40, "office")
    floor(P, GY, "tiles", (110, 116, 130))
    L.append(("rect", 0, 400, W, 430, (220, 230, 255), 0.12))
    return L


def loc_classroom(P, sc):
    L = []
    wall(P, 460, (150, 140, 110))
    P.R(140, 540, 940, 860, (50, 80, 60))  # chalkboard
    P.R(130, 860, 950, 876, (150, 110, 70))
    txt = sc.get("board", "")
    if txt and not P.retro:
        from .style import font
        P.d.text((540 * SS, 700 * SS), txt, font=font("Poppins-600.ttf", 52 * SS), fill=(235, 235, 220, 230), anchor="mm")
    clock(P, 1000, 560, 30, hour=sc.get("clock", 9))
    for x in (120, 470, 820):
        P.R(x, GY - 150, x + 220, GY - 136, (170, 120, 80))
        P.R(x + 20, GY - 136, x + 32, GY, (90, 90, 100)); P.R(x + 188, GY - 136, x + 200, GY, (90, 90, 100))
    P.LABEL(540, GY + 40, "classroom")
    floor(P, GY, "boards", (140, 110, 80))
    return L


def loc_hallway(P, sc):
    L = []
    wall(P, 460, (130, 140, 150))
    for x in range(30, W, 96):  # lockers
        P.R(x, 640, x + 88, GY - 10, (80, 110, 160))
        for yy in (680, 700, 720):
            P.LN([(x + 20, yy), (x + 68, yy)], (50, 80, 120), 3)
        P.R(x + 70, 900, x + 78, 940, (200, 200, 210))
    P.R(380, 500, 700, 600, (240, 236, 224))  # notice board
    if sc.get("sign") and not P.retro:
        from .style import font
        P.d.text((540 * SS, 550 * SS), sc["sign"], font=font("Poppins-700.ttf", 34 * SS), fill=(40, 40, 40, 255), anchor="mm")
    for x in (200, 540, 880):
        L.append(("pool", x, 480, 160, 90, (255, 250, 230), 0.25))
    P.LABEL(540, GY + 40, "hallway")
    floor(P, GY, "tiles", (170, 170, 160))
    return L


def loc_stage(P, sc):
    """audition hall / theatre: curtains, stage boards, sign-up board in the wings."""
    L = []
    P.R(-10, 380, W + 10, GY, (40, 30, 40), ol=False)
    for side in (0, 1):
        x0 = -10 if side == 0 else W - 200
        P.R(x0, 380, x0 + 210, GY, (150, 30, 40))
        for k in range(6):
            fx = x0 + 18 + k * 32
            P.LN([(fx, 390), (fx + (4 if k % 2 else -4), GY)], (100, 20, 30), 4)
    P.PG([(-10, 380), (W + 10, 380), (W + 10, 470), (W * 0.5, 520), (-10, 470)], (170, 40, 50))
    P.R(240, GY - 20, 840, GY, (150, 110, 70))
    for x in (380, 540, 700):  # footlights
        P.E(x - 18, GY + 4, x + 18, GY + 22, (250, 220, 150), ol=False, raw=True)
    if sc.get("piano"):
        px = sc.get("piano_x", 380)
        P.R(px - 160, GY - 210, px + 60, GY - 110, (30, 30, 34))
        for k in range(9):
            P.R(px - 150 + k * 23, GY - 110, px - 130 + k * 23, GY - 74, (240, 240, 240), ol=True)
        P.R(px - 150, GY - 74, px - 136, GY, (30, 30, 34)); P.R(px + 30, GY - 74, px + 44, GY, (30, 30, 34))
    if sc.get("mic", True) and not sc.get("piano"):
        P.LN([(540, GY), (540, GY - 260)], (90, 90, 100), 5); P.E(528, GY - 290, 552, GY - 254, (60, 60, 70))
        P.LN([(510, GY), (570, GY)], (90, 90, 100), 6)
    P.R(820, 760, 990, 980, (230, 225, 210))  # sign-up sheet
    for yy in range(800, 960, 26):
        P.LN([(840, yy), (970, yy)], (120, 120, 130), 2)
    P.LABEL(905, 1000, "sign-up")
    floor(P, GY, "boards", (110, 70, 50))
    L.append(("cone", 540, 300, 540, GY + 40, 40, 300, (255, 230, 180), 0.35))
    return L


def loc_cafe(P, sc):
    L = []
    wall(P, 460, (120, 90, 70), pattern="brick")
    L += window(P, 80, 540, 380, 320, seed=21, curtain=None)
    P.R(620, GY - 210, 1080, GY, (100, 70, 50))  # counter
    P.R(620, GY - 222, 1080, GY - 206, (180, 150, 110))
    P.R(760, GY - 330, 860, GY - 222, (170, 170, 180))  # coffee machine
    P.R(780, GY - 310, 840, GY - 280, (40, 40, 50))
    for x in (680, 900):
        P.LN([(x, 460), (x, 560)], (60, 60, 60), 2)
        P.PG([(x - 40, 600), (x + 40, 600), (x + 24, 560), (x - 24, 560)], (230, 190, 120))
        L.append(("cone", x, 600, x, GY - 200, 30, 150, WARM, 0.4))
    P.R(560, 520, 720, 640, (40, 40, 40))  # menu board
    for x in (180, 400):
        P.E(x - 80, GY - 150, x + 80, GY - 130, (150, 105, 70))
        P.R(x - 6, GY - 130, x + 6, GY, (70, 70, 80))
    P.LABEL(300, GY + 40, "cafe")
    floor(P, GY, "tiles", (130, 100, 80))
    return L


def loc_street(P, sc):
    L = sky(P, 0, 900, seed=sc.get("seed", 3), skyline=True)
    # storefronts row
    cols = [(150, 90, 80), (90, 120, 150), (170, 150, 100), (100, 140, 110)]
    for i, x in enumerate(range(-20, W, 280)):
        c = cols[i % 4]
        P.R(x, 640, x + 270, GY, c)
        P.R(x + 20, 860, x + 250, GY - 20, (60, 70, 90))
        P.R(x + 30, 870, x + 240, GY - 160, (240, 210, 140) if P.time in ("night", "dusk") else (170, 200, 230), ol=False,
            raw=P.time in ("night", "dusk"))
        P.PG([(x + 10, 840), (x + 260, 840), (x + 280, 880), (x - 10, 880)], tuple(int(v * 1.2) for v in c))
        for k in range(0, 270, 40):
            P.LN([(x + k, 840), (x + k - 4, 880)], tuple(int(v * 0.7) for v in c), 3)
        for wy in (680, 760):
            for wx in (x + 40, x + 150):
                P.R(wx, wy, wx + 70, wy + 50, (60, 70, 90))
        if P.time in ("night", "dusk"):
            L.append(("rect", x + 30, 870, x + 240, GY - 160, WARM, 0.25))
    floor(P, GY, "street")
    L += lamp_post(P, 120); L += lamp_post(P, 820)
    P.LABEL(540, GY + 300, "main street")
    return L


def loc_park(P, sc):
    L = sky(P, 0, GY - 100, seed=sc.get("seed", 4), skyline=True)
    P.PG([(-10, GY - 160), (300, GY - 220), (700, GY - 180), (W + 10, GY - 240), (W + 10, GY), (-10, GY)], (70, 120, 80))
    tree(P, 150, GY, 1.1, seed=1, bare=sc.get("bare", False))
    tree(P, 900, GY, 1.3, seed=2, bare=sc.get("bare", False))
    if sc.get("bench", True):  # bench=0 leaves it out; stand things=bench@x@1290 anywhere instead
        bench(P, 420)
    L += lamp_post(P, 760, GY)
    floor(P, GY, "grass", (60, 110, 70))
    P.PG([(380, GY), (700, GY), (900, H), (180, H)], (150, 130, 100))  # path
    P.LABEL(540, GY + 40, "park")
    return L


def loc_rooftop(P, sc):
    L = sky(P, 0, GY - 40, seed=sc.get("seed", 6), skyline=True)
    city_skyline(P, -20, W + 20, GY - 40, seed=31, hmin=40, hmax=200)
    P.R(-10, GY - 70, W + 10, GY, (90, 90, 100))  # parapet
    P.R(760, GY - 260, 900, GY - 70, (110, 110, 120))  # vent box
    P.R(780, GY - 300, 880, GY - 260, (90, 90, 100))
    P.LN([(100, GY - 70), (100, GY - 300)], (90, 90, 100), 4)
    P.LN([(100, GY - 300), (260, GY - 240)], (90, 90, 100), 2)  # antenna wires
    floor(P, GY, "tiles", (80, 80, 90))
    P.LABEL(540, GY + 40, "rooftop")
    return L


def loc_station(P, sc):
    L = []
    P.R(-10, 380, W + 10, 520, (70, 74, 84))
    for x in range(0, W, 120):
        P.LN([(x, 380), (x + 60, 520)], (50, 54, 64), 3)
    P.R(-10, 520, W + 10, GY - 120, (120, 124, 134), ol=False)
    # train
    P.R(-10, 700, W + 10, GY - 60, (180, 60, 60) if sc.get("train", True) else (40, 40, 50))
    if sc.get("train", True):
        for x in range(30, W, 170):
            P.R(x, 760, x + 130, 900, (200, 220, 240) if P.time != "night" else (250, 230, 170), raw=P.time == "night")
        P.R(-10, 960, W + 10, 980, (230, 230, 230))
    P.R(-10, GY - 60, W + 10, GY, (230, 200, 60))  # platform edge
    for x in range(0, W, 30):
        P.LN([(x, GY - 60), (x, GY)], (150, 130, 40), 2)
    P.R(380, 560, 700, 640, (20, 20, 30))  # departure board
    if not P.retro:
        from .style import font
        P.d.text((540 * SS, 600 * SS), sc.get("board", "PLATFORM 4"), font=font("SpaceMono-Bold.ttf", 30 * SS), fill=(255, 190, 60, 255), anchor="mm")
    floor(P, GY, "tiles", (150, 150, 155))
    for x in (200, 540, 880):
        L.append(("pool", x, 520, 200, 100, (240, 245, 255), 0.25))
    P.LABEL(540, GY + 40, "platform 4")
    return L


def loc_gym(P, sc):
    L = []
    wall(P, 460, (100, 110, 130), pattern="panel")
    if not sc.get("plain"):  # plain=1 is a bare practice hall
        P.R(200, 520, 880, 640, (220, 220, 230))  # banner
        if not P.retro:
            from .style import font
            P.d.text((540 * SS, 580 * SS), sc.get("banner", "NO SHORTCUTS"), font=font("Poppins-700.ttf", 48 * SS), fill=(30, 50, 120, 255), anchor="mm")
        P.R(80, GY - 40, 360, GY - 20, (60, 60, 70))  # bench press
        P.LN([(60, GY - 200), (380, GY - 200)], (180, 180, 190), 8)
        for x in (70, 350):
            P.E(x - 30, GY - 250, x + 30, GY - 150, (60, 60, 70))
        for i in range(5):  # dumbbell rack
            P.R(700 + i * 70, GY - 90, 750 + i * 70, GY - 70, (70, 70, 80))
        P.R(690, GY - 70, 1050, GY, (90, 90, 100))
    P.LABEL(540, GY + 40, "gym")
    floor(P, GY, "tiles", (70, 70, 80))
    for x in (200, 540, 880):
        L.append(("pool", x, 470, 200, 90, (240, 245, 255), 0.3))
    return L


def loc_hospital(P, sc):
    L = []
    wall(P, 460, (190, 200, 200), pattern="panel")
    L += window(P, 700, 560, 260, 260, seed=41, curtain=(140, 170, 170))
    P.R(80, GY - 160, 560, GY - 110, (230, 235, 240))  # bed
    P.R(70, GY - 300, 100, GY, (170, 180, 190)); P.R(540, GY - 220, 570, GY, (170, 180, 190))
    P.R(90, GY - 110, 560, GY - 90, (150, 160, 170))
    P.R(600, GY - 380, 640, GY, (190, 190, 200))  # monitor stand
    P.R(580, GY - 460, 700, GY - 370, (40, 50, 60))
    pts = [(590 + k * 10, GY - 415 + (24 if k % 4 == 2 else 0) - (30 if k % 4 == 3 else 0)) for k in range(11)]
    P.LN(pts, (120, 255, 160), 3, raw=not P.retro)
    L.append(("pool", 640, GY - 415, 120, 90, (120, 255, 160), 0.25))
    P.LABEL(320, GY + 40, "ward 3")
    floor(P, GY, "tiles", (170, 180, 180))
    return L


def loc_hilltop(P, sc):
    L = sky(P, 0, GY, seed=sc.get("seed", 8), skyline=False)
    P.PG([(-10, 1000), (200, 820), (420, 960), (640, 760), (900, 940), (W + 10, 860), (W + 10, GY), (-10, GY)], (80, 90, 120))
    P.PG([(560, 820), (640, 760), (720, 830)], (230, 235, 245), ol=False)  # snow cap
    P.PG([(-10, GY - 60), (300, GY - 140), (620, GY - 40), (W + 10, GY - 120), (W + 10, GY), (-10, GY)], (90, 120, 90))
    P.LN([(820, GY), (820, GY - 260)], (200, 200, 200), 5)  # summit flag pole
    P.PG([(820, GY - 260), (920, GY - 230), (820, GY - 200)], (230, 120, 50))
    floor(P, GY, "rock", (100, 100, 110))
    P.LABEL(820, GY + 40, "summit")
    return L


def loc_beach(P, sc):
    L = sky(P, 0, 1000, seed=sc.get("seed", 9), skyline=False)
    P.R(-10, 1000, W + 10, GY - 40, (50, 100, 160))
    for yy in range(1020, GY - 40, 26):
        P.LN([(0, yy), (W, yy)], (90, 140, 200), 2)
    if P.time in ("dusk", "dawn"):
        P.R(160, 1004, 330, 1012, (255, 190, 120), ol=False, raw=not P.retro)
    P.R(620, 980, W + 10, 1010, (120, 90, 60))  # pier
    for x in range(640, W, 70):
        P.R(x, 1010, x + 12, GY - 40, (100, 74, 50))
    floor(P, GY - 40, "sand", (200, 180, 130))
    P.LABEL(800, 1040, "old pier")
    return L


def loc_studio(P, sc):
    """music / practice room: acoustic panels, piano, guitar on stand."""
    L = []
    wall(P, 460, (80, 70, 90))
    for x in range(60, W, 170):
        for y in (520, 700):
            P.R(x, y, x + 140, y + 150, (110, 90, 120))
            for k in range(4):
                P.LN([(x + 20 + k * 30, y + 10), (x + 20 + k * 30, y + 140)], (90, 70, 100), 3)
    P.R(80, GY - 210, 520, GY - 110, (30, 30, 34))  # piano
    for k in range(18):
        P.R(90 + k * 23, GY - 110, 110 + k * 23, GY - 70, (240, 240, 240), ol=True)
    P.R(100, GY - 70, 116, GY, (30, 30, 34)); P.R(484, GY - 70, 500, GY, (30, 30, 34))
    P.E(800, GY - 220, 920, GY - 100, (190, 120, 60)); P.E(820, GY - 300, 900, GY - 200, (190, 120, 60))
    P.R(852, GY - 520, 868, GY - 280, (90, 60, 40))
    P.LABEL(300, GY + 40, "practice room")
    floor(P, GY, "boards", (90, 70, 60))
    L.append(("pool", 540, 500, 300, 160, (255, 180, 200), 0.25))
    return L


def loc_void(P, sc):
    """metaphor space: horizon + two cliffs and a gap (as in the reference)."""
    L = sky(P, 0, GY, seed=sc.get("seed", 10), skyline=sc.get("skyline", True), clouds=False)
    P.PG([(-10, GY), (470, GY), (400, H), (-10, H)], (40, 40, 52))
    P.PG([(830, GY), (W + 10, GY), (W + 10, H), (900, H)], (40, 40, 52))
    P.DANGER([(470, GY + 10), (830, GY + 10), (780, GY + 260), (530, GY + 260)])
    P.LABEL(650, GY + 300, "the gap")
    for (a, b) in ((60, 1380), (900, 1360)):
        P.LN([(a, b), (a + 80, b + 80)], (70, 70, 84), 2)
    return L


def loc_duplex(P, sc):
    """two flats, one above the other, cut open: floors at y=830 and y=GROUND."""
    L = sky(P, 0, GY, seed=sc.get("seed", 5), skyline=True)
    x0, x1 = 60, 1020
    P.R(x0 - 26, 470, x1 + 26, GY + 40, (120, 74, 60))  # outer walls
    for yy in range(484, GY + 30, 30):
        for xs in (x0 - 24, x1 + 2):
            P.LN([(xs, yy), (xs + 22, yy)], (90, 54, 44), 2)
    P.PG([(x0 - 60, 474), (x1 + 60, 474), (x1 + 20, 440), (x0 - 20, 440)], (84, 60, 60))  # roof
    P.R(x0, 486, x1, 830, (172, 150, 120), ol=False)
    P.R(x0, 880, x1, GY, (120, 134, 128), ol=False)
    if not P.retro:
        for x in range(x0 + 16, x1 - 20, 46):
            P.R(x, 486, x + 16, 830, (160, 138, 110), ol=False); P.R(x, 880, x + 16, GY, (110, 124, 118), ol=False)
    P.R(x0, 830, x1, 880, (110, 78, 54))  # the floor between them
    for x in range(x0 + 40, x1, 90):
        P.LN([(x, 832), (x, 878)], (78, 54, 38), 3)
    L += window(P, 120, 560, 130, 130, seed=3, curtain=None)
    P.R(330, 560, 560, 572, WOOD_C); bx = 340  # toy shelf
    for w, h, c in ((26, 40, (200, 90, 80)), (34, 28, (90, 150, 200)), (22, 50, (230, 190, 80)), (40, 34, (110, 170, 110))):
        P.R(bx, 560 - h, bx + w, 560, c); bx += w + 12
    P.LN([(700, 486), (700, 540)], (60, 60, 60), 3); P.PG([(664, 572), (736, 572), (718, 540), (682, 540)], (230, 190, 120))
    P.R(120, 990, 300, GY, (110, 76, 52))  # downstairs: dresser with plates, clock
    for yy in (1060, 1130, 1200):
        P.LN([(126, yy), (294, yy)], (80, 54, 38), 4)
    for k in range(3):
        P.E(138 + k * 52, 1012, 178 + k * 52, 1052, (222, 222, 214))
    clock(P, 420, 1010, 38, hour=sc.get("clock", 4))
    for k in range(sc.get("dents", 0)):  # broom marks in the plaster
        P.E(640 + (k * 47) % 130, 884 + (k * 5) % 9, 652 + (k * 47) % 130, 894 + (k * 5) % 9, (60, 60, 58), ol=False)
    P.LN([(900, 960), (900, GY)], (90, 76, 60), 8); P.PG([(850, 990), (950, 990), (926, 930), (874, 930)], (236, 200, 140))
    P.R(-10, GY, W + 10, H, (70, 64, 60))
    P.R(-10, GY, W + 10, GY + 26, (100, 96, 92))
    L += [("pool", 700, 620, 330, 200, WARM, 0.34), ("pool", 900, 1040, 300, 210, WARM, 0.36), ("pool", 420, 760, 300, 120, WARM, 0.12)]
    P.LABEL(540, GY + 60, "two floors")
    return L


def loc_lake(P, sc):
    """open water with hills behind; stand things=boat@540@1290@front on it."""
    L = sky(P, 0, 1000, seed=sc.get("seed", 12), skyline=False)
    P.PG([(-10, 940), (180, 800), (380, 900), (620, 760), (860, 890), (W + 10, 800), (W + 10, 1010), (-10, 1010)], (62, 92, 84))
    P.R(-10, 1000, W + 10, H, (48, 92, 128))
    r = _rng(3)
    for yy in range(1030, H, 46):
        for _ in range(3):
            x = r.uniform(-40, W); w = r.uniform(50, 170) * (0.6 + (yy - 1000) / 900)
            P.LN([(x, yy), (x + w, yy)], (96, 146, 180), 4)
    L.append(("pool", 540, 1180, 420, 160, WARM, 0.16))
    P.LABEL(300, 1420, "the lake")
    return L


def loc_landing(P, sc):
    """top of a stairwell, a front door standing open."""
    L = []
    wall(P, 470, (120, 124, 116), pattern="panel")
    P.R(560, 660, 900, GY, (96, 66, 48)); P.R(584, 684, 876, GY, (236, 196, 130))  # doorway, lit room behind
    P.R(600, 700, 860, GY, (206, 170, 120), ol=False)
    if sc.get("shut"):  # closed, with the light on behind it
        P.R(584, 684, 876, GY - 12, (130, 70, 56)); P.R(620, 730, 840, 940, (114, 60, 48)); P.R(620, 990, 840, 1230, (114, 60, 48))
        P.E(836, 960, 860, 984, (230, 200, 110)); P.R(584, GY - 12, 876, GY, (255, 226, 150), ol=False, raw=True)
        P.R(640, 600, 820, 644, (255, 226, 150), raw=True)  # lit window over the door
    else:
        P.PG([(876, 684), (1010, 720), (1010, GY + 40), (876, GY)], (130, 70, 56))  # open door
        P.E(980, 980, 1000, 1000, (230, 200, 110))
    P.R(940, 820, 972, 852, (230, 200, 110))
    P.PG([(-10, GY), (330, GY), (240, GY + 90), (-10, GY + 90)], (60, 56, 54))  # stairs going down
    for k in range(5):
        P.LN([(20 + k * 62, GY - 190 + k * 8), (20 + k * 62, GY)], (90, 70, 56), 6)
    P.LN([(-10, GY - 196), (330, GY - 150)], (150, 105, 70), 14)
    floor(P, GY, "tiles", (130, 124, 116))
    L += [("rect", 590, 690, 870, GY, WARM, 0.08 if sc.get("shut") else 0.4), ("pool", 720, GY + 40, 300, 80, WARM, 0.3), ("pool", 220, 520, 240, 160, WARM, 0.2)]
    P.LABEL(300, GY + 40, "landing")
    return L


def loc_library(P, sc):
    L = []
    wall(P, 460, (96, 84, 72))
    for i, x in enumerate((20, 215, 690, 885)):
        bookshelf(P, x, 180, 700, seed=4 + i + sc.get("seed", 0))
    L += window(P, 440, 560, 200, 260, seed=sc.get("seed", 6), curtain=None)
    clock(P, 540, 500, 36, hour=sc.get("clock", 9))
    for x in (200, 540, 880):
        if sc.get("dark"):
            break
        P.PG([(x - 44, 486), (x + 44, 486), (x + 24, 460), (x - 24, 460)], (60, 120, 90))
        L.append(("cone", x, 486, x, GY, 30, 190, WARM, 0.32))
    if sc.get("dark"):  # one lamp left on, over the table
        L += [("pool", 540, GY - 190, 330, 220, WARM, 0.62), ("pool", 540, GY + 30, 360, 70, WARM, 0.3)]
    floor(P, GY, "boards", (110, 78, 54))
    P.LABEL(540, GY + 40, "library")
    return L


def loc_lounge(P, sc):
    """a living room; pics=wall draws a crowded picture wall around one empty middle, pics=few a small one."""
    from .things import picture
    L = []
    wall(P, 460, (128, 108, 100))
    pics = sc.get("pics")
    if pics == "wall":
        r = _rng(12)
        k = 0
        for row in range(6):
            for col in range(8):
                x, y = 88 + col * 129, 512 + row * 104
                if abs(x - 540) < 200 and abs(y - 740) < 140:
                    continue
                picture(P, x + r.uniform(-5, 5), y + r.uniform(-5, 5), r.uniform(92, 114), r.uniform(74, 92), f"snap{k}"); k += 1
    elif pics == "few":
        for k, (x, y) in enumerate(((190, 640), (880, 640), (190, 860), (880, 860))):
            picture(P, x, y, 150, 120, f"snap{k + 1}")
    elif not pics:
        L += window(P, 130, 560, 240, 260, seed=sc.get("seed", 5))
        picture(P, 860, 640, 150, 120, "snap2")
        bookshelf(P, 850, 170, 340)
    if sc.get("bunting"):
        pts = [(-10, 470)] + [(x, 470 + 34 * math.sin(math.pi * (x % 360) / 360)) for x in range(0, W + 20, 30)]
        P.LN(pts, (230, 230, 230), 3)
        for j, x in enumerate(range(30, W, 60)):
            yb = 470 + 34 * math.sin(math.pi * (x % 360) / 360)
            P.PG([(x - 18, yb), (x + 18, yb), (x, yb + 40)], ((220, 90, 80), (240, 200, 90), (90, 150, 210))[j % 3])
    floor(P, GY, "boards")
    L += [("pool", 540, 700, 420, 260, WARM, 0.26)]
    P.LABEL(540, GY + 40, "living room")
    return L


WOOD_C = (150, 105, 70)

LOCATIONS = {
    "duplex": loc_duplex, "lake": loc_lake, "landing": loc_landing, "library": loc_library, "lounge": loc_lounge,
    "bedroom": loc_bedroom, "apartment": loc_apartment, "office": loc_office, "classroom": loc_classroom,
    "hallway": loc_hallway, "stage": loc_stage, "cafe": loc_cafe, "street": loc_street, "park": loc_park,
    "rooftop": loc_rooftop, "station": loc_station, "gym": loc_gym, "hospital": loc_hospital,
    "hilltop": loc_hilltop, "beach": loc_beach, "studio": loc_studio, "void": loc_void,
}
OUTDOOR = {"street", "park", "rooftop", "hilltop", "beach", "void"}
