# Roadmap

Motionile is built in twenty-one phases. The first twelve are complete, Phase 13 is complete in code with its staging acceptance checks and owner decisions open, Phases 14 to 20 turn the documented follow-ups into scheduled work, and Phase 21 adds Motionile Studio. Each phase lands as one or more pull requests into `develop`, merges only with `ci-ok` green, and is released to production by fast-forwarding `prod` to a commit already deployed from `develop`. A phase is done only when every "done when" item holds; the owner's launch checks for Phase 12 are tracked in [`runbooks/go-live-checklist.md`](runbooks/go-live-checklist.md). The Phase 13 launch items are tracked in the same checklist and in [Phase 13](#phase-13--safety-hardening-brand-profiles-video-types-and-scene-media) below, and the [Next](#next) section lists the documented follow-ups.

## Phase 1 — Foundation, tooling and CI

**Status:** complete.

**Scope:** pnpm and Turborepo monorepo; shared ESLint, TypeScript and Prettier configs; the `no-comments` ESLint rule and `scripts/check_no_comments.py`; module-boundary checks with import-linter; FastAPI, MCP and worker entrypoints with health routes; settings and structured logging; Alembic with the first migration (extensions and procrastinate schema); OpenAPI export and the generated API contract; Next.js skeleton with the brand theme and SEO defaults; Dockerfiles; Compose for development and production; Playwright, ZAP and k6 harnesses; Husky, lint-staged and commitlint; agent instruction files; documentation; the CI pipeline.

**Done when:**

- `pnpm install` and `pnpm verify` pass from a clean clone.
- `uv run pytest -m unit` and `uv run pytest -m integration` pass in `apps/server`.
- The development Compose stack starts, migrations apply, `api` and `mcp` answer `/health/live`, both workers stay running, and the web app serves the home page.
- The comments, module-boundary and import-linter checks fail on violating fixtures and pass on real code.
- `contract:check` passes and fails after a deliberate API change.
- Husky runs on commit, commit message and push.
- Every CI job passes on the pull request.

## Phase 2 — Core platform and database blueprint

**Status:** complete.

**Scope:** async database engine and session management; Redis client; RFC 9457 error handling; camelCase base schemas; cursor pagination; UUIDv7 IDs; clock abstraction; domain events; `SafeHttpClient`; request ID middleware; rate limiter with the sliding-window Lua script and policies; Turnstile verification; storage adapter for the S3 API; settings store; the complete schema blueprint in `docs/db/` and the migrations for it; readiness checks for Postgres and Redis.

**Done when:**

- `/health/ready` reports Postgres and Redis status.
- Every table in the blueprint exists with the conventions in `docs/db/conventions.md`, and its migration upgrades and downgrades cleanly.
- Rate limits return 429 with `Retry-After` and `RateLimit-*` headers, proven by security tests.
- `SafeHttpClient` blocks private, loopback, link-local and metadata addresses, proven by tests.

## Phase 3 — Staging infrastructure and continuous deployment

**Status:** complete.

**Scope:** OpenTofu under `infra/aws` for EC2 with an EBS data volume, ECR, S3, CloudFront, WAF, SES, SSM and CloudWatch; Neon or RDS for Postgres; `_deploy.yml`, `deploy-staging.yml` and `deploy-production.yml` with OIDC; `deploy.sh` with migrate, `compose up --wait` and rollback; `nightly.yml`; Vercel projects for both branches; submission of platform developer applications for publishing.

**Done when:**

- A merge into `develop` deploys to staging automatically and the staging health checks pass.
- A merge into `prod` deploys the same images to production after reviewer approval.
- A failed deploy rolls back to the previous images.
- Nightly load, ZAP full scan and full evals run against staging.
- Developer applications for every publishing platform have been submitted.

## Phase 4 — Auth backend

**Status:** complete.

**Scope:** registration, password login, OTP login, verification tickets, OAuth with Google, GitHub and Microsoft, password reset, sessions, refresh rotation with reuse detection, revocation denylist, JWKS endpoint, CSRF, origin guard, CORS, security headers, Turnstile on sensitive routes, rate-limit policies for auth.

**Done when:**

- Every flow in `docs/context.md` section 7 works end to end against fakes.
- Cookie names, attributes and lifetimes match the context exactly.
- Security tests cover CSRF, origin, CORS, rate limits, JWT tampering, refresh reuse, Turnstile and token leakage.

## Phase 5 — Auth frontend

**Status:** complete.

**Scope:** login, register, verify, forgot-password, reset-password and refresh pages; proactive refresh with a Web Lock; shared refresh on `401 token_expired`; the session-expiry handler; the server guard in `(user)/layout.tsx`; `proxy.ts`.

**Done when:**

- e2e tests cover every auth journey, including expiry, refresh and the no-loop guarantee on `/refresh`.
- Multiple tabs share one refresh.
- All auth pages are accessible and keyboard navigable.

## Phase 6 — Users, RBAC, admin console and catalog

**Status:** complete.

**Scope:** user profile, contacts, preferences, avatar, export and deletion; live RBAC enforcement; runtime settings and feature flags; audit and analytics views; the catalog module; the admin console for users, roles, audit, settings, flags and catalog; public explore pages with ISR, sitemap, redirects and JSON-LD.

**Done when:**

