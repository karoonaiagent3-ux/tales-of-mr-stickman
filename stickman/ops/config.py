"""Settings: public defaults in config/settings.yaml, secrets and account IDs only from environment
(GitHub Actions secrets). Nothing private is ever written to the repository or to logs."""
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
BKK = timezone(timedelta(hours=7))


def load_settings(path=None):
    p = Path(path or os.environ.get("STICKMAN_SETTINGS", ROOT / "config" / "settings.yaml"))
    return yaml.safe_load(p.read_text())


def env(name, default=None, required=False):
    v = os.environ.get(name, default)
    if required and not v:
        raise RuntimeError(f"missing required secret {name}")
    return v


def now_utc():
    fake = os.environ.get("STICKMAN_FAKE_NOW")  # tests only
    if fake:
        return datetime.fromisoformat(fake).astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def bkk_today(now=None):
    return (now or now_utc()).astimezone(BKK).date()


def slot_time(date, hhmm):
    h, m = map(int, hhmm.split(":"))
    return datetime(date.year, date.month, date.day, h, m, tzinfo=BKK)


@dataclass
class Secrets:
    google_client_id: str | None
    google_client_secret: str | None
    google_refresh_token: str | None
    fb_page_id: str | None
    fb_page_token: str | None
    fb_app_id: str | None
    fb_app_secret: str | None
    yt_channel_id: str | None
    approver_email: str | None
    sender_email: str | None
    gemini_api_key: str | None
    google_yt_refresh_token: str | None = None

    @classmethod
    def from_env(cls):
        g = os.environ.get
        return cls(g("GOOGLE_CLIENT_ID"), g("GOOGLE_CLIENT_SECRET"), g("GOOGLE_REFRESH_TOKEN"),
                   g("FB_PAGE_ID"), g("FB_PAGE_TOKEN"), g("FB_APP_ID"), g("FB_APP_SECRET"),
                   g("YT_CHANNEL_ID"), g("APPROVER_EMAIL"), g("SENDER_EMAIL"), g("GEMINI_API_KEY"),
                   g("GOOGLE_YT_REFRESH_TOKEN"))
