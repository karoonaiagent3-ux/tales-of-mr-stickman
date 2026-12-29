"""Episode renderer: timed manifest -> 1080x1920 30fps H.264 frames.

Fast path: each scene's set is painted once (supersampled), lit, and cached; per frame we crop a slow
camera pan, add weather/fx, composite figures + props + captions, then apply the design's post effects.
Frames are rendered in parallel chunks and concatenated losslessly.
"""
import math
import os
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .style import DESIGNS, W, H, FPS, SS, GROUND, Painter, font, seg, clamp, ease, YELLOW, COBALT
from .sets import LOCATIONS
from .figure import draw_figure, action_pose, lerp_pose, POSES
from .props import draw_prop
from .things import draw_thing

Z = 1.045               # camera zoom factor for the slow pan
CY = int(GROUND * (Z - 1))
WALK_SPEED = 230.0      # px / s
SAFE_TOP, SAFE_BOTTOM = 240, 1500
CAP_Y = {"SPOT": 300, "NIGHT": 300, "RETRO": 1410}  # RETRO band is centred on this y (below the ground line, above SAFE_BOTTOM)


# --------------------------------------------------------------------------- light helpers
def _blur_mask(draw_fn, r, scale=4):
    w, h = W // scale, H // scale
    im = Image.new("L", (w, h), 0)
    draw_fn(ImageDraw.Draw(im), 1.0 / scale)
    im = im.filter(ImageFilter.GaussianBlur(max(1, r / scale)))
    return np.asarray(im.resize((W, H), Image.BILINEAR), np.float32)[..., None] / 255.0


def light_layer(specs, design):
    acc = np.zeros((H, W, 3), np.float32)
    kmul = {"SPOT": 1.0, "NIGHT": 0.8, "RETRO": 0.25}[design.name]
    for sp in specs:
        kind = sp[0]
        if kind == "pool":
            _, cx, cy, rx, ry, col, k = sp
            m = _blur_mask(lambda d, s: d.ellipse([(cx - rx) * s, (cy - ry) * s, (cx + rx) * s, (cy + ry) * s], fill=255), rx * 0.5)
        elif kind == "cone":
            _, xt, yt, xb, yb, wt, wb, col, k = sp
            m = _blur_mask(lambda d, s: d.polygon([((xt - wt) * s, yt * s), ((xt + wt) * s, yt * s), ((xb + wb) * s, yb * s), ((xb - wb) * s, yb * s)], fill=255), 40)
        elif kind == "rect":
            _, x0, y0, x1, y1, col, k = sp
            m = _blur_mask(lambda d, s: d.rectangle([x0 * s, y0 * s, x1 * s, y1 * s], fill=255), 30)
        else:
            continue
        col = np.array(col, np.float32)
        if design.name == "RETRO":
            col = np.array([200, 200, 200], np.float32)
        acc += m * col * k * kmul
    return acc


def spot_cones(cones, design, mood):
    """the SPOTLIGHT signature: red cone over the wrong choice, gold over the right one."""
    acc = np.zeros((H, W, 3), np.float32)
    for c in cones:
        x = c["x"]
        col = {"red": [190, 30, 40], "gold": [240, 175, 80], "white": [220, 220, 230], "blue": [60, 110, 220]}[c.get("color", "gold")]
        k = c.get("k", 0.6)
        if design.name == "NIGHT":
            col = {"red": [120, 60, 90], "gold": [200, 170, 110]}.get(c.get("color"), [110, 150, 210]); k *= 0.45
        elif design.name == "RETRO":
            if c.get("color") == "red":
                col = [120, 10, 16]; k *= 0.6
            else:
                col = [180, 180, 180]; k *= 0.25
        m = _blur_mask(lambda d, s: d.polygon([((x - 50) * s, -20 * s), ((x + 50) * s, -20 * s), ((x + 250) * s, (GROUND + 60) * s), ((x - 250) * s, (GROUND + 60) * s)], fill=255), 50)
        acc += m * np.array(col, np.float32) * k
    return acc


def rays_layer(cx, cy):
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    ang = np.arctan2(yy - cy, xx - cx)
    dd = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    return ((0.5 + 0.5 * np.cos(ang * 14)) ** 6 * np.exp(-dd / 520))[..., None] * np.array([255, 200, 110], np.float32)