- Admin actions are authorized in services and recorded in audit logs.
- Role and permission changes affect active sessions immediately without trusting token role claims.
- Profile management, export and the 30-day deletion and restore flow work end to end.
- Runtime settings and feature flags use schema validation, optimistic concurrency, audit and cache invalidation.
- Explore pages are statically generated, revalidate on catalog changes and emit `BreadcrumbList` JSON-LD.
- `sitemap.ts` lists every public catalog page.

## Phase 7 — Credits and billing

**Status:** complete.

**Scope:** products with immutable financial fields and versions; credit lots, reservations and the append-only ledger; usage records; Razorpay orders, subscriptions with plan changes and cancellation, webhooks, refunds and reconciliation; the fake Razorpay for CI; payment and lifecycle notifications; the pricing page, the user billing area and the admin billing console. GST tax invoices are a documented follow-up ([ADR 0020](adr/0020-gst-inclusive-pricing-and-invoices-follow-up.md)); this phase sends receipts.

**Done when:**

- The ledger invariant holds under property-based tests and the nightly integrity check.
- Credit packs and subscriptions settle idempotently from the checkout handler, webhooks and reconciliation, including concurrently.
- Duplicate, concurrent and out-of-order webhooks never change balances twice, and subscription lifecycles reach the right state in any order.
- Refunds are bounded, support partial amounts and claw back only the unused credits of the refunded payment's lot.
- Reconciliation settles or expires stale orders and reports settlement mismatches.
- The e2e, security and load specs for billing pass in CI against the fake Razorpay.
- A real test-mode purchase, subscription and refund complete on staging with Razorpay's test keys and webhooks.

**Follow-up:** GST tax invoices with sequential numbering once the GST registration is final.

## Phase 8 — Render and audio engine

**Status:** complete.

**Scope:** the HTML runtime with bundled GSAP, sanitization, the network-isolated sandbox, frame capture with Playwright, ffmpeg encode and mux, loudness normalization, subtitles, background music ducking, renditions in 16:9, 9:16 and 1:1, TTS providers with word timestamps, voice cloning with consent, private S3 storage and CloudFront signed-cookie delivery.

**Done when:**

- A fixture composition renders to MP4 in all three formats on the `render` queue.
- Audio is normalized to −16 LUFS and scene timing matches narration.
- Videos play only for their owner through signed cookies.

## Phase 9 — AI generation pipeline and evals

**Status:** complete.

**Scope:** LangGraph pipeline with the Postgres checkpointer, guard check, storyboard with human approval, narration-first TTS, scene generation, composition, validation and repair, versioned prompts with canaries, usage records per stage, SSE progress, eval suites for planning, visuals, safety and captions with thresholds.

**Done when:**

- A topic produces an approved storyboard and a rendered video against fake providers.
- Failing scenes are repaired at most twice.
- Eval suites run in CI and block prompt versions that miss their thresholds.

## Phase 10 — Memory, RAG, web search and custom skills

**Status:** complete.

**Scope:** user preferences and memory, RAG with pgvector, web search through Tavily or Exa, custom skills in Claude's `SKILL.md` format with versions, scanning, sanitization, enablement and pinning, the skill router.

**Done when:**

- Context assembly uses memory, skills, RAG and search as described in section 9.
- User skills enter prompts only inside the delimited `<user_skill>` block and cannot override policy, proven by safety evals.
- Skill uploads are scanned and size-limited, proven by security tests.

## Phase 11 — Publishing connectors

**Status:** complete.

**Scope:** the `PublisherProvider` interface, connected accounts with encrypted credentials, per-platform captions and articles, publishing tasks with per-provider rate limits and per-target credits, scheduling, dependency ordering for blog embeds, render-only renditions, signed URLs for pull-based platforms, status reconciliation for unknown outcomes, per-platform feature flags, revocation and data-deletion callbacks, the share kit for platforms without an API. The reference is [`publishing.md`](publishing.md).

**Done when:**

- Every listed platform publishes through its official API against fakes.
- A post-creation timeout marks the target `unknown` and `fetch_status` resolves it without duplicate posts.
- Tokens never appear in logs or responses, proven by tests.
- Interrupted uploads resume from their checkpoints, and rate limits, scheduling, cancellation and per-target credits behave as specified, proven by integration tests against the fake platform server.
- The `captions` and `articles` eval suites pass their thresholds in CI and nightly.
- After deployment Dev.to publishes from staging (and any approved platform), recorded in [`runbooks/publishing-smoke.md`](runbooks/publishing-smoke.md).

## Phase 12 — MCP server, launch and hardening

**Status:** complete. The owner's production launch checks are tracked in [`runbooks/go-live-checklist.md`](runbooks/go-live-checklist.md).

**Scope:** the MCP server ([`mcp.md`](mcp.md)) on the official SDK with tools, resources, prompts, confirmations, subscriptions and MCP Apps views, covering creation with Motionile AI or the user's own model (the assistant writes the storyboard and scene modules, validates them for free and Motionile voices, validates and renders them), storyboard review, revisions, sharing, knowledge, memory and publishing; the OAuth 2.1 authorization server that Claude and ChatGPT connect through, with a consent screen, granular scopes and per-connection daily credit limits, plus API keys for programmatic clients ([`integrations.md`](integrations.md)); trust and safety, support, email deliverability and the DPDP consent record ([`trust-and-safety.md`](trust-and-safety.md), [`support.md`](support.md)); welcome credits, per-user caps and the global LLM spend cap; the threat model and ASVS mapping ([`security/`](security/threat-model.md)); performance, accessibility and reliability work ([`performance.md`](performance.md), [`accessibility.md`](accessibility.md), [`reliability.md`](reliability.md)); observability, budgets, release versioning and the production launch runbooks. The ECS move for `worker-render` is scheduled in [Phase 20](#phase-20--scale-out-infrastructure); its queue-depth signal ships in this phase.

