"""Email approval gate: parse and verify replies to the daily approval email.

A reply is accepted only if ALL of these hold:
  * it is a new provider message (not already processed)
  * From is the allowlisted approver address and Gmail's Authentication-Results show DKIM/DMARC pass for it
  * it sits in the exact Gmail thread of the batch email and references that email's Message-ID
  * it is not an auto-reply, not forwarded, and the subject still carries the current batch id
  * the batch is today's (Bangkok); stale batches never approve anything
  * the first non-empty, unquoted line is exactly one known command
  * each targeted slot is still undecided, ready, before its cutoff, and its video hash is unchanged
"""
import base64
import html
import unicodedata
import re
from email.utils import parseaddr
from datetime import datetime

CMD = {
    "อนุมัติ": "ALL", "APPROVE": "ALL",
    "อนุมัติทั้งหมด": "ALL", "อนุมัติ ทั้งหมด": "ALL", "APPROVE ALL": "ALL",
    "อนุมัติ 1": "1", "APPROVE 1": "1",
    "อนุมัติ 2": "2", "APPROVE 2": "2",
    "ไม่อนุมัติ": "REJECT", "REJECT": "REJECT",
}
QUOTE_START = [
    re.compile(r"^On .+wrote:\s*$", re.I),
    re.compile(r"^เมื่อ .+เขียนว่า:?\s*$"),
    re.compile(r"^-{2,}\s*(Original|Forwarded) Message\s*-{2,}", re.I),
    re.compile(r"^-{5,}\s*ข้อความที่ส่งต่อ", re.I),
    re.compile(r"^From:\s", re.I),
    re.compile(r"^Sent from my ", re.I),
    re.compile(r"^ส่งจาก iPhone", re.I),
]


NO_COMMAND = "no unambiguous command on the first unquoted line"
RETRYABLE = {NO_COMMAND}


def headers_of(msg):
    return {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}


def _walk(part):
    yield part
    for p in part.get("parts", []) or []:
        yield from _walk(p)


def plain_body(msg):
    """text/plain body of a Gmail API 'full' message (falls back to stripped text/html)."""
    plain, htm = None, None
    for p in _walk(msg.get("payload", {})):
        data = p.get("body", {}).get("data")
        if not data:
            continue
        txt = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
        if p.get("mimeType") == "text/plain" and plain is None:
            plain = txt
        elif p.get("mimeType") == "text/html" and htm is None:
            htm = txt
    if plain is not None:
        return plain
    if htm:
        htm = re.sub(r"(?is)<blockquote.*?</blockquote>", "", htm)
        htm = re.sub(r"(?is)<div class=\"gmail_quote.*", "", htm)
        htm = re.sub(r"(?is)<(head|style|script)\b.*?</\1>", "", htm)
        htm = re.sub(r"(?i)<br\b[^>]*>|</?(p|div|tr|li|h\d)\b[^>]*>", "\n", htm)
        return html.unescape(re.sub(r"<[^>]+>", "", htm))
    return ""


_INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\u00ad]")


def _clean(s):
    s = unicodedata.normalize("NFC", s)
    s = _INVISIBLE.sub("", s).replace("\u00a0", " ").replace("\u2028", " ").replace("\u3000", " ")
    return s.strip()


def first_command_line(body):
    for raw in body.replace("\r\n", "\n").split("\n"):
        line = _clean(raw)
        if not line:
            continue
        if line.startswith(">"):
            return None  # quoted text before any reply text
        for q in QUOTE_START:
            if q.match(line):
                return None
        return line
    return None


def parse_command(line):
    if line is None:
        return None
    norm = re.sub(r"\s+", " ", _clean(line)).strip(" .!")
    up = norm.upper()
    return CMD.get(up) or CMD.get(norm)


def is_auto_reply(h):
    if h.get("auto-submitted", "no").lower() not in ("", "no"):
        return True
    if any(k in h for k in ("x-autoreply", "x-autorespond", "x-auto-response-suppress")):
        return True
    if h.get("precedence", "").lower() in ("auto_reply", "bulk", "junk", "list"):
        return True
    subj = h.get("subject", "").lower()
    return any(s in subj for s in ("out of office", "automatic reply", "auto-reply", "autoreply", "ตอบกลับอัตโนมัติ"))


