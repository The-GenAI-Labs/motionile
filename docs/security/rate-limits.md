# Rate-limit review for launch

Reviewed on 2026-11-05 against `apps/server/src/motionile/core/ratelimit/policies.py`. Limits are Redis sliding windows run by one atomic Lua script (`core/ratelimit/sliding_window.lua`). Every `429` carries `Retry-After` and `RateLimit-*` headers. Policies named `auth.*`, `oauth.*`, `contact.create` and `reports.create` fail closed (`503 rate_limiter_unavailable`) when Redis is down; every other policy fails open with a warning log (`tests/unit/core/ratelimit/test_policies.py` pins both lists).

**Result: no default value changes.** Each policy fits the launch traffic below. Two policies have a documented override recipe in case the assistants' shared egress addresses behave differently from what their documentation says, and the review found no policy that blocks expected traffic.

## Launch traffic assumptions

| Source                        | Expected load                                                                                                                                                                                                                                                                                                                                                                                                                            |
| ----------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Public visitors               | Up to 200 at once. Public pages are static or ISR on Vercel, so most requests never reach the API. Browser calls to the API (share view counter, contact, reports) come from each visitor's own address.                                                                                                                                                                                                                                 |
| Signed-in users               | Up to 50 at once. A page issues a few queries, and polling adds about 20 requests a minute per open view (jobs and sources every 3 seconds, voices every 4 seconds).                                                                                                                                                                                                                                                                     |
| Vercel server rendering       | Server components call the API from Vercel's shared egress. Signed-in pages forward the user's cookie, so they count against that user. Public catalog and product reads use `catalog.read`; the share page sends `X-Motionile-Internal` and skips `share.view`.                                                                                                                                                                         |
| Claude (web, desktop, mobile) | Every remote connection comes from Anthropic's egress range `160.79.104.0/21`, not the user's device (`research12-connectors.md` A1). Claude uses the CIMD client when the authorization server metadata advertises `client_id_metadata_document_supported: true` and `none`, which Motionile does; otherwise it registers a new DCR client on every fresh connection (A2). Refreshes happen on `401` and up to 5 minutes before expiry. |
| ChatGPT                       | Calls come from the prefixes published at `https://openai.com/chatgpt-connectors.json` (B1). It prefers CIMD and registers through DCR once per connection otherwise (B2).                                                                                                                                                                                                                                                               |
| Mobile networks in India      | Carrier-grade NAT puts many users behind one IPv4 address. This matters for the per-IP auth limits.                                                                                                                                                                                                                                                                                                                                      |

## Review

"Verdict" is one of: keep, keep and watch (the alarm or the support inbox is the signal; the override recipe is below).

### Authentication and session

| Policy                 | Limit                                            | Expected use                                  | Verdict                                                                                                                                                                                                                            |
| ---------------------- | ------------------------------------------------ | --------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `auth.register`        | 3/hour per IP, 3/hour per identifier             | A few sign-ups an hour at launch              | Keep and watch. CGNAT can put two new users behind one address within an hour, but the limit also bounds account farming now that welcome credits exist (`onboarding.welcome_credits`). Raise the IP rule only if support sees it. |
| `auth.login`           | 5/min per IP and identifier, 30/hour per IP      | One or two sign-ins per user per day          | Keep. The per-identifier rule stops guessing; 30/hour per IP leaves room for a shared office or CGNAT address.                                                                                                                     |
| `auth.otp.send`        | 1/min and 5/hour per destination, 15/hour per IP | One code per sign-in                          | Keep. Each WhatsApp code costs money.                                                                                                                                                                                              |
| `auth.otp.verify`      | 5 per 5 minutes per identifier                   | One attempt, sometimes two                    | Keep. Matches the five-attempt code budget.                                                                                                                                                                                        |
| `auth.refresh`         | 30/min per session family                        | One every 15 minutes per tab, Web Lock shared | Keep.                                                                                                                                                                                                                              |
| `auth.password.change` | 5/hour per user                                  | Rare                                          | Keep.                                                                                                                                                                                                                              |
| `consents.write`       | 10/hour per user                                 | Once per legal version                        | Keep.                                                                                                                                                                                                                              |

