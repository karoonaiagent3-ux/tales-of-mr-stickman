"""Approval gate, duplicate prevention and cleanup tests (no network: fake Gmail/Drive/YouTube/Facebook)."""
import base64
import copy
import json
from datetime import datetime, timedelta, timezone, date

import pytest

from stickman import cli
from stickman.ops import approval as A
from stickman.ops.state import LocalStore
from stickman.ops import config as C

APPROVER = "approver@gmail.com"
BKK = C.BKK
DAY = date(2026, 12, 18)
RFC = "<batch-mail@stickman.local>"
GOOD_AUTH = "mx.google.com; dkim=pass header.i=@gmail.com header.s=20230601; spf=pass smtp.mailfrom=approver@gmail.com; dmarc=pass (p=NONE) header.from=gmail.com"


def at(hhmm):
    h, m = map(int, hhmm.split(":"))
    return datetime(2026, 12, 18, h, m, tzinfo=BKK).astimezone(timezone.utc)


def body(text):
    return base64.urlsafe_b64encode(text.encode()).decode()


def reply(mid, text, frm=APPROVER, auth=GOOD_AUTH, thread="T1", subject=None, refs=RFC, extra=None):
    hdr = [{"name": "From", "value": f"Owner <{frm}>"}, {"name": "Subject", "value": subject or "Re: [Stickman Approval] 2026-12-18 | B20261218-ABC123"},
           {"name": "In-Reply-To", "value": refs}, {"name": "References", "value": refs}, {"name": "Authentication-Results", "value": auth}]
    for k, v in (extra or {}).items():
        hdr.append({"name": k, "value": v})
    return {"id": mid, "threadId": thread, "labelIds": ["INBOX"], "payload": {"mimeType": "multipart/alternative", "headers": hdr,
            "parts": [{"mimeType": "text/plain", "body": {"data": body(text)}}]}}


class FakeGoogle:
    def __init__(self):
        self.thread = []
        self.sent = []
        self.drive = {}
        self.yt_uploads = []
        self.n = 0

    def token(self):
        return "tok"

    def gmail_send(self, raw, thread_id=None):
        self.sent.append(raw)
        return {"id": "M0", "threadId": "T1"}

    def gmail_message(self, mid, fmt="full"):
        return {"id": mid, "payload": {"headers": [{"name": "Message-ID", "value": RFC}]}}

    def gmail_thread(self, tid):
        return {"messages": [{"id": "M0", "threadId": "T1", "labelIds": ["SENT"], "payload": {"headers": []}}] + self.thread}

    def drive_share_reader(self, fid, email):
        return {}

    def drive_download(self, fid, dest):
        from pathlib import Path
        Path(dest).write_bytes(self.drive.get(fid, b"x"))
        return dest

    def drive_delete(self, fid):
        self.drive.pop(fid, None)
        return 204

    def drive_exists(self, fid):
        return fid in self.drive

    channel_id = "UC_TALES"

    def yt_channel(self):
        return {"id": self.channel_id, "snippet": {"customUrl": "@talesofmrstickman"}}

    def yt_upload(self, path, snippet, status):
        self.n += 1
        self.yt_uploads.append((snippet["title"], status["publishAt"]))
        return {"id": f"YT{self.n}"}

    def yt_set_thumbnail(self, *a):
        return 200, {}

    def yt_add_caption(self, *a):
        return 200, {}

    def yt_video(self, vid):
        return {"status": {"privacyStatus": "public", "uploadStatus": "processed"}}


