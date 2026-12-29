"""Showrunner + Story Editor and Writer.

* picks two distinct concepts per day (different theme, different ending type, low similarity to the
  last 60 days), assigns the day's locked designs in rotation, and keeps a QC-approved reserve.
* writer: the private story queue (Drive) and the in-repo sample bank need no model at all. Optionally a
  free-tier Gemini key can draft new manifests; output is schema-validated and similarity-checked, and any
  failure falls back to the reserve. No paid model API is required for daily production.
"""
import json
import re
from datetime import date
from pathlib import Path

import requests

from ..render.sets import LOCATIONS
from ..render.figure import POSES
from ..ops.qc import similarity

BANK = Path(__file__).parent / "bank"
RESERVE = Path(__file__).parent / "reserve"
DESIGNS = ["SPOT", "NIGHT", "RETRO"]
ACTIONS = set(POSES) | {"walk", "run", "talk", "cheer", "jump", "cry", "type", "write", "fall", "wave", "phone", "breathe"}
from .lint import ENDINGS, lint as story_lint  # noqa: E402  (6 endings incl. "open choice")
THEMES = ["Discipline vs Talent", "Obsession vs Motivation", "Friendship", "Relationships", "Work", "Setbacks", "Personal growth"]


def designs_for(day: date):
    i = day.toordinal() % 3
    return DESIGNS[i], DESIGNS[(i + 1) % 3]


def validate_manifest(m, library=()):
    errs = []
    for k in ("episode_id", "title", "design", "theme", "premise", "hook_question", "ending_type", "final_image", "synopsis", "characters", "scenes"):
        if not m.get(k):
            errs.append(f"missing {k}")
    if errs:
        return errs
    if "hero" not in m["characters"] or "scarf" not in m["characters"]["hero"].get("acc", []):
        errs.append("hero (Mr Stickman with orange scarf) must be in the cast")
    words = 0
    locs = set()
    for sc in m["scenes"]:
        if sc.get("location") not in LOCATIONS:
            errs.append(f"unknown location {sc.get('location')}")
        locs.add(sc.get("location"))
        for aid in (sc.get("cast") or {}):
            if aid not in m["characters"]:
                errs.append(f"scene {sc.get('id')}: unknown actor {aid}")
        for b in sc.get("beats", []):
            words += len(b.get("text", "").split())
            for aid, a in (b.get("actors") or {}).items():
                if aid not in m["characters"]:
                    errs.append(f"beat {b.get('id')}: unknown actor {aid}")
                if a.get("act") and a["act"] not in ACTIONS:
                    errs.append(f"beat {b.get('id')}: unknown action {a['act']}")
            spk = b.get("speaker", "narrator")
            if spk != "narrator" and spk not in m["characters"]:
                errs.append(f"beat {b.get('id')}: unknown speaker {spk}")
    if len(locs) < 2:
        errs.append("backgrounds must change with the story: use at least 2 locations")
    errs += story_lint(m, library)[0]
    if m["scenes"][0]["beats"][0].get("t0", 0) > 0:
        pass
    return errs


def load_bank(extra_dirs=()):
    out = []
    for d in (BANK, RESERVE, *extra_dirs):
        for p in sorted(Path(d).glob("*.json")):
            try:
                out.append(json.loads(p.read_text()))
            except Exception:
                continue
    return out


def keeps_design(m):
    """Borrowed Years episodes are staged for one design (card positions, sets), so the daily rotation leaves theirs alone."""
    return str(m.get("episode_id", "")).startswith("BY-")


def _same_look(a, b):
    return keeps_design(a) and keeps_design(b) and a["design"] == b["design"]


def assign_designs(chosen, day):
    """today's rotation for ordinary stories; staged ones keep their own, and the pair never shares a design."""
    rota = list(designs_for(day)) + [d for d in DESIGNS if d not in designs_for(day)]
    out = [m["design"] if keeps_design(m) else None for m in chosen]
    for i, d in enumerate(out):
        if d is None:
            out[i] = next(x for x in rota[i:] + rota[:i] if x not in out)
    return out


