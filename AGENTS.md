# AGENTS.md

Operational rules for any coding agent working in this repository. `docs/context.md` is the source of truth; this file is its enforceable summary. When the two disagree, follow `docs/context.md` and fix this file in the same pull request.

## Project

- Motionile turns a topic or question into a narrated, animated explainer video (10 seconds to 2 minutes), publishes it through official platform APIs, and lets users drive it from Claude, ChatGPT or scripts through its MCP server.
- Read [`docs/context.md`](docs/context.md) before starting work and [`docs/roadmap.md`](docs/roadmap.md) to see which phase you are in. Read the ADRs in [`docs/adr/`](docs/adr/) that touch your change.
- Build only what the current phase lists. Never add placeholder files, `.gitkeep` files or empty folders.

## Brand

- Write the product name exactly as **Motionile** in visible text.
- Use `@motionile/*` for npm packages, `motionile` for the Python package, `motionile-api` and `motionile-worker` for images, `mo_` for cookies, `mtl_` for API keys.
- Use the dark theme (`:root`, `.theme-night`) for the workspace, admin and MCP Apps views, and the paper theme (`.theme-paper` on the public and auth layouts) for `(public)` and `(auth)` pages: the same tokens with light values and a black accent (ADR 0085, ADR 0087). Never add a theme toggle or theme provider. Dark product surfaces inside a public page are `.theme-night` islands. The landing page leads with the editor mock-up, followed by the edit bay sections of ADR 0094 (real renders only, no invented metrics or testimonials); never bring back a pinned horizontal reel, sticky stacking cards or a marquee there.
- Use the CSS tokens in `apps/web/src/app/globals.css` through Tailwind utilities. Never write raw hex values in components.
- Use Geist Sans for UI and Geist Mono for code and numbers, both through `next/font`. The only other faces are Bricolage Grotesque (`type-display`, `next/font/local`), for the headings of the landing page, the channel board and the auth pages (ADR 0085, ADR 0087), and Sora SemiBold (`next/font/local`), for the Motionile wordmark beside the logo (ADR 0076).
- Give every public page metadata: unique description, canonical URL, Open Graph data. Titles follow `%s · Motionile`.

## Repository map

| Path                      | Purpose                                                                                                 |
| ------------------------- | ------------------------------------------------------------------------------------------------------- |
| `apps/web`                | Next.js App Router frontend                                                                             |
| `apps/server`             | Python modular monolith: `api`, `worker` and `mcp` entrypoints, Alembic migrations, evals               |
| `packages/config`         | Shared ESLint (including the `no-comments` rule), TypeScript and Prettier configs                       |
| `packages/api-contract`   | TypeScript types and Zod schemas generated from `apps/server/openapi.json`                              |
| `packages/runtime-vendor` | Pinned npm sources and the reproducible build of the render runtime library registry                    |
| `tests`                   | Playwright e2e and security suites, ZAP baseline, k6 load scenarios                                     |
| `deploy`                  | Compose files, Caddyfile, deployment scripts, CodeBuild buildspecs, systemd units and `parameters.csv`  |
| `infra`                   | OpenTofu for AWS (`infra/aws`), `put-parameters.sh`, `generate-keys.sh` and the CodeBuild infra scripts |
| `scripts`                 | Repository checks: comments, module boundaries, API contract, gitleaks                                  |
| `docs`                    | Context, roadmap, ADRs, database conventions, infrastructure, runbooks and security                     |

## Commands

| Command                                                                     | What it does                                                                               |
| --------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| `pnpm install`                                                              | Install Node.js dependencies and Husky hooks                                               |
| `uv sync --project apps/server`                                             | Install Python dependencies                                                                |
| `pnpm dev`                                                                  | Run the web app and the API with reload                                                    |
| `pnpm verify`                                                               | Run every check CI runs that does not need Docker                                          |
| `pnpm lint`                                                                 | ESLint, ruff, comments check, module boundaries, import-linter                             |
| `pnpm typecheck`                                                            | tsc and pyright strict                                                                     |
| `pnpm test:unit`                                                            | Vitest and pytest unit tests                                                               |
| `pnpm test:integration`                                                     | pytest integration tests against testcontainers                                            |
| `pnpm contract:generate`                                                    | Export OpenAPI and regenerate `packages/api-contract`                                      |
| `pnpm contract:check`                                                       | Fail when the committed contract is out of date                                            |
| `pnpm run vendor:check`                                                     | Rebuild the runtime library registry and fail on any byte or lockfile integrity difference |
| `pnpm format`                                                               | Format everything with Prettier and ruff                                                   |
| `docker compose -f deploy/compose.yml -f deploy/compose.dev.yml up --build` | Start the local stack                                                                      |

## No comments

- Never write comments in Python, TypeScript, JavaScript, CSS, YAML, TOML, shell, Dockerfiles, SQL, Lua, OpenTofu (`.tf`, `.hcl`) or templates (`.tftpl`). Express intent through names and structure; justify scanner exceptions in `.trivyignore.yaml` `statement` fields.
- The only allowed exceptions are machine directives: `# noqa: <code>`, `# type: ignore[<code>]`, `# pragma: no cover`, shebang lines, the `#cloud-config` header, `// eslint-disable-next-line <rule>`, `// @ts-expect-error <reason>` and triple-slash references.
- Never leave commented-out code, TODOs or dead code. Open an issue instead.
- `scripts/check_no_comments.py` and the `motionile/no-comments` ESLint rule enforce this. Never weaken either to make a check pass.

## Python

- Keep pyright strict at zero errors. Type every function and variable that is not inferred.
- Inject dependencies with `Annotated[..., Depends(...)]` aliases named `<Thing>Dep`.
- Stay async for I/O. Move blocking or CPU-heavy work to a task or a thread.
- Read settings only through `motionile.core.config`. Never read `os.environ` anywhere else.

## Module structure and boundaries

- A module under `motionile/modules/<name>` owns `router.py` (HTTP only), `schemas.py`, `service.py` (business logic and transactions), `repository.py` (SQL only), `models.py`, `dependencies.py` and `exceptions.py`.
- Import another module only through `motionile.modules.<name>`, never through its submodules.
- `core` never imports from `modules`, `engine` or `mcp`. `engine` never imports from `modules`.
- `users` and `voices` never import `safety` or `brand`; `media` never imports `brand`; `safety` never imports `generation`, and reaches `media` (the legal-hold key builder) only through a deferred import inside its factory.
- Send asynchronous side effects across modules through `core/events.py`.
- `pnpm check:boundaries` runs `scripts/check_module_boundaries.py` and import-linter.

## Auth module ownership

