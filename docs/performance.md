# Performance

How Motionile keeps its pages fast, its bundles small, its queries indexed and its launch capacity proven. Phase 12 owns this file. The sections are independent: "Web budgets", "Database" and "Load test" belong to the performance work, "Capacity" to the infrastructure work.

## Web budgets

### Lighthouse CI

The `lighthouse` job in `.github/workflows/ci.yml` starts the CI stack (`start-stack` with the API, migrations and the seeded catalog), serves the production build of the web app on port 3000 exactly as the e2e job does, and runs Lighthouse CI (`@lhci/cli` 0.15.1, Lighthouse 12.6.1) twice:

| Config                               | Form factor                                                        | Pages                                                                                                                                                                         |
| ------------------------------------ | ------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `apps/web/lighthouserc.json`         | Mobile (Lighthouse default, simulated slow 4G and 4x CPU slowdown) | `/`, `/pricing`, `/explore`, `/explore/education`, `/explore/education/mathematics`, `/explore/education/mathematics/linear-equations`, `/integrations/mcp`, `/legal/privacy` |
| `apps/web/lighthouserc.desktop.json` | Desktop preset                                                     | `/`, `/pricing`, `/explore`, the topic page, `/integrations/mcp`                                                                                                              |

Each page is measured three times and the median run is asserted. Any failed assertion fails the job, and `ci-ok` requires the job.

| Assertion                      | Budget                     | Why                                                                                                                                                                                                                            |
| ------------------------------ | -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `largest-contentful-paint`     | at most 2,500 ms (median)  | Core Web Vitals "good" threshold                                                                                                                                                                                               |
| `cumulative-layout-shift`      | at most 0.1 (median)       | Core Web Vitals "good" threshold                                                                                                                                                                                               |
| `total-blocking-time`          | at most 200 ms (median)    | Lab proxy for INP. Lighthouse only computes `interaction-to-next-paint` in timespan mode, which Lighthouse CI does not run; web.dev calls TBT a reasonable proxy, not a substitute. Field INP comes from real-user monitoring. |
| `categories:accessibility`     | score 1 in every run       | Every automated accessibility audit passes                                                                                                                                                                                     |
| `resource-summary:script:size` | per route group, see below | JavaScript the browser actually downloads for the route, which works whatever chunk names Turbopack picks                                                                                                                      |

Per-route script budgets (compressed transfer size of every script the page loads):

| Routes                            | Budget (bytes) |
| --------------------------------- | -------------- |
| `/`, `/legal/privacy`             | 330,000        |
| `/pricing`, `/integrations/mcp`   | 350,000        |
| `/explore` and every catalog page | 340,000        |

The budgets were set from the last production build that could be measured locally, where every public page loaded about 287,000 bytes of compressed JavaScript at hydration (shared root chunks of about 135,000 bytes plus the root, public and page layouts). Once the first CI run reports the real numbers, tighten each budget to about 10 percent above the measured median.

The SEO category is not asserted by Lighthouse: SEO is checked by the unit tests in `apps/web/tests/unit/structured-data.test.tsx` and `seo.test.ts` and by the Playwright public-page suite, which know the expected canonical URLs, structured data and the production-only indexing rules.

Reports are written to `apps/web/lighthouse-reports/{mobile,desktop}` and uploaded as the `lighthouse-reports` artifact; they are never sent to the public temporary storage. Run it locally against a production build:

```bash
NEXT_PUBLIC_SITE_URL=http://localhost:3000 pnpm --filter @motionile/web build
NEXT_PUBLIC_SITE_URL=http://localhost:3000 pnpm --filter @motionile/web start &
cd apps/web && pnpm dlx @lhci/cli@0.15.1 autorun --config=lighthouserc.json
```

### What public pages load

The first CI run found every public page loading about 322,000 to 394,000 bytes of compressed JavaScript, because the root layout mounted the signed-in providers on every page: the TanStack Query client imported `ApiError`, which pulls in Axios, Zod and the whole generated API contract, next to sonner, the Radix tooltip and popper, nuqs and the menu sheet. Prefetched links into `/login` and `/create` added the auth area's chunks on top. The layout now keeps them apart:

