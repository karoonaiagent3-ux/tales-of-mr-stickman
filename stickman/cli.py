"""Daily pipeline commands (each one is an idempotent GitHub Actions job).

  plan            choose today's two stories + designs (writes the private plan)
  render --slot N build, QC, seal, upload private media for one slot (runs as a matrix job)
  register        collect render results into state; failed slots are marked HELD with a reason
  send-approval   send today's approval email at 11:10 Bangkok (always, even with held slots)
  poll            read replies, verify, approve/reject, schedule approved slots natively on each platform
  verify          confirm public availability after each slot, store live links and actual times
  cleanup         delete verified media now; anything else private after <=48 h
  analytics       collect available metrics (unavailable ones are recorded as unavailable)
  watchdog        alert on missed schedule runs, revoked access or quota exhaustion
  health          check credentials, channel/page identity and token lifetimes
  restock         write new stories with the free Gemini tier when fewer than writer.min_stock remain
  kit             share today's approved upload files privately with the approver
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .ops import config as C
from .ops.state import LocalStore, DriveStore, claim_post, post_key, history_window, ACTIVE_POST_STATES
from .ops import approval as A
from .ops import mailer as M

S = C.load_settings()
RUN_ID = os.environ.get("GITHUB_RUN_ID", "local")


def log(*a):
    print(*a, flush=True)


# --------------------------------------------------------------------------- wiring
class Ctx:
    def __init__(self, store=None, google=None, fb=None, secrets=None, settings=None, workdir=None):
        self.sec = secrets or C.Secrets.from_env()
        self.S = settings or S
        self._g, self._fb = google, fb
        self.store = store
        self.work = Path(workdir or os.environ.get("STICKMAN_WORK", tempfile.gettempdir())) / "stickman"
        self.work.mkdir(parents=True, exist_ok=True)

    @property
    def g(self):
        if self._g is None:
            from .ops.google import Google
            self._g = Google(self.sec.google_client_id, self.sec.google_client_secret, self.sec.google_refresh_token,
                             yt_refresh_token=getattr(self.sec, "google_yt_refresh_token", None))
        return self._g

    @property
    def fb(self):
        if self._fb is None:
            from .ops.facebook import Facebook
            self._fb = Facebook(self.sec.fb_page_id, self.sec.fb_page_token, self.S["publishing"]["facebook"]["graph_version"], self.sec.fb_app_id, self.sec.fb_app_secret)
        return self._fb

    def st(self):
        if self.store is None:
            self.store = LocalStore(os.environ["STICKMAN_STATE_FILE"]) if os.environ.get("STICKMAN_STATE_FILE") else DriveStore(self.g)
        return self.store

    def folder(self, *parts):
        fid = self.g.drive_folder(self.S["storage"]["root_folder_name"])
        for p in parts:
            fid = self.g.drive_folder(p, fid)
        return fid


def slots_cfg(ctx, day, st=None):
    out = {}
    if st is None:
        try:
            st = ctx.st().load()
        except Exception:
            st = {}
    override = (st or {}).get("slot_override", {}).get(day.isoformat())
    for s in override or ctx.S["schedule"]["slots"]:
        if s.get("publish_at"):  # an exact time, possibly on a later day (owner-approved catch-up)
            pub = datetime.fromisoformat(s["publish_at"])
            out[str(s["slot"])] = dict(publish=pub, cutoff=pub - timedelta(minutes=10))
            continue
        out[str(s["slot"])] = dict(publish=C.slot_time(day, s["publish"]), cutoff=C.slot_time(day, s["cutoff"]))
    return out


def alert(ctx, title, lines):
    log(f"ALERT: {title}")
    try:
        msg = M.build_alert(ctx.sec.sender_email, ctx.sec.approver_email, title, lines)
        ctx.g.gmail_send(msg.as_bytes())
    except Exception as e:  # alerting must never crash the job that raised it
        log(f"(alert email failed: {type(e).__name__})")


# --------------------------------------------------------------------------- plan / render / register
def cmd_plan(ctx, day=None):
    from .story import showrunner as SR
    day = day or C.bkk_today()
    st = ctx.st().load()
    key = day.isoformat()
    if key in st["batches"] and st["batches"][key].get("plan"):
        log("plan exists; nothing to do"); return st["batches"][key]["plan"]
    hist = history_window(st, day, ctx.S["retention"]["history_days"])
    cands, _ = _story_pool(ctx)  # bank + reserve + private Drive queue (unpublished scripts never live in the public repo)
    chosen = SR.pick_two(cands, hist, ctx.S["writer"]["similarity_threshold"])
    d1, d2 = SR.designs_for(day)
    if len(chosen) < 2 and ctx.sec.gemini_api_key and not ctx.S["writer"].get("series_prefix"):  # last resort: write today's story now
        example = SR.pick_example(cands, day.toordinal()) or json.loads((SR.BANK / "ep0001_the_torn_letter.json").read_text())
        recent = [h["premise"] for h in hist]
        for attempt in range(3):
            if len(chosen) >= 2:
                break
            n = len(st["history"]) + len(chosen) + 1 + attempt
            theme = SR.THEMES[(day.toordinal() + len(chosen)) % len(SR.THEMES)]
            ending = SR.ENDINGS[(day.toordinal() * 2 + len(chosen)) % len(SR.ENDINGS)]
            try:
                m = SR.gemini_write(ctx.sec.gemini_api_key, ctx.S["writer"].get("gemini_models") or ctx.S["writer"]["gemini_model"], theme, ending, recent, f"TMS-{day:%y%m%d}-{n}", d1, example, library=cands)
                chosen.append(m)
            except Exception as e:
                log(f"writer attempt failed: {str(e)[:200]}")
    plan = {}
    designs = SR.assign_designs(chosen, day)
    for i, slot in enumerate(("1", "2")):
        if i < len(chosen):
            m = chosen[i]
            m["design"] = designs[i]
            plan[slot] = {"episode_id": m["episode_id"], "design": m["design"], "manifest": m}
        else:
            plan[slot] = {"episode_id": None, "hold_reason": "no original QC-approved story available (reserve empty)"}
    st["batches"].setdefault(key, {"date": key, "batch_id": M.batch_id_for(day), "slots": {}})["plan"] = plan
    ctx.st().save(st)
    log(f"plan {key}: " + ", ".join(f"slot {s}: {p.get('episode_id')} {p.get('design', '')}" for s, p in plan.items()))
    return plan


def cmd_render(ctx, slot, day=None, upload=True):
    from . import build
    from .ops import qc
    day = day or C.bkk_today()
    st = ctx.st().load()
    b = st["batches"][day.isoformat()]
    p = b["plan"][slot]
    res = {"slot": slot, "episode_id": p.get("episode_id"), "ok": False}
    out = ctx.work / f"ep_{slot}"
    try:
        if not p.get("episode_id"):
            raise RuntimeError(p.get("hold_reason", "no story"))
        man = ctx.work / f"story_{slot}.json"
        man.write_text(json.dumps(p["manifest"]))
        build.build(man, out)
        q = qc.run_qc(out, history_window(st, day), ctx.S)
        res["qc"] = q
        if not q["pass"]:
            raise RuntimeError("QC failed: " + "; ".join(q["fail"]))
        seal = qc.seal(out)
        res.update(seal=seal, ok=True, duration=seal["duration"])
        if upload:
            fid = ctx.folder("media", day.isoformat())
            up = {}
            for name, mime in (("episode.mp4", "video/mp4"), ("thumb_16x9.jpg", "image/jpeg"), ("thumb_vertical.jpg", "image/jpeg"),
                               ("captions.en.srt", "text/plain"), ("metadata.json", "application/json"), ("manifest.timed.json", "application/json"),
                               ("qc.json", "application/json"), ("seal.json", "application/json")):
                r = ctx.g.drive_upload(out / name, fid, mime, name=f"{p['episode_id']}__{name}")
                up[name] = r["id"]
            res["drive"] = up
    except Exception as e:
        res["error"] = f"{type(e).__name__}: {e}"[:400]
        log(traceback.format_exc()[-2000:])
    # hand the result to `register` privately (never as a public workflow artifact)
    rp = ctx.work / f"result_{slot}.json"
    rp.write_text(json.dumps(res, default=str))
    if upload:
        try:
            ctx.g.drive_upload(rp, ctx.folder("results", day.isoformat()), "application/json", name=f"result_{slot}.json")
        except Exception as e:
            log(f"could not store result: {type(e).__name__}")
    return res


def cmd_register(ctx, day=None, results=None):
    day = day or C.bkk_today()
    st = ctx.st().load()
    key = day.isoformat()
    b = st["batches"][key]
    if results is None:
        results = {}
        try:
            rid = ctx.folder("results", key)
            for f in sorted(ctx.g.drive_list(rid), key=lambda f: f.get("createdTime", "")):  # newest result wins
                pth = ctx.work / f["name"]
                ctx.g.drive_download(f["id"], pth)
                r = json.loads(pth.read_text())
                planned = (b["plan"].get(r["slot"]) or {}).get("episode_id")
                if r.get("episode_id") != planned:
                    continue  # a result left over from an earlier plan of the same day
                results[r["slot"]] = r
        except Exception as e:
            log(f"results unavailable: {type(e).__name__}")
    for slot in ("1", "2"):
        r = results.get(slot)
        plan = b["plan"].get(slot, {})
        if r and r.get("ok"):
            m = plan["manifest"]
            meta_v = r["seal"]["meta_version"]
            st["episodes"][r["episode_id"]] = {"status": "ready", "date": key, "slot": slot, "sha256": r["seal"]["sha256"], "meta_version": meta_v,
                                               "duration": r["duration"], "title": m["title"], "synopsis": m["synopsis"], "design": m["design"],
                                               "drive": r.get("drive", {}), "created": C.now_utc().isoformat()}
            b["slots"][slot] = {"episode_id": r["episode_id"], "status": "ready", "decision": None}
            st["media"][r["episode_id"]] = {"created": C.now_utc().isoformat(), "drive": r.get("drive", {}), "deleted": False}
        else:
            reason = (r or {}).get("error") or plan.get("hold_reason") or "render job did not report"
            b["slots"][slot] = {"episode_id": plan.get("episode_id"), "status": "held", "decision": None, "hold_reason": reason[:300]}
    ctx.st().save(st)
    log("registered: " + ", ".join(f"{s}={v['status']}" for s, v in b["slots"].items()))


def cmd_redo_day(ctx, day=None):
    """manual recovery: drop today's batch (plan, approval email, decisions) so plan/render/approval run again,
    publishing at the times in STICKMAN_SLOT_TIMES ("HH:MM,HH:MM"; each cutoff is 10 minutes before).
    Posts that already went out are kept, and stories planned earlier stay used."""
    day = day or C.bkk_today()
    times = [t.strip() for t in os.environ.get("STICKMAN_SLOT_TIMES", "").split(",") if t.strip()]
    if len(times) != 2:
        raise SystemExit("set STICKMAN_SLOT_TIMES to two HH:MM times")
    st = ctx.st().load()
    key = day.isoformat()
    old = st["batches"].pop(key, None)
    for v in ((old or {}).get("slots") or {}).values():
        ep = st["episodes"].get(v.get("episode_id") or "")
        if ep and ep.get("date") == key and ep.get("status") in ("ready", "approved", "held"):
            ep["status"] = "replaced"
    slots = []
    for i, t in enumerate(times, 1):
        hh, mm = map(int, t.split(":"))
        cut = (hh * 60 + mm - 10)
        slots.append({"slot": i, "publish": f"{hh:02d}:{mm:02d}", "cutoff": f"{cut // 60:02d}:{cut % 60:02d}"})
    st.setdefault("slot_override", {})[key] = slots
    ctx.st().save(st)
    log(f"redo {key}: batch cleared; slots " + ", ".join(f"{x['slot']} at {x['publish']} (cutoff {x['cutoff']})" for x in slots))


def cmd_post_now(ctx, now=None):
    """owner-approved catch-up: the owner approved a ready batch in chat, so record that approval and schedule
    its ready slots at the exact Bangkok times in STICKMAN_POST_AT ("YYYY-MM-DDTHH:MM,..."). STICKMAN_POST_DATE names the batch."""
    now = now or C.now_utc()
    key = os.environ["STICKMAN_POST_DATE"]
    times = [t.strip() for t in os.environ["STICKMAN_POST_AT"].split(",") if t.strip()]
    st = ctx.st().load()
    b = st["batches"][key]
    over = []
    for i, t in enumerate(times, 1):
        pub = datetime.fromisoformat(t).replace(tzinfo=C.BKK)
        if pub < now + timedelta(minutes=25):
            raise SystemExit(f"slot {i} time {t} is too soon (Facebook needs about 25 minutes)")
        over.append({"slot": i, "publish_at": pub.isoformat()})
    st.setdefault("slot_override", {})[key] = over
    for slot, v in b["slots"].items():
        if v.get("status") == "ready" and v.get("decision") is None:
            ep = st["episodes"][v["episode_id"]]
            v["decision"] = "approved"
            v["approval"] = {"source": "owner in chat", "at": now.isoformat(), "episode_id": v["episode_id"], "sha256": ep.get("sha256"), "command": "ALL"}
            ep["status"] = "approved"
            log(f"slot {slot} {v['episode_id']}: approved by the owner")
    ctx.st().save(st)
    schedule_approved(ctx, date.fromisoformat(key), now)


# --------------------------------------------------------------------------- approval email
def cmd_resend_approval(ctx, day=None):
    """after a re-render, send a fresh approval email; replies to the old one no longer match (hash and thread)."""
    day = day or C.bkk_today()
    st = ctx.st().load()
    b = st["batches"][day.isoformat()]
    if any(v.get("decision") for v in b["slots"].values()):
        raise SystemExit("a slot is already decided; not resending")
    old = b.pop("email", None)
    if old:
        b.setdefault("old_emails", []).append({k: old.get(k) for k in ("message_id", "thread_id", "sent_at")})
    ctx.st().save(st)
    return cmd_send_approval(ctx, day)


def cmd_send_approval(ctx, day=None, thumbs_dir=None):
    day = day or C.bkk_today()
    st = ctx.st().load()
    key = day.isoformat()
    b = st["batches"].setdefault(key, {"date": key, "batch_id": M.batch_id_for(day), "slots": {}})
    if b.get("email", {}).get("message_id"):
        log("approval email already sent for today (idempotent)"); return b["email"]
    sc = slots_cfg(ctx, day)
    infos, thumbs, hashes, metav = [], {}, {}, {}
    for slot in ("1", "2"):
        v = b["slots"].get(slot) or {"status": "held", "hold_reason": "production did not finish by 11:00"}
        b["slots"][slot] = v
        info = {"slot": slot, "publish_bkk": sc[slot]["publish"].strftime("%H:%M"), "status": v["status"], "hold_reason": v.get("hold_reason")}
        if v["status"] == "ready":
            ep = st["episodes"][v["episode_id"]]
            fid = ep["drive"].get("episode.mp4")
            preview = f"https://drive.google.com/file/d/{fid}/view" if fid else "(preview unavailable)"
            if fid and ctx.sec.approver_email:
                try:
                    ctx.g.drive_share_reader(fid, ctx.sec.approver_email)
                except Exception as e:
                    log(f"share failed: {type(e).__name__}")
            info.update(title=ep["title"], duration=ep["duration"], synopsis=ep["synopsis"], preview_url=preview, sha256=ep["sha256"], meta_version=ep["meta_version"])
            hashes[slot], metav[slot] = ep["sha256"], ep["meta_version"]
            tp = (Path(thumbs_dir) if thumbs_dir else ctx.work) / f"{v['episode_id']}__thumb_16x9.jpg"
            if not tp.exists() and ep["drive"].get("thumb_16x9.jpg"):
                try:
                    ctx.g.drive_download(ep["drive"]["thumb_16x9.jpg"], tp)
                except Exception:
                    pass
            thumbs[slot] = tp
        infos.append(info)
    fbc = fb_cutoffs(ctx, day)
    cut = ", ".join(f"Ep{s} YouTube {sc[s]['cutoff']:%H:%M} / Facebook {fbc[s]:%H:%M}" for s in ("1", "2"))
    subj = M.subject_for(ctx.S["approval"]["subject_prefix"], day, b["batch_id"])
    msg, mid = M.build_approval_email(ctx.sec.sender_email, ctx.sec.approver_email, subj, b, infos, cut, thumbs)
    sent = ctx.g.gmail_send(msg.as_bytes())
    # Gmail may rewrite Message-ID; read back the stored header so reply matching uses the real one
    real = ctx.g.gmail_message(sent["id"], "metadata")
    hdr = A.headers_of(real)
    b["email"] = {"message_id": sent["id"], "thread_id": sent["threadId"], "rfc_message_id": hdr.get("message-id", mid), "subject": subj,
                  "sent_at": C.now_utc().isoformat(), "hashes": hashes, "meta_versions": metav}
    ctx.st().save(st)
    log(f"approval email sent at {C.now_utc().astimezone(C.BKK):%H:%M:%S} BKK")
    return b["email"]


def fb_cutoffs(ctx, day):
    """Facebook needs scheduled_publish_time >= 10 min ahead, plus upload time and poll interval."""
    buf = timedelta(minutes=int(os.environ.get("FB_BUFFER_MIN", "22")))
    return {s: v["publish"] - buf for s, v in slots_cfg(ctx, day).items()}


# --------------------------------------------------------------------------- poll + schedule
def cmd_poll(ctx, day=None, now=None):
    day = day or C.bkk_today()
    now = now or C.now_utc()
    st = ctx.st().load()
    key = day.isoformat()
    b = st["batches"].get(key)
    if not b or not b.get("email"):
        log("no batch email yet"); return []
    thread = ctx.g.gmail_thread(b["email"]["thread_id"])
    sc = slots_cfg(ctx, day)
    cutoffs = {s: v["cutoff"] for s, v in sc.items()}
    results = []
    log(f"poll {key}: batch thread has {len(thread.get('messages', []))} message(s)")
    for msg in thread.get("messages", []):
        if msg["id"] == b["email"]["message_id"]:
            continue
        # a reply ignored only because the parser could not read it is re-read each poll,
        # so a parser fix can still honour it before the cutoff
        prev = [x for x in st.get("ignored_replies", []) if x["id"] == msg["id"]]
        retry = bool(prev) and prev[-1]["reason"] in A.RETRYABLE
        if retry and msg["id"] in st["processed_messages"]:
            st["processed_messages"].remove(msg["id"])
        r = A.evaluate_reply(msg, b, st, now, ctx.sec.approver_email, cutoffs, day)
        if retry and not r["accept"] and r["reason"] == prev[-1]["reason"]:
            st["processed_messages"].append(msg["id"])
            results.append(r)
            continue
        results.append(r)
        if not r["accept"] and r["reason"] in ("our own message", "duplicate message (already processed)"):
            log(f"reply skipped: {r['reason']}")
        if r["accept"]:
            A.apply_decision(st, key, r, now)
            st["ignored_replies"] = [x for x in st.get("ignored_replies", []) if x["id"] != r["message_id"]]
            log(f"reply accepted: {r['command']} -> slots {r['slots']} ({r['reason']})")
        else:
            if r["message_id"] not in st["processed_messages"] and r["reason"] != "our own message":
                st["processed_messages"].append(r["message_id"])
                st.setdefault("ignored_replies", []).append({"id": r["message_id"], "reason": r["reason"], "at": now.isoformat()})
                log(f"reply ignored: {r['reason']}")
    ctx.st().save(st)
    schedule_approved(ctx, day, now)
    return results


def schedule_approved(ctx, day, now):
    st = ctx.st().load()
    b = st["batches"][day.isoformat()]
    sc = slots_cfg(ctx, day)
    fbc = fb_cutoffs(ctx, day)
    live = ctx.S["publishing"]["live_enabled"] and os.environ.get("STICKMAN_LIVE") == "1"
    for slot, v in b["slots"].items():
        if v.get("decision") != "approved":
            continue
        ep = st["episodes"][v["episode_id"]]
        for platform in ("youtube", "facebook"):
            if not ctx.S["publishing"][platform]["enabled"]:
                continue
            k = post_key(v["episode_id"], platform)
            prev = st["posts"].get(k, {}).get("state")
            if prev in ACTIVE_POST_STATES | {"held"} or (prev == "dry_run" and not live):
                if prev in ("public", "failed", "held"):  # an earlier day's post of the same episode, or a hold
                    log(f"slot {slot} {platform}: not scheduled, {k} is already {prev}")
                continue
            if live and platform == "youtube" and not ctx.S["publishing"]["youtube"].get("api_upload", True):
                continue  # API uploads from an unaudited project are locked private; the owner uploads in Studio
            if live and platform == "facebook" and not ctx.sec.fb_page_token:
                log("facebook not connected yet (no page token); waiting"); continue
            if platform == "facebook" and now > fbc[slot]:
                st["posts"][k] = {"state": "held", "reason": f"approved after Facebook cutoff {fbc[slot]:%H:%M}"}
                st = ctx.st().save(st); continue
            if platform == "youtube" and now > sc[slot]["publish"] - timedelta(minutes=4):
                st["posts"][k] = {"state": "held", "reason": "approved too late for the YouTube slot"}
                st = ctx.st().save(st); continue
            if not live:
                st["posts"][k] = {"state": "dry_run", "reason": "live publishing disabled", "would_publish_at": sc[slot]["publish"].isoformat()}
                st = ctx.st().save(st); continue
            ok, st = claim_post(ctx.st(), st, v["episode_id"], platform, RUN_ID, now.isoformat())
            if not ok:
                continue
            try:
                pid = publish_one(ctx, ep, v["episode_id"], platform, sc[slot]["publish"])
                st = ctx.st().load()
                st["posts"][k].update(state="scheduled", platform_id=pid, scheduled_for=sc[slot]["publish"].isoformat(), uploaded_at=C.now_utc().isoformat())
                st = ctx.st().save(st)
                log(f"slot {slot} {platform}: scheduled for {sc[slot]['publish'].astimezone(C.BKK):%H:%M} BKK")
            except Exception as e:
                st = ctx.st().load()
                st["posts"][k].update(state="uncertain", error=f"{type(e).__name__}: {str(e)[:200]}")
                st = ctx.st().save(st)
                alert(ctx, f"{platform} scheduling problem for {v['episode_id']}", [str(e)[:300], "The slot is held until reconciled; no duplicate will be posted."])


def _fetch_media(ctx, ep, eid):
    d = ctx.work / f"pub_{eid}"
    d.mkdir(exist_ok=True)
    files = {}
    for name in ("episode.mp4", "thumb_16x9.jpg", "thumb_vertical.jpg", "captions.en.srt", "metadata.json"):
        pth = d / name
        if not pth.exists():
            ctx.g.drive_download(ep["drive"][name], pth)
        files[name] = pth
    from .ops.qc import sha256
    if sha256(files["episode.mp4"]) != ep["sha256"]:
        raise RuntimeError("media hash differs from the approved package; refusing to publish")
    return files


def publish_one(ctx, ep, eid, platform, when):
    files = _fetch_media(ctx, ep, eid)
    meta = json.loads(files["metadata.json"].read_text())
    desc = meta["description"] + f"\n\nref:{eid}"
    if platform == "youtube":
        y = ctx.S["publishing"]["youtube"]
        status = {"privacyStatus": "private", "publishAt": when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                  "selfDeclaredMadeForKids": y["made_for_kids"], "containsSyntheticMedia": y["synthetic_disclosure"]}
        snippet = {"title": meta["title"], "description": desc, "tags": meta["tags"], "categoryId": y["category_id"], "defaultLanguage": "en", "defaultAudioLanguage": "en"}
        ch = ctx.g.yt_channel() or {}
        if not ctx.sec.yt_channel_id or ch.get("id") != ctx.sec.yt_channel_id:
            raise RuntimeError("authorized YouTube channel is not the Tales of Mr Stickman channel; refusing to upload")
        v = ctx.g.yt_upload(files["episode.mp4"], snippet, status)
        ctx.g.yt_set_thumbnail(v["id"], files["thumb_16x9.jpg"])
        ctx.g.yt_add_caption(v["id"], files["captions.en.srt"])
        return v["id"]
    vid = ctx.fb.upload_video(files["episode.mp4"], meta["title"], desc, publish_ts=when.timestamp(), thumb=files["thumb_vertical.jpg"])
    return vid


# --------------------------------------------------------------------------- verify / cleanup
def cmd_verify(ctx, day=None):
    if day is None:  # also catch up a batch from yesterday that was posted late (owner-approved catch-up)
        for d in (C.bkk_today() - timedelta(days=1), C.bkk_today()):
            _verify_day(ctx, d)
        return
    _verify_day(ctx, day)


def _verify_day(ctx, day):
    st = ctx.st().load()
    b = st["batches"].get(day.isoformat())
    if not b:
        return
    for slot, v in b["slots"].items():
        eid = v.get("episode_id")
        for platform in ("youtube", "facebook"):
            k = post_key(eid, platform) if eid else None
            p = st["posts"].get(k) if k else None
            if not p or p.get("state") not in ("scheduled", "processing", "uploaded"):
                continue
            try:
                if platform == "youtube":
                    info = ctx.g.yt_video(p["platform_id"]) or {}
                    stt = info.get("status", {})
                    if stt.get("privacyStatus") == "public" and stt.get("uploadStatus") == "processed":
                        p.update(state="public", url=f"https://youtu.be/{p['platform_id']}", verified_at=C.now_utc().isoformat())
                    elif stt.get("uploadStatus") in ("uploaded",):
                        p["state"] = "processing"
                    elif stt.get("uploadStatus") in ("rejected", "failed") or stt.get("rejectionReason"):
                        p.update(state="failed", error=str(stt)[:200])
                else:
                    info = ctx.fb.video_status(p["platform_id"])
                    vs = (info.get("status") or {}).get("video_status")
                    if info.get("published") and vs in ("ready", None):
                        p.update(state="public", url="https://www.facebook.com" + info.get("permalink_url", "") if info.get("permalink_url", "").startswith("/") else info.get("permalink_url"),
                                 verified_at=C.now_utc().isoformat())
                    elif vs == "error":
                        p.update(state="failed", error="facebook processing error")
            except Exception as e:
                p["verify_error"] = f"{type(e).__name__}"
            if p:
                log(f"verify slot {slot} {platform}: {p.get('state')}")
        both = all(st["posts"].get(post_key(eid, pl), {}).get("state") == "public" for pl in ("youtube", "facebook")) if eid else False
        if both:
            st["episodes"][eid]["status"] = "public"
    ctx.st().save(st)


def cmd_cleanup(ctx, now=None):
    now = now or C.now_utc()
    st = ctx.st().load()
    maxh = ctx.S["retention"]["max_private_media_hours"]
    deleted = []
    for eid, md in st["media"].items():
        if md.get("deleted"):
            continue
        posts = [st["posts"].get(post_key(eid, pl), {}) for pl in ("youtube", "facebook")]
        verified = all(p.get("state") == "public" for p in posts)
        age_h = (now - datetime.fromisoformat(md["created"])).total_seconds() / 3600
        if verified or age_h >= maxh:
            for name, fid in md.get("drive", {}).items():
                ctx.g.drive_delete(fid)
            still = [fid for fid in md.get("drive", {}).values() if ctx.g.drive_exists(fid)]
            md.update(deleted=not still, deleted_at=now.isoformat(), reason="verified public" if verified else f"retention {maxh}h")
            deleted.append(eid)
    st = ctx.st().save(st)
    for p in ctx.work.glob("pub_*"):
        shutil.rmtree(p, ignore_errors=True)
    log(f"cleanup: deleted media for {deleted}")
    return deleted


# --------------------------------------------------------------------------- analytics / watchdog / health
def cmd_analytics(ctx, now=None):
    now = now or C.now_utc()
    st = ctx.st().load()
    for k, p in st["posts"].items():
        if p.get("state") != "public":
            continue
        eid, platform = k.split(":")
        row = {"collected_at": now.isoformat()}
        try:
            if platform == "youtube":
                v = ctx.g.yt_video(p["platform_id"]) or {}
                row["views"] = int(v.get("statistics", {}).get("viewCount", 0))
                start = (now - timedelta(days=28)).date().isoformat()
                rep = ctx.g.yt_analytics(ctx.sec.yt_channel_id, p["platform_id"], start, now.date().isoformat()) if ctx.sec.yt_channel_id else None
                if rep and rep.get("rows"):
                    cols = [c["name"] for c in rep["columnHeaders"]]
                    row.update(dict(zip(cols, rep["rows"][0])))
                else:
                    row["retention"] = "unavailable"
                row["ctr"] = "unavailable via Data API"
            else:
                ins = ctx.fb.video_insights(p["platform_id"])
                row["insights"] = {i["name"]: i["values"][0]["value"] for i in (ins or []) if i.get("values")} or "unavailable"
        except Exception as e:
            row["error"] = type(e).__name__
        st["analytics"].setdefault(k, []).append(row)
    ctx.st().save(st)


EXPECTED_RUNS = {"produce.yml": "02:30", "approval.yml": "04:25"}  # UTC deadline by which today's run must exist


def cmd_watchdog(ctx):
    import requests
    problems = []
    repo, tok = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    now = C.now_utc()
    if repo and tok:
        for wf, deadline in EXPECTED_RUNS.items():
            hh, mm = map(int, deadline.split(":"))
            if (now.hour, now.minute) < (hh, mm):
                continue
            r = requests.get(f"https://api.github.com/repos/{repo}/actions/workflows/{wf}/runs", params={"created": f">={now.date()}", "per_page": 5},
                             headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}, timeout=30)
            if r.ok and r.json().get("total_count", 0) == 0:
                problems.append(f"{wf} has not run today (expected by {deadline} UTC)")
    try:
        ctx.g.token()
    except Exception as e:
        problems.append(f"Google access: {e}")
    try:
        if ctx.sec.fb_page_token:
            ctx.fb.page_info()
    except Exception as e:
        problems.append(f"Facebook access: {str(e)[:200]}")
    if problems:
        alert(ctx, "pipeline needs attention", problems + ["Reconnect steps: docs/RUNBOOK.md"])
    log("watchdog: " + ("; ".join(problems) if problems else "all good"))
    return problems


def cmd_health(ctx):
    rep = {}
    try:
        ctx.g.token()
        rep["google_scopes"] = sorted(getattr(ctx.g, "granted_scopes", "").split())
        prof = ctx.g.gmail_profile()
        rep["sender_ok"] = prof.get("emailAddress", "").lower() == (ctx.sec.sender_email or "").lower()
        rep["youtube_separate_token"] = bool(getattr(ctx.sec, "google_yt_refresh_token", None))
        ctx.g.token(yt=True)
        ch = ctx.g.yt_channel()
        rep["youtube_channel_match"] = bool(ch) and (not ctx.sec.yt_channel_id or ch["id"] == ctx.sec.yt_channel_id)
        rep["youtube_handle"] = (ch or {}).get("snippet", {}).get("customUrl")
        rep["youtube_handle_expected"] = ctx.S["publishing"]["expected_youtube_handle"]
    except Exception as e:
        rep["google_error"] = str(e)[:200]
    try:
        if ctx.sec.fb_page_token:
            pi = ctx.fb.page_info()
            rep["facebook_page_link"] = pi.get("link")
            me = ctx.fb._check(ctx.fb.s.get(f"{ctx.fb.g}/me", params={"fields": "id", "access_token": ctx.fb.tok}, timeout=30))
            rep["facebook_token_is_page_token"] = str(me.get("id")) == str(ctx.sec.fb_page_id)
            rep["facebook_page_id_matches_token"] = str(pi.get("id")) == str(ctx.sec.fb_page_id)
            dbg = ctx.fb.debug_token() or {}
            rep["facebook_token"] = {"type": dbg.get("type"), "expires_at": dbg.get("expires_at"), "data_access_expires_at": dbg.get("data_access_expires_at"),
                                     "scopes": dbg.get("scopes")}
    except Exception as e:
        rep["facebook_error"] = str(e)[:200]
    log(json.dumps(rep, indent=1))
    return rep


def _story_pool(ctx):
    """bank + reserve + private Drive queue. Returns (candidates, queue_folder_id or None)."""
    from .story import showrunner as SR
    queue_dir = ctx.work / "queue"
    queue_dir.mkdir(exist_ok=True)
    qid = None
    try:
        qid = ctx.folder("stories")
        for f in ctx.g.drive_list(qid):
            if f["name"].endswith(".json") and not (queue_dir / f["name"]).exists():
                ctx.g.drive_download(f["id"], queue_dir / f["name"])
    except Exception as e:
        log(f"private queue unavailable ({type(e).__name__})")
    prefix = ctx.S["writer"].get("series_prefix") or ""  # owner's choice 2026-12-29: only the Borrowed Years stories air
    return [m for m in SR.load_bank([queue_dir]) if m.get("episode_id", "").startswith(prefix)], qid


def cmd_restock(ctx, day=None):
    """keep enough unused stories: when the stock drops below writer.min_stock, write new ones with the free
    Gemini tier, validate and originality-check them, and keep them in the private Drive queue (never the public repo)."""
    from .story import showrunner as SR
    W = ctx.S["writer"]
    day = day or C.bkk_today()
    st = ctx.st().load()
    hist = history_window(st, day, ctx.S["retention"]["history_days"])
    planned = [p.get("manifest") for b in st["batches"].values() for p in (b.get("plan") or {}).values() if p.get("manifest")]
    hist_all = hist + [{"episode_id": m["episode_id"], "premise": m["premise"]} for m in planned]
    cands, qid = _story_pool(ctx)
    stock = SR.unused_stock(cands, hist_all, W["similarity_threshold"])
    min_stock, batch = int(W.get("min_stock", 8)), int(W.get("restock_batch", 4))
    log(f"story stock: {len(stock)} unused (minimum {min_stock}; about {len(stock) // 2} days)")
    force = int(os.environ.get("STICKMAN_RESTOCK_FORCE") or 0)  # manual test: write this many regardless of stock
    if len(stock) >= min_stock and not force:
        return 0
    if ctx.S["writer"].get("series_prefix"):  # these are written and staged by hand; the free writer only knows the old format
        alert(ctx, "story stock is low", [f"Only {len(stock)} unused Borrowed Years stories left (about {len(stock) // 2} days).",
                                          "Ask Claude in the project to write more; days without a story are held, nothing old is posted."])
        return 0
    if not ctx.sec.gemini_api_key:
        if len(stock) < 4:
            alert(ctx, "story stock is low", [f"Only {len(stock)} unused stories left (about {len(stock) // 2} days).",
                                              "Add the GEMINI_API_KEY secret so the system can write more, or add stories to the reserve."])
        log("no GEMINI_API_KEY; cannot restock"); return 0
    if qid is None:
        log("private queue unavailable; not writing stories that could not be stored"); return 0
    fallback_example = json.loads((SR.BANK / "ep0001_the_torn_letter.json").read_text())
    want = force or min(batch, min_stock - len(stock))
    n = SR.next_episode_number(cands, hist_all)
    recent = [h.get("premise", "") for h in hist_all] + [m["premise"] for m in stock]
    made, fails = 0, []
    for theme, ending in SR.restock_targets(stock, want):
        eid = f"TMS-{n:04d}"
        try:
            m = SR.gemini_write(ctx.sec.gemini_api_key, W.get("gemini_models") or W["gemini_model"], theme, ending, recent, eid,
                                SR.DESIGNS[n % 3], SR.pick_example(cands + stock, n) or fallback_example, library=cands + stock)
        except Exception as e:
            fails.append(f"{theme}/{ending}: {type(e).__name__}: {str(e)[:120]}")
            log(f"writer failed for {theme} / {ending}: {type(e).__name__}: {str(e)[:300]}")
            if isinstance(e, SR.QuotaError):
                break
            continue
        sim = max([similarity_premise(m, r) for r in recent] + [0])
        if sim > W["similarity_threshold"]:
            fails.append(f"{eid}: too similar to an existing story ({sim:.2f})"); continue
        path = ctx.work / f"{eid}.json"
        path.write_text(json.dumps(m, ensure_ascii=False, indent=1))
        ctx.g.drive_upload(path, qid, mime="application/json")
        recent.append(m["premise"]); stock.append(m); made += 1; n += 1
        log(f"wrote {eid}: {theme} / {ending}")
    log(f"restock: {made} new, stock now {len(stock)}")
    if made == 0 and len(stock) < 4:
        alert(ctx, "story writer could not restock", [f"Only {len(stock)} unused stories left."] + fails[:5])
    return made


def similarity_premise(m, premise):
    from .ops.qc import similarity
    return similarity(m.get("premise", ""), premise)


def cmd_kit(ctx, day=None):
    """share today's approved upload files (thumbnail, captions, metadata) privately with the approver,
    for a manual YouTube Studio upload. Logs no ids or links."""
    day = day or C.bkk_today()
    st = ctx.st().load()
    b = st["batches"].get(day.isoformat()) or {}
    n = 0
    for slot, v in (b.get("slots") or {}).items():
        if v.get("decision") != "approved":
            continue
        ep = st["episodes"][v["episode_id"]]
        for name in ("episode.mp4", "thumb_16x9.jpg", "captions.en.srt", "metadata.json"):
            fid = ep["drive"].get(name)
            if fid:
                try:
                    ctx.g.drive_share_reader(fid, ctx.sec.approver_email); n += 1
                except Exception as e:
                    log(f"share failed for slot {slot} {name}: {type(e).__name__}")
    log(f"shared {n} files with the approver")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd")
    ap.add_argument("--slot")
    a = ap.parse_args(argv)
    ctx = Ctx()
    fn = {"plan": cmd_plan, "register": cmd_register, "send-approval": cmd_send_approval, "poll": cmd_poll, "verify": cmd_verify,
          "cleanup": cmd_cleanup, "analytics": cmd_analytics, "watchdog": cmd_watchdog, "health": cmd_health, "kit": cmd_kit, "restock": cmd_restock,
          "redo-day": cmd_redo_day, "post-now": cmd_post_now, "resend-approval": cmd_resend_approval}
    try:
        if a.cmd == "render":
            r = cmd_render(ctx, a.slot)
            log(json.dumps({k: r.get(k) for k in ("slot", "episode_id", "ok", "error")}))
        else:
            fn[a.cmd](ctx)
    except Exception as e:
        from .ops.google import AuthError
        from .ops.facebook import FBAuthError
        if isinstance(e, (AuthError, FBAuthError)):
            alert(ctx, "reconnect needed", [str(e), "Affected actions are held. Follow docs/RUNBOOK.md > Reconnect."])
        raise


if __name__ == "__main__":
    main()
