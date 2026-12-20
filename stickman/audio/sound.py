"""Procedural score, ambience and foley. Everything is synthesised here, so the project owns it outright:
no third-party music or sample licensing is involved."""
import math
import numpy as np
from scipy.signal import butter, sosfilt, resample_poly

SR = 48000


def _lp(x, hz, order=4):
    return sosfilt(butter(order, hz, "low", fs=SR, output="sos"), x)


def _bp(x, lo, hi, order=2):
    return sosfilt(butter(order, [lo, hi], "band", fs=SR, output="sos"), x)

CHORDS = {  # mood -> progression (Hz roots of 4-note voicings)
    "neutral": [(110, 164.8, 220, 261.6), (87.3, 130.8, 174.6, 220), (130.8, 196, 261.6, 329.6), (98, 146.8, 196, 246.9)],
    "hopeful": [(130.8, 196, 261.6, 329.6), (98, 146.8, 196, 246.9), (110, 164.8, 220, 261.6), (87.3, 130.8, 174.6, 220)],
    "tense": [(110, 130.8, 164.8, 220), (103.8, 130.8, 155.6, 207.7), (98, 116.5, 146.8, 196), (103.8, 123.5, 155.6, 207.7)],
    "sad": [(110, 130.8, 164.8, 220), (87.3, 110, 130.8, 174.6), (98, 123.5, 146.8, 196), (82.4, 103.8, 123.5, 164.8)],
    "warm": [(87.3, 130.8, 174.6, 220), (130.8, 196, 261.6, 329.6), (98, 146.8, 196, 293.7), (110, 164.8, 220, 329.6)],
    "triumph": [(130.8, 196, 261.6, 329.6), (174.6, 220, 261.6, 349.2), (196, 246.9, 293.7, 392), (130.8, 196, 261.6, 392)],
}
MOOD_MAP = {"quiet": "sad", "grief": "sad", "happy": "warm", "joy": "warm", "payoff": "triumph", "hope": "hopeful", "conflict": "tense"}


def _tone(f, n, kind="sine"):
    tt = np.arange(n) / SR
    if kind == "tri":
        return 2 / np.pi * np.arcsin(np.sin(2 * np.pi * f * tt))
    return np.sin(2 * np.pi * f * tt)


def score(scenes, duration, design):
    n = int(duration * SR)
    out = np.zeros(n, np.float32)
    kind = "tri" if design == "RETRO" else "sine"
    bar = 3.6
    for sc in scenes:
        mood = MOOD_MAP.get(sc.get("mood", "neutral"), sc.get("mood", "neutral"))
        prog = CHORDS.get(mood, CHORDS["neutral"])
        t = sc["t0"]
        ci = 0
        while t < sc["t1"]:
            ln = min(bar, sc["t1"] - t) + 0.9
            i0, m = int(t * SR), int(ln * SR)
            m = min(m, n - i0)
            if m <= 0:
                break
            k = np.arange(m) / SR
            env = np.clip(k / 0.9, 0, 1) * np.clip((ln - k) / 0.9, 0, 1)
            sig = sum(_tone(f, m, kind) for f in prog[ci % len(prog)]) * 0.04
            sig += _tone(prog[ci % len(prog)][0] / 2, m) * 0.03  # sub
            out[i0:i0 + m] += (sig * env).astype(np.float32)
            if mood in ("hopeful", "warm", "triumph"):  # soft plucks
                for j in range(int(ln / 0.45)):
                    f = prog[ci % len(prog)][j % 4] * 4
                    s0 = i0 + int(j * 0.45 * SR)
                    L = min(int(0.8 * SR), n - s0)
                    if L > 0:
                        kk = np.arange(L) / SR
                        out[s0:s0 + L] += (0.035 * np.sin(2 * np.pi * f * kk) * np.exp(-kk * 5)).astype(np.float32)
            t += bar
            ci += 1
    return out