- The root layout mounts no providers. `src/app/providers.tsx` wraps only the `(auth)`, `(user)` and `(super-admin)` layouts.
- `(public)/layout.tsx` mounts `PublicSessionRuntime`, which follows the cross-tab sign-out and expiry broadcasts like `SessionRuntime` but needs no query client (the redirect reloads the page and drops the cache).
- A public leaf that uses TanStack Query is wrapped in `QueryProvider` by its page (deletion status, report dialog), so only that page loads the API stack.
- The mobile menu sheet, the explore search results and the next page of topics load on demand, and links from public pages into the auth or signed-in area set `prefetch={false}`.
- Error boundaries and the menu trigger style their buttons with `buttonVariants` instead of `Button`, so Radix `Slot` and `tailwind-merge` stay out of pages that do not otherwise need them.

Compressed script transfer per page, measured on a production build served by `next start` with the catalog and products of a stub API (the same build settings as the CI job):

| Page                                              | Before  | After   |
| ------------------------------------------------- | ------- | ------- |
| `/`                                               | 327,012 | 193,058 |
| `/pricing`                                        | 393,707 | 193,058 |
| `/explore`                                        | 330,973 | 191,673 |
| `/explore/education`                              | 326,973 | 192,114 |
| `/explore/education/mathematics`                  | 326,973 | 192,114 |
| `/explore/education/mathematics/linear-equations` | 393,668 | 192,114 |
| `/integrations/mcp`, `/legal/privacy`             | 322,272 | 176,991 |

About 151,000 bytes of every page are the framework's shared root chunks (React DOM, the Next.js runtime and router, the Turbopack runtime and `instrumentation-client.ts`). `/` and `/pricing` also download the chunks of the page their visible links prefetch, after the page has loaded.

What the simulated mobile metrics are made of (Lantern charges every request and script evaluation that finished before the observed paint to LCP, at 1.6 Mbps and a 150 ms round trip):

- The same pages served without any script reach an LCP of about 1.9 to 2.2 seconds; the remainder of LCP is the JavaScript above. The two preloaded variable fonts (`Geist-Variable.woff2` and `GeistMono-Variable.woff2`, about 143,000 bytes together, every glyph) are part of the critical bytes too. Dropping the preloads does not help: fonts discovered through the stylesheet are requested at the highest priority, which Lantern treats as render blocking, so FCP rose from about 0.8 to 1.3 to 1.7 seconds without improving LCP.
- Evaluating the generated contract (`packages/api-contract/src/generated/zod.gen.ts`, 1,139 Zod schemas) takes about 230 ms in Node at full speed, and four times that under Lighthouse's CPU slowdown. Any page that imports `ApiError`, the query client or a feature API pays it during hydration, so public pages load it only inside a leaf that needs it.

### Bundle-size budgets

`pnpm --filter @motionile/web run size` runs `size-limit` 14.2.0 with `@size-limit/file` (Brotli) over the build output, configured in `apps/web/.size-limit.js`. Next.js 16 no longer prints route sizes and Turbopack chunk names are content hashes, so the per-route budgets live in Lighthouse and `size-limit` guards the totals:

| Entry                                                          | What it measures                                                                                                                                                                                                                        |
| -------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Shared JavaScript loaded by every page                         | `rootMainFiles` from `.next/build-manifest.json`                                                                                                                                                                                        |
| Polyfills for legacy browsers                                  | `polyfillFiles` (loaded only by browsers without module support)                                                                                                                                                                        |
| Every client JavaScript chunk                                  | everything under `.next/static/chunks`, including lazy chunks                                                                                                                                                                           |
| Every stylesheet                                               | every CSS file the build emits                                                                                                                                                                                                          |
| Studio editor beyond the signed-in layout, lazy parts included | the chunks `/studio/[projectId]` loads on top of the `(user)` layout (from its `page_client-reference-manifest.js`) plus its `next/dynamic` chunks (`react-loadable-manifest.json`): timeline, preview, export dialog and shortcut help |

