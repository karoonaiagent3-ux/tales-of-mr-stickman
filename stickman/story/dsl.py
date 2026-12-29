"""Compact authoring format for episode manifests (.stk) -> JSON manifest.

@ep TMS-0003 | Title | DESIGN | Theme | ending type
premise: ...        hook: ...        final: ...        synopsis: ...
closing: one honest question for the end card / pinned comment      object: the hero object (shown in 3 states)
tags: a, b, c       thumb: b03 | LINE ONE|LINE TWO      narrator: bm_george
cast <id>: Name; acc=scarf,cap; tint=r,g,b; hair=r,g,b; cap=r,g,b; voice=am_michael
# <id> <location> <time> <weather> <mood> | opt=val opt=val | <actor> k=v ...; <actor> k=v ...
    scene opts: cones=red@700,gold@300  rays=760,900  seed=N  board=TEXT_WITH_UNDERSCORES  sign=..  piano=470  card=..  train=0  clock=6
    actor keys: x to act f(face) e(expr) p(prop) s(scale) move y hide delay
<beat-id> [actor k=v ...] [..] (sfx a,b) (fx shake) (pause 1.0) {card TEXT|bar=0.4} {lab actor=TEXT} {note x=540 y=760 hot=1: l1 / l2}
          {popup hot=2: l1 / l2} {text size=96 y=760 hot: TEXT} {bubble x=540 y=820: TEXT} {heart broken} @speaker Text with ~key words~.
"""
import json
import re
import sys
from pathlib import Path

AK = {"f": "face", "e": "expr", "p": "prop", "s": "scale"}
NUM = re.compile(r"^-?\d+(\.\d+)?$")


def _val(v):
    if NUM.match(v):
        return float(v) if "." in v else int(v)
    if v in ("null", "none"):
        return None
    if v in ("true", "false"):
        return v == "true"
    return v


def _kv(tokens):
    d = {}
    for t in tokens:
        if "=" in t:
            k, v = t.split("=", 1)
            d[AK.get(k, k)] = _val(v)
        else:
            d[t] = True
    return d


def _actor(spec):
    parts = spec.split()
    return parts[0], _kv(parts[1:])