def auth_passes(h, approver):
    """Gmail stamps Authentication-Results on inbound mail; require DKIM pass aligned to the approver's domain
    and DMARC (or SPF) pass. A spoofed From header fails here."""
    ar = h.get("authentication-results", "").lower()
    if not ar:
        return False
    dom = approver.split("@")[-1].lower()
    dkim_ok = re.search(r"dkim=pass[^;]*header\.(i|d)=@?" + re.escape(dom), ar) is not None
    dmarc_ok = "dmarc=pass" in ar or "spf=pass" in ar
    return dkim_ok and dmarc_ok


def evaluate_reply(msg, batch, state, now, approver, cutoffs, today):
    """returns dict(accept: bool, reason: str, command, slots: list[str]).
    msg: Gmail API message (format=full). batch: state['batches'][date]. cutoffs: {slot: aware datetime}."""
    mid = msg.get("id")
    h = headers_of(msg)
    out = lambda ok, reason, cmd=None, slots=(): dict(accept=ok, reason=reason, command=cmd, slots=list(slots), message_id=mid)
    if mid in state.get("processed_messages", []):
        return out(False, "duplicate message (already processed)")
    if "SENT" in msg.get("labelIds", []):
        return out(False, "our own message")
    sender = parseaddr(h.get("from", ""))[1].lower()
    if sender != approver.lower():
        return out(False, f"sender not allowlisted")
    if not auth_passes(h, approver):
        return out(False, "failed sender authentication (possible forgery)")
    if is_auto_reply(h):
        return out(False, "auto-reply ignored")
    em = batch.get("email") or {}
    if msg.get("threadId") != em.get("thread_id"):
        return out(False, "not in the batch email thread")
    refs = (h.get("in-reply-to", "") + " " + h.get("references", ""))
    if em.get("rfc_message_id") and em["rfc_message_id"] not in refs:
        return out(False, "not a direct reply to the batch email")
    subj = h.get("subject", "")
    if re.match(r"^\s*(fwd?|fw|ส่งต่อ)\s*:", subj, re.I):
        return out(False, "forwarded message ignored")
    if batch["batch_id"] not in subj:
        return out(False, "stale or missing batch id in subject")
    if batch["date"] != today.isoformat():
        return out(False, "stale batch (not today's); fresh approval required")
    cmd = parse_command(first_command_line(plain_body(msg)))
    if cmd is None:
        return out(False, NO_COMMAND)
    slots = batch["slots"]
    if cmd == "REJECT":
        targets = [s for s, v in slots.items() if v.get("decision") is None]
        if not targets:
            return out(False, "duplicate reply: every slot already decided", cmd)
        return out(True, "batch rejected", cmd, targets)
    wanted = ["1", "2"] if cmd == "ALL" else [cmd]
    ok, notes = [], []
    for s in wanted:
        v = slots.get(s)
        if not v:
            notes.append(f"slot {s} missing"); continue
        if v.get("status") != "ready":
            notes.append(f"slot {s} held ({v.get('hold_reason', 'not ready')})"); continue
        if v.get("decision") is not None:
            notes.append(f"slot {s} already {v['decision']} (duplicate reply)"); continue
        if now > cutoffs[s]:
            notes.append(f"slot {s} late (cutoff {cutoffs[s].strftime('%H:%M')})"); continue
        ep = state["episodes"].get(v["episode_id"], {})
        if ep.get("sha256") != em.get("hashes", {}).get(s) or ep.get("meta_version") != em.get("meta_versions", {}).get(s):
            notes.append(f"slot {s} changed since the email (hash/metadata mismatch): fresh approval required"); continue
        ok.append(s)
    if not ok:
        return out(False, "; ".join(notes) or "nothing to approve", cmd)
    return out(True, "approved" + (f" (skipped: {'; '.join(notes)})" if notes else ""), cmd, ok)


def apply_decision(state, batch_date, result, now):
    b = state["batches"][batch_date]
    for s in result["slots"]:
        v = b["slots"][s]
        ep = state["episodes"][v["episode_id"]]
        v["decision"] = "rejected" if result["command"] == "REJECT" else "approved"
        v["approval"] = {"provider_message_id": result["message_id"], "batch_id": b["batch_id"], "at": now.isoformat(),
                         "episode_id": v["episode_id"], "sha256": ep.get("sha256"), "meta_version": ep.get("meta_version"),
                         "command": result["command"]}
        ep["status"] = v["decision"]
    state["processed_messages"].append(result["message_id"])
    return state
