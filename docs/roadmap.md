# Roadmap

Motionile was built in thirteen phases. The first twelve are complete, and Phase 13 is complete in code with its staging acceptance checks and owner decisions open. Each phase lands as one or more pull requests into `develop`, merges only with `ci-ok` green, and is released to production by fast-forwarding `prod` to a commit already deployed from `develop`. A phase is done only when every "done when" item holds; the owner's launch checks for Phase 12 are tracked in [`runbooks/go-live-checklist.md`](runbooks/go-live-checklist.md). The Phase 13 launch items are tracked in the same checklist and in [Phase 13](#phase-13--safety-hardening-brand-profiles-video-types-and-scene-media) below, and the [Next](#next) section lists the documented follow-ups.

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

**Scope:** the MCP server ([`mcp.md`](mcp.md)) on the official SDK with tools, resources, prompts, confirmations, subscriptions and MCP Apps views, covering creation with Motionile AI or the user's own model (the assistant writes the storyboard and scene modules, validates them for free and Motionile voices, validates and renders them), storyboard review, revisions, sharing, knowledge, memory and publishing; the OAuth 2.1 authorization server that Claude and ChatGPT connect through, with a consent screen, granular scopes and per-connection daily credit limits, plus API keys for programmatic clients ([`integrations.md`](integrations.md)); trust and safety, support, email deliverability and the DPDP consent record ([`trust-and-safety.md`](trust-and-safety.md), [`support.md`](support.md)); welcome credits, per-user caps and the global LLM spend cap; the threat model and ASVS mapping ([`security/`](security/threat-model.md)); performance, accessibility and reliability work ([`performance.md`](performance.md), [`accessibility.md`](accessibility.md), [`reliability.md`](reliability.md)); observability, budgets, release versioning and the production launch runbooks. The ECS move for `worker-render` is a follow-up in [Next](#next); its queue-depth signal ships in this phase.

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
- **Scene media:** AI-generated images and licensed stock photos and clips inside animated scenes (`runtime@1.1`), with deterministic rendering, provenance and attribution.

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

## Next

Documented follow-ups that are not scheduled in a phase yet. Each links to the document that holds its plan.

### Product and billing

- **GST tax invoices** with sequential numbering once the GST registration is final ([ADR 0020](adr/0020-gst-inclusive-pricing-and-invoices-follow-up.md)).
- **Team accounts and shared skills.**
- **First-run tour state per account:** the guided first video keeps its state per browser (`localStorage` key `mo-onboarding`); a user preference would carry it across devices.

### Infrastructure and operations

- **Rendering on ECS with autoscaling:** move `worker-render` to ECS with an Auto Scaling capacity provider that scales on the `QueueDepth` metric (`Queue=render`, `Status=todo`) that `ops.publish_queue_depths` already publishes ([ADR 0057](adr/0057-release-versioning-and-observability.md)); put the API and MCP hosts behind an ALB with a WAF and an IP limit, and add an egress proxy or VPC endpoints (threat-model residual risks 2 and 5; ASVS V13.2.4).
- **ElastiCache** for Redis, with TLS to Redis and service-to-service TLS (ASVS V12.3.1; residual risk 11).
- **Stalled-job retry task:** a procrastinate job killed with `SIGKILL` stays `doing`; today the render sweeper fails it after `RENDER_STALL_SECONDS` (15 minutes) and releases the credits. A stalled-job retry task would resume it instead ([`reliability.md`](reliability.md)).
- **Pin GitHub Actions by commit SHA** with Dependabot updates (residual risk 8).
- **Retention jobs not yet due:** the `audit_log` and `usage_records` archive with partitioning (first rows due in 2028), the billing archive after 8 years (2035) and `voice_consents` 3 years after the voice is deleted (2029) ([`db/retention.md`](db/retention.md)).
- **Licences:** the owner decides on Redis 8 licensing (Valkey is the alternative) and publishes a third-party notices page ([`security/licenses.md`](security/licenses.md)).

### Safety, brand and scene media (Phase 13 follow-ups)

