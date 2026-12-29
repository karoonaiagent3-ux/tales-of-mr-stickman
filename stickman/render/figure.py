"""Stickman rig: same skeleton and proportions in every design; only the rendering changes.

Mr Stickman (the hero) always wears his signature orange scarf.
"""
import math
from PIL import Image, ImageDraw
from .style import SS, SCARF, clamp, ease
from . import toon

L = dict(torso=78, neck=16, head=40, thigh=50, shin=50, up=40, fore=38, w=16)
HEAD_TOON = 50   # illustrated heads are a little larger so faces read on a phone
OUTL = (20, 20, 26, 255)

P_STAND = dict(t=0, th1=4, sh1=0, th2=-4, sh2=0, a1=8, f1=4, a2=-8, f2=-4, hd=0)
POSES = {
    "stand": P_STAND,
    "sit_floor": dict(t=-28, th1=92, sh1=0, th2=96, sh2=0, a1=50, f1=80, a2=40, f2=90, hd=18, hip=True),
    "hug_knees": dict(t=-10, th1=40, sh1=-150, th2=46, sh2=-150, a1=70, f1=60, a2=64, f2=70, hd=30, hip=True),
    "sit_chair": dict(t=8, th1=90, sh1=-90, th2=86, sh2=-92, a1=62, f1=30, a2=55, f2=38, hd=22),
    "sit_up": dict(t=-2, th1=92, sh1=0, th2=96, sh2=0, a1=40, f1=95, a2=30, f2=100, hd=12, hip=True),
    "hold": dict(t=-2, th1=4, sh1=0, th2=-4, sh2=0, a1=30, f1=70, a2=24, f2=76, hd=8),
    "phone": dict(t=6, th1=4, sh1=0, th2=-4, sh2=0, a1=20, f1=110, a2=-6, f2=-4, hd=30),
    "raise": dict(t=-4, th1=4, sh1=0, th2=-4, sh2=0, a1=150, f1=10, a2=140, f2=20, hd=-12),
    "cheer": dict(t=-6, th1=10, sh1=0, th2=-10, sh2=0, a1=160, f1=-10, a2=-160, f2=10, hd=-14),
    "point": dict(t=0, th1=6, sh1=0, th2=-6, sh2=0, a1=92, f1=0, a2=-10, f2=-6, hd=0),
    "slump": dict(t=14, th1=6, sh1=0, th2=-4, sh2=0, a1=4, f1=2, a2=-2, f2=2, hd=34),
    "kneel": dict(t=4, th1=80, sh1=-100, th2=-10, sh2=-80, a1=20, f1=20, a2=10, f2=10, hd=20),
    "think": dict(t=0, th1=4, sh1=0, th2=-4, sh2=0, a1=30, f1=140, a2=20, f2=70, hd=-6),
    "shrug": dict(t=0, th1=4, sh1=0, th2=-4, sh2=0, a1=60, f1=-80, a2=-60, f2=80, hd=-4),
    "reach": dict(t=-8, th1=4, sh1=0, th2=-4, sh2=0, a1=120, f1=0, a2=-20, f2=0, hd=-20),
    "push": dict(t=28, th1=-30, sh1=-20, th2=30, sh2=-10, a1=80, f1=0, a2=70, f2=6, hd=-10),
    "hug": dict(t=6, th1=4, sh1=0, th2=-4, sh2=0, a1=88, f1=60, a2=80, f2=70, hd=8),
    "write": dict(t=8, th1=90, sh1=-90, th2=86, sh2=-92, a1=62, f1=40, a2=55, f2=38, hd=28),
    "lie": dict(t=0, th1=2, sh1=0, th2=-2, sh2=0, a1=10, f1=0, a2=-10, f2=0, hd=0, rot=90),
    "crouch": dict(t=30, th1=-70, sh1=120, th2=-60, sh2=110, a1=40, f1=40, a2=30, f2=40, hd=10),
    "wave": dict(t=0, th1=4, sh1=0, th2=-4, sh2=0, a1=150, f1=20, a2=-8, f2=-4, hd=-6),
    "lift": dict(t=-2, th1=14, sh1=0, th2=-14, sh2=0, a1=170, f1=0, a2=170, f2=0, hd=-10),
    "bow": dict(t=60, th1=4, sh1=0, th2=-4, sh2=0, a1=-10, f1=0, a2=-14, f2=0, hd=20),
}
SIT_POSES = {"sit_chair", "write"}