Each limit sits about 10 percent above the size measured when it was set. The Studio editor entry was set at 95 kB from 86.35 kB measured on the Phase 21 build; the editor is a signed-in page, so Lighthouse CI cannot reach it and this entry is its per-route budget. Raise a limit only with the change that needs it and say why in the pull request; never raise it to make an unrelated change pass.

## Database

### Method

The review ran on 2026-11-04 against a local `pgvector/pgvector:0.8.7-pg17-trixie` container started with `shared_preload_libraries=pg_stat_statements` and `pg_stat_statements.track=top`, migrated to revision `0009` and seeded to launch-scale volumes: 20,000 users, 300,000 jobs (one heavy user with 5,000), 300,000 storyboards, 3,000,000 job events, 1,500,000 usage records, 540,000 ledger rows, 300,000 reservations, idempotency records and audit entries, 39,000 publications with 117,000 targets, 1,800 topics and 1,500,220 procrastinate jobs (2.7 GB). Every hot query was translated from its SQLAlchemy statement and run with `EXPLAIN (ANALYZE, BUFFERS)`. Timings below are from a cold cache on a busy laptop, so read them for the plan shape and the buffers, not as production latencies. The script, seed and raw plans are reproducible from the statements in this section.

`pg_stat_statements` in each environment:

- Local Compose: the development Postgres starts with `shared_preload_libraries=pg_stat_statements` (Capacity section); run `CREATE EXTENSION IF NOT EXISTS pg_stat_statements;` once in the database.
- Neon: run `CREATE EXTENSION IF NOT EXISTS pg_stat_statements;`. Statistics reset whenever the compute suspends or restarts.
- RDS: the parameter group sets `shared_preload_libraries` (static, applied on reboot), then run `CREATE EXTENSION` in the database.
- The extension is created by an operator, not by a migration, so test containers do not depend on the preload. The top statements by total time: `SELECT calls, round(total_exec_time) AS total_ms, round(mean_exec_time, 2) AS mean_ms, rows, query FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 25;`.

### Findings

