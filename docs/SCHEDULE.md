# Production schedule (Asia/Bangkok, UTC+7, no daylight saving)

| Bangkok | UTC | Workflow | What happens |
|---|---|---|---|
| 07:40 | 00:40 | `produce` | Plan 2 stories, render both slots in parallel (one 4-vCPU runner each), QC, seal (SHA-256), upload private media to Drive, register. Failed slots become HELD with a reason. |
| 09:30 | 02:30 | `watchdog` | Alert if `produce` has not run today. |
| 11:00 | 04:00 | (target) | Both packages ready. |
| 11:10 | 04:10 | `approval` | One approval email, always sent (held slots listed with reasons). |
| 11:25 | 04:25 | `watchdog` | Alert if the approval email run is missing. |
| 11:15–19:20 every 5 min | 04:15–12:20 | `poll` | Verify replies, approve/reject, then upload approved episodes immediately with **native platform scheduling** (YouTube `publishAt`, Facebook `scheduled_publish_time`). |
| 18:48 / 19:11 | 11:48 / 12:11 | cutoffs | YouTube approval cutoffs for Episode 1 / Episode 2. |
| 18:36 / 18:59 | 11:36 / 11:59 | cutoffs | Facebook approval cutoffs (needs >=10 min scheduling lead + upload + poll interval; measured buffer `FB_BUFFER_MIN`=22). Shown in every email. |
| 18:58 | 11:58 | slot 1 | Episode 1 goes public on both platforms (platform-side timers). |
| 19:21 | 12:21 | slot 2 | Episode 2 goes public on both platforms. |
| 19:05, 19:35, 20:05, 22:05 | 12:05, 12:35, 13:05, 15:05 | `verify` + `cleanup` | Confirm public availability, record live links and actual times, delete media verified on both platforms. |
| 22:00 | 15:00 | `housekeeping` | 48 h maximum retention for any other private media; analytics. |
| every 20 days | | `keepalive` | Public heartbeat commit so GitHub does not disable schedules (60-day inactivity rule for public repos). |

GitHub cron runs can start late (often 5–20 min at busy times) and are best-effort. That is why the publish moment is
handled by YouTube/Facebook native scheduling, not by a cron firing at 18:58. Actual email send time and actual
publish times are recorded in state and reported; they are not claimed to be minute-perfect.
