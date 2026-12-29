"""Procedural film score that sounds played, not generated.

The old score was block sine chords held for a bar: flat, perfectly even and obviously synthetic. This one is still made
entirely in code (no samples, no licences), but it behaves like a small ensemble in a room:

- felt piano: additive strings with inharmonic partials, two-stage decay, per-string detune, hammer noise, sustain-pedal
  release, velocity-dependent brightness
- parts written per mood: sparse broken chords for sad/quiet, flowing arpeggios with a stepwise melody for hopeful/warm,
  low pulses under a dark string bed for tense, fuller voicing for triumph
- human timing and dynamics: onset jitter, velocity variation, accents and phrase swells, rests on phrase ends
- soft string ensemble (detuned, slow bow attack, vibrato) under emotional scenes only
- a synthetic hall reverb, and a gentle high-frequency roll-off
- RETRO keeps its own colour: a mellow electric piano (FM) with tape wow instead of the felt piano
"""
import math
from functools import lru_cache

import numpy as np

SR = 48000
A4 = 69

# chord progressions as MIDI roots + quality, one chord per bar; keys of C major / A minor so moods join smoothly
Q = {"maj": (0, 4, 7), "min": (0, 3, 7), "sus": (0, 5, 7), "maj7": (0, 4, 7, 11), "min7": (0, 3, 7, 10), "add9": (0, 4, 7, 14)}
PROG = {
    "neutral": [(57, "min7"), (53, "maj7"), (48, "add9"), (55, "sus")],
    "hopeful": [(48, "add9"), (55, "maj"), (57, "min7"), (53, "maj7")],
    "warm": [(53, "maj7"), (48, "add9"), (55, "maj"), (57, "min7")],
    "sad": [(57, "min"), (53, "maj7"), (48, "maj"), (52, "sus")],
    "tense": [(57, "min"), (56, "maj"), (53, "maj"), (52, "maj")],
    "triumph": [(48, "add9"), (53, "maj"), (55, "maj"), (48, "maj")],
}
MOOD_MAP = {"quiet": "sad", "grief": "sad", "happy": "warm", "joy": "warm", "payoff": "triumph", "hope": "hopeful", "conflict": "tense"}
TEMPO = {"neutral": 74, "hopeful": 84, "warm": 80, "sad": 64, "tense": 70, "triumph": 88}
LEVEL = {"neutral": 0.8, "hopeful": 0.9, "warm": 0.9, "sad": 0.75, "tense": 0.85, "triumph": 1.0}


def hz(midi):
    return 440.0 * 2 ** ((midi - A4) / 12)


# ----------------------------------------------------------------------------------------------- instruments
@lru_cache(maxsize=512)
def _piano(midi, vb):
    """one felt-piano note (velocity bucket vb 0..3), 4.5 s, unit-ish peak. Cached: a score reuses few notes."""
    f0 = hz(midi)
    vel = 0.45 + 0.18 * vb
    L = int((4.5 if midi < 60 else 3.2) * SR)
    t = np.arange(L) / SR
    out = np.zeros(L)
    B = 0.00025 * (1 + max(0, midi - 60) / 24)                      # inharmonicity grows toward the treble
    tau0 = 3.2 * (1.0 - (midi - 36) / 90)                           # bass rings longer
    bright = 0.6 + 0.8 * vel
    rng = np.random.default_rng(midi * 7 + vb)
    for k in range(1, 11):
        fk = k * f0 * math.sqrt(1 + B * k * k)
        if fk > 9000:
            break
        amp = (1 / k ** (1.7 - 0.5 * bright)) * (0.25 if k == 7 else 1.0)  # hammer position mutes the 7th
        fast, slow = tau0 / (1 + 1.4 * k) * 0.25, tau0 / (1 + 0.5 * k)
        env = 0.55 * np.exp(-t / fast) + 0.45 * np.exp(-t / slow)   # two-stage piano decay
        for det in (-0.6, 0.7):                                     # two strings per note, a cent apart: natural beating
            out += 0.5 * amp * env * np.sin(2 * np.pi * fk * (1 + det / 1731) * t + rng.uniform(0, 6.28))
    atk = np.clip(t / 0.004, 0, 1)
    n = int(0.012 * SR)
    hammer = np.zeros(L)
    hammer[:n] = np.convolve(rng.standard_normal(n), np.ones(8) / 8, "same") * np.exp(-np.arange(n) / (0.003 * SR)) * 0.08 * vel
    sig = out * atk * vel + hammer
    return (sig / (np.abs(sig).max() + 1e-9) * vel).astype(np.float32)