class FakeFB:
    def __init__(self):
        self.uploads = []

    def upload_video(self, path, title, desc, publish_ts=None, thumb=None):
        self.uploads.append((title, publish_ts))
        return f"FB{len(self.uploads)}"

    def video_status(self, vid):
        return {"published": True, "status": {"video_status": "ready"}, "permalink_url": f"/TalesOfMrStickman/videos/{vid}"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("STICKMAN_STATE_FILE", str(tmp_path / "state.json"))
    s = copy.deepcopy(cli.S)
    s["publishing"]["live_enabled"] = True
    s["publishing"]["youtube"]["api_upload"] = True
    monkeypatch.setenv("STICKMAN_LIVE", "1")
    sec = C.Secrets(None, None, None, "PAGE", "PTOK", None, None, "UC_TALES", APPROVER, "sender@gmail.com", None)
    g, fb = FakeGoogle(), FakeFB()
    store = LocalStore(tmp_path / "state.json")
    ctx = cli.Ctx(store=store, google=g, fb=fb, secrets=sec, settings=s, workdir=tmp_path)
    # a registered batch with two ready episodes
    st = store.load()
    mp4 = b"FAKEVIDEO"
    import hashlib
    h = hashlib.sha256(mp4).hexdigest()
    for i, eid in ((1, "E1"), (2, "E2")):
        drive = {n: f"{eid}-{n}" for n in ("episode.mp4", "thumb_16x9.jpg", "thumb_vertical.jpg", "captions.en.srt", "metadata.json")}
        for n, fid in drive.items():
            g.drive[fid] = mp4 if n == "episode.mp4" else (json.dumps({"title": f"T{i}", "description": "d", "tags": []}).encode() if n == "metadata.json" else b"x")
        st["episodes"][eid] = {"status": "ready", "sha256": h, "meta_version": 1, "duration": 300, "title": f"T{i}", "synopsis": "s", "drive": drive}
        st["media"][eid] = {"created": at("08:00").isoformat(), "drive": drive, "deleted": False}
    st["batches"]["2026-12-18"] = {"date": "2026-12-18", "batch_id": "B20261218-ABC123",
                                   "slots": {"1": {"episode_id": "E1", "status": "ready", "decision": None}, "2": {"episode_id": "E2", "status": "ready", "decision": None}}}
    store.save(st)
    cli.cmd_send_approval(ctx, DAY, thumbs_dir=tmp_path)
    return ctx, g, fb, store


def poll(ctx, hhmm):
    return cli.cmd_poll(ctx, DAY, now=at(hhmm))


def decisions(store):
    b = store.load()["batches"]["2026-12-18"]["slots"]
    return b["1"].get("decision"), b["2"].get("decision")


def test_email_sent_once_and_idempotent(env):
    ctx, g, fb, store = env
    assert len(g.sent) == 1
    raw = g.sent[0].decode("utf-8", "replace")
    assert "[Stickman Approval] 2026-12-18 | B20261218-ABC123" in raw
    cli.cmd_send_approval(ctx, DAY)
    assert len(g.sent) == 1


def test_both_slot_approval_schedules_both_platforms(env):
    ctx, g, fb, store = env
    g.thread = [reply("R1", "APPROVE\n\nOn Thu someone wrote:\n> REJECT")]
    poll(ctx, "12:00")
    assert decisions(store) == ("approved", "approved")
    assert len(g.yt_uploads) == 2 and len(fb.uploads) == 2
    st = store.load()
    assert st["batches"]["2026-12-18"]["slots"]["1"]["approval"]["provider_message_id"] == "R1"
    assert g.yt_uploads[0][1] == "2026-12-18T11:58:00.000Z" and g.yt_uploads[1][1] == "2026-12-18T12:21:00.000Z"


def test_thai_single_slot_approval(env):
    ctx, g, fb, store = env
    g.thread = [reply("R1", "อนุมัติ 2")]
    poll(ctx, "12:00")
    assert decisions(store) == (None, "approved")
    assert len(g.yt_uploads) == 1


def test_rejection(env):
    ctx, g, fb, store = env
    g.thread = [reply("R1", "ไม่อนุมัติ")]
    poll(ctx, "12:00")
    assert decisions(store) == ("rejected", "rejected")
    assert not g.yt_uploads and not fb.uploads


def test_no_reply_holds(env):
    ctx, g, fb, store = env
    poll(ctx, "19:30")
    assert decisions(store) == (None, None)
    assert not g.yt_uploads


def test_forged_reply_rejected(env):
    ctx, g, fb, store = env
    g.thread = [reply("R1", "APPROVE", auth="mx.google.com; dkim=fail; spf=softfail; dmarc=fail header.from=gmail.com"),
                reply("R2", "APPROVE", frm="attacker@gmail.com")]
    res = poll(ctx, "12:00")
    assert decisions(store) == (None, None)
    reasons = " ".join(r["reason"] for r in res)
    assert "authentication" in reasons and "not allowlisted" in reasons


def test_duplicate_reply_and_rerun_no_duplicate_posts(env):
    ctx, g, fb, store = env
    g.thread = [reply("R1", "APPROVE 1")]
    poll(ctx, "12:00")
    g.thread.append(reply("R2", "APPROVE 1"))
    res = poll(ctx, "12:10")
    poll(ctx, "12:20")  # rerun
    assert len(g.yt_uploads) == 1 and len(fb.uploads) == 1
    assert any("duplicate" in r["reason"] for r in res)


def test_late_reply_approves_only_later_slot(env):
    ctx, g, fb, store = env
    g.thread = [reply("R1", "APPROVE")]
    poll(ctx, "19:05")  # after 18:48 cutoff for slot 1, before 19:11 for slot 2; after FB buffer 18:59
    assert decisions(store) == (None, "approved")
    st = store.load()
    assert st["posts"]["E2:youtube"]["state"] == "scheduled"
    assert st["posts"]["E2:facebook"]["state"] == "held"  # Facebook needs a longer buffer (documented cutoff)


def test_changed_hash_requires_fresh_approval(env):
    ctx, g, fb, store = env
    st = store.load()
    st["episodes"]["E1"]["sha256"] = "0" * 64
    store.save(st)
    g.thread = [reply("R1", "APPROVE")]
    poll(ctx, "12:00")
    assert decisions(store) == (None, "approved")


def test_stale_batch_and_ambiguous_and_auto_reply(env):
    ctx, g, fb, store = env
    g.thread = [reply("R1", "APPROVE", subject="Re: [Stickman Approval] 2026-12-17 | B20261217-OLD000"),
                reply("R2", "approve please"),
                reply("R3", "APPROVE", extra={"Auto-Submitted": "auto-replied"}),
                reply("R4", "APPROVE", subject="Fwd: [Stickman Approval] 2026-12-18 | B20261218-ABC123"),
                reply("R5", "> APPROVE\nthanks")]
    res = poll(ctx, "12:00")
    assert decisions(store) == (None, None)
    assert len(res) == 5 and not any(r["accept"] for r in res)


def test_wrong_thread_rejected(env):
    ctx, g, fb, store = env
    g.thread = [reply("R1", "APPROVE", thread="OTHER")]
    poll(ctx, "12:00")
    assert decisions(store) == (None, None)


def test_dry_run_when_live_disabled(env, monkeypatch):
    ctx, g, fb, store = env
    monkeypatch.setenv("STICKMAN_LIVE", "0")
    g.thread = [reply("R1", "APPROVE")]
    poll(ctx, "12:00")
    st = store.load()
    assert st["posts"]["E1:youtube"]["state"] == "dry_run" and not g.yt_uploads


def test_verify_and_cleanup_delete_media(env):
    ctx, g, fb, store = env
    g.thread = [reply("R1", "APPROVE")]
    poll(ctx, "12:00")
    cli.cmd_verify(ctx, DAY)
    st = store.load()
    assert st["posts"]["E1:youtube"]["state"] == "public" and st["posts"]["E1:facebook"]["url"].startswith("https://www.facebook.com/")
    deleted = cli.cmd_cleanup(ctx, now=at("19:40"))
    assert set(deleted) == {"E1", "E2"}
    assert not any(k.startswith("E1-") or k.startswith("E2-") for k in g.drive)


def test_unapproved_media_deleted_after_48h(env):
    ctx, g, fb, store = env
    assert cli.cmd_cleanup(ctx, now=at("20:00")) == []
    deleted = cli.cmd_cleanup(ctx, now=at("08:00") + timedelta(hours=48, minutes=1))
    assert set(deleted) == {"E1", "E2"}


def test_command_parser():
    assert A.parse_command("APPROVE") == "ALL"
    assert A.parse_command("  approve 1 ") == "1"
    assert A.parse_command("อนุมัติ") == "ALL"
    assert A.parse_command("อนุมัติ  2") == "2"
    assert A.parse_command("REJECT.") == "REJECT"
    assert A.parse_command("APPROVE 1 2") is None
    assert A.parse_command("ok") is None
    assert A.parse_command("อนุมัติทั้งหมด") == "ALL"
    assert A.parse_command("APPROVE ALL") == "ALL"


def test_iphone_mail_reply_body():
    body = ("อนุมัติทั้งหมด\n\nส่งจาก iPhone ของฉัน\n\n"
            "> เมื่อ 18 ธ.ค. 2569 เวลา 11:10 Tales of Mr Stickman <x@example.com> เขียนว่า:\n"
            "> \n> APPROVE 1\n")
    assert A.parse_command(A.first_command_line(body)) == "ALL"
    assert A.first_command_line("\nส่งจาก iPhone ของฉัน\n\nอนุมัติ\n") is None


def test_refuses_upload_to_wrong_channel(env):
    ctx, g, fb, store = env
    g.channel_id = "UC_PERSONAL"
    ep = store.load()["episodes"]["E1"]
    with pytest.raises(RuntimeError, match="not the Tales of Mr Stickman channel"):
        cli.publish_one(ctx, ep, "E1", "youtube", at("18:58"))
    assert not g.uploads if hasattr(g, "uploads") else True


def test_iphone_html_only_reply():
    import base64
    h = ('<html class="apple-mail-supports-explicit-dark-mode"><head><meta http-equiv="content-type" '
         'content="text/html; charset=utf-8"></head><body dir="auto">\u0e2d\u0e19\u0e38\u0e21\u0e31\u0e15\u0e34\u0e17\u0e31\u0e49\u0e07\u0e2b\u0e21\u0e14'
         '<br id="lineBreakAtBeginningOfSignature"><div dir="ltr">Sent from my iPhone</div><div dir="ltr"><br>'
         '<blockquote type="cite">On 18 Dec 2026, at 14:07, x@example.com wrote:<br><br></blockquote></div>'
         '<blockquote type="cite"><div dir="ltr">\ufeff\r\n<pre>APPROVE 1</pre></div></blockquote></body></html>')
    msg = {"payload": {"mimeType": "text/html", "body": {"data": base64.urlsafe_b64encode(h.encode()).decode()}}}
    assert A.parse_command(A.first_command_line(A.plain_body(msg))) == "ALL"
    assert A.parse_command("\u200e\u0e2d\u0e19\u0e38\u0e21\u0e31\u0e15\u0e34\u00a01\ufeff") == "1"


def test_unreadable_reply_is_reread_after_parser_fix(env, monkeypatch):
    ctx, g, fb, store = env
    g.thread = [reply("R1", "อนุมัติทั้งหมด\n")]
    real = A.parse_command
    monkeypatch.setattr(A, "parse_command", lambda line: None)   # simulate the old parser failing
    poll(ctx, "14:20")
    poll(ctx, "14:25")
    st = store.load()
    assert "R1" in st["processed_messages"] and len(st["ignored_replies"]) == 1
    monkeypatch.setattr(A, "parse_command", real)                 # parser fixed
    poll(ctx, "14:30")
    assert decisions(store) == ("approved", "approved")


def test_dry_run_then_live_and_manual_youtube(env, monkeypatch):
    ctx, g, fb, store = env
    g.thread = [reply("R1", "APPROVE")]
    monkeypatch.setenv("STICKMAN_LIVE", "0")
    poll(ctx, "14:20")
    assert not fb.uploads and not g.yt_uploads
    monkeypatch.setenv("STICKMAN_LIVE", "1")
    ctx.S["publishing"]["youtube"]["api_upload"] = False
    poll(ctx, "14:30")
    assert len(fb.uploads) == 2 and not g.yt_uploads


def test_restock_writes_when_stock_low(env, monkeypatch):
    from stickman.story import showrunner as SR
    ctx, g, fb, store = env
    uploads = []
    g.drive_folder = lambda name, parent=None: f"F-{name}"
    g.drive_list = lambda parent: []
    g.drive_upload = lambda path, parent, mime=None, name=None: uploads.append(json.loads(open(path).read())) or {"id": "x"}
    ctx.S["writer"]["min_stock"] = 100          # force a restock
    ctx.S["writer"]["series_prefix"] = ""       # the free writer only runs when every series may air
    ctx.S["writer"]["restock_batch"] = 3
    # no key -> no writing
    assert cli.cmd_restock(ctx, DAY) == 0 and not uploads
    ctx.sec = ctx.sec.__class__(**{**ctx.sec.__dict__, "gemini_api_key": "k"})
    base = json.loads((SR.BANK / "ep0001_the_torn_letter.json").read_text())

    def fake_write(key, model, theme, ending, recent, eid, design, example, **kw):
        m = copy.deepcopy(base)
        m.update(episode_id=eid, design=design, theme=theme, ending_type=ending, premise=f"unique premise {eid} " + "x" * 5)
        return m
    monkeypatch.setattr(SR, "gemini_write", fake_write)
    made = cli.cmd_restock(ctx, DAY)
    assert made == len(uploads) >= 1
    ids = [u["episode_id"] for u in uploads]
    assert len(set(ids)) == len(ids) and all(i.startswith("TMS-") for i in ids)
    assert len({u["theme"] for u in uploads}) == len(uploads)   # spreads themes


def test_restock_skips_when_stock_ok(env):
    ctx, g, fb, store = env
    g.drive_folder = lambda name, parent=None: "F"
    g.drive_list = lambda parent: []
    ctx.S["writer"]["min_stock"] = 2
    assert cli.cmd_restock(ctx, DAY) == 0


def test_plan_never_repeats_yesterdays_stories(tmp_path):
    from datetime import date
    from stickman.ops.state import history_window
    st = {"history": [], "posts": {"TMS-0001:youtube": {"state": "public"}, "TMS-0002:facebook": {"state": "public"}}, "batches": {"2026-12-17": {"plan": {
        "1": {"episode_id": "TMS-0009", "manifest": {"episode_id": "TMS-0009", "premise": "never posted"}}}}, "2026-12-18": {"plan": {
        "1": {"episode_id": "TMS-0001", "manifest": {"episode_id": "TMS-0001", "premise": "a torn letter", "theme": "t", "ending_type": "e"}},
        "2": {"episode_id": "TMS-0002", "manifest": {"episode_id": "TMS-0002", "premise": "an old radio", "theme": "u", "ending_type": "f"}}}},
        "2026-12-19": {"plan": {"1": {"episode_id": "TMS-0003", "manifest": {"episode_id": "TMS-0003", "premise": "x"}}}}}}
    ids = [h["episode_id"] for h in history_window(st, date(2026, 12, 19))]
    assert ids == ["TMS-0001", "TMS-0002"]


def test_caption_band_safe_for_every_design():
    from stickman.ops import qc
    for d in ("SPOT", "NIGHT", "RETRO"):
        assert qc.caption_safety({"design": d}) == [], d


def test_redo_day_moves_slots_and_clears_batch(env, monkeypatch):
    ctx, g, fb, store = env
    monkeypatch.setenv("STICKMAN_SLOT_TIMES", "21:30,21:53")
    cli.cmd_redo_day(ctx, DAY)
    st = store.load()
    assert "2026-12-18" not in st["batches"]
    sc = cli.slots_cfg(ctx, DAY)
    assert sc["1"]["publish"].strftime("%H:%M") == "21:30" and sc["2"]["cutoff"].strftime("%H:%M") == "21:43"


def test_post_now_schedules_owner_approved_batch(env, monkeypatch):
    ctx, g, fb, store = env
    monkeypatch.setenv("STICKMAN_POST_DATE", "2026-12-18")
    monkeypatch.setenv("STICKMAN_POST_AT", "2026-12-19T09:10,2026-12-19T09:33")
    from datetime import datetime as dt
    now = dt(2026, 12, 19, 8, 35, tzinfo=C.BKK).astimezone(C.UTC if hasattr(C, "UTC") else __import__("datetime").timezone.utc)
    cli.cmd_post_now(ctx, now=now)
    st = store.load()
    assert st["batches"]["2026-12-18"]["slots"]["1"]["decision"] == "approved"
    assert len(fb.uploads) == 2
    assert {p["state"] for p in st["posts"].values()} == {"scheduled"}


def test_borrowed_years_go_first_and_keep_their_design():
    from datetime import date, timedelta
    from stickman.story import showrunner as SR
    lib = SR.load_bank()
    for k in range(3):  # whatever the rotation says that day
        two = SR.pick_two(lib, [])
        own = [m["design"] for m in two]
        assert len(two) == 2 and all(m["episode_id"].startswith("BY-") for m in two)
        assert SR.assign_designs(two, date(2026, 12, 29) + timedelta(days=k)) == own and len(set(own)) == 2
    tms = [m for m in lib if m["episode_id"].startswith("TMS-")]
    by = [m for m in lib if m["episode_id"].startswith("BY-")]
    for k in range(3):
        mixed = SR.assign_designs([by[0], tms[0]], date(2026, 12, 29) + timedelta(days=k))
        assert mixed[0] == by[0]["design"] and mixed[1] != mixed[0]


def test_only_borrowed_years_air(env):
    from stickman import cli
    ctx = env[0] if isinstance(env, tuple) else env
    ctx.S["writer"]["series_prefix"] = "BY-"
    pool, _ = cli._story_pool(ctx)
    assert pool and all(m["episode_id"].startswith("BY-") for m in pool)


def test_borrowed_years_stock_is_valid_and_pairs_up():
    from stickman.story import showrunner as SR
    stock = [m for m in SR.load_bank() if m["episode_id"].startswith("BY-")]
    assert not {m["episode_id"]: e for m in stock if (e := SR.validate_manifest(m, stock))}
    hist, days = [], 0
    while len(two := SR.pick_two(stock, hist)) == 2:
        days += 1
        hist += [{"episode_id": m["episode_id"], "premise": m["premise"], "ending_type": m["ending_type"]} for m in two]
    assert days >= len(stock) // 2 - 1  # at most one pair left over