| Query                                                                            | Where                                                           | Before                                                                                                                           | After the Phase 12 indexes                                                  |
| -------------------------------------------------------------------------------- | --------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| Job list, newest first                                                           | `generation/repository.py` `page`                               | index scan `ix_jobs_user_id_created_at_id`, 21 rows                                                                              | unchanged                                                                   |
| Job list filtered by status                                                      | same, `status` filter                                           | walks every job of the user and filters (168 ms for the heavy user)                                                              | `ix_jobs_user_id_status_created_at_id`, 21 rows read                        |
| Library page                                                                     | `generation/library_repository.py`                              | walks the user's jobs and filters `completed` (93 ms)                                                                            | `ix_jobs_user_id_status_created_at_id` plus two index probes per row        |
| Job detail, storyboard, scenes, events replay                                    | `generation/repository.py`                                      | primary key, `uq_storyboards_job_id_version`, `ix_job_events_job_id_id`                                                          | unchanged                                                                   |
| Active job count and jobs today                                                  | `count_active`, daily job cap                                   | `ix_jobs_user_id_active`, `ix_jobs_user_id_created_at_id`                                                                        | unchanged                                                                   |
| Explore pages, catalog paths, topic search                                       | `catalog/repository.py`                                         | `ix_topics_category_id_sort_order`; trigram indexes; 1,800 topics                                                                | unchanged (catalog paths is now one topic query, see N+1)                   |
| Wallet lock, lots in consumption order, reservation by reference, ledger history | `credits/repository.py`                                         | primary key, `ix_credit_lots_user_id_consumption`, `uq_credit_reservations_active_ref`, `ix_credit_ledger_user_id_created_at_id` | unchanged                                                                   |
| Idempotency claim and purge                                                      | `core/idempotency.py`                                           | `uq_idempotency_records_scope_user_id_key` arbiter; `ix_idempotency_records_expires_at`                                          | unchanged                                                                   |
| Publications list                                                                | `publishing/publication_repository.py`                          | `ix_publications_user_id_created_at` plus an incremental sort on `id`                                                            | `ix_publications_user_id_created_at_id`, no sort                            |
| Admin user list and audit log                                                    | `users`, `audit`                                                | `ix_users_created_at_id`, `ix_audit_log_created_at_id`                                                                           | unchanged                                                                   |
| Admin job list, unfiltered and by status                                         | `generation/admin_repository.py` `page`                         | parallel sequential scan of `jobs` and a top-N sort (250 ms, 158 ms)                                                             | `ix_jobs_created_at_id`, `ix_jobs_status_created_at_id`                     |
| Admin outcomes by day                                                            | `admin_repository.py` `outcomes`, `cost_totals`, `scene_totals` | parallel sequential scan of `jobs` (159 ms)                                                                                      | bitmap scan of `ix_jobs_completed_at`                                       |
| Stalled job sweeper                                                              | `generation/sweeper_repository.py` `stalled`                    | walks `pk_jobs` in id order across every job (8.5 s, 7,900 buffers)                                                              | `ix_jobs_in_flight_id`, 100 rows read                                       |
| Expired and unresumed approval sweepers                                          | `expired_approvals`, `unresumed_approvals`                      | walks `pk_jobs` (27 s for `unresumed_approvals`, 320,000 buffers): `ix_jobs_status_updated_at` excludes `awaiting_approval`      | `ix_jobs_awaiting_approval_id`                                              |
| Cancelling sweeper                                                               | `cancelling`                                                    | bitmap scan of `ix_jobs_user_id_active`                                                                                          | unchanged                                                                   |
| Publishing scheduler                                                             | `due_scheduled`                                                 | `ix_publications_scheduled_at`                                                                                                   | unchanged                                                                   |
| Publishing stalled-target sweeper                                                | `stalled_targets`                                               | parallel sequential scan of `publication_targets` (5.8 s): `pending` is outside `ix_publication_targets_status_last_attempt_at`  | bitmap scans of `ix_publication_targets_sweep_updated_at_id`                |
| Stale reservation sweep                                                          | `credits`                                                       | `ix_credit_reservations_expires_at`                                                                                              | unchanged                                                                   |
| Global LLM spend today (the Phase 12 spend cap)                                  | cost controls                                                   | parallel sequential scan of `usage_records` (6.5 s, 37,500 buffers)                                                              | index-only scan of `ix_usage_records_created_at` (covers `cost_micros_usd`) |
| Per-user spend today                                                             | per-user caps                                                   | `ix_usage_records_user_id_created_at`                                                                                            | unchanged                                                                   |
| Job velocity across users in the last hour                                       | abuse detector                                                  | full scan of `ix_jobs_user_id_created_at_id` (360 ms)                                                                            | range scan of `ix_jobs_created_at_id`                                       |
| Procrastinate fetch and queue depth                                              | worker, `ops.publish_queue_depths`                              | procrastinate's own indexes (`procrastinate_jobs_id_lock_idx_v1`)                                                                | unchanged                                                                   |
| Share page lookup, usage of one job                                              | share, admin job detail                                         | `uq_share_links_slug`, `ix_usage_records_job_id`                                                                                 | unchanged                                                                   |

### Indexes added in Phase 12

The Phase 12 migration (`20261104_0010`) adds these indexes; `docs/db/schema.md` lists each with the query it serves.