**Done when:**

- Claude and ChatGPT connect through OAuth (authorization code with PKCE `S256`, resource indicators, a consent screen with granular scopes and a daily credit limit) and create a video with Motionile AI or with their own model that Motionile validates, voices and renders. API keys work for programmatic clients with the same scopes. The authorization server and MCP server conform to the recorded revision (2026-07-28, with 2025-11-25 legacy clients), proven by SDK-client integration tests and metadata checks.
- MCP covers storyboard review, revisions, sharing, deletion, knowledge, memory and publishing; every tool enforces its scope, validation, `maxCredits`, the daily credit limit and idempotency; destructive and outward-facing actions happen only after explicit confirmation; system skills and prompts stay confidential; invalid submissions are never charged; the `mcp` tool-selection eval passes its thresholds.
- The threat model and the ASVS mapping are complete, and every gap is fixed or listed in [Next](#next) with a plan.
- Lighthouse, bundle-size, load and security budgets pass in CI, and the full load test and ZAP full scan pass against production-like staging.
- The reliability scenarios and the backup, restore and rollback drills are documented with their results.
- Dashboards, alarms, budgets and the spend cap are defined as code.
- Production runs on the final domains with monitoring and alerting in place, and every item of the go-live checklist is checked by the owner.

Where each criterion is verified is listed in section 12 of [`context.md`](context.md#12-mcp-server-and-integrations-phase-12).

## Phase 13 — Safety hardening, brand profiles, video types and scene media

**Status:** complete in code. The staging acceptance checks below and the owner decisions are open; the go-live items are in [`runbooks/go-live-checklist.md`](runbooks/go-live-checklist.md) under "Safety, content credentials and media".

**Scope:**

- **Safety hardening:** a `safety` module that owns moderation of everything entering or leaving the system, a dedicated prompt-injection classifier with hardened system prompts and spotlighted untrusted text, malware and child-safety scanning of uploads, likeness and brand protection, a review queue, computed AI-disclosure labels and C2PA content credentials on every output. Safety checks fail closed in production.
- **Brand profiles:** colours, fonts, logo, tone, intro and outro, watermark, caption style and pronunciations, applied to every video, caption and article.
- **Video types beyond education:** product demos, promos, announcements, tutorials, listicles, data stories and more through a new `format` skill layer and `storyboard@3`.

The design is in [`safety.md`](safety.md), [`ai-policy.md`](ai-policy.md), [`skills.md`](skills.md), [`ai-pipeline.md`](ai-pipeline.md), [`render.md`](render.md), [`audio.md`](audio.md) and [`publishing.md`](publishing.md), with decisions in [ADR 0059](adr/0059-safety-module-and-fail-closed-checks.md) to [ADR 0075](adr/0075-scene-media-charging-scene-media-and-held-jobs.md).

**Done when** (status at the end of the phase):

- Every subject in the moderation table is checked as specified, with decisions logged, and suspected child-safety material never reaches a general moderation API. **Met in code and tests.**
- The injection classifier and hardened prompts pass the full red-team suite with zero leaks and zero policy violations. **Met offline** (`safety` suite, 146 cases); the live run needs the exported Prompt Guard model and provider keys.
- Every upload path is malware-scanned and, for images, child-safety scanned, failing closed in production. **Met in code and tests;** production image uploads stay off until a child-safety provider is contracted.
- Every rendition and thumbnail carries a verified C2PA manifest, and every publish sets the correct disclosure per platform. **Met in code and tests;** the certificate is from a private CA until the conformance programme issues a trusted one.
- Brand profiles are applied to video, captions and articles; all video types work end to end, with unsupported promotional claims rejected. **Met in code, tests and evals** (`formats`, `brand`).
- Generated and stock media render deterministically, carry provenance and attribution, and never contain text, real people or logos. **Met in code, tests and the `media` eval suite** (offline).
- The OpenAPI file and contract are regenerated, `pnpm verify` passes and every CI job is green. Checked on the pull request.
- After the merge is deployed, on staging: a branded promo with stock and generated media is created, published with the correct disclosure and verifies as C2PA-signed in a public verifier, and a malicious upload is blocked. **Open:** needs `tofu apply` of the signing key and bucket policy, the `HF_TOKEN` environment secret, a private-CA `PROVENANCE_CERT_CHAIN_PEM` and trust anchors, and stock keys.

Where each criterion is verified is listed in section 14 of [`context.md`](context.md#14-phase-13-done-when-criteria).

**Owner decisions** (design section 5): the child-safety provider (Thorn Safer, Hive, PhotoDNA or Google CSAPI); the named POCSO reporting owner and counsel's review of [`child-safety.md`](runbooks/child-safety.md); the legal-hold store (write-only prefix or an Object Lock bucket); the image providers (GPT Image confirmation and organisation verification, BFL FLUX 3, Gemini or none); the C2PA conformance programme, CA and TSA; the Hugging Face account that accepts the Llama 4 licence and the "Built with Llama" placement; ClamAV capacity on the 8 GiB staging host; the Pexels and Pixabay keys and whether stock credits appear on the end card; whether every output is labelled as synthetically generated information under IT Rules 3(3); `charging.generated_image_credits` and free brand intros; the privacy policy subprocessors (OpenAI, BFL or Google, Pexels, Pixabay, Hive or Thorn); the `moderation_events` retention periods; and the eleven video types.

## Phase 14 — Multi-factor authentication

**Status:** complete in code. The server side is in this phase's pull request; the web settings page, the challenge step, the admin reset and the admin enrolment redirect are in the frontend pull request. Phase 15 closes its accepted enrolment risk.

**Scope:** optional TOTP for every user and mandatory TOTP for every user who holds an admin role (ASVS V6.3.3, residual risk 1). Enrolment shows a secret and an `otpauth://` URI, confirms it with a first code and issues ten single-use recovery codes hashed with argon2id. Sign-in with a password, OAuth or an OTP that belongs to an enrolled user ends in an MFA challenge before any session is issued, and a password reset never removes or bypasses the second factor. Admin roles cannot be used until the holder has enrolled. Users can regenerate recovery codes and turn MFA off (when no admin role requires it); admins with `users.manage` can reset a user's MFA with a reason, which is audited and notifies the user. The TOTP secret is encrypted with AES-GCM under `ENCRYPTION_KEYS`; codes are rate limited and a code is accepted at most once per time step.

**Done when:**

- A user enrols, signs out, and cannot get a session again without a TOTP or recovery code; a used recovery code and a replayed TOTP are refused. **Met in code and tests** (`tests/unit/modules/auth/test_mfa.py`, `test_mfa_http.py`, `test_totp.py`; `tests/integration/test_mfa.py` written, run in CI).
- A password reset, an OAuth sign-in and an OTP sign-in all stop at the MFA challenge for an enrolled user. **Met in code and tests;** contact verification stops there too, after committing its writes, and the OAuth callback redirects to `/login/mfa`.
- A user with an admin role and no MFA is refused on every admin route with `mfa_enrollment_required` and is sent to enrolment by the web app. **Met on the server** (`RequirePermission`, `tests/unit/modules/test_admin_mfa_enforcement.py`; integration test written, run in CI); the web app sends the admin to `/settings/security?mfa=enrollment_required` (`MfaEnrollmentWatcher`, `apps/web/tests/unit/mfa-admin.test.tsx`).
- Secrets are encrypted at rest, recovery codes are stored only as argon2id hashes, and nothing about them reaches logs, errors or audits. **Met in code and tests.**
- One reversible migration, the regenerated API contract, unit and integration tests, the web settings page and challenge step, and `pnpm verify` pass. **Met for the server:** migration `0013`, the regenerated contract, unit tests passing and integration tests written (run in CI); ruff, the comment and boundary checks, pyright, the unit suite, the web typecheck and `contract:check` pass locally, and the full `pnpm verify` runs in CI; the web settings page and challenge step are in the frontend pull request with unit tests (`mfa-core`, `mfa-challenge`, `mfa-settings`, `mfa-admin`) and the `auth-browser` journey `tests/e2e/auth/mfa.spec.ts`; e2e admin sessions enrol through `enrolMfa` in `tests/support/admin.ts`.

The design is in [`auth.md`](auth.md#multi-factor-authentication) and [ADR 0081](adr/0081-totp-multi-factor-authentication.md).

## Phase 15 — Recent re-authentication and authorization hardening

**Status:** complete in code. Decision: [ADR 0086](adr/0086-recent-re-authentication-per-session-family.md) (a Redis proof per session family, so no migration).

**Scope:** recent re-authentication (ASVS V7.5.1, V7.5.2, residual risks 6 and 25): changing a contact, adding or removing a sign-in method and "revoke all sessions" need a password, TOTP or an OTP to the current primary contact within the last 10 minutes, recorded per session family. MFA setup, confirm, disable and recovery-code regeneration require re-authentication within 10 minutes (`POST /v1/auth/mfa/totp/setup`, `/totp/confirm`, `/disable` and `/recovery-codes`), so a stolen single-factor session cannot enrol an attacker's authenticator ([ADR 0081](adr/0081-totp-multi-factor-authentication.md) accepted risk). The 10,000 most common passwords ship as a local list and are refused when Have I Been Pwned is unavailable (V6.2.4, V6.2.12). `RequirePermission` and the MCP scope checks log `authz.denied` with the user, the permission or scope and the route (V16.3.2, V16.3.3). An ESLint rule refuses `__proto__` and computed-key assignment from untrusted input (V15.3.6). The settings page explains the phone option (V6.6.1). `docs/context.md` gains a field-visibility section (V8.1.2) and `docs/infrastructure.md` a logging inventory (V16.1.1).

**Done when:**

- Each sensitive action, the four MFA management routes included, answers `reauthentication_required` after 10 minutes and succeeds after a fresh re-authentication, in unit, integration and web tests. **Met in code and tests** (`tests/unit/modules/auth/test_reauthentication.py`, `test_reauthentication_http.py`, `tests/unit/core/security/test_reauthentication.py`, `tests/unit/modules/users/test_contact_reauthentication.py`, `apps/web/tests/unit/reauthentication.test.tsx`; `tests/integration/test_reauthentication.py` written, run in CI).
- A common password is refused with HIBP down; `authz.denied` events are emitted and tested; the ESLint rule fails on fixtures and passes on the code. **Met** (`tests/unit/core/security/test_common_passwords.py`; `tests/unit/modules/test_admin_mfa_enforcement.py`, `tests/unit/mcp_server/test_http.py`, `test_listing.py`; `packages/config/eslint/rules/no-prototype-pollution.test.mjs` with the fixtures in `packages/config/eslint/tests/fixtures/prototype-pollution`, and `pnpm lint` across the workspace).
- The ASVS mapping marks the covered requirements as met, and `pnpm verify` passes. **Met for the mapping** (V6.2.4, V6.2.12, V6.6.1, V7.5.1, V7.5.2, V8.1.2, V15.3.6, V16.1.1, V16.3.2 and V16.3.3, residual risks 6 and 25 closed); the checks run locally are listed in the pull request and the full `pnpm verify` runs in CI.

## Phase 16 — Account preferences and upload hardening

**Status:** complete in code. Migration `0014` (`user_preferences` onboarding columns and the `media.usage.read` permission) follows `0013`.

**Scope:** the first-run tour state moves from `localStorage` to a user preference so it follows the account across devices, migrating the browser value once. The avatar route moves from FastAPI `File()` to the bounded multipart reader; skill archive inspection moves into `parse_worker`; the 10 MiB scene upload cap becomes the runtime setting `media.scene_upload_max_bytes`. A dedicated `media.usage.read` permission replaces `jobs.read_all` on the media usage view. The last `delimit()` call sites (the memory extraction prompt and the router memory block) get a per-call data boundary, and the boundary argument becomes required.

**Done when:**

- The tour state persists across devices; the avatar and skill archive paths pass the upload security tests; the scene cap is read from settings; the permission is seeded and enforced. Done: `GET` and `PATCH /v1/users/me/preferences/onboarding` store the tour on `user_preferences` (forward only) and the web app migrates `mo-onboarding` once (`features/onboarding/legacy-onboarding.ts`); `PUT /v1/users/me/avatar` reads through `modules/media/bounded_upload.py` after authentication (`users.avatar`, `avatar_too_large`); skill archives are inspected only in `parse_worker` (`engine/skill_archive.py`, `tests/integration/safety/test_skill_archive_subprocess.py`); `media.scene_upload_max_bytes` caps scene uploads; `media.usage.read` is seeded by `0015` and enforced on `/v1/admin/media/usage`; root security specs `avatar-upload-bounds` and `skill-archive-attacks` cover the paths.
- `delimit()` cannot be called without a boundary, the prompt changes pass the eval gate offline, and `pnpm verify` passes. Done: the boundary is a required keyword (`test_delimit.py`); the input guard, memory extraction, skill router (memory block rendered per call) and skill summaries draw a per-call boundary; the skill summary retry note moved into the single context block, which created `skills.summary` version 3 (not activated, it goes through the `skill_summaries` gate); the eval cassettes were re-recorded from the scripted fake and the offline runs pass. Integration tests wait on CI (no Docker here).

## Phase 17 — Brand preview and scene media follow-ups

**Status:** complete in code.

**Scope:** `POST /v1/brand-profiles/{id}/preview` renders stills of the intro and end card for each aspect on the `render` queue, and the brand editor shows them. Media LLM calls count toward `ai.job_token_budget`. Stock candidates are ranked with one vision call over several thumbnails. The MCP Apps views show media requests, claims and the hold state, and `list_videos` titles each video by its storyboard title.

**Done when:**

- The preview endpoint is rate limited, owner-scoped, free and tested, and the editor displays the stills. Done: `POST` and `GET /v1/brand-profiles/{id}/preview` (`brand.render_preview`, 10 per hour per user and 60 per hour globally, one pending preview per user, queued below paid renders), the `brand.render_preview` task on the `render` queue, stills under `work/brand-previews/`, unit and router tests, and the "Rendered stills" panel with its tests.
- Token budget and ranking changes are covered by unit tests and the `media` eval suite; the MCP cassettes are re-recorded; `pnpm verify` passes. Done: `MediaLlmLedger.tokens_used` sums the job's usage rows, `media.rank` ranks stock thumbnails in one vision call (`test_ranking.py`, eval case `stock-rank-clean-01` and the `ranked_clean_first` metric), the `media` and `mcp` cassettes are re-recorded from the scripted fake, and the checks pass locally; the integration tests and `next build` wait on CI.

## Phase 18 — MCP and integrations hardening

**Status:** complete in code. Decision: [ADR 0088](adr/0088-mcp-client-scope-ceiling-key-clients-and-progress-subscriptions.md). Migration `0015` (down revision `0014`) adds `mcp_clients.jwks_uri` and `allowed_scopes`, the `scope_ceiling` revoke reason and the `publication_target` usage reference.

**Scope:** an admin-set allowed-scope list on `mcp_clients` (ASVS V10.4.11) that caps every grant; `private_key_jwt` client authentication for Client ID Metadata Document clients; render progress events published to `motionile://videos/{id}` subscriptions; generated articles for blog targets in `draft_publication`; a retried target counted against the daily limit again after its first settlement; bring-your-own-model renders gain user style skills, web search, the sources card and recorded `job_sources`; a root Playwright security suite for MCP (`tests/security/mcp`).

**Done when:**

- A grant can never exceed the client's ceiling; a `private_key_jwt` client authenticates and a forged assertion is refused.
- Subscribers receive progress updates; articles and the retry rule are covered by tests; custom renders record their sources.
- The MCP security suite covers token audiences, per-tool scopes, redirect mismatch, PKCE, code replay, refresh reuse, registration flooding, consent CSRF and canary confidentiality; cassettes are re-recorded; `pnpm verify` passes.

Where each criterion is met:

- **Ceiling:** `tests/unit/modules/integrations/test_scope_ceiling.py` (consent, approval, exchange, refresh, bearer, narrowing and revocation on lowering, re-authentication and audit) and `tests/security/mcp/client-hardening.spec.ts`.
- **`private_key_jwt`:** `tests/unit/modules/integrations/test_client_assertions.py` (ES256, RS256 and EdDSA clients authenticate; forged, symmetric, unsigned, expired, wrong-audience, wrong-issuer and replayed assertions, weak and private keys and unreachable key sets are refused) and the route test in `test_routes.py`.
- **Subscriptions:** `tests/unit/mcp_server/test_subscriptions.py` (render channel to video URI, coalescing, per-user stream slots that keep counting past the key lifetime, lost slots, the access-token lifetime cap) and `tests/security/mcp/subscriptions.spec.ts`.
- **Articles and the retry rule:** `tests/unit/mcp_server/test_draft_articles.py`, `tests/unit/modules/publishing/test_publication_settlement.py`, `tests/unit/modules/integrations/test_spend.py`.
- **Custom render sources:** `tests/unit/engine/ai/graphs/test_custom_render.py` (web search, sources card, own style skill) and `tests/unit/modules/generation/test_custom_render_service.py` (pricing, card, style checks).
- **Security suite:** `tests/security/mcp` (the four Phase 12 specs moved from `tests/security/api` plus `client-hardening.spec.ts` and `subscriptions.spec.ts`, which covers the listen-stream cap and subscribing to another user's video and its render), run by `pnpm --filter @motionile/tests run security`.
- **Migration:** `tests/unit/migrations/test_mcp_hardening_migration.py`; `tests/integration/test_migrations.py` (written, runs in CI).

## Phase 19 — Reliability and supply chain

**Status:** complete in code. Actions pinned by SHA with the `check:actions` lint, Dependabot for actions, the release SBOMs and Postgres `sslmode=verify-full` merged first; the stalled-task recovery ([ADR 0089](adr/0089-stalled-task-recovery-by-worker-heartbeat.md)), the migration owner and DML-only runtime role ([ADR 0090](adr/0090-migration-owner-and-dml-only-runtime-role.md), [`runbooks/database-roles.md`](runbooks/database-roles.md)), the `__Secure-` cookie names ([ADR 0091](adr/0091-secure-prefixed-cookie-names.md)) and the audited `sign_out_everyone` script ([`runbooks/auth.md`](runbooks/auth.md#sign-out-everyone)) complete it, with migration `0016` (owner-only purges of the append-only tables). Owner steps: create the `motionile` owner and `motionile_app` login roles on RDS (or Neon) and the `/motionile-deploy/<env>/DATABASE_MIGRATION_URL` parameter, and apply OpenTofu for the deploy role, before deploying (step 1 of the database roles runbook), run the kill drills of [`reliability.md`](reliability.md) on staging, and remove the old cookie names one release later.

**Scope:** a stalled-job retry task that resumes a job killed mid-stage from its checkpoint instead of failing it; GitHub Actions pinned by commit SHA with Dependabot updates (residual risk 8); a CycloneDX SBOM per image from Trivy attached to each release (V15.1.2); `sslmode=verify-full` for Postgres with the provider CA bundle (V12.3.2); a migration owner role separate from a DML-only runtime role (V13.2.2); `__Secure-` cookie names accepted alongside the old ones for one access-token lifetime (V3.3.1); an audited "sign out everyone" script with its runbook step (V7.4.5).

**Done when:**

- A job killed with `SIGKILL` resumes and completes in an integration test with no double charge.
- Every workflow step uses a pinned SHA and Dependabot is configured; the release workflow attaches SBOMs.
- The database settings, roles and cookie names are covered by tests and runbooks, and `pnpm verify` passes.

## Phase 20 — Scale-out infrastructure

**Status:** complete in code. Applying to staging and production is an owner step ([`runbooks/scale-out.md`](runbooks/scale-out.md)); every component is behind an `environment` flag that defaults to `false`. Validated with `tofu fmt`, `tofu validate` for both environments, tflint, the Trivy configuration scan, mock-provider plans with every flag on and the `tofu test` suite of `modules/network`; never applied. The security review fixes (2026-11-15) added the S3 gateway endpoint policy, Resolver query logging with `render_on_ecs`, `deploy/scripts/copy-redis-state.sh` and the signing key replacement at the Redis cut-over, the AUTH token requirement with `REDIS_REQUIRE_TLS`, the dedicated load balancer log bucket, `ELBSecurityPolicy-TLS13-1-2-Res-2021-06` and the validation of `edge_rate_limit_exempt_cidrs`. The ADR is [0082](adr/0082-render-egress-allowlist-and-task-role.md).

**Scope:** OpenTofu for `worker-render` on ECS with an Auto Scaling capacity provider that scales on the `QueueDepth` metric and a task role that cannot sign or read other secrets; an Application Load Balancer with AWS WAF and an IP rate limit in front of the API and MCP hosts; ElastiCache for Redis with TLS in transit and the application's TLS client settings (V12.3.1, residual risk 11); VPC endpoints for S3, KMS, SSM, ECR and CloudWatch, plus the render egress allowlist (residual risks 2 and 5, V13.2.4, ADR 0074). Runbooks cover the apply order and the cut-over.

**Done when:**

- `tofu fmt`, `tofu validate`, tflint and the Trivy configuration scan pass for both environments, and the modules are wired through the shared `environment` module only.
- The application connects to Redis over TLS in tests, the render worker runs with its own role, and the runbooks describe the apply and rollback.
- `pnpm verify` passes. Applying to staging is an owner step after the staging stack exists.

Annotations: `render_on_ecs` (module `render-cluster`), `edge_load_balancer` (modules `edge` and `waf`), `managed_redis` and `redis_cut_over` (module `cache`, `REDIS_REQUIRE_TLS`, optional `REDIS_CA_CERT_PATH`) and `private_endpoints` (module `network`) are wired through `modules/environment` only. The brief's "TSA host" is an address list (`render_tsa_egress_cidrs`) because security groups cannot filter by name; `redis_cut_over` was added so creating the cache, switching processes and deleting it are separate applies. Owner decisions: the provider and TSA address ranges, `render_min_tasks` (1, or 0 with a cold start), `edge_rate_limit_exempt_cidrs`, the Redis engine (Valkey by default) and node size, and when to apply each flag.

## Phase 21 — Motionile Studio

**Status:** backend and web editor complete in code; the Studio Playwright and axe runs on the CI stack are open. The design is [ADR 0092](adr/0092-studio-timeline-document-operations-and-export-compiler.md) and [`studio.md`](studio.md), with migration `0017` (`studio_projects`, `studio_revisions`, `studio_assets`, `studio_exports`) and the module `modules/studio`. Owner steps: review the `charging.studio_*` prices and the `studio.*` limits before launch; `studio.enabled` and `studio.agent_enabled` default on and switch the editor or the agent off without a deploy.

**Scope:** a browser video editor at `/studio` and `/studio/[projectId]` with the Studio agent in a chat panel beside a multi-track timeline. The server owns a `studio-timeline@1` document that the editor, the agent and MCP change only through typed operations, stored as append-only revisions with optimistic concurrency, undo, redo and restore; media is imported from completed Motionile videos or uploaded, scanned and turned into edit proxies, posters, thumbnail strips, waveforms and transcripts on the `render` queue; exports are compiled into one ffmpeg graph, signed with content credentials and charged by duration and resolution; the MCP tools `list_studio_projects`, `get_studio_project`, `edit_studio_project` and `export_studio_project` with the scopes `studio:read` and `studio:write`.

**Done when:**

- [x] The timeline document, its invariants and every operation with its inverse are covered by unit tests, and the operations parity fixture `tests/fixtures/studio/ops-parity.json` is generated from the server implementation.
- [x] The export compiler produces a frame-accurate cut at clip boundaries in a golden test on a small fixture (`tests/integration/engine/studio/test_studio_media.py`), and the proxy, poster, thumbnail strip and waveform are produced by real ffmpeg.
- [x] The agent edits from chat as typed operations applied as one `agent` revision that can be undone; invalid operations are rejected with codes and never applied partially (`studio` eval suite, `tests/unit/engine/ai/studio/`, `tests/unit/modules/studio/test_agent_service.py`).
- [x] Exports and agent turns reserve, commit `min(formula, reservation)` and release correctly; exports need an `Idempotency-Key` and resume from their checkpoints after a killed worker (`tests/unit/modules/studio/test_exports.py`).
- [x] The MCP tools check scopes, `maxCredits`, the daily limit and idempotency, and the `mcp` cassettes are re-recorded.
- [x] Migration `0017` upgrades and downgrades, the revision table is append-only and the runtime role gets only `SELECT, INSERT` on it; the OpenAPI file and contract are regenerated.
- [ ] A Studio export publishes through the publish composer (needs `publications` to accept a source other than a job; follow-up pull request with the billing and security reviews).
- [x] The web editor ships at `/studio` and `/studio/[projectId]` ([`studio.md`](studio.md#13-web-editor)): assistant chat, media bin with imports and uploads, preview, inspector, multi-track timeline, version history and export, with the TypeScript port of the operations checked against `ops-parity.json`, unit and Testing Library tests, and `pnpm verify` passing with it.
- [ ] The Studio Playwright journeys (`tests/e2e/studio`, project `studio-browser`) and the axe checks of `/studio` and `/studio/[projectId]` (`a11y-browser`) pass against the CI stack.

## Next

Documented follow-ups that are not scheduled in a phase, because each waits on an owner decision, a provider, staging data or a date. Each links to the document that holds its plan.

### Product and billing

- **GST tax invoices** with sequential numbering once the GST registration is final ([ADR 0020](adr/0020-gst-inclusive-pricing-and-invoices-follow-up.md)).
- **Team accounts and shared skills:** waits on the owner's decision on seats, a shared wallet and team pricing, which change the billing model.

### Infrastructure and operations

- **Retention jobs not yet due:** the `audit_log` and `usage_records` archive with partitioning (first rows due in 2028), the billing archive after 8 years (2035) and `voice_consents` 3 years after the voice is deleted (2029) ([`db/retention.md`](db/retention.md)).
- **Licences:** the owner decides on Redis 8 licensing (Valkey is the alternative) and publishes a third-party notices page ([`security/licenses.md`](security/licenses.md)).
- **Security state in Postgres** (residual risk 28): move account limits (`users.limit`) to a Postgres table and add a database check of session-family revocation to `principal_user`, so Redis becomes a cache that can be lost without lifting a limit or reviving a revoked session. It needs a migration, so it waits for a phase after the ones that hold the next migration numbers (Phases 14 and 16). Until then the cut-over copy and the signing key replacement of [`runbooks/scale-out.md`](runbooks/scale-out.md#2-managed-redis) cover the planned move to ElastiCache.
- **Domain-based render egress** (residual risks 26 and 27): Route 53 Resolver DNS Firewall on the VPC with an allowlist of the names the render path resolves (provider, TSA, AWS endpoints, database), built from the Resolver query logs of a staging week, and AWS Network Firewall with TLS SNI rules for the render subnets so a shared CDN address reaches only the provider's host names. Both have a fixed hourly cost per environment and go behind their own `environment` flag ([ADR 0082](adr/0082-render-egress-allowlist-and-task-role.md)).
- **Least-privilege render worker** (residual risk 30): give the render worker its own Postgres role with access to the render, job, voice, music, brand and runtime asset tables it reads and the render tables it writes, and drop `ENCRYPTION_KEYS` from its task definition and Compose environment. No render-queue task encrypts or decrypts today; the key ring is required only because `Settings.deployment_problems()` asks every role for `ENCRYPTION_KEYS`, so the change makes the key ring optional for `APP_ROLE=render_worker`.

### Safety, brand and scene media

- **Live classifier recall:** wire the ONNX Prompt Guard classifier into `evals/safety/classifier.py`, measure it on the real export and gate `classifier_recall` ([`evals.md`](evals.md)); re-record the OpenAI moderation fixtures from a live call (today they follow the documented response shape).
- **Threshold calibration:** replace the placeholder moderation thresholds and the Hive CSAM and adult thresholds (0.5) with values calibrated on eval and staging data ([`safety.md`](safety.md#41-calibration)).
- **Legal-hold store:** move to a separate S3 Object Lock bucket if the owner chooses it (decision 3); `S3EvidenceWriter` would add the retention mode and date.
- **Voice samples:** transcribe and moderate cloned-voice samples if the owner accepts the provider cost.
- **Render test bed:** confirm libass weight selection in variable fonts and the ffmpeg pipe behaviour for MP4 inputs on the CI test bed once CI runs again.
- **Disclosure:** the TikTok inbox path (`creator_in_app`) once the provider supports inbox uploads; Facebook post-edit disclosure after a move to Graph API v27.0.

### MCP and integrations

- **Tasks extension** for `create_video`, `render_custom_video`, `revise_video` and `publish` once the Python SDK and Claude or ChatGPT support it; polling stays the fallback ([ADR 0053](adr/0053-mcp-server-on-the-official-sdk.md)).
- **`OAUTH_REQUIRE_RESOURCE_ON_REFRESH=true`** once Claude and ChatGPT are confirmed to send `resource` on refresh.
- **Sender-constrained refresh tokens** when the assistants support DPoP (residual risk 10).
- **Live MCP evals:** tune the live thresholds of the `mcp` suite from the first nightly run, and move tool sequencing into server instructions and prompts if a connector directory listing is pursued ([`evals.md`](evals.md)).
- **Light theme for MCP Apps views** only if a directory review requires it, through a new ADR ([ADR 0054](adr/0054-mcp-apps-ui-resources.md)).

### Security gaps and partials from the ASVS mapping

From [`security/asvs.md`](security/asvs.md) and the residual risks of [`security/threat-model.md`](security/threat-model.md) section 5:

- **Public-page CSP** (V3.4.3; residual risk 9): move public pages to hashes when Next.js can hash its inline flight scripts for static output ([ADR 0058](adr/0058-content-security-policy-revisited.md)).
- **HTTP on the API and MCP hosts** (V4.1.2): answer plain HTTP with an error instead of a redirect once ACME HTTP-01 is confirmed unnecessary.
- **Old cookie names** (V3.3.1): remove the fallback to `mo_csrf` and `mo_auth` (`LEGACY_CSRF_COOKIE`, `LEGACY_HINT_COOKIE` in `core/security/cookies.py` and `apps/web/src/lib/auth/cookie-names.ts`) in the first release after production has run Phase 19 for at least one access-token lifetime ([ADR 0091](adr/0091-secure-prefixed-cookie-names.md)).
- **Session lifetime** (V7.1.1): the owner decides between the current 60-day absolute lifetime and 30 days.
- **Key management policy** (V11.1.1): the owner adopts rotation periods for `ENCRYPTION_KEYS` and `AUTH_JWT_KEYS`.
- **Media signing** (V11.2.3): presigned S3 URLs or CloudFront's newer signing options if AWS adds them.
- **SNS signatures** (V11.4.1; residual risk 14): refuse SNS signature version 1 once staging shows version 2 on confirmations. The certificate is trusted through the HTTPS fetch from the regional SNS host without chain validation, as recorded in [ADR 0055](adr/0055-email-suppression-through-ses-notifications.md).

Accepted residual risks that need no work unless circumstances change: prompt injection steering an assistant to spend or publish (bounded by `maxCredits`, daily limits and confirmations), consent phishing with look-alike clients (warnings, the verified list and admin blocks), a Chromium zero-day in the render sandbox (current images and no secrets in Chromium's environment; the render worker's own secrets are the least-privilege item above), up to 60 seconds of MCP access after a suspension, and the global LLM spend cap being off until the owner sets it at launch.