def ambience(scenes, duration, design):
    n = int(duration * SR)
    out = np.zeros(n, np.float32)
    rng = np.random.default_rng(3)
    for sc in scenes:
        i0, i1 = int(sc["t0"] * SR), min(n, int(sc["t1"] * SR))
        m = i1 - i0
        if m <= 0:
            continue
        # soft, band-limited beds well under the voice: no broadband (hissy) noise anywhere
        w = rng.standard_normal(m)
        loc, wth = sc.get("location"), sc.get("weather", "clear")
        if wth == "rain":
            sig = _bp(w, 400, 3000) * 0.012
        elif loc in ("street", "station", "cafe", "office", "hallway"):
            sig = _lp(w, 350) * 0.03  # low city / room murmur
        elif loc in ("park", "hilltop", "beach", "rooftop"):
            lfo = 0.5 + 0.5 * np.sin(np.arange(m) / SR * 0.4)
            sig = _lp(w, 500) * 0.025 * lfo  # wind
        else:
            sig = _lp(w, 250) * 0.02  # room tone
        fade = np.minimum(1, np.minimum(np.arange(m), m - np.arange(m)) / (0.3 * SR))
        out[i0:i1] += (sig * fade).astype(np.float32)
    return out


def sfx(name, rng):
    def env(L, k):
        kk = np.arange(int(L * SR)) / SR
        return kk, np.exp(-kk * k)
    if name == "thud":
        k, e = env(0.35, 16); return 0.5 * np.sin(2 * np.pi * 90 * k) * e
    if name == "step":
        m = int(0.09 * SR); k = np.arange(m) / SR
        return 0.08 * _lp(rng.standard_normal(m), 2500) * np.exp(-k * 40)
    if name == "chime":
        out = np.zeros(int(2.4 * SR))
        for j, f in enumerate((1046.5, 1318.5, 1568)):
            k, e = env(2.0, 2.2); s0 = int(j * 0.15 * SR); out[s0:s0 + len(k)] += 0.12 * np.sin(2 * np.pi * f * k) * e
        return out
    if name == "ding":
        k, e = env(1.0, 5); return 0.15 * np.sin(2 * np.pi * 1760 * k) * e
    if name == "buzz":
        k, e = env(0.6, 1); return 0.08 * np.sign(np.sin(2 * np.pi * 180 * k)) * (np.sin(2 * np.pi * 8 * k) > 0) * e
    if name == "whoosh":
        m = int(0.6 * SR); k = np.arange(m) / SR
        return 0.12 * _lp(rng.standard_normal(m), 1800) * np.sin(np.pi * k / 0.6)
    if name == "paper":
        m = int(0.4 * SR); return 0.06 * _bp(rng.standard_normal(m), 800, 5000) * np.exp(-np.arange(m) / SR * 8)
    if name == "heartbeat":
        out = np.zeros(int(1.2 * SR))
        for s in (0, 0.25):
            k, e = env(0.2, 20); s0 = int(s * SR); out[s0:s0 + len(k)] += 0.5 * np.sin(2 * np.pi * 55 * k) * e
        return out
    if name == "door":
        k, e = env(0.5, 10); return 0.3 * np.sin(2 * np.pi * 70 * k) * e + 0.05 * _lp(rng.standard_normal(len(k)), 1500) * e
    if name == "applause":
        m = int(2.5 * SR); k = np.arange(m) / SR
        return 0.1 * _bp(rng.standard_normal(m) * (rng.random(m) > 0.7), 500, 6000) * np.clip(k / 0.3, 0, 1) * np.clip((2.5 - k) / 0.8, 0, 1)
    if name == "crack":
        k, e = env(0.3, 25); return 0.3 * _lp(rng.standard_normal(len(k)), 4000) * e
    if name == "pop":
        k, e = env(0.15, 30); return 0.2 * np.sin(2 * np.pi * 600 * k * (1 + k * 4)) * e
    if name == "train":
        m = int(3.0 * SR); k = np.arange(m) / SR
        return 0.1 * _lp(rng.standard_normal(m), 600) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * k))
    return np.zeros(1)


def place(out, sig, t0):
    i0 = int(t0 * SR)
    if i0 >= len(out) or i0 < 0:
        return
    m = min(len(sig), len(out) - i0)
    out[i0:i0 + m] += sig[:m].astype(np.float32)


def voice_polish(x):
    """tame the TTS vocoder's fizz: roll off above ~9 kHz and soften harsh 6-9 kHz sibilance, keep clarity below."""
    from scipy.signal import sosfiltfilt
    y = sosfiltfilt(butter(4, 9500, "low", fs=SR, output="sos"), x)
    hi = sosfiltfilt(butter(2, [5500, 9000], "band", fs=SR, output="sos"), y)
    return (y - 0.35 * hi).astype(np.float32)


def resample(x, sr_in):
    if sr_in == SR:
        return x
    g = math.gcd(SR, sr_in)  # band-limited (polyphase) resampling: linear interpolation adds metallic aliasing
    return resample_poly(x, SR // g, sr_in // g).astype(np.float32)