# --------------------------------------------------------------------------- scene cache
class SceneArt:
    def __init__(self, design, scene, idx):
        self.D = design
        im = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 255))
        P = Painter(design, ImageDraw.Draw(im), scene.get("time", "night"), scene.get("weather", "clear"), scene.get("mood", "neutral"))
        base_col = {"SPOT": (10, 9, 12), "NIGHT": (6, 10, 22), "RETRO": (5, 5, 5)}[design.name]
        P.d.rectangle([0, 0, W * SS, H * SS], fill=base_col + (255,))
        specs = LOCATIONS[scene["location"]](P, scene) or []
        bg = np.asarray(im.resize((W, H), Image.LANCZOS).convert("RGB"), np.float32)
        rng = np.random.default_rng(idx + 3)
        if design.name == "NIGHT":  # bokeh
            yy, xx = np.mgrid[0:H // 4, 0:W // 4].astype(np.float32)
            bok = np.zeros((H // 4, W // 4, 1), np.float32)
            for _ in range(26):
                cx, cy, r = rng.uniform(0, W / 4), rng.uniform(0, H / 4 * 0.6), rng.uniform(3, 10)
                bok += np.exp(-(((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * r * r)))[..., None] * rng.uniform(0.1, 0.35)
            bok = np.asarray(Image.fromarray((bok[..., 0] * 255).clip(0, 255).astype(np.uint8)).resize((W, H), Image.BILINEAR), np.float32)[..., None] / 255
            bg += bok * np.array([40, 70, 110], np.float32)
        lit = bg + light_layer(specs, design)
        if scene.get("cones"):
            lit = lit + spot_cones(scene["cones"], design, scene.get("mood")) * (0.55 + 0.45)
        # wall grain
        noise = rng.normal(0, 1, (H // 2, W // 2)).astype(np.float32)
        noise = np.asarray(Image.fromarray((noise * 30 + 128).clip(0, 255).astype(np.uint8)).resize((W, H), Image.BILINEAR), np.float32)[..., None] - 128
        lit = lit + noise * (0.10 if design.name != "RETRO" else 0.05)
        # contact shadow band at the ground
        if design.name != "RETRO":
            band = np.exp(-((np.arange(H, dtype=np.float32) - GROUND - 6) / 10.0) ** 2)[:, None, None]
            lit = lit * (1 - 0.35 * band)
        self.base = self._zoom(lit)
        self.rays = None
        rx = scene.get("rays_at")
        if rx is not None:
            self.rays = self._zoom(lit + rays_layer(rx[0], rx[1]) * (0.8 if design.name == "SPOT" else 0.45))
        self.fog = scene.get("weather") == "fog"

    @staticmethod
    def _zoom(arr):
        im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
        return im.resize((int(W * Z), int(H * Z)), Image.BICUBIC)


# --------------------------------------------------------------------------- captions
def wrap_caption(text, design, maxw=860, size=62):
    f = font(design.cap_font, size)
    words = text.split()
    lines, cur = [], ""
    for wd in words:
        trial = (cur + " " + wd).strip()
        if f.getlength(trial) <= maxw:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def _balanced(words, k, design, maxw, size, n):
    """split words into k groups of similar length that each fit in n lines."""
    total = sum(len(w) + 1 for w in words)
    groups, cur, acc = [], [], 0
    for i, w in enumerate(words):
        cur.append(w); acc += len(w) + 1
        left = k - len(groups) - 1
        if left > 0 and acc >= total * (len(groups) + 1) / k and len(words) - i - 1 >= left:
            groups.append(cur); cur = []
    if cur:
        groups.append(cur)
    out = [" ".join(g) for g in groups]
    if all(len(wrap_caption(g, design, maxw, size)) <= n for g in out):
        return out
    return None


def caption_chunks(text, design):
    """split a narration line into on-screen chunks of <= design.caption_lines lines.
    Breaks at sentence/clause boundaries first, then into balanced pieces (no orphan words)."""
    import re
    size = 62 if design.name != "RETRO" else 40
    maxw = 860 if design.name != "RETRO" else 900
    t = text.upper() if design.caps_upper else text
    n = design.caption_lines
    fits = lambda c: len(wrap_caption(c, design, maxw, size)) <= n
    clauses = [c for c in re.split(r"(?<=[.!?])\s+|(?<=[,;:])\s+", t) if c]
    chunks, cur = [], ""
    for c in clauses:
        trial = (cur + " " + c).strip()
        if fits(trial):
            cur = trial
        else:
            if cur:
                chunks.append(cur)
            cur = c
    if cur:
        chunks.append(cur)
    out = []
    for c in chunks:
        if fits(c):
            out.append(c); continue
        words = c.split()
        for k in range(2, 8):
            b = _balanced(words, k, design, maxw, size, n)
            if b:
                out += b; break
        else:
            lines = wrap_caption(c, design, maxw, size)
            out += [" ".join(lines[i:i + n]) for i in range(0, len(lines), n)]
    # merge a tiny trailing chunk back if the pair fits
    merged = []
    for c in out:
        if merged and len(c.split()) <= 2 and fits(merged[-1] + " " + c):
            merged[-1] = merged[-1] + " " + c
        else:
            merged.append(c)
    return [balance_lines(wrap_caption(c, design, maxw, size), design, maxw, size) for c in merged], size


def balance_lines(lines, design, maxw, size):
    """re-split a 2-line caption so both lines have similar width (no 'one word' second lines)."""
    if len(lines) != 2:
        return lines
    f = font(design.cap_font, size)
    words = (lines[0] + " " + lines[1]).split()
    best, bw = lines, max(f.getlength(lines[0]), f.getlength(lines[1]))
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        w = max(f.getlength(a), f.getlength(b))
        if w <= maxw and w < bw:
            best, bw = [a, b], w
    return best


def render_caption_img(lines, design, key, size):
    f = font(design.cap_font, size)
    lh = int(size * 1.45)
    img = Image.new("RGBA", (W, lh * len(lines) + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    keyw = set(w.strip(".,!?;:").lower() for w in (key or "").split())
    for j, ln in enumerate(lines):
        words = ln.split(" ")
        total = f.getlength(ln)
        x = (W - total) / 2
        y = 20 + j * lh + lh / 2
        for wd in words:
            col = design.key if wd.strip(".,!?;:'\"").lower() in keyw else design.txt
            stroke = 0 if design.name == "RETRO" else 4
            d.text((x, y), wd, font=f, fill=col + (255,), anchor="lm", stroke_width=stroke, stroke_fill=(4, 6, 14, 220))
            x += f.getlength(wd + " ")
    return img


def fade_alpha(img, a):
    if a >= 0.999:
        return img
    r, g, b, al = img.split()
    al = al.point(lambda v: int(v * a))
    return Image.merge("RGBA", (r, g, b, al))


# --------------------------------------------------------------------------- the renderer
OUTDOORS = {"street", "park", "rooftop", "hilltop", "beach", "lake", "void"}


class Renderer:
    def __init__(self, manifest):
        self.m = manifest
        self.D = DESIGNS[manifest["design"]]
        self.scenes = manifest["scenes"]
        self.duration = manifest["timing"]["duration"]
        self.cast = manifest["characters"]
        self._art = {}
        self._cap_cache = {}
        self._things = {}
        self._build_tracks()
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        vig = (1 - 0.45 * (((xx - W / 2) / (W * 0.75)) ** 2 + ((yy - H / 2) / (H * 0.7)) ** 2)).clip(0.3, 1)
        self.vig = Image.fromarray((vig * 255).astype(np.uint8)).convert("RGB")
        if self.D.name == "RETRO":
            scan = (1 - 0.22 * ((np.arange(H) % 4) < 2).astype(np.float32))[:, None] * np.ones((1, W), np.float32)
            self.scan = Image.fromarray((scan * 255).astype(np.uint8)).convert("RGB")
            rng = np.random.default_rng(5)
            self.grain = [Image.fromarray(rng.normal(8, 4, (H, W)).clip(0, 30).astype(np.uint8)).convert("RGB") for _ in range(4)]
            self.bezel = self._bezel()
        self.glowpt = self._radial(90)

    def _base_scale(self, aid):
        """a character's default size: 1.35 for adults; a cast entry may set scale (e.g. 1.0 for a child)."""
        try:
            return float((self.m.get("characters") or {}).get(aid, {}).get("scale", 1.35))
        except (TypeError, ValueError):
            return 1.35

    # ---- tracks: per-scene actor state over time
    def _build_tracks(self):
        self.tracks = []  # per scene: list of beats with resolved actor states
        for sc in self.scenes:
            state = {}
            for aid, a in (sc.get("cast") or {}).items():
                state[aid] = dict(x=a.get("x", 540), act=a.get("act", "stand"), face=a.get("face", 1), expr=a.get("expr", "normal"),
                                  prop=a.get("prop"), y=a.get("y", GROUND), hide=a.get("hide", False), scale=a.get("scale", self._base_scale(aid)))
            beats = []
            for b in sc["beats"]:
                start = {k: dict(v) for k, v in state.items()}
                moves = {}
                for aid, a in (b.get("actors") or {}).items():
                    st = state.setdefault(aid, dict(x=540, act="stand", face=1, expr="normal", prop=None, y=GROUND, hide=False, scale=self._base_scale(aid)))
                    for k in ("act", "face", "expr", "prop", "y", "hide", "scale"):
                        if k in a:
                            st[k] = a[k]
                    if "x" in a:
                        st["x"] = a["x"]; start[aid] = dict(start.get(aid, st)); start[aid]["x"] = a["x"]
                    if "to" in a:
                        moves[aid] = (start.get(aid, st)["x"], a["to"], a.get("move", "walk"), a.get("delay", 0.0))
                        st["x"] = a["to"]
                        if "face" not in a:
                            st["face"] = 1 if a["to"] >= moves[aid][0] else -1
                beats.append(dict(beat=b, start=start, end={k: dict(v) for k, v in state.items()}, moves=moves))
            self.tracks.append(beats)

    def art(self, si):
        if si not in self._art:
            if len(self._art) > 3:
                self._art.pop(next(iter(self._art)))
            self._art[si] = SceneArt(self.D, self.scenes[si], si)
        return self._art[si]

    def things(self, si, bi, front):
        """set pieces that change between beats (a rug, a picture in a frame): painted like the set, cached per beat."""
        sc = self.scenes[si]
        beat = [s for s in (sc["beats"][bi].get("show") or []) if s.get("kind") == "thing"]
        items = [s for s in (sc.get("things") or []) + beat if bool(s.get("front")) == front]
        out = []
        for it in items:
            key = (si, repr(sorted(it.items(), key=str)))
            if key not in self._things:
                if len(self._things) > 14:
                    self._things.pop(next(iter(self._things)))
                im = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
                P = Painter(self.D, ImageDraw.Draw(im), sc.get("time", "night"), sc.get("weather", "clear"), sc.get("mood", "neutral"))
                draw_thing(P, it)
                box = im.getbbox() or (0, 0, 2, 2)
                k = Z / SS
                small = im.crop(box).resize((max(1, int((box[2] - box[0]) * k)), max(1, int((box[3] - box[1]) * k))), Image.LANCZOS)
                self._things[key] = (small, box[0] * k, box[1] * k)
            out.append((it,) + self._things[key])
        return out

    def _paste_things(self, frame, si, bi, front, t, cx):
        b = self.scenes[si]["beats"][bi]
        for it, im, x, y in self.things(si, bi, front):
            u = clamp((t - b["t0"] - it.get("delay", 0)) / max(0.1, it.get("dur", b["t1"] - b["t0"])))
            x += it.get("dx", 0) * u * u * Z
            frame.paste(im, (int(x - cx), int(y - CY)), im)

    def locate(self, t):
        for si, sc in enumerate(self.scenes):
            if sc["t0"] <= t < sc["t1"] or si == len(self.scenes) - 1:
                for bi, b in enumerate(sc["beats"]):
                    if b["t0"] <= t < b["t1"] or bi == len(sc["beats"]) - 1:
                        return si, bi
        return len(self.scenes) - 1, len(self.scenes[-1]["beats"]) - 1

    @staticmethod
    def _radial(r):
        yy, xx = np.mgrid[-r:r, -r:r].astype(np.float32)
        m = np.exp(-(xx ** 2 + yy ** 2) / (2 * (r / 2.2) ** 2))
        return m

    def _bezel(self):
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([14, 60, W - 14, H - 40], radius=46, outline=(70, 70, 70, 255), width=5)
        d.text((70, 160), "STICKMAN SIGNAL // CH 07", font=font(self.D.lab_font, 22), fill=(120, 120, 120, 255), anchor="lm")
        return im

    # ---- per-frame
    def frame(self, t):
        si, bi = self.locate(t)
        sc = self.scenes[si]
        tr = self.tracks[si][bi]
        b = sc["beats"][bi]
        art = self.art(si)
        D = self.D
        # camera pan
        span = int(W * Z) - W
        u = clamp((t - sc["t0"]) / max(0.1, sc["t1"] - sc["t0"]))
        cx = span * (ease(u) if si % 2 == 0 else 1 - ease(u))
        shake = b.get("fx") == "shake" and (t - b["t0"]) < 0.6
        jx = int(np.random.default_rng(int(t * 30)).integers(-8, 9)) if shake else 0
        box = (int(cx) + jx, CY, int(cx) + jx + W, CY + H)
        src = art.base
        if art.rays is not None and b.get("fx") == "rays":
            k = seg(t, b["t0"], b["t0"] + 1.0)
            frame = Image.blend(art.base.crop(box), art.rays.crop(box), k)
        else:
            frame = src.crop(box)
        world = lambda x, y: (x * Z - cx - jx, y * Z - CY)

        self._paste_things(frame, si, bi, False, t, int(cx) + jx)
        # weather
        wth = sc.get("weather", "clear")
        if sc["location"] not in OUTDOORS:  # rain and snow stay behind the window glass
            wth = "clear"
        if wth in ("rain", "snow") or D.name == "SPOT":
            d = ImageDraw.Draw(frame)
            r = np.random.default_rng(si * 7 + 1)
            if wth == "rain":
                pts = r.uniform([0, 0], [W, H], (170, 2))
                for (px, py) in pts:
                    y = (py + t * 1400) % (H + 100) - 50
                    x = (px - (t * 220)) % W
                    d.line([(x, y), (x - 8, y + 34)], fill=(170, 190, 220) if D.name != "RETRO" else (120, 120, 120), width=2)
            elif wth == "snow":
                pts = r.uniform([0, 0], [W, H], (150, 2))
                for i, (px, py) in enumerate(pts):
                    y = (py + t * 70 * (1 + i % 3)) % H
                    x = px + 14 * math.sin(t + i)
                    s = 2 + i % 3
                    d.ellipse([x - s, y - s, x + s, y + s], fill=(235, 240, 250))
            if D.name == "SPOT":  # floating dust in the light
                pts = r.uniform([0, 0], [W, H], (110, 2))
                for i, (px, py) in enumerate(pts):
                    y = (py - t * 12 * (1 + i % 3)) % H
                    x = px + 8 * math.sin(t + i)
                    d.rectangle([x, y, x + 2, y + 2], fill=(110, 100, 90))

        # actors
        uu = (t - b["t0"]) / max(0.05, b["t1"] - b["t0"])
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        glow_pts = []
        heads = {}
        order = sorted(tr["end"].items(), key=lambda kv: kv[1].get("z", 0))
        for aid, st_end in order:
            if st_end.get("hide"):
                continue
            st0 = tr["start"].get(aid, st_end)
            x, face, act = st_end["x"], st_end["face"], st_end["act"]
            elder = str(self.cast.get(aid, {}).get("age", "")) == "old"
            mv = tr["moves"].get(aid)
            tt = t - b["t0"]
            if mv:
                x0, x1, kind, delay = mv
                dur = abs(x1 - x0) / (WALK_SPEED * (2.0 if kind == "run" else 0.55 if elder else 1.0))
                dur = min(dur, max(0.4, b["t1"] - b["t0"] - delay - 0.1))
                p = clamp((tt - delay) / max(0.05, dur))
                if 0 < p < 1 or (p <= 0 and False):
                    x = x0 + (x1 - x0) * p
                    face = 1 if x1 >= x0 else -1
                    pose, dy = action_pose(kind, p, t * (0.6 if elder else 1))
                elif p <= 0:
                    x = x0
                    pose, dy = action_pose(st0.get("act", "stand"), 0, t)
                    face = st0.get("face", face)
                else:
                    pose, dy = self._settle(st0, st_end, act, tt - delay - dur, t)
            else:
                pose, dy = self._settle(st0, st_end, act, tt, t)
            ch = self.cast.get(aid, {})
            look = dict(acc=list(ch.get("acc", [])), tint=ch.get("tint"), hair=tuple(ch.get("hair", (60, 40, 30))) + (255,),
                        cap=tuple(ch.get("cap", (46, 92, 255))) + (255,), expr=st_end.get("expr", "normal"), t=t, seed=sum(map(ord, aid)) % 7,
                        elder=elder, style=ch.get("style"), skin=ch.get("skin"), soft_brow=bool(ch.get("soft")), cloth=tuple(ch.get("cloth", (150, 90, 90))) + (255,))
            sx, sy = world(x, st_end.get("y", GROUND) + dy)
            img, left, top, info = draw_figure(D, sx, sy, pose, face, st_end.get("scale", 1.35) * Z, look)
            if left + img.width <= 0 or left >= layer.width or top + img.height <= 0 or top >= layer.height:
                continue
            layer.alpha_composite(img, (max(0, left), max(0, top)), (max(0, -left), max(0, -top)))
            heads[aid] = info["head"][1] - info["r"]
            prop = st_end.get("prop")
            if prop:
                gp = draw_prop(ImageDraw.Draw(layer), D, prop, info, face, Z, text=st_end.get("prop_text"), t=t, tb=tt)
                if gp and prop == "phone":
                    glow_pts.append((gp, (90, 170, 255), 0.9))
                elif gp:
                    glow_pts.append((gp, (255, 210, 120), 0.6))
        # glow under figures (NIGHT cyan rim, RETRO bloom)
        if D.glow:
            a = layer.split()[3]
            small = a.resize((W // 4, H // 4), Image.BILINEAR).filter(ImageFilter.GaussianBlur(10 if D.name == "NIGHT" else 6))
            g = small.resize((W, H), Image.BILINEAR)
            col = Image.new("RGB", (W, H), tuple(int(c * D.glow_k) for c in D.glow))
            frame = ImageChops.add(frame, ImageChops.multiply(col, g.convert("RGB")))
        if glow_pts:
            arr = np.asarray(frame, np.float32)
            for (gx, gy), col, k in glow_pts:
                r = self.glowpt.shape[0] // 2
                x0, y0 = int(gx) - r, int(gy) - r
                xa, ya, xb, yb = max(0, x0), max(0, y0), min(W, x0 + 2 * r), min(H, y0 + 2 * r)
                if xb > xa and yb > ya:
                    m = self.glowpt[ya - y0:yb - y0, xa - x0:xb - x0][..., None]
                    arr[ya:yb, xa:xb] += m * np.array(col, np.float32) * k
            frame = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
        frame.paste(layer, (0, 0), layer)
        self._paste_things(frame, si, bi, True, t, int(cx) + jx)

        # overlays: labels, popups, state cards, captions
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        o = ImageDraw.Draw(ov)
        la = seg(t, b["t0"], b["t0"] + 0.35) * (1 - seg(t, b["t1"] - 0.3, b["t1"]))
        for aid, txt in (b.get("labels") or {}).items():
            st = tr["end"].get(aid)
            if not st:
                continue
            col = tuple(b.get("label_colors", {}).get(aid, D.key if aid == "hero" else (240, 120, 120) if D.name == "SPOT" else (150, 205, 255)))
            lx, _ = world(st["x"], GROUND)
            ly = heads.get(aid, GROUND - 430) - 95
            self._chip(o, lx, ly, txt.upper() if D.caps_upper else txt, col, la)
        for sh in (b.get("show") or []):
            self._show(o, sh, la, t)
        card = b.get("card") or sc.get("card")
        if card:
            ca = la if b.get("card") else seg(t, sc["t0"], sc["t0"] + 0.4) * (1 - seg(t, sc["t1"] - 0.4, sc["t1"]))
            cy = b.get("y") or (700 if D.name != "RETRO" else 420)
            self._text(o, W / 2, cy, card, 70, D.key, ca)
            if b.get("bar") is not None:
                p = b["bar"]
                o.rounded_rectangle([340, cy + 70, 740, cy + 84], radius=7, fill=(60, 60, 70, int(200 * ca)))
                o.rounded_rectangle([340, cy + 70, 340 + 400 * p, cy + 84], radius=7, fill=D.key + (int(255 * ca),))
        self._captions(ov, b, t)
        if D.name == "RETRO":
            self._text(o, W - 70, 160, "REC ●", 22, (200, 60, 60), 0.6 + 0.4 * (int(t * 2) % 2), stroke=False, anchor="rm")
            self._text(o, W - 70, H - 110, f"{int(t // 60):02d}:{int(t % 60):02d}:{int((t % 1) * 30):02d}", 22, (120, 120, 120), 1, stroke=False, anchor="rm")
        end = self.m["timing"].get("end_card")
        if end and t >= end:
            self._endcard(o, t - end)
        frame.paste(ov, (0, 0), ov)

        # post
        if D.name == "RETRO":
            frame = ImageChops.multiply(frame, self.scan)
            frame = ImageChops.add(frame, self.grain[int(t * 30) % 4])
            rch, gch, bch = frame.split()
            frame = Image.merge("RGB", (ImageChops.offset(rch, 2, 0), gch, ImageChops.offset(bch, -2, 0)))
            frame.paste(self.bezel, (0, 0), self.bezel)
        frame = ImageChops.multiply(frame, self.vig)
        # dip to black between scenes + global fade
        k = 1.0
        if si > 0 and not sc.get("cut"):  # cut=1: straight cut, no dip to black
            k = min(k, seg(t, sc["t0"], sc["t0"] + 0.35))
        if si < len(self.scenes) - 1 and not self.scenes[si + 1].get("cut"):
            k = min(k, 1 - seg(t, sc["t1"] - 0.3, sc["t1"]))
        k = min(k, seg(t, 0, 0.25), 1 - seg(t, self.duration - 0.8, self.duration))
        if k < 0.999:
            frame = Image.blend(Image.new("RGB", (W, H), (0, 0, 0)), frame, max(0.0, k))
        return frame

    def _settle(self, st0, st1, act, tt, t):
        pose, dy = action_pose(act, 0, t)
        prev = st0.get("act", "stand")
        if prev != act and tt < 0.5 and act not in ("walk", "run"):
            p0, _ = action_pose(prev, 1, t)
            pose = lerp_pose(p0, pose, ease(max(0, tt) / 0.5))
        return pose, dy

    def _text(self, o, x, y, s, size, col, a, path=None, stroke=True, anchor="mm"):
        if a <= 0:
            return
        o.text((x, y), s, font=font(path or self.D.cap_font, int(size)), fill=tuple(int(c) for c in col) + (int(255 * a),), anchor=anchor,
               stroke_width=3 if (stroke and self.D.name != "RETRO") else 0, stroke_fill=(4, 6, 14, int(210 * a)))

    def _chip(self, o, x, y, s, col, a):
        if a <= 0:
            return
        f = font(self.D.lab_font, 28)
        x = clamp(x, 160, W - 200)
        l, tp, r, bb = o.textbbox((x, y), s, font=f, anchor="mm")
        if self.D.label_chip:
            fill = (8, 10, 18, int(210 * a)) if self.D.name == "SPOT" else (0, 0, 0, 0)
            o.rounded_rectangle([l - 14, tp - 10, r + 14, bb + 10], radius=8 if self.D.name == "SPOT" else 2, fill=fill, outline=col + (int(170 * a),), width=2)
        o.text((x, y), s, font=f, fill=col + (int(255 * a),), anchor="mm")

    def _show(self, o, sh, a, t):
        if a <= 0:
            return
        kind = sh.get("kind")
        D = self.D
        if kind == "popup":  # phone-screen card
            f, L_ = font(D.lab_font, 30), sh.get("lines", [])  # a banner sized to its text, above the heads
            iw = int(max([300] + [f.getlength(l.upper() if D.caps_upper else l) + 90 for l in L_]))
            ih = 118 + 64 * len(L_)
            x0, y0 = sh.get("x", 540 - iw // 2), sh.get("y", 545)
            o.rounded_rectangle([x0, y0, x0 + iw, y0 + ih], radius=28, fill=(14, 16, 22, int(245 * a)), outline=(200, 220, 240, int(255 * a)), width=4)
            o.rounded_rectangle([x0 + 16, y0 + 28, x0 + iw - 16, y0 + ih - 28], radius=12, fill=(30, 40, 60, int(255 * a)) if D.name != "RETRO" else (25, 25, 25, int(255 * a)))
            for j, ln in enumerate(sh.get("lines", [])):
                col = D.key if j == sh.get("hot", -1) else (232, 236, 242)
                self._text(o, x0 + iw / 2, y0 + 90 + j * 64, ln.upper() if D.caps_upper else ln, 30, col, a, D.lab_font, stroke=False)
        elif kind == "note":
            x, y = sh.get("x", 540), sh.get("y", 760)
            f = font(D.lab_font, 30)
            lines = sh.get("lines", [])
            wmax = max(f.getlength(s) for s in lines) + 60 if lines else 200
            o.rectangle([x - wmax / 2, y - 30, x + wmax / 2, y + 50 * len(lines)], fill=(245, 240, 220, int(240 * a)) if D.name != "RETRO" else (0, 0, 0, int(230 * a)),
                        outline=(150, 150, 150, int(255 * a)), width=3)
            for j, ln in enumerate(lines):
                st_ = sh.get("strike", [])
                strike = j in (st_ if isinstance(st_, list) else [st_])
                col = (40, 40, 50) if D.name != "RETRO" else (220, 220, 220)
                if j == sh.get("hot", -1):
                    col = (200, 60, 60) if D.name != "RETRO" else D.key
                o.text((x, y + 6 + j * 50), ln, font=f, fill=col + (int(255 * a),), anchor="mm")
                if strike:
                    wl = f.getlength(ln)
                    p = clamp((t - sh.get("t_strike", 0)) / 0.6) if sh.get("t_strike") else 1
                    o.line([(x - wl / 2 - 6, y + 8 + j * 50), (x - wl / 2 - 6 + (wl + 12) * p, y + 8 + j * 50)], fill=(200, 40, 40, int(255 * a)), width=5)
        elif kind == "text":
            self._text(o, sh.get("x", 540), sh.get("y", 700), sh["text"].upper() if D.caps_upper else sh["text"], sh.get("size", 44),
                       D.key if sh.get("hot") else D.txt, a)
        elif kind == "heart":
            x, y, s = sh.get("x", 540), sh.get("y", 800), sh.get("s", 30) * (1 + 0.08 * math.sin(t * 6))
            col = (255, 90, 120) if D.name != "RETRO" else D.key
            broken = sh.get("broken")
            o.ellipse([x - s, y - s * 0.6, x, y + s * 0.4], fill=col + (int(255 * a),))
            o.ellipse([x, y - s * 0.6, x + s, y + s * 0.4], fill=col + (int(255 * a),))
            o.polygon([(x - s, y - s * 0.1), (x + s, y - s * 0.1), (x, y + s)], fill=col + (int(255 * a),))
            if broken:
                o.line([(x, y - s * 0.5), (x - s * 0.2, y), (x + s * 0.15, y + s * 0.3), (x, y + s)], fill=(0, 0, 0, int(255 * a)), width=5)
        elif kind == "stack":
            x, n = sh.get("x", 700), sh.get("n", 10)
            h = min(260, n * 3)
            o.rectangle([x - 45, GROUND - 200 - h, x + 45, GROUND - 200], fill=(240, 236, 224, int(255 * a)), outline=(120, 110, 100, int(255 * a)), width=2)
        elif kind == "bubble":  # thought / speech bubble
            x, y = sh.get("x", 540), sh.get("y", 820)
            f = font(D.lab_font, 30)
            txt = sh["text"].upper() if D.caps_upper else sh["text"]
            wl = f.getlength(txt) + 50
            o.rounded_rectangle([x - wl / 2, y - 40, x + wl / 2, y + 40], radius=34, fill=(245, 245, 248, int(235 * a)) if D.name != "RETRO" else (0, 0, 0, int(230 * a)),
                                outline=(150, 150, 150, int(255 * a)), width=3)
            o.polygon([(x - 14, y + 38), (x + 14, y + 38), (x + sh.get("tail", -30), y + 80)], fill=(245, 245, 248, int(235 * a)) if D.name != "RETRO" else (150, 150, 150, int(255 * a)))
            o.text((x, y), txt, font=f, fill=((30, 30, 40) if D.name != "RETRO" else (230, 230, 230)) + (int(255 * a),), anchor="mm")

    def _captions(self, ov, b, t):
        chunks = b.get("_chunks")
        if not chunks:
            return
        for (c0, c1, lines, size) in chunks:
            if c0 <= t < c1:
                a = seg(t, c0, c0 + 0.18) * (1 - seg(t, c1 - 0.15, c1))
                key = (tuple(lines), b.get("key"))
                if key not in self._cap_cache:
                    if len(self._cap_cache) > 40:
                        self._cap_cache.clear()
                    self._cap_cache[key] = render_caption_img(lines, self.D, b.get("key"), size)
                img = fade_alpha(self._cap_cache[key], a)
                y = CAP_Y[self.D.name] - (img.height // 2 if self.D.name == "RETRO" else 20)
                ov.alpha_composite(img, (0, int(y)))
                return

    def _endcard(self, o, dt):
        D = self.D
        a = seg(dt, 0.0, 0.6)
        o.rectangle([0, 0, W, H], fill=(4, 6, 12, int(205 * a)))  # dim the last scene so the end card reads cleanly
        self._text(o, W / 2, 880, "TALES OF MR STICKMAN", 50, D.key, a)
        self._text(o, W / 2, 950, "Simple lines. Complicated lives." if not D.caps_upper else "SIMPLE LINES. COMPLICATED LIVES.", 34, D.txt, a, D.lab_font)
        q = (self.m.get("closing_question") or "").strip()
        if q:
            qa = seg(dt, 0.5, 1.1)
            if D.caps_upper:
                q = q.upper()
            f = font(D.cap_font, 46)
            lines, cur = [], ""
            for w in q.split():
                if f.getlength((cur + " " + w).strip()) > 860:
                    lines.append(cur); cur = w
                else:
                    cur = (cur + " " + w).strip()
            lines.append(cur)
            y0 = 1170 - (len(lines) - 1) * 31
            for j, ln in enumerate(lines[:4]):
                self._text(o, W / 2, y0 + j * 62, ln, 46, D.key if j == len(lines[:4]) - 1 else D.txt, qa)
        fic = "A work of fiction. Animated story." if not D.caps_upper else "A WORK OF FICTION."
        if self.m.get("inspired_by"):
            fic = "Fiction, inspired by interviews with people aged 90 and over"
            fic = fic.upper() if D.caps_upper else fic
        self._text(o, W / 2, 1440, fic, 24, (170, 170, 180), a, D.lab_font, stroke=False)


# --------------------------------------------------------------------------- parallel encode
_R = None


def _init(manifest):
    global _R
    _R = Renderer(manifest)


def _chunk(args):
    i0, i1, path = args
    pr = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-g", "60", path], stdin=subprocess.PIPE)
    for i in range(i0, i1):
        pr.stdin.write(_R.frame(i / FPS).tobytes())
    pr.stdin.close()
    if pr.wait() != 0:
        raise RuntimeError("ffmpeg chunk failed")
    return path


def render_video(manifest, audio_path, out_path, workers=None, progress=print):
    workers = workers or os.cpu_count() or 2
    nf = int(round(manifest["timing"]["duration"] * FPS))
    tmp = Path(tempfile.mkdtemp(prefix="stk_"))
    n = workers * 3
    bounds = [(nf * k // n, nf * (k + 1) // n, str(tmp / f"c{k:03d}.mp4")) for k in range(n)]
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(manifest,)) as ex:
        for k, p in enumerate(ex.map(_chunk, bounds)):
            progress(f"  chunk {k + 1}/{n} done")
    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{p}'\n" for _, _, p in bounds))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(audio_path),
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-ar", "48000",
                    "-shortest", "-movflags", "+faststart", str(out_path)], check=True)
    for _, _, p in bounds:
        Path(p).unlink(missing_ok=True)
    lst.unlink(missing_ok=True)
    tmp.rmdir()
    return out_path


def still(manifest, t, out_png, size=None):
    r = Renderer(manifest)
    im = r.frame(t)
    if size:
        im = im.resize(size, Image.LANCZOS)
    im.save(out_png)
    return out_png