def lerp_pose(a, b, u):
    out = {k: a.get(k, 0) * (1 - u) + b.get(k, 0) * u for k in set(a) | set(b) if k != "hip"}
    out["hip"] = b.get("hip", False) if u > 0.5 else a.get("hip", False)
    return out


def walk_pose(ph, run=False):
    p = dict(P_STAND)
    sn, amp = math.sin(ph), (42 if run else 26)
    p.update(th1=amp * sn, th2=-amp * sn, sh1=-(55 if run else 35) * max(0, -math.cos(ph)) - 5,
             sh2=-(55 if run else 35) * max(0, math.cos(ph)) - 5, a1=-(40 if run else 22) * sn, a2=(40 if run else 22) * sn,
             f1=(60 if run else 12), f2=(60 if run else 12), t=(14 if run else 2))
    return p


def elder_pose(p):
    """age lives in the silhouette: a stooped back and soft knees on top of any standing or sitting pose."""
    if p.get("rot"):
        return p
    q = dict(p)
    if p.get("hip") or p.get("th1", 0) > 60:
        q["t"] += 14; q["hd"] -= 4
        return q
    q["t"] += 22; q["hd"] -= 8
    q["th1"] += 16; q["sh1"] -= 26; q["th2"] += 8; q["sh2"] -= 22
    return q


def action_pose(action, u, t, prev=None, dur=1.0):
    """pose for an action at local progress u in [0,1] and global time t (seconds)."""
    base = POSES.get(action)
    if action in ("walk", "run", "walk_away"):
        return walk_pose(t * (13 if action == "run" else 8.5), run=action == "run"), 0
    if action == "talk":
        p = dict(POSES["stand"]); p.update(a1=30 + 25 * math.sin(t * 5), f1=60 + 30 * math.sin(t * 7), hd=4 * math.sin(t * 3))
        return p, 0
    if action == "cheer":
        p = dict(POSES["cheer"]); bob = abs(math.sin(t * 7)) * 18
        return p, -bob
    if action == "jump":
        p = dict(POSES["cheer"]); bob = abs(math.sin(t * 5)) * 60
        return p, -bob
    if action == "cry":
        p = dict(POSES["slump"]); p.update(a1=60, f1=120, hd=36 + 3 * math.sin(t * 9))
        return p, 0
    if action == "type":
        p = dict(POSES["sit_chair"]); p.update(f1=40 + 8 * math.sin(t * 24), f2=46 + 8 * math.sin(t * 21 + 1), hd=24)
        return p, 0
    if action == "write":
        p = dict(POSES["write"]); p["f1"] += 6 * math.sin(t * 22); p["a1"] += 3 * math.sin(t * 13)
        return p, 0
    if action == "fall":
        p = dict(POSES["stand"]); p["rot"] = 90 * ease(u * 2.5)
        return p, 0
    if action == "wave":
        p = dict(POSES["wave"]); p["f1"] = 20 + 35 * math.sin(t * 9)
        return p, 0
    if action == "phone":
        p = dict(POSES["phone"]); p["hd"] = 30 + 2 * math.sin(t * 2)
        return p, 0
    if action == "breathe" or base is None:
        p = dict(POSES["stand"]); p["a1"] += 3 * math.sin(t * 2); p["a2"] -= 3 * math.sin(t * 2)
        return p, 0
    p = dict(base)
    if action in ("stand", "hold", "slump", "think", "point"):
        p["hd"] = p.get("hd", 0) + 2 * math.sin(t * 1.7)
    return p, 0


