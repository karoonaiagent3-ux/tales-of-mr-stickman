"""Story lint: the editorial rules the team agreed on 2026-12-18 (story-library review), as checks.

    python -m stickman.story.lint stickman/story/reserve/*.stk     # or *.json

Rules (errors block a story from production; warnings are printed only):
- short and brisk: 240-400 spoken words, at most 34 beats, estimated runtime under YouTube's 3-minute Shorts limit
- backstory at most 35% of the words, and a promise line before the first flashback card
- end on an image, a line of dialogue or a choice; never on narration that states the moral
- leave one honest question: closing_question (shown on the end card, pinned, first line of the description)
- the final scene shows its final image on screen (a show item or a hand prop)
- readable with sound off: at least 8 on-screen items (show / card / labels)
- the hero chooses: third-person narrator, Mr Stickman is the one who changes
- no names, closing lines or devices reused across the library
"""
import json
import re
import sys
from pathlib import Path

WPS = 3.0                  # Kokoro words/second of trimmed speech at speed 1.08 (measured 3.09 on TMS-0001; 2.83 at 0.95)
LEAD, PAUSE, MIN_BEAT, END_CARD = 0.25, 0.5, 2.2, 5.0
MAX_RUNTIME = 172.0        # leaves margin under 179 s (build.MAX_DUR) for voice-speed variance
WORDS = (240, 400)      # the owner is happy with shorter episodes (2026-12-29)
MAX_BEATS = 34
BACKSTORY_MAX = 0.35
ENDINGS = ["reversal", "reconciliation", "quiet loss", "second chance", "bittersweet realization", "open choice"]
PROPS = {"phone", "book", "letter", "paper", "mic", "trophy", "cup", "flower", "ball", "guitar", "pen", "bag", "umbrella", "medal",
         "ticket", "box", "stopwatch", "brush", "kite", "notebook", "watch", "cake", "broom", "broom_jab", "broom_cane", "broom_sock", "pot", "camera", "frame", "photo", None}
BAIT = re.compile(r"\b(type \d|like if|tag (someone|a friend)|comment below|subscribe|smash|share if)\b", re.I)
MORAL = re.compile(r"\b(learn(ed|s)? that|the lesson|that's the thing|the thing about|sometimes the|some \w+ don't|the (best|hardest|bravest) \w+ (is|are)|"
                   r"(is|was) not the same as|isn't the same as|never really (about|for)|was never about|now he|these days|he finally understood|"
                   r"(he|she) realized that)\b", re.I)
BANNED = ["which brings us back", "some friendships don't end", "nobody told him", "it felt like nothing at all"]
FLASH_START = re.compile(r"EARLIER|\bAGO\b|^WHEN\b|\bBEFORE\b|YEARS? OLD|AGE \d", re.I)
FLASH_END = re.compile(r"\b(NOW|TODAY|TONIGHT|PRESENT)\b", re.I)
GENERIC_NAMES = {"mr stickman", "guest", "judge", "mom", "dad", "nurse", "doctor", "coach", "boss", "teacher", "manager", "crowd", "kid",
                 "child", "stranger", "officer", "host", "clerk", "waiter", "driver", "student", "fan", "man", "woman", "girl", "boy", "baby", "grandma", "grandpa"}
FIRST_PERSON = re.compile(r"(^|[^\w'])(I|I'm|I'd|I've|I'll|me|my|mine|myself)(?=[^\w']|$)")


def load(p):
    p = Path(p)
    if p.suffix == ".stk":
        from .dsl import parse
        return parse(p.read_text())
    return json.loads(p.read_text())


def beats(m):
    return [b for sc in m["scenes"] for b in sc["beats"]]


def words(text):
    return len(text.split())


def estimate_runtime(m):
    t = 0.0
    for b in beats(m):
        if b.get("text"):
            t += max(MIN_BEAT, LEAD + words(b["text"]) / WPS + b.get("pause", PAUSE), b.get("min", 0))
        else:
            t += b.get("hold", 2.0)
    return t + END_CARD


def _scene_cards(sc):
    out = [sc.get("card") or ""]
    out += [b.get("card") or "" for b in sc["beats"][:1]]
    return " ".join(str(c).replace("_", " ") for c in out)


def backstory_share(m):
    total, flash, inside, first_flash_scene = 0, 0, False, None
    explicit = any("when" in sc for sc in m["scenes"])  # scene option when=past marks backstory scenes exactly
    for i, sc in enumerate(m["scenes"]):
        cards = _scene_cards(sc)
        if explicit:
            inside = str(sc.get("when", "")).lower() == "past"
            if inside and first_flash_scene is None:
                first_flash_scene = i
        elif i > 0 and FLASH_START.search(cards):
            inside = True
            first_flash_scene = first_flash_scene if first_flash_scene is not None else i
        elif FLASH_END.search(cards) or any(k in (b.get("text") or "").lower() for b in sc["beats"] for k in ("back to", "brings us back")):
            inside = False
        w = sum(words(b.get("text", "")) for b in sc["beats"])
        total += w
        if inside:
            flash += w
    return (flash / total if total else 0.0), first_flash_scene