- `users` owns users, contacts, preferences, `user_consents`, welcome credits and the Redis account limits (`AccountLimits`); `access` owns roles, user roles, permissions and role permissions; `platform` owns runtime settings and feature flags; `catalog` owns categories, subcategories, topics and slug history.
- Authorization resolves live roles and permissions through a Redis cache backed by the database. Invalidate it on role changes; access-token role claims are display hints only.
- `auth` owns credentials, OAuth identities and sessions; `notifications` owns queued email and WhatsApp delivery and `email_suppressions`.
- `integrations` owns the OAuth authorization server for MCP (`/.well-known/oauth-authorization-server`, `/v1/oauth/*`), `mcp_clients`, `mcp_grants`, `mcp_refresh_tokens`, `api_keys` and `integration_usage`; `moderation` owns `content_reports` and the velocity detector; `support` owns `contact_messages`; `retention` runs the cross-module row rules of `docs/db/retention.md`. `generation` and `publishing` never import `integrations`: it registers on `job_settlement_hooks` and `publication_settlement_hooks`.
- Access JWT `sid` is the session family ID. Revocation denies the family for the access lifetime plus verification leeway.
- OAuth linking starts with the CSRF-protected POST endpoint; ordinary sign-in uses the GET redirect.
- Password reset uses OTP and a verification ticket. Refresh requires family-bound CSRF; OAuth uses a separate ten-minute Lax binding cookie.
- Contact changes, linking or unlinking a sign-in method, signing out other sessions, the four MFA management routes, creating an API key, approving an MCP client and admin role changes need a recent authentication of the current session family through `RecentAuthentications.require` or `require_family` (`core/security/reauthentication.py`, 10 minutes, Redis, ADR 0086) in the service layer, answering `403 reauthentication_required`; only `AuthService.issue_session` and `POST /v1/auth/reauthentication` record one, always through `record_after_commit`. An enrolled user confirms only with TOTP or a recovery code (`reauthentication_factor_required` otherwise), codes count toward the MFA failure budget, and password confirmations go through the sign-in lockout (`auth.failures`, `auth.lockout`). Signing out everywhere and every password change publish `sessions.revoked_everywhere`, on which `integrations` revokes the user's MCP grants and API keys.
- `RequirePermission` and the MCP scope checks log `authz.denied` through `core/security/denials.py` with the user, permission or scopes and route, never a token or contact.
- `auth` owns `mfa_factors` and `mfa_recovery_codes` (ADR 0081). Issue sessions only through `AuthService.new_session`, which answers an enrolled user with the five-minute `__Secure-mo_mfa` ticket and `403 mfa_required` after its transaction commits; never remove or bypass the factor in a password reset, keep TOTP seeds AES-GCM sealed and recovery codes argon2id-hashed, and never log or audit them. Admin permissions need the access JWT `mfa` claim (`mfa_enrollment_required`) while `auth.mfa_required_for_admins` is on.
- `voices` owns voices and voice consents and imports `users`, never the reverse: it registers its purge hook, data-export section and default-voice check with the `users` registries (`purge_registry`, `export_registry`, `preference_guards`) when the package loads. `media` reaches voices only through the `VoiceLookup` port.
- `memory` owns `memories` and imports `users`, never the reverse; it registers its purge hook and data-export section with the `users` registries and owns the `user_text_sources` registry that `generation` fills. `knowledge` owns `rag_sources` and `rag_chunks`, ingestion, retrieval and the purge of expired web sources. `skills` owns system and user skills; `generation` owns `job_feedback`, `job_memories` and `job_sources`. The engine reaches memory, retrieval, web search, user skills and the job recorder only through the ports in `engine/ai/references/ports.py` and `engine/ai/skills/ports.py`, which `generation` implements.
- Notifications carry encrypted queue payloads, use after-commit enqueueing, and never log codes or destinations. SES v2 is the additional instance-role AWS SDK adapter.
- Suspension goes through `UsersService.suspend`, which publishes `user.suspended`; `integrations` revokes the user's MCP grants and API keys on it.
- `safety` owns `moderation_events`, `safety_reviews`, the legal-hold vault and the Hive callback, and registers its `SafetyScreener` with `users.content_screening` and the `safety_legal_hold` purge hold with the `users` purge registry when its package loads. `brand` owns `brand_profiles` and `brand_fonts`, and imports `users`, `voices` and `media`, never the reverse. `runtime_assets` owns `runtime_assets` (curated Lottie, GLB, texture and environment assets) and registers its payload source with `media.runtime_asset_sources` when its package loads.
- `studio` owns `studio_projects`, `studio_revisions` (append-only), `studio_assets` and `studio_exports` (ADR 0092). No module imports `studio`; it imports others only through their packages, `integrations` included to settle MCP spend (import-linter `nothing-imports-studio`). The timeline changes only through the typed operations of `engine/studio/ops.py`, applied all or nothing as one revision against `baseVersion`; regenerate `tests/fixtures/studio/ops-parity.json` from the server implementation, never by hand. Screen every on-screen text (clip text, captions expanded from transcripts, track and project names) as `ON_SCREEN_TEXT` on the web, MCP and agent paths before it is saved. The agent returns operations through `engine/ai/llm` (task `studio.agent`), never ffmpeg arguments, and user text reaches ffmpeg only inside the escaped ASS files of `engine/studio/subtitles.py`.
- Screen Studio media (frames, transcription and its `usage_records` row) in `studio.screen_asset` on a non-render worker; `studio.process_asset` on `render` refuses an asset without `screened_at`, and every terminal failure deletes the item's `private/` and `media/` objects. Nothing reaches `media/` before an export is `completed`: signed files stay under `work/studio-exports/` until the completing transaction commits. An export is not cancellable once its signed file exists, and deleting it then commits the charge. `studio.fail_stalled_exports` and `studio.fail_stalled_assets` re-defer and then fail stuck items, releasing their credits; Studio exports and agent turns count toward the per-user daily caps through `daily_usage_sources`.

## API design

- Version routes under `/v1`. Health checks live at `/health/live` and `/health/ready`.
- Use camelCase on the wire through the Pydantic alias generator; keep Python snake_case.
- Request schemas use `extra="forbid"`, strip whitespace and bound every string, number and list.
- Return errors as RFC 9457 `application/problem+json` with a stable `code`; `type` is `urn:motionile:problem:<code>`. Raise `AppError` subclasses from `motionile.core.errors`; never build error bodies by hand. The only exception: the OAuth protocol endpoints (`/v1/oauth/token`, `/register`, `/revoke`) answer RFC 6749 and RFC 7591 error bodies and are exempt from the Origin guard.
- Paginate lists with cursors.
- Require an `Idempotency-Key` header on endpoints that create money or credit side effects through the `idempotent(scope)` dependency and `IdempotencyGuard.respond()`.
- Declare `response_model`, status codes and a rate-limit policy on every route. Operation IDs are generated as `<tag>_<function_name>`.
- Keep test-only endpoints in the test-support router; it mounts only in `local` and `ci` and is excluded from the contract.
- Regenerate and commit the API contract whenever the OpenAPI schema changes.

