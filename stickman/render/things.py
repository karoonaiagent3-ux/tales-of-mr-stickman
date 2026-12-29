"""Set pieces that can change between beats (rugs, pots, pictures on a wall, a van): drawn with the set Painter, so each
design's colour treatment applies. Coordinates: x = centre, y = the floor line (or the centre, for things on a wall).

Used from a scene (things=rug@540@830,counter@540@1290@front) or a beat ({thing photo x=540 y=700 pic=wedding}).
"""
import math

from .style import SS, font

WOOD = (150, 105, 70)


def _txt(P, x, y, s, size, col):
    P.d.text((x * SS, y * SS), s, font=font("Poppins-700.ttf", int(size * SS)), fill=P.raw(col), anchor="mm")


def _figure(P, x, y, s, col, cap=None):
    """a tiny stickman inside a photograph, standing on y."""
    P.E(x - 13 * s, y - 72 * s, x + 13 * s, y - 46 * s, col, ol=False, raw=True)
    P.LN([(x, y - 46 * s), (x, y - 20 * s)], col, 7 * s, raw=True)
    P.LN([(x - 8 * s, y), (x, y - 20 * s), (x + 8 * s, y)], col, 5 * s, raw=True)
    if cap:
        P.E(x - 14 * s, y - 80 * s, x + 14 * s, y - 60 * s, cap, ol=False, raw=True)


def picture(P, x, y, w, h, pic=None, hot=False):
    """a framed photo centred on (x, y); pic=None or 'empty' is a frame with nothing in it."""
    retro = P.retro
    line = (255, 96, 96) if hot and retro else (250, 200, 110) if hot else None
    P.R(x - w / 2, y - h / 2, x + w / 2, y + h / 2, (176, 124, 70))
    if line:
        P.d.rectangle([(x - w / 2) * SS, (y - h / 2) * SS, (x + w / 2) * SS, (y + h / 2) * SS], outline=P.raw(line), width=5 * SS)
    m = min(w, h) * 0.09
    x0, y0, x1, y1 = x - w / 2 + m, y - h / 2 + m, x + w / 2 - m, y + h / 2 - m
    if not pic or pic == "empty":
        P.R(x0, y0, x1, y1, (8, 8, 12), raw=True)
        return
    P.R(x0, y0, x1, y1, (34, 34, 40) if retro else (206, 196, 176), raw=True)
    c = (235, 235, 235) if retro else (60, 56, 60)
    g = y1 - 4
    s = h / 130
    if pic == "wedding":
        _figure(P, x - 17 * s, g, s, c); _figure(P, x + 17 * s, g, s, c)
        P.PG([(x + 17 * s, g - 44 * s), (x + 40 * s, g), (x - 2 * s, g)], (245, 245, 245), ol=False, raw=True)
        for k in range(5):  # rain
            P.LN([(x0 + (k + 0.5) * (x1 - x0) / 5, y0 + 6), (x0 + (k + 0.3) * (x1 - x0) / 5, y0 + 22 * s)], (130, 150, 180), 3, raw=True)
    elif pic == "motorbike":
        for k in (-1, 1):
            P.d.ellipse([(x + k * 32 * s - 15 * s) * SS, (g - 30 * s) * SS, (x + k * 32 * s + 15 * s) * SS, g * SS], outline=P.raw(c), width=int(4 * s * SS))
        P.LN([(x - 32 * s, g - 15 * s), (x - 6 * s, g - 36 * s), (x + 20 * s, g - 36 * s), (x + 32 * s, g - 15 * s)], c, 6 * s, raw=True)
        P.LN([(x + 20 * s, g - 36 * s), (x + 14 * s, g - 54 * s)], c, 5 * s, raw=True)
        _figure(P, x - 6 * s, g - 34 * s, s * 0.8, c)
    elif pic == "baby":
        P.E(x - 34 * s, g - 42 * s, x + 34 * s, g - 4 * s, (150, 190, 220) if not retro else (110, 110, 110), ol=False, raw=True)
        P.E(x - 18 * s, g - 66 * s, x + 18 * s, g - 30 * s, c, ol=False, raw=True)
    elif pic == "moon":
        P.E(x + 6 * s, y0 + 8 * s, x + 44 * s, y0 + 46 * s, (240, 236, 210), ol=False, raw=True)
        for k in (-34, -12, 10):
            _figure(P, x + k * s, g, s * 0.7, c)
    elif pic == "trophy":
        _figure(P, x, g, s, c)
        P.PG([(x + 16 * s, g - 92 * s), (x + 42 * s, g - 92 * s), (x + 34 * s, g - 66 * s), (x + 24 * s, g - 66 * s)], (250, 200, 80), ol=False, raw=True)
        P.LN([(x, g - 40 * s), (x + 28 * s, g - 66 * s)], c, 5 * s, raw=True)
    else:  # an ordinary snapshot: one, two or three people or a hill, picked by the name's number
        n = int("".join(ch for ch in str(pic) if ch.isdigit()) or 0)
        if n % 4 == 3:
            P.PG([(x0, y1), (x - 6 * s, y0 + 20 * s), (x + 12 * s, y1 - 30 * s), (x1 - 8 * s, y0 + 34 * s), (x1, y1)], c, ol=False, raw=True)
        else:
            k = n % 4 + 1
            for j in range(k):
                _figure(P, x + (j - (k - 1) / 2) * 28 * s, g, s * (0.95 - 0.12 * ((n + j) % 3)), c)


