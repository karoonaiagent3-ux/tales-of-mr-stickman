"""Hand props and small dynamic objects, drawn in screen space onto an RGBA layer."""
import math
from PIL import ImageDraw
from .style import font

OUT = (20, 20, 26, 255)


def draw_prop(dr, design, kind, info, face, s=1.0, text=None, t=0.0, tb=0.0):
    """dr draws at 1x screen coords on an RGBA overlay. returns optional glow point."""
    h1, h2 = info["h1"], info["h2"]
    ol = OUT if design.outline else None
    retro = design.name == "RETRO"
    mono = lambda c: (235, 235, 235, 255) if retro else c
    hx, hy = h1
    if kind and kind.startswith("broom"):
        wood, straw, sock = mono((196, 150, 96, 255)), mono((226, 190, 104, 255)), mono((90, 150, 230, 255))
        g = info["ground"]
        if kind == "broom_cane":  # leaning on it: handle in the hand, bristles on the floor
            top, bot, x0, x1 = hy - 34 * s, g - 4, hx, hx + 8 * face
        else:  # pointing at the ceiling; three jabs at the start of the beat for broom_jab / broom_sock
            j = 0.0
            if kind != "broom" and tb < 1.35:
                j = abs(math.sin(math.pi * tb / 0.45)) * (34 if kind == "broom_jab" else 16) * s
            top, bot, x0, x1 = hy - 128 * s - j, hy + 74 * s - j, hx + 40 * face * s, hx + 40 * face * s
        w = max(4, int(8 * s))
        dr.line([(x0, top), (x1, bot - 34 * s)], fill=OUT, width=w + 5)
        dr.line([(x0, top), (x1, bot - 34 * s)], fill=wood, width=w)
        dr.polygon([(x1 - 10 * s, bot - 40 * s), (x1 + 10 * s, bot - 40 * s), (x1 + 28 * s, bot), (x1 - 28 * s, bot)], fill=straw, outline=OUT, width=3)
        for k in (-1, 0, 1):
            dr.line([(x1 + k * 4 * s, bot - 34 * s), (x1 + k * 14 * s, bot - 3)], fill=OUT, width=2)
        if kind == "broom_sock":
            dr.rounded_rectangle([x0 - 13 * s, top - 8 * s, x0 + 13 * s, top + 40 * s], radius=int(9 * s), fill=sock, outline=OUT, width=3)
            dr.rounded_rectangle([x0 - 13 * s, top - 12 * s, x0 + 34 * s, top + 12 * s], radius=int(9 * s), fill=sock, outline=OUT, width=3)
            dr.line([(x0 - 11 * s, top + 26 * s), (x0 + 11 * s, top + 26 * s)], fill=(245, 245, 245, 255), width=4)
        return None
    if kind in ("pot", "camera", "frame", "photo"):
        mx, my = (h1[0] + h2[0]) / 2, (h1[1] + h2[1]) / 2
        if kind == "pot":
            dr.rounded_rectangle([mx - 34 * s, my - 34 * s, mx + 34 * s, my + 14 * s], radius=int(8 * s), fill=mono((206, 84, 70, 255)), outline=OUT, width=3)
            dr.line([(mx - 40 * s, my - 34 * s), (mx + 40 * s, my - 34 * s)], fill=OUT, width=5)
            dr.line([(mx + 34 * s, my - 22 * s), (mx + 56 * s, my - 22 * s)], fill=OUT, width=6)
        elif kind == "camera":
            dr.rectangle([mx - 30 * s, my - 34 * s, mx + 30 * s, my + 6 * s], fill=(70, 74, 86, 255), outline=(235, 235, 235, 255), width=3)
            dr.ellipse([mx - 13 * s, my - 27 * s, mx + 13 * s, my - 1 * s], fill=(20, 24, 34, 255), outline=(235, 235, 235, 255), width=3)
        else:
            dr.rectangle([mx - 46 * s, my - 56 * s, mx + 46 * s, my + 12 * s], fill=mono((176, 124, 70, 255)), outline=OUT, width=3)
            dr.rectangle([mx - 36 * s, my - 46 * s, mx + 36 * s, my + 2 * s], fill=(10, 10, 14, 255) if kind == "frame" else (236, 232, 220, 255), outline=OUT, width=2)
            if kind == "photo":
                for k in (-11, 11):
                    dr.ellipse([mx + (k - 7) * s, my - 38 * s, mx + (k + 7) * s, my - 24 * s], fill=(60, 60, 70, 255))
                    dr.line([(mx + k * s, my - 24 * s), (mx + k * s, my - 4 * s)], fill=(60, 60, 70, 255), width=5)
        return None
    if kind == "phone":
        dr.rounded_rectangle([hx - 10 * s, hy - 18 * s, hx + 10 * s, hy + 12 * s], radius=3, fill=(150, 215, 255, 255), outline=ol, width=2)
        return (hx, hy - 4)
    if kind in ("book", "box", "sign", "letter", "paper", "trophy_box"):
        mx, my = (h1[0] + h2[0]) / 2, (h1[1] + h2[1]) / 2
        if kind == "book":
            dr.rectangle([mx - 40 * s, my - 54 * s, mx + 40 * s, my + 8 * s], fill=mono((220, 160, 70, 255)), outline=OUT, width=3)
            dr.line([(mx - 26 * s, my - 36 * s), (mx + 26 * s, my - 36 * s)], fill=OUT, width=3)
        elif kind == "box":
            dr.rectangle([mx - 50 * s, my - 60 * s, mx + 50 * s, my + 14 * s], fill=mono((190, 150, 100, 255)), outline=OUT, width=3)
            dr.line([(mx - 50 * s, my - 40 * s), (mx + 50 * s, my - 40 * s)], fill=OUT, width=2)
        elif kind in ("letter", "paper"):
            dr.rectangle([mx - 30 * s, my - 44 * s, mx + 30 * s, my + 4 * s], fill=(245, 242, 232, 255), outline=ol, width=2)
            for k in range(3):
                dr.line([(mx - 20 * s, my - 32 * s + k * 10 * s), (mx + 20 * s, my - 32 * s + k * 10 * s)], fill=(140, 140, 150, 255), width=2)
        elif kind == "sign":
            dr.rectangle([mx - 90 * s, my - 120 * s, mx + 90 * s, my - 40 * s], fill=(245, 242, 232, 255), outline=OUT, width=3)
            if text:
                dr.text((mx, my - 80 * s), text, font=font(design.cap_font, int(26 * s)), fill=(30, 30, 30, 255), anchor="mm")
        return None
    if kind == "mic":
        dr.line([(hx, hy), (hx + 6 * face, hy - 30 * s)], fill=(80, 80, 90, 255), width=int(6 * s))
        dr.ellipse([hx + 6 * face - 9 * s, hy - 46 * s, hx + 6 * face + 9 * s, hy - 28 * s], fill=(60, 60, 70, 255))
        return None
    if kind == "trophy":
        dr.polygon([(hx - 22 * s, hy - 60 * s), (hx + 22 * s, hy - 60 * s), (hx + 12 * s, hy - 24 * s), (hx - 12 * s, hy - 24 * s)], fill=mono((250, 200, 80, 255)), outline=ol)
        dr.rectangle([hx - 4 * s, hy - 24 * s, hx + 4 * s, hy - 8 * s], fill=mono((250, 200, 80, 255)))
        dr.rectangle([hx - 14 * s, hy - 8 * s, hx + 14 * s, hy], fill=mono((200, 150, 60, 255)))
        return (hx, hy - 40)
    if kind == "cup":
        dr.rectangle([hx - 10 * s, hy - 22 * s, hx + 10 * s, hy + 2 * s], fill=mono((240, 240, 240, 255)), outline=ol, width=2)
        for k in range(2):
            yy = hy - 30 * s - k * 12 - (t * 20 % 12)
            dr.arc([hx - 6 + k * 4, yy - 8, hx + 6 + k * 4, yy + 8], 200, 340, fill=(220, 220, 220, 160), width=2)
        return None
    if kind == "flower":
        dr.line([(hx, hy), (hx + 4 * face, hy - 50 * s)], fill=(70, 150, 80, 255), width=4)
        for a in range(0, 360, 72):
            r = math.radians(a)
            cx, cy = hx + 4 * face + 9 * math.cos(r), hy - 54 * s + 9 * math.sin(r)
            dr.ellipse([cx - 7, cy - 7, cx + 7, cy + 7], fill=mono((255, 110, 140, 255)))
        dr.ellipse([hx + 4 * face - 5, hy - 59 * s, hx + 4 * face + 5, hy - 49 * s], fill=(255, 214, 64, 255))
        return None
    if kind == "ball":
        dr.ellipse([hx - 18 * s, hy - 30 * s, hx + 18 * s, hy + 6 * s], fill=mono((240, 130, 40, 255)), outline=OUT, width=2)
        return None
    if kind == "guitar":
        mx, my = (h1[0] + h2[0]) / 2, (h1[1] + h2[1]) / 2
        dr.line([(mx - 50 * face, my - 50), (mx + 70 * face, my + 20)], fill=(90, 60, 40, 255), width=8)
        dr.ellipse([mx - 40, my - 10, mx + 20, my + 46], fill=mono((190, 120, 60, 255)), outline=OUT, width=2)
        return None
    if kind == "pen":
        dr.line([(hx, hy), (hx + 14, hy + 22)], fill=(250, 200, 90, 255), width=5)
        return None
    if kind == "bag":
        dr.rectangle([hx - 22 * s, hy, hx + 22 * s, hy + 50 * s], fill=mono((120, 90, 160, 255)), outline=ol, width=2)
        dr.arc([hx - 12 * s, hy - 16 * s, hx + 12 * s, hy + 10 * s], 180, 360, fill=OUT, width=3)
        return None
    if kind == "umbrella":
        dr.line([(hx, hy), (hx, hy - 130 * s)], fill=(60, 60, 70, 255), width=4)
        dr.chord([hx - 80 * s, hy - 170 * s, hx + 80 * s, hy - 90 * s], 180, 360, fill=mono((46, 92, 255, 255)), outline=ol)
        return None
    if kind == "medal":
        nx, ny = info["neck"]
        dr.line([(nx - 10, ny), (nx, ny + 40), (nx + 10, ny)], fill=(46, 92, 255, 255), width=4)
        dr.ellipse([nx - 12, ny + 36, nx + 12, ny + 60], fill=mono((250, 200, 80, 255)), outline=ol)
        return (nx, ny + 48)
    if kind == "ticket":
        dr.rectangle([hx - 24 * s, hy - 14 * s, hx + 24 * s, hy + 10 * s], fill=mono((255, 214, 64, 255)), outline=ol, width=2)
        return None
    if kind == "stopwatch":
        dr.ellipse([hx - 16 * s, hy - 34 * s, hx + 16 * s, hy - 2 * s], fill=mono((235, 235, 240, 255)), outline=OUT, width=3)
        dr.rectangle([hx - 4 * s, hy - 42 * s, hx + 4 * s, hy - 34 * s], fill=(120, 120, 130, 255))
        a = t * 2 * math.pi / 3
        dr.line([(hx, hy - 18 * s), (hx + 11 * s * math.sin(a), hy - 18 * s - 11 * s * math.cos(a))], fill=(220, 50, 50, 255), width=2)
        return (hx, hy - 18)
    if kind == "kite":  # string from the hand up to a diamond kite that sways
        sway = 14 * math.sin(t * 1.7)
        kx, ky = hx + 150 * face * s + sway, hy - 300 * s
        dr.line([(hx, hy), (kx, ky + 46 * s)], fill=(200, 200, 205, 255), width=2)
        dr.polygon([(kx, ky - 46 * s), (kx + 34 * s, ky), (kx, ky + 46 * s), (kx - 34 * s, ky)], fill=mono((245, 242, 232, 255)), outline=OUT)
        dr.line([(kx, ky - 46 * s), (kx, ky + 46 * s)], fill=(150, 150, 160, 255), width=2)
        dr.line([(kx - 34 * s, ky), (kx + 34 * s, ky)], fill=(150, 150, 160, 255), width=2)
        for k in range(3):  # paper tail
            tx, ty = kx - (8 + 14 * k) * face + 6 * math.sin(t * 3 + k), ky + 56 * s + 18 * k * s
            dr.line([(tx - 6, ty), (tx + 6, ty + 6)], fill=mono((255, 132, 32, 255)), width=3)
        return None
    if kind == "notebook":
        mx, my = (h1[0] + h2[0]) / 2, (h1[1] + h2[1]) / 2
        dr.rectangle([mx - 34 * s, my - 46 * s, mx + 34 * s, my + 4 * s], fill=mono((70, 110, 190, 255)), outline=OUT, width=3)
        dr.rectangle([mx - 30 * s, my - 42 * s, mx - 24 * s, my], fill=(235, 235, 240, 255))
        return None
    if kind == "watch":
        nx = hx
        dr.rectangle([nx - 9 * s, hy - 6 * s, nx + 9 * s, hy + 6 * s], fill=(60, 60, 70, 255))
        dr.ellipse([nx - 8 * s, hy - 8 * s, nx + 8 * s, hy + 8 * s], fill=mono((150, 215, 255, 255)), outline=OUT, width=2)
        return (nx, hy)
    if kind == "cake":
        mx, my = (h1[0] + h2[0]) / 2, (h1[1] + h2[1]) / 2
        dr.ellipse([mx - 50 * s, my - 6 * s, mx + 50 * s, my + 12 * s], fill=(235, 235, 240, 255), outline=ol)  # plate
        dr.rectangle([mx - 36 * s, my - 44 * s, mx + 36 * s, my + 2 * s], fill=mono((240, 200, 150, 255)), outline=OUT, width=2)
        dr.rectangle([mx - 36 * s, my - 50 * s, mx + 36 * s, my - 38 * s], fill=mono((255, 240, 245, 255)), outline=OUT, width=2)
        dr.line([(mx, my - 50 * s), (mx, my - 66 * s)], fill=(250, 250, 250, 255), width=3)
        dr.ellipse([mx - 4, my - 74 * s, mx + 4, my - 64 * s], fill=(255, 190, 60, 255))
        return (mx, my - 70 * s)
    if kind == "brush":
        dr.line([(hx, hy), (hx + 30 * face, hy - 30)], fill=(150, 105, 70, 255), width=5)
        dr.ellipse([hx + 26 * face - 6, hy - 38, hx + 26 * face + 6, hy - 26], fill=mono((46, 92, 255, 255)))
        return None
    return None
