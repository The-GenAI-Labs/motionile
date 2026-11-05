# 56. Spend caps and admission control

- Status: Accepted
- Date: 2026-11-04
- Refines: [ADR 0031](0031-predictable-charging.md), [ADR 0051](0051-bring-your-own-model-render-path.md)

## Context

Every video costs Motionile real money in model, voice and render spend before the user's credits are charged. A runaway script, a compromised account, an MCP client in a loop or a pricing mistake can spend far more in a day than planned. Phase 12 asks for per-user daily caps on jobs and credits, a global daily cap on LLM spend that pauses new work while letting running jobs finish, and temporary limits for accounts that the abuse detector or a moderator flags. The web app, the MCP tools and API keys all create jobs, so the checks must not depend on which door a request came through.

## Decision

- **One choke point.** Every job (create, revise, skill preview and custom render, web or MCP) goes through `GenerationService._admit`, which already holds the per-user creation lock. After the active-job limit, the price and the `maxCredits` check, and before the job row and the credit reservation, it calls the `JobAdmission` port (`admit(session, user_id, amount)`). `CapsAdmission` implements it. Nothing is reserved or written when it refuses.
- **Order of refusals.** `account_limited` (403) when `users.AccountLimits` holds a limit for the user; `generation_paused` (503 with `Retry-After` until the next UTC midnight) when the global cap is reached; `daily_job_limit_reached` (429) when the user already started `limits.user_daily_jobs` jobs since UTC midnight; `daily_credit_limit_reached` (429) when the estimates of the user's jobs since UTC midnight that were not failed or cancelled plus this estimate exceed `limits.user_daily_credits`. Each error carries the reset time (`resetsAt`, `resumesAt` or `limitedUntil`). A cap of 0 means no cap.
- **Global LLM spend.** The day's spend is `sum(usage_records.cost_micros_usd)` for rows created since UTC midnight, filtered on `created_at` only so it is an index-only scan of `ix_usage_records_created_at`. It is cached in Redis for 60 seconds. When it reaches `limits.llm_daily_spend_micros_usd` (> 0), new jobs and MCP submissions are refused; jobs already admitted keep running and finish. The first refusal of a UTC day raises the alert `generation.llm_spend_cap_reached` through `core/alerts.py` and emits the `GenerationPaused` metric; a Redis key keeps that to once a day. Creation resumes by itself on the next UTC day or as soon as an admin raises the setting.
- **Temporary limits live in Redis.** An account limit is a Redis key with a TTL equal to its duration (`users.AccountLimits`), set by the velocity detector or by the moderation action `apply-limits` and lifted by `POST /v1/admin/moderation/users/{userId}/lift-limits`. A longer limit is never shortened by a shorter one. No table holds them; the moderation report and the audit log record who applied them and why.
- **Velocity detector.** A periodic task (`moderation.detect_job_velocity`, every 10 minutes) finds users who started more than `abuse.velocity_jobs_per_hour` jobs in the last hour. It opens at most one `job_velocity` report per user per day and, when `abuse.auto_limit_enabled`, applies a limit for `abuse.auto_limit_hours` and emails the owner.

## Consequences

- MCP and web share the same caps without the MCP server knowing about them; MCP maps the new codes to `limit_exceeded` with the reset time as the next step.
- Spend from validation tools, captions and memory extraction counts toward the global cap but is not stopped by it; only new jobs are.
- The global cap lags real spend by at most 60 seconds plus the spend of jobs already running, so it is a brake, not an exact budget; AWS budgets remain the hard backstop.
- If Redis is lost, temporary limits are lost too; the open reports still show who needs a decision.
- Daily caps reset at UTC midnight, which is 05:30 in India; the reset time is always returned so the web app can show it in local time.