## Database

- Generate UUIDv7 primary keys in the application.
- Give every table `created_at` and `updated_at` as `timestamptz` in UTC; append-only tables (`audit_log`, `credit_ledger`, `usage_records`, `job_events`, `user_consents`, `studio_revisions`) have `created_at` only and their rows are never updated or deleted outside the retention job.
- Soft delete (`deleted_at`) only `users` and `skills`.
- Store statuses as `text` with a `CHECK` constraint. Never use native Postgres enums.
- `moderation_events` is append-only like the tables above; never update or delete its rows outside `retention.purge`.
- Store money as `bigint` paise and credits as `bigint`.
- Use `jsonb` only for payloads and metadata, never for queried fields.
- Rely on the SQLAlchemy naming convention in `motionile.core.db`. Index every foreign key and choose `ON DELETE` explicitly.
- Runtime processes connect as the DML-only login role of `DATABASE_URL` and `DATABASE_DIRECT_URL`; only the `migrate` service (`APP_ROLE=migrator`) reads `DATABASE_MIGRATION_URL`, from the `.env.migrate` that `deploy.sh` writes from its stdin for one deployment; the parameter lives under `/motionile-deploy/<env>/`, never under `/motionile/<env>/`, encrypted with the deploy-parameter KMS key that only the deploy roles (the GitHub deploy role and the CodeBuild release role) may decrypt, and the instance role denies that path and the other environment's path explicitly (`AmazonSSMManagedInstanceCore` allows `ssm:GetParameter` on `*`). Never grant privileges or create roles in a migration and never run DDL at runtime: `motionile.scripts.database_roles apply` grants the `motionile_runtime` group after every migration, with default privileges for new tables and only `SELECT, INSERT` on append-only tables, and refuses a runtime login with any other role membership (ADR 0090). Delete append-only rows only through the owner `SECURITY DEFINER` purge functions of migration `0016`; never rely on `motionile.allow_purge` from the runtime role.
- Ship at most one migration per pull request. Make it reversible and expand/contract only. Wrap explicit constraint names in `op.f()` so the naming convention does not prefix them twice.
- Details live in [`docs/db/conventions.md`](docs/db/conventions.md).

## Security

- Microsoft OAuth subjects include the tenant ID; validate the signing-key issuer against that tenant.

- Send all outbound HTTP through `SafeHttpClient`.
- Connect to Postgres with `sslmode=verify-full` in deployed environments (`deployment_problems` refuses anything else); certificate checks come from the system store or `DATABASE_CA_CERT_PATH`, never from a disabled verification.
- Read secrets only as `SecretStr` settings; add every value without a safe default to `Settings.deployment_problems()`.
- Never put secrets in logs, errors, responses or the frontend bundle.
- Hash refresh tokens, OTPs, MCP authorization codes and refresh tokens, API keys, client secrets and confirmation tokens. Encrypt third-party credentials with AES-GCM.
- Keep passwords exactly as typed: never trim or normalize a password field.
- Name every cookie with the `__Secure-` prefix (ADR 0091). Read the CSRF cookie only through `csrf_cookie_of`, and the web cookies only through `lib/auth/cookie-names.ts` and `lib/auth/cookies.ts`, which fall back to `mo_csrf` and `mo_auth` until that fallback is removed.
- Sign out every user only with `python -m motionile.scripts.sign_out_everyone --confirm-sign-out-everyone --reason ... --operator ...` in `worker-default`, which writes a started audit row, the deny keys before each commit and a final system audit row.
- Authorize in the service layer and always include the owner in resource lookups.
- Never trust client-supplied prices, amounts, roles or user IDs.
- Never read `.env` files other than `.env.example`.
- Send the CSP of ADR 0058: the static policy on public and auth pages, the per-request nonce policy on signed-in and admin routes, `default-src 'none'` on API and MCP responses.
- Keep the threat model and the ASVS mapping in `docs/security/` current when a control changes.

## Safety

- Call moderation, injection, malware, child-safety and likeness checks only through `motionile.modules.safety` (`safety_service_for(None, resources)`, then `raise_for_verdict` or the `*_or_raise` helpers); never call a moderation or scanning provider from another module. `users` and `voices` screen through `users.content_screening`.
- Every checker returns `unavailable` instead of raising, and production fails closed: an outage blocks, or holds generated output for review. Never relax `child_safety` or `malware` in production, never skip a check because a provider is down, and keep `SAFETY_FAIL_CLOSED=true` in deployed environments. Every checker has a deterministic fake for `PROVIDERS_MODE=fake`.
- Scan every upload with ClamAV before anything parses or decodes it; then images go to the child-safety scanner before any other image check; then moderation. Never send suspected child sexual abuse material to a general moderation API. Without a child-safety provider, production refuses every user image upload with `image_uploads_unavailable`.
- Parse PDF, DOCX and other documents, and open skill archives, only in the `parse_worker` subprocess through `engine/ai/rag/sandboxed.py`, never in the worker or API process.
- Write child-safety evidence only through `LegalHoldVault` (one `PutObject` with `If-None-Match: *`), never read it, never add a lifecycle rule or an IAM grant that reads or deletes `legal-hold/`, and anonymize instead of deleting a user under legal hold.
- The service writes `moderation_events` in its own transaction: never expect the row to roll back with the caller. Store at most a 200-character excerpt and only where the schema allows it; never log the checked content, keys or provider payloads.
- Treat a pinned moderation snapshot change like a prompt change: run the full `safety` eval suite before switching. Change thresholds and switches only through the admin settings API (`safety.settings`).
- Build the Prompt Guard model only through the Dockerfile export stage and its parity gate (`PROMPTGUARD_SOURCE=export`, BuildKit secret `HF_TOKEN`); never commit weights or run a third-party ONNX export.

## Infrastructure

