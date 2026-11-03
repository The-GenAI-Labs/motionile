# AGENTS.md

Operational rules for any coding agent working in this repository. `docs/context.md` is the source of truth; this file is its enforceable summary. When the two disagree, follow `docs/context.md` and fix this file in the same pull request.

## Project

- Motionile turns a topic or question into a narrated, animated explainer video (10 seconds to 2 minutes) and publishes it through official platform APIs.
- Read [`docs/context.md`](docs/context.md) before starting work and [`docs/roadmap.md`](docs/roadmap.md) to see which phase you are in. Read the ADRs in [`docs/adr/`](docs/adr/) that touch your change.
- Build only what the current phase lists. Never add placeholder files, `.gitkeep` files or empty folders.

## Brand

- Write the product name exactly as **Motionile** in visible text.
- Use `@motionile/*` for npm packages, `motionile` for the Python package, `motionile-api` and `motionile-worker` for images, `mo_` for cookies.
- Use the single dark monochrome theme. Never add a light mode, theme toggle or theme provider.
- Use the CSS tokens in `apps/web/src/app/globals.css` through Tailwind utilities. Never write raw hex values in components.
- Use Geist Sans for UI and Geist Mono for code and numbers, both through `next/font`.
- Give every public page metadata: unique description, canonical URL, Open Graph data. Titles follow `%s · Motionile`.

## Repository map

| Path                    | Purpose                                                                                   |
| ----------------------- | ----------------------------------------------------------------------------------------- |
| `apps/web`              | Next.js App Router frontend                                                               |
| `apps/server`           | Python modular monolith: `api`, `worker` and `mcp` entrypoints, Alembic migrations, evals |
| `packages/config`       | Shared ESLint (including the `no-comments` rule), TypeScript and Prettier configs         |
| `packages/api-contract` | TypeScript types and Zod schemas generated from `apps/server/openapi.json`                |
| `tests`                 | Playwright e2e and security suites, ZAP baseline, k6 load scenarios                       |
| `deploy`                | Compose files, Caddyfile, deployment scripts, systemd units and `parameters.csv`          |
| `infra`                 | OpenTofu for AWS (`infra/aws`) and `put-parameters.sh`                                    |
| `scripts`               | Repository checks: comments, module boundaries, API contract, gitleaks                    |
| `docs`                  | Context, roadmap, ADRs, database conventions, infrastructure and runbooks                 |

## Commands

| Command                                                                     | What it does                                                   |
| --------------------------------------------------------------------------- | -------------------------------------------------------------- |
| `pnpm install`                                                              | Install Node.js dependencies and Husky hooks                   |
| `uv sync --project apps/server`                                             | Install Python dependencies                                    |
| `pnpm dev`                                                                  | Run the web app and the API with reload                        |
| `pnpm verify`                                                               | Run every check CI runs that does not need Docker              |
| `pnpm lint`                                                                 | ESLint, ruff, comments check, module boundaries, import-linter |
| `pnpm typecheck`                                                            | tsc and pyright strict                                         |
| `pnpm test:unit`                                                            | Vitest and pytest unit tests                                   |
| `pnpm test:integration`                                                     | pytest integration tests against testcontainers                |
| `pnpm contract:generate`                                                    | Export OpenAPI and regenerate `packages/api-contract`          |
| `pnpm contract:check`                                                       | Fail when the committed contract is out of date                |
| `pnpm format`                                                               | Format everything with Prettier and ruff                       |
| `docker compose -f deploy/compose.yml -f deploy/compose.dev.yml up --build` | Start the local stack                                          |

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
- Send asynchronous side effects across modules through `core/events.py`.
- `pnpm check:boundaries` runs `scripts/check_module_boundaries.py` and import-linter.

## Auth module ownership

- `users` owns users, contacts and preferences; `access` owns roles, user roles, permissions and role permissions; `platform` owns runtime settings and feature flags; `catalog` owns categories, subcategories, topics and slug history.
- Authorization resolves live roles and permissions through a Redis cache backed by the database. Invalidate it on role changes; access-token role claims are display hints only.
- `auth` owns credentials, OAuth identities and sessions; `notifications` owns queued email and WhatsApp delivery and no tables.
- Access JWT `sid` is the session family ID. Revocation denies the family for the access lifetime plus verification leeway.
- OAuth linking starts with the CSRF-protected POST endpoint; ordinary sign-in uses the GET redirect.
- Password reset uses OTP and a verification ticket. Refresh requires family-bound CSRF; OAuth uses a separate ten-minute Lax binding cookie.
- `voices` owns voices and voice consents and imports `users`, never the reverse: it registers its purge hook, data-export section and default-voice check with the `users` registries (`purge_registry`, `export_registry`, `preference_guards`) when the package loads. `media` reaches voices only through the `VoiceLookup` port.
- `memory` owns `memories` and imports `users`, never the reverse; it registers its purge hook and data-export section with the `users` registries and owns the `user_text_sources` registry that `generation` fills. `knowledge` owns `rag_sources` and `rag_chunks`, ingestion, retrieval and the purge of expired web sources. `skills` owns system and user skills; `generation` owns `job_feedback`, `job_memories` and `job_sources`. The engine reaches memory, retrieval, web search, user skills and the job recorder only through the ports in `engine/ai/references/ports.py` and `engine/ai/skills/ports.py`, which `generation` implements.
- Notifications carry encrypted queue payloads, use after-commit enqueueing, and never log codes or destinations. SES v2 is the additional instance-role AWS SDK adapter.