- **Live classifier recall:** wire the ONNX Prompt Guard classifier into `evals/safety/classifier.py`, measure it on the real export and gate `classifier_recall` ([`evals.md`](evals.md)); re-record the OpenAI moderation fixtures from a live call (today they follow the documented response shape).
- **Threshold calibration:** replace the placeholder moderation thresholds and the Hive CSAM and adult thresholds (0.5) with values calibrated on eval and staging data ([`safety.md`](safety.md#41-calibration)).
- **Worker-render egress allowlist:** a host-level egress rule that lets the render worker reach only the TSA, S3, KMS, Neon and Redis, closing the native C2PA TSA exception ([ADR 0074](adr/0074-c2pa-content-credentials-kms-signer-and-tsa-egress-exception.md)); the ECS move would also give the render worker its own role instead of the shared instance role that can sign.
- **Legal-hold store:** move to a separate S3 Object Lock bucket if the owner chooses it (decision 3); `S3EvidenceWriter` would add the retention mode and date.
- **Upload paths:** move the avatar route from FastAPI `File()` to the bounded multipart reader; move skill archive inspection into `parse_worker`; transcribe and moderate voice samples if the owner accepts the provider cost; a runtime key for the 10 MiB scene upload cap.
- **Brand preview:** `POST /v1/brand-profiles/{id}/preview` with render-queue stills of the intro and end card per aspect.
- **Scene media:** vision ranking of stock candidates (one call with several thumbnails); count media LLM calls in `ai.job_token_budget`; a dedicated `media.usage.read` permission instead of `jobs.read_all`; confirm libass weight selection in variable fonts and the ffmpeg pipe behaviour for MP4 inputs on the CI test bed.
- **MCP:** render media requests, claims and the hold state in the MCP Apps views; title `list_videos` by the storyboard title.
- **Data boundaries:** convert the memory extraction prompt and the router memory block, the last `delimit()` call sites without a per-call boundary, and then make the boundary argument required.
- **Disclosure:** the TikTok inbox path (`creator_in_app`) once the provider supports inbox uploads; Facebook post-edit disclosure after a move to Graph API v27.0.

### MCP and integrations

- **Tasks extension** for `create_video`, `render_custom_video`, `revise_video` and `publish` once the Python SDK and Claude or ChatGPT support it; polling stays the fallback ([ADR 0053](adr/0053-mcp-server-on-the-official-sdk.md)).
- **`private_key_jwt`** client authentication for Client ID Metadata Document clients, and CIMD in the end-to-end test once a public https fixture is available ([ADR 0052](adr/0052-oauth-authorization-server-for-mcp.md)).
- **`OAUTH_REQUIRE_RESOURCE_ON_REFRESH=true`** once Claude and ChatGPT are confirmed to send `resource` on refresh.
- **Per-client scope ceiling:** an admin-set allowed-scope list on `mcp_clients` (ASVS V10.4.11, needs a migration).
- **Sender-constrained refresh tokens** when the assistants support DPoP (residual risk 10).
- **Bring your own model:** complete composition documents, user style skills, web search, the sources card and recorded `job_sources` for custom renders ([ADR 0051](adr/0051-bring-your-own-model-render-path.md)).
- **Publishing over MCP:** generated articles for blog targets in `draft_publication`, and counting a retried target against the daily limit again after the first settlement.
- **Render progress events** mapped to `motionile://videos/{id}` subscriptions (job events already cover status changes).
- **Root Playwright security suite for MCP:** token audiences, per-tool scope rejection, redirect mismatch, plain or missing PKCE, code replay, refresh reuse, registration flooding, consent CSRF and canary confidentiality are covered by server unit and integration tests, but `tests/security/api` has no MCP spec yet.
- **Live MCP evals:** tune the live thresholds of the `mcp` suite from the first nightly run, and move tool sequencing into server instructions and prompts if a connector directory listing is pursued ([`evals.md`](evals.md)).
- **Light theme for MCP Apps views** only if a directory review requires it, through a new ADR ([ADR 0054](adr/0054-mcp-apps-ui-resources.md)).

### Security gaps and partials from the ASVS mapping

From [`security/asvs.md`](security/asvs.md) and the residual risks of [`security/threat-model.md`](security/threat-model.md) section 5:

- **Multi-factor authentication** (V6.3.3, gap; residual risk 1): optional TOTP or passkeys for every user, required for admin roles, recovery codes hashed with argon2id, never bypassed by a reset.
- **Recent re-authentication** (V7.5.1, V7.5.2; residual risk 6): a password or OTP to the current primary contact within 10 minutes before contact and sign-in method changes and "revoke all sessions".
- **Cookie names** (V3.3.1): rename `mo_csrf` and `mo_auth` to `__Secure-` names in one release, accepting both for one access-token lifetime.
- **Public-page CSP** (V3.4.3; residual risk 9): move public pages to hashes when Next.js can hash its inline flight scripts for static output ([ADR 0058](adr/0058-content-security-policy-revisited.md)).
- **HTTP on the API and MCP hosts** (V4.1.2): answer plain HTTP with an error instead of a redirect once ACME HTTP-01 is confirmed unnecessary.
- **Local common-password list** (V6.2.4, V6.2.12): the 10,000 most common passwords as the fallback when HIBP is unavailable.
- **Phone authentication note** (V6.6.1): a short note on the phone option in settings and the help copy.
- **Session lifetime** (V7.1.1): the owner decides between the current 60-day absolute lifetime and 30 days.
- **Sign out everyone** (V7.4.5): a runbook step and an audited admin script that rotates `AUTH_JWT_KEYS` and revokes every family.
- **Field-level access rules** (V8.1.2): a field-visibility section in `docs/context.md`.
- **Key management policy** (V11.1.1): the owner adopts rotation periods for `ENCRYPTION_KEYS` and `AUTH_JWT_KEYS`.
- **Media signing** (V11.2.3): presigned S3 URLs or CloudFront's newer signing options if AWS adds them.
- **SNS signatures** (V11.4.1; residual risk 14): refuse SNS signature version 1 once staging shows version 2 on confirmations. The certificate is trusted through the HTTPS fetch from the regional SNS host without chain validation, as recorded in [ADR 0055](adr/0055-email-suppression-through-ses-notifications.md).
- **Postgres TLS** (V12.3.2): `sslmode=verify-full` with the RDS or Neon CA bundle.
- **Database roles** (V13.2.2): a migration owner role separate from a DML-only runtime role.
- **SBOM** (V15.1.2): a CycloneDX SBOM per image from Trivy, attached to each release.
- **Prototype pollution** (V15.3.6): an ESLint rule against `__proto__` and computed-key assignment from untrusted input.
- **Logging inventory** (V16.1.1): one table of events, fields, destinations, retention and access in `docs/infrastructure.md`.
- **Authorization failure events** (V16.3.2, V16.3.3): log `authz.denied` with the user, permission or scope and route in `RequirePermission` and the MCP scope checks.

Accepted residual risks that need no work unless circumstances change: prompt injection steering an assistant to spend or publish (bounded by `maxCredits`, daily limits and confirmations), consent phishing with look-alike clients (warnings, the verified list and admin blocks), a Chromium zero-day in the render sandbox (current images, no secrets in the render worker), up to 60 seconds of MCP access after a suspension, and the global LLM spend cap being off until the owner sets it at launch.