| Name                                         | Table                 | Columns                                  | Predicate                                                                 | Serves                                                                                                                         |
| -------------------------------------------- | --------------------- | ---------------------------------------- | ------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| `ix_jobs_user_id_status_created_at_id`       | `jobs`                | `user_id, status, created_at, id`        | none                                                                      | job list with a status filter, library                                                                                         |
| `ix_jobs_created_at_id`                      | `jobs`                | `created_at, id`                         | none                                                                      | admin job list, job-velocity detector                                                                                          |
| `ix_jobs_status_created_at_id`               | `jobs`                | `status, created_at, id`                 | none                                                                      | admin job list filtered by status                                                                                              |
| `ix_jobs_completed_at`                       | `jobs`                | `completed_at`                           | `completed_at IS NOT NULL`                                                | admin outcomes, cost and scene statistics                                                                                      |
| `ix_jobs_in_flight_id`                       | `jobs`                | `id`                                     | `status NOT IN ('completed', 'failed', 'cancelled', 'awaiting_approval')` | stalled-job sweeper (ordered by id)                                                                                            |
| `ix_jobs_awaiting_approval_id`               | `jobs`                | `id`                                     | `status = 'awaiting_approval'`                                            | expired and unresumed approval sweepers                                                                                        |
| `ix_publication_targets_sweep_updated_at_id` | `publication_targets` | `updated_at, id`                         | `status IN ('pending', 'uploading', 'publishing', 'unknown')`             | publishing stalled-target sweeper                                                                                              |
| `ix_usage_records_created_at`                | `usage_records`       | `created_at` `INCLUDE (cost_micros_usd)` | none                                                                      | global daily LLM spend cap, usage retention                                                                                    |
| `ix_publications_user_id_created_at_id`      | `publications`        | `user_id, created_at, id`                | none                                                                      | publications list keyset pages; replaces `ix_publications_user_id_created_at`, which a later migration drops (expand/contract) |

### N+1 patterns removed

A scan of every `for` loop and comprehension in `modules/` that awaits a query found three on read paths, all fixed in Phase 12 and covered by `apps/server/tests/integration/test_batched_reads.py`, which counts the statements:

- `AccessService.roles()` (admin roles page) ran two queries per role; it now runs `permission_keys_by_role` and `user_counts_by_role`, one query each.
- The admin user search (`GET /v1/admin/users`) ran two queries per listed user; it now runs `primary_contacts_by_user` and `roles_by_user` for the page.
- `CatalogRepository.paths()` (the sitemap and `GET /v1/catalog/paths`) ran one topic query per subcategory; it now loads every active topic of the listed subcategories in one query.

Loops that remain are bounded by design: per-target credit holds and transitions in publishing (each needs its own conditional update and row lock), optimistic per-row catalog reordering, upserts of a storyboard's scenes (at most 12), refreshes after inserting a publication's targets (at most 12) and the file reads of at most six pinned skills.

## Load test

### Scenarios

`tests/load/scenarios/launch.js` (k6 2.3.0, `grafana/k6:2.3.0` through `tests/load/run-smoke.sh launch`) runs four scenarios at once; `LAUNCH_SCENARIOS` picks a subset and `LOAD_PROFILE` picks the size.

| Scenario | Executor          | Full profile                                                                         | Smoke profile         | What each iteration does                                                                                                                               |
| -------- | ----------------- | ------------------------------------------------------------------------------------ | --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `browse` | constant VUs      | 200 virtual users for 10 minutes                                                     | 5 for 30 seconds      | one public page (static pages, `/integrations/mcp`, up to 10 catalog pages per depth), then the catalog tree and a catalog search, 1 to 3 s think time |
| `app`    | constant VUs      | 50 signed-in users for 10 minutes                                                    | 3 for 30 seconds      | profile, preferences, wallet, job list, library, one job detail and an estimate, 1 to 3 s think time                                                   |
| `jobs`   | per-VU iterations | 20 concurrent 10-second videos with fake providers                                   | 2                     | creates a job without storyboard review and polls it every 5 s until it is terminal (20-minute limit)                                                  |
| `mcp`    | per-VU iterations | 20 API keys, each 10 `validate_storyboard` calls then `create_video` and `get_video` | 2 keys, 3 validations | MCP Streamable HTTP `tools/call` requests (protocol `2026-07-28`); runs only when `MCP_URL` is set                                                     |

