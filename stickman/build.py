"""Build one episode package from a story manifest:
voice -> timing -> captions/SRT -> score/ambience/foley mix -> video -> thumbnails -> metadata.

usage: python -m stickman.build stories/xxx.json out_dir/
"""
import copy
import hashlib
import json
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .audio import sound, voice
from .render.style import DESIGNS, font, W, H
from .render import engine

LEAD, PAUSE, MIN_BEAT = 0.25, 0.5, 2.2
MIN_DUR, MAX_DUR = 120.0, 179.0   # under 3:00 so YouTube treats the vertical upload as a Short
END_CARD = 5.0   # long enough to read the closing question


def fmt_srt(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def synth_lines(m, cache_dir, log=print):
    cache_dir.mkdir(parents=True, exist_ok=True)
    cast = m["characters"]
    narrator = m.get("narrator_voice", "am_michael")
    clips = {}
    beats = [b for sc in m["scenes"] for b in sc["beats"] if b.get("text")]
    for i, b in enumerate(beats):
        spk = b.get("speaker", "narrator")
        v = narrator if spk == "narrator" else cast.get(spk, {}).get("voice", narrator)
        spd = round(m.get("speed", 1.08) * float(cast.get(spk, {}).get("speed", 1.0)), 3)  # an older character may speak slower
        key = hashlib.sha1(f"{v}|{spd}|{b['text']}".encode()).hexdigest()[:16]
        p = cache_dir / f"{key}.npy"
        if p.exists():
            s = np.load(p)
        else:
            s = voice.speak(b["text"], v, spd)
            np.save(p, s)
        b["_voice"] = str(p)
        b["_vdur"] = len(s) / voice.SR
        if i % 10 == 0:
            log(f"  voice {i + 1}/{len(beats)}")
    return clips


def resolve_timing(m, pause_extra=0.0):
    t = 0.0
    D = DESIGNS[m["design"]]
    for sc in m["scenes"]:
        sc["t0"] = t
        for b in sc["beats"]:
            b["t0"] = t
            speech = b.get("_vdur", 0.0)
            dur = max(MIN_BEAT, LEAD + speech + b.get("pause", PAUSE) + pause_extra) if b.get("text") else b.get("hold", 2.0)
            dur = max(dur, b.get("min", 0))
            b["t1"] = t + dur
            # caption chunks across speech time, proportional to characters
            chunks = []
            if b.get("text") and not b.get("no_caption"):
                groups, size = engine.caption_chunks(b["text"], D)
                total = sum(len(" ".join(g)) for g in groups) or 1
                c = t + LEAD * 0.6
                for g in groups:
                    share = speech * len(" ".join(g)) / total
                    chunks.append([c, c + share + 0.15, g, size])
                    c += share
                chunks[-1][1] = max(chunks[-1][1], min(b["t1"] - 0.05, chunks[-1][1] + 0.5))
            b["_chunks"] = chunks
            t = b["t1"]
        sc["t1"] = t
    t_end = t + END_CARD
    m["scenes"][-1]["t1"] = t_end
    m["scenes"][-1]["beats"][-1]["t1"] = t_end
    m["timing"] = dict(duration=round(t_end, 3), end_card=t + 0.3)
    return t_end


def write_srt(m, path):
    lines, n = [], 1
    for sc in m["scenes"]:
        for b in sc["beats"]:
            for c0, c1, g, _ in b.get("_chunks", []):
                lines.append(f"{n}\n{fmt_srt(c0)} --> {fmt_srt(c1)}\n" + "\n".join(g) + "\n")
                n += 1
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def mix_audio(m, path):
    dur = m["timing"]["duration"]
    n = int(dur * sound.SR)
    rng = np.random.default_rng(7)
    narr = np.zeros(n, np.float32)
    fx = np.zeros(n, np.float32)
    for sc in m["scenes"]:
        for b in sc["beats"]:
            if b.get("_voice"):
                s = sound.resample(np.load(b["_voice"]), voice.SR)
                fi, fo = min(len(s), int(0.012 * sound.SR)), min(len(s), int(0.04 * sound.SR))
                s[:fi] *= np.linspace(0, 1, fi); s[len(s) - fo:] *= np.linspace(1, 0, fo)  # no clicks at clip edges
                sound.place(narr, s * 0.9, b["t0"] + LEAD)
            for name in b.get("sfx", []):
                at = b["t0"]
                if isinstance(name, list):
                    name, at = name[0], b["t0"] + name[1]
                sound.place(fx, sound.sfx(name, rng), at)
            for aid, a in (b.get("actors") or {}).items():  # footsteps during walks
                if "to" in a:
                    steps = int(min(b["t1"] - b["t0"], 4) / 0.42)
                    for k in range(steps):
                        sound.place(fx, sound.sfx("step", rng), b["t0"] + a.get("delay", 0) + k * (0.23 if a.get("move") == "run" else 0.42))
    narr = sound.voice_polish(narr)
    music = sound.score(m["scenes"], dur, m["design"])
    amb = sound.ambience(m["scenes"], dur, m["design"])
    # end chime
    sound.place(fx, sound.sfx("chime", rng), m["timing"]["end_card"])
    # duck music under the voice
    envv = np.convolve(np.abs(narr), np.ones(4800) / 4800, "same")
    duck = 1 - 0.55 * np.clip(envv / (envv.max() + 1e-9) * 6, 0, 1)
    mix = narr + fx * 0.7 + music * duck * 0.6 + amb * duck
    tt = np.arange(n) / sound.SR
    mix *= np.clip(tt / 0.4, 0, 1) * np.clip((dur - tt) / 1.2, 0, 1)
    mix = mix / (np.abs(mix).max() + 1e-9) * 0.9
    raw = Path(path).with_suffix(".raw.wav")
    with wave.open(str(raw), "wb") as wv:
        wv.setnchannels(1); wv.setsampwidth(2); wv.setframerate(sound.SR)
        wv.writeframes((mix * 32767).astype(np.int16).tobytes())
    # broadcast-style loudness for mobile: -14 LUFS integrated, -1.5 dBTP
    # two-pass linear loudnorm: one gain for the whole track, so quiet gaps are not pumped up (that raised the noise floor)
    flt = "highpass=f=60,loudnorm=I=-14:TP=-1.5:LRA=11"
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(raw), "-af", flt + ":print_format=json", "-f", "null", "-"], capture_output=True, text=True, check=True)
    st = json.loads(r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1])
    flt += (f":measured_I={st['input_i']}:measured_TP={st['input_tp']}:measured_LRA={st['input_lra']}"
            f":measured_thresh={st['input_thresh']}:offset={st['target_offset']}:linear=true")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-af", flt, "-ar", "48000", "-ac", "2", str(path)], check=True)
    raw.unlink()