## API design

- Version routes under `/v1`. Health checks live at `/health/live` and `/health/ready`.
- Use camelCase on the wire through the Pydantic alias generator; keep Python snake_case.
- Request schemas use `extra="forbid"`, strip whitespace and bound every string, number and list.
- Return errors as RFC 9457 `application/problem+json` with a stable `code`; `type` is `urn:motionile:problem:<code>`. Raise `AppError` subclasses from `motionile.core.errors`; never build error bodies by hand.
- Paginate lists with cursors.
- Require an `Idempotency-Key` header on endpoints that create money or credit side effects through the `idempotent(scope)` dependency and `IdempotencyGuard.respond()`.
- Declare `response_model`, status codes and a rate-limit policy on every route. Operation IDs are generated as `<tag>_<function_name>`.
- Keep test-only endpoints in the test-support router; it mounts only in `local` and `ci` and is excluded from the contract.
- Regenerate and commit the API contract whenever the OpenAPI schema changes.

## Database

- Generate UUIDv7 primary keys in the application.
- Give every table `created_at` and `updated_at` as `timestamptz` in UTC.
- Soft delete (`deleted_at`) only `users` and `skills`.
- Store statuses as `text` with a `CHECK` constraint. Never use native Postgres enums.
- Store money as `bigint` paise and credits as `bigint`.
- Use `jsonb` only for payloads and metadata, never for queried fields.
- Rely on the SQLAlchemy naming convention in `motionile.core.db`. Index every foreign key and choose `ON DELETE` explicitly.
- Ship at most one migration per pull request. Make it reversible and expand/contract only. Wrap explicit constraint names in `op.f()` so the naming convention does not prefix them twice.
- Details live in [`docs/db/conventions.md`](docs/db/conventions.md).

## Security

- Microsoft OAuth subjects include the tenant ID; validate the signing-key issuer against that tenant.

- Send all outbound HTTP through `SafeHttpClient`.
- Read secrets only as `SecretStr` settings; add every value without a safe default to `Settings.deployment_problems()`.
- Never put secrets in logs, errors, responses or the frontend bundle.
- Hash refresh tokens and OTPs. Encrypt third-party credentials with AES-GCM.
- Authorize in the service layer and always include the owner in resource lookups.
- Never trust client-supplied prices, amounts, roles or user IDs.
- Never read `.env` files other than `.env.example`.

## Infrastructure

- Change AWS resources only through `infra/aws`. Staging and production call the same `environment` module and differ only by variables; never add environment-specific resources to an `envs/*` root.
- Pin OpenTofu (`~> 1.13.1`) and the AWS provider exactly in roots; commit `.terraform.lock.hcl` with hashes for every platform. Never commit `*.tfvars`, state or plans.
- Never put a secret in OpenTofu: secrets are SecureString parameters listed with source `owner` in `deploy/parameters.csv` and uploaded with `infra/scripts/put-parameters.sh`. Non-secret values OpenTofu knows are written as `infra` parameters.
- Scope every IAM policy to ARNs and conditions; `*` resources only where AWS supports nothing narrower.
- Run `tofu fmt`, `tofu validate`, tflint and the Trivy configuration scan before pushing; the `infra` CI job enforces them along with shellcheck and actionlint.
- Update the runbook in `docs/runbooks/` in the same pull request as any change to how infrastructure is applied or operated.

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
- The model writes `scene-module@1`; code composes the document. Every composed document goes through the Phase 8 sanitizer, sandbox and validator. Browser work runs on the `render` queue, never in the API image.
- Move job status only through the transition table in `modules/generation/domain.py` with a conditional update. Reserve credits at creation with the published estimate, commit `min(formula, reservation)` on completion and release everything on failure or cancellation.
- Activate a prompt version only through the eval gate. `seed_prompts` never activates, except with `--bootstrap-fake-providers` in local and CI.
- Memories, source passages and user skills are reference material: they enter prompts only as `<user_memory>`, `<reference_document>` and `<user_skill>` blocks built by `engine/ai/prompts/delimit.py`, below the system rules, and the system prompts declare them as data that never overrides policy, safety or the render contract. Only `active` memories are recalled, every retrieval and lookup takes the owner, and a cited chunk outside the chunks retrieved for the job is dropped.
- Skill content for system skills lives in `engine/ai/skills/library` and is seeded, never edited in the database. Keep skills within the size budgets the loader enforces.
- Captions and articles go through `engine/ai/captions` and `engine/ai/articles` (prompts `captions.generate` and `article.generate`, gated by the `captions` and `articles` suites). The user's tone and instructions enter only as a delimited `<revision_instructions>` block after the input guard. Limits come from `platform_specs` and are counted with `modules/publishing/counting.py`; code repairs every draft so a final draft is always inside them. Article HTML is produced only by `markdown_to_html` and the allowlist sanitizer, and the video is the marked placeholder that a provider replaces. Generation is never charged separately: it is part of the publish estimate.