Accounts: in local and CI runs the setup registers and funds accounts through the test-support routes. Staging has no test-support routes, so the owner provides `LOAD_ACCOUNTS`, a JSON array of `{"identifier", "password"}` objects for verified accounts that hold enough credits (the full profile needs 50 + 20 + 20 = 90; give each job and MCP account at least 200 credits through an admin credit adjustment with the reason "launch load test"). API keys come from `MCP_API_KEYS` (a JSON array of `mtl_` keys with the `catalog:read`, `credits:read`, `videos:read` and `videos:create` scopes and a daily credit limit of at least 200), or the setup creates one per MCP account through `POST /v1/integrations/api-keys` (override the path with `MCP_API_KEY_PATH`). The setup fails if the MCP server does not list `validate_storyboard`, `create_video` and `get_video`.

### Thresholds

Defined in `tests/load/thresholds.js` (`launchThresholds`); thresholds of scenarios that are not selected are dropped.

| Scenario | Metric                                                                      | Threshold                            |
| -------- | --------------------------------------------------------------------------- | ------------------------------------ |
| browse   | page duration (`kind:page`)                                                 | p95 under 800 ms, p99 under 1,500 ms |
| browse   | catalog API duration (`kind:api`)                                           | p95 under 300 ms                     |
| browse   | failed requests                                                             | under 1 percent                      |
| app      | read duration (`kind:read`)                                                 | p95 under 300 ms                     |
| app      | estimate duration                                                           | p95 under 500 ms                     |
| app      | failed requests                                                             | under 1 percent                      |
| jobs     | create job                                                                  | p95 under 1,000 ms                   |
| jobs     | get job                                                                     | p95 under 300 ms                     |
| jobs     | `launch_job_seconds` (creation to terminal)                                 | p95 under 900 s                      |
| jobs     | `launch_job_failures` (failed, cancelled or timed out)                      | under 5 percent                      |
| mcp      | `validate_storyboard`                                                       | p95 under 1,000 ms                   |
| mcp      | `create_video`                                                              | p95 under 2,000 ms                   |
| mcp      | `launch_mcp_tool_errors` (protocol or tool errors other than rate limiting) | under 1 percent                      |
| mcp      | `launch_mcp_rejections` (`rate_limited` or HTTP 429)                        | under 5 percent                      |
| all      | checks                                                                      | over 99 percent                      |

### Where it runs