def parse(text):
    m = {"scenes": [], "characters": {}}
    sc = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("@ep "):
            f = [x.strip() for x in line[4:].split("|")]
            m.update(episode_id=f[0], title=f[1], design=f[2], theme=f[3], ending_type=f[4])
            continue
        mm = re.match(r"^(premise|hook|final|synopsis|tags|thumb|narrator|closing|object|inspired):\s*(.*)$", line)
        if mm and sc is None:
            k, v = mm.groups()
            if k == "tags":
                m["tags"] = [t.strip() for t in v.split(",")]
            elif k == "thumb":
                b, t = v.split("|", 1)
                m["thumbnail"] = {"beat": b.strip(), "text": t.strip()}
            elif k == "inspired":  # source links, comma separated; shown in the description, credited on the end card
                m["inspired_by"] = [u.strip() for u in v.split(",") if u.strip()]
            elif k == "narrator":
                m["narrator_voice"] = v
            else:
                m[{"hook": "hook_question", "final": "final_image", "closing": "closing_question", "object": "hero_object"}.get(k, k)] = v
            continue
        if line.startswith("cast "):
            cid, rest = line[5:].split(":", 1)
            parts = [p.strip() for p in rest.split(";")]
            c = {"name": parts[0]}
            for p in parts[1:]:
                k, v = p.split("=", 1)
                if k == "acc":
                    c["acc"] = [a.strip() for a in v.split(",")]
                elif k in ("tint", "hair", "cap", "cloth", "skin"):
                    c[k] = [int(x) for x in v.split(",")]
                else:
                    c[k] = v
            m["characters"][cid.strip()] = c
            continue
        if line.startswith("# "):
            segs = [s.strip() for s in line[2:].split("|")]
            h = segs[0].split()
            sc = {"id": h[0], "location": h[1], "time": h[2], "weather": h[3], "mood": h[4], "cast": {}, "beats": []}
            for s in segs[1:]:
                if not s:
                    continue
                if "=" in s.split()[0] and not s.split()[0].startswith(tuple(m["characters"])):
                    for t in s.split():
                        k, v = t.split("=", 1)
                        if k == "cones":
                            sc["cones"] = [{"color": c.split("@")[0], "x": int(c.split("@")[1])} for c in v.split(",")]
                        elif k == "rays":
                            sc["rays_at"] = [int(x) for x in v.split(",")]
                        elif k == "piano":
                            sc["piano"], sc["piano_x"] = True, int(v)
                        elif k == "things":  # rug@540@830,pot@300@830@0.8,counter@540@1290@front
                            for spec in v.split(","):
                                nm, *xs = spec.split("@")
                                it = {"kind": "thing", "name": nm}
                                nums = [q for q in xs if NUM.match(q)]
                                it.update(zip(("x", "y", "s"), (float(q) for q in nums)))
                                it.update({q: True for q in xs if not NUM.match(q)})
                                sc.setdefault("things", []).append(it)
                        elif k == "train":
                            sc["train"] = v not in ("0", "false")
                        else:
                            sc[k] = _val(v.replace("_", " ")) if isinstance(_val(v), str) else _val(v)
                else:
                    for a in s.split(";"):
                        if a.strip():
                            aid, d = _actor(a.strip())
                            sc["cast"][aid] = d
            m["scenes"].append(sc)
            continue
        # beat
        bid, rest = line.split(None, 1)
        b = {"id": bid}
        while True:
            rest = rest.lstrip()
            if rest.startswith("["):
                end = rest.index("]")
                for spec in rest[1:end].split(";"):  # [a k=v; b k=v] sets several actors
                    if spec.strip():
                        aid, d = _actor(spec.strip())
                        b.setdefault("actors", {}).setdefault(aid, {}).update(d)
                rest = rest[end + 1:]
            elif rest.startswith("("):
                end = rest.index(")")
                k, _, v = rest[1:end].partition(" ")
                if k == "sfx":
                    b["sfx"] = [s.strip() for s in v.split(",")]
                elif k == "fx":
                    b["fx"] = v.strip()
                elif k in ("pause", "hold", "min"):
                    b[k] = float(v)
                elif k == "nocap":
                    b["no_caption"] = True
                rest = rest[end + 1:]
            elif rest.startswith("{"):
                end = rest.index("}")
                body = rest[1:end]
                kind, _, arg = body.partition(" ")
                if kind == "card":
                    t, *opts = arg.split("|")
                    b["card"] = t.strip()
                    for o in opts:
                        k, v = o.split("=")
                        b[k.strip()] = float(v)
                elif kind == "lab":
                    k, v = arg.split("=", 1)
                    b.setdefault("labels", {})[k.strip()] = v.strip()
                else:
                    head, _, content = arg.partition(":")
                    sh = {"kind": kind}
                    toks = head.split()
                    if kind == "thing":  # {thing pot x=300 y=830 s=0.8 front dx=900}
                        sh["name"], toks = toks[0], toks[1:]
                    sh.update(_kv(toks))
                    content = content.strip()
                    if kind in ("note", "popup"):
                        lines = [x.strip() for x in content.split(" / ")]
                        sh["lines"] = lines
                    elif kind in ("text", "bubble"):
                        sh["text"] = content
                    b.setdefault("show", []).append(sh)
                rest = rest[end + 1:]
            else:
                break
        rest = rest.strip()
        if rest.startswith("@"):
            spk, rest = rest[1:].split(None, 1)
            b["speaker"] = spk
        keys = re.findall(r"~([^~]+)~", rest)
        if keys:
            b["key"] = " ".join(keys)
        b["text"] = rest.replace("~", "")
        if not b["text"]:
            b.pop("text")
        sc["beats"].append(b)
    m.setdefault("narrator_voice", "bm_george")
    m.setdefault("speed", 1.08)
    return m


if __name__ == "__main__":
    for p in sys.argv[1:]:
        m = parse(Path(p).read_text())
        out = Path(p).with_suffix(".json")
        out.write_text(json.dumps(m, indent=1, ensure_ascii=False))
        print(out)