### General API

| Policy         | Limit                                          | Expected use                                                                                | Verdict                                                                                                                                      |
| -------------- | ---------------------------------------------- | ------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `api.default`  | 120/min per user; 60/min per IP when anonymous | About 20 to 40 a minute for an active user with two polling views; anonymous calls are rare | Keep. A user with five polling tabs reaches about 100 a minute, still under the limit.                                                       |
| `catalog.read` | 600/min per IP                                 | ISR revalidation from Vercel and browser catalog reads                                      | Keep and watch. All Vercel regeneration shares the egress addresses; ISR regenerates a page at most once per window, far below 600 a minute. |

### Generation, media and skills

| Policy                                              | Limit                                 | Verdict                                                                     |
| --------------------------------------------------- | ------------------------------------- | --------------------------------------------------------------------------- |
| `jobs.create`                                       | 5/min per user, at most 2 active jobs | Keep. The active-job cap and the daily caps (ADR 0056) are the real bound.  |
| `jobs.write`                                        | 30/min per user                       | Keep. Storyboard editing is interactive.                                    |
| `render.create`                                     | 10/hour per user                      | Keep. Test bed only (`render.testbed` permission).                          |
| `media.session`, `media.upload`                     | 60/min, 30/hour per user              | Keep.                                                                       |
| `voices.clone`, `voices.upload`                     | 10/hour, 60/hour per user             | Keep.                                                                       |
| `music.write`                                       | 20/hour per user                      | Keep. Admin only.                                                           |
| `skills.write`, `skills.validate`, `skills.try`     | 20/hour, 30/min, 10/hour              | Keep. `skills.try` starts a paid preview job.                               |
| `memory.write`, `knowledge.write`, `feedback.write` | 60/hour, 30/hour, 30/hour             | Keep. `knowledge.write` also bounds outbound fetches of user-supplied URLs. |
| `prompts.write`                                     | 20/hour per user                      | Keep. Admin only.                                                           |

### Sharing, publishing and billing

| Policy                                     | Limit                              | Verdict                                                                             |
| ------------------------------------------ | ---------------------------------- | ----------------------------------------------------------------------------------- |
| `share.view`                               | 120/min per IP                     | Keep. The Vercel server skips it with the internal secret; browsers do not call it. |
| `share.count`                              | 60/min per IP                      | Keep. One call per first play.                                                      |
| `share.manage`                             | 30/hour per user                   | Keep.                                                                               |
| `publishing.publish`, `publishing.write`   | 30/hour, 60/hour per user          | Keep.                                                                               |
| `publishing.oauth`, `publishing.limits`    | 20/hour, 120/hour per user         | Keep.                                                                               |
| `publishing.generate`, `publishing.render` | 120/hour, 30/min per user          | Keep.                                                                               |
| `publishing.callbacks`                     | 120/min per IP, 3,000/min globally | Keep. Signed Meta and Threads callbacks.                                            |
| `publishing.callback_status`               | 60/min per IP                      | Keep.                                                                               |
| `billing.order.create`                     | 10/min per user                    | Keep. Idempotency keys make retries free.                                           |
| `webhooks.razorpay`                        | 600/min globally                   | Keep. Razorpay retries with backoff; a dropped delivery is retried and reconciled.  |
| `webhooks.ses`                             | 300/min per IP, 1,200/min globally | Keep. A bounce storm larger than this is retried by SNS.                            |

### OAuth authorization server and MCP

