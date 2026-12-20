"""Durable private state.

Production: one JSON document in the sender account's Google Drive appDataFolder (invisible in the public repo).
Tests/dev: a local JSON file. Every state-changing workflow runs in the same GitHub Actions concurrency group, so
writes are serialized; on top of that each save does a version compare-and-swap and refuses to overwrite a newer
document. Post keys are unique per episode+platform and are claimed *before* any upload starts.
"""
import copy
import json
import os
from pathlib import Path

ACTIVE_POST_STATES = {"claimed", "uploaded", "processing", "scheduled", "public"}

EMPTY = {"version": 0, "batches": {}, "episodes": {}, "posts": {}, "processed_messages": [], "history": [],
         "analytics": {}, "alerts": [], "runs": {}, "media": {}}


class Conflict(RuntimeError):
    pass


class LocalStore:
    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        if not self.path.exists():
            return copy.deepcopy(EMPTY)
        d = json.loads(self.path.read_text())
        for k, v in EMPTY.items():
            d.setdefault(k, copy.deepcopy(v))
        return d

    def save(self, d):
        cur = self.load()
        if cur["version"] != d["version"]:
            raise Conflict(f"state changed underneath us ({cur['version']} != {d['version']})")
        d["version"] += 1
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False, default=str))
        os.replace(tmp, self.path)
        return d


class DriveStore:
    NAME = "stickman_state.json"

    def __init__(self, google):
        self.g = google
        self.fid = None

    def load(self):
        fid, _, data = self.g.appdata_get(self.NAME)
        self.fid = fid
        d = data or copy.deepcopy(EMPTY)
        for k, v in EMPTY.items():
            d.setdefault(k, copy.deepcopy(v))
        return d

    def save(self, d):
        fid, _, cur = self.g.appdata_get(self.NAME)
        if cur and cur.get("version", 0) != d["version"]:
            raise Conflict("state changed underneath us")
        d["version"] += 1
        r = self.g.appdata_put(self.NAME, d, fid)
        self.fid = r["id"]
        return d


def post_key(episode_id, platform):
    return f"{episode_id}:{platform}"


def claim_post(store, state, episode_id, platform, run_id, now_iso):
    """atomically claim an episode/platform publication. returns (claimed: bool, state)."""
    key = post_key(episode_id, platform)
    p = state["posts"].get(key)
    if p and p.get("state") in ACTIVE_POST_STATES:
        return False, state
    state["posts"][key] = {"state": "claimed", "run_id": run_id, "claimed_at": now_iso, "platform_id": None}
    state = store.save(state)
    return True, state


def history_window(state, today, days=60):
    """stories already used before `today`: the history log plus every story from an earlier day's plan
    that reached a platform, so a story is never posted twice even if nothing wrote it to the history log."""
    from datetime import date, timedelta
    lim = today - timedelta(days=days)
    out = [h for h in state["history"] if date.fromisoformat(h["date"]) >= lim]
    seen = {h["episode_id"] for h in out}
    for key in sorted(state.get("batches", {})):
        d = date.fromisoformat(key)
        if not (lim <= d < today):
            continue
        for slot, p in sorted((state["batches"][key].get("plan") or {}).items()):
            m = p.get("manifest")
            posted = m and (any(k.split(":")[0] == m.get("episode_id") for k in state.get("posts", {}))
                            or (state.get("episodes", {}).get(m.get("episode_id")) or {}).get("status") in ("approved", "public"))
            if m and posted and m.get("episode_id") not in seen:  # planned but never posted stays available
                seen.add(m["episode_id"])
                out.append({"episode_id": m["episode_id"], "date": key, "premise": m.get("premise", ""),
                            "theme": m.get("theme"), "ending_type": m.get("ending_type"), "title": m.get("title")})
    return out
