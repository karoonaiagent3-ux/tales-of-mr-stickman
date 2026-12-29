"""Editorial + technical QC and package sealing."""
import hashlib
import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

SAFE = dict(top=220, bottom=1520, left=60, right=960)  # keep text clear of platform UI overlays (right rail, bottom bar)
BRAND_WORDS = {"stickman", "juno", "leo", "okafor", "noodles", "app", "emojis", "ok", "screenshot", "conservatory", "ballade"}


def ffprobe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def loudness(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "ebur128=framelog=quiet", "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    return float(m[-1]) if m else None


def black_or_silent(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "silencedetect=n=-50dB:d=6", "-vf", "blackdetect=d=3:pix_th=0.02", "-f", "null", "-"],
                       capture_output=True, text=True)
    return {"long_silences": len(re.findall("silence_start", r.stderr)), "black_segments": len(re.findall("black_start", r.stderr))}


def spelling(texts):
    try:
        from spellchecker import SpellChecker
    except ImportError:
        return {"checked": False, "unknown": []}
    sp = SpellChecker()
    words = set()
    for t in texts:
        for w in re.findall(r"[A-Za-z][A-Za-z']+", t):
            w2 = w.lower().strip("'")
            if w2.endswith("'s"):
                w2 = w2[:-2]
            if w2 not in BRAND_WORDS and not w[0].isupper():
                words.add(w2)
    unknown = sorted(sp.unknown(words))
    return {"checked": True, "unknown": unknown}


def shingles(text, k=3):
    w = re.findall(r"[a-z']+", text.lower())
    return {" ".join(w[i:i + k]) for i in range(max(0, len(w) - k + 1))}


def similarity(a, b):
    A, B = shingles(a), shingles(b)
    if not A or not B:
        return 0.0
    return len(A & B) / len(A | B)


def originality(manifest, history):
    """compare premise/opening/ending against the last 60 days."""
    pre = manifest.get("premise", "") + " " + manifest.get("hook_question", "")
    opening = " ".join(b.get("text", "") for b in manifest["scenes"][0]["beats"][:3])
    worst = 0.0
    hit = None
    for h in history:
        s = max(similarity(pre, h.get("premise", "")), similarity(opening, h.get("opening", "")))
        if s > worst:
            worst, hit = s, h.get("episode_id")
    recent_endings = [h.get("ending_type") for h in history[-4:]]
    return {"max_similarity": round(worst, 3), "closest": hit, "ending_repeat": manifest.get("ending_type") in recent_endings[-1:]}


def phone_preview(episode_mp4, out_png, t=2.0):
    """simulated phone: opening frame inside a device frame with platform UI zones shaded."""
    frame = Path(out_png).with_suffix(".frame.png")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(episode_mp4), "-frames:v", "1", str(frame)], check=True)
    im = Image.open(frame).convert("RGB")
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rectangle([0, SAFE["bottom"], im.width, im.height], fill=(255, 0, 0, 60))
    d.rectangle([SAFE["right"], 900, im.width, im.height], fill=(255, 0, 0, 60))
    d.rectangle([0, 0, im.width, SAFE["top"] - 100], fill=(255, 0, 0, 40))
    im = Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB").resize((360, 640))
    dev = Image.new("RGB", (400, 720), (20, 20, 24))
    dev.paste(im, (20, 40))
    dev.save(out_png)
    frame.unlink()
    return out_png


def caption_safety(manifest):
    """captions/cards are drawn at fixed design positions; verify they sit inside the safe area."""
    from ..render.engine import CAP_Y, render_caption_img
    from ..render.style import DESIGNS
    d = manifest["design"]
    y = CAP_Y[d]
    D = DESIGNS[d] if isinstance(DESIGNS, dict) else [x for x in DESIGNS if x.name == d][0]
    issues = []
    if d == "RETRO":  # centred band: measure the tallest caption this design allows
        h = render_caption_img(["X"] * D.caption_lines, D, None, 40).height
        top, bottom = y - h // 2, y + h - h // 2
    else:
        top, bottom = y - 60, y + 140
    if not (SAFE["top"] <= top and bottom <= SAFE["bottom"]):
        issues.append(f"caption band at y={y} outside safe area")
    return issues