- Change AWS resources only through `infra/aws`. Staging and production call the same `environment` module and differ only by variables; never add environment-specific resources to an `envs/*` root.
- Pin OpenTofu (`~> 1.13.1`) and the AWS provider exactly in roots; commit `.terraform.lock.hcl` with hashes for every platform. Never commit `*.tfvars`, state or plans.
- Pin `clamav/clamav` by digest in `deploy/compose.yml` and `ci.yml` together, and bump it only after the nightly `clamav-latest` job passes. Sign content credentials only through the KMS key of `modules/signing` with `ECDSA_SHA_256` on digests.
- Never put a secret in OpenTofu: secrets are SecureString parameters listed with source `owner` in `deploy/parameters.csv` and uploaded with `infra/scripts/put-parameters.sh`. Non-secret values OpenTofu knows are written as `infra` parameters.
- Scope every IAM policy to ARNs and conditions; `*` resources only where AWS supports nothing narrower.
- Pin every GitHub Action `uses:` to a full commit SHA, never a tag or branch; `pnpm check:actions` (`scripts/check_action_pins.py`) enforces it and Dependabot proposes new SHAs. The production deploy attaches a CycloneDX SBOM of each image to the release.
- Run `tofu fmt`, `tofu validate`, tflint and the Trivy configuration scan before pushing; the `infra` CI job enforces them along with shellcheck and actionlint.
- Update the runbook in `docs/runbooks/` in the same pull request as any change to how infrastructure is applied or operated.
- While GitHub Actions is unavailable, apply `infra/aws` only through the `motionile-infra` pipeline and release only through the `motionile-<env>-release` pipeline (`codebuild_pipeline`), both CodePipeline V2 sourced from `prod` (`develop` for staging) through the CodeConnections connection and gated by a manual approval (ADR 0093, `docs/runbooks/codebuild-pipeline.md`). Never call `codebuild:StartBuild` on a pipeline project and never run an unmerged branch with deploy or administrator credentials; EventBridge rules alert on every CodeBuild call to those projects and to `motionile-ci` that CodePipeline did not make, and on every pipeline, project, webhook or source credential change in the account. The plan project has `ReadOnlyAccess` plus the state lock and the explicit denies of `modules/delivery` (decrypt outside S3, secret and owner parameters, objects outside the state and artifact buckets, logs, secrets, image layers, consoles, function code) and saves the plan as an artifact whose SHA-256 it exports as `PlanVariables.PLAN_SHA256`; a `VariableCheck` entry condition ends `ACTION=plan` before Approve; the apply project (`AdministratorAccess`) refuses any `PlanOutput` that does not match the approved digest and applies only that saved plan. Only the pipeline roles (and the plan role, for its output) may write the pipeline artifact buckets. Keep the buildspecs of the plan, apply, release and smoke projects as `templatefile` renderings with their routing values and no project environment variables, and keep their checks before any script of the checkout runs: `CODEBUILD_INITIATOR` is `codepipeline/<pipeline>`, `HEAD` is the approved `SOURCE_COMMIT`, `git merge-base --is-ancestor HEAD origin/<branch>`, and the baseline marker `deploy/codebuild/release.yml.tftpl` exists. Every CodeBuild, CodePipeline, Lambda and Scheduler role trusts only its service with `aws:SourceAccount` and `aws:SourceArn`. Keep every workflow in `.github/workflows` working for when Actions returns. The release role gets exactly the GitHub deploy role's `shared_policy_json` plus its own statements, reads only `DATABASE_MIGRATION_URL`, `HF_TOKEN`, `DEPLOY_SSH_PRIVATE_KEY`, `DEPLOY_SSH_KNOWN_HOSTS` and the image trust records, and creates only `DEPLOY_SSH_KNOWN_HOSTS` and the trust records, with `Overwrite=false`. Never add a registry build cache or trust an image tag because it exists: a release deploys existing tags only when `/motionile-deploy/<env>/images/<sha>` names both digests, and writes that record only after the parity gate and the Trivy scan of the saved images. Every release requires a `SUCCEEDED` `motionile-ci` build of its commit that GitHub started or that ran the project's own buildspec. Run the smoke test only in `motionile-<env>-smoke`, whose role writes only logs. Pin every tool a build downloads by SHA-256 in `infra/scripts/install-opentofu.sh` or `deploy/scripts/install-build-tools.sh`, and pnpm by the `+sha512` digest of `packageManager`; never run a scanner from a container image or mount the Docker socket. Never give a CodeBuild project a secret as an environment variable, never print one or trace with `set -x`, pass `HF_TOKEN` only as a BuildKit secret, keep `StrictHostKeyChecking yes`, describe the temporary tcp port 22 rule as `codebuild-<epoch>-<CODEBUILD_BUILD_ID>` and revoke it on every exit. Create key pairs only with `infra/scripts/generate-keys.sh`, which refuses to run without the deploy-parameter key and never overwrites one, and move a deploy-only parameter between keys only by deleting and storing it again; keep the environment variables in `s3://<state bucket>/config/<env>.tfvars` and the bootstrap state in `s3://<state bucket>/bootstrap/terraform.tfstate`.
- Gate every scale-out component behind its `environment` flag (`private_endpoints`, `managed_redis` with `redis_cut_over`, `render_on_ecs`, `edge_load_balancer`), default `false`, and keep its apply order, cut-over and rollback in `docs/runbooks/scale-out.md`. `render_on_ecs` requires `managed_redis`, `redis_cut_over` and `private_endpoints`.
- Keep the ECS render task equal to the Compose `worker-render`: render queue only, concurrency 1, user `10001`, read-only root, only `SYS_CHROOT`, the tmpfs and shared memory sizes, a 600-second stop timeout over the 570-second graceful shutdown, never privileged, never the rendered env file. Its task role reaches only its media prefixes and the signing key, its execution role only its repository, log streams and the parameters it names; its security group allows only the egress of ADR 0082. Deployments change only the image and `RELEASE_VERSION` through `deploy/scripts/deploy-render-ecs.sh`.
- Never put the ElastiCache AUTH token in OpenTofu: it is the owner parameter `REDIS_AUTH_TOKEN`, applied with `infra/scripts/set-redis-auth-token.sh`. Deployed processes on ElastiCache run with `REDIS_REQUIRE_TLS=true`, which also requires the token, and the token is `set` (mandatory) before `render_on_ecs`. Move Redis only with `deploy/scripts/copy-redis-state.sh` before and after the cut-over deploy and replace `AUTH_JWT_KEYS` in that deploy; list every new Redis key family that holds security state (revocations, deny keys, limits, lockouts, counters) in `SECURITY_NAMESPACES` of `motionile.scripts.copy_redis_state`.
- Keep the S3 gateway endpoint policy limited to buckets of the account plus `s3:GetObject` on the AWS-owned buckets the hosts download from, and send load balancer access logs only to the dedicated log bucket; test module behaviour with `tofu test` under `infra/aws/modules/<name>/tests`.
- Behind the load balancer Caddy serves `Caddyfile.edge` on 8080 and 8081 only to the load balancer security group, and forwards the client IP it derives with `trusted_proxies_strict`; never open those ports elsewhere or trust `X-Forwarded-For` from public addresses.

