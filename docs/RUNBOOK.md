# Runbook

## Daily (owner)
Reply to the 11:10 email with one command on the first line: `อนุมัติทั้งหมด` or `อนุมัติ` / `APPROVE`, `อนุมัติ 1` / `APPROVE 1`,
`อนุมัติ 2` / `APPROVE 2`, or `ไม่อนุมัติ` / `REJECT`. Reply from karoonaiagent@gmail.com, in the same thread. Do not forward it.

## What is ignored on purpose
Replies that are forwarded, quoted-only, auto-replies, from any other address, failing DKIM/DMARC, outside the batch
thread, carrying an old batch ID, ambiguous (`approve please`, `APPROVE 1 2`), duplicates of an already decided slot,
or that arrive after a slot's cutoff. All of these are logged in state as `ignored_replies` with a reason.
If a package changes after the email (new SHA-256 or metadata version), the old approval does not carry over and the next email asks again.

## Alerts and fixes
| Alert | Fix |
|---|---|
| `reconnect needed` (Google) | Re-run `scripts/google_auth.py`, update `GOOGLE_REFRESH_TOKEN`. Causes: password change, access revoked, 6 months unused, or the consent screen set back to Testing. |
| `reconnect needed` (Facebook) | Generate a new system-user token (SETUP step 3), update `FB_PAGE_TOKEN`. |
| `produce has not run today` | Actions → `produce` → Run workflow. If schedules were disabled, re-enable each workflow (Actions tab → workflow → Enable). |
| scheduling problem / `uncertain` | The post key stays claimed so no duplicate is uploaded. Check the platform; if the video exists, set `platform_id` in state; otherwise reset the post to `held` and approve again next day. |
| quota exhausted (YouTube 403 `quotaExceeded` / `uploadLimitExceeded`) | Slot is held; it retries only with fresh approval on a later day. |

## Manual commands
`python -m stickman.cli plan|render --slot 1|register|send-approval|poll|verify|cleanup|analytics|watchdog|health`
(needs the same environment variables as the workflows; `STICKMAN_STATE_FILE=state.json` uses local state for dry runs).

## Story reserve
Put QC-approved manifests (same JSON format as `stickman/story/bank/*.json`) into the Drive folder
`tales-of-mr-stickman-private/stories/`. The showrunner skips anything used or too similar in the last 60 days.
