# One-time setup (owner steps)

Everything below is free. Live publishing stays OFF (two locks: `publishing.live_enabled: false` in
`config/settings.yaml` and repo variable `STICKMAN_LIVE` unset) until steps 5 and 6 pass.

## 1. GitHub
1. Make the repository **public** (Settings → General → Danger zone → Change visibility). Standard GitHub-hosted runners
   are free only for public repositories; this pipeline uses roughly 3,000+ runner-minutes per month.
2. Settings → Secrets and variables → Actions → add the secrets listed in step 4. Never put them in files.
3. Keep Actions → General → "Read repository contents" as the default token permission.

What stays private even though the repo is public: unpublished stories (Drive `stories/` folder), media and previews
(Drive, shared only with the approver), approval data and state (Drive appDataFolder), all IDs and tokens (secrets).
No workflow uploads media as an artifact, and job logs print only episode IDs and statuses.

## 2. Google (sender mailbox, Drive storage, YouTube)
Use the Google account that manages the YouTube channel **@TalesOfMrStickman**. It also sends the approval email and
holds the private Drive storage (free 15 GB; one day of media is about 0.3 GB and is deleted after publishing).
A separate sender mailbox is optional. If you use one, it must also be a manager of the channel.

1. https://console.cloud.google.com → new project `tales-of-mr-stickman` (no billing account needed).
2. Enable: Gmail API, Google Drive API, YouTube Data API v3, YouTube Analytics API.
3. OAuth consent screen: User type **External**, add your address as a test user, add the scopes from
   `stickman/ops/google.py`, then click **Publish app → In production**. Do not leave it in Testing: Google issues
   7-day refresh tokens to Testing apps. An unverified production app shows a warning screen. That is fine for an app
   only you use ("Advanced → continue").
4. Credentials → Create OAuth client ID → **Desktop app**. Copy the client ID and secret.
5. On any computer: `pip install requests pyyaml && python scripts/google_auth.py CLIENT_ID CLIENT_SECRET`, sign in,
   pick the **Tales of Mr Stickman** channel when asked, and copy the printed refresh token.
6. YouTube Studio → Settings → Channel → Feature eligibility: verify the phone number (needed for custom thumbnails).

## 3. Meta (Facebook Page)
1. https://developers.facebook.com → My Apps → Create app → type **Business**. Add the "Facebook Login for Business"
   product. Add a privacy policy URL (you can use `docs/PRIVACY.md` on this public repo).
2. Permissions (Standard Access is enough for an app used only by its own admins on their own Page):
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `read_insights`.
3. Most durable token: business.facebook.com → Settings → Users → **System users** → add an Admin system user → assign
   the **Tales of Mr Stickman** Page with "Create content" → Generate token (choose the app, set expiry "Never",
   tick the 4 permissions). Alternative: Graph API Explorer user token → `python scripts/meta_page_token.py APP_ID APP_SECRET USER_TOKEN PAGE_ID`.
4. Switch the app to **Live** mode. Posts published by apps in Development mode may be visible only to people with roles on the app.

## 4. GitHub secrets
| Secret | Value |
|---|---|
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN` | from step 2 |
| `SENDER_EMAIL` | the Google account from step 2 |
| `APPROVER_EMAIL` | `karoonaiagent@gmail.com` (the only address whose replies count) |
| `YT_CHANNEL_ID` | the `UC…` ID of @TalesOfMrStickman (YouTube Studio → Settings → Channel → Advanced) |
| `FB_PAGE_ID`, `FB_PAGE_TOKEN`, `FB_APP_ID`, `FB_APP_SECRET` | from step 3 |
| `GEMINI_API_KEY` (optional) | free key from aistudio.google.com, used to write new stories. Without it the pipeline uses the private story queue/reserve. |

## 5. Validation (dry run, nothing public)
Actions → `watchdog` → Run workflow, then run `python -m stickman.cli health` locally with the same env.
It must show: the sender matches, the YouTube channel ID matches and its handle is `@TalesOfMrStickman`, the
Facebook page link is `facebook.com/TalesOfMrStickman`, Facebook `expires_at` is 0 (never), and the granted scopes
are all present. Then run `produce` → `approval` manually and reply to the email from karoonaiagent@gmail.com.

## 6. Owner-approved live tests (required before go-live)
1. YouTube: approve one episode in a dry-run day with `STICKMAN_LIVE=1` for that run only. Check that the upload is
   scheduled and becomes **public** at the slot. If it stays private, the API project needs Google's API Services
   audit (free form: https://support.google.com/youtube/contact/yt_api_form). A private upload does not pass.
2. Facebook: same run. Confirm the full 2–3 minute video posts on the Page through `/{page-id}/videos`
   and becomes public. The Reels API is not used because Meta limits API reels to 3–90 seconds.
3. Measure `FB_BUFFER_MIN` from the run log (upload time + poll interval + 10 min scheduling lead) and set it as a
   repo variable if it differs from 22.
4. When both pass, set `publishing.live_enabled: true` and repo variable `STICKMAN_LIVE=1`.