## Billing

- Read prices, credits and plan IDs only from the `products` table. The client sends a product code and nothing else that affects money.
- Treat a product as immutable once an order or subscription references it; change a price by duplicating the product as a new version.
- Record every credit change as an append-only `credit_ledger` row with `delta`, `reserved_delta`, `balance_after`, `reserved_after` and a unique `idempotency_key`, in one transaction that locks the wallet row first and then its lots in `expires_at NULLS LAST, created_at, id` order.
- Reach the wallet only through `motionile.modules.credits`: `grant`, `reserve`, `commit`, `release`, `clawback`, `adjust`. Never update `credit_wallets` or `credit_lots` elsewhere.
- Keep the ledger invariant: the sum of deltas equals the balance and the sum of lot remainders; the sum of reserved deltas equals the reserved amount.
- Never grant credits on a client callback alone. Settle a payment only through `settle_payment`, after the server confirmed it with Razorpay or from a verified webhook.
- Never re-send a create call after a timeout: look the object up (orders by `receipt`, refunds by the refund ID in the notes).
- Verify webhooks on the raw body, store them, deduplicate by event ID and process them asynchronously on the `billing` queue.
- Drive status changes through explicit state machines and record stale events as `ignored`; never ignore money received.
- Correct credits through `adjust` with a reason, never by editing rows.

## AI generation

- Every model call goes through `engine/ai/llm` with a task, a structured Pydantic output, a timeout, bounded retries, a `usage_records` row and a trace span. Never call a provider SDK from anywhere else, and never let LiteLLM read keys from the environment.
- System prompts and system skills never leave the server through a response, a log or an error. The only exception is the admin prompt diff for `prompts.manage` holders. Carry codes and IDs, never text, in events and errors.
- User text (queries, storyboard edits, revision instructions) enters prompts only as delimited data through `engine/ai/prompts/delimit.py`, and passes the input guard first. Check model output with the output scanner before it is stored or shown.
- The model writes `scene-module@1`, or `scene-module@2` while `render.runtime_1_2_enabled` is on; code composes the document. Every composed document goes through the Phase 8 sanitizer, sandbox and validator. Browser work runs on the `render` queue, never in the API image.
- Move job status only through the transition table in `modules/generation/domain.py` with a conditional update. Reserve credits at creation with the published estimate, commit `min(formula, reservation)` on completion and release everything on failure or cancellation.
- Activate a prompt version only through the eval gate. `seed_prompts` never activates, except with `--bootstrap-fake-providers` in local and CI.
- Admit every job (web, MCP, revision, skill preview, custom render) through `GenerationService._admit` and its `JobAdmission` port before anything is reserved: account limits, the global LLM spend cap and the per-user daily caps. A cap of 0 means no cap; running jobs always finish.
- Treat bring-your-own-model submissions as untrusted generated content: they pass the input guard, the output guard and scanner, the sanitizer, the sandbox and the validator, accept scene modules only, use the custom formula (`charging.custom_*`), release everything on `validation_failed` and charge the repair allowance only with `autoRepair`.
- Never put system prompt or system skill text into the authoring guide; expose system skills outside the server only as their `public_summary_md`, generated through `skills.summary` with the overlap check and reviewed by admins.
- Memories, source passages and user skills are reference material: they enter prompts only as `<user_memory>`, `<reference_document>` and `<user_skill>` blocks built by `engine/ai/prompts/delimit.py`, below the system rules, and the system prompts declare them as data that never overrides policy, safety or the render contract. Only `active` memories are recalled, every retrieval and lookup takes the owner, and a cited chunk outside the chunks retrieved for the job is dropped.
- Skill content for system skills lives in `engine/ai/skills/library` and is seeded, never edited in the database. Keep skills within the size budgets the loader enforces.
- Every system prompt includes the shared `security-preamble` partial through its frontmatter; a partial change creates new versions of every dependent prompt and goes through the eval gate. Untrusted text is normalized with `engine/safety/normalize.py` and delimited with a per-call `DataBoundary` announced as `dataBoundary:` in the context block of the user message, never placed in a system message.
- Choose exactly one `format` skill per job from `videoType` (default `educational-explainer`) in code, never through the model router. Keep the loader counts at 5 style, 17 visual, 15 domain, 11 format and 1 system skill, with format skills at most 6,000 characters and the system skill at most 8,000. System skills (`engine/ai/skills/library/system`) are file-only: never seeded, routed, listed or exposed; `library-selection` is loaded for `scene.module` and `repair.scene` whenever runtime@1.2 is on.
- Every `check_scene_module` caller passes the platform `SceneBudgets` and the enabled curated slugs, and `check_job_budget` runs once per job. Canvas scenes (`three`, `pixi`, `canvas2d`) always get the vision review, whatever `ai.visual_review_enabled` says.
- The authoring guide never repeats the runtime reference or the `library-selection` system skill; its runtime@1.2 contract and selection guide are separate public texts (`byom/contract_v1_2.md`, `byom/libraries.md`).
- Price custom renders on the server's own library weight of the submitted scenes, the same at quote, reservation and settlement (`charging.library_weight_percent`), with fallback scenes at weight 1 and the weight capped by `render.max_job_weight`.
- Read and validate stored storyboards only through `engine/ai/storyboards.py` (`read_storyboard`, `validate_any_storyboard`), which accept `@1`, `@2` and `@3`; stored jobs keep their version, and bring-your-own-model submissions stay `@2` on `runtime@1`. Promotional, data and quote types state only claims from the user's input or cited sources, each recorded with its source; invented statistics, testimonials, reviews, awards and endorsements are refused.
- Hold, never skip: a query, instruction or generated storyboard in review moves the job to `held` through the transition table; approval resumes it from its checkpoint, and rejection or hold expiry fails it and releases its credits.
- Captions and articles go through `engine/ai/captions` and `engine/ai/articles` (prompts `captions.generate` and `article.generate`, gated by the `captions` and `articles` suites). The user's tone and instructions enter only as a delimited `<revision_instructions>` block after the input guard. Limits come from `platform_specs` and are counted with `modules/publishing/counting.py`; code repairs every draft so a final draft is always inside them. Article HTML is produced only by `markdown_to_html` and the allowlist sanitizer, and the video is the marked placeholder that a provider replaces. Generation is never charged separately: it is part of the publish estimate.

## Render, audio and media