def pick_two(candidates, history, threshold=0.35):
    """Borrowed Years stories go first (owner's choice, 2026-12-29); within a series the library order holds."""
    candidates = sorted(candidates, key=lambda m: not keeps_design(m))
    used = {h["episode_id"] for h in history}
    recent_endings = [h.get("ending_type") for h in history[-3:]]
    fresh = []
    for m in candidates:
        if m["episode_id"] in used or validate_manifest(m):
            continue
        sim = max([similarity(m["premise"], h.get("premise", "")) for h in history] + [0])
        if sim > threshold:
            continue
        fresh.append(m)
    chosen = []
    for m in fresh:
        if any(m["theme"] == c["theme"] or m["ending_type"] == c["ending_type"] or _same_look(m, c) for c in chosen):
            continue
        if not chosen and m["ending_type"] in recent_endings[-1:]:
            continue
        chosen.append(m)
        if len(chosen) == 2:
            break
    for m in fresh:  # relax ending rule if needed
        if len(chosen) == 2:
            break
        if m not in chosen and all(m["theme"] != c["theme"] and not _same_look(m, c) for c in chosen):
            chosen.append(m)
    return chosen


WRITER_PROMPT = """You write episodes for the YouTube/Facebook channel "Tales of Mr Stickman" (tagline: Simple lines. Complicated lives.).
Write ONE original episode as JSON in the format of the EXAMPLE below (same keys; new content). The example shows the format, not a
structure to copy: do not reuse its plot shape, its lines or its names.
Length and pace (each episode runs under 3 minutes, a YouTube Short):
- 300-400 words of narration/dialogue in total, at most 32 beats, 6-9 scenes in at least 2 locations. Every line moves the story; no recap, no epilogue.
- Third-person narrator. Mr Stickman ("hero", acc ["scarf"]) is an ordinary person and the one who changes. He is not the wise teacher.
Story rules:
- Theme: {theme}. Ending type: {ending}. Must differ from these recent premises: {recent}.
- First beat: emotional curiosity in the first 3 seconds and one concrete question. Do NOT answer it in the next lines.
- Backstory at most 30% of the words. If you flash back, the line before the card promises why the past matters now.
  A flashback card is optional; telling the story in order is welcome.
- One hero object (field "hero_object") shown on screen in three states (e.g. whole -> torn -> taped). The final scene draws it.
- At the climax Mr Stickman makes the choice himself and pays a real price for it. No one else solves it for him, no coincidence.
- Ending: resolve the opening question, then stop on an image, a line of dialogue or an unmade choice. NEVER end with narration that
  states the moral or a "now he..." epilogue; the picture carries the meaning. With ending "open choice" stop just before he decides.
- "closing_question": one honest question (under 110 characters, ends with "?") the viewer keeps thinking about: who was right,
  what is yours, or what happens next. No engagement bait ("type 1", "like if", "tag someone").
- Readable with sound off: at least 8 on-screen items (show / card / labels); show any note, sign or line the narration mentions.
- Do not use these character names: {names}. Do not end on a line close to: {closings}. Never use the phrase "Which brings us back".
- Cast: "hero" plus up to 3 more characters with acc from: hair, ponytail, cap, beanie, bow, glasses, tie, headband.
- Locations from: {locations}. time: dawn|day|dusk|night. weather: clear|rain|snow|fog. mood: neutral|hopeful|tense|sad|warm|joy|quiet|grief|hope|triumph.
- actor fields: x (60-1020), to (walk target), move (walk|run), act (one of {actions}), face (1|-1), expr (normal|happy|sad|wide|closed|angry), prop (phone|book|letter|paper|mic|trophy|cup|flower|ball|guitar|pen|bag|umbrella|medal|ticket|box|stopwatch|brush|kite|notebook|watch|cake|null).
- show kinds: note{{lines,hot}}, popup{{lines,hot}}, text{{text,size,hot}}, heart{{broken}}, bubble{{text}}. Optional: card (big state text like "DAY 71"), bar (0-1), sfx list from thud|chime|ding|buzz|whoosh|paper|heartbeat|door|applause|crack|pop|train, fx (shake|rays), cones [{{x,color:red|gold|white}}] on scenes.
- Return ONLY the JSON. episode_id "{episode_id}", design "{design}", speed 1.08.
EXAMPLE:
{example}
"""


def _gemini_call(api_key, model, prompt, timeout):
    gen = {"responseMimeType": "application/json", "temperature": 1.0}
    if model.startswith("gemini-3"):
        gen["thinkingConfig"] = {"thinkingLevel": "low"}  # long JSON answers; keep thinking short so it fits the timeout
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    hdr = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    try:
        r = requests.post(url, headers=hdr, json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen}, timeout=timeout)
        if r.status_code == 400 and "thinkingConfig" in gen:
            gen.pop("thinkingConfig")
            r = requests.post(url, headers=hdr, json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen}, timeout=timeout)
    except requests.exceptions.Timeout:
        raise ModelMissing(f"{model}: timed out after {timeout}s")
    if r.status_code == 429:
        raise QuotaError(f"{model}: free-tier quota exhausted")
    if r.status_code == 404:
        raise ModelMissing(model)
    if not r.ok:
        try:
            msg = r.json().get("error", {}).get("message", "")
        except ValueError:
            msg = r.text
        raise ModelMissing(f"{model}: HTTP {r.status_code}: {msg[:220]}")
    txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(re.sub(r"^```(json)?|```$", "", txt.strip()))