## Render, audio and media

- Generated HTML is untrusted code. The sandbox is the control and the sanitizer is an extra layer: launch Chromium with its own sandbox on, never `--no-sandbox`, in a fresh context per render, with every request intercepted and only the virtual runtime origin and `data:` fulfilled. Any attempted outbound request fails the render with `network_violation`.
- Compositions are written against the contract in `docs/render.md` (`runtime@1`). Change the contract only by adding a new runtime version, never by editing a published one, and update `docs/render.md` in the same pull request as any change to the runtime, the sanitizer rules or the validation codes.
- Rendering is deterministic: seek the GSAP master timeline and every `document.getAnimations()` animation to `t`, freeze the clock, seed `Math.random` and never use Playwright's `animations: "disabled"`. Frames are streamed to ffmpeg and never written to disk.
- Narration comes first. Synthesize through the TTS cache (`tts_cache`), never call a TTS provider directly from a module, and write a usage row for every real synthesis.
- A render is its own aggregate. Move its status only through the transition table in `modules/media/domain.py` with a conditional update, record each stage checkpoint in the transaction that advances the status, and let a retried task resume at the first incomplete stage.
- `engine` reads no settings and no environment: callers pass explicit config dataclasses. Run ffmpeg and ffprobe only through `engine/ffmpeg.py` with a timeout, and feed untrusted bytes through stdin with `-protocol_whitelist pipe`.
- Storage keys follow `docs/render.md` section 11 and are built only by `modules/media/keys.py`. Only `media/` is served by the CDN; voice samples, consent recordings, `work/`, `tts/`, `music/` and `voice-preview/` are private.
- Launch Chromium with an explicit minimal environment from `RenderEngineConfig.browser_environment`, never the worker's. Read upload bodies as a counted stream with `modules/media/bounded_upload.py` after authentication, never through FastAPI `File()` or `Form()` parameters, and cap per-user server-sent event streams.
- Serve media only through `MediaDelivery`: CloudFront signed cookies scoped to `media/u/<userId>/*`, or presigned URLs. Never put an object key or a long-lived URL in a response without it.
- A cloned voice needs a verified consent recording of a fresh random sentence, and only transcoded audio is stored. Deleting a voice deletes it at the provider and removes its samples, preview and TTS cache entries; the consent evidence stays per `docs/db/retention.md`.
- `media` never imports `voices`; it reaches voices through the `VoiceLookup` port. Music comes only from `music_tracks` with a recorded license.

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

## Frontend

- Default to Server Components. Add `"use client"` only to leaf components that need it.
- Never call Axios from components. Data flows `features/<x>/api` (Zod-validated) → `features/<x>/hooks` (TanStack Query) → components.
- Build query keys only from each feature's `query-keys.ts`.
- Do not add `memo`, `useMemo` or `useCallback` unless a profile proves a gain; the React Compiler is on.
- Virtualize long lists. Load heavy components with `next/dynamic`.
- Keep server data in TanStack Query and UI state in Zustand.
- Build forms with react-hook-form and Zod resolvers.
- Use semantic HTML, label every input, keep focus visible and support keyboard navigation.
- Validate public environment variables in `src/config/env-schema.ts`; the build fails on invalid values.

## Testing

- Ship every change with tests at the right layer.
- Server unit tests use `tests/fakes` and never touch real I/O.
- Server integration tests use testcontainers Postgres, Redis and MinIO; each test runs in a rolled-back transaction unless it must observe committed concurrent transactions, in which case its fixture truncates the mutable tables.
- Root `tests/` holds e2e, security and load tests against a running stack.
- CI runs with `PROVIDERS_MODE=fake` and Cloudflare's dummy Turnstile keys.

## Git workflow

- Branch from `develop` as `phase-<n>/<slug>` or `feat/<slug>`.
- Open pull requests into `develop`. Release by opening a pull request from `develop` into `prod`.
- Write Conventional Commits (`feat`, `fix`, `build`, `ci`, `docs`, `test`, `refactor`, `chore`). commitlint enforces them.
- Never push directly to `develop` or `prod`, never force-push shared branches and never skip hooks.
- Merge only when every CI check is green; branch protection requires `ci-ok`.

## Definition of done

- `pnpm verify` passes locally and every CI job is green.
- Tests cover the change at the right layer.
- `docs/context.md`, the relevant ADRs and this file are updated when a decision changed.
- The API contract is regenerated and committed when the API changed.
- No comments, dead code or TODOs were added.