def run_qc(pkg_dir, history, settings):
    pkg = Path(pkg_dir)
    m = json.loads((pkg / "manifest.timed.json").read_text())
    mp4 = pkg / "episode.mp4"
    res = {"episode_id": m["episode_id"], "checks": {}, "fail": []}
    pr = ffprobe(mp4)
    v = next(s for s in pr["streams"] if s["codec_type"] == "video")
    a = next((s for s in pr["streams"] if s["codec_type"] == "audio"), None)
    dur = float(pr["format"]["duration"])
    fps = eval(v["r_frame_rate"])
    vs = settings["video"]
    c = res["checks"]
    c["duration_s"] = round(dur, 2)
    c["video"] = f"{v['codec_name']} {v['width']}x{v['height']} {fps:.2f}fps {v.get('pix_fmt')}"
    c["audio"] = f"{a['codec_name']} {a.get('sample_rate')}Hz {a.get('channels')}ch" if a else None
    if not (vs["min_seconds"] <= dur <= vs["max_seconds"]):
        res["fail"].append(f"runtime {dur:.1f}s not within {vs['min_seconds']}-{vs['max_seconds']}s")
    if v["codec_name"] != "h264" or v["width"] != 1080 or v["height"] != 1920 or abs(fps - 30) > 0.01:
        res["fail"].append("video format must be H.264 1080x1920 30fps")
    if not a or a["codec_name"] != "aac":
        res["fail"].append("audio must be AAC")
    lufs = loudness(mp4)
    c["loudness_lufs"] = lufs
    if lufs is None or not (-18 <= lufs <= -11):
        res["fail"].append(f"loudness {lufs} LUFS outside -18..-11")
    bs = black_or_silent(mp4)
    c.update(bs)
    if bs["black_segments"]:
        res["fail"].append("black segment longer than 3 s")
    srt = (pkg / "captions.en.srt").read_text()
    c["srt_cues"] = srt.count("-->")
    if c["srt_cues"] < 20:
        res["fail"].append("too few caption cues")
    texts = [b.get("text", "") for sc in m["scenes"] for b in sc["beats"]] + [m["title"], m.get("synopsis", "")]
    sp = spelling(texts)
    c["spelling_unknown"] = sp["unknown"]
    if len(sp["unknown"]) > 3:
        res["fail"].append(f"possible misspellings: {sp['unknown'][:8]}")
    orig = originality(m, history)
    c["originality"] = orig
    if orig["max_similarity"] > settings["writer"]["similarity_threshold"]:
        res["fail"].append(f"too similar to {orig['closest']} ({orig['max_similarity']})")
    # story structure: hook in first 8 s, payoff present, ending declared
    first = m["scenes"][0]["beats"][0]
    c["hook_first_line_s"] = round(first["t0"], 2)
    if first["t0"] > 1.0 or not first.get("text"):
        res["fail"].append("no spoken/visual hook in the first second")
    hook_window = [b for b in m["scenes"][0]["beats"] if b["t0"] < 8.0]
    if not any(b.get("show") or b.get("fx") or b.get("sfx") for b in hook_window) and len(hook_window) < 2:
        res["fail"].append("opening has no visual event in the first 8 s")
    for k in ("hook_question", "ending_type", "final_image", "closing_question"):
        if not m.get(k):
            res["fail"].append(f"manifest missing {k}")
    # editorial rules from the 2026-12-18 story review (no moral narration, backstory share, sound-off items, ...)
    from ..story.lint import lint
    story_errs, _ = lint(m)
    c["story_lint"] = story_errs
    res["fail"] += [f"story: {e}" for e in story_errs if not e.startswith("estimated runtime")]
    if m.get("design") not in settings["designs"]:
        res["fail"].append("design is not one of the 3 locked designs")
    res["fail"] += caption_safety(m)
    # asset rights: everything is generated in-repo; fonts are OFL; voice Kokoro (Apache-2.0)
    c["asset_provenance"] = {"visuals": "procedural (this repo)", "music_sfx": "procedural (this repo)", "voice": "Kokoro-82M Apache-2.0",
                             "fonts": "Poppins/Space Mono/Kanit SIL OFL 1.1"}
    phone_preview(mp4, pkg / "phone_preview.png")
    res["pass"] = not res["fail"]
    (pkg / "qc.json").write_text(json.dumps(res, indent=1))
    return res


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for c in iter(lambda: fh.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def seal(pkg_dir, meta_version=1):
    pkg = Path(pkg_dir)
    m = json.loads((pkg / "manifest.timed.json").read_text())
    meta = json.loads((pkg / "metadata.json").read_text())
    seal = {"package_id": f"{m['episode_id']}-v{meta_version}", "episode_id": m["episode_id"], "sha256": sha256(pkg / "episode.mp4"),
            "meta_version": meta_version, "metadata_sha256": hashlib.sha256(json.dumps(meta, sort_keys=True).encode()).hexdigest(),
            "duration": m["timing"]["duration"]}
    (pkg / "seal.json").write_text(json.dumps(seal, indent=1))
    return seal