| Policy                | Limit                                     | Expected use                                                                                                                                                         | Verdict                                                                                                                                                                                                                                                 |
| --------------------- | ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `oauth.metadata`      | 1,200/min per IP                          | Claude caches discovery for about 5 minutes; ChatGPT similar                                                                                                         | Keep.                                                                                                                                                                                                                                                   |
| `oauth.register`      | 20/hour per IP, 500/hour globally         | Claude and ChatGPT use CIMD with Motionile's metadata, so DCR comes from other clients (Claude Code without CIMD, IDEs, the MCP Inspector) on the user's own address | Keep and watch. If Claude or ChatGPT fall back to DCR, all their users share a few egress addresses and the 21st connection in an hour from one address is refused. Override recipe below. The global rule bounds table growth at 12,000 clients a day. |
| `oauth.authorize`     | 30/min and 300/hour per IP                | The user's browser, once per connection                                                                                                                              | Keep.                                                                                                                                                                                                                                                   |
| `oauth.token`         | 300/min per IP                            | Code exchange once per connection; refresh about once an hour per connected user (one-hour access tokens), all from the assistants' egress                           | Keep and watch. 50 connected users make about one call a minute; one egress address reaches 300/min only at about 18,000 connected users. Re-key by `client_id` before that.                                                                            |
| `oauth.revoke`        | 60/min per IP                             | Rare                                                                                                                                                                 | Keep.                                                                                                                                                                                                                                                   |
| `integrations.write`  | 30/hour per user                          | Consent, keys and grant edits                                                                                                                                        | Keep.                                                                                                                                                                                                                                                   |
| `mcp.read`            | 600/hour per principal (grant or API key) | Every tool call. A video polled every 10 seconds for 5 minutes is 30 calls; a long conversation stays under 200 an hour                                              | Keep.                                                                                                                                                                                                                                                   |
| `mcp.submit`          | 10/hour per principal                     | A few spending calls per conversation                                                                                                                                | Keep. Spending tools also take `jobs.create`, the daily credit limit of the grant and the per-user daily caps.                                                                                                                                          |
| `mcp.validate`        | 60/hour per principal                     | The bring-your-own-model loop validates a storyboard a few times; each call runs the guard model                                                                     | Keep.                                                                                                                                                                                                                                                   |
| `mcp.validate_scenes` | 20/hour per principal                     | One sandbox check per scene-module draft                                                                                                                             | Keep. Each call holds a render slot for up to a minute.                                                                                                                                                                                                 |

### Trust and support

| Policy             | Limit                           | Verdict                                         |
| ------------------ | ------------------------------- | ----------------------------------------------- |
| `reports.create`   | 10/hour per IP, 30/day per user | Keep. Turnstile also guards signed-out reports. |
| `contact.create`   | 5/hour per IP                   | Keep. Turnstile always required.                |
| `moderation.write` | 60/hour per user                | Keep. Moderators only.                          |
| `support.write`    | 120/hour per user               | Keep. Support staff only.                       |

## What the review did not change, and why

- **Per-principal MCP limits** stay per grant or API key. A user with several keys gets several budgets, but the per-user `jobs.create`, the two-active-jobs cap and the daily job and credit caps (`limits.user_daily_jobs`, `limits.user_daily_credits`) bound the total.
- **The MCP endpoint has no per-IP limit before authentication.** A missing or malformed token is answered with a `401` before any database call. A well-formed but unknown `mtl_` key costs one indexed lookup. This is listed as a residual risk in [`threat-model.md`](threat-model.md); the WAF fronts only CloudFront, so the plan is a Caddy or application-level limit on failed bearer authentication if abuse shows up in the MCP 5xx and latency alarms.

## Override recipe

`RATE_LIMIT_OVERRIDES` (JSON, read by `RateLimitSettings`) replaces the limit and window of every rule of a policy, in the order the policy lists its rules. It is not in `deploy/parameters.csv`; add it there as an `owner` parameter if it is needed in production. Examples:

```bash
RATE_LIMIT_OVERRIDES='{"oauth.register":[{"limit":120,"window_seconds":3600},{"limit":500,"window_seconds":3600}]}'
RATE_LIMIT_OVERRIDES='{"auth.register":[{"limit":10,"window_seconds":3600},{"limit":3,"window_seconds":3600}]}'
```

An override with the wrong number of rules or an unknown policy name stops the process at startup (`apply_overrides`, `resolve_policies`).

## Changes for `docs/context.md`

The rate-limit table in `docs/context.md` §7 is out of date. Replace `mcp.submit | 10/hour per API key` with the per-principal MCP rows and add the `oauth.*`, `integrations.write`, `reports.create`, `contact.create`, `webhooks.ses`, `moderation.write`, `support.write` and `consents.write` rows exactly as listed above.
