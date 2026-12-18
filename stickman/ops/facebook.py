"""Facebook Page publishing through the official Graph API.

Full 2-3 minute episodes (over 90 s) cannot go through the Reels Publishing API (3-90 s limit per Meta's docs), so the
default path is the Page video endpoint: POST graph-video.facebook.com/{ver}/{page-id}/videos with the
chunked upload_phase flow (start/transfer/finish), published=false + scheduled_publish_time (10 min to 6 months ahead).
Requires a Page access token with pages_manage_posts, pages_read_engagement, pages_show_list (CREATE_CONTENT task).
"""
import os
import time
from pathlib import Path

import requests


class FBAuthError(RuntimeError):
    pass


class Facebook:
    def __init__(self, page_id, page_token, version="v25.0", app_id=None, app_secret=None, session=None):
        self.page, self.tok, self.v = page_id, page_token, version
        self.app_id, self.app_secret = app_id, app_secret
        self.s = session or requests.Session()
        self.g = f"https://graph.facebook.com/{version}"
        self.gv = f"https://graph-video.facebook.com/{version}"

    def _check(self, r):
        if r.status_code >= 400:
            try:
                err = r.json().get("error", {})
            except Exception:
                err = {}
            if err.get("code") in (190, 102) or err.get("type") == "OAuthException" and err.get("code") in (10, 200):
                raise FBAuthError(f"Facebook authorization problem: {err.get('message', '')[:200]}")
            raise RuntimeError(f"Graph API error {r.status_code}: {str(err)[:300]}")
        return r.json()

    def debug_token(self):
        """verifies token type, expiry (0 = never) and scopes. needs app id+secret."""
        if not (self.app_id and self.app_secret):
            return None
        r = self.s.get(f"{self.g}/debug_token", params={"input_token": self.tok, "access_token": f"{self.app_id}|{self.app_secret}"}, timeout=30)
        return self._check(r).get("data")

    def page_info(self):
        r = self.s.get(f"{self.g}/{self.page}", params={"fields": "id,name,link,fan_count", "access_token": self.tok}, timeout=30)
        return self._check(r)

    def upload_video(self, path, title, description, publish_ts=None, thumb=None):
        """chunked upload; returns video id. publish_ts None -> publish now."""
        path = Path(path)
        size = path.stat().st_size
        r = self.s.post(f"{self.gv}/{self.page}/videos", data={"upload_phase": "start", "file_size": size, "access_token": self.tok}, timeout=60)
        j = self._check(r)
        sess, vid = j["upload_session_id"], j["video_id"]
        start, end = int(j["start_offset"]), int(j["end_offset"])
        with open(path, "rb") as fh:
            while start < end:
                fh.seek(start)
                chunk = fh.read(end - start)
                for attempt in range(4):
                    rr = self.s.post(f"{self.gv}/{self.page}/videos", data={"upload_phase": "transfer", "upload_session_id": sess, "start_offset": start, "access_token": self.tok},
                                     files={"video_file_chunk": ("chunk", chunk, "application/octet-stream")}, timeout=600)
                    if rr.status_code < 500:
                        break
                    time.sleep(5 * (attempt + 1))
                jj = self._check(rr)
                start, end = int(jj["start_offset"]), int(jj["end_offset"])
        fin = {"upload_phase": "finish", "upload_session_id": sess, "access_token": self.tok, "title": title, "description": description}
        if publish_ts:
            fin.update(published="false", scheduled_publish_time=str(int(publish_ts)))
        files = None
        if thumb:
            files = {"thumb": ("thumb.jpg", open(thumb, "rb"), "image/jpeg")}
        rr = self.s.post(f"{self.gv}/{self.page}/videos", data=fin, files=files, timeout=300)
        self._check(rr)
        return vid

    def video_status(self, vid):
        r = self.s.get(f"{self.g}/{vid}", params={"fields": "id,status,published,permalink_url,length,scheduled_publish_time,created_time", "access_token": self.tok}, timeout=30)
        return self._check(r)

    def video_insights(self, vid):
        r = self.s.get(f"{self.g}/{vid}/video_insights", params={"access_token": self.tok}, timeout=30)
        if r.status_code != 200:
            return None
        return r.json().get("data")

    def delete_video(self, vid):
        r = self.s.delete(f"{self.g}/{vid}", params={"access_token": self.tok}, timeout=30)
        return r.status_code
