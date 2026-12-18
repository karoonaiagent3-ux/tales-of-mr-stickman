"""Minimal Google REST clients (OAuth refresh, Gmail, Drive, YouTube Data/Analytics) using requests.

Authorization: one OAuth client (Desktop app type) in a Google Cloud project whose consent screen is set to
"In production" so refresh tokens do not expire after 7 days (Testing status issues 7-day tokens).
The refresh token is minted once by scripts/google_auth.py and stored only as a GitHub Actions secret.
Access tokens are minted on every run and never logged.
"""
import base64
import json
import os
import time
from pathlib import Path

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/drive.appdata",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


class AuthError(RuntimeError):
    """authorization revoked/expired: hold actions and send a reconnect notice."""


class Google:
    def __init__(self, client_id, client_secret, refresh_token, session=None, yt_refresh_token=None):
        """yt_refresh_token: optional separate grant for a YouTube Brand Account channel; Gmail/Drive keep the main one."""
        self.cid, self.csec, self.rt = client_id, client_secret, refresh_token
        self.yt_rt = yt_refresh_token or refresh_token
        self.s = session or requests.Session()
        self._cache = {}  # refresh token -> (access token, expiry)

    @property
    def _tok(self):
        return self._cache.get(self.rt, (None, 0))[0]

    @_tok.setter
    def _tok(self, v):
        if v is None:
            self._cache.clear()

    def token(self, yt=False):
        rt = self.yt_rt if yt else self.rt
        tok, exp = self._cache.get(rt, (None, 0))
        if tok and time.time() < exp - 120:
            return tok
        r = self.s.post(TOKEN_URL, data=dict(client_id=self.cid, client_secret=self.csec, refresh_token=rt, grant_type="refresh_token"), timeout=30)
        if r.status_code in (400, 401):
            err = r.json().get("error", "")
            raise AuthError(f"Google authorization failed ({err}){' for YouTube' if yt and self.yt_rt != self.rt else ''}; reconnect required")
        r.raise_for_status()
        j = r.json()
        self._cache[rt] = (j["access_token"], time.time() + j.get("expires_in", 3600))
        if not yt:
            self.granted_scopes = j.get("scope", "")
        return j["access_token"]

    def h(self, extra=None, yt=False):
        d = {"Authorization": f"Bearer {self.token(yt)}"}
        d.update(extra or {})
        return d

    @staticmethod
    def _is_yt(url):
        return "youtube" in url

    def req(self, method, url, **kw):
        for attempt in range(4):
            r = self.s.request(method, url, headers=self.h(kw.pop("headers", None), yt=self._is_yt(url)), timeout=kw.pop("timeout", 60), **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt * 3)
                continue
            if r.status_code == 401:
                self._tok = None
                continue
            return r
        return r

    # ------------------------------------------------------------------ Gmail
    def gmail_send(self, raw_bytes, thread_id=None):
        body = {"raw": base64.urlsafe_b64encode(raw_bytes).decode()}
        if thread_id:
            body["threadId"] = thread_id
        r = self.req("POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages/send", json=body)
        r.raise_for_status()
        return r.json()  # {id, threadId, labelIds}

    def gmail_thread(self, thread_id):
        r = self.req("GET", f"https://gmail.googleapis.com/gmail/v1/users/me/threads/{thread_id}", params={"format": "full"})
        r.raise_for_status()
        return r.json()

    def gmail_message(self, mid, fmt="full"):
        r = self.req("GET", f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}", params={"format": fmt})
        r.raise_for_status()
        return r.json()

    def gmail_profile(self):
        r = self.req("GET", "https://gmail.googleapis.com/gmail/v1/users/me/profile")
        r.raise_for_status()
        return r.json()

    # ------------------------------------------------------------------ Drive (private storage + previews)
    def drive_folder(self, name, parent=None):
        q = f"name='{name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
        if parent:
            q += f" and '{parent}' in parents"
        r = self.req("GET", "https://www.googleapis.com/drive/v3/files", params={"q": q, "fields": "files(id,name)"})
        r.raise_for_status()
        f = r.json()["files"]
        if f:
            return f[0]["id"]
        meta = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
        if parent:
            meta["parents"] = [parent]
        r = self.req("POST", "https://www.googleapis.com/drive/v3/files", json=meta, params={"fields": "id"})
        r.raise_for_status()
        return r.json()["id"]

    def drive_upload(self, path, parent, mime="video/mp4", name=None):
        path = Path(path)
        meta = {"name": name or path.name, "parents": [parent]}
        r = self.req("POST", "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id,webViewLink,md5Checksum,size",
                     json=meta, headers={"X-Upload-Content-Type": mime, "X-Upload-Content-Length": str(path.stat().st_size)})
        r.raise_for_status()
        loc = r.headers["Location"]
        size = path.stat().st_size
        chunk = 16 * 1024 * 1024
        with open(path, "rb") as fh:
            off = 0
            while True:
                data = fh.read(chunk)
                end = off + len(data) - 1
                rr = self.s.put(loc, data=data, headers={"Content-Range": f"bytes {off}-{end}/{size}", **self.h()}, timeout=300)
                if rr.status_code in (200, 201):
                    return rr.json()
                if rr.status_code != 308:
                    rr.raise_for_status()
                off = end + 1

    def drive_share_reader(self, file_id, email):
        """share privately with exactly one Google identity (no public link)."""
        r = self.req("POST", f"https://www.googleapis.com/drive/v3/files/{file_id}/permissions",
                     params={"sendNotificationEmail": "false"}, json={"type": "user", "role": "reader", "emailAddress": email})
        r.raise_for_status()
        return r.json()

    def drive_delete(self, file_id):
        r = self.req("DELETE", f"https://www.googleapis.com/drive/v3/files/{file_id}")
        if r.status_code not in (204, 404):
            r.raise_for_status()
        return r.status_code

    def drive_exists(self, file_id):
        r = self.req("GET", f"https://www.googleapis.com/drive/v3/files/{file_id}", params={"fields": "id,trashed"})
        return r.status_code == 200 and not r.json().get("trashed")

    def drive_download(self, file_id, dest):
        r = self.req("GET", f"https://www.googleapis.com/drive/v3/files/{file_id}", params={"alt": "media"}, stream=True, timeout=600)
        r.raise_for_status()
        with open(dest, "wb") as fh:
            for c in r.iter_content(1 << 20):
                fh.write(c)
        return dest

    def drive_list(self, parent):
        r = self.req("GET", "https://www.googleapis.com/drive/v3/files", params={"q": f"'{parent}' in parents and trashed=false",
                                                                                "fields": "files(id,name,createdTime,size)", "pageSize": 1000})
        r.raise_for_status()
        return r.json()["files"]

    # appDataFolder: private durable state (never visible in the public repo)
    def appdata_get(self, name):
        r = self.req("GET", "https://www.googleapis.com/drive/v3/files", params={"spaces": "appDataFolder", "q": f"name='{name}'", "fields": "files(id,version)"})
        r.raise_for_status()
        f = r.json()["files"]
        if not f:
            return None, None, None
        fid = f[0]["id"]
        rr = self.req("GET", f"https://www.googleapis.com/drive/v3/files/{fid}", params={"alt": "media"})
        rr.raise_for_status()
        return fid, f[0].get("version"), rr.json()

    def appdata_put(self, name, data, fid=None):
        payload = json.dumps(data, ensure_ascii=False, indent=1).encode()
        if fid:
            r = self.req("PATCH", f"https://www.googleapis.com/upload/drive/v3/files/{fid}?uploadType=media&fields=id,version", data=payload,
                         headers={"Content-Type": "application/json"})
        else:
            boundary = "stkbound"
            meta = json.dumps({"name": name, "parents": ["appDataFolder"]})
            body = (f"--{boundary}\r\nContent-Type: application/json\r\n\r\n{meta}\r\n--{boundary}\r\nContent-Type: application/json\r\n\r\n").encode() + payload + f"\r\n--{boundary}--".encode()
            r = self.req("POST", "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,version", data=body,
                         headers={"Content-Type": f"multipart/related; boundary={boundary}"})
        r.raise_for_status()
        return r.json()

    # ------------------------------------------------------------------ YouTube
    def yt_channel(self):
        r = self.req("GET", "https://www.googleapis.com/youtube/v3/channels", params={"part": "id,snippet,status", "mine": "true"})
        r.raise_for_status()
        items = r.json().get("items", [])
        return items[0] if items else None

    def yt_upload(self, path, snippet, status, notify=False):
        path = Path(path)
        size = path.stat().st_size
        r = self.req("POST", "https://www.googleapis.com/upload/youtube/v3/videos",
                     params={"uploadType": "resumable", "part": "snippet,status", "notifySubscribers": str(notify).lower()},
                     json={"snippet": snippet, "status": status},
                     headers={"X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
        r.raise_for_status()
        loc = r.headers["Location"]
        chunk = 32 * 1024 * 1024
        off = 0
        with open(path, "rb") as fh:
            while off < size:
                fh.seek(off)
                data = fh.read(chunk)
                end = off + len(data) - 1
                rr = self.s.put(loc, data=data, headers={"Content-Range": f"bytes {off}-{end}/{size}", **self.h(yt=True)}, timeout=600)
                if rr.status_code in (200, 201):
                    return rr.json()
                if rr.status_code == 308:
                    rng = rr.headers.get("Range")
                    off = int(rng.split("-")[1]) + 1 if rng else 0
                    continue
                rr.raise_for_status()
        raise RuntimeError("upload ended without a video resource")

    def yt_set_thumbnail(self, video_id, jpg):
        with open(jpg, "rb") as fh:
            r = self.req("POST", "https://www.googleapis.com/upload/youtube/v3/thumbnails/set", params={"videoId": video_id}, data=fh.read(),
                         headers={"Content-Type": "image/jpeg"})
        return r.status_code, (r.json() if r.content else {})

    def yt_add_caption(self, video_id, srt_path, lang="en", name="English"):
        boundary = "capbound"
        meta = json.dumps({"snippet": {"videoId": video_id, "language": lang, "name": name, "isDraft": False}})
        body = (f"--{boundary}\r\nContent-Type: application/json\r\n\r\n{meta}\r\n--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n").encode() \
            + Path(srt_path).read_bytes() + f"\r\n--{boundary}--".encode()
        r = self.req("POST", "https://www.googleapis.com/upload/youtube/v3/captions", params={"uploadType": "multipart", "part": "snippet"}, data=body,
                     headers={"Content-Type": f"multipart/related; boundary={boundary}"})
        return r.status_code, (r.json() if r.content else {})

    def yt_video(self, video_id):
        r = self.req("GET", "https://www.googleapis.com/youtube/v3/videos", params={"part": "status,processingDetails,snippet,statistics,contentDetails", "id": video_id})
        r.raise_for_status()
        items = r.json().get("items", [])
        return items[0] if items else None

    def yt_analytics(self, channel_id, video_id, start, end):
        r = self.req("GET", "https://youtubeanalytics.googleapis.com/v2/reports", params={
            "ids": f"channel=={channel_id}", "startDate": start, "endDate": end, "filters": f"video=={video_id}",
            "metrics": "views,averageViewDuration,averageViewPercentage,estimatedMinutesWatched"})
        if r.status_code != 200:
            return None
        return r.json()
