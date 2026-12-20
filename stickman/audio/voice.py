"""English voice track with Kokoro-82M (Apache-2.0 weights) via kokoro-onnx, CPU only, no paid API.

Full-precision weights: the int8 build adds a faint metallic buzz. Model files are downloaded once from the kokoro-onnx GitHub release and cached (see scripts/fetch_models.sh).
"""
import os
from functools import lru_cache
import numpy as np

MODEL_DIR = os.environ.get("KOKORO_DIR", "/opt/kokoro")
MODEL = os.path.join(MODEL_DIR, "kokoro-v1.0.onnx")
VOICES = os.path.join(MODEL_DIR, "voices-v1.0.bin")
SR = 24000


@lru_cache(maxsize=1)
def _engine():
    from kokoro_onnx import Kokoro
    return Kokoro(MODEL, VOICES)


def speak(text, voice="am_michael", speed=0.95):
    """returns mono float32 at 24 kHz with leading/trailing silence trimmed."""
    lang = "en-gb" if voice.startswith("b") else "en-us"
    samples, sr = _engine().create(text, voice=voice, speed=speed, lang=lang)
    assert sr == SR
    s = np.asarray(samples, np.float32)
    thr = 0.01 * (np.abs(s).max() + 1e-9)
    idx = np.where(np.abs(s) > thr)[0]
    if len(idx):
        s = s[max(0, idx[0] - 240): idx[-1] + 2400]
    return s