def draw_figure(design, x, ground, pose, face=1, scale=1.15, look=None):
    """Render one figure. Returns (RGBA image, left, top, info dict with hand/head screen coords)."""
    look = look or {}
    if look.get("elder"):
        pose = elder_pose(pose)
    rot = math.radians(pose.get("rot", 0)) * face

    def dirv(a, up=False):
        r = math.radians(a)
        return (math.sin(r) * face, -math.cos(r)) if up else (math.sin(r) * face, math.cos(r))

    def add(p, v, k):
        return (p[0] + v[0] * k, p[1] + v[1] * k)

    hip = (0.0, 0.0)
    tv = dirv(pose["t"], up=True)
    neck = add(hip, tv, L["torso"]); sh = add(hip, tv, L["torso"] - 8)
    head = add(neck, dirv(pose["t"] + pose["hd"], up=True), (L["neck"] + L["head"] * 0.85) if not look.get("style") else 10 + HEAD_TOON * 0.92)

    def limb(b, a, c, l1, l2):
        j = add(b, dirv(a), l1)
        return j, add(j, dirv(a + c), l2)
    k1, f1 = limb(hip, pose["th1"], pose["sh1"], L["thigh"], L["shin"])
    k2, f2 = limb(hip, pose["th2"], pose["sh2"], L["thigh"], L["shin"])
    e1, h1 = limb(sh, pose["a1"] + pose["t"], pose["f1"], L["up"], L["fore"])
    e2, h2 = limb(sh, pose["a2"] + pose["t"], pose["f2"], L["up"], L["fore"])
    pts = dict(hip=hip, neck=neck, sh=sh, head=head, k1=k1, f1=f1, k2=k2, f2=f2, e1=e1, h1=h1, e2=e2, h2=h2)
    if rot:
        c, s = math.cos(rot), math.sin(rot)
        pts = {k: (v[0] * c - v[1] * s, v[0] * s + v[1] * c) for k, v in pts.items()}
    if pose.get("hip"):
        low = pts["hip"][1] + 14
    elif rot and abs(rot) > 0.5:
        low = max(v[1] for v in pts.values()) + L["head"] * 0.4
    else:
        low = max(pts["f1"][1], pts["f2"][1], pts["k1"][1] + 6, pts["k2"][1] + 6, pts["hip"][1] + 14)
    sc = scale
    off = (x, ground - low * sc)
    scr = {k: (off[0] + v[0] * sc, off[1] + v[1] * sc) for k, v in pts.items()}
    xs = [p[0] for p in scr.values()]; ys = [p[1] for p in scr.values()]
    pad = int((L["head"] * 1.6 if not look.get("style") else HEAD_TOON * 2.15) * sc + 40)
    left, top = int(min(xs) - pad), int(min(ys) - pad)
    right, bot = int(max(xs) + pad), int(max(ys) + pad)
    Wc, Hc = right - left, bot - top
    im = Image.new("RGBA", (Wc * SS, Hc * SS), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    P = lambda p: ((p[0] - left) * SS, (p[1] - top) * SS)
    w = L["w"] * sc * SS
    ol = design.outline
    body, back = design.body, design.back
    tintc = look.get("tint")
    if tintc:  # subtle per-character tint keeps figures white but distinguishable
        body = tuple(int(body[i] * 0.86 + tintc[i] * 0.14) for i in range(3)) + (255,)
        back = tuple(int(back[i] * 0.86 + tintc[i] * 0.14) for i in range(3)) + (255,)

    def cl(seq, col, width):
        q = [P(p) for p in seq]
        dr.line(q, fill=col, width=int(width), joint="curve")
        r = width / 2
        for a in q:
            dr.ellipse([a[0] - r, a[1] - r, a[0] + r, a[1] + r], fill=col)

    def lim(seq, col, width=w):
        if ol:
            cl(seq, OUTL, width + 5 * sc * SS)
        cl(seq, col, width)

    acc = look.get("acc", [])
    hx, hy = P(scr["head"]); r = L["head"] * sc * SS
    # back accessories
    if "ponytail" in acc:
        px, py = hx - face * r * 0.9, hy - r * 0.2
        dr.ellipse([px - r * 0.45, py - r * 0.3, px + r * 0.45, py + r * 0.6], fill=look.get("hair", (60, 40, 30, 255)))
    hair = look.get("hair", (60, 40, 30, 255))
    if "bun" in acc:  # drawn behind the head: a hair rim plus a bun at the back
        dr.ellipse([hx - face * r * 0.16 - r * 1.08, hy - r * 1.12, hx - face * r * 0.16 + r * 1.08, hy + r * 0.8], fill=hair)
        bx, by = hx - face * r * 0.75, hy - r * 1.0
        dr.ellipse([bx - r * 0.42, by - r * 0.42, bx + r * 0.42, by + r * 0.42], fill=hair)
    if "tufts" in acc:  # bald on top, hair over the ears
        for k in (-1, 1):
            tx = hx + k * r * 0.98
            dr.ellipse([tx - r * 0.3, hy - r * 0.42, tx + r * 0.3, hy + r * 0.38], fill=hair)
    if "scarf" in acc:
        nx, ny = P(scr["neck"])
        flap = math.sin(look.get("t", 0) * 6) * 8 * SS
        tail = [(nx, ny), (nx - face * 40 * sc * SS, ny + 10 * SS + flap), (nx - face * 70 * sc * SS, ny + 28 * SS - flap)]
        if ol:
            dr.line(tail, fill=OUTL, width=int(18 * sc * SS), joint="curve")
        dr.line(tail, fill=SCARF + (255,), width=int(12 * sc * SS), joint="curve")
    lim([scr["hip"], scr["k2"], scr["f2"]], back)
    lim([scr["sh"], scr["e2"], scr["h2"]], back)
    lim([scr["hip"], scr["neck"]], look.get("cloth", body) if "cardigan" in acc else body, w * 1.9)
    lim([scr["hip"], scr["k1"], scr["f1"]], body)
    if "tie" in acc:
        nx, ny = P(scr["neck"]); hx2, hy2 = P(scr["hip"])
        mx, my = nx + (hx2 - nx) * 0.55, ny + (hy2 - ny) * 0.55
        dr.polygon([(nx - 6 * SS, ny), (nx + 6 * SS, ny), (mx + 8 * SS, my), (mx, my + 14 * SS), (mx - 8 * SS, my)], fill=(60, 90, 200, 255))
    if "scarf" in acc:
        nx, ny = P(scr["neck"])
        if ol:
            dr.ellipse([nx - 24 * sc * SS, ny - 12 * sc * SS, nx + 24 * sc * SS, ny + 14 * sc * SS], fill=OUTL)
        dr.ellipse([nx - 21 * sc * SS, ny - 9 * sc * SS, nx + 21 * sc * SS, ny + 11 * sc * SS], fill=SCARF + (255,))
    if look.get("style"):  # illustrated head (toon.py) on the same stick body
        lim([scr["sh"], scr["e1"], scr["h1"]], body)
        small = im.resize((Wc, Hc), Image.LANCZOS)
        expr = look.get("expr", "normal")
        if expr not in ("closed", "happy") and (look.get("t", 0) * 0.7 + look.get("seed", 0)) % 4.0 < 0.1:
            expr = "closed"
        tilt = int(round(clamp((pose["t"] + pose["hd"]) * 0.45, -16, 20) / 2) * 2) * face + int(round(math.degrees(rot) / 3) * 3)
        R = int(round(HEAD_TOON * sc))
        hd = toon.head(design.name, R, 1 if face > 0 else -1, expr, tuple(look.get("skin") or (240, 196, 158)), look["style"], tuple(look["hair"][:3]),
                       "glasses" in acc, bool(look.get("elder")), tilt, bool(look.get("soft_brow")))
        small_hd = Image.new("RGBA", small.size, (0, 0, 0, 0))
        px, py = int(scr["head"][0] - left - hd.width / 2), int(scr["head"][1] - top - hd.height / 2)
        small_hd.paste(hd, (px, py))
        # a raised or folded front arm passes over the face; otherwise the head sits over the shoulders
        small.alpha_composite(small_hd)
        info = dict(h1=scr["h1"], h2=scr["h2"], head=scr["head"], neck=scr["neck"], r=R, ground=ground, sc=sc)
        return small, left, top, info
    if ol:
        dr.ellipse([hx - r - 3 * sc * SS, hy - r - 3 * sc * SS, hx + r + 3 * sc * SS, hy + r + 3 * sc * SS], fill=OUTL)
    dr.ellipse([hx - r, hy - r, hx + r, hy + r], fill=body)
    # head accessories
    if "cap" in acc:
        dr.chord([hx - r * 1.02, hy - r * 1.05, hx + r * 1.02, hy + r * 0.5], 180, 360, fill=look.get("cap", (46, 92, 255, 255)))
        dr.rectangle([hx + (0 if face > 0 else -r * 1.5), hy - r * 0.32, hx + (r * 1.5 if face > 0 else 0), hy - r * 0.18], fill=look.get("cap", (46, 92, 255, 255)))
    if "beanie" in acc:
        dr.chord([hx - r * 1.04, hy - r * 1.1, hx + r * 1.04, hy + r * 0.3], 180, 360, fill=look.get("cap", (200, 60, 70, 255)))
        dr.ellipse([hx - r * 0.2, hy - r * 1.35, hx + r * 0.2, hy - r * 0.95], fill=look.get("cap", (200, 60, 70, 255)))
    if "bow" in acc:
        bx, by = hx - face * r * 0.6, hy - r * 0.85
        dr.polygon([(bx, by), (bx - 16 * SS, by - 12 * SS), (bx - 16 * SS, by + 12 * SS)], fill=(255, 90, 140, 255))
        dr.polygon([(bx, by), (bx + 16 * SS, by - 12 * SS), (bx + 16 * SS, by + 12 * SS)], fill=(255, 90, 140, 255))
    if "hair" in acc:
        dr.chord([hx - r, hy - r, hx + r, hy + r * 0.2], 190, 350, fill=look.get("hair", (60, 40, 30, 255)))
    if "headband" in acc:
        dr.rectangle([hx - r * 0.98, hy - r * 0.55, hx + r * 0.98, hy - r * 0.35], fill=(255, 214, 64, 255))
    # face
    if design.eyes and not (rot and abs(rot) > 1.2 and look.get("expr") == "closed"):
        expr = look.get("expr", "normal")
        ex = hx + face * r * 0.35
        ey = hy - r * 0.05 + pose["hd"] * 0.4 * sc * SS
        blink = (look.get("t", 0) * 0.7 + look.get("seed", 0)) % 4.0 < 0.12
        eye_col = OUTL if design.name != "RETRO" else (10, 10, 12, 255)
        for dx in (-0.22, 0.22):
            cx = ex + dx * r
            if expr == "closed" or blink:
                dr.line([(cx - 6 * sc * SS, ey), (cx + 6 * sc * SS, ey)], fill=eye_col, width=int(3 * sc * SS))
            elif expr == "happy":
                dr.arc([cx - 7 * sc * SS, ey - 4 * sc * SS, cx + 7 * sc * SS, ey + 8 * sc * SS], 200, 340, fill=eye_col, width=int(3 * sc * SS))
            elif expr == "wide":
                dr.ellipse([cx - 6 * sc * SS, ey - 8 * sc * SS, cx + 6 * sc * SS, ey + 8 * sc * SS], fill=eye_col)
            elif expr == "sad":
                dr.ellipse([cx - 4 * sc * SS, ey - 3 * sc * SS, cx + 4 * sc * SS, ey + 7 * sc * SS], fill=eye_col)
                sgn = 1 if dx < 0 else -1
                dr.line([(cx - 8 * sc * SS, ey - (10 - sgn * 4 * face) * sc * SS), (cx + 8 * sc * SS, ey - (10 + sgn * 4 * face) * sc * SS)], fill=eye_col, width=int(2.5 * sc * SS))
            elif expr == "angry":
                dr.ellipse([cx - 4.5 * sc * SS, ey - 4 * sc * SS, cx + 4.5 * sc * SS, ey + 6 * sc * SS], fill=eye_col)
                sgn = 1 if dx < 0 else -1
                dr.line([(cx - 8 * sc * SS, ey - (12 + sgn * 4 * face) * sc * SS), (cx + 8 * sc * SS, ey - (12 - sgn * 4 * face) * sc * SS)], fill=eye_col, width=int(3 * sc * SS))
            else:
                dr.ellipse([cx - 4.5 * sc * SS, ey - 6 * sc * SS, cx + 4.5 * sc * SS, ey + 6 * sc * SS], fill=eye_col)
        if "glasses" in acc:
            for dx in (-0.22, 0.22):
                cx = ex + dx * r
                dr.ellipse([cx - 11 * sc * SS, ey - 10 * sc * SS, cx + 11 * sc * SS, ey + 10 * sc * SS], outline=(40, 40, 50, 255), width=int(3 * sc * SS))
        if look.get("expr") == "cry" or look.get("tears"):
            ph = (look.get("t", 0) * 1.5) % 1.0
            cx = ex - 0.22 * r
            dr.ellipse([cx - 4 * SS, ey + (10 + 40 * ph) * SS, cx + 4 * SS, ey + (20 + 40 * ph) * SS], fill=(120, 190, 255, int(255 * (1 - ph))))
    elif "glasses" in acc and not design.eyes:
        ex = hx + face * r * 0.35; ey = hy - r * 0.05
        for dx in (-0.22, 0.22):
            cx = ex + dx * r
            dr.ellipse([cx - 11 * sc * SS, ey - 10 * sc * SS, cx + 11 * sc * SS, ey + 10 * sc * SS], outline=(70, 90, 120, 255), width=int(3 * sc * SS))
    lim([scr["sh"], scr["e1"], scr["h1"]], body)
    small = im.resize((Wc, Hc), Image.LANCZOS)
    info = dict(h1=scr["h1"], h2=scr["h2"], head=scr["head"], neck=scr["neck"], r=L["head"] * sc, ground=ground, sc=sc)
    return small, left, top, info
