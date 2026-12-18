"""The three locked designs (see docs/DESIGNS.md) and a tint-aware painter.

SPOT  = 'one plank a day' look: off-white outlined figures with eyes, red/gold spotlight cones, warm dark set.
NIGHT = B10 slice-of-life night: faceless glowing white figures, deep navy set, cyan rim glow.
RETRO = B3 retro TV: black set drawn in thin grey lines, glowing figures with eyes, scanlines, CRT bezel.

The design (figure look, palette treatment, typography, effects) is locked.
Sets, time of day, weather and lighting change with the story.
"""
from dataclasses import dataclass, field
from pathlib import Path
import math
import numpy as np
from PIL import ImageFont

W, H, FPS = 1080, 1920, 30
SS = 2  # supersampling for static art
FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
GROUND = 1290  # default ground line (figures stand here)

# Brand accents (Mr Stickman): electric cobalt, yellow, orange, dark navy
COBALT = (46, 92, 255)
YELLOW = (255, 214, 64)
ORANGE = (255, 132, 32)
NAVY = (12, 18, 40)
SCARF = (255, 128, 28)


@dataclass(frozen=True)
class Design:
    name: str
    cap_font: str
    lab_font: str
    key: tuple          # caption keyword colour
    txt: tuple = (244, 246, 250)
    body: tuple = (238, 236, 232)
    back: tuple = (190, 188, 186)
    outline: bool = False
    eyes: bool = True
    glow: tuple | None = None   # rgb of body glow
    glow_k: float = 0.0
    caps_upper: bool = False
    caption_lines: int = 2
    label_chip: bool = True


DESIGNS = {
    "SPOT": Design("SPOT", "Poppins-700.ttf", "Poppins-600.ttf", (250, 200, 110),
                   body=(238, 236, 232), back=(190, 188, 186), outline=True, eyes=True),
    "NIGHT": Design("NIGHT", "Poppins-700.ttf", "Poppins-600.ttf", (255, 214, 120),
                    body=(236, 242, 248), back=(196, 208, 222), outline=False, eyes=False,
                    glow=(120, 210, 255), glow_k=0.45),
    "RETRO": Design("RETRO", "SpaceMono-Bold.ttf", "SpaceMono-Bold.ttf", (255, 96, 96),
                    body=(245, 245, 245), back=(200, 200, 200), outline=False, eyes=True,
                    glow=(255, 255, 255), glow_k=0.55, caps_upper=True, caption_lines=1, label_chip=False),
}

_FONTS = {}


def font(name, size):
    k = (name, int(size))
    if k not in _FONTS:
        _FONTS[k] = ImageFont.truetype(str(FONT_DIR / name), int(size))
    return _FONTS[k]


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease(x):
    x = clamp(x)
    return x * x * (3 - 2 * x)


def seg(t, a, b):
    if b <= a:
        return 1.0 if t >= b else 0.0
    return ease((t - a) / (b - a))


# --------------------------------------------------------------------------- environment (time/weather -> palette)
# Each design keeps its own palette treatment, but the *environment* shifts with the plot.
TIME_SKY = {  # top, bottom colours of the sky in "true" colour before design treatment
    "dawn": ((70, 90, 150), (250, 170, 130)),
    "day": ((90, 150, 230), (190, 220, 245)),
    "dusk": ((60, 50, 110), (250, 130, 90)),
    "night": ((8, 12, 30), (24, 34, 70)),
}


class Painter:
    """Draws set pieces at SS x supersampling with the design's colour treatment."""

    def __init__(self, design: Design, draw, time="night", weather="clear", mood="neutral"):
        self.D, self.d, self.time, self.weather, self.mood = design, draw, time, weather, mood
        self.spot, self.night, self.retro = design.name == "SPOT", design.name == "NIGHT", design.name == "RETRO"
        self.line = (150, 150, 150, 255) if self.retro else ((14, 10, 10, 255) if self.spot else None)
        self.lw = 3 if self.retro else 4
        b = {"dawn": 0.85, "day": 1.0, "dusk": 0.8, "night": 0.62}[time]
        if weather in ("rain", "fog"):
            b *= 0.85
        if mood in ("sad", "quiet", "grief"):
            b *= 0.88
        self.bright = b

    # colour treatment ---------------------------------------------------
    def tint(self, c, a=255):
        c = np.array(c[:3], np.float32)
        if self.night:
            c = (c * 0.42 + np.array([30, 48, 86]) * 0.58) * (0.62 * (0.75 + 0.35 * self.bright))
        elif self.spot:
            warm = np.array([70, 40, 28]) if self.mood not in ("sad", "quiet", "grief") else np.array([40, 40, 54])
            c = (c * 0.62 + warm * 0.38) * (0.55 * (0.7 + 0.5 * self.bright))
        else:
            c = np.array([8, 8, 10], np.float32)
        return tuple(int(clamp(v, 0, 255)) for v in c) + (a,)

    def raw(self, c, a=255):
        return tuple(int(v) for v in c[:3]) + (a,)

    # primitives ----------------------------------------------------------
    def _o(self, ol):
        return self.line if (ol and self.line) else None

    def R(self, x0, y0, x1, y1, col, r=0, ol=True, raw=False):
        s = SS
        box = [x0 * s, y0 * s, x1 * s, y1 * s]
        o = self._o(ol)
        fill = self.raw(col) if raw else self.tint(col)
        if box[2] <= box[0] or box[3] <= box[1]:
            return
        if r:
            self.d.rounded_rectangle(box, radius=r * s, fill=fill, outline=o, width=self.lw * s if o else 0)
        else:
            self.d.rectangle(box, fill=fill, outline=o, width=self.lw * s if o else 0)

    def E(self, x0, y0, x1, y1, col, ol=True, raw=False):
        s = SS
        o = self._o(ol)
        self.d.ellipse([x0 * s, y0 * s, x1 * s, y1 * s], fill=self.raw(col) if raw else self.tint(col),
                       outline=o, width=self.lw * s if o else 0)

    def PG(self, pts, col, ol=True, raw=False):
        s = SS
        o = self._o(ol)
        self.d.polygon([(x * s, y * s) for x, y in pts], fill=self.raw(col) if raw else self.tint(col),
                       outline=o, width=self.lw * s if o else 0)

    def LN(self, pts, col, w=3, raw=False):
        s = SS
        c = self.line if self.retro and not raw else (self.raw(col) if raw else self.tint(col))
        self.d.line([(x * s, y * s) for x, y in pts], fill=c, width=max(1, int(w * s)), joint="curve")

    def DANGER(self, pts):
        """dark-red danger shape (used by RETRO; other designs get a deep red tint)."""
        if self.retro:
            self.d.polygon([(x * SS, y * SS) for x, y in pts], fill=(90, 10, 14, 255))
        else:
            self.PG(pts, (150, 40, 40))

    def LABEL(self, x, y, text, size=20):
        """small grey caps label under objects (RETRO only)."""
        if not self.retro:
            return
        self.d.text((x * SS, y * SS), text.upper(), font=font(self.D.lab_font, size * SS),
                    fill=(120, 120, 120, 255), anchor="mm")