def thumbnails(m, out_dir):
    D = DESIGNS[m["design"]]
    tb = m.get("thumbnail", {})
    # pick the beat
    target = None
    for sc in m["scenes"]:
        for b in sc["beats"]:
            if b.get("id") == tb.get("beat"):
                target = b
    target = target or m["scenes"][0]["beats"][min(1, len(m["scenes"][0]["beats"]) - 1)]
    mm = copy.deepcopy(m)
    for sc in mm["scenes"]:
        for b in sc["beats"]:
            b["_chunks"] = []
    t = (target["t0"] + target["t1"]) / 2
    r = engine.Renderer(mm)
    im = r.frame(t)
    d = ImageDraw.Draw(im)
    words = tb.get("text", m["title"]).upper().split("|")
    y = 330
    vsize = 108 if D.name != "RETRO" else 80
    while vsize > 48 and max(font(D.cap_font, vsize).getlength(ln.strip()) for ln in words) > 960:
        vsize -= 4
    for j, ln in enumerate(words):
        f = font(D.cap_font, vsize)
        d.text((W / 2, y + j * 130), ln.strip(), font=f, fill=(D.key if j == len(words) - 1 else D.txt) + (255,), anchor="mm", stroke_width=6, stroke_fill=(4, 6, 14))
    d.rounded_rectangle([300, 1520, 780, 1590], radius=14, fill=(8, 10, 18), outline=(255, 132, 32), width=3)
    d.text((540, 1555), "TALES OF MR STICKMAN", font=font("Poppins-700.ttf", 30), fill=(255, 214, 64), anchor="mm")
    v = out_dir / "thumb_vertical.jpg"
    im.save(v, quality=90)
    # 16:9 for YouTube's standard player surfaces
    wide = im.resize((1280, int(1280 * H / W))).crop((0, 300, 1280, 1020)).filter(ImageFilter.GaussianBlur(18))
    wide = Image.eval(wide, lambda x: int(x * 0.55))
    fg = im.resize((405, 720))
    wide.paste(fg, (60, 0))
    d = ImageDraw.Draw(wide)
    size = 88 if D.name != "RETRO" else 66
    while size > 40 and max(font(D.cap_font, size).getlength(ln.strip()) for ln in words) > 740:
        size -= 4
    for j, ln in enumerate(words):
        d.text((500, 250 + j * (size + 22)), ln.strip(), font=font(D.cap_font, size), fill=(D.key if j == len(words) - 1 else D.txt) + (255,), anchor="lm", stroke_width=5, stroke_fill=(4, 6, 14))
    d.text((500, 600), "TALES OF MR STICKMAN", font=font("Poppins-700.ttf", 34), fill=(255, 132, 32), anchor="lm")
    w = out_dir / "thumb_16x9.jpg"
    wide.save(w, quality=90)
    return v, w