class QuotaError(RuntimeError):
    pass


class ModelMissing(RuntimeError):
    pass


def gemini_write(api_key, model, theme, ending, recent, episode_id, design, example, timeout=300, library=()):
    """one episode from the free Gemini tier. model may be a list (tried in order when a model is missing or
    out of quota). One repair round feeds validation errors back. Raises if nothing valid comes back."""
    models = [model] if isinstance(model, str) else list(model)
    names, closings = ledger(library)
    prompt = WRITER_PROMPT.format(theme=theme, ending=ending, recent="; ".join(recent[-12:]) or "none", locations=", ".join(sorted(LOCATIONS)),
                                  names=", ".join(names) or "none", closings=" | ".join(closings[-20:]) or "none",
                                  actions=", ".join(sorted(ACTIONS)), episode_id=episode_id, design=design, example=json.dumps(example)[:24000])
    last = None
    for mdl in models:
        try:
            m = _gemini_call(api_key, mdl, prompt, timeout)
            m["episode_id"], m["design"] = episode_id, design
            errs = validate_manifest(m, library)
            if errs:
                fix = prompt + "\n\nYOUR PREVIOUS ANSWER HAD THESE PROBLEMS, FIX THEM AND RETURN THE FULL JSON AGAIN:\n- " + "\n- ".join(errs[:8]) + \
                    "\nPREVIOUS ANSWER:\n" + json.dumps(m)[:20000]
                m = _gemini_call(api_key, mdl, fix, timeout)
                m["episode_id"], m["design"] = episode_id, design
                errs = validate_manifest(m, library)
            if errs:
                raise ValueError("; ".join(errs[:6]))
            m.setdefault("narrator_voice", "bm_george")
            m.setdefault("speed", 1.08)
            m["writer"] = {"provider": "gemini", "model": mdl}
            return m
        except (QuotaError, ModelMissing) as e:
            last = e
            print(f"writer: {e}; trying the next model", flush=True)
            continue
    raise last or RuntimeError("no Gemini model available")


def ledger(library):
    """names and closing lines already used in the library, so new stories don't repeat them."""
    from .lint import GENERIC_NAMES
    names, closings = set(), []
    for o in library:
        for k, c in o.get("characters", {}).items():
            n = c.get("name", "")
            if k != "hero" and n and n.lower() not in GENERIC_NAMES:
                names.add(n)
        spoken = [b["text"] for sc in o.get("scenes", []) for b in sc.get("beats", []) if b.get("text")]
        if spoken:
            closings.append(spoken[-1])
    return sorted(names), closings


def pick_example(library, n=0):
    """rotate the format example through stories that pass the current rules, so the writer doesn't clone one plot shape."""
    good = [m for m in library if not story_lint(m)[0]]
    return good[n % len(good)] if good else None


def unused_stock(candidates, history, threshold=0.35):
    """stories that pick_two could still use: not aired, valid, and original against the history window."""
    used = {h["episode_id"] for h in history}
    out = []
    for m in candidates:
        if m["episode_id"] in used or validate_manifest(m):
            continue
        if max([similarity(m["premise"], h.get("premise", "")) for h in history] + [0]) > threshold:
            continue
        out.append(m)
    return out


def next_episode_number(candidates, history):
    nums = []
    for e in [m["episode_id"] for m in candidates] + [h.get("episode_id", "") for h in history]:
        mm = re.match(r"^TMS-(\d{4})$", e or "")
        if mm:
            nums.append(int(mm.group(1)))
    return max(nums + [0]) + 1


def restock_targets(stock, n):
    """(theme, ending) pairs for n new stories, favouring themes and endings that are scarce in the stock."""
    from collections import Counter
    tc = Counter(m["theme"] for m in stock)
    ec = Counter(m["ending_type"] for m in stock)
    out = []
    for _ in range(n):
        t = min(THEMES, key=lambda x: (tc[x], THEMES.index(x)))
        e = min(ENDINGS, key=lambda x: (ec[x], ENDINGS.index(x)))
        tc[t] += 1; ec[e] += 1
        out.append((t, e))
    return out
