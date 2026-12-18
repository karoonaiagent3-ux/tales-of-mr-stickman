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
ENDINGS = ["reversal", "reconciliation", "quiet loss", "second chance", "bittersweet realization"]
THEMES = ["Discipline vs Talent", "Obsession vs Motivation", "Friendship", "Relationships", "Work", "Setbacks", "Personal growth"]


def designs_for(day: date):
    i = day.toordinal() % 3
    return DESIGNS[i], DESIGNS[(i + 1) % 3]


def validate_manifest(m):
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
    if not 620 <= words <= 1050:
        errs.append(f"script has {words} words; needs ~650-1000 for a 4-7 minute episode")
    if len(locs) < 4:
        errs.append("backgrounds must change with the story: use at least 4 locations")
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


def pick_two(candidates, history, threshold=0.35):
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
        if any(m["theme"] == c["theme"] or m["ending_type"] == c["ending_type"] for c in chosen):
            continue
        if not chosen and m["ending_type"] in recent_endings[-1:]:
            continue
        chosen.append(m)
        if len(chosen) == 2:
            break
    for m in fresh:  # relax ending rule if needed
        if len(chosen) == 2:
            break
        if m not in chosen and all(m["theme"] != c["theme"] for c in chosen):
            chosen.append(m)
    return chosen


WRITER_PROMPT = """You write episodes for the YouTube/Facebook channel "Tales of Mr Stickman" (tagline: Simple lines. Complicated lives.).
Write ONE original episode as JSON exactly in the format of the EXAMPLE below (same keys; new content).
Rules:
- Natural, accessible English for a worldwide audience. 700-900 words of narration/dialogue in total (4-7 minutes).
- Theme: {theme}. Ending type: {ending}. Must differ from these recent premises: {recent}.
- First beat: emotional curiosity in the first 3-8 seconds (someone struggling alone, a friendship breaking down, or a decision with an immediate consequence) and one concrete question.
- Within 30 seconds: what the character wants, what they could lose, who else is affected.
- Middle: 2-3 escalating turns shown through behaviour and consequences, smaller payoffs, readable with sound off (use "show", "card", "labels").
- Ending: resolve the opening question, earned by what the character did; end on a memorable image or short line. Never declare a winner in narration.
- Cast must include "hero" (Mr Stickman, acc ["scarf"]). Up to 4 more characters with acc from: hair, ponytail, cap, beanie, bow, glasses, tie, headband.
- Backgrounds must change with the story: 9-14 scenes, at least 5 different locations from: {locations}. time: dawn|day|dusk|night. weather: clear|rain|snow|fog. mood: neutral|hopeful|tense|sad|warm|joy|quiet|grief|hope|triumph.
- actor fields: x (60-1020), to (walk target), move (walk|run), act (one of {actions}), face (1|-1), expr (normal|happy|sad|wide|closed|angry), prop (phone|book|letter|paper|mic|trophy|cup|flower|ball|guitar|pen|bag|umbrella|medal|ticket|box|stopwatch|brush|null).
- show kinds: note{{lines,hot}}, popup{{lines,hot}}, text{{text,size,hot}}, heart{{broken}}, bubble{{text}}. Optional: card (big state text like "DAY 71"), bar (0-1), sfx list from thud|chime|ding|buzz|whoosh|paper|heartbeat|door|applause|crack|pop|train, fx (shake|rays), cones [{{x,color:red|gold|white}}] on scenes.
- Return ONLY the JSON. episode_id "{episode_id}", design "{design}".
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


def gemini_write(api_key, model, theme, ending, recent, episode_id, design, example, timeout=300):
    """one episode from the free Gemini tier. model may be a list (tried in order when a model is missing or
    out of quota). One repair round feeds validation errors back. Raises if nothing valid comes back."""
    models = [model] if isinstance(model, str) else list(model)
    prompt = WRITER_PROMPT.format(theme=theme, ending=ending, recent="; ".join(recent[-12:]) or "none", locations=", ".join(sorted(LOCATIONS)),
                                  actions=", ".join(sorted(ACTIONS)), episode_id=episode_id, design=design, example=json.dumps(example)[:24000])
    last = None
    for mdl in models:
        try:
            m = _gemini_call(api_key, mdl, prompt, timeout)
            m["episode_id"], m["design"] = episode_id, design
            errs = validate_manifest(m)
            if errs:
                fix = prompt + "\n\nYOUR PREVIOUS ANSWER HAD THESE PROBLEMS, FIX THEM AND RETURN THE FULL JSON AGAIN:\n- " + "\n- ".join(errs[:8]) + \
                    "\nPREVIOUS ANSWER:\n" + json.dumps(m)[:20000]
                m = _gemini_call(api_key, mdl, fix, timeout)
                m["episode_id"], m["design"] = episode_id, design
                errs = validate_manifest(m)
            if errs:
                raise ValueError("; ".join(errs[:6]))
            m.setdefault("narrator_voice", "bm_george")
            m.setdefault("speed", 0.95)
            m["writer"] = {"provider": "gemini", "model": mdl}
            return m
        except (QuotaError, ModelMissing) as e:
            last = e
            print(f"writer: {e}; trying the next model", flush=True)
            continue
    raise last or RuntimeError("no Gemini model available")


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