def metadata(m):
    desc = m.get("description") or m.get("synopsis", "")
    tags = m.get("tags", [])
    cq = (m.get("closing_question") or "").strip()
    src = m.get("inspired_by") or []
    fiction = ("An original animated short story. The characters and events are fiction, inspired by themes in published interviews with people aged 90 and over. "
               "It does not tell the life of anyone interviewed.\n" + "".join(f"Inspired by: {u}\n" for u in src)
               if src else "An original animated short story. This is a work of fiction; any resemblance to real people is coincidental.\n")
    body = ((f"{cq}\n\n" if cq else "") + f"{desc}\n\n"
            f"Tales of Mr Stickman — Simple lines. Complicated lives.\n"
            + fiction +
            f"Narration voice is synthetic (Kokoro TTS). Music and sound are original and generated for this channel.\n\n"
            + " ".join("#" + t.replace(" ", "") for t in tags[:5]))
    return dict(title=m["title"][:100], description=body[:4900], tags=tags[:15], pinned_comment=cq or None)


def build(story_path, out_dir, workers=None, log=print):
    t0 = time.time()
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    m = json.loads(Path(story_path).read_text())
    log(f"[{m['episode_id']}] {m['title']} — design {m['design']}")
    synth_lines(m, out_dir / ".voice_cache", log)
    dur = resolve_timing(m)
    extra = 0.0
    while dur < MIN_DUR + 5 and extra < 1.5:
        extra += 0.15
        dur = resolve_timing(m, extra)
    if not (MIN_DUR <= dur <= MAX_DUR):
        raise SystemExit(f"runtime {dur:.1f}s outside 2:00–2:59; revise the script")
    log(f"  runtime {dur:.1f}s ({int(dur // 60)}:{int(dur % 60):02d})")
    write_srt(m, out_dir / "captions.en.srt")
    mix_audio(m, out_dir / "audio.wav")
    log("  audio mixed")
    engine.render_video(m, out_dir / "audio.wav", out_dir / "episode.mp4", workers, log)
    thumbnails(m, out_dir)
    meta = metadata(m)
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    timed = {k: v for k, v in m.items()}
    (out_dir / "manifest.timed.json").write_text(json.dumps(timed, indent=1, default=str))
    (out_dir / "audio.wav").unlink(missing_ok=True)
    log(f"  built in {time.time() - t0:.0f}s")
    return out_dir


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else None)