@lru_cache(maxsize=512)
def _epiano(midi, vb):
    """mellow FM electric piano for RETRO."""
    f0 = hz(midi)
    vel = 0.45 + 0.18 * vb
    L = int(3.0 * SR)
    t = np.arange(L) / SR
    idx = (1.2 + 1.5 * vel) * np.exp(-t / 0.35)
    env = np.exp(-t / (1.6 - (midi - 48) / 80))
    sig = np.sin(2 * np.pi * f0 * t + idx * np.sin(2 * np.pi * f0 * t)) * env
    sig += 0.25 * np.sin(2 * np.pi * 2 * f0 * t) * np.exp(-t / 0.5)
    sig *= np.clip(t / 0.006, 0, 1)
    return (sig / (np.abs(sig).max() + 1e-9) * vel).astype(np.float32)


def _strings(freqs, L, rng):
    """ensemble pad: 3 detuned bowed voices per note (band-limited saw), slow attack/release, vibrato."""
    t = np.arange(L) / SR
    out = np.zeros(L)
    for f in freqs:
        for v in range(3):
            det = 1 + rng.uniform(-0.004, 0.004)
            vib = 1 + 0.0025 * np.sin(2 * np.pi * (4.8 + rng.uniform(-0.6, 0.6)) * t + rng.uniform(0, 6.28))
            ph = 2 * np.pi * f * det * np.cumsum(vib) / SR
            for h in range(1, 7):
                out += np.sin(h * ph) / h * (0.7 ** h)
    env = np.clip(t / 1.4, 0, 1) * np.clip((L / SR - t) / 1.6, 0, 1)
    return out * env / (3 * max(1, len(freqs)))


# ----------------------------------------------------------------------------------------------- arrangement
def _chord_notes(root, q):
    return [root + i for i in Q[q]]


def _voice(root, q, lo=52):
    """close voicing in the piano's warm middle register."""
    notes = []
    for i in Q[q]:
        n = root + i
        while n < lo:
            n += 12
        while n > lo + 14:
            n -= 12
        notes.append(n)
    return sorted(set(notes))