- Generated HTML is untrusted code. The sandbox is the control and the sanitizer is an extra layer: launch Chromium with its own sandbox on, never `--no-sandbox`, in a fresh context per render, with every request intercepted and only the virtual runtime origin and `data:` fulfilled. Any attempted outbound request fails the render with `network_violation`.
- Compositions are written against the contract in `docs/render.md` (`runtime@1`, `runtime@1.1`, `runtime@1.2`). Change the contract only by adding a new runtime version, never by editing a published one, and update `docs/render.md` in the same pull request as any change to the runtime, the sanitizer rules or the validation codes.
- Rendering is deterministic: seek the GSAP master timeline and every `document.getAnimations()` animation to `t`, then every runtime@1.2 adapter through `__mo_seekAdapters` and await its readiness, freeze the clock, seed `Math.random` and never use Playwright's `animations: "disabled"`. No library runs its own loop: runtime@1.2 traps timers, `requestAnimationFrame` and `requestIdleCallback`, and a call after the composition starts fails the render with `nondeterministic_loop`. Frames are streamed to ffmpeg and never written to disk.
- Narration comes first. Synthesize through the TTS cache (`tts_cache`), never call a TTS provider directly from a module, and write a usage row for every real synthesis.
- A render is its own aggregate. Move its status only through the transition table in `modules/media/domain.py` with a conditional update, record each stage checkpoint in the transaction that advances the status, and let a retried task resume at the first incomplete stage.
- `engine` reads no settings and no environment: callers pass explicit config dataclasses. Run ffmpeg and ffprobe only through `engine/ffmpeg.py` with a timeout, and feed untrusted bytes through stdin with `-protocol_whitelist pipe`.
- Storage keys follow `docs/render.md` section 11 and are built only by `modules/media/keys.py`. Only `media/` is served by the CDN; voice samples, consent recordings, `work/`, `tts/`, `music/` and `voice-preview/` are private.
- Launch Chromium with an explicit minimal environment from `RenderEngineConfig.browser_environment`, never the worker's. Read upload bodies as a counted stream with `modules/media/bounded_upload.py` after authentication, never through FastAPI `File()` or `Form()` parameters, and cap per-user server-sent event streams.
- Serve media only through `MediaDelivery`: CloudFront signed cookies scoped to `media/u/<userId>/*`, or presigned URLs. Never put an object key or a long-lived URL in a response without it.
- A cloned voice needs a verified consent recording of a fresh random sentence, and only transcoded audio is stored. Deleting a voice deletes it at the provider and removes its samples, preview and TTS cache entries; the consent evidence stays per `docs/db/retention.md`.
- `media` never imports `voices`; it reaches voices through the `VoiceLookup` port. Music comes only from `music_tracks` with a recorded license.
- Compositions load exactly one runtime version. Brand and scene media need `runtime@1.1` or `runtime@1.2`, which render them only through `ctx.image`, `ctx.sequence` and `window.__brand` with literal asset IDs from the job's available assets; `brand-intro` and `brand-outro` are reserved scene IDs. Never edit `runtime@1` or `runtime@1.1`: their goldens stay byte-identical.
- Scenes use only registry libraries (`engine/render/runtime/libraries`, `docs/render-libraries.md`) and catalog components (`runtime/v1_2/components`, `docs/render-components.md`). Never add or upgrade a runtime library without the full process of `.claude/skills/runtime-library/SKILL.md` (`/new-runtime-library`): verified version, licence, loop and seek; pins in `packages/runtime-vendor` and a clean `vendor:check`; a manifest with banned APIs, weight and determinism notes; adapter and `ctx` helper; static-check rules; golden scene and determinism test; eval case; measured cost weight; docs.
- Library files are trusted vendor code pinned by SHA-384 and loaded with `integrity`; generated scene code stays untrusted. Never add `'unsafe-eval'`, `blob:` or a `worker-src` to the render CSP for a library; use its precompiled path or reject it.
- Launch the WebGL browser only for compositions that load a `webgl` library, with `--use-angle=swiftshader --use-gl=angle --enable-unsafe-swiftshader` and `chromium_sandbox=True`; never `--no-sandbox`, `--disable-gpu-sandbox`, `--in-process-gpu` or `--ignore-gpu-blocklist`. Every other composition keeps exactly the `runtime@1` launch arguments.
- Curated runtime assets reach a render only through `media.runtime_asset_sources` (registered by `runtime_assets`): enabled slugs named as quoted literals in a runtime@1.2 composition, capped by `RENDER_MAX_RUNTIME_ASSET_BYTES` and injected as `window.__runtimeAssets`, never fetched; `media` never imports `runtime_assets`.
- `runtime_assets` owns `runtime_assets`; it imports `media` (keys, bounded uploads) and `safety`, never the reverse. Every upload is scanned by `safety` first (images as `scene_image`, other files as `render_upload`); Lottie without expressions, randomizers, text or external images; GLB only with embedded buffers and images and the extension allowlist; an asset that requires attribution is never enabled. User-uploaded Lottie and 3D files are out of scope until a later phase (ADR 0080).
- Generated media never contains readable text, real identifiable people, logos or trademarks: run the likeness rules and `safety.likeness` before any generation, screen every generated image and sampled stock frame with `media.screen`, and fall back to a code-only element instead of failing the job. Never fail over to another image provider after a moderation block, and never send user uploads, faces or brand logos to an image provider.
- Take stock only from Pixabay (first) and Pexels through their adapters with the 24-hour cache and the shared quota limiters; download chosen assets at once, record provider, page, author and licence per asset, show "Photos provided by Pexels" and "Images and videos from Pixabay" wherever results are shown, and never offer stock as a standalone download. Promotional formats never use stock with people or logos.
- Every scene asset carries `provenance_source` and `provenance`; keep provider originals private as C2PA ingredients and write IPTC `DigitalSourceType` XMP into generated images and posters before signing.
- The render worker signs every rendition MP4 and both posters with a C2PA manifest and verifies each by round trip before anything is stored under `media/`; a failure is `provenance_failed`. Sign once per rendition and reuse the checkpointed signed file on retry. Never put prompts, user text or personal data in a manifest; ingredient metadata uses only the allowlisted `com.motionile.*` keys. The native TSA call is the only outbound request outside `SafeHttpClient` and only to `PROVENANCE_TSA_URL`.
- Charge generated images as `charging.generated_image_credits` per image actually generated, capped by `generatedImagesReserved`; brand intro and outro seconds are never charged.
- Include the pronunciation fingerprint in the `tts_cache` key whenever pronunciations apply.

## Publishing