def draw_thing(P, it):
    n, x, y, s = it["name"], it.get("x", 540), it.get("y", 1290), it.get("s", 1.0)
    if n in ("rug", "rug2"):
        P.R(x - 300 * s, y - 9, x + 300 * s, y + 9, (170, 60, 62), r=6)
        for k in range(-5, 6):
            P.LN([(x + k * 54 * s, y - 6), (x + k * 54 * s, y + 6)], (230, 190, 110), 5)
        if n == "rug2":
            P.R(x - 270 * s, y - 27, x + 270 * s, y - 9, (60, 104, 160), r=6)
            for k in range(-5, 6):
                P.LN([(x + k * 48 * s, y - 24), (x + k * 48 * s, y - 12)], (225, 225, 210), 5)
    elif n == "rugroll":
        P.R(x, y - 9, x + 260 * s, y + 9, (170, 60, 62), r=6)
        P.E(x - 44 * s, y - 80 * s, x + 44 * s, y + 8 * s, (170, 60, 62))
        for r in (30, 17):
            P.E(x - r * s, y - (36 + r) * s, x + r * s, y - (36 - r) * s, (225, 185, 110) if r == 30 else (150, 50, 52))
    elif n in ("pots", "pot"):
        for k, (dx, col) in enumerate((((-66, (206, 84, 70)), (0, (84, 140, 190)), (62, (220, 180, 80))) if n == "pots" else ((0, (206, 84, 70)),))):
            cx = x + dx * s  # upside down: turtles
            P.PG([(cx - 32 * s, y), (cx + 32 * s, y), (cx + 26 * s, y - 38 * s), (cx - 26 * s, y - 38 * s)], col)
            P.R(cx + 30 * s, y - 14 * s, cx + 52 * s, y - 7 * s, (60, 60, 66))
    elif n == "crash":
        for k in range(9):
            a = math.radians(200 + k * 17.5)
            P.LN([(x + 46 * s * math.cos(a), y + 46 * s * math.sin(a)), (x + 88 * s * math.cos(a), y + 88 * s * math.sin(a))],
                 (255, 214, 110) if not P.retro else (255, 96, 96), 8, raw=True)
    elif n == "dust":  # plaster falling from the ceiling at y
        for k in range(16):
            px, py = x + math.sin(k * 2.4) * 52 * s, y + 12 + (k * 37 % 130) * s
            r = 3 + k % 4
            P.E(px - r, py - r, px + r, py + r, (232, 228, 216), ol=False, raw=True)
        P.LN([(x - 26, y), (x - 6, y + 10), (x + 8, y), (x + 30, y + 8)], (30, 24, 22), 4, raw=True)
    elif n == "phone_ring":  # a phone on the floor, ringing
        P.R(x - 60 * s, y - 112 * s, x + 60 * s, y - 62 * s, (20, 26, 40), r=12, raw=True)
        _txt(P, x, y - 87 * s, "CLIENT", 24 * s, (150, 215, 255))
        P.R(x - 26 * s, y - 16 * s, x + 26 * s, y - 4 * s, (150, 215, 255), r=4, raw=True)
        for k in (-1, 1):
            for j in (1, 2):
                P.LN([(x + k * (40 + 14 * j) * s, y - 26 * s - j * 5), (x + k * (40 + 14 * j) * s, y - 2 * s + j * 2)], (150, 215, 255), 5, raw=True)
    elif n == "counter":  # stands in front of the librarian
        P.R(x - 330 * s, y - 158, x + 330 * s, y + 6, (120, 80, 54))
        P.R(x - 346 * s, y - 174, x + 346 * s, y - 154, (176, 128, 84))
        for k in range(-3, 3):
            P.R(x + (k * 110 + 12) * s, y - 138, x + (k * 110 + 98) * s, y - 18, (104, 68, 46))
    elif n == "computer":
        P.R(x - 62, y - 262, x + 62, y - 184, (40, 44, 56))
        P.R(x - 54, y - 254, x + 54, y - 192, (110, 170, 230), ol=False, raw=True)
        P.R(x - 8, y - 184, x + 8, y - 170, (60, 60, 70))
    elif n == "table":
        P.R(x - 230 * s, y - 128, x + 230 * s, y - 112, WOOD)
        for k in (-1, 1):
            P.R(x + k * 204 * s - 8, y - 112, x + k * 204 * s + 8, y, (110, 76, 50))
    elif n == "desklamp":  # sits on a surface at y
        P.E(x - 30, y - 10, x + 30, y + 2, (60, 90, 70))
        P.LN([(x, y - 6), (x, y - 84)], (170, 140, 80), 7)
        P.PG([(x - 54, y - 80), (x + 54, y - 80), (x + 34, y - 116), (x - 34, y - 116)], (60, 140, 96))
        P.R(x - 50, y - 80, x + 50, y - 74, (255, 226, 150), ol=False, raw=True)
        P.PG([(x - 50, y - 74), (x + 50, y - 74), (x + 120, y), (x - 120, y)], (255, 214, 130), ol=False, raw=True) if it.get("beam") else None
    elif n == "openbook":  # on a surface at y; pages=NN prints the page number
        for k in (-1, 1):
            P.PG([(x, y - 8), (x + k * 74 * s, y - 16), (x + k * 78 * s, y), (x, y + 2)], (244, 238, 220), raw=not P.retro)
    elif n == "coatlamp":  # the reading table's lamp, books and light, for the late scene
        draw_thing(P, dict(name="table", x=x, y=y, s=s)); draw_thing(P, dict(name="desklamp", x=x, y=y - 128, beam=False))
    elif n == "stool":
        P.R(x - 40, y - 108, x + 40, y - 94, WOOD); P.R(x - 30, y - 94, x - 20, y, (110, 76, 50)); P.R(x + 20, y - 94, x + 30, y, (110, 76, 50))
    elif n == "armchair":
        P.R(x - 84 * s, y - 210 * s, x + 84 * s, y - 40 * s, (120, 84, 110), r=24)
        P.R(x - 104 * s, y - 118 * s, x - 66 * s, y - 14 * s, (140, 98, 128), r=14); P.R(x + 66 * s, y - 118 * s, x + 104 * s, y - 14 * s, (140, 98, 128), r=14)
        P.R(x - 70 * s, y - 92 * s, x + 70 * s, y - 40 * s, (150, 108, 138), r=10)
        P.R(x - 80 * s, y - 16 * s, x - 66 * s, y, WOOD); P.R(x + 66 * s, y - 16 * s, x + 80 * s, y, WOOD)
    elif n == "laptop":
        P.R(x - 110, y - 112, x + 110, y - 100, WOOD)
        for k in (-1, 1):
            P.R(x + k * 94 - 6, y - 100, x + k * 94 + 6, y, (110, 76, 50))
        P.PG([(x - 40, y - 114), (x + 40, y - 114), (x + 50, y - 176), (x - 30, y - 176)], (60, 64, 80))
        P.PG([(x - 32, y - 119), (x + 34, y - 119), (x + 42, y - 170), (x - 23, y - 170)], (140, 195, 240), ol=False, raw=True)
    elif n in ("bus", "van"):
        w = 620 if n == "bus" else 440
        top = y - (300 if n == "bus" else 250)
        P.R(x - w / 2, top, x + w / 2, y - 44, (180, 70, 60) if n == "bus" else (220, 200, 170), r=22)
        glow = (255, 226, 150) if not P.retro else (90, 90, 90)
        if n == "bus":
            for k in range(4):
                P.R(x - w / 2 + 34 + k * 118, top + 40, x - w / 2 + 132 + k * 118, top + 136, glow, raw=True)
            P.R(x + w / 2 - 92, top + 40, x + w / 2 - 22, y - 56, glow, raw=True)
            _txt(P, x - 60, top + 22, "LAST BUS", 22, (255, 240, 200))
        else:
            P.R(x + 70, top + 30, x + w / 2 - 24, top + 118, (30, 40, 56), raw=True)
            _txt(P, x - 74, top + 90, "PICTURES", 32, (60, 50, 50) if not P.retro else (200, 200, 200))
            _txt(P, x - 74, top + 128, "HUNG", 32, (60, 50, 50) if not P.retro else (200, 200, 200))
            if it.get("rider"):  # someone already sitting in the passenger seat
                P.E(x + 112, top + 46, x + 158, top + 92, (238, 238, 238), raw=True); P.E(x + 104, top + 36, x + 136, top + 66, (150, 150, 158), raw=True)
                P.E(x + 136, top + 62, x + 143, top + 72, (20, 20, 26), ol=False, raw=True); P.R(x + 112, top + 92, x + 160, top + 118, (170, 170, 176), raw=True)
        for k in (-1, 1):
            cx = x + k * w * 0.31
            P.E(cx - 44, y - 84, cx + 44, y + 4, (30, 30, 36)); P.E(cx - 18, y - 58, cx + 18, y - 22, (150, 150, 160))
    elif n == "caketable":
        P.R(x - 120, y - 118, x + 120, y - 104, WOOD); P.R(x - 104, y - 104, x - 92, y, (110, 76, 50)); P.R(x + 92, y - 104, x + 104, y, (110, 76, 50))
        P.R(x - 66, y - 172, x + 66, y - 118, (240, 200, 160)); P.R(x - 44, y - 216, x + 44, y - 172, (250, 235, 240))
        for j, dx in enumerate((-24, 0, 24)):
            _txt(P, x + dx, y - 238, "100"[j], 40, (255, 200, 90) if not P.retro else (255, 96, 96))
    elif n == "photo":
        picture(P, x, y, it.get("w", 230), it.get("h", 180), it.get("pic"), hot=it.get("hot", False))