def _events(mood, t0, t1, rng, bar_index):
    """(time, midi, velocity 0..1, instrument) events for one scene."""
    bpm = TEMPO[mood] * rng.uniform(0.97, 1.03)
    beat = 60 / bpm
    bar = 4 * beat
    prog = PROG[mood]
    ev = []
    t = t0
    b = bar_index
    melody = 64 + rng.integers(0, 3) * 2
    while t < t1 - 0.5:
        root, q = prog[b % len(prog)]
        v = _voice(root, q)
        bass = root - 12 if root >= 48 else root
        phrase_end = (b % 4) == 3
        swell = 0.85 + 0.15 * math.sin(math.pi * ((b % 4) + 0.5) / 4)
        if mood == "sad":
            ev.append((t, bass, 0.55 * swell, "p"))
            for j, n in enumerate(v[:3]):
                if phrase_end and j == 2:
                    break
                ev.append((t + (1 + j) * beat, n, 0.38 * swell, "p"))
            if b % 2 == 1:
                ev.append((t + 2.5 * beat, v[-1] + 12, 0.32, "p"))
        elif mood == "tense":
            for j in range(4):
                ev.append((t + j * beat, bass, (0.6 if j == 0 else 0.42) * swell, "p"))
            if b % 2 == 0:
                ev.append((t + 1.5 * beat, v[0] + 1, 0.3, "p"))     # a semitone rub
        else:
            pattern = [0, 2, 1, 3, 2, 1, 3, 2] if mood in ("hopeful", "warm", "triumph") else [0, 2, 1, 2]
            step = bar / len(pattern)
            ev.append((t, bass, 0.62 * swell, "p"))
            if mood == "triumph":
                ev.append((t, bass + 7, 0.45, "p"))
            for j, pi in enumerate(pattern):
                if phrase_end and j >= len(pattern) - 2:
                    break
                n = v[pi % len(v)]
                acc = 0.08 if j % (len(pattern) // 2) == 0 else 0.0
                ev.append((t + j * step, n, (0.36 + acc) * swell, "p"))
            if mood in ("hopeful", "warm", "triumph", "neutral"):     # a simple stepwise melody on chord tones
                tones = sorted({n + 12 for n in v} | {n + 24 for n in v if n + 24 <= 84})
                for k in range(2 if mood != "neutral" else 1):
                    cands = [x for x in tones if abs(x - melody) <= 4] or tones
                    melody = int(rng.choice(cands))
                    ev.append((t + k * 2 * beat + (beat if k == 0 and b % 2 else 0), melody, 0.5 * swell, "p"))
        t += bar
        b += 1
    return ev, b


def score(scenes, duration, design):
    n = int(duration * SR) + 1
    dry = np.zeros(n, np.float64)
    pad = np.zeros(n, np.float64)
    rng = np.random.default_rng(11)
    note = _epiano if design == "RETRO" else _piano
    b = 0
    for si, sc in enumerate(scenes):
        mood = MOOD_MAP.get(sc.get("mood", "neutral"), sc.get("mood", "neutral"))
        if mood not in PROG:
            mood = "neutral"
        t0 = sc["t0"] + (0.6 if si else 0.4)
        events, b = _events(mood, t0, sc["t1"], rng, b)
        lvl = LEVEL[mood]
        for (t, midi, vel, _) in events:
            t += rng.normal(0, 0.011)                                  # human timing
            vel = float(np.clip(vel * rng.uniform(0.88, 1.1), 0.1, 1.0))
            s = note(int(midi), int(min(3, vel * 4)))
            # sustain pedal lifts at the next bar or scene end: damp the tail there
            i0 = max(0, int(t * SR))
            end = min(n, i0 + len(s), int((sc["t1"] + 0.8) * SR))
            m = end - i0
            if m <= 0:
                continue
            seg = s[:m] * (vel / 0.8) * lvl
            if m < len(s):
                seg = seg * np.clip((m - np.arange(m)) / (0.25 * SR), 0, 1)
            dry[i0:end] += seg
        if mood in ("sad", "tense", "triumph", "warm"):                 # strings only where the scene carries feeling
            prog = PROG[mood]
            beat = 60 / TEMPO[mood]
            t = t0
            k = 0
            while t < sc["t1"] - 1.0:
                root, q = prog[k % len(prog)]
                L = int(min(8 * beat, sc["t1"] - t + 1.2) * SR)
                i0 = int(t * SR)
                L = min(L, n - i0)
                if L <= SR // 2:
                    break
                fr = [hz(x) for x in _voice(root, q, lo=55)[:3]]
                if mood == "tense":
                    fr = [hz(root - 12), hz(root - 5)]
                pad[i0:i0 + L] += _strings(fr, L, rng) * (0.09 if mood != "triumph" else 0.13)
                t += 8 * beat
                k += 2
    mix = dry * 0.22 + pad
    mix = _lowpass(mix, 7000 if design != "RETRO" else 4500)
    wet = _reverb(mix, 2.4 if design != "RETRO" else 1.4)
    out = mix * 0.78 + wet * 0.32
    if design == "RETRO":
        tt = np.arange(n) / SR
        out *= 1 + 0.03 * np.sin(2 * np.pi * 0.7 * tt)                 # tape wow (level flutter)
    out = out / (np.abs(out).max() + 1e-9) * 0.26
    return out[: int(duration * SR)].astype(np.float32)


# ----------------------------------------------------------------------------------------------- room
def _fftconv(x, h):
    L = len(x) + len(h) - 1
    nf = 1 << (L - 1).bit_length()
    y = np.fft.irfft(np.fft.rfft(x, nf) * np.fft.rfft(h, nf), nf)[: len(x)]
    return y


def _reverb(x, seconds):
    rng = np.random.default_rng(5)
    L = int(seconds * SR)
    t = np.arange(L) / SR
    ir = rng.standard_normal(L) * np.exp(-t * 6.9 / seconds)            # -60 dB at `seconds`
    ir = _lowpass(ir, 5000)
    ir[: int(0.018 * SR)] = 0                                           # pre-delay
    for d, g in ((0.011, 0.5), (0.019, 0.35), (0.027, 0.28), (0.041, 0.2)):  # early reflections
        ir[int(d * SR)] += g * 40
    ir /= np.sqrt(np.sum(ir ** 2)) + 1e-9
    return _fftconv(x, ir)


def _lowpass(x, fc):
    nf = 1 << (len(x) - 1).bit_length()
    X = np.fft.rfft(x, nf)
    f = np.fft.rfftfreq(nf, 1 / SR)
    X *= 1 / np.sqrt(1 + (f / fc) ** 4)                                 # 2nd-order-like roll-off
    return np.fft.irfft(X, nf)[: len(x)]