- `publishing` owns `platform_specs`, `connected_accounts`, `account_credentials`, `publications` and `publication_targets`. It imports other modules only through their packages; `credits` and `media` never import it. Only official platform APIs are used, never browser automation or stealth tooling.
- A platform implements `PublisherProvider` in `modules/publishing/providers`, is built from an explicit `ProviderConfig`, registers itself in `provider_registry`, reaches the network only through the `ProviderHttp` it is given (a `SafeHttpClient` limited to the host allowlist of its descriptor) and turns every failure into an `ErrorClass` through `classify_error`.
- Store credentials only through `CredentialVault` (AES-GCM, account ID as associated data, lazy re-encryption after a key rotation). Return, log, trace, audit or put into an error neither a token nor an API key; tokens are `SecretStr` values.
- Start OAuth linking with the CSRF-protected `POST /v1/publishing/oauth/{platform}/start`; the state is single-use, bound to the user and the platform and expires in ten minutes.
- Never retry a post-creation call blindly: an ambiguous outcome makes the target `unknown` and only `fetch_status` or the user resolves it. Move publication and target status only through the transition tables in `modules/publishing/domain.py` with a conditional update.
- Take limits, counting rules and API versions only from `platform_specs`, seeded from reviewed files in `apps/server/seeds/platform_specs` that cite official sources and the date they were verified. Never fill a spec from memory.
- A platform is usable only when its spec is enabled and the flags `publishing.enabled` and `publishing.<platform>` are on; seeding creates flags disabled and never enables one.
- Reserve credits per target under the reference type `publication_target`, commit them when the target is `published` and release them on failure, cancellation and a final `unknown`. Refresh tokens only through `AccountsService.refresh_account`, which holds the account row lock across the provider call and the credential write because refresh tokens may be single use.
- Keep `publication_targets.state` and every provider checkpoint server-side: never put them in a response, event, admin view, log or audit entry.
- Connect Instagram only through Facebook Login and the Page access token on `graph.facebook.com`; never use Instagram Login, `graph.instagram.com` or an Instagram app ID. Facebook Pages and Instagram share one Meta app.
- Give pull-based platforms (Instagram, Threads, Facebook, TikTok) only a short-lived signed URL from `MediaService.signed_url`, created per attempt and never stored or logged; never make an object public.
- Order blog targets that embed the video after the target they embed through `publication_targets.depends_on`, and fall back to the public share page when it fails. Create missing aspects as render-only renditions, never by rerunning the AI pipeline.
- Verify Meta and Threads callbacks only by their HMAC `signed_request` against the app secret, never by session or Origin, and answer data-deletion requests with a confirmation code the public status page can serve.
- Call `publication_settlement_hooks` in the transaction of every move of a publication to `completed`, `partially_failed`, `failed` or `cancelled`, with the charged plus still-held credits, and call its `changed` target hook with a `TargetSpendChange` in the transaction of every later move that changes a target's spend (retry, final release, reconciliation, user resolution).
- Never serve a share link with `blocked_at` set, and refuse new or re-shared links for its job (`share_blocked`) until `moderation.manage` lifts the block.
- Compute AI disclosure on the server from the job (`jobs.ai_disclosure`) and write it into each target through `modules/publishing/disclosure.py` on create and on every update; never let a client remove a required label (`422 disclosure_required`, also over MCP), and keep the database check that a required label is applied. Client-sent disclosure lines are discarded.
- Brand-aware captions and articles take the job's own brand profile (never the user's default), pass brand free text through the input guard as delimited data and remove banned words in code.

## MCP and integrations

- Implement MCP revision `2026-07-28` and keep `2025-11-25` legacy clients working on the same stateless Streamable HTTP endpoint (`MCP_RESOURCE_URL`) with the official SDK's low-level `Server`. Never add sticky sessions, redirects on that URL or a second transport. Details live in `docs/mcp.md` and `docs/integrations.md`.
- Mark every free-text tool argument `UntrustedText`; the registry checks it with `check_text` as `mcp_input` before the handler runs, and a refusal is a `refused` tool error with nothing priced, reserved or created.
- Add a tool only as a `ToolSpec` in the `mcp/registry.py` `ToolRegistry`: a name in `TOOL_SCOPES`, Pydantic input (`ToolInput`, `extra=forbid`, every value bounded) and output (`ToolOutput`) models, explicit `read_only`, `destructive`, `idempotent` and `open_world` booleans, rate-limit policies and a description that says what it does, when to use it and not, `Free` or the credit cost, and one example. Every result returns structured content matching the output schema, a text summary and resource links.
- Call module services from tool handlers only through the protocols in `mcp/ports.py` and their adapters in `mcp/backend`; tool models may reuse request and view models a module exports from its package. Run every tool as the user with the web app's ownership checks, guards, validation, sandbox and rate limits; MCP input is untrusted.
- Accept only MCP access JWTs (`typ: at+jwt`, `aud` = `MCP_RESOURCE_URL`) and `mtl_` API keys in MCP, and never accept either in the API; never accept API session tokens in MCP. Test both directions whenever a verifier changes.
- Answer a missing or invalid token with `401` and a `WWW-Authenticate` challenge naming `resource_metadata` and `scope`, and a missing scope with `403 insufficient_scope` naming every scope needed, never with a successful result. List only the tools, resources and prompts the token's scopes allow.
- Require `maxCredits` and `idempotencyKey` on every spending tool, check the estimate against both `maxCredits` and the connection's daily credit limit before anything is reserved, and record the spend with `IntegrationsService.reserve_spend` in the transaction that reserves the credits.
- Never delete, publish or save a memory without explicit confirmation: elicitation where the client declares it, otherwise no action and a single-use `confirmation_required` link (`add_memory` saves a `proposed` memory instead). Re-check scopes, ownership, credits and limits when a confirmed action runs.
- Return business failures as tool errors with the stable codes of `docs/mcp.md`, never as protocol errors.
- Never return system prompts or system skill content through a tool, resource, prompt, view or error; built-in skills appear only as their public summary.
- Store every authorization-server secret hashed (codes, refresh tokens, client secrets, API keys) and write the Redis deny key before the commit of every revocation. Fetch client ID metadata documents only through `SafeHttpClient` with the 10-second and 64 KiB limits; match redirect URIs exactly, ignoring only the port of loopback hosts; require PKCE `S256` and `resource`; return `iss` on every authorization response.
- Cap every scope a client is granted or uses by its `mcp_clients.allowed_scopes` ceiling (`scopes.client_ceiling`): consent, approval, code exchange, refresh and bearer authentication. Change a ceiling only through `IntegrationsAdminService.set_allowed_scopes` (recent re-authentication, audited), which narrows live grants and revokes empty ones with `scope_ceiling` (ADR 0088).
- Verify `private_key_jwt` assertions only through `ClientAssertions`: ES256, RS256 or EdDSA only, never `none` or HS*; `aud` only the issuer identifier as a single string, claims checked before any key fetch, `iss` = `sub` = client, at most five minutes, single-use `jti` in Redis (`integrations.assertion_jti`); key sets fetched only through `SafeHttpClient` with the document limits, behind the per-URI lock, cached at most an hour and failures cached for a minute. A key client never falls back to public authentication.
- Never log, audit or return a bearer token, refresh token, code or API key; logs carry the client ID and the grant or API key ID. Audit MCP writes with actor `mcp_client` or `api_key`.
- Keep MCP Apps views single-file and self-contained, without comments or external origins, with `_meta.ui.csp.resourceDomains` set to the media origin only and signed media URLs.
- Re-record the `mcp` eval cassettes (`python -m evals.run --mode cassette --record --suites mcp`) in the same pull request as any change to a tool's name, title, description, input schema or annotations, an MCP prompt or the authoring guide.

