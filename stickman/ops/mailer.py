"""Daily approval email (HTML, phone-friendly) and alert/reconnect notices."""
import html
import mimetypes
import secrets
from datetime import datetime
from email.message import EmailMessage
from email.utils import make_msgid, formataddr
from pathlib import Path


def batch_id_for(date):
    return f"B{date.strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"


def subject_for(prefix, date, batch_id):
    return f"{prefix} {date.isoformat()} | {batch_id}"


def _dur(sec):
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def build_approval_email(sender, to, subject, batch, slots_info, cutoffs_text, thumbs):
    """slots_info: list of dicts {slot, publish_bkk, status, title, duration, synopsis, preview_url, hold_reason, sha256}.
    thumbs: {slot: path to jpg}. returns (EmailMessage, rfc_message_id)."""
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    mid = make_msgid(domain="stickman.local")
    msg["Message-ID"] = mid
    rows_txt, rows_html, cids = [], [], {}
    for s in slots_info:
        if s["status"] == "ready":
            rows_txt.append(f"EPISODE {s['slot']} - publishes {s['publish_bkk']} (Bangkok)\n{s['title']}\nDuration {_dur(s['duration'])}\n{s['synopsis']}\n"
                            f"Private preview: {s['preview_url']}\nSHA-256: {s['sha256'][:16]}...\n")
            cid = make_msgid(domain="stickman.local")
            cids[s["slot"]] = cid
            rows_html.append(f"""
<tr><td style="padding:14px 0;border-bottom:1px solid #ddd">
<div style="font:600 13px Arial;color:#2E5CFF;letter-spacing:1px">EPISODE {s['slot']} &middot; PUBLISHES {html.escape(s['publish_bkk'])} BANGKOK</div>
<div style="font:700 19px Arial;color:#0C1228;margin:6px 0">{html.escape(s['title'])}</div>
<a href="{html.escape(s['preview_url'])}"><img src="cid:{cid[1:-1]}" alt="thumbnail" width="220" style="border-radius:10px;display:block;margin:8px 0"></a>
<div style="font:14px Arial;color:#333">Duration {_dur(s['duration'])}</div>
<div style="font:14px Arial;color:#333;margin:6px 0">{html.escape(s['synopsis'])}</div>
<a href="{html.escape(s['preview_url'])}" style="display:inline-block;background:#FF8420;color:#fff;font:700 15px Arial;padding:12px 18px;border-radius:8px;text-decoration:none">Watch the full private preview</a>
<div style="font:11px monospace;color:#888;margin-top:6px">SHA-256 {s['sha256'][:16]}&hellip; &middot; metadata v{s.get('meta_version', 1)}</div>
</td></tr>""")
        else:
            rows_txt.append(f"EPISODE {s['slot']} - {s['publish_bkk']} - HELD: {s.get('hold_reason', 'production failed')}\n")
            rows_html.append(f"""<tr><td style="padding:14px 0;border-bottom:1px solid #ddd">
<div style="font:600 13px Arial;color:#c33">EPISODE {s['slot']} &middot; {html.escape(s['publish_bkk'])} &middot; HELD</div>
<div style="font:14px Arial;color:#333">{html.escape(s.get('hold_reason', 'production failed'))}</div></td></tr>""")
    howto = ("Reply to THIS email with one command on the first line:\n"
             "  อนุมัติทั้งหมด / อนุมัติ  or  APPROVE = approve both ready episodes\n"
             "  อนุมัติ 1  or  APPROVE 1  = approve Episode 1 only\n"
             "  อนุมัติ 2  or  APPROVE 2  = approve Episode 2 only\n"
             "  ไม่อนุมัติ  or  REJECT    = reject the batch\n"
             f"Cutoffs (Bangkok): {cutoffs_text}. Late replies can still approve a later slot.")
    msg.set_content(f"Tales of Mr Stickman - daily approval\nBatch {batch['batch_id']}\n\n" + "\n".join(rows_txt) + "\n" + howto)
    msg.add_alternative(f"""<html><body style="margin:0;padding:16px;background:#f4f5f8">
<div style="max-width:560px;margin:auto;background:#fff;border-radius:14px;padding:18px">
<div style="font:700 20px Arial;color:#0C1228">Tales of Mr Stickman</div>
<div style="font:13px Arial;color:#666">Daily approval &middot; batch {html.escape(batch['batch_id'])}</div>
<table width="100%" cellspacing="0" cellpadding="0">{''.join(rows_html)}</table>
<pre style="font:13px/1.5 Arial;white-space:pre-wrap;background:#FFF6E8;border-radius:8px;padding:12px;color:#333">{html.escape(howto)}</pre>
<div style="font:11px Arial;color:#999">Previews are private Google Drive files shared only with you. Nothing is public before approval.</div>
</div></body></html>""", subtype="html")
    html_part = msg.get_payload()[1]
    for slot, cid in cids.items():
        p = thumbs.get(slot)
        if p and Path(p).exists():
            html_part.add_related(Path(p).read_bytes(), "image", "jpeg", cid=cid)
    return msg, mid


def build_alert(sender, to, title, lines):
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = f"[Stickman Alert] {title}"
    msg.set_content("\n".join(lines) + "\n\n(This is an automated notice from the Tales of Mr Stickman pipeline. No secrets are included.)")
    return msg