def lint(m, library=()):
    """returns (errors, warnings). library: other manifests, for the cross-story ledger."""
    E, Wn = [], []
    bs = beats(m)
    spoken = [b for b in bs if b.get("text")]
    nw = sum(words(b["text"]) for b in spoken)
    if not WORDS[0] <= nw <= WORDS[1]:
        E.append(f"{nw} spoken words; keep it {WORDS[0]}-{WORDS[1]} so the episode stays under 3 minutes")
    if len(bs) > MAX_BEATS:
        E.append(f"{len(bs)} beats; at most {MAX_BEATS}")
    rt = estimate_runtime(m)
    if rt > MAX_RUNTIME:
        E.append(f"estimated runtime {rt:.0f}s; must be under {MAX_RUNTIME:.0f}s (YouTube Shorts limit is 3:00)")
    if m.get("ending_type") not in ENDINGS:
        E.append(f"ending_type {m.get('ending_type')!r} not one of {ENDINGS}")
    cq = (m.get("closing_question") or "").strip()
    if not cq:
        E.append("missing closing_question (one honest question the viewer keeps thinking about)")
    else:
        if not cq.endswith("?"):
            E.append("closing_question must end with '?'")
        if len(cq) > 110:
            E.append(f"closing_question is {len(cq)} characters; keep it under 110 so it fits the end card")
        if BAIT.search(cq):
            E.append("closing_question reads as engagement bait")
    share, first_flash = backstory_share(m)
    if share > BACKSTORY_MAX:
        E.append(f"backstory is {share:.0%} of the words; at most {BACKSTORY_MAX:.0%}")
    # ending: the last three spoken lines must not state the moral in narration
    for b in spoken[-3:]:
        if b.get("speaker", "narrator") == "narrator" and MORAL.search(b["text"]):
            E.append(f"beat {b['id']}: closing narration states the moral ({MORAL.search(b['text']).group(0)!r}); end on an image, dialogue or a choice")
    full = " ".join(b["text"] for b in spoken).lower()
    for ph in BANNED:
        if ph in full:
            E.append(f"uses a phrase already worn out in the library: {ph!r}")
    # narrator POV: third person
    for b in spoken:
        if b.get("speaker", "narrator") == "narrator":
            outside_quotes = re.sub(r"[\"“][^\"”]*[\"”]", "", b["text"])
            if FIRST_PERSON.search(outside_quotes):
                E.append(f"beat {b['id']}: narrator speaks in the first person; the channel narrates Mr Stickman in the third person")
                break
    # sound-off readability
    onscreen = sum(len(b.get("show", [])) + (1 if b.get("card") else 0) + len(b.get("labels", {})) for b in bs) + sum(1 for sc in m["scenes"] if sc.get("card"))
    if onscreen < 8:
        E.append(f"only {onscreen} on-screen items (show/card/labels); at least 8 so the story reads with sound off")
    run = best = 0
    for b in bs:
        run = run + 1 if (b.get("speaker") and not b.get("show") and not b.get("card")) else 0
        best = max(best, run)
    if best > 3:
        Wn.append(f"{best} talking beats in a row with nothing new on screen")
    last = m["scenes"][-1]
    if not any(b.get("show") or any((a or {}).get("prop") for a in (b.get("actors") or {}).values()) for b in last["beats"]) \
            and not any((a or {}).get("p") or (a or {}).get("prop") for a in (last.get("cast") or {}).values()):
        E.append("final scene draws nothing of the final image; show it (a show item or a hand prop)")
    # props
    for sc in m["scenes"]:
        for a in list((sc.get("cast") or {}).values()) + [x for b in sc["beats"] for x in (b.get("actors") or {}).values()]:
            p = (a or {}).get("prop", (a or {}).get("p", None))
            if p not in PROPS:
                E.append(f"scene {sc['id']}: unknown prop {p!r}")
    # ledger: names, closing lines
    mine = {c.get("name", "").lower() for k, c in m["characters"].items() if k != "hero"} - GENERIC_NAMES
    last_line = (spoken[-1]["text"].lower() if spoken else "")
    for o in library:
        if o.get("episode_id") == m.get("episode_id"):
            continue
        theirs = {c.get("name", "").lower() for k, c in o.get("characters", {}).items() if k != "hero"} - GENERIC_NAMES
        clash = sorted(mine & theirs)
        if clash:
            E.append(f"character name(s) {clash} already used in {o.get('episode_id')}")
        osp = [b for b in beats(o) if b.get("text")]
        if osp and last_line and _sim(last_line, osp[-1]["text"].lower()) > 0.4:
            E.append(f"closing line too close to {o.get('episode_id')}'s")
    if first_flash is not None:
        prev = m["scenes"][first_flash - 1]["beats"]
        if prev and prev[-1].get("speaker"):
            Wn.append("the line before the first flashback should be a narrator promise (why the past matters now)")
    return E, Wn


def _sim(a, b):
    A = set(re.findall(r"[a-z']+", a)); B = set(re.findall(r"[a-z']+", b))
    return len(A & B) / max(1, len(A | B))


def main(paths):
    ms = {p: load(p) for p in paths}
    lib = list(ms.values())
    bad = 0
    for p, m in ms.items():
        E, Wn = lint(m, lib)
        share, _ = backstory_share(m)
        nw = sum(words(b["text"]) for b in beats(m) if b.get("text"))
        print(f"{'FAIL' if E else 'ok  '} {m.get('episode_id')} {nw}w {len(beats(m))}b ~{estimate_runtime(m):.0f}s backstory {share:.0%}  {Path(p).name}")
        for e in E:
            print("   E:", e)
        for w in Wn:
            print("   w:", w)
        bad += bool(E)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