## Trust and safety

- Audit every moderation action and notify the owner after commit with the reason category, never the reporter, the details or the moderator's resolution.
- Check `email_suppressions` immediately before every email and skip a suppressed address; never log the address. Accept SES notifications only from `SES_NOTIFICATIONS_TOPIC_ARN` with a verified SNS signature.
- Record consent at registration: `acceptedTermsVersion` and `acceptedPrivacyVersion` must equal `legal.terms_version` and `legal.privacy_version`, and every acceptance is a new `user_consents` row, never an update.
- Protect the contact form with Turnstile and signed-out reports with Turnstile; keep `reports.create`, `contact.create`, `auth.*` and `oauth.*` failing closed.
- Grant welcome credits only through `CreditsService.grant` with the key `welcome:<userId>`.
- Enforce every rule of `docs/db/retention.md` with a task and a frozen-clock test, and list it in the "Enforcement" section.

## Observability and release

- Emit application metrics only through the helpers in `core/metrics.py`, with dimensions bounded by code; never add a metric call that blocks or raises in the request path.
- Give every alarm a runbook section in `docs/runbooks/alarms.md` and link it from the alarm; define dashboards, alarms and budgets only in `infra/aws/modules/observability`.
- Initialize error tracking only when `SENTRY_DSN` or `NEXT_PUBLIC_SENTRY_DSN` is set, with no default personal data, local variables or bodies, and scrub events with the log redaction rules.
- Give every container a stop period that covers its in-flight work and record it in `docs/reliability.md`. A long-running task that must survive a killed worker registers a `ResumableTask` with `core.tasks.stalled.resumable_tasks` (claim renews the aggregate's lease with a conditional update, give-up fails it and releases its credits), sharing the attempt cap of its retry strategy (ADR 0089). Only `api`, `mcp`, `worker-default`, `worker-generation` and `migrate` read the rendered env file; `worker-render` never does.
- Deploy to production only a `prod` commit that is on `develop` and deployed to staging successfully, promoting its images. The one exception is a production launched before staging exists (ADR 0093): the CodeBuild release builds each commit once into production's own immutable ECR repositories and never rebuilds an existing tag, and the promotion rule applies again as soon as staging exists. Create release tags only through `release.yml` (git-cliff, `cliff.toml`) after a successful production deploy; never commit to `prod` for a release, and never tag a CodeBuild release, which reports `sha-<12 characters>`. `RELEASE_VERSION` is written by `deploy.sh`, never by a parameter.

## Frontend

- Default to Server Components. Add `"use client"` only to leaf components that need it.
- Never call Axios from components. Data flows `features/<x>/api` (Zod-validated) → `features/<x>/hooks` (TanStack Query) → components.
- Build query keys only from each feature's `query-keys.ts`.
- Do not add `memo`, `useMemo` or `useCallback` unless a profile proves a gain; the React Compiler is on.
- Virtualize long lists. Load heavy components with `next/dynamic`.
- Keep server data in TanStack Query and UI state in Zustand.
- Build forms with react-hook-form and Zod resolvers.
- Never use `__proto__` or write through a computed key that can be any string; use a `Map` or a key typed as a union of known names. `motionile/no-prototype-pollution` enforces it; never disable it to pass.
- Use semantic HTML, label every input, keep focus visible and support keyboard navigation.
- Validate public environment variables in `src/config/env-schema.ts`; the build fails on invalid values.
- Add every new top-level `(user)` or `(super-admin)` segment to `NONCE_CSP_ROUTE_PREFIXES` in `src/config/nonce-csp.ts` and to the `proxy.ts` matcher.
- Build JSON-LD only with the builders in `lib/seo/json-ld.tsx` and cover each page type in `tests/unit/structured-data.test.tsx`. Keep every non-production deployment `noindex`.

## Testing

- Ship every change with tests at the right layer.
- Server unit tests use `tests/fakes` and never touch real I/O.
- Server integration tests use testcontainers Postgres, Redis and MinIO; each test runs in a rolled-back transaction unless it must observe committed concurrent transactions, in which case its fixture truncates the mutable tables.
- Root `tests/` holds e2e, security and load tests against a running stack.
- CI runs with `PROVIDERS_MODE=fake` and Cloudflare's dummy Turnstile keys.
- Put ClamAV and real-parser tests under `tests/integration/safety/` (the `integration-safety` job, image from `CLAMAV_IMAGE`). Build the EICAR string at runtime from fragments, never as a literal, and never use real child-safety material in fixtures.
- Keep every public and main signed-in page free of axe WCAG 2.2 AA violations (`a11y-browser` project). Lighthouse CI budgets (LCP 2.5 s, CLS 0.1, TBT 200 ms, accessibility 100, per-route script size) and `size-limit` totals block CI; never raise a budget to let an unrelated change pass.

## Git workflow

- Branch from `develop` as `phase-<n>/<slug>` or `feat/<slug>`.
- Open pull requests into `develop`. Release by opening a pull request from `develop` into `prod`.
- Write Conventional Commits (`feat`, `fix`, `build`, `ci`, `docs`, `test`, `refactor`, `chore`). commitlint enforces them.
- Never push directly to `develop` or `prod`, never force-push shared branches and never skip hooks. `prod` only fast-forwards to a commit already on `develop`; release tags `v*` come only from git-cliff in the production workflow.
- Merge only when every CI check is green; branch protection requires `ci-ok`, or the `motionile-ci` CodeBuild status while GitHub Actions is unavailable (ADR 0093).

## Definition of done

- `pnpm verify` passes locally and every CI job is green.
- Tests cover the change at the right layer.
- `docs/context.md`, the relevant ADRs and this file are updated when a decision changed.
- The API contract is regenerated and committed when the API changed.
- No comments, dead code or TODOs were added.
