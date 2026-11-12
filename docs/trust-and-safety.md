# Trust and safety

This document describes how Motionile handles reports about shared videos and voices, how moderators act on them, how abusive usage is detected and limited, and the caps that keep spending under control. Decisions are recorded in [ADR 0056](adr/0056-spend-caps-and-admission-control.md). Email deliverability and the contact form are in [support.md](support.md).

## Contents

1. [Content reports](#1-content-reports)
2. [Voice misuse](#2-voice-misuse)
3. [Moderation queue](#3-moderation-queue)
4. [Actions](#4-actions)
5. [Owner notifications](#5-owner-notifications)
6. [Abuse controls](#6-abuse-controls)
7. [Admission: per-user caps and the spend cap](#7-admission-per-user-caps-and-the-spend-cap)
8. [Rate limits](#8-rate-limits)
9. [Permissions and audit](#9-permissions-and-audit)
10. [Settings](#10-settings)
11. [Content safety (Phase 13)](#11-content-safety-phase-13)

## 1. Content reports

`POST /v1/reports` (operation `reports_create_report`) reports a shared video by its share slug, the last part of its `/v/<slug>` link.

| Field       | Rules                                                                                                                                           |
| ----------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `shareSlug` | Required, `^[A-Za-z0-9_-]{10,32}$`                                                                                                              |
| `reason`    | Required: `sexual_content`, `violence`, `hate_or_harassment`, `misinformation`, `copyright`, `privacy`, `spam_or_scam`, `voice_misuse`, `other` |
| `details`   | Optional, 1 to 2000 characters                                                                                                                  |
| `email`     | Optional address for a follow-up, at most 254 characters                                                                                        |

- Signed-out reporters send a Turnstile token (action `report`) in `X-Turnstile-Token`. Signed-in reporters do not need Turnstile; their request passes the session CSRF check instead.
- The answer is always `202 {"status": "received"}`, whether the slug exists, is revoked, expired or blocked, or the report was a duplicate. A report never reveals more than the share page itself shows.
- Only live links (not revoked, not expired, not blocked, job completed) create a report. The report stores the share link, the job, the owner, the reporter's user ID (when signed in), the optional email and the IP.
- The same reporter (user or IP) reporting the same link again within a day while an earlier report is still open is not stored again.

## 2. Voice misuse

Voice misuse is reported against the shared video that uses the voice, with reason `voice_misuse`, through the same endpoint. The voices page offers a form that takes the link of the video (the web app extracts the slug) and sends the report signed in. Built-in voices belong to Motionile and other users' cloned voices are never visible, so a report always targets a video. The moderator sees in the report detail which voice the job used and whether it is a cloned voice, and can disable the share link, suspend the owner or apply limits. Deleting the voice itself stays with the voices admin tools.

## 3. Moderation queue

Admins with `moderation.manage` use `/v1/admin/moderation`:

| Method and path                               | Operation                             | Purpose                                                                              |
| --------------------------------------------- | ------------------------------------- | ------------------------------------------------------------------------------------ |
| `GET /reports?status&reason&cursor&limit`     | `admin_moderation_list_reports`       | Newest first, cursor-paginated                                                       |
| `GET /reports/{reportId}`                     | `admin_moderation_get_report`         | The report, the shared video (slug, link, job, title, voice, block state), the owner |
| `POST /reports/{reportId}/disable-share-link` | `admin_moderation_disable_share_link` | See below                                                                            |
| `POST /reports/{reportId}/suspend-owner`      | `admin_moderation_suspend_owner`      | See below                                                                            |
| `POST /reports/{reportId}/apply-limits`       | `admin_moderation_apply_limits`       | See below                                                                            |
| `POST /reports/{reportId}/dismiss`            | `admin_moderation_dismiss_report`     | Close without action                                                                 |
| `POST /users/{userId}/lift-limits`            | `admin_moderation_lift_limits`        | Remove a temporary limit                                                             |
| `POST /share-links/{shareLinkId}/unblock`     | `admin_moderation_unblock_share_link` | Lift a moderator block; a link the owner revoked stays revoked                       |

The owner summary shows the account status, the end of any active limit and how many other reports exist about the owner. Reading a report is audited because it contains the reporter's email and details.

## 4. Actions

Every action takes an optional `resolution` (1 to 2000 characters) that stays on the report for moderators. Actions are idempotent: repeating the same action on a report returns the report unchanged and sends nothing; a different action on a handled report answers `409 report_already_handled`.

- **Disable the share link.** Only for share-link reports (`409 report_action_not_applicable` otherwise). The generation share service sets `blocked_at`, `blocked_by` and `block_reason` on the link in the same transaction that closes the report (`actioned`, `share_link_disabled`). A blocked link is never served, the owner cannot create a new link for the job or re-share it (`409 share_blocked`, also over MCP), and the link is kept while blocked even after it expires.
- **Suspend the owner.** Goes through `UsersService.suspend`: the account becomes `suspended`, every session family is revoked and denied, and the domain event `user.suspended` is published after commit; the integrations module revokes the user's MCP grants and API keys with reason `user_suspended` when it handles the event. The last active super admin cannot be suspended. The report becomes `actioned`, `owner_suspended`.
- **Apply limits.** Pauses new videos for `hours` (1 to 720, default `abuse.auto_limit_hours`) through `users.AccountLimits`. The report becomes `actioned`, `limits_applied`.
- **Dismiss.** The report becomes `dismissed` with no action and no notice.

## 5. Owner notifications

Notices go through the notifications module after the transaction commits, to the owner's primary verified email (or WhatsApp when there is no email). They name the report's reason category and never the reporter, the details or the moderator's resolution.

| Template            | When                                       |
| ------------------- | ------------------------------------------ |
| `content_disabled`  | A share link was disabled                  |
| `account_suspended` | The account was suspended by this action   |
| `account_limited`   | A limit was applied, with the time it ends |

## 6. Abuse controls

- **Velocity detector.** `moderation.detect_job_velocity` runs every 10 minutes on the `default` queue. It looks at jobs created in the last hour and flags each user above `abuse.velocity_jobs_per_hour` with an `account` report (`source = system`, `reason = job_velocity`) at most once per day per user.
- **Automatic limits.** When `abuse.auto_limit_enabled` is on and the user has no active limit, the detector applies a limit for `abuse.auto_limit_hours` and sends `account_limited`. The report stays open for a moderator, who can lift the limit, keep it with `apply-limits`, suspend the owner or dismiss.
- **What a limit does.** A limited account cannot start jobs on the web or over MCP; every other feature keeps working. The refusal is `403 account_limited` with `limitedUntil` and the message: "New videos are paused on this account for a while because of unusual activity. Videos you already made stay available. Contact support if you think this is a mistake."

## 7. Admission: per-user caps and the spend cap

Every job passes `GenerationService._admit`, which calls the admission guard after the price and `maxCredits` checks and before anything is reserved. Refusals:

| Code                         | Status | When                                                                                                            | Extensions                                                           |
| ---------------------------- | ------ | --------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| `account_limited`            | 403    | A temporary limit is active                                                                                     | `limitedUntil`                                                       |
| `generation_paused`          | 503    | Today's LLM spend reached `limits.llm_daily_spend_micros_usd`                                                   | `resumesAt`, `Retry-After`                                           |
| `daily_job_limit_reached`    | 429    | The user started `limits.user_daily_jobs` jobs since UTC midnight                                               | `limit`, `resetsAt`, `Retry-After`                                   |
| `daily_credit_limit_reached` | 429    | Today's estimates of jobs that did not fail or get cancelled, plus this one, exceed `limits.user_daily_credits` | `limit`, `used`, `requested`, `remaining`, `resetsAt`, `Retry-After` |

User messages:

- `generation_paused`: "Motionile reached its capacity for today, so new videos are paused. Videos that are already running will finish. Try again after the time in resumesAt."
- `daily_job_limit_reached`: "You started the most videos allowed in one day. You can start more after the time in resetsAt."
- `daily_credit_limit_reached`: "This video would take you over the credits you can spend in one day. You can spend more after the time in resetsAt."

The spend cap sums `usage_records.cost_micros_usd` since UTC midnight (cached 60 seconds). The first refusal of the day raises the alert `generation.llm_spend_cap_reached` and emits the `GenerationPaused` metric. Running jobs finish. Creation resumes at the next UTC midnight or when the setting is raised. `CapsAdmission.status(session, user_id)` returns the remaining jobs and credits for the day, which MCP can show in `get_credits`.

## 8. Rate limits

| Policy             | Limit                                            |
| ------------------ | ------------------------------------------------ |
| `reports.create`   | 10/hour per IP and 30/day per user, fails closed |
| `moderation.write` | 60/hour per admin (every moderation action)      |

## 9. Permissions and audit

All moderation routes need `moderation.manage`. Audit actions: `moderation.reports.listed`, `moderation.report.read`, `moderation.share_link_disabled`, `moderation.owner_suspended`, `moderation.limits_applied`, `moderation.report_dismissed`, `moderation.limits_lifted`, `moderation.share_link_unblocked` (actor `admin`), `moderation.velocity_flagged` (actor `system`) and `users.suspend` from the users module. Metadata holds IDs, reasons and counts, never the reporter's email or details.

## 10. Settings

| Key                                 | Default | Meaning                                     |
| ----------------------------------- | ------- | ------------------------------------------- |
| `abuse.velocity_jobs_per_hour`      | 30      | Jobs per hour above which a user is flagged |
| `abuse.auto_limit_enabled`          | true    | Apply a limit automatically when flagged    |
| `abuse.auto_limit_hours`            | 24      | Length of an automatic or default limit     |
| `limits.user_daily_jobs`            | 50      | Jobs per user per UTC day, 0 for no cap     |
| `limits.user_daily_credits`         | 2000    | Credits per user per UTC day, 0 for no cap  |
| `limits.llm_daily_spend_micros_usd` | 0       | Global LLM spend per UTC day, 0 for no cap  |

Reports follow the retention rules in [db/retention.md](db/retention.md): open reports are never deleted automatically, handled reports go 2 years after `handled_at`.

## 11. Content safety (Phase 13)

Reports cover what people flag after the fact. Phase 13 adds checks before anything is stored or shown, owned by the `safety` module and specified in [safety.md](safety.md):

- **Moderation of everything that enters or leaves the system:** queries, edits, instructions, MCP inputs, generated storyboards, narration, captions and articles, memories, skills, knowledge chunks, web results, brand text, contact messages and report details. Report details (`content_report`) and contact messages are checked too: a block refuses them, a held report is stored for moderators.
- **Upload scanning:** ClamAV for every upload and the child-safety scanner for every user image, failing closed in production. A child-safety match suspends the account through `UsersService.suspend`, preserves the evidence under `legal-hold/` and follows [runbooks/child-safety.md](runbooks/child-safety.md); it never enters this moderation queue and is never shown to moderators.
- **The safety review queue** is separate from this report queue: held items go to `safety_reviews`, worked by `safety.review` holders under **Admin → Safety** ([runbooks/safety-operations.md](runbooks/safety-operations.md)), while user reports stay here. A held job waits for that review and fails with `safety_review_rejected` or `safety_review_expired`, releasing its credits.
- **Likeness and brand protection:** generated media never shows real people, logos or readable text, so a report about a generated person or brand in a scene image is a safety defect to raise with the `media` eval suite, not only a moderation action.
- **AI disclosure:** every video is labelled `ai_assisted` or `realistic_synthetic`, the label shows on the job, library and share pages, and publishing cannot remove a required label. A report that a published video lacks a label is checked against the target's `ai_disclosure_applied`.
- **Appeals** of safety decisions go through the support contact form and a second admin re-reads the review ([runbooks/safety-operations.md](runbooks/safety-operations.md#3-appeals)).