- **CI:** the `load` job runs the `browse` and `app` scenarios on the smoke profile after the existing k6 smoke (`LAUNCH_SCENARIOS=browse,app`), with rate limits off. Estimates need a ready built-in voice, so the job first runs `tests/load/ready_builtin_voice.py` inside the `api` container (an admin syncs the provider's built-in voices and marks an English one ready, as the e2e suite does), and the scenario's setup fails with the status and body when the first estimate is not `200`.
- **Staging:** `.github/workflows/load-staging.yml` (manual `workflow_dispatch`, inputs `profile` and `scenarios`) runs against `vars.STAGING_WEB_URL`, `vars.STAGING_API_URL` and `vars.STAGING_MCP_URL` with the `staging` environment secrets `LOAD_ACCOUNTS` and `LOAD_MCP_API_KEYS`, and uploads the k6 summary as the `launch-k6` artifact. Before a run: deploy staging with `PROVIDERS_MODE=fake` so no real model, voice or platform is called, make sure the WAF and rate limits let the GitHub runner through (the runner egresses from cloud provider addresses that the managed IP reputation rules may block; add a temporary allow rule for the run), and put staging back to its normal mode afterwards.

### Results

Filled in by the owner after the staging run.

| Date                   | Commit | Profile | Scenario | p95 (main request) | Error rate | Job p95 seconds | Thresholds passed | Notes |
| ---------------------- | ------ | ------- | -------- | ------------------ | ---------- | --------------- | ----------------- | ----- |
| not yet run on staging |        | full    | browse   |                    |            |                 |                   |       |
| not yet run on staging |        | full    | app      |                    |            |                 |                   |       |
| not yet run on staging |        | full    | jobs     |                    |            |                 |                   |       |
| not yet run on staging |        | full    | mcp      |                    |            |                 |                   |       |

## Capacity

Sizing for the production instance `c7i.2xlarge` (8 vCPU, 16 GiB, the `instance_type` default of `envs/production`) running every container from `deploy/compose.yml`. Staging runs the same layout on `c7i.xlarge` (4 vCPU, 8 GiB). Confirm the numbers on staging during the launch load test and record the observed peaks in the table at the end; change a value here and in its setting together.

### Worker concurrency

| Container           | Queues                             | Concurrency | Reasoning                                                                                                                                                                                                                                                                                                           |
| ------------------- | ---------------------------------- | ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `worker-default`    | `default`, `billing`, `publishing` | 4           | Short I/O-bound jobs (emails, webhooks, sweeps, publishing steps). Four keeps a slow platform upload from blocking webhook processing; the periodic sweepers and `ops.publish_queue_depths` run here too.                                                                                                           |
| `worker-generation` | `generation`                       | 4           | Each job spends almost all its time waiting for model responses, so CPU is not the limit; the limit is provider rate limits and the LLM spend cap. Four concurrent graphs keep the 20-job launch burst inside the 900-second p95 with fake providers.                                                               |
| `worker-render`     | `render`                           | 1           | One render already uses every core: Chromium captures with `RENDER_PARALLEL_PAGES` pages (default: CPU count, at most 8) and ffmpeg encodes in parallel. Two concurrent renders would halve each one's speed and double peak memory. Renders queue; the `queue-render-depth` alarm (20 waiting) says when to scale. |

Throughput check: with the Phase 8 benchmark of 114 to 153 render seconds per video minute (development machine; the staging figure goes in `docs/render.md` section 16), one render worker produces about 25 to 30 minutes of finished video per hour. At an average video of 60 seconds that is about 25 videos per hour. When the render queue alarm fires regularly, move rendering to the ECS plan in the roadmap rather than raising the concurrency.

### Database connections

Each process has its own SQLAlchemy pool: `DATABASE_POOL_SIZE` (default 10) plus `DATABASE_MAX_OVERFLOW` (default 10), so at most 20 connections, through `DATABASE_URL`. Processes that defer tasks also open a psycopg pool of at most 4 to `DATABASE_DIRECT_URL`, and each procrastinate worker holds its own psycopg connections to `DATABASE_DIRECT_URL` (one listener plus the job connections, roughly its concurrency plus two). Every connection carries `application_name` (`motionile-api`, `motionile-mcp`, `motionile-worker` and the task-specific names), so the live mix is visible.

| Process             | Pooled (`DATABASE_URL`) | Direct (`DATABASE_DIRECT_URL`)                                                              |
| ------------------- | ----------------------- | ------------------------------------------------------------------------------------------- |
| `api`               | up to 20                | up to 4                                                                                     |
| `mcp`               | up to 20                | up to 4                                                                                     |
| `worker-default`    | up to 20                | about 6                                                                                     |
| `worker-generation` | up to 20                | about 6, plus the LangGraph checkpointer and one lease connection per running job (up to 4) |
| `worker-render`     | up to 20                | about 3, plus one lease connection for the running render                                   |
| `migrate` (deploys) | 0                       | 1 while it runs                                                                             |
| **Total**           | **up to 100**           | **about 30**                                                                                |

- **Neon:** the pooled endpoint is PgBouncer in transaction mode (hence `DATABASE_STATEMENT_CACHE_SIZE=0`) and accepts far more client connections than this; the direct total of about 30 must stay below the compute's `max_connections`. Pick a compute size whose `max_connections` (shown in the Neon Console, it grows with compute size) is at least four times the direct total, so deployments (old and new containers briefly overlap) and an admin `psql` session fit. Autoscaling to zero is off in production ([neon-setup.md](runbooks/neon-setup.md#3-set-the-history-window-and-compute)).
- **RDS (`db.m7g.large`, 8 GiB):** the default parameter value derives `max_connections` from instance memory, several hundred for 8 GiB; confirm with `SHOW max_connections;` after creation. About 130 application connections, including the advisory-lock lease connection that every running generation job and render holds on the direct URL for its whole run ([ADR 0089](adr/0089-stalled-task-recovery-by-worker-heartbeat.md)), plus overlap during a deployment fit with room; each additional generation or render worker slot adds one direct connection. Set `DATABASE_STATEMENT_CACHE_SIZE=100` with RDS.
- Keep the defaults; lower `DATABASE_POOL_SIZE` to 5 only if `SELECT application_name, count(*) FROM pg_stat_activity GROUP BY 1 ORDER BY 2 DESC;` on staging shows the workers holding idle connections that the database needs elsewhere.

### Redis memory

Redis runs with `--maxmemory 1gb` (`REDIS_MAXMEMORY`, `deploy/compose.yml`) and `maxmemory-policy noeviction`. Every key has a TTL: rate-limit windows (a few hundred bytes per identity and policy), OTPs and OAuth and MCP authorization state (minutes), the session denylist (15 minutes), verification tickets, the live authorization cache, short response caches and pub/sub channels that hold no data. A generous estimate for 50,000 active users in a day is under 200 MB, so 1 GiB leaves a wide margin. `noeviction` is deliberate: when the limit is reached Redis refuses writes, which the rate limiter turns into fail-open or fail-closed decisions and the logs show as errors, instead of silently evicting denylist entries or OTPs. Watch `INFO memory` (`used_memory_human`) during the load test; raise the limit only with the host memory budget below.

### Host memory budget

| Container                                                             | Typical                                                            | Limit or peak                                                                       |
| --------------------------------------------------------------------- | ------------------------------------------------------------------ | ----------------------------------------------------------------------------------- |
| `worker-render`                                                       | 2 to 4 GiB                                                         | 6 GiB hard limit (`mem_limit`), 1 GiB `/dev/shm`, 4 GiB `/work` tmpfs counted in it |
| `worker-generation`                                                   | 0.5 to 1 GiB                                                       | about 1.5 GiB with four graphs                                                      |
| `api`, `mcp`                                                          | 0.3 to 0.5 GiB each                                                | about 1 GiB each                                                                    |
| `worker-default`                                                      | 0.3 to 0.5 GiB                                                     | about 0.8 GiB                                                                       |
| `redis`                                                               | under 0.2 GiB                                                      | 1 GiB (`maxmemory`)                                                                 |
| `clamav`                                                              | 1.2 to 2 GiB                                                       | 4 GiB hard limit (`mem_limit`); a signature reload can briefly need about 2.4 GiB   |
| Prompt Guard 2 in `api`, `mcp`, `worker-default`, `worker-generation` | about 0.3 to 0.5 GiB per process once the int8 86M model is loaded | loaded lazily, one model per process                                                |
| `proxy`, agents, OS                                                   | about 1 GiB                                                        | about 1.5 GiB                                                                       |
| **Total**                                                             | **about 7 to 11 GiB**                                              | **about 18 GiB of 16 GiB if every container peaks at once**                         |

The `memory-high` alarm fires at 80 percent (12.8 GiB). Before Phase 13 that was the worst case of every container at its peak at once; ClamAV (up to 4 GiB) and the per-process Prompt Guard model add roughly 5 to 6 GiB at peak, so the simultaneous worst case now exceeds the host. In practice the render peak and a signature reload rarely coincide, but measure on staging, and if the alarm fires under load, lower `worker-render`'s `mem_limit`, set `SAFETY_INJECTION_THREADS` to 1, switch `safety.injection_model` to the 22M model or move ClamAV to its own host (owner decision 7, which matters most on the 8 GiB staging host). The CPU-only classifier latency on the c7i hosts is not published by Meta and must be measured; a document parse adds one short subprocess start per document, and a Hive scan keeps an image upload request open for up to 60 seconds. On staging (8 GiB) lower `worker-render`'s `mem_limit` only if renders of two-minute videos still pass; otherwise expect the alarm under the full load profile.

### Observed on staging

| Date                   | Profile | Peak CPU | Peak memory | Peak direct connections | Peak pooled connections | Redis `used_memory` | Notes |
| ---------------------- | ------- | -------- | ----------- | ----------------------- | ----------------------- | ------------------- | ----- |
| not yet run on staging | full    |          |             |                         |                         |                     |       |
