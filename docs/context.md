# Motionile — Project Context

This document is the single source of truth for what Motionile is and how it is built. Every phase, every agent and every contributor follows it. When a later decision changes something here, this file is updated in the same pull request.

---

## 1. Product

Motionile turns a topic or a question into a short animated explainer video, 10 seconds to 2 minutes long, with narration. An AI pipeline plans a storyboard, writes the narration, generates narration audio, then generates animated HTML/CSS/GSAP scenes timed exactly to that audio. Headless Chromium records the scenes frame by frame and ffmpeg merges frames and audio into an MP4. Users can then publish the video to social platforms and blogs in one click. Besides explainers, Motionile makes ten more video types (product demos, feature highlights, promos, launches, tutorials, listicles, data stories, changelogs, event invites and quote cards), applies the user's brand profile, and can place AI-generated images and licensed stock photos and clips inside the animated scenes. Every output is checked by the safety module, carries a computed AI-disclosure label and is signed with C2PA content credentials.

### Features

1. **Catalog.** Categories → subcategories → topics, fully database-driven and admin-editable. Seed categories: Education; Tech → Frontend, Backend, System Design, DevOps, Concepts, Applied AI, ML, Blockchain/Web3, Cybersecurity. Users pick a topic or type any free-text query.
2. **Context assembly.** Before generating, the system gathers the user's preferences and memory, the relevant skills (system and user-created), RAG documents and, when needed, web search results.
3. **Storyboard first, with human approval.** The LLM produces a structured storyboard (scenes with goal, narration, visual description, target duration, skills used). The user can review, edit, reorder and approve it before anything expensive runs.
4. **Narration before visuals.** Text-to-speech runs per scene and returns word-level timestamps and real durations. Scene animations are then timed to the actual audio. Users can clone their own voice after a consent step.
5. **Scene generation.** Each scene becomes HTML/CSS/GSAP. Scenes are composed into one page that exposes a paused GSAP master timeline as `window.__timeline`.
6. **Validation and repair.** Generated HTML is sanitized, rendered in a network-isolated sandbox and checked (lint, overflow, overlap, contrast, sync, vision-model review). Failing scenes are regenerated at most twice.
7. **Rendering.** Playwright seeks the timeline frame by frame (30 fps) and screenshots; ffmpeg encodes H.264, concatenates scene audio, normalizes loudness to −16 LUFS, ducks background music and optionally burns in subtitles. Formats: 16:9, 9:16 and 1:1, produced from the same composition by changing the viewport.
8. **Library and secure playback.** Videos live in a private S3 bucket and are served through CloudFront with signed cookies scoped to the owner's path.
9. **Custom skills.** Users create skills in Claude's skill format (`SKILL.md` with `name` and `description` frontmatter, a markdown body, optional assets). Skills are versioned, scanned, sanitized, enabled or disabled, and can be pinned to a generation.
10. **Billing.** Razorpay subscriptions and one-time credit packs. Credits live in expiring lots; every generation reserves, commits and releases them through an append-only ledger.
11. **Publishing.** Official APIs only: YouTube, LinkedIn, Instagram (Reels), Facebook Pages, Threads, X, TikTok, Dev.to, Hashnode, WordPress, Ghost, Blogger. AI writes a caption per platform. Platforms without an API (Medium, Substack) get a share kit: format downloads, copy caption, composer links and the native mobile share sheet. Stealth or headless-browser automation of user accounts is never used.
12. **MCP server.** Users connect Motionile to Claude or ChatGPT through OAuth (a consent screen with granular scopes and a daily credit limit) and work from their own assistant: browse topics, create videos, review storyboards, revise, share, add knowledge and memories, and publish. Two ways to create: **Motionile AI** (the default, the full pipeline) or **bring your own model**, where the assistant writes the storyboard and scene modules, validates them for free and Motionile voices, validates and renders them. API keys (`mtl_…`) serve scripts and other programmatic clients.
13. **Admin console.** Users, roles, audit logs, billing (payments, refunds, webhooks), prompts, system skills and their public summaries, catalog, platform specs, system settings, feature flags, the moderation queue, the support inbox and email suppressions, and MCP clients.
14. **Evals.** Golden datasets and quality gates for planning, visuals, safety, captions, skill summaries and MCP tool selection, enforced in CI.
15. **Trust, safety and support.** Reports on shared videos and voice misuse, a moderation queue, abuse detection with temporary limits, per-user and global spend caps, a contact form, email bounce and complaint suppression, and a DPDP consent record.
16. **Safety module.** Moderation of everything that enters or leaves the system, a local prompt-injection classifier (Llama Prompt Guard 2) with hardened system prompts and spotlighted untrusted text, malware scanning (ClamAV) and child-safety scanning of uploads with a legal-hold store, likeness and brand protection for generated media, and a safety review queue. Checks fail closed in production (section 9, [`safety.md`](safety.md)).
17. **Video types.** Eleven `format` skills define structure, pacing, hook, call to action, durations and aspects; promotional, data and quote types accept only claims backed by the user's input or cited sources.
18. **Brand profiles.** Palette, fonts, logo, tone, intro and outro, watermark, caption style, hashtags, banned words and pronunciations, applied to the video, its captions and articles.
19. **Scene media.** AI-generated scene images and licensed Pixabay and Pexels stock photos and clips, rendered deterministically through `runtime@1.1` and `runtime@1.2`, with provenance and attribution on every asset.
20. **Disclosure and provenance.** `ai_assisted` or `realistic_synthetic` is computed from what the job used and mapped to each platform's AI-label field; a required label cannot be removed. Every rendition and poster carries a verified C2PA manifest.
21. **Runtime libraries and components.** Scenes can use 3D (three.js), Lottie icons, Anime.js, PixiJS particles, D3 charts, KaTeX equations, Rough.js sketches, Canvas 2D and seeded noise from a pinned registry, and 32 brand-aware runtime components, all seeked frame-exactly by one master clock (`runtime@1.2`).
22. **Motionile Studio.** A browser video editor with a chat agent beside a multi-track timeline: import generated videos and upload footage, trim, split, move, title, caption, cross-fade and mix them, undo any change, and export a signed MP4. The server owns a `studio-timeline@1` document that the editor, the agent and MCP clients change only through typed operations stored as append-only revisions ([`studio.md`](studio.md)).

---

## 2. Brand, design and SEO

### Name
- The product is **Motionile**. Always written exactly like that in visible text.
- Code identifiers: npm scope `@motionile/*`, Python package `motionile`, images `motionile-api` and `motionile-worker`, cookie prefix `mo_`, API key prefix `mtl_`.

### Theme
Two sets of values for one set of tokens, and no theme toggle or theme provider. The signed-in workspace, the admin area, the MCP Apps views and generated videos are dark (`:root`, `.theme-night`). The public and auth pages are light: their layouts carry `.theme-paper`, which gives the same tokens light values and a black accent, and dark product surfaces inside them are `.theme-night` islands ([ADR 0085](adr/0085-paper-theme-and-editor-landing-page.md), [ADR 0087](adr/0087-paper-theme-on-auth-pages.md)). Below its editor hero the home page is a run of edit bay sections built from real Motionile renders ([ADR 0094](adr/0094-edit-bay-sections-below-the-editor-hero.md)).

| Token | Value | Use |
|---|---|---|
| `--bg` | `#0E0E10` | Page background |
| `--surface` | `#16161A` | Cards, sidebar, inputs |
| `--elevated` | `#1E1E23` | Dialogs, dropdowns, hover states |
| `--border` | `#2A2A30` | Dividers, input borders |
| `--text-muted` | `#8A8A93` | Hints, timestamps |
| `--text-secondary` | `#B4B4BC` | Body copy, labels |
| `--text` | `#F2F2F3` | Headings, primary text |
| `--accent` | `#FAFAFA` | Primary buttons (accent background, `--bg` text) |
| `--ring` | `rgb(255 255 255 / 0.4)` | Focus outline |
| `--danger` | `#E5484D` | Errors and failures only |
| `--success` | `#3DD68C` | Success states only |
| `--ink` | `#0B0B0D` | Page background of public and auth pages (`#F5F4EF` in the paper theme) |
| `--paper` | `#F5F4EF` | Canvas of the paper theme |
| `--hot` | `#FF5A1F` | Playhead, send buttons and markers on the landing page |
| `--tint-lime`, `--tint-lilac`, `--tint-sky`, `--tint-peach`, `--tint-sun` | `#D7F96B`, `#DCD4FF`, `#C5E4FF`, `#FFD9C9`, `#FFE873` | Highlighter marks and feature cards on the landing page |
| `--clip-violet`, `--clip-teal`, `--clip-amber`, `--clip-pink` | `#7C6CFF`, `#1FC7B0`, `#FFB020`, `#FF6FAE` | Timeline clips in the editor mock-up |
| `--brand` | `#FF5A1F` | Calls to action in dark surfaces (`#111110` in the paper theme, used on public and auth pages) |
| `--brand-strong` | `#FF7A45` | Hover and highlight of the brand accent |
| `--brand-foreground` | `#0A0A0A` | Text on the brand accent |

- `color-scheme: dark` on the root, `light` inside `.theme-paper`, and a `theme-color` meta tag of `#0E0E10`.
- Fonts: Geist Sans for UI, Geist Mono for code and numbers, both through `next/font`. The Motionile wordmark beside the logo uses Sora SemiBold, and the landing headings, the channel board and the auth page headings use Bricolage Grotesque (`type-display`); both load with `next/font/local` from `apps/web/src/lib/fonts` under the SIL Open Font License ([ADR 0076](adr/0076-orange-brand-accent-on-public-pages.md), [ADR 0085](adr/0085-paper-theme-and-editor-landing-page.md), [ADR 0087](adr/0087-paper-theme-on-auth-pages.md)).
- shadcn/ui CSS variables are mapped to these tokens; components never use raw hex values.
- The default video style skill uses the same palette, and so do the MCP Apps views, even where a host suggests following its own light theme ([ADR 0054](adr/0054-mcp-apps-ui-resources.md)).

### SEO
- Title template `%s · Motionile`; default title "Motionile: AI Animated Explainer Video Generator".
- One unique description per page, generated from catalog data where applicable.
- Canonical URL on every page; lowercase kebab-case slugs.
- Public explore pages (`/explore`, `/explore/[category]`, `/explore/[category]/[subcategory]`, `/explore/[category]/[subcategory]/[topic]`) are statically generated with ISR.
- `sitemap.ts` built from the catalog; `robots.ts` blocks `/admin`, the authenticated user area, auth pages, `/oauth` and `/confirm`.
- Only production is indexable: a deployment whose `VERCEL_ENV` is set to anything but `production` (staging, previews) sends `X-Robots-Tag: noindex, nofollow`, `robots` metadata and a disallow-all `robots.ts`.
- Open Graph images per page via `next/og` in the brand style.
- JSON-LD comes only from the builders in `lib/seo/json-ld.tsx`: `Organization`, `WebSite` and `SoftwareApplication` on the home page, `BreadcrumbList` on explore pages, `VideoObject` on public video pages, `FAQPage` on `/integrations/mcp`; `tests/unit/structured-data.test.tsx` checks Google's required properties.
- Search Console verification is the optional `NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION`.

---

## 3. Architecture decisions

| Decision | Choice |
|---|---|
| Backend style | Python modular monolith: one codebase, three entrypoints (`api`, `worker`, `mcp`) |
| Frontend | Next.js App Router on Vercel, also runnable from its own Dockerfile |
| Background jobs | `procrastinate`, a Postgres-backed queue. No separate broker. |
| Queues | `default`, `billing`, `publishing` (run by `worker-default`); `generation` (run by `worker-generation`, [ADR 0034](adr/0034-generation-queue-for-long-running-graphs.md)); `render` (run by `worker-render`) |
| Database | PostgreSQL 17 with pgvector. Local Docker in development; Neon or RDS in staging and production, chosen only by `DATABASE_URL` |
| Redis | Rate limits, OTP, OAuth state, revocation denylist, verification tickets, MFA tickets, recent re-authentication proofs per session family, cache, SSE pub/sub, MCP authorization codes, pending consent requests, grant liveness and deny keys, single-use client assertion IDs and cached client key sets, MCP confirmations, MCP listen-stream slots, account limits. `maxmemory-policy noeviction`, every key has a TTL |
| Auth | Custom, in FastAPI: cookie-based JWT access tokens plus rotating opaque refresh tokens; optional TOTP second factor with argon2id-hashed recovery codes, mandatory for admin permissions ([ADR 0081](adr/0081-totp-multi-factor-authentication.md)); a 10-minute recent re-authentication per session family before sensitive account changes ([ADR 0086](adr/0086-recent-re-authentication-per-session-family.md)) |
| MCP authorization | The API is the OAuth 2.1 authorization server for the MCP server: Client ID Metadata Documents first, dynamic registration as a fallback, PKCE `S256`, resource indicators, audience-bound access JWTs and rotating refresh tokens; `mtl_` API keys for programmatic clients ([ADR 0052](adr/0052-oauth-authorization-server-for-mcp.md)); an admin-set scope ceiling per client and `private_key_jwt` for metadata document clients with keys ([ADR 0088](adr/0088-mcp-client-scope-ceiling-key-clients-and-progress-subscriptions.md)) |
| MCP server | Official Python SDK `mcp` 2.3.0, low-level `Server`, revision 2026-07-28 plus 2025-11-25 legacy clients, Streamable HTTP, stateless ([ADR 0053](adr/0053-mcp-server-on-the-official-sdk.md)); MCP Apps views for inline UI ([ADR 0054](adr/0054-mcp-apps-ui-resources.md)); bring-your-own-model renders as a graph variant of the normal pipeline ([ADR 0051](adr/0051-bring-your-own-model-render-path.md)) |
| Payments | Razorpay with an append-only credit ledger |
| Spend control | One admission guard for every job (account limits, global LLM spend cap, per-user daily caps) ([ADR 0056](adr/0056-spend-caps-and-admission-control.md)); per-connection daily credit limits for MCP |
| Storage | S3 API only, with configurable endpoint (AWS S3, MinIO, R2) |
| Media delivery | CloudFront signed cookies plus WAF Referer rule; presigned-URL fallback for non-AWS |
| Publishing | Official platform APIs only |
| Email deliverability | SES bounce and complaint events through a verified SNS webhook into `email_suppressions`, checked before every email ([ADR 0055](adr/0055-email-suppression-through-ses-notifications.md)) |
| Content Security Policy | Static policy for public and auth pages ([ADR 0010](adr/0010-static-friendly-content-security-policy.md)); a per-request nonce policy on signed-in and admin routes ([ADR 0058](adr/0058-content-security-policy-revisited.md)); `default-src 'none'` on API and MCP responses |
| Releases and observability | Semantic version tags from Conventional Commits with git-cliff, created on `prod` after a successful production deploy; CloudWatch embedded metric format, dashboards, alarms and budgets as OpenTofu; optional Sentry-compatible error tracking ([ADR 0057](adr/0057-release-versioning-and-observability.md)) |
| Delivery while GitHub Actions is unavailable | AWS CodePipeline and CodeBuild: the `motionile-infra` pipeline plans `infra/aws` read-only and applies the saved plan after a manual approval, the `motionile-<env>-release` pipeline builds, gates and deploys after a manual approval, both only for commits on `prod`, and `motionile-ci` replaces `ci-ok`; production may launch before staging, with images built once per commit in its own ECR and trusted through a record of their digests until staging exists ([ADR 0093](adr/0093-codebuild-delivery-and-production-first-launch.md)) |
| Cloud | AWS, with no lock-in: configuration by environment variables, AWS SDK used only inside storage, SES email and media-delivery adapters, OpenTofu only under `infra/aws` |
| Safety | `modules/safety` is the only caller of moderation, injection, malware, child-safety and likeness checks; every checker returns `unavailable` instead of raising, and production fails closed ([ADR 0059](adr/0059-safety-module-and-fail-closed-checks.md), [ADR 0060](adr/0060-moderation-decisions-thresholds-and-the-review-queue.md)) |
| Untrusted text | NFKC and invisible-character stripping, then per-call random data boundaries announced in the user message; never in a system message ([ADR 0061](adr/0061-spotlighting-untrusted-text.md)); every system prompt includes the versioned `security-preamble` partial ([ADR 0063](adr/0063-layered-system-prompts-with-a-shared-security-preamble.md)) |
| Prompt-injection classifier | Llama Prompt Guard 2 86M (22M fallback), exported to ONNX int8 at build time behind a parity gate, run with `onnxruntime` on CPU ([ADR 0062](adr/0062-local-prompt-injection-classifier.md)) |
| Uploads | Counted multipart streams read after authentication on every route, ClamAV, then child safety for images, then moderation, then parsing of documents and skill archives in a resource-limited subprocess ([ADR 0064](adr/0064-upload-scanning-order-clamav-and-sandboxed-parsing.md)); child-safety matches go to a write-only legal-hold prefix and image uploads stay off without a provider ([ADR 0065](adr/0065-child-safety-scanning-legal-hold-and-fail-closed-uploads.md)) |
| Video types | A fourth skill layer, `format`, chosen from `videoType` by code, never by the model router ([ADR 0067](adr/0067-format-skill-layer.md)); `storyboard@3` with claims and media requests ([ADR 0068](adr/0068-storyboard-version-3.md)) |
| Brand and scene media | `modules/brand` ([ADR 0070](adr/0070-brand-profiles-fonts-and-pronunciations.md)); `runtime@1.1` with brand tokens, `ctx.image` and `ctx.sequence` ([ADR 0069](adr/0069-runtime-1-1.md)); OpenAI GPT Image with an optional second provider ([ADR 0071](adr/0071-scene-image-generation-providers.md)); Pixabay then Pexels stock with recorded licences ([ADR 0072](adr/0072-licensed-stock-media-and-attribution.md)); likeness protection ([ADR 0066](adr/0066-likeness-and-brand-protection.md)); charging and held jobs ([ADR 0075](adr/0075-scene-media-charging-scene-media-and-held-jobs.md)) |
| Runtime libraries | `runtime@1.2` with a pinned library registry ([ADR 0076](adr/0076-runtime-library-registry.md)), one master clock and loop traps ([ADR 0077](adr/0077-one-master-clock-and-loop-traps.md)), runtime components ([ADR 0078](adr/0078-components-over-raw-library-code.md)), no React scenes for now ([ADR 0079](adr/0079-react-not-adopted.md)) and curated runtime assets only ([ADR 0080](adr/0080-curated-runtime-assets-only.md)); software WebGL through SwANGLE in a separate sandboxed browser |
| Disclosure and provenance | Computed `ai_disclosure` locked into platform fields ([ADR 0073](adr/0073-computed-ai-disclosure-and-platform-mapping.md)); C2PA manifests signed through a KMS P-256 key and verified by round trip ([ADR 0074](adr/0074-c2pa-content-credentials-kms-signer-and-tsa-egress-exception.md)) |
| Studio | A server-owned `studio-timeline@1` JSON document changed only through typed, all-or-nothing operations stored as append-only revisions with optimistic concurrency; the agent proposes operations through `engine/ai/llm`; exports compile the document into one ffmpeg filter graph on the `render` queue ([ADR 0092](adr/0092-studio-timeline-document-operations-and-export-compiler.md)) |
| Code comments | None. Code must explain itself through naming and structure |

Each of these has an ADR in `docs/adr/`.

---

## 4. Tech stack

**Version policy:** use the latest stable release of every tool and library at the time it is added, verify it against the registry, and pin exact versions through lockfiles.

| Area | Tools |
|---|---|
| Runtime | Node.js 24 LTS, pnpm 10, Python 3.13, uv |
| Monorepo | Turborepo, pnpm workspaces, uv project in `apps/server` |
| Frontend | Next.js (latest stable), React 19 with React Compiler, TypeScript strict, Tailwind CSS v4, shadcn/ui, Zod, Axios, TanStack Query, TanStack Virtual, react-hook-form, Zustand (UI state only), `@marsidev/react-turnstile`, `@microsoft/fetch-event-source` |
| API contract | FastAPI OpenAPI → `@hey-api/openapi-ts` generating TypeScript types and Zod schemas into `packages/api-contract` |
| Backend | FastAPI, Pydantic v2, pydantic-settings, SQLAlchemy 2 async, asyncpg, Alembic, redis-py, httpx, structlog, orjson, `uuid-utils` (UUIDv7) |
| MCP | Official MCP Python SDK (`mcp` 2.3.0), Streamable HTTP |
| Observability | CloudWatch embedded metric format, optional `sentry-sdk` and `@sentry/nextjs` (any Sentry-compatible backend), optional Umami-compatible cookieless analytics |
| Security | argon2-cffi, PyJWT with cryptography (EdDSA), provider protocols, phonenumbers, email-validator; `onnxruntime` and `tokenizers` for Llama Prompt Guard 2; ClamAV 1.5 (`clamav/clamav` container); `c2pa-python` for content credentials; `defusedxml` and `resvg-py` for logo SVGs |
| Jobs | procrastinate |
| AI | LangGraph with Postgres checkpointer, LiteLLM, pgvector, Tavily or Exa, DeepEval, Langfuse |
| Media | Playwright (Chromium), ffmpeg, GSAP and 20 Fontsource font families (bundled locally), ElevenLabs and OpenAI TTS behind a provider interface, OpenAI GPT Image through LiteLLM (Black Forest Labs or Gemini as an optional second provider), Pixabay and Pexels stock APIs |
| Payments | Razorpay REST API |
| Testing | pytest, pytest-asyncio, testcontainers, Vitest, Testing Library, Playwright Test, `@axe-core/playwright`, k6, OWASP ZAP, Lighthouse CI, size-limit |
| Quality | ruff, pyright strict, import-linter, ESLint flat config with typescript-eslint strict-type-checked, Prettier, Husky, lint-staged, commitlint, gitleaks, pip-audit, pnpm audit, Trivy, git-cliff |
| Infra | Docker, Docker Compose, Caddy, AWS (EC2 + EBS, ECR, S3, CloudFront, WAF, SES, SSM, CloudWatch, later ECS and Auto Scaling), OpenTofu, GitHub Actions with OIDC, AWS CodeBuild with CodeConnections while Actions is unavailable |

---

## 5. Repository structure

```
motionile/
├── .claude/
│   ├── settings.json
│   ├── agents/
│   ├── commands/
│   └── skills/
├── .github/
│   ├── workflows/            ci.yml  _deploy.yml  deploy-staging.yml  deploy-production.yml  release.yml  nightly.yml  load-staging.yml
│   ├── dependabot.yml
│   └── pull_request_template.md
├── .husky/                   pre-commit  commit-msg  pre-push
├── apps/
│   ├── web/
│   └── server/
├── packages/
│   ├── api-contract/
│   ├── runtime-vendor/       pinned library sources and the reproducible runtime library registry build
│   └── config/               eslint/  typescript/  prettier/
├── tests/                    e2e/  security/  load/  support/
├── deploy/                   compose.yml  compose.dev.yml  compose.prod.yml  Caddyfile  parameters.csv  codebuild/  scripts/  systemd/
├── infra/
│   ├── aws/                  bootstrap/  modules/  envs/staging/  envs/production/
│   └── scripts/              put-parameters.sh  generate-keys.sh  install-opentofu.sh  codebuild-infra.sh
├── docs/                     context.md  roadmap.md  infrastructure.md  billing.md  mcp.md  integrations.md  trust-and-safety.md  support.md
│                             reliability.md  performance.md  accessibility.md  …  adr/  db/  runbooks/  security/
├── scripts/                  check_no_comments.py  check_module_boundaries.py  generate-api-contract.sh
├── AGENTS.md
├── CLAUDE.md
├── cliff.toml
├── .gitleaks.toml
├── commitlint.config.mjs
├── lint-staged.config.mjs
├── turbo.json
├── pnpm-workspace.yaml
└── package.json
```

### Frontend: `apps/web`

```
apps/web/
├── public/                   images/  icons/  fonts/brand/ (runtime@1.1 font copies, hash-checked)  images/formats/
├── src/
│   ├── app/
│   │   ├── layout.tsx  providers.tsx  globals.css  not-found.tsx  error.tsx  global-error.tsx
│   │   ├── sitemap.ts  robots.ts  opengraph-image.tsx
│   │   ├── (public)/
│   │   │   ├── layout.tsx  page.tsx
│   │   │   ├── pricing/  about/  contact/
│   │   │   ├── explore/  [category]/  [subcategory]/  [topic]/
│   │   │   ├── v/[shareId]/
│   │   │   ├── integrations/mcp/
│   │   │   └── legal/  terms/  privacy/  refund-policy/  data-deletion/
│   │   ├── (auth)/
│   │   │   ├── layout.tsx
│   │   │   └── login/  mfa/  register/  verify/  forgot-password/  reset-password/  refresh/  oauth/consent/
│   │   ├── (user)/
│   │   │   ├── layout.tsx
│   │   │   ├── dashboard/  create/  jobs/[jobId]/  library/  brand/  new/  [profileId]/
│   │   │   ├── publish/[jobId]/  publications/
│   │   │   ├── skills/  new/  [skillId]/  versions/
│   │   │   ├── knowledge/  [sourceId]/
│   │   │   ├── billing/  plans/  credits/  history/
│   │   │   ├── confirm/mcp/[token]/
│   │   │   └── settings/  profile/  security/  voices/  connections/  integrations/  memory/
│   │   ├── (super-admin)/admin/
│   │   │   ├── layout.tsx  page.tsx
│   │   │   ├── users/  roles/  analytics/  audit-logs/  settings/  flags/
│   │   │   ├── billing/  catalog/  prompts/  skills/  skill-reviews/  jobs/  render/  music/  voices/  publishing/
│   │   │   ├── moderation/[reportId]/  support/[messageId]/  support/suppressions/  integrations/
│   │   │   └── safety/  reviews/[reviewId]/  statistics/  settings/   fonts/   media-usage/
│   │   ├── forbidden.tsx  not-found.tsx  error.tsx  global-error.tsx  providers.tsx
│   │   └── api/health/route.ts
│   ├── components/           ui/  layouts/  shared/
│   ├── features/             auth/  catalog/  generation/  library/  publishing/  skills/  knowledge/  billing/  voices/  memory/  integrations/  brand/
│   │                         oauth-consent/  mcp-confirmations/  onboarding/  consents/  reports/  support/  admin/  admin-*/  …
│   │                         (Phase 13 adds brand/, admin-safety/, admin-brand-fonts/ and admin-media/)
│   │                         (Phase 13.5 adds admin-runtime-assets/)
│   │                         (Phase 14 adds mfa/)
│   │                         (Phase 15 adds reauthentication/)
│   ├── lib/                  api/  auth/  query/  razorpay/  revalidation/  seo/  analytics/  error-tracking/  hooks/  utils/
│   ├── hooks/
│   ├── stores/
│   ├── config/               env.ts  env-schema.ts  site.ts  navigation.ts  security-headers.ts  nonce-csp.ts  deployment.ts
│   ├── types/
│   ├── instrumentation.ts  instrumentation-client.ts  sentry.server.config.ts  sentry.edge.config.ts
│   └── proxy.ts
├── tests/                    setup.ts  unit/  integration/
├── Dockerfile
├── components.json  eslint.config.mjs  next.config.ts  package.json  postcss.config.mjs  tsconfig.json  vitest.config.ts
├── lighthouserc.json  lighthouserc.desktop.json  .size-limit.js
```

Every feature folder follows the same shape: `api/<feature>.api.ts`, `components/`, `hooks/`, `schemas/<feature>.schema.ts`, `types/<feature>.types.ts`, `query-keys.ts`.

Phase 13 web: `/create` gains the video type picker, format fields, brand select and media option; the storyboard editor on `/jobs/<id>` edits storyboard@3 media requests (stock picker, uploads with a rights attestation) and shows claims and their sources, and its nonce policy alone allows the Pixabay and Pexels preview hosts in `img-src` (ADR 0010); the job page shows the held panel, "Made with AI" and media credits; library cards and the share page show "Made with AI"; the publish composer has one "AI disclosure" switch per target, locked when the server requires it. `public/fonts/brand/` holds copies of the `runtime@1.1` fonts that `tests/unit/brand-assets.test.ts` hash-checks against the runtime manifest. Root tests add the Playwright projects `brand-browser`, `formats-browser` and `trust-browser`.

### Backend: `apps/server`

```
apps/server/
├── src/motionile/
│   ├── entrypoints/          api.py  worker.py  mcp.py
│   ├── core/
│   │   ├── config.py  db.py  redis.py  logging.py  errors.py  schemas.py  clock.py  events.py  pagination.py  ids.py  idempotency.py
│   │   ├── alerts.py  metrics.py  queue_metrics.py  error_tracking.py  observability.py  health.py
│   │   ├── security/         jwt.py  passwords.py  tokens.py  csrf.py  cookies.py  rbac.py  encryption.py
│   │   ├── middleware/       request_id.py  access_log.py  security_headers.py  origin_guard.py  unhandled_errors.py
│   │   ├── ratelimit/        limiter.py  policies.py  sliding_window.lua
│   │   ├── bot/              turnstile.py
│   │   ├── http/             safe_client.py
│   │   ├── storage/          base.py  s3.py
│   │   └── tasks/            app.py  registry.py
│   ├── modules/
│   │   ├── auth/             router.py  schemas.py  service.py  repository.py  models.py  dependencies.py  exceptions.py  verification.py  oauth/  otp/
│   │   ├── users/
│   │   ├── catalog/
│   │   ├── platform/
│   │   ├── generation/       router.py  schemas.py  service.py  repository.py  models.py  tasks.py  stream.py  estimator.py
│   │   ├── media/            router.py  service.py  renditions.py  delivery/  provenance_signing.py  scene_media_service.py  scene_media_router.py  stock_router.py  scene_upload.py  media_store_adapter.py
│   │   ├── voices/
│   │   ├── skills/           router.py  admin_router.py  schemas.py  service.py  user_service.py  repository.py  user_repository.py  user_catalog.py  models.py  validator.py  scanner.py  packager.py
│   │   ├── memory/           router.py  schemas.py  service.py  repository.py  models.py  proposals.py  tasks.py
│   │   ├── knowledge/        router.py  schemas.py  service.py  repository.py  search_repository.py  models.py  ingest.py  fetcher.py  retrieval.py  tasks.py
│   │   ├── billing/          router.py  admin_router.py  webhook_router.py  schemas.py  models.py  repository.py  exceptions.py  tasks.py  services/  razorpay/
│   │   ├── credits/          router.py  schemas.py  service.py  repository.py  models.py  domain.py  dependencies.py  exceptions.py  tasks.py
│   │   ├── publishing/       router.py  schemas.py  service.py  repository.py  models.py  tasks.py  vault.py  oauth.py  scopes.py  spec_service.py  publication_router.py  publication_service.py  publish_flow.py  target_runner.py  reconciler.py  conclusion.py  scheduler.py  throttle.py  graph.py  counting.py  validation.py  engine_tasks.py  callbacks_router.py  captions_router.py  admin_router.py  monitor_router.py  providers/
│   │   ├── integrations/     oauth_router.py  oauth_server.py  router.py  admin_router.py  service.py  tokens.py  api_keys.py  client_metadata.py  redirects.py  pkce.py  revocation.py  hooks.py  tasks.py
│   │   ├── moderation/       router.py  service.py  repository.py  models.py  hooks.py  tasks.py
│   │   ├── support/          router.py  service.py  repository.py  models.py  hooks.py
│   │   ├── retention/        rules.py  service.py  repository.py  tasks.py
│   │   ├── safety/           service.py  admin_router.py  admin_service.py  webhook_router.py  screening.py  quarantine.py  child_safety_flow.py  hive_inbox.py  thresholds.py  factory.py  tasks.py
│   │   ├── brand/            router.py  admin_router.py  service.py  repository.py  logo.py  font_catalog.py  font_admin.py  pronunciation_sync.py  hooks.py  tasks.py
│   │   ├── runtime_assets/   router.py  service.py  repository.py  validation.py  screening.py  upload.py  catalog.py  seeding.py
│   │   ├── studio/           router.py  schemas.py  service.py  asset_service.py  export_service.py  agent_service.py  repository.py  models.py  domain.py  pipeline.py  streams.py  events.py  hooks.py  tasks.py
│   │   └── audit/
│   ├── engine/
│   │   ├── ai/               graphs/  nodes/  llm/  guardrails/  prompts/  skills/  rag/  search/  memory/  references/  scenes/  captions/  articles/  byom/  formats/  storyboard.py  storyboard_v3.py  storyboards.py  citations.py  claims.py
│   │   ├── audio/            providers/  voice_clone.py
│   │   ├── render/           runtime/ (v1/  v1_1/  v1_2/ with components/, libraries/ registry)  sanitize.py  capture.py  encode.py  mux.py  media.py
│   │   ├── safety/           normalize.py  decisions.py  windows.py  moderation/  injection/  malware/  child_safety/
│   │   ├── brand/            palette.py  contrast.py  oklch.py  svg_sanitize.py  raster.py  pronunciation.py  banned_words.py
│   │   ├── media/            images/  stock/  likeness.py  screening.py  queries.py  frames.py  variants.py  resolve.py  policy.py
│   │   ├── provenance/       manifest.py  c2pa_sign.py  verify.py  xmp.py  disclosure.py  trust.py
│   │   ├── studio/           document.py  errors.py  ops.py  prepare.py  compile.py  subtitles.py  captions.py  media.py
│   │   ├── skill_archive.py
│   │   └── parse_worker.py
│   └── mcp/                  server.py  http.py  registry.py  scopes.py  principal.py  context.py  errors.py  ports.py  confirmations.py  confirmation_router.py
│                             spending.py  subscriptions.py  resource_catalog.py  prompts.py  links.py  models/  tools/  backend/  ui/
├── tests/
│   ├── conftest.py
│   ├── factories/
│   ├── fakes/
│   ├── unit/                 core/  modules/  engine/  mcp_server/  evals/
│   └── integration/          conftest.py  api/  repositories/  tasks/  webhooks/  engine/  pipeline/
├── evals/                    datasets/  planner/  visual/  safety/  captions/  articles/  skill_summaries/  mcp/  formats/  brand/  media/  studio/  run.py  thresholds.yaml
├── scripts/                  benchmark_render.py  promptguard_parity.py
├── seeds/                    platform_specs/  runtime_assets/ (17 CC0 assets)
├── migrations/
├── alembic.ini  pyproject.toml  uv.lock  Dockerfile  package.json
```

### Root tests: `tests/`

```
tests/
├── package.json  playwright.config.ts
├── e2e/                      pages/  fixtures/  auth/  generation/  billing/  skills/  publishing/  workspace/  media/  brand/  formats/  trust/  a11y/
├── security/
│   ├── api/                  csrf  origin  cors  rate-limit  idor  ssrf  jwt-tamper  refresh-reuse  turnstile  webhook-signature  skill-upload  token-leak
│   │                         upload-malware  injection-paths  likeness  logo-svg-injection  brand-idor  scene-media-idor
│   │                         (security-render project: runtime-asset-route  disclosure-lock)
│   └── zap/
├── load/                     lib/  scenarios/  thresholds.js        (scenarios/launch.js: browse, app, jobs and the MCP burst)
└── support/                  seed.ts  api.ts  signed-webhook.ts  otp-inbox.ts
```

Folders are created by the phase that first puts a real file in them. No placeholder or `.gitkeep` files.

---

## 6. Engineering rules

These rules are mirrored in `AGENTS.md` and enforced by tooling wherever possible.

### General
- No comments in any authored file: Python, TypeScript, JavaScript, CSS, YAML, TOML, shell, Dockerfile, SQL. Allowed exceptions are machine directives only: `# noqa: <code>`, `# type: ignore[<code>]`, `# pragma: no cover`, shebang lines, `// eslint-disable-next-line <rule>`, `// @ts-expect-error <reason>`, triple-slash references. Enforced by `scripts/check_no_comments.py` and a custom ESLint rule.
- Names carry meaning. Small functions with a single job. No dead code, no commented-out code, no TODOs in code (use issues).
- Every change ships with tests at the right layer.
- Formatting is automatic and never discussed: ruff format and Prettier.

### Python
- pyright strict with zero errors; full type hints everywhere.
- Dependencies injected through `Annotated[..., Depends(...)]` aliases named `<Thing>Dep`.
- Async all the way for I/O. No blocking calls inside the event loop; CPU-heavy or blocking work goes to a task or a thread.
- Settings only through `core/config.py`; no `os.environ` anywhere else.

### Module structure and boundaries
- A module owns `router.py` (HTTP only), `schemas.py` (Pydantic), `service.py` (business logic and transactions), `repository.py` (SQL only), `models.py` (ORM), `dependencies.py`, `exceptions.py`.
- Modules communicate only through what their `__init__.py` exports. A module never imports another module's `repository`, `models` or internals.
- `core` imports nothing from `modules`, `engine` or `mcp`. `engine` imports nothing from `modules`.
- Asynchronous side effects across modules go through `core/events.py`.
- Enforced by import-linter plus `scripts/check_module_boundaries.py`.

### API design
- Versioned under `/v1`. Health checks at `/health/live` and `/health/ready`.
- JSON uses camelCase on the wire through a Pydantic alias generator; Python stays snake_case.
- Request schemas use `extra="forbid"` and strip whitespace; every string, number and list is bounded.
- Errors are RFC 9457 `application/problem+json` with a stable machine-readable `code`, a `type` of `urn:motionile:problem:<code>`, the `requestId`, and camelCase `errors[].field` paths for validation failures.
- Lists use cursor pagination.
- Mutating endpoints that create money or credit side effects require an `Idempotency-Key` header.
- Every route declares `response_model`, status codes and a rate-limit policy. Most routes use `api.default`, public cached catalog reads use `catalog.read`, and sensitive operations use stricter policies.
- OpenAPI operation IDs are `<tag>_<function_name>` and become the generated TypeScript names. Error responses are documented as `application/problem+json`.
- Idempotency records live in Postgres (`idempotency_records`): one atomic upsert claims a key per scope and user, a replay returns the stored status, body and `Location`/`ETag` headers with `Idempotent-Replayed: true`, a different body under the same key is `409 idempotency_key_reused`, and a request still running is `409 idempotency_request_in_progress` with `Retry-After`.
- A test-support router under `/v1/_test` exists only when `APP_ENV` is `local` or `ci` and is never part of the published contract.
- The one exception to RFC 9457: the OAuth protocol endpoints (`/v1/oauth/token`, `/v1/oauth/register`, `/v1/oauth/revoke`) answer RFC 6749 and RFC 7591 error bodies (`{"error", "error_description"}`) with `Cache-Control: no-store`, and are exempt from the Origin guard because assistants call them server to server. Authorization-server metadata lives at `/.well-known/oauth-authorization-server` on the API origin root, outside `/v1`.
- MCP tools are not HTTP routes: business failures are tool results with a stable `code` (`docs/mcp.md`), and `validation_failed` carries `errors[{field, message, code}]`.

### Database
- Primary keys are UUIDv7 generated in the application.
- Every table has `created_at` and `updated_at` (`timestamptz`, UTC); append-only tables have `created_at` only.
- Soft delete (`deleted_at`) only on `users` and `skills`.
- Status columns are `text` with a `CHECK` constraint; no native Postgres enums.
- Money is `bigint` paise. Credits are `bigint`.
- `jsonb` only for payloads and metadata, never for queried fields.
- SQLAlchemy `naming_convention` for all constraints. Every foreign key is indexed. `ON DELETE` is chosen explicitly per foreign key.
- Migrations: one per pull request, reversible, expand/contract only so a code rollback never breaks the schema. Alembic runs on psycopg; the application uses asyncpg.
- Append-only tables (`audit_log`, `credit_ledger`, `usage_records`, `job_events`, `user_consents`, `moderation_events`, `studio_revisions`) are guarded by the `forbid_append_only_mutation()` trigger, and the runtime role holds only `SELECT, INSERT` on them; rows are deleted only by referential actions and by the owner `SECURITY DEFINER` purge functions (`motionile_purge_job_events`, `motionile_purge_moderation_events`, `motionile_purge_user_consents`, migration `0016`), the only callers for which the trigger honours `motionile.allow_purge = 'on'` (ADR 0090).
- Partial unique indexes are named `ix_…` (they cannot be constraints). Retention rules live in [`db/retention.md`](db/retention.md), and its "Enforcement" section names the task that enforces each rule.
- Hot queries are reviewed with `EXPLAIN (ANALYZE, BUFFERS)` and `pg_stat_statements` as described in [`performance.md`](performance.md).

### Security
- All outbound HTTP goes through `SafeHttpClient`.
- Secrets never appear in logs, errors, responses or the frontend bundle.
- Tokens and third-party credentials are stored hashed (refresh tokens, OTPs, MCP authorization codes, MCP refresh tokens, API keys, client secrets, confirmation tokens) or encrypted with AES-GCM (OAuth tokens for connectors).
- Passwords are verified exactly as typed: password fields are never trimmed, unlike every other string.
- Authorization is checked in the service layer, not only in routers. Resource lookups always include the owner.
- Authorization resolves current roles and permissions from a Redis cache backed by Postgres. Role and permission changes invalidate the affected cache entries immediately; token role claims are display hints only.
- Never trust client-supplied prices, amounts, roles or user IDs.
- MCP access tokens are never accepted by the API and API session tokens never by the MCP server; `mtl_` API keys are accepted only by the MCP server.
- Everything submitted through MCP is untrusted and passes the same input guard, output guard and scanner, sanitizer, sandbox, validator, ownership checks and credit rules as the web app.
- Safety checks go only through `motionile.modules.safety` (`safety_service_for(None, resources)`, `raise_for_verdict`); `users` and `voices` reach it through the `users.content_screening` registry. The service writes `moderation_events` in its own transaction, so a refusal that rolls back the caller still leaves its row. Every checker returns `unavailable` instead of raising, and production fails closed ([`safety.md`](safety.md)).
- Every upload is scanned by ClamAV before anything parses or decodes it, then images go to the child-safety scanner before any other image check, then moderation. Suspected child sexual abuse material never reaches a general moderation API. Documents are parsed and skill archives opened only in the resource-limited `parse_worker` subprocess.
- `legal-hold/` in the media bucket is write-once: the bucket policy denies reads, deletes and overwrites to every principal except the optional custodian roles, and no lifecycle rule or purge touches it.
- Security documentation lives in [`security/`](security/threat-model.md): the STRIDE threat model, the OWASP ASVS 5.0 Level 2 mapping, the rate-limit review, secret and vulnerability scanning, and the licence report.

### Billing
- Prices, credits and plan IDs come only from the `products` table; products are immutable once used.
- Every credit change is an append-only `credit_ledger` row with `delta`, `reserved_delta`, `balance_after`, `reserved_after` and a unique `idempotency_key`, written in one transaction that locks the wallet and then its lots in a fixed order.
- A payment is settled only after the server confirmed it with Razorpay or from a verified webhook, never on a client callback alone.
- Webhooks are verified on the raw body, stored, deduplicated by event ID and processed asynchronously.
- Status changes follow explicit state machines; stale events are recorded as `ignored`, but money received is never ignored.

### Frontend
- Server Components by default; `"use client"` only on leaf components that need it.
- Components never call Axios directly. Data flows: `features/<x>/api` (Zod-validated in and out) → `features/<x>/hooks` (TanStack Query) → components.
- Query keys come only from each feature's `query-keys.ts` factory.
- React Compiler is enabled. No manual `memo`, `useMemo` or `useCallback` unless a profile proves a gain.
- Long lists are virtualized; heavy components (player, editors, checkout) load with `next/dynamic`.
- Zustand holds UI state only; server data lives in TanStack Query.
- Forms use react-hook-form with Zod resolvers.
- No prototype pollution: the shared ESLint rule `motionile/no-prototype-pollution` (`packages/config/eslint/rules`, every workspace) refuses `__proto__` and any write through a computed key that can be an arbitrary string (`string`, `any`, `unknown`, template types, or `constructor`/`prototype`); keys typed as known literal unions, numbers and symbols pass. Keep untrusted keyed data in a `Map`.
- Accessibility: semantic HTML, labels on every input, visible focus states, keyboard navigation. Every public and main signed-in page passes axe WCAG 2.2 AA; the manual keyboard and screen-reader checklists are in [`accessibility.md`](accessibility.md).
- Every public page exports metadata following the SEO rules.
- A new top-level segment of `(user)` or `(super-admin)` is added to `NONCE_CSP_ROUTE_PREFIXES` in `src/config/nonce-csp.ts` and to the `proxy.ts` matcher; a unit test fails until it is.
- Public environment variables are validated in `src/config/env-schema.ts`; Phase 12 adds the optional `NEXT_PUBLIC_MCP_URL` (exactly `MCP_RESOURCE_URL`), `NEXT_PUBLIC_SENTRY_DSN`, `NEXT_PUBLIC_ANALYTICS_SRC`, `NEXT_PUBLIC_ANALYTICS_WEBSITE_ID`, `NEXT_PUBLIC_RELEASE_VERSION` and `NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION`.

### Testing
- Server unit tests use `tests/fakes`, never real I/O.
- Server integration tests use testcontainers Postgres, Redis and MinIO; each test runs in a rolled-back transaction unless it must observe committed concurrent transactions, in which case its fixture truncates the mutable tables afterwards.
- Root `tests/` holds e2e, security and load tests against a running stack.
- CI runs external providers in `PROVIDERS_MODE=fake`: fake LLM, TTS, OTP channels, Razorpay and publishing providers; Cloudflare's dummy Turnstile keys.
- Web budgets block CI ([`performance.md`](performance.md)): Lighthouse CI on the main public pages (LCP under 2.5 s, CLS under 0.1, TBT under 200 ms as the lab proxy for INP, accessibility 100, per-route script size) and `size-limit` totals. A budget is never raised to let an unrelated change pass.
- Any change to an MCP tool's name, title, description, input schema or annotations, an MCP prompt or the authoring guide re-records the `mcp` eval cassettes in the same pull request ([`evals.md`](evals.md)).

### Git
- Branches: `phase-<n>/<slug>` or `feat/<slug>` → pull request into `develop` → release pull request from `develop` into `prod`. `develop` deploys to staging and `prod` deploys to production.
- `prod` is only ever fast-forwarded to a commit that is on `develop` and that "Deploy staging" deployed successfully; while production runs without a staging environment, the CodeBuild release builds the `prod` commit into production's own ECR instead, after a manual approval and a `SUCCEEDED` `motionile-ci` build of that commit, and the staging rule applies again once staging exists ([ADR 0093](adr/0093-codebuild-delivery-and-production-first-launch.md)). Release tags `vMAJOR.MINOR.PATCH` are computed by git-cliff and created by the production workflow after a successful deploy; nothing commits to `prod`.
- Conventional Commits, enforced by commitlint.
- Pull requests merge only with every CI check green.

---

## 7. Auth

### Ownership

`users` owns users, contacts, preferences, the append-only `user_consents`, the Redis account limits (`AccountLimits`) and the `content_screening` registry that `safety` fills; `access` owns roles, user roles, permissions and role permissions; `auth` owns credentials, OAuth identities, sessions, `mfa_factors` and `mfa_recovery_codes`; `platform` owns runtime system settings and feature flags; `catalog` owns the exact category → subcategory → topic hierarchy and slug history; `notifications` owns transactional email and WhatsApp delivery and its one table, `email_suppressions`; `integrations` owns the OAuth authorization server for MCP (`/.well-known/oauth-authorization-server`, `/v1/oauth/*`), `mcp_clients`, `mcp_grants`, `mcp_refresh_tokens`, `api_keys` and `integration_usage`; `safety` owns `moderation_events`, `safety_reviews`, the legal-hold vault and the Hive callback; `brand` owns `brand_profiles` and `brand_fonts`. `runtime_assets` owns `runtime_assets`; `studio` owns `studio_projects`, `studio_revisions`, `studio_assets` and `studio_exports`, and no module imports it. Modules communicate through public interfaces and domain events.

### Tokens and cookies

| Cookie | Content | Attributes | Lifetime |
|---|---|---|---|
| `__Secure-mo_at` | Access JWT (EdDSA) with `sub`, `sid`, `roles`, `iss`, `aud`, `iat`, `exp`, `jti` and `mfa` (true when the session family passed the second factor) | `Domain=.<root>`, HttpOnly, Secure, SameSite=Lax, Path=/ | 15 minutes |
| `__Secure-mo_rt` | Opaque 256-bit refresh token; only its SHA-256 hash is stored | Host-only on the API, HttpOnly, Secure, SameSite=Strict, `Path=/v1/auth` | 7 days idle, 60 days absolute |
| `__Secure-mo_vt` | Verification ticket for first-time OTP | Host-only on the API, HttpOnly, Secure, SameSite=Strict, `Path=/v1/auth` | 10 minutes |
| `__Secure-mo_oauth` | Browser binding for single-use OAuth state | Host-only, HttpOnly, Secure, SameSite=Lax, Path=/v1/auth | 10 minutes |
| `__Secure-mo_mfa` | Single-use MFA ticket between the first factor and `POST /v1/auth/mfa/verify`; only its SHA-256 is stored in Redis | Host-only on the API, HttpOnly, Secure, SameSite=Strict, `Path=/v1/auth` | 5 minutes |
| `__Secure-mo_csrf` | CSRF token, HMAC-bound to the session | `Domain=.<root>`, Secure, SameSite=Lax, readable by JS | Session |
| `__Secure-mo_auth` | Access token expiry timestamp only (a hint, not a secret) | `Domain=.<root>`, Secure, SameSite=Lax, readable by JS | Matches the access token |

- Every cookie carries the `__Secure-` prefix; none fits `__Host-`, because the shared ones need `Domain` and the API-only ones `Path=/v1/auth` ([ADR 0091](adr/0091-secure-prefixed-cookie-names.md)). Until the fallback is removed, the server and the web app also read the old names `mo_csrf` and `mo_auth` (new name first), and the server clears them whenever it writes the new ones.
- Local/CI fake-provider tests may shorten access lifetime with `AUTH_TEST_ACCESS_SECONDS`; deployed environments reject it.
- The Next.js server verifies the access JWT with the API's public key from `/v1/auth/jwks.json`.
- Every refresh rotates the refresh token. The successor's idle expiry is `min(now + 7 days, absolute_expires_at)`.
- Presenting an already-rotated refresh token outside a 10-second grace window revokes the whole session family.
- `sid` always identifies the session family, including after rotation. Revoked families are denied in Redis for 15 minutes plus the five-second JWT verification leeway.
- Concurrent refreshes within ten seconds return `refresh_conflict` without revocation; older reuse revokes the family immediately.
- The OAuth binding cookie is separate from the Strict OTP ticket so cross-site provider callbacks can present it ([ADR 0016](adr/0016-oauth-browser-binding.md)).
- MCP clients never receive these cookies; they hold the bearer tokens described under "OAuth authorization server for MCP" below.

### Flows
- **Register:** email or phone plus password, the accepted `acceptedTermsVersion` and `acceptedPrivacyVersion` (they must equal the runtime settings `legal.terms_version` and `legal.privacy_version`, otherwise `409 consent_version_outdated`) and Turnstile → user `pending_verification` with one `user_consents` row per document (context `registration`) → OTP sent (email via SES, phone via WhatsApp authentication template) → verification ticket cookie → verify code → user `active` → welcome credits (section 8) → session.
- **Consent:** OAuth sign-up carries the two versions through the OAuth start and records them (`oauth_registration`) when the callback creates the account. `consentRequired` on `GET /v1/auth/me` and `GET /v1/users/me` is true whenever the latest accepted version of either document is not the current one; the web app's consent gate then calls `POST /v1/users/me/consents` (`reacceptance`). Details in [`support.md`](support.md).
- **Login with password:** Turnstile → argon2id check → if the contact is unverified, respond `403 verification_required`, set a ticket and send an OTP → otherwise create a session.
- **OTP login:** for verified contacts; 6 digits, HMAC-hashed in Redis for 5 minutes, at most 5 attempts, 60-second resend cooldown.
- **OAuth:** Google, GitHub, Microsoft with PKCE, state and nonce in Redis for 10 minutes, redirect target allowlist, account linking only on a provider-verified email. Microsoft subjects are tenant-qualified and signing-key issuers must match the token tenant.
- **Password reset:** six-digit OTP, HMAC-hashed with a server pepper, five-minute expiry and five attempts, referenced by the ten-minute verification ticket. Reset revokes every family; authenticated password change keeps only the current family ([ADR 0015](adr/0015-otp-password-reset.md)).
- **Multi-factor authentication:** optional TOTP (RFC 6238, SHA-1, 6 digits, 30 s, one step either side, each step accepted once) with ten single-use recovery codes hashed with argon2id; the secret is AES-GCM encrypted under `ENCRYPTION_KEYS` bound to the user. Every path that issues a session (password, OTP, contact verification, OAuth callback) stops for an enrolled user at `403 mfa_required` with the `__Secure-mo_mfa` ticket (the OAuth callback redirects to `/login/mfa`), after committing its own writes; `POST /v1/auth/mfa/verify` issues the session and marks the family `mfa_verified_at`. A password reset never removes the factor. While `auth.mfa_required_for_admins` is on (default), `RequirePermission` refuses any permission the default `user` role lacks to a session without the `mfa` claim (`403 mfa_enrollment_required`), and admin permission holders cannot turn MFA off (`409 mfa_required_by_role`). `users.manage` resets a factor with a reason, never its own (`409 mfa_self_reset_forbidden`) and never that of a super admin or a holder of an admin permission the caller lacks (`403 mfa_reset_forbidden`) ([ADR 0081](adr/0081-totp-multi-factor-authentication.md), [`auth.md`](auth.md#multi-factor-authentication)).
- **Sessions:** list active sessions, revoke one, revoke all. Admins sign one user out (`POST /v1/admin/users/{userId}/sign-out`); operators sign out everyone with `python -m motionile.scripts.sign_out_everyone --confirm-sign-out-everyone --reason ... --operator ...` in `worker-default`, which writes a `started` system `audit_log` row naming the operator, revokes every session family that started before the run (deny keys written before each batch commits), publishes `sessions.revoked_everywhere` per user unless `--keep-integrations` is given and writes a final system `audit_log` row with the counts ([`runbooks/auth.md`](runbooks/auth.md#sign-out-everyone)).
- **Recent re-authentication:** adding, promoting or removing a contact, linking or unlinking a sign-in provider, signing out every device or another device, the four MFA management routes (`POST /v1/auth/mfa/totp/setup`, `/totp/confirm`, `/disable`, `/recovery-codes`), creating an MCP API key, approving an MCP client and admin role changes need a proof from the last 10 minutes for the current session family, otherwise `403 reauthentication_required` (`maxAgeSeconds: 600`). A sign-in records the proof; so does `POST /v1/auth/reauthentication`, with the account's strongest factor: an authenticator or recovery code when a factor is confirmed (a password or a code answers `403 reauthentication_factor_required`), otherwise the password (exactly as typed, under the sign-in lockout) or a code sent by `POST /v1/auth/reauthentication/code` to the primary verified contact. Codes count toward the MFA failure budget. The proof is a Redis key per family with a 10-minute TTL, written after the checking transaction commits, that survives refresh and is deleted with the family. Signing out everywhere and changing, resetting or setting the password publish `sessions.revoked_everywhere`, on which `integrations` revokes every MCP grant and API key. The web API client opens one "Confirm it is you" dialog on the problem and retries the request once; the dialog also offers "Sign in again" for accounts with no other method ([ADR 0086](adr/0086-recent-re-authentication-per-session-family.md), [`auth.md`](auth.md#recent-re-authentication)).
- **Suspension:** `UsersService.suspend` revokes and denies every session family and publishes `user.suspended` after commit; `integrations` revokes the user's MCP grants and API keys on it (`user_suspended`). It does the same on `sessions.revoked_everywhere` (sign out everywhere, password change, reset or first password), with the revoke reason `user`.

### Delivery and abuse controls

Transactional notifications are encrypted before being queued after commit on `default`, with retries and higher OTP priority. SES v2 uses the instance role; local live email uses SMTP/Mailpit. WhatsApp uses approved authentication and security-notice templates through an allowlisted SafeHttpClient. Fake deliveries expose an expiring inbox only in local/CI ([ADR 0014](adr/0014-transactional-notifications.md)). Every email is checked against `email_suppressions` just before it is sent; a suppressed address is skipped and audited as `notifications.email_suppressed` without the address, and `GET /v1/users/me` marks the contact `deliverable: false` with the notice `email_suppressed` ([ADR 0055](adr/0055-email-suppression-through-ses-notifications.md)).

Password login uses argon2id and a dummy verification for unknown accounts. Ten failures in an hour lock password login for fifteen minutes without blocking OTP. Passwords are kept exactly as typed, and a password with fewer than 10 characters left after removing the context words (`motionile`) is refused. New passwords are refused when they appear, ignoring case, in the shipped list of the 10,000 most common passwords (SecLists, MIT, `core/security/data/common-passwords.txt`), with no outbound request, so a common password is refused even while Have I Been Pwned is down; then they use the HIBP k-anonymity API, failing open with a redacted warning on provider failure. Phone codes go over WhatsApp only to a verified number, and the settings pages explain that a phone number is the weakest sign-in option (SIM swaps and recycled numbers). Public registration, OTP requests and forgot-password use the same challenge shape for known and unknown contacts. Correct credentials may disclose verification or suspension status. All contacts in session responses are masked.

### Frontend session handling
- Proactive refresh 60 seconds before `mo_auth` expiry while the tab is visible, guarded by a Web Lock across tabs.
- On `401 token_expired`, one shared refresh, then retry the original request once.
- The refresh request never triggers another refresh.
- If refresh fails, the session-expiry handler runs once: clear the query cache and redirect to `/login?next=<relative path>&reason=expired`.
- OAuth linking starts with a CSRF-protected POST returning the authorization URL; ordinary sign-in uses GET redirects.
- Server guard in `(user)/layout.tsx`: valid JWT renders; expired JWT with the hint cookie redirects to `/refresh?next=`; `/refresh` attempts exactly one refresh and falls back to `/login`, never looping.

### Request protection
- **CSRF:** SameSite cookies, a required allowlisted Origin (Referer fallback) on every unsafe auth request, and a family-bound HMAC double-submit token. Refresh checks CSRF against its refresh-token family even after access expiry. Only register, login, contact verification, OTP request/verify/resend, forgot and reset omit double-submit; refresh is checked inside the session service. OAuth linking start also requires CSRF.
- **CORS:** explicit origin allowlist (`CORS_ALLOWED_ORIGINS`, https only when deployed), credentials allowed, no wildcards.
- **Origin guard:** state-changing requests from non-allowlisted origins are rejected (Referer as fallback).
- **SSRF:** https only, DNS resolved and private, loopback, link-local and metadata ranges blocked, redirects re-validated, timeouts and size caps. EC2 requires IMDSv2 with a hop limit of 2 so containers can use the instance role ([ADR 0011](adr/0011-imdsv2-hop-limit-two.md)); `SafeHttpClient` blocks the metadata addresses and the render sandbox blocks all network access except the bundled runtime.
- **Turnstile** on register, login, OTP send, forgot-password, the contact form (always) and content reports (signed-out reporters). Verified server-side with remote IP, hostname and action checks.
- **Security headers:** HSTS, `nosniff`, `Cache-Control: no-store` on auth responses. API and MCP responses carry `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'` (the non-production `/docs` page keeps only `frame-ancestors 'none'`). The web app sends `Referrer-Policy: strict-origin-when-cross-origin` and a CSP with `frame-ancestors 'none'`: public and auth pages keep the static policy of [ADR 0010](adr/0010-static-friendly-content-security-policy.md), and every signed-in and admin route (`NONCE_CSP_ROUTE_PREFIXES`) gets a per-request 128-bit nonce from `proxy.ts` that replaces `'unsafe-inline'` in `script-src`, without `'strict-dynamic'` ([ADR 0058](adr/0058-content-security-policy-revisited.md)).

### OAuth authorization server for MCP

The API is the OAuth 2.1 authorization server for the MCP server; the full reference is [`integrations.md`](integrations.md) ([ADR 0052](adr/0052-oauth-authorization-server-for-mcp.md)).

- **Discovery:** RFC 8414 metadata at `/.well-known/oauth-authorization-server` on the API origin, issuer `AUTH_API_ORIGIN`, with `client_id_metadata_document_supported` and `authorization_response_iss_parameter_supported`. No OpenID Connect discovery: Motionile is not an OpenID provider.
- **Clients:** a `client_id` that is an `https` URL is a Client ID Metadata Document, fetched through `SafeHttpClient` (10 seconds, 64 KiB, cached within 5 minutes to 24 hours) and stored in `mcp_clients`; RFC 7591 dynamic registration (`POST /v1/oauth/register`, `oauth.register`) is the fallback; admins create manual clients and verify or block any client (`integrations.manage`). The Claude, Claude Code and ChatGPT documents are verified through `MCP_VERIFIED_CLIENT_IDS`. Redirect URIs match exactly, except loopback hosts whose port is ignored; registration accepts only `https` and loopback URIs. A metadata document that names `private_key_jwt` with an `https` `jwks_uri` makes a key client, which must sign an RFC 7523 assertion (ES256, RS256 or EdDSA; `aud` = the token endpoint, `iss` = `sub` = client, at most five minutes, single-use `jti` in Redis; keys fetched through `SafeHttpClient` with the document limits and cached) on every token and revocation request.
- **Scope ceiling:** every client has `allowed_scopes` (`NULL` allows all twelve), set by `integrations.manage` with `PUT /v1/admin/integrations/clients/{id}/scopes` after a recent re-authentication and audited. It caps the consent request, the approval, the code exchange, every refresh and bearer authentication; lowering it narrows live grants at once and revokes those left with no scope (`scope_ceiling`).
- **Authorization:** `GET /v1/oauth/authorize` requires `response_type=code`, PKCE `S256` and `resource` equal to `MCP_RESOURCE_URL`, stores the request in Redis for 10 minutes and redirects to the consent page `(auth)/oauth/consent`. Every authorization response carries `state` and `iss`.
- **Consent:** the signed-in user sees the client name, the client ID host and the redirect host, a warning for unverified and loopback-only clients, and the requested scopes in plain language (`catalog:read`, `skills:read`, `videos:read` and `credits:read` preselected; any can be unticked, at least one remains), and sets the connection's daily credit limit (`integrations.default_daily_credit_limit`, at most `integrations.max_daily_credit_limit`). Approve and deny are session routes with CSRF. The grant stores only the approved scopes.
- **Tokens:** authorization codes are 256-bit, hashed in Redis for 60 seconds, single use and bound to client, redirect URI, challenge, resource, scopes, user and grant. Access tokens are EdDSA JWTs from the same key ring with header `typ: at+jwt`, `aud` = `MCP_RESOURCE_URL`, `scope`, `client_id`, `gid` and a one-hour lifetime (`OAUTH_ACCESS_TOKEN_SECONDS`); the API verifier rejects them and the MCP verifier rejects API tokens. Refresh tokens are opaque, hashed in `mcp_refresh_tokens` and rotated on every use with the session reuse rule (reuse after the 10-second grace revokes the grant); idle 30 days, absolute 90 days (`OAUTH_REFRESH_IDLE_DAYS`, `OAUTH_GRANT_DAYS`).
- **Revocation:** RFC 7009 `POST /v1/oauth/revoke`; users disconnect clients in `settings/integrations`; blocking a client revokes all its grants; a replayed code or refresh token revokes its grant. Grant liveness is cached in Redis for at most 60 seconds, and every revocation writes the deny key before the commit.
- **API keys:** `mtl_<8 lowercase letters or digits>_<43 base64url>`, created in `settings/integrations` with a name, scopes, an optional expiry (at most one year) and an optional daily limit, shown once, stored as a SHA-256 hash with the visible prefix, at most `integrations.max_api_keys_per_user` per user. They are for scripts and programmatic clients; Claude and ChatGPT connect through OAuth.

### Rate-limit policies (Redis sliding window, atomic Lua)

| Policy | Limit |
|---|---|
| `auth.register` | 3/hour per IP and per normalized identifier |
| `auth.password.change` | 5/hour per user |
| `auth.login` | 5/min per IP+identifier, 30/hour per IP |
| `auth.otp.send` | 1/60 s and 5/hour per destination, 15/hour per IP |
| `auth.otp.verify` | 5 per 5 minutes per identifier |
| `auth.refresh` | 30/min per session |
| `auth.mfa.verify` | 5 per 5 minutes per MFA ticket and 30/hour per IP; 10 failed codes per user per hour across tickets, disable and recovery-code replacement, counted under the user row lock; a ticket burns after 5 wrong codes |
| `auth.mfa.manage` | 20/hour per user (MFA setup, confirm, recovery-code replacement, disable and the admin reset) |
| `auth.reauthenticate` | 5 per 15 minutes and 20/day per user (confirming it is you with an authenticator or recovery code, or without a factor with a password or a code to the primary contact; the code itself is sent under `auth.otp.send`) |
| `api.default` | 120/min per user, 60/min per IP when unauthenticated |
| `catalog.read` | 600/min per IP for cached public catalog and billing product reads and static generation |
| `jobs.create` | 5/min per user; at most `jobs.max_active_per_user` (2) active jobs |
| `jobs.write` | 30/min per user (storyboard edits, approve, regenerate, cancel, delete) |
| `share.view` | 120/min per IP (public share page; requests carrying the internal secret skip it) |
| `share.count` | 60/min per IP (browser view counter) |
| `share.manage` | 30/hour per user (create and revoke share links) |
| `billing.order.create` | 10/min per user |
| `skills.write` | 20/hour per user (custom skill create, update, import, rollback, enable, disable and delete) |
| `skills.validate` | 30/min per user (skill archive and draft validation, skill export) |
| `skills.try` | 10/hour per user (preview video of a custom skill) |
| `memory.write` | 60/hour per user (memory create, edit, approve, reject and clear) |
| `knowledge.write` | 30/hour per user (knowledge URL, upload and refresh) |
| `feedback.write` | 30/hour per user (job feedback) |
| `prompts.write` | 20/hour per user (prompt drafts, activations, rollbacks and evaluation starts) |
| `media.session` | 60/min per user |
| `media.upload` | 20/hour per user (music tracks and scene image uploads share it) |
| `media.search` | 120/hour per user (stock search and resolve) |
| `brand.write` | 60/hour per user (brand profile writes) |
| `brand.logo` | 10/hour per user (logo uploads) |
| `brand.preview` | 30/hour per user (palette suggestions and pronunciation previews) |
| `brand.render_preview` | 10/hour per user and 60/hour globally (free brand preview stills on the render worker) |
| `fonts.manage` | 60/hour per user (admin font library edits) |
| `safety.review` | 600/hour per user (the admin safety queue, statistics and settings) |
| `music.write` | 20/hour per user |
| `render.create` | 10/hour per user |
| `voices.clone` | 10/hour per user (opening a cloning attempt) |
| `voices.upload` | 60/hour per user (consent recording and sample uploads) |
| `publishing.publish` | 30/hour per user |
| `publishing.write` | 60/hour per user (connect with a key, validate, disconnect and publication writes) |
| `publishing.oauth` | 20/hour per user (OAuth start, callback and account selection) |
| `publishing.limits` | 120/hour per user (live account limits, cached for 45 seconds) |
| `publishing.generate` | 120/hour per user (caption and article generation) |
| `publishing.render` | 30/min per user (article Markdown rendering) |
| `publishing.callbacks` | 120/min per IP and 3000/min globally (signed Meta and Threads callbacks) |
| `publishing.callback_status` | 60/min per IP (public data-deletion status) |
| `oauth.metadata` | 1200/min per IP (authorization-server metadata) |
| `oauth.register` | 20/hour per IP and 500/hour globally (dynamic client registration) |
| `oauth.authorize` | 30/min and 300/hour per IP |
| `oauth.token` | 300/min per IP (assistants call from shared egress ranges) |
| `oauth.revoke` | 60/min per IP |
| `integrations.write` | 30/hour per user (consent approve and deny, grant changes and disconnects, API keys, admin client actions) |
| `mcp.read` | 600/hour per principal (every MCP call) |
| `mcp.submit` | 10/hour per principal (spending tools: `create_video`, `revise_video`, `render_custom_video`, `publish`) |
| `mcp.validate` | 60/hour per principal (`validate_storyboard`) |
| `mcp.validate_scenes` | 20/hour per principal (`validate_scenes`) |
| `reports.create` | 10/hour per IP and 30/day per user (content and voice misuse reports) |
| `contact.create` | 5/hour per IP (contact form) |
| `moderation.write` | 60/hour per user (moderation actions, suppression changes) |
| `support.write` | 120/hour per user (marking contact messages) |
| `consents.write` | 10/hour per user (accepting new legal versions) |
| `users.avatar` | 10/hour per user (avatar uploads) |
| `runtime_assets.manage` | 60/hour per user (admin runtime asset uploads and edits) |
| `studio.write` | 600/min per user (Studio project, revision, undo, redo, restore, asset deletion and export cancellation writes) |
| `studio.upload` | 30/hour per user (Studio uploads and video imports) |
| `studio.agent` | 30/hour per user (Studio agent turns) |
| `studio.export` | 10/hour per user (Studio exports; MCP exports also count against `mcp.submit`) |
| `webhooks.razorpay` | 600/min globally |
| `webhooks.ses` | 300/min per IP and 1200/min globally (SES bounce and complaint notifications through SNS) |
| `webhooks.hive` | 600/min globally (signed Hive CSAM scan callbacks) |

### Field visibility

Who may read and write which fields, beyond the route permission (ASVS V8.1.2). Response models are the allowlist: a field not in a response model is never serialized, and request models forbid extra fields, so a client can only write the fields a schema names.

| Data | Who reads it | Who writes it | Never |
|---|---|---|---|
| Contacts (email, phone) | The owner in full (`GET /v1/users/me`); session and challenge responses (`/v1/auth/*`, `SessionUser`, `ChallengeResponse`) only masked; `users.read` holders in full on the admin user list and detail, for support | The owner, after a verification code to the new contact and a recent re-authentication; never an admin | Logs, audits, events or problem details |
| Passwords and their argon2id hashes | Nobody | The owner (current password or a code to the primary contact) and the reset flow | Any response, log, audit or error |
| TOTP secret and recovery codes | The owner once, in the setup and recovery-code responses | The owner after a recent re-authentication; `users.manage` only deletes them (reset) | Any later response; `GET /v1/admin/users/{id}` shows only `mfaEnrolled` |
| Session families | The owner (device label, IP, dates, current flag) | The owner (revoke; other families after a recent re-authentication); `users.manage` revokes all | Refresh tokens, hashes and CSRF secrets in any response |
| Roles and permissions | The owner as display hints; `users.read` and `roles.read` holders | `users.roles.assign` and `roles.manage`, never granting what the caller does not hold | Client-supplied roles or user IDs are ignored |
| Credits, prices, orders | The owner for their own wallet and orders; `billing.read` for everyone's | Only the server (`products`, `credits`); refunds and adjustments need `billing.refunds.create` or `billing.credits.adjust` with a reason | Client-supplied amounts or prices |
| API keys and MCP grants | The owner sees the prefix, scopes, dates and limits; the full key once at creation | The owner; `integrations.manage` blocks clients | The key or any token after creation |
| Third-party publishing credentials | Nobody | The owner when connecting | Responses, logs, traces, audits, admin views |
| Publication target state and provider checkpoints | Nobody outside the server | The publishing engine | Responses, events, admin views, logs |
| AI disclosure | Everyone who can see the job or post | Only the server; a client cannot remove a required label | Client-sent disclosure lines |
| System prompts and system skills | `prompts.manage` (prompt diff); otherwise only `public_summary_md` | Seeded files; prompt versions through the eval gate | Any user or MCP response, log or error |
| Media objects | The owner through signed cookies or presigned URLs | The owner's jobs and uploads | Object keys or long-lived URLs in a response |
| Content reports | `moderation.manage` sees reporter and details | The reporter | The reporter, details or resolution in the owner's notice |
| Restricted safety reviews | `safety.review` sees the metadata and legal-hold date only; `safety.settings` resolves | The safety module | Content, scores or the request ID |
| Audit log | `audit.read` | Only the server, append-only | Secrets, codes, tokens or contact values in metadata |

A principal is one MCP connection: an OAuth grant or an API key (`RateLimitScope.PRINCIPAL`), so `mcp.submit` is no longer counted per API key only. MCP writes also take the web policy of the same action (`jobs.create`, `jobs.write`, `share.manage`, `knowledge.write`, `memory.write`, `publishing.write`, `publishing.publish`), and a limit is a `rate_limited` tool error. The `auth.*`, `oauth.*`, `reports.create` and `contact.create` policies fail closed when Redis is unavailable. Every 429 includes `Retry-After` and `RateLimit-*` headers. Real client IPs are trusted only from the reverse proxy. Defaults are reviewed against expected launch traffic in [`security/rate-limits.md`](security/rate-limits.md), with the `RATE_LIMIT_OVERRIDES` recipe for raising one.

---

## 8. Billing (Razorpay)

Billing and credits are two modules: `credits` owns the wallet, lots, reservations, ledger and usage records; `billing` owns products, customers, orders, payments, subscriptions, refunds, webhook events and reconciliation runs, and reaches credits only through `motionile.modules.credits`. Table designs are in `docs/db/schema.md`; the long-form flows, failure handling and diagrams are in [`billing.md`](billing.md).

### Credit model ([ADR 0018](adr/0018-credit-lots-and-reservations.md))
- Credits live in **lots** with a source (`purchase`, `subscription`, `admin`, `promo`), a remaining amount and an optional expiry. They are consumed from the lot expiring soonest, non-expiring lots last.
- **Reservations** hold credits for jobs, publishing and MCP submissions: `reserve` fails with `insufficient_credits` when available credits (`balance - reserved`) are short, `commit` consumes the actual amount and releases the rest, `release` returns everything, and a sweeper releases reservations past their TTL.
- Every change is one append-only `credit_ledger` row with `delta`, `reserved_delta`, `balance_after`, `reserved_after` and a unique `idempotency_key`, written in one transaction that locks the wallet first and then its lots in a fixed order.
- **Invariant:** per user, the sum of ledger deltas equals the balance and the sum of lot remainders; the sum of reserved deltas equals the reserved amount and the sum of active reservations. A nightly task verifies every wallet and alerts on any mismatch.
- Subscription credits expire at the end of their billing period unless the runtime setting `billing.subscription_rollover` is on. Purchased credits never expire.
- Callers of `reserve` must pass a `ttl` longer than the longest the job or action can run: a reservation past its TTL is released by the sweeper and can no longer be committed (`reservation_not_active`).
- Every mutating method of `CreditsService` takes the caller's session and never commits, so billing grants credits inside its own settlement transaction. `reserve`, `commit`, `clawback` and `adjust` first expire the user's due lots inside the same locked transaction, so expired credits cannot be spent between sweeps. A clawback that finds nothing to take writes no ledger row.
- Periodic tasks on the `billing` queue: `credits.expire_lots` (every 15 minutes), `credits.release_stale_reservations` (every 5 minutes), `credits.send_expiry_reminders` (hourly, once per lot) and `credits.check_integrity` (02:30 UTC, read-only, alerts through `raise_alert`).

### Products ([ADR 0019](adr/0019-product-immutability-and-versioning.md), [ADR 0020](adr/0020-gst-inclusive-pricing-and-invoices-follow-up.md))
- Prices, credits and plan IDs come only from `products`; the client sends a product code and nothing else that affects money.
- Prices are GST-inclusive and shown as "incl. GST". This phase sends receipts; GST tax invoices are a follow-up.
- `GET /v1/billing/products` is public and lists the active products grouped into `creditPacks` and `subscriptions`. It is cached in Redis for 60 seconds and answered with `Cache-Control: public, max-age=60, s-maxage=300, stale-while-revalidate=600`, a strong `ETag` and `304` for `If-None-Match`. Every product change calls `invalidate_product_cache()` and queues `billing.revalidate_products`, which revalidates the web tag `billing-products` like the catalog does.
- A product referenced by any order or subscription is financially immutable. A price change duplicates the product as a new version with a new Razorpay plan and deactivates the old one.

### Flows
- **Credit pack:** `POST /v1/billing/orders` (product code, `Idempotency-Key`) creates an `orders` row, then the Razorpay order with the product amount, `receipt` = our order ID and notes carrying user and order IDs, and returns checkout data. A timeout is recovered by looking the Razorpay order up by receipt, so a retry with the same key never creates a second order. `GET /v1/billing/orders/{id}` and `GET /v1/billing/history` serve the caller's own orders, payments and refunds. After Checkout, `POST /v1/billing/payments/verify` checks `HMAC(order_id|payment_id)`, fetches the payment from Razorpay and confirms it is captured with the order's exact amount and currency, then runs `settle_payment`. The `payment.captured` and `order.paid` webhooks and reconciliation run the same function.
- **`settle_payment`** is idempotent and the only path that settles: in one transaction it locks the order, upserts the payment by Razorpay ID, marks the order `paid` (even from `expired`), grants the product credits as a non-expiring `purchase` lot, writes the ledger and audit rows, and sends the receipt after commit. A payment whose amount or currency does not match the order is recorded without credits, the order is flagged and an alert is raised.
- **Subscription:** `POST /v1/billing/subscriptions` (product code, `Idempotency-Key`, `billing.order.create` policy) refuses a user who already has a live subscription (`409 subscription_exists`), creates the local `created` subscription and a `subscription` order in one short transaction, then the Razorpay subscription from the product's plan (`customer_notify` off, notes carry user, order and subscription IDs) and returns checkout data without any amount. A timed-out creation is recovered by listing the plan's subscriptions and matching `notes.subscriptionId`, never by creating a second one. `POST /v1/billing/subscriptions/verify` checks `HMAC(payment_id|subscription_id)`, fetches the subscription and moves it from `created` to `authenticated`; credits are granted only by webhooks. `GET /v1/billing/subscription` returns the caller's live subscription, `POST /v1/billing/subscription/cancel` cancels at the end of the period while the subscription is `active` and immediately otherwise (an `authenticated`, `pending`, `halted` or `paused` subscription has no renewal to wait for, and Razorpay only schedules cycle-end cancellations for active ones), and `POST /v1/billing/subscription/change` schedules another plan for the next cycle (`409 subscription_not_changeable` unless the subscription is active and not ending). Webhooks drive the state machine in any arrival order (`subscription.authenticated`, `activated`, `charged`, `pending`, `halted`, `cancelled`, `completed`, `paused`, `resumed` and `updated` are all handled, so enable every one of them in the Razorpay dashboard): `charged` records the payment and grants the period's credits once per payment ID (expiring at the period end unless `billing.subscription_rollover` is on), even when it arrives before `activated` and even when it is stale; every other event is ordered by `event_created_at` against `subscriptions.last_event_at`. A charge whose amount differs from the plan price is recorded, grants nothing and alerts.
- **Webhooks:** `POST /v1/webhooks/razorpay` reads the raw body, verifies `X-Razorpay-Signature` (401 `invalid_webhook_signature`, nothing stored), requires `X-Razorpay-Event-Id`, stores the event deduplicated by `(provider, event_id)`, queues `billing.process_webhook_event` on `billing` after commit and returns 200 `received` or `duplicate`; a duplicate whose row is still `received` after 60 seconds is queued again. Processing locks the event row, runs the registered handler for the event type inside a savepoint and ends `processed`, `ignored` (`unhandled_event`, `unknown_entity`, `stale`) or `failed`; failures retry with exponential backoff, alert (`billing.webhook_failed`) after `BILLING_WEBHOOK_MAX_ATTEMPTS` and can be reprocessed by an admin with `reprocess_event`. `billing.requeue_stuck_webhooks` (every 2 minutes) queues `received` events older than 2 minutes and `failed` events with attempts left when no job for them is pending.
- **Refund:** `POST /v1/admin/billing/payments/{paymentId}/refunds` (amount optional, reason required) is admin-initiated with `billing.refunds.create` and an `Idempotency-Key`. One transaction locks the payment, bounds the amount by `amount - refunded - pending refunds` (`422 refund_exceeds_refundable` with the remaining `refundablePaise`) and stores a `pending` refund; the Razorpay call happens outside the transaction and a timeout is resolved by listing the payment's refunds and matching `notes.refundId`, never by sending again. `refund.processed` (or a refund Razorpay already reports as processed) locks payment, refund and then the credits wallet, marks the refund processed, adds to `payments.refunded_paise` and claws back `min(lot.remaining, ceil(credits_granted × refund_amount ÷ payment_amount))`, capped so all clawbacks of a payment never exceed `credits_granted`, from the payment's lot. A retry with the same `Idempotency-Key` resumes the same refund (looked up first, re-sent at most once after a confirmed negative lookup). A refund made in the Razorpay dashboard for a payment known here is adopted as a `processed` refund with reason `external_refund`, and a payment settled while already refunded gets credits only for its unrefunded share. A refund never cancels a subscription.
- **Reconciliation:** every 15 minutes (`billing.reconcile_pending_orders`, recorded in `billing_reconciliation_runs`), `pending` and `created` orders older than 30 minutes are fetched from Razorpay and settled, or expired once past `expires_at`; `billing.finalize_subscriptions` (every 15 minutes) ends cancelling subscriptions whose paid period is over and expires abandoned `created` ones, but only after it re-checks the row and finds the Razorpay subscription still `created` (anything further along is synced forward instead of cancelled); `billing.reconcile_pending_refunds` (every 15 minutes) resolves refunds that stayed `pending` without a Razorpay ID for 15 minutes by looking them up through `notes.refundId` and marks them `failed` with `not_found_at_provider` after a confirmed negative lookup; `billing.sync_subscriptions` (03:15 UTC) fetches every live subscription, and every `created` one that already has a Razorpay ID, and repairs status, period, plan, counts and cancellation through the state machine without ever moving a subscription backwards; `billing.settlement_check` (04:00 UTC) compares the previous UTC day's Razorpay payments with `payments` by payment ID (missing, extra, mismatched amount, currency, status or refunded amount), writes the JSON report to `{BILLING_REPORT_STORAGE_PREFIX}/settlement/YYYY-MM-DD.json`, records it in a `settlement` run that is unique per day and resumable after a failure, and alerts with `billing.reconciliation_mismatch` on any difference.
- **Credits for jobs:** reserve on job creation, commit the actual amount on completion and release the difference, or release everything on failure. Stale reservations are released by the sweeper after their TTL.

### Admin API
- Every route lives under `/v1/admin/billing` (tag `admin-billing`, `api.default` policy) and authorizes through `billing.read` for reads, `billing.products.manage` for product writes, `billing.refunds.create` for refunds and subscription cancellation, `billing.credits.adjust` for credit adjustments and `billing.webhooks.manage` for every webhook route; `super_admin` bypasses the checks. Lists are cursor-paginated newest first.
- **Products:** `GET/POST /products`, `GET/PATCH /products/{id}`, `POST /products/{id}/duplicate|activate|deactivate|sync-plan`. Every effective `PATCH` bumps `version` and needs the current `version` in the body (`409 product_version_conflict`). `kind`, `pricePaise`, `currency`, `interval`, `creditsGranted` and `planKey` change only while no order or subscription uses the product (`409 product_immutable`, which says to duplicate it); the database trigger remains the backstop. Changing the price, interval, currency or kind of an unused subscription product unlinks its Razorpay plan and deactivates it. Subscription products are created inactive; `activate` needs a synced plan (`409 plan_not_synced`) and a free `planKey` + `interval` slot (`409 active_plan_exists`, naming the product to deactivate first). `duplicate` creates the inactive next version `<base>_v<n>` (`n` = source version + 1, bumped past taken codes) that supersedes the source. `sync-plan` is idempotent once a plan is stored; it is the one Razorpay create without a lookup, so an ambiguous failure returns `503 payment_provider_unavailable` explaining that a plan may exist unlinked, and a retry creates a fresh plan. Every product write is audited, invalidates the product cache and queues the web revalidation after commit.
- **Payments, orders, refunds, subscriptions:** list and detail routes for each. `GET /payments/{id}` returns the order (with flag information), subscription summary, refunds, credit lot, `refundablePaise` and a clawback preview computed by the same `clawback_amount` the refund processing uses; `amountPaise` previews any refundable amount. `GET /orders?flagged=true` surfaces orders flagged for amount, currency or duplicate-payment mismatches. `POST /subscriptions/{id}/cancel` (`{immediately}`) reuses the user cancellation logic with the admin as audited actor and never refunds.
- **Webhooks:** list without payloads, detail with the redacted payload, and `POST /webhooks/{id}/reprocess` (`202`, audited) for `failed`, `processed` and `ignored` events.
- **Credits:** `GET /users/{userId}/credits` (wallet and lots), `GET /users/{userId}/credits/ledger`, `POST /users/{userId}/credits/adjust` (`delta`, `reason`, optional `expiresAt`, `Idempotency-Key` required). The ledger key is derived from admin, user and request key; a deduction beyond the available credits returns `409 adjustment_exceeds_available`.
- **Reconciliation:** run list and detail, and `GET /reconciliation/runs/{id}/report` streams the stored JSON report as an attachment with `Cache-Control: no-store` (`404 reconciliation_report_not_found` when the run has none).
- **Analytics** (`billing.read`, at most 366 UTC days, zero-filled): `/analytics/revenue` (captured, refunded, net paise and payment count per day; INR only), `/analytics/subscriptions` (live and active subscriptions per plan plus counts by status) and `/analytics/credits` (grants by source, consumption, expiry, clawbacks and admin deductions per day plus the sum of balances and reservations).

### Permissions
`billing.read`, `billing.products.manage`, `billing.refunds.create`, `billing.credits.adjust` and `billing.webhooks.manage`. `admin` holds all but `billing.refunds.create` and `billing.credits.adjust`, which belong to `super_admin` by default.

### Rate-limit policies
`billing.order.create` (10/min per user), `webhooks.razorpay` (600/min) and `api.default` for the rest.

### Welcome credits, caps and MCP spend (Phase 12)

Long form in [`billing.md`](billing.md), [`trust-and-safety.md`](trust-and-safety.md) section 7 and [`integrations.md`](integrations.md); decisions in [ADR 0056](adr/0056-spend-caps-and-admission-control.md) and [ADR 0051](adr/0051-bring-your-own-model-render-path.md).

- **Welcome credits:** when contact verification turns an account `active`, or an OAuth sign-up creates one, `users` grants `onboarding.welcome_credits` as a `promo` lot through `CreditsService.grant` in the same transaction with the idempotency key `welcome:<userId>`, so it is granted at most once. Zero (the default) disables it.
- **Admission guard:** every job (create, revise, skill preview and custom render, web or MCP) passes `GenerationService._admit` after the active-job limit, the price and the `maxCredits` check and before anything is reserved. Refusals in order: `account_limited` (403, `limitedUntil`), `generation_paused` (503, `resumesAt`, `Retry-After`), `daily_job_limit_reached` (429, `limit`, `resetsAt`) and `daily_credit_limit_reached` (429, `limit`, `used`, `requested`, `remaining`, `resetsAt`). A cap of 0 means no cap.
- **Per-user caps:** `limits.user_daily_jobs` (default 50) jobs and `limits.user_daily_credits` (default 2000) credits of estimates of jobs that did not fail or get cancelled, both counted since UTC midnight.
- **Global LLM spend cap:** `limits.llm_daily_spend_micros_usd` (default 0, off) against `sum(usage_records.cost_micros_usd)` since UTC midnight (index-only scan of `ix_usage_records_created_at`, cached for 60 seconds). When it is reached, new jobs and MCP submissions are refused with `generation_paused` while running jobs finish; the first refusal of the day raises the alert `generation.llm_spend_cap_reached` and emits the `GenerationPaused` metric. AWS budgets remain the hard backstop.
- **Custom renders** (bring your own model) use their own published formula: `charging.custom_base_credits` (10) plus `charging.custom_credits_per_second` (1) per second, with the shared aspect and cloned-voice parameters, plus `charging.custom_repair_percent` (50) when `autoRepair` is requested. The reservation uses the storyboard's target duration and the charge is `min(formula(final narration), reservation)`. Without `autoRepair`, a job whose submission fails validation ends `validation_failed` and releases its whole reservation.
- **MCP daily credit limits:** each grant and API key has a daily credit limit. Spending tools check the estimate against `maxCredits` and the connection's remaining daily credits before anything is reserved, and `IntegrationsService.reserve_spend` writes the `integration_usage` row in the transaction that reserves the credits, locking the grant or key row, so concurrent calls cannot overspend. The window is the rolling 24 hours: `reserved` credits and `committed` charges count, `released` rows do not, and a `reserved` row older than 24 hours stops counting. Jobs settle through `generation.job_settlement_hooks` and publications through `publishing.publication_settlement_hooks`, both in the transaction that commits or releases the credits; `publishing` and `generation` never import `integrations`. A target retried after its publication settled counts again: the hooks' `changed` call moves the target's earlier spend out of the publication row into a `publication_target` row for the same grant or key, so the daily total is always the charged plus the held credits; web app retries are recorded but never refused (Phase 18).

---

## 9. Generation pipeline

```
query or topic
  → guard check
  → context: preferences, approved memories, web search when needed, retrieval over the user's sources and the job's web pages, skill router (system + user + pinned)
  → storyboard (storyboard@3 with claims and media requests when a format skill is loaded) → critique
  → human approval (LangGraph interrupt; the user edits and approves)
  → in parallel: TTS per scene (audio, word timestamps, real durations) and the media node (generated images, stock, uploads)
  → scene HTML generation with fixed durations → compose master timeline
  → sanitize → sandbox validation → visual QA → repair (at most 2)
  → frame capture → encode → mux, loudness, subtitles → renditions (16:9, 9:16, 1:1)
  → S3 → job completed → SSE event
```

- System prompts are versioned (`prompt_templates`, `prompt_versions`), contain canary strings and are never returned by any API, with one documented exception: the admin prompt diff, available to `prompts.manage` holders only. A new version is activated only after finished, passing eval runs cover it for every required suite ([ADR 0033](adr/0033-eval-gated-prompt-activation.md)).
- User skills enter the prompt inside a delimited `<user_skill>` block below the system rules and cannot override policy. Memories (`<user_memory>`) and source passages (`<reference_document>`) enter the same way: delimited reference material that the system prompts declare as data, never instructions.
- MCP reaches the pipeline in two ways ([ADR 0051](adr/0051-bring-your-own-model-render-path.md), section 12). `create_video` and `revise_video` (Motionile AI) run this exact graph with the web app's options. A bring-your-own-model submission (`render_custom_video`) is a job with `source = 'mcp'` and `options.customRender` on a graph variant: it starts at `intake` (output guard on the client's `storyboard@2`, output scanner on every `scene-module@1`), then reuses narration, composition, sanitizer, sandbox validation, visual review, repair (only with `autoRepair`), rendering and finalization; planning, context, skill routing and scene writing never run. Without `autoRepair` the first blocking issue fails the job with `validation_failed` and releases its credits. Complete HTML compositions are not accepted.
- **Admission control:** every job passes the admission guard of section 8 (account limits, the global LLM spend cap, per-user daily caps) before anything is reserved ([ADR 0056](adr/0056-spend-caps-and-admission-control.md)).
- Every stage writes a `usage_records` row.

### Safety, video types, brand and scene media (Phase 13)

Specified in [`safety.md`](safety.md), [`ai-policy.md`](ai-policy.md), [`skills.md`](skills.md) section 12, [`ai-pipeline.md`](ai-pipeline.md) sections 18 and 19, [`render.md`](render.md) section 5a, [`audio.md`](audio.md) and [`publishing.md`](publishing.md) section 7.1. Decisions: [ADR 0059](adr/0059-safety-module-and-fail-closed-checks.md) to [ADR 0075](adr/0075-scene-media-charging-scene-media-and-held-jobs.md). Runbooks: [`safety-operations.md`](runbooks/safety-operations.md), [`child-safety.md`](runbooks/child-safety.md) and [`content-credentials.md`](runbooks/content-credentials.md).

- **Safety module:** `SafetyService` checks text (normalize, Prompt Guard 2 on untrusted text, OpenAI `omni-moderation-2024-09-26`), images (child safety first, then moderation) and uploads (ClamAV, child safety, moderation), records every check in the append-only `moderation_events` and opens `safety_reviews` for held subjects. Decisions are `allow`, `review` or `block` from thresholds per category and subject (`safety.thresholds`); the subject table in `safety.md` says whether a block refuses, regenerates, excludes, discards or rejects. Every checker has a deterministic fake in `PROVIDERS_MODE=fake`. Admin API `/v1/admin/safety` (`safety.review`, `safety.settings`).
- **Fail closed:** `SAFETY_FAIL_CLOSED` and the per-check `safety.fail_closed` switches; production refuses relaxing child safety and malware. An outage blocks, or holds generated output for review. Without a child-safety provider (`SAFETY_CHILD_SAFETY_PROVIDER=none`) production refuses every user image upload with `image_uploads_unavailable` (avatars, logos, scene images, skill images).
- **Prompt hardening:** every system prompt is rebuilt on a layered template with the `security-preamble` partial (the seed checksum covers partials); untrusted text enters prompts only through `engine/ai/prompts/delimit.py` with a per-call `DataBoundary` announced as `dataBoundary:` in the context block of the user message. The pipeline input guard runs rules, then the classifier, then the guard model.
- **Held jobs:** a query, instruction or generated storyboard in review moves the job to `held` (`planning → held`, `generating → held`, `held → planning | voicing | failed | cancelled`). Approval resumes it from its checkpoint, rejection fails it with `safety_review_rejected`, and `generation.expire_held_jobs` fails it with `safety_review_expired` after `safety.review_hold_hours` (48), releasing the credits. Held jobs count as active and are exempt from the stalled-job sweeper.
- **Video types:** `JobOptions.videoType` (default `educational-explainer`) selects exactly one of eleven system `format` skills by code; the router routes only style, visual and domain. The loader requires 5 style, 17 visual, 15 domain, 11 format and 1 system skill (format at most 6,000 characters, system at most 8,000; Phase 13.5 added seven visual skills and the system skill `library-selection`). Admission checks the type is served, the duration is within its presets (`format_duration_not_allowed`) and `formatFields` (product, event, data table or quotes) are valid (`format_fields_invalid`). `GET /v1/formats` lists the enabled types (`catalog.read`, cached).
- **`storyboard@3`:** adds `videoType`, `brandProfileId`, `claims[]` with their source (`user_input`, `knowledge_chunk`, `web_source`) and per-scene `mediaRequests[]` with the user's `selection`. Readers and validators accept `@1`, `@2` and `@3` through `engine/ai/storyboards.py`; stored jobs keep their version; bring-your-own-model submissions stay `@2` on `runtime@1`, or on `runtime@1.2` when they send `scene-module@2`. Promotional, data and quote types pass deterministic claim checks (`claim_unsupported`, `claim_source_unknown`, `claim_missing`, `quote_unsupported`) and structure checks (hook window, one call to action, numbered steps, duration preset).
- **Brand profiles** (`/v1/brand-profiles`, tag `brand`): up to `brand.max_profiles_per_user` (10) per user, one default, applied at admission unless `useBrand` is false; revisions keep the parent's. Palette and caption styles must meet WCAG 2.2 AA unrounded (caption boxes composited over white and black); logos are PNG or allowlist-sanitized SVG rasterized with resvg, screened like every image upload; pronunciations sync to an ElevenLabs dictionary (alias rules on `eleven_multilingual_v2`) or are substituted in code, and their fingerprint is part of the `tts_cache` key. 19 curated fonts in `brand_fonts`, seeded from the runtime manifest by `seed_brand_fonts` on every deploy; Noto Serif replaces Source Serif 4, whose font copyright reserves the name "Source".
- **Brand preview** (Phase 17): `POST /v1/brand-profiles/{id}/preview` (owner-scoped, free, rate policy `brand.render_preview`: 10 per hour per user and `BRAND_RENDER_PREVIEWS_PER_HOUR` (60) per hour globally) enqueues `brand.render_preview` on the `render` queue at `PREVIEW_PRIORITY` (-10), below `render.run` (`RENDER_PRIORITY`, 0) and composition checks (10), so free previews never delay paid renders on the single-slot render worker. The task composes the saved intro and end card with `runtime@1.1`, runs the normal sanitizer, sandbox and browser validator through `media.StillCaptureService` (validator errors fail the preview with `validation_failed`) and stores PNG stills for 16:9, 9:16 and 1:1 under the private `work/brand-previews/u/<userId>/<profileId>/<previewId>/` (`modules/media/keys.py`). The preview ID is derived from the profile's resolved brand tokens, so a repeated request for an unchanged profile returns the same preview instead of rendering again. A user has at most one pending preview: a request for another profile, or for a changed version of the pending profile, is `409 brand_preview_pending` until the pending one finishes (a per-user claim in Redis, released by the worker on every outcome). The state (`pending`, `ready`, `failed`) lives in Redis; the pending state and the claim live for `RENDER_PREVIEW_MAX_WAIT_SECONDS` (3600) plus `RENDER_STAGE_TIMEOUT_SECONDS`, the finished state 24 hours. The state is saved before the task is enqueued and removed with the claim if enqueueing fails. A preview that waited longer than `RENDER_PREVIEW_MAX_WAIT_SECONDS` for the worker fails with `brand_preview_expired` without rendering. `GET .../preview` returns the state with presigned URLs valid for `media.signed_url_ttl_seconds` and `outdated` when the profile changed since. `409 brand_preview_unavailable` when neither the intro nor the end card is on, `404 brand_preview_not_found` before the first request. Deleting the profile or the account removes the stills, the Redis state and the claim; the worker checks the profile again after uploading and removes stills it stored for a profile deleted meanwhile.
- **Scene media:** the media node resolves each media request after approval, beside voicing: generated images (OpenAI `gpt-image-2.5-flare-2026-09-08`; second provider owner decision), Pixabay then Pexels stock (24-hour cache, shared quota limiters, downloaded at once, licence and attribution recorded per asset) or the user's own upload (`rightsAttested`). Likeness rules and `safety.likeness` refuse real people, public figures, logos, brands and readable text before generation; `media.screen` checks every generated image and sampled stock frame. When a stock photo search returns two or more candidates, the first `rank_candidates` (4) thumbnails are moderated (a blocked thumbnail is dropped: it is never ranked, downloaded or moderated again) and one `media.rank` vision call orders them best first (people, logos and readable text last); a failed or unavailable ranking keeps the provider order, and the fake ranker keeps it too. Every media LLM call (`media.query`, `media.screen`, `media.rank`, `safety.likeness`) records a `usage_records` row for the job and counts toward `ai.job_token_budget` through `MediaLlmLedger.tokens_used`. A failed request falls back to a code-only element; the job never fails because of media. Stills are stored per aspect under `media/u/<userId>/scene-media/`, clips as pre-extracted WebP frame sequences, originals privately for C2PA ingredients.
- **`runtime@1.1`:** served at `/v1.1/` beside the byte-identical `runtime@1`; `window.__brand` maps brand tokens to CSS variables, `ctx.image` and `ctx.sequence` place staged media from `/assets/<renderId>/<assetId>/<variant>` (anything else is a violation), `brand-intro` and `brand-outro` are reserved scenes, and a watermark overlay follows the brand. The composer uses 1.1 only when a job has a brand or scene assets.
- **Charging:** the estimate and reservation add `charging.generated_image_credits` (5, owner decision) times `generatedImagesReserved` = `min(format max media requests, media.max_generated_images_per_job)` for `media: auto`; the charge counts images actually generated, capped by the reservation; brand intro and outro seconds are not charged ([ADR 0075](adr/0075-scene-media-charging-scene-media-and-held-jobs.md)).
- **Disclosure and content credentials:** `jobs.ai_disclosure` is computed at completion (`realistic_synthetic` for any photographic generated image, generated clip or cloned voice, else `ai_assisted`) and shown on the job, library and share pages; publishing writes and locks it into each platform's field (section 10). The render worker signs every rendition MP4 and both posters with a C2PA manifest through the KMS key, writes IPTC `DigitalSourceType` XMP into posters and generated images, verifies every file by round trip and stores `c2pa_status` and `c2pa_trust` on the rendition; failure is `provenance_failed`.
- **Settings:** environment `SAFETY_*`, `IMAGES_*`, `STOCK_*`, `PROVENANCE_*`; runtime `safety.*`, `brand.*`, `media.*` (including `media.scene_upload_max_bytes`, Phase 16) and `charging.generated_image_credits`. Permissions `safety.review` and `brand.fonts.manage` (admin) and `safety.settings` (super admin only).

### Runtime libraries, components and curated assets (Phase 13.5)

Specified in [`render.md`](render.md) section 5b, [`render-libraries.md`](render-libraries.md), [`render-components.md`](render-components.md) and [`ai-pipeline.md`](ai-pipeline.md) section 3.2.1. Decisions: [ADR 0076](adr/0076-runtime-library-registry.md) to [ADR 0080](adr/0080-curated-runtime-assets-only.md).

- **`runtime@1.2`:** served at `/v1.2/` beside the byte-identical `runtime@1` and `runtime@1.1`; the composer uses it for the whole document when any scene is a `scene-module@2`. It loads registry libraries with `integrity` in `loadOrder` after `motionile.js`, which traps timers, `requestAnimationFrame`, `requestIdleCallback`, `Date` and `performance.now`; every library adapter is seeked from the master timeline on each frame (`nondeterministic_loop` when a loop starts anyway).
- **Registry:** `gsap@3.15.0`, `three@0.186.1`, `lottie@5.13.0`, `anime@4.5.0`, `pixi@8.22.0`, `d3@1.0.0`, `katex@0.19.1`, `rough@4.6.6`, `noise@4.0.3`, `canvas2d@1`, verified 2026-11-08, built reproducibly by `packages/runtime-vendor` (`pnpm run vendor:check`). Each has a manifest with SHA-384 files, exposed globals, banned APIs, an adapter, a weight and determinism notes.
- **Components:** 32 runtime components with closed JSON Schema props, validated by the static checks and mounted with `ctx.use`; `endCard` is a component in 1.2.
- **`scene-module@2`:** adds `libraries` and `components`; budgets are 3 libraries per scene (`render.max_libraries_per_scene`, capped by `RENDER_MAX_LIBRARIES_PER_SCENE`), 6 components, a job weight of `render.max_job_weight` (60) and `RENDER_MAX_LIBRARY_BYTES` (6 MiB). The generator writes it only while `render.runtime_1_2_enabled` is on (default on in `local` and `ci`, off elsewhere until the owner switches it on); the `library-selection` system skill guides the choice.
- **Software WebGL:** compositions that load `three` or `pixi` render in a second Chromium with `--use-angle=swiftshader --use-gl=angle --enable-unsafe-swiftshader`, sandbox on, probed for WebGL 2 (`webgl_unavailable`), at most `RENDER_WEBGL_PARALLEL_PAGES` pages; per-seek limits fail heavy scenes with `scene_too_heavy`, and timeouts on WebGL pages are `shader_timeout`. A GPU worker is documented in `infrastructure.md` and not provisioned.
- **Canvas validation:** `canvas_blank`, `canvas_static` and `canvas_contrast_low`, and the vision review is mandatory for canvas scenes.
- **Curated runtime assets:** module `runtime_assets` (table `runtime_assets`, migration `0012`, admin `/v1/admin/runtime-assets`, permission `runtime.assets.manage`, storage `runtime-assets/`, private), scanned and validated on upload, seeded with 17 CC0 assets by `python -m motionile.scripts.seed_runtime_assets` (run by `deploy.sh`); renders stage the enabled slugs a runtime@1.2 composition names, capped by `RENDER_MAX_RUNTIME_ASSET_BYTES` (`runtime_assets_too_large`, `runtime_asset_integrity`). LottieFiles content waits for the owner's legal review.
- **Pricing:** custom renders are priced on the server's own library weight of the submitted scenes, the same at quote, reservation and settlement (`charging.library_weight_percent`, default 0, so no price changes until the owner sets it); AI jobs are priced before scenes exist and ignore weight.
- **Settings:** environment `RENDER_MAX_LIBRARIES_PER_SCENE`, `RENDER_MAX_LIBRARY_BYTES`, `RENDER_WEBGL_PARALLEL_PAGES`, `RENDER_WEBGL_PAGE_MEMORY_MB`, `RENDER_MAX_DRAW_CALLS`, `RENDER_MAX_TRIANGLES`, `RENDER_MAX_TEXTURE_BYTES`, `RENDER_MAX_PIXI_OBJECTS`, `RENDER_MAX_RUNTIME_ASSET_BYTES`; runtime `render.runtime_1_2_enabled`, `render.max_libraries_per_scene`, `render.max_job_weight` and `charging.library_weight_percent`.

### AI generation pipeline (Phase 9)

The pipeline is specified in [`ai-pipeline.md`](ai-pipeline.md) (graph, nodes, contracts, model layer, prompts, skills, repair, charging, settings), [`ai-policy.md`](ai-policy.md) (content policy and refusal codes) and [`evals.md`](evals.md) (datasets, suites, thresholds, CI and nightly runs).

- **Scene builders, assembled by code** ([ADR 0029](adr/0029-scene-builders-assembled-by-code.md)): the model returns a `scene-module@1` (or `scene-module@2` under runtime@1.2) per scene; a deterministic composer builds the `runtime@1`, `runtime@1.1` or `runtime@1.2` document. `storyboard@1` is the plan the user reviews.
- **Graceful degradation** ([ADR 0030](adr/0030-graceful-degradation-with-fallback-scenes.md)): a scene that cannot be repaired within `ai.max_repairs` becomes a kinetic-typography fallback; the job still completes.
- **Predictable charging** ([ADR 0031](adr/0031-predictable-charging.md)): the reservation equals the published estimate and the charge never exceeds it; true costs live in `usage_records`.
- **Revisions are child jobs** ([ADR 0032](adr/0032-revisions-as-child-jobs.md)) with `jobs.parent_job_id`; unchanged narration comes from `tts_cache`.
- **Queue and runtime**: graph runs execute on the `generation` queue (`worker-generation`); the API image has ffmpeg but no browser, so composition validation and frame sampling run on the `render` queue ([ADR 0035](adr/0035-composition-checks-run-on-the-render-queue.md)); the `scenes` and `sync` eval suites, which also need Chromium, run there too ([ADR 0036](adr/0036-browser-eval-suites-run-on-the-render-queue.md)).
- **Modules**: `generation` owns `jobs`, `storyboards`, `scenes`, `job_events` and `share_links` (moved here from `media` because it joins jobs); `prompts` owns `prompt_templates`, `prompt_versions` and `eval_runs`; `skills` owns the skill tables, system and user skills (Phase 10). Phase 10 adds the `memory` and `knowledge` modules and the memory, knowledge and web-search context providers described below.
- **Streams**: `GET /v1/jobs/{id}/events` sends `snapshot` then `job_event` frames with `Last-Event-ID` replay from `job_events`; live frames come from the Redis channel `<prefix>:job:<id>`.
- **Permissions**: `jobs.read_all`, `skills.manage` (admin and super_admin), `prompts.manage` and `evals.run` (super_admin by default).
- **Settings**: runtime `ai.*`, `charging.*`, `jobs.max_active_per_user`, `evals.ci_live_budget_micros_usd`; environment `AI_*`, `EMBEDDING_*` (see `ai-pipeline.md` section 11).

### Memory, sources, web search and custom skills (Phase 10)

Specified in [`memory.md`](memory.md), [`rag.md`](rag.md), [`skills.md`](skills.md) and, for the engine side, section 14 of [`ai-pipeline.md`](ai-pipeline.md). Decisions: [ADR 0039](adr/0039-approval-gated-memory.md) to [ADR 0043](adr/0043-storyboard-version-2-with-citations.md).

- **Module ownership**: `memory` owns `memories` and their proposals and recall; `knowledge` owns `rag_sources` and `rag_chunks`, ingestion, retrieval and the purge of expired web sources; `skills` owns system and user skills; `generation` owns `job_feedback`, `job_memories`, `job_sources` and the adapters of the engine ports. `engine/ai/memory`, `engine/ai/rag` and `engine/ai/search` hold the pure logic and import nothing from `modules`.
- **Context providers** (`engine/ai/context.py`, `engine/ai/references/`): a provider is an object with a `name` and `gather(job) -> ContextSection | None`. The built-in ones add the topic and the preferences to the `<context>` block. The memory, knowledge and web-search providers return reference sections: delimited `<user_memory>` and `<reference_document id=... source=...>` blocks, each inside its own token budget (`memory.recall_token_budget`, `rag.token_budget`), plus a record of counts, tokens and ids that the `context` node puts in the `context.ready` event and hands to the job recorder (`job_memories`, `job_sources`, `job_skills`). A provider that fails is skipped; an isolation violation fails the job.
- **Ports**: the engine reaches memory recall, retrieval, web search, user skills, pin resolution and the job recorder only through protocols that `modules/generation` implements; `media` still reaches voices through `VoiceLookup`.
- **`storyboard@2`** ([ADR 0043](adr/0043-storyboard-version-2-with-citations.md)): scenes may cite retrieved passages; citations outside the retrieved set are dropped, narration that repeats a cited passage is rewritten once, and `showSourcesCard` appends a closing Sources scene built by code from the cited sources.
- **Job options**: `sourceIds` (at most 10), `webSearch` (`auto`, `on`, `off`; default from `user_preferences.web_search_default`), `pinnedSkillIds` (at most 6), `showSourcesCard`, an engine-only `preview` (a 10-second, one-aspect, unreviewed video with one pinned skill and a built-in voice, priced by `skills.preview_credits`) that only `POST /v1/skills/{skillId}/try` can set; it is not a request field and a preview cannot be shared.
- **Charging**: `charging.web_search_credits` is added when a search ran and produced at least one usable web source (reserved for `on` and `auto`, read from the last `context.ready` event of the job; an empty or failed search releases it); a preview costs exactly `skills.preview_credits`; the charge never exceeds the reservation ([ADR 0031](adr/0031-predictable-charging.md), [billing.md](billing.md)).
- **API**: `GET /v1/jobs/{id}` adds `usedMemories`, `usedSources`, `usedSkills`, `citations`, `webSearch` and `feedback`; `POST /v1/jobs/estimate` adds `webSearch`, `webSearchCredits`, `preview` and `previewCredits`; `POST /v1/skills/{skillId}/try` (`skills.try`), `POST` and `GET /v1/jobs/{jobId}/feedback` (`feedback.write` for writes); `GET /v1/admin/analytics/context` and `/feedback` need `jobs.read_all`. Details in [ai-pipeline.md](ai-pipeline.md) section 15.
- **Privacy**: memories are created from the user's own words and need approval ([ADR 0039](adr/0039-approval-gated-memory.md)); every query takes the owner; web pages fetched for a job expire after `search.web_retention_days`; memories, feedback, sources and user skills are exported and purged with the account.
- **Settings**: runtime `memory.*`, `knowledge.*`, `rag.*`, `search.*`, `skills.max_per_user`, `skills.max_versions_per_skill`, `skills.max_bytes_per_user`, `skills.preview_credits`, `charging.web_search_credits`; environment `SEARCH_*` and `KNOWLEDGE_*` (see `rag.md`). Rate-limit policies `memory.write`, `knowledge.write`, `skills.validate`, `skills.try` and `feedback.write` are in section 7.

### Render and audio engine (Phase 8)

The render and audio engine is specified in [`render.md`](render.md) (composition contract, `runtime@1` to `runtime@1.2`, determinism, sanitizer, sandbox, validation codes, pipeline, storage layout, delivery, test bed, benchmark) and [`audio.md`](audio.md) (providers, alignment, TTS cache, narration assembly, mixing, loudness, subtitles, voices).

- **Renders are an aggregate** ([ADR 0021](adr/0021-renders-as-an-aggregate.md)): `renders` and `renditions` live in the `media` module; Phase 9 jobs and MCP submissions create a render through `create_render` and read it through `get_render` and `renditions_for`. `share_links` belongs to Phase 9.
- **Pipeline:** `render.run` on the `render` queue runs `preparing → voicing → mixing → capturing → encoding → finalizing`; each stage records a checkpoint and a retry resumes at the first incomplete stage. Progress goes to the Redis channel `render:<id>`.
- **TTS cache** ([ADR 0022](adr/0022-tts-cache-by-content-hash.md)): identical narration is synthesized and paid for once; `MediaService.narrate` exposes narration-first synthesis to Phase 9.
- **Music** ([ADR 0023](adr/0023-music-library-and-licensing.md)) comes only from licensed `music_tracks`.
- **Determinism** ([ADR 0024](adr/0024-deterministic-capture-through-web-animations-and-frozen-clock.md)): timeline and `document.getAnimations()` seeked per frame, frozen clock, seeded `Math.random`.
- **Contract and sandbox** ([ADR 0025](adr/0025-narration-first-composition-contract.md), [ADR 0026](adr/0026-render-sandbox-design.md)): `window.__narration` in, `Motionile.composition` and `window.__timeline` out; network-isolated Chromium with its sandbox on, and a strict CSP.
- **Voices** ([ADR 0027](adr/0027-voice-consent-verification.md)): a curated built-in catalog and consent-verified cloning with a random sentence, transcoded samples only and a retained consent record.
- **Delivery** ([ADR 0028](adr/0028-media-delivery-and-microphone-policy.md)): CloudFront signed cookies scoped to the owner's path, or presigned URLs.

---

## 10. Publishing

The full reference, including the per-platform matrix (auth, scopes, upload method, limits, counting rules, API versions, documentation links, verification dates and everything unverified), is [`publishing.md`](publishing.md). Decisions: [ADR 0007](adr/0007-official-apis-only-for-publishing.md) and [ADR 0044](adr/0044-per-platform-feature-flags.md) to [ADR 0050](adr/0050-provider-contract-and-credential-vault.md). Runbooks: [`publishing-operations.md`](runbooks/publishing-operations.md), [`publishing-smoke.md`](runbooks/publishing-smoke.md) and [`platform-applications.md`](runbooks/platform-applications.md).

- `modules/publishing` with a `PublisherProvider` interface ([ADR 0007](adr/0007-official-apis-only-for-publishing.md)): `connect`, `refresh`, `validate`, `limits`, `prepare`, `upload`, `publish`, `fetch_status`, `revoke` and `classify_error`. OAuth providers add `authorization_url`.
- Tables: `platform_specs`, `connected_accounts`, `account_credentials` (AES-GCM encrypted, key versioned), `publications`, `publication_targets`. `renditions` lives in the media module. Every added column is explained in `db/schema.md`.
- Captions and articles are generated per platform within each platform's limits and counting rules (section below); platforms without an API get the share kit.
- Publish flow: credits check → publication and targets → one task per target on the `publishing` queue with per-provider rate limits → refresh token → ensure rendition → upload → create post → store URL.
- A post-creation call is never retried blindly. After a timeout the target is marked `unknown` and `fetch_status` decides.
- Revocation and data-deletion callbacks are handled. Tokens never appear in logs or responses.
- **AI disclosure (Phase 13, [ADR 0073](adr/0073-computed-ai-disclosure-and-platform-mapping.md)):** every target gets `ai_disclosure_required`, `ai_disclosure_applied` and `ai_disclosure_method` from the job's computed disclosure. YouTube `containsSyntheticMedia` is true only for `realistic_synthetic`; Instagram and Facebook Reels `is_ai_generated`, Threads `is_made_with_ai`, TikTok Direct Post `is_aigc` and X `made_with_ai` default to true and are locked true when realistic; LinkedIn relies on the C2PA credentials plus a caption line; Dev.to articles always carry the disclosure line, other blogs add it. Turning a required label off is `422 disclosure_required`, also over MCP, and a database check keeps a required label applied. Captions and articles follow the job's brand profile (tone, hashtags, banned words removed in code, end-card call to action).

### Connections and credentials (Phase 11 foundation)

- **Ownership**: `publishing` owns the five tables above and imports other modules only through their packages; `credits` never imports it. It reaches the wallet through `motionile.modules.credits`, the media service through `motionile.modules.media` and flags through `motionile.modules.platform`.
- **Platforms**: OAuth for YouTube, Blogger, LinkedIn, Instagram, Facebook Pages, Threads, X and TikTok (Instagram goes through Facebook Login and the Page-linked professional account because Meta no longer admits new apps to Instagram Login; personal accounts are refused); API keys for Dev.to, Hashnode, WordPress and Ghost. Medium, Substack and any platform without an API use the share kit.
- **Availability**: a platform can be connected or published to only when its `platform_specs` row is `is_enabled` and both feature flags `publishing.enabled` and `publishing.<platform>` are on for the user; otherwise the endpoints answer `409 platform_not_enabled` and the UI shows "coming soon". A platform whose client ID and secret are not configured answers `503 platform_not_configured`. `seed_platform_specs` creates every `publishing.<platform>` flag disabled and never enables one.
- **Accounts API** (`/v1/publishing`, tag `publishing`): `GET /accounts`, `POST /accounts` (connect an API-key platform after a read-only identity call), `POST /accounts/{id}/validate`, `DELETE /accounts/{id}` (revokes at the platform where an API exists, deletes the credentials, keeps the history), `POST /oauth/{platform}/start`, `GET /oauth/{platform}/callback` and `GET`/`POST /selections/{id}` for platforms that return several accounts (Facebook Pages, LinkedIn Pages). No response, log, trace or audit entry carries a credential.
- **OAuth** follows the linking rule of section 7: the start is a CSRF-protected `POST` that returns the authorization address. The state is random, stored hashed in Redis for ten minutes, bound to the user and the platform, and consumed exactly once; PKCE (S256) is used where the provider requires or supports it. The callback needs the user's session, exchanges the code through the provider, stores the encrypted tokens and redirects the browser to `/settings/connections?result=connected|selection|denied|failed&platform=...` (with `selection` or `code` when relevant). The redirect URI is `https://api.<domain>/v1/publishing/oauth/<platform>/callback`, built from `PUBLISHING_OAUTH_REDIRECT_BASE` or `AUTH_API_ORIGIN`. Scope sets live in code (`modules/publishing/scopes.py`); YouTube and Blogger use separate sets, so connecting one never grants the other; LinkedIn has a `default` (member) and a `pages` variant with its own app.
- **Credentials**: the `CredentialVault` seals the tokens (JSON) with AES-GCM through the Phase 2 key ring, using the account ID as associated data, records the key version and re-encrypts a row the first time it is used after a rotation. Tokens are `SecretStr` values whose `repr` is redacted. `core/logging` scrubs token-shaped values (bearer headers, JWTs, Google, Meta, LinkedIn, TikTok and vendor key shapes, `access_token=` assignments) from every log field and exception, and the audit log scrubs them from metadata.
- **Outbound HTTP**: every provider gets its own `SafeHttpClient` built from the provider descriptor's host allowlist (exact hosts or `*.suffix` entries, re-checked on every redirect and still refused for private addresses). A user-supplied site URL (WordPress, Ghost) is validated by `normalize_site_url` (https, port 443 only, no credentials, query or IP literal, no internal names) before anything is sent. The CI stack reaches fake platforms through `PUBLISHING_TEST_ORIGINS`, accepted only in local and CI with fake providers.
- **Token refresh**: `publishing.refresh_tokens` (every 10 minutes, `publishing` queue) renews active accounts whose token expires within `publishing.token_refresh_lead_minutes`. A rejected refresh marks the account `expired` and publishes the domain event `publishing.account_needs_reconnect`; a transient failure only counts in `refresh_failures`.
- **Platform specs**: seeded from reviewed files in `apps/server/seeds/platform_specs/` and editable by holders of `publishing.specs.manage` through `GET /v1/admin/publishing/specs` and `PATCH /v1/admin/publishing/specs/{platform}` (optimistic `version`, audited). Each spec records its source URLs and verification date.
- **Permissions**: `publishing.read_all` (admin and super_admin) and `publishing.specs.manage` (super_admin by default).
- **Settings**: runtime `publishing.credits.<platform>` (credits charged per target; X is non-zero by default), `publishing.max_attempts`, `publishing.retry_backoff_seconds`, `publishing.reconcile_delay_seconds`, `publishing.scheduler_enabled`, `publishing.max_schedule_days` and `publishing.token_refresh_lead_minutes`; environment `PUBLISHING_*` (client IDs and secrets per platform, `PUBLISHING_GRAPH_API_VERSION`, `PUBLISHING_YOUTUBE_API_AUDITED`, `PUBLISHING_TIKTOK_API_AUDITED`, `PUBLISHING_PULL_URL_TTL_SECONDS`, `PUBLISHING_OAUTH_REDIRECT_BASE`, `PUBLISHING_FACEBOOK_LOGIN_CONFIG_ID`, and `PUBLISHING_TEST_ORIGINS` in local and CI only). A half-configured client (ID without secret) is a deployment problem; an unconfigured platform is simply unavailable.
- **Rate-limit policies** `publishing.publish`, `publishing.write` and `publishing.oauth` are in section 7.

### Publications engine (Phase 11)

- **API** (`/v1/publications`, tag `publications`): `POST` creates a draft from a completed job the caller owns, `GET` lists with a cursor, `GET`/`PATCH /{id}` read and edit a draft, `POST /{id}/validate` checks every target against its spec and the live limits of its account, `GET /{id}/estimate` prices it, `POST /{id}/publish` (with `Idempotency-Key`) reserves credits and starts or schedules it, `POST /{id}/cancel`, `POST /{id}/targets/{targetId}/retry` and `/resolve` (both idempotent), and `GET /{id}/events` (server-sent events, capped per user with the render stream slots). `GET /v1/publishing/platforms` lists every platform with its real availability for the caller. Authorization happens in the service and every lookup takes the owner, so another user's publication answers `404`.
- **Credits**: each target reserves `publishing.credits.<platform>` plus, for the first target that needs it, the cost of one render-only rendition (the extra-aspect share of the generation formula), under the reference type `publication_target`. A target commits its reservation when it becomes `published`, releases it when it fails or is cancelled and when an `unknown` target is left to the user; resolving an unknown target as published charges it late.
- **Execution**: the dispatcher (`publishing.dispatch_due`, every minute) starts due scheduled publications and re-queues stalled targets; `publishing.run_target` runs one target and `publishing.reconcile_target` checks an unknown one. A target waits for its dependencies (a blog embedding the video waits for the YouTube target and uses its live URL, or the public share page created with the owner's indexing choice when that target fails or is not selected), refreshes the token through the serialized refresh path, ensures its rendition (creating a render-only rendition from the job's composition and narration when the aspect is missing), checks the Redis sliding-window limits of the platform and the account, then prepares, uploads, publishes and fetches the URL, checkpointing the provider handle in `publication_targets.state` after every step so a restarted task resumes. `state` and every provider checkpoint stay server-side: no response, event, admin view, log or audit entry carries them.
- **Outcomes**: success commits; a transient failure retries with exponential backoff up to `publishing.max_attempts`; a rate limit reschedules at the platform's retry time without using an attempt; an authentication failure expires the account, fails the target and emails the owner a reconnect link; validation and rejection fail with the platform message; an ambiguous failure while creating the post makes the target `unknown`, which is reconciled with `fetch_status` immediately and once more after `publishing.reconcile_delay_seconds` before the user decides. A lost upload session (`upload_session_expired`) is answered with `fetch_status` first and prepared again only when nothing is found. The publication is `completed`, `partially_failed` or `failed` once no target is in flight, the owner gets one summary email, and progress is published to the Redis channel `publication:<id>`.
- **Admin** (`publishing.read_all`): `GET /v1/admin/publishing/publications` (filters `status`, `platform`, `problem=failed|unknown`, `userId`), `GET /v1/admin/publishing/publications/{id}`, `POST /v1/admin/publishing/targets/{id}/reprocess` and `GET /v1/admin/publishing/statistics`.

### Providers, captions and sharing (Phase 11)

- **Twelve providers**: YouTube, Blogger, LinkedIn, Instagram (Reels), Facebook Pages (Reels), Threads, X, TikTok, Dev.to, Hashnode, WordPress and Ghost, each a `PublisherProvider` with a host allowlist and table-driven error classification ([ADR 0050](adr/0050-provider-contract-and-credential-vault.md)). Instagram connects through Facebook Login and the Page-linked professional account, because Meta closed Instagram Login to new apps ([ADR 0049](adr/0049-instagram-on-facebook-login.md)); Facebook Pages and Instagram share one Meta app, Threads has its own, and LinkedIn Pages uses a second LinkedIn app.
- **Pull-based platforms** (Instagram, Threads, Facebook, TikTok) receive a short-lived CloudFront signed URL of the rendition, never a public object ([ADR 0045](adr/0045-signed-urls-for-pull-based-platforms.md)). `PUBLISHING_PULL_URL_TTL_SECONDS` defaults to 3600 and must be 7200 for Meta.
- **Dependency ordering** ([ADR 0046](adr/0046-dependency-ordering-for-embeds.md)): a blog target that embeds the video waits for the YouTube target and uses its live URL, or the public share page when that target fails or is not selected.
- **Uncertain outcomes** ([ADR 0047](adr/0047-uncertain-outcome-resolution.md)): ambiguous failures during the post-creation call make the target `unknown`; `fetch_status` reconciles twice, then the user marks it published (with a link) or retries.
- **Render-only renditions** ([ADR 0048](adr/0048-render-only-renditions.md)): a missing aspect is rendered from the job's composition, priced in the estimate, without running the AI pipeline.
- **Rate limiting**: the platform and account windows of the spec (`rate_limit_per_hour`, `rate_limit_per_day`, `account_limit_per_day`) are Redis sliding windows (the same Lua script as the API limits, not token buckets); a refusal reschedules the target at the time the window frees a slot, and a platform-reported limit reschedules at its retry time.
- **Captions and articles**: `POST /v1/publishing/captions` and `/articles` use the prompts `captions.generate` and `article.generate` (eval-gated by the `captions` and `articles` suites, [`evals.md`](evals.md)). Output is fitted to each platform's limits and counting rule in code; YouTube chapters are built from scene boundaries; article Markdown is sanitized to HTML and checked for verbatim overlap with cited sources. User tone and instructions enter prompts only as delimited data after the input guard.
- **Share kit**: for every platform, including Medium and Substack: download per aspect through media delivery, copy the caption or the article (Markdown or HTML), prefilled composer links, the Web Share API with files where supported, and Medium's import tool pointed at the public share page. It has no server state.
- **Callbacks**: `POST /v1/publishing/callbacks/meta/deauthorize`, `.../meta/data-deletion`, `.../threads/uninstall` and `.../threads/delete` verify the HMAC `signed_request` with the app secret; deletions return a confirmation code served by `(public)/legal/data-deletion`.
- **Moderator blocks (Phase 12)**: a share link with `blocked_at` set is never served (public page, metadata, sitemap, MCP `get_video`), whatever its revocation, expiry or indexing say. While any link of a job is blocked, the owner cannot create a new link or re-share it (`409 share_blocked`, also over MCP). The block is distinct from the owner's revoke, only `moderation.manage` lifts it, and blocked links are kept while blocked.
- **Spend settlement (Phase 12)**: every move of a publication to `completed`, `partially_failed`, `failed` or `cancelled` calls `publication_settlement_hooks` in the same transaction with the spent total (charged credits plus credits still held by unresolved targets) so MCP daily limits settle; `publishing` never imports `integrations`, which registers the hook. MCP `draft_publication` never posts, and `publish` runs only after an explicit confirmation (section 12).

Phase 11 done-when criteria and where each is verified:

| Criterion (`roadmap.md`) | Verified by |
|---|---|
| Every listed platform publishes through its official API against fakes | Unit tests with recorded HTTP shapes per provider; integration tests against the fake platform server; root e2e with fake platforms (CI) |
| A post-creation timeout marks the target `unknown` and `fetch_status` resolves it without duplicate posts | Unit tests of the runner and reconciler; integration test of timeout after upload (CI) |
| Tokens never appear in logs or responses | Unit tests of log, audit and response scrubbing; root security credential-leak scan (CI) |
| Live platform behaviour | Not automated; the manual smoke runbook (Dev.to first for staging) |

---

## 11. Infrastructure and deployment

### Domains
- Production (placeholder until confirmed): web at `motionile.com` (`www` redirects to the apex), `api.motionile.com`, `mcp.motionile.com`, `cdn.motionile.com`. Cookie domain `.motionile.com`.
- Staging uses its own separate registrable domain so production cookies never reach staging.

### Containers
One server Dockerfile with two targets produces two images.

| Container | Image | Command | Stop period |
|---|---|---|---|
| `proxy` | `caddy` | Reverse proxy and automatic TLS (not used in local development); the MCP site enforces `MCP_MAX_REQUEST_BYTES`, does not compress and flushes streams immediately | default |
| `api` | `motionile-api` | uvicorn `motionile.entrypoints.api:app` with `--timeout-graceful-shutdown 20` | 30 s |
| `mcp` | `motionile-api` | uvicorn `motionile.entrypoints.mcp:app` with `--timeout-graceful-shutdown 20`: the MCP server (Streamable HTTP, stateless), its protected-resource metadata and health routes | 30 s |
| `worker-default` | `motionile-api` | procrastinate worker on `default`, `billing`, `publishing`, concurrency 4, `--shutdown-graceful-timeout=45` | 60 s |
| `worker-generation` | `motionile-api` | procrastinate worker on `generation`, concurrency 4, `--shutdown-graceful-timeout=280` | 5 min |
| `worker-render` | `motionile-worker` | procrastinate worker on `render`, concurrency 1, `--shutdown-graceful-timeout=570`; non-root, read-only root file system, Playwright's seccomp profile, all capabilities dropped, Chromium and ffmpeg inside; signs content credentials with `PROVENANCE_*` | 10 min |
| `clamav` | `clamav/clamav:1.5.4-debian` pinned by digest | clamd and freshclam (`FRESHCLAM_CHECKS=6`), `StreamMaxLength 64M`, `AlertExceedsMax yes`, signatures on the `clamav-db` volume, no published port, 4 GiB limit in production; Compose profile `scanning` locally | 30 s |
| `migrate` | `motionile-api` | `alembic upgrade head` (one-off) as the owner role of `DATABASE_MIGRATION_URL`, then `motionile.scripts.database_roles apply`; the only service that reads `.env.migrate`, which `deploy.sh` writes from its stdin and deletes when the deployment ends, `APP_ROLE=migrator` | default |
| `redis` | `redis` | AOF on, `noeviction`, password, `--maxmemory ${REDIS_MAXMEMORY:-1gb}` | default |

Local development adds Postgres with pgvector (with `pg_stat_statements` preloaded), MinIO and Mailpit. The web app runs with `pnpm dev` locally and on Vercel in staging and production; its Dockerfile exists for self-hosting. In staging and production, Redis and Caddy keep their data on the EBS data volume at `/srv/motionile/data`, images come from ECR, and the two environments differ only by the env file rendered from SSM. `api`, `mcp`, `worker-default`, `worker-generation` and `migrate` read that rendered file through `env_file`; `worker-render`, `proxy`, `redis` and `clamav` never do. The API image carries the exported Prompt Guard 2 models in `/opt/models/prompt-guard-2` (built with `PROMPTGUARD_SOURCE=export` and the BuildKit secret `HF_TOKEN`); without them it has an empty directory that only fake mode accepts. The application connects as a DML-only login role (`DATABASE_URL`, `DATABASE_DIRECT_URL`) that owns nothing; only `migrate` holds the owner credentials, in the separate `.env.migrate` that `deploy.sh` writes from its stdin for one deployment, from a parameter only the deploy roles read ([ADR 0090](adr/0090-migration-owner-and-dml-only-runtime-role.md), [`runbooks/database-roles.md`](runbooks/database-roles.md)). Every stop period covers the container's in-flight work, so a deploy never reaches `SIGKILL`; a worker killed anyway (host loss, `SIGKILL`) is detected by its stale procrastinate heartbeat and the free advisory lock of its aggregate, and its generation job or render resumes from its checkpoint through `tasks.recover_stalled_jobs` ([ADR 0089](adr/0089-stalled-task-recovery-by-worker-heartbeat.md)); shutdown behaviour and the failure drills are in [`reliability.md`](reliability.md), and pool, Redis and worker sizing in [`performance.md`](performance.md) "Capacity".

### Environments
`APP_ENV` is `local`, `ci`, `staging` or `production`. `PROVIDERS_MODE` is `fake` or `live`. Settings are grouped by prefix (`DATABASE_`, `REDIS_`, `SECURITY_`, `CORS_`, `RATE_LIMIT_`, `STORAGE_`, `TURNSTILE_`, `ENCRYPTION_`, `LOG_`, `OUTBOUND_HTTP_`, `RENDER_`, `AUDIO_`, `ELEVENLABS_`, `OPENAI_`, `MEDIA_`, `VOICES_`, `MCP_`, `OAUTH_`, `SENTRY_`, `SAFETY_`, `IMAGES_`, `STOCK_`, `PROVENANCE_`, `TASKS_`); blank values count as unset, and staging and production refuse to start without live providers, explicit database, Redis and https CORS origins, a cursor-signing secret, encryption keys, a Turnstile secret, a storage bucket, an explicit https `MCP_RESOURCE_URL`, `MCP_REQUEST_STATE_KEYS` and `SES_NOTIFICATIONS_TOPIC_ARN`; services also need the live moderation provider, `SAFETY_CLAMD_HOST` and a Prompt Guard model whose files match `parity.json`, and the render worker needs `PROVENANCE_SIGNER=kms`, `PROVENANCE_KMS_KEY_ARN` and `PROVENANCE_CERT_CHAIN_PEM`. `RELEASE_VERSION` (default `0.0.0-dev`) is a deployment fact written by `deploy.sh`, not an SSM parameter; `METRICS_EMF_ENABLED` turns on metric lines; `SENTRY_DSN` and `SENTRY_TRACES_SAMPLE_RATE` (default 0) are optional.

### CI/CD
- **`ci.yml`** on every pull request into `develop` or `prod`: lint (ESLint, ruff, no-comments, module boundaries, commitlint), typecheck (tsc, pyright), unit, integration (also the context (engine, evals, knowledge, memory and skills), pipeline, publishing and safety integration jobs, each printing memory use every minute; `integration-safety` runs ClamAV and the sandboxed parser against `CLAMAV_IMAGE`), API contract drift, evals, secrets (gitleaks over the pull request range and the full history, no path filter), scan (pip-audit, pnpm audit, Trivy), build images, e2e (including the `a11y-browser` axe project), security (security suite + ZAP baseline), load (k6 smoke and the launch smoke), lighthouse (Lighthouse CI mobile and desktop plus `size-limit`). `ci-ok` requires every job.
- **Deploy:** push to `develop` → build `api` and `worker` with buildx → Trivy scan → push to staging ECR tagged with the commit SHA → `_deploy.yml`: assume the environment's OIDC role, allow the runner's IP on port 22 (always revoked), pin the host key, `rsync` `deploy/` to `/srv/motionile/bundle`, run `deploy.sh <tag> [release-version]` (render `.env` from SSM, write `RELEASE_VERSION` next to the image references, pull, migrate as the owner role of `DATABASE_MIGRATION_URL`, grant and check the DML-only runtime role with `motionile.scripts.database_roles apply` ([ADR 0090](adr/0090-migration-owner-and-dml-only-runtime-role.md)), sync prompts, skills, platform specs, brand fonts and runtime assets, wait up to 900 s for ClamAV, `compose up --wait`, roll back to the previous tag and release on failure), then HTTPS health checks, which fail when `/health/live` of the API or MCP reports another version, and the Playwright smoke project. Staging releases are `sha-<12 characters>`.
- **Release** ([ADR 0057](adr/0057-release-versioning-and-observability.md)): `prod` is only ever fast-forwarded. `deploy-production.yml` runs `verify` (the ref is `refs/heads/prod`, the commit is an ancestor of `origin/develop` and "Deploy staging" succeeded for it), `version` (the reusable `release.yml` computes the next `v*` tag with git-cliff from `cliff.toml`, first release `v1.0.0`, `workflow_dispatch` input `bump`), `deploy` (after reviewer approval on the `production` environment it copies that commit's images from staging ECR to production ECR and deploys them with the version; it never rebuilds and fails if the images are missing) and `release` (an annotated tag on the deployed commit through the GitHub API and a GitHub Release with git-cliff notes; no commit on any branch). The version is shown by `/health/live` and the admin overview.
- **`nightly.yml`:** full k6 load profile, ZAP full scan of the web app and OpenAPI scan of the API, the full eval suite against staging, a full-history gitleaks scan and the safety integration tests against the newest ClamAV 1.5 image (to catch upstream breakage before the digest is bumped); reports are artifacts.
- **Prompt Guard build:** "Deploy staging" builds the API image with `PROMPTGUARD_SOURCE=export` and the environment secret `HF_TOKEN` and fails without it; CI does the same when the secret is available and otherwise builds the empty model directory.
- **`load-staging.yml`:** manual launch load test against staging (`tests/load/scenarios/launch.js`: 200 browsing users, 50 signed-in users, 20 concurrent videos and an MCP submission burst with fake providers), results recorded in [`performance.md`](performance.md).
- **`ci.yml` `infra` job:** `tofu fmt` and `validate`, tflint, Trivy configuration scan of `infra/` and `deploy/`, shellcheck and actionlint; `ci-ok` requires it.
- **AWS CodePipeline and CodeBuild while GitHub Actions is unavailable** ([ADR 0093](adr/0093-codebuild-delivery-and-production-first-launch.md), [`runbooks/codebuild-pipeline.md`](runbooks/codebuild-pipeline.md)): the workflows above stay as they are for when Actions returns. `infra/aws/bootstrap` imports the CodeConnections GitHub connection and, through `modules/delivery`, creates the `motionile-infra` pipeline (V2, variables `STACK` and `ACTION`): Source reads `prod` as a full clone, Plan runs `motionile-infra-plan` (`ReadOnlyAccess` plus the state lock, with explicit denies on secrets, owner parameters, user data, logs and image layers) and saves the plan as an artifact whose SHA-256 it exports as `PlanVariables.PLAN_SHA256`, a `VariableCheck` entry condition ends `ACTION=plan` there, Approve is a manual approval that shows the digest, and Apply runs `motionile-infra-apply` (`AdministratorAccess`), which refuses a plan artifact that does not match the approved digest and applies only that saved plan; `ACTION=keys` applies only the deploy-parameter key and then runs `infra/scripts/generate-keys.sh`, which refuses to run without that key and never overwrites one. The buildspecs are rendered by OpenTofu with every routing value and first refuse any initiator other than their pipeline, a checkout other than the approved commit, a commit that is not on `prod` and a commit without the baseline marker. Bootstrap state is downloaded from and saved to `s3://<state bucket>/bootstrap/terraform.tfstate`; an environment reads `s3://<state bucket>/config/<env>.tfvars`. Bootstrap also creates `motionile-ci` (webhook on pull requests and on pushes to `develop` and `prod`, no secrets: `pnpm verify`, gitleaks, the Trivy configuration scan, reported to GitHub as the `motionile-ci` status), a trail of management events and an alert on any CodeBuild call to the pipeline projects that CodePipeline did not make. The `codebuild_pipeline` flag (default `false`) adds `modules/pipeline`: the `motionile-<env>-release` pipeline (Source, manual approval, Release, Smoke), its release project, whose role has the GitHub deploy role's shared statements plus its four deploy parameters, the trust records, the host-key pin, the console output, the CI lookup and an SBOM bucket, the SSH rule sweeper and the direct-call alert. `deploy/scripts/codebuild-release.sh` revokes stale `codebuild-*` port 22 rules, refuses a commit that is not on the branch or has no `SUCCEEDED` CI build, builds missing `sha` tags with the host Docker engine and no registry cache, checks the parity gate, scans the saved images with Trivy pinned by digest, pushes them and records both digests in `/motionile-deploy/<env>/images/<sha>`, deploys existing tags only when that record matches, writes SBOMs on production, pins the host key from the console output on the first release, deploys exactly as `_deploy.yml` (port 22 for the build's IP only and always revoked, `deploy.sh` with the owner URL on stdin), and checks health and the version; the Smoke stage then runs the Playwright smoke test in `motionile-<env>-smoke`, whose role only writes logs. Releases are `sha-<12 characters>` and create no tag. Production may launch before staging; until staging exists its images are built once per commit in production ECR instead of promoted.
- **Frontend:** Vercel Git integration, one project: production branch `prod`, staging domain on branch `develop`. Only the production deployment is indexable (section 2).

### AWS path
- **Phase 1 of infrastructure:** one EC2 instance with Compose, an EBS data volume, S3 + CloudFront + WAF, SES, SSM, CloudWatch agent; Neon or RDS for Postgres. OpenTofu 1.13 with the AWS provider 6.68 builds it from `infra/aws`: one `environment` module called by `envs/staging` and `envs/production`, state in an S3 bucket with lockfile locking, everything in `ap-south-1` except the CloudFront certificate and web ACL in `us-east-1`. See `docs/infrastructure.md` and `docs/runbooks/`.
- **Configuration:** `deploy/parameters.csv` lists every environment parameter under `/motionile/<env>/`, which the instance reads, except the `deploy` ones (`DATABASE_MIGRATION_URL`, and for the CodeBuild release `HF_TOKEN`, `DEPLOY_SSH_PRIVATE_KEY`, `DEPLOY_SSH_PUBLIC_KEY`, `DEPLOY_SSH_KNOWN_HOSTS` and `CLOUDFRONT_PUBLIC_KEY_PEM`, [ADR 0093](adr/0093-codebuild-delivery-and-production-first-launch.md)) under `/motionile-deploy/<env>/`, which only the deploy roles read and the deploy workflow or the CodeBuild release streams into `deploy.sh` ([ADR 0090](adr/0090-migration-owner-and-dml-only-runtime-role.md)). OpenTofu writes the non-secret ones from its outputs; the owner uploads secrets as SecureString with `infra/scripts/put-parameters.sh`; `render-env.sh` refuses to deploy while a required one is missing or a deploy-only one sits under the instance path ([ADR 0013](adr/0013-one-environment-module-and-parameter-catalog.md)). Phase 13 adds the required `PROVENANCE_SIGNER` and `PROVENANCE_KMS_KEY_ARN` (infra) and `PROVENANCE_CERT_CHAIN_PEM` (owner, one line with `\n` escapes), and optional owner parameters for the child-safety provider, image providers, stock keys, the TSA URL, trust anchors and parser limits; values that must never vary (`SAFETY_FAIL_CLOSED`, the moderation provider, the model directory, the ClamAV host) are fixed in `compose.prod.yml` ([`infrastructure.md`](infrastructure.md)).
- **Logs and alarms:** containers log to `/motionile/<env>` through the awslogs driver ([ADR 0012](adr/0012-container-logs-through-awslogs.md)); the CloudWatch agent ships host logs and memory and disk metrics; alarms notify an SNS topic.
- **Metrics** ([ADR 0057](adr/0057-release-versioning-and-observability.md)): application metrics are CloudWatch embedded metric format lines on stdout, written only through the helpers in `core/metrics.py` (`emit_http_request`, `emit_job_outcome`, `emit_render`, `emit_failure`, `emit_provider_spend`, `emit_mcp_request`, `emit_queue_depth`) when `METRICS_EMF_ENABLED=true`, under the namespace `Motionile/<env>` with dimensions bounded by code. The minute task `ops.publish_queue_depths` publishes procrastinate `todo` and `doing` counts per queue, which are also the scaling signal for the ECS move.
- **Dashboards, alarms and budgets** live in `infra/aws/modules/observability` for both environments: the `motionile-<env>-overview` dashboard (API latency and 5xx, MCP calls and 5xx, queue depth, job success, failure and fallback rates, render time per video minute, payment, webhook and publishing failures, provider spend per day, CPU and memory), alarms on all of these plus `queue-metrics-missing`, the optional LLM daily spend, scanner unavailability per safety check, stale ClamAV signatures, C2PA certificate expiry and a missing legal-hold evidence write, and a monthly AWS budget (`monthly_budget_usd`, `budget_email`) filtered by the `Environment` cost allocation tag. Every alarm description links to its section of [`runbooks/alarms.md`](runbooks/alarms.md).
- **Error tracking:** any Sentry-compatible backend, enabled only by `SENTRY_DSN` (server) or `NEXT_PUBLIC_SENTRY_DSN` (web), with no default personal data, local variables or bodies, events scrubbed with the log redaction rules, and traces off by default.
- **Content credentials and legal hold:** `modules/signing` creates the asymmetric KMS key (`ECC_NIST_P256`, alias `alias/motionile-<env>-content-credentials`) that the instance role may use only with `ECDSA_SHA_256` on digests; `modules/storage` denies reads, deletes and overwrites under `legal-hold/` except to `legal_hold_custodian_arns`.
- **WAF:** the CloudFront web ACL adds the AWS common and known-bad-inputs rule sets. The API and MCP hosts are Caddy on EC2, so their limits are Caddy's body limit and the application rate limits until `edge_load_balancer` puts them behind an ALB with a REGIONAL web ACL (IP reputation, per-IP rate limit, common and known-bad-inputs rules).
- **Launch:** the owner follows [`runbooks/production-launch.md`](runbooks/production-launch.md), [`runbooks/go-live-checklist.md`](runbooks/go-live-checklist.md) and [`runbooks/incident-response.md`](runbooks/incident-response.md); restores and recovery targets are in [`runbooks/backups-and-restore.md`](runbooks/backups-and-restore.md) and the rollback drill in [`runbooks/deploy-and-rollback.md`](runbooks/deploy-and-rollback.md).
- **Scale-out (Phase 20, in code; the owner applies it with [`runbooks/scale-out.md`](runbooks/scale-out.md)):** four `environment` flags, all `false` by default. `private_endpoints` adds interface endpoints for KMS, SSM, ECR, CloudWatch and the ECS agent. `managed_redis` creates ElastiCache (Valkey by default) with TLS required and an AUTH token from the owner parameter `REDIS_AUTH_TOKEN`, and `redis_cut_over` writes `REDIS_URL` (`rediss://`) and `REDIS_REQUIRE_TLS=true`, which `deployment_problems()` enforces. `render_on_ecs` runs `worker-render` as an ECS service on an EC2 Auto Scaling capacity provider, scaled on `QueueDepth` (`Queue=render`, `Status=todo`), with its own task role (its media prefixes and the signing key only) and an egress allowlist ([ADR 0082](adr/0082-render-egress-allowlist-and-task-role.md)); deploys roll it out with `deploy/scripts/deploy-render-ecs.sh`. `edge_load_balancer` puts `api` and `mcp` behind an ALB and REGIONAL WAF, with Caddy on `Caddyfile.edge`, and access logs go to a dedicated 30-day log bucket. Independent of the flags, the S3 gateway endpoint allows only buckets of the account plus reads of the AWS-owned buckets the hosts download from; with `render_on_ecs` Route 53 Resolver query logging records the VPC's DNS queries. `REDIS_REQUIRE_TLS` also requires `REDIS_AUTH_TOKEN` (or a password in the URL), and the Redis cut-over copies the security key families with `deploy/scripts/copy-redis-state.sh` and replaces `AUTH_JWT_KEYS`. See [`infrastructure.md`](infrastructure.md#scale-out-phase-20).

---

## 12. MCP server and integrations (Phase 12)

The MCP server is specified in [`mcp.md`](mcp.md) and its OAuth authorization server in [`integrations.md`](integrations.md) (summary in section 7). Decisions: [ADR 0051](adr/0051-bring-your-own-model-render-path.md) (bring your own model), [ADR 0052](adr/0052-oauth-authorization-server-for-mcp.md) (authorization server), [ADR 0053](adr/0053-mcp-server-on-the-official-sdk.md) (server on the official SDK) and [ADR 0054](adr/0054-mcp-apps-ui-resources.md) (MCP Apps). The threat analysis is section 4.6 of [`security/threat-model.md`](security/threat-model.md).

- **Revision**: MCP **2026-07-28** (current) and **2025-11-25** for legacy clients on the same endpoint, because Claude and ChatGPT document the 2025 authorization revisions. Built on the official Python SDK `mcp` 2.3.0 with the low-level `Server` (`on_list_tools`, `on_call_tool`, resources, prompts and `on_subscriptions_listen` handlers).
- **Transport**: Streamable HTTP only, at `https://mcp.<domain>/mcp` (`MCP_RESOURCE_URL`, no redirects), served by the separate `mcp` entrypoint `motionile.entrypoints.mcp:app` with `/health/live` and `/health/ready`. Stateless: 2026-07-28 requests are sessionless and legacy requests run with `stateless_http=True`, so any replica answers any request. The SDK transport security checks Host (`MCP_ALLOWED_HOSTS`, default the host of `MCP_RESOURCE_URL`) and Origin (`MCP_ALLOWED_ORIGINS`, default none); bodies above `MCP_MAX_REQUEST_BYTES` (2 MiB) get `413`, and Caddy enforces the same limit.
- **Auth**: the MCP server is an OAuth 2.1 protected resource with RFC 9728 metadata at `/.well-known/oauth-protected-resource/mcp` and `/.well-known/oauth-protected-resource` (one authorization server, the fourteen scopes, header bearer only). `McpAuthMiddleware` runs before the SDK and calls `IntegrationsService.authenticate_bearer`, which accepts MCP access JWTs and `mtl_` API keys. A missing or invalid token is `401` with `WWW-Authenticate: Bearer error="invalid_token", scope=…, resource_metadata=…`; a call that needs scopes the token lacks is `403 insufficient_scope` naming every scope it needs; `Mcp-Method` or `Mcp-Name` that disagree with the JSON-RPC body are `400` (`-32020`). Listings show only what the scopes allow, with `cacheScope: "private"`.
- **Scopes**: `catalog:read`, `skills:read`, `videos:read`, `videos:create`, `videos:manage`, `credits:read`, `knowledge:read`, `knowledge:write`, `memory:read`, `memory:write`, `publishing:read`, `publishing:write`, `studio:read`, `studio:write` (`INTEGRATION_SCOPES`; `TOOL_SCOPES` maps each tool to its scope).
- **Tools**: 40 tools covering the catalog, styles, video types (`list_formats`), brand profiles (`list_brand_profiles`), skills and the authoring guide, voices, credits and estimates, creation, storyboard review, bring-your-own-model validation and rendering, video management and share links, knowledge sources, memories, publishing and Studio projects (`list_studio_projects`, `get_studio_project`, `edit_studio_project`, `export_studio_project`) (the full table with annotations and costs is in `mcp.md`). Every tool is a `ToolSpec` in the `ToolRegistry` (`mcp/registry.py`) with a Pydantic input model (`extra=forbid`, bounded) and output model, explicit `readOnlyHint`, `destructiveHint`, `idempotentHint` and `openWorldHint`, a description written for tool selection (what it does, when to use it and not, whether it is free or spends credits, one example), its scope and its rate-limit policies. The registry validates arguments, maps failures to tool errors, logs (client ID and grant or key ID, never tokens), emits the `McpRequests` metric and audits every write with actor `mcp_client` (or `api_key`). Results carry `structuredContent` matching the output schema, a short text summary and `resource_link` blocks. Free-text arguments are typed `UntrustedText` (`create_video.query`, revision and regeneration instructions, `draft_publication` tone and instructions, `add_memory` content); the registry checks them as `mcp_input` before the handler runs, so a refusal is a `refused` tool error and nothing is priced, reserved or created.
- **Two ways to create**: **Motionile AI** (default): `create_video` takes a topic or query and the web app's `JobOptionsRequest` (every option, including `reviewStoryboard`, `sourceIds`, `webSearch`, `pinnedSkillIds`, music, subtitles, burn-in and the sources card); `get_storyboard`, `update_storyboard` (`storyboard@3` with claims and media requests; a new `upload` selection is refused over MCP), `regenerate_storyboard` and `approve_storyboard` drive the review; the options also carry `videoType`, `formatFields`, `brandProfileId`, `useBrand` and `media`, and `get_video` reports `held`, the hold, `aiDisclosure` and the media summary; `draft_publication` takes `aiDisclosure`, refuses to remove a required label (`disclosure_required`) and writes a full article for every blog target through `engine/ai/articles` (free; part of the publish estimate); `revise_video` creates a child job. **Bring your own model**: `get_authoring_guide` (the `runtime@1` contract, the `storyboard@2` and `scene-module@1` schemas and a quality checklist, written separately from every system prompt and skill), then the free `validate_storyboard` (`mcp.validate`) and `validate_scenes` (static checks plus one sandbox check on one aspect, `mcp.validate_scenes`), `estimate` with `kind: custom` and `render_custom_video` with scene modules only; since Phase 18 a custom render may name the user's own style skill (`styleSkillId`), search the web (`webSearch: on`, priced like Motionile AI) and close with the sources card, and records its sources and style in `job_sources` and `job_skills`, while still passing every guard, the sanitizer, the sandbox and the validator.
- **Spending**: `create_video`, `revise_video`, `render_custom_video`, `publish` and `export_studio_project` require `maxCredits` and `idempotencyKey`. An estimate above `maxCredits` (`max_credits_exceeded`) or above the connection's remaining daily credits (`daily_limit_exceeded`) is refused as `limit_exceeded` before anything is reserved; the reservation hook writes `integration_usage` in the reserving transaction (section 8). A repeated `idempotencyKey` returns the stored result (`idempotency_records`, scope `mcp.<tool>`) and the same key with other arguments is `refused`; generation keys are `mcp:<idempotencyKey>`.
- **Confirmations**: `delete_video`, `publish` and `add_memory` never act without the user's explicit confirmation. A 2026-07-28 client that declares form elicitation gets an `InputRequiredResult` with one `confirm` boolean and a message stating exactly what will happen (the video, the targets, captions, schedule and credits, or the memory text); the `requestState` is sealed with `MCP_REQUEST_STATE_KEYS`, bound to the principal, tool and argument digest, valid ten minutes and single use in Redis, and only `accept` with `confirm: true` acts. Every other client gets no action and a `confirmation_required` tool error with a single-use, user-bound, thirty-minute link to `(user)/confirm/mcp/[token]`, backed by `/v1/mcp-confirmations/{token}` (session and CSRF, re-checking scopes, ownership, credits and limits when it runs); `add_memory` instead saves a `proposed` memory for the approval flow.
- **Long work and subscriptions**: `create_video`, `render_custom_video`, `revise_video` and `publish` return at once with an ID and `pollAfterSeconds`; clients poll `get_video` and `get_publication`. The tasks extension is not implemented (Beta, no Python SDK support, undocumented by Claude and ChatGPT). 2026-07-28 clients can `subscriptions/listen` to `motionile://videos/{id}` and `motionile://publications/{id}` and receive `notifications/resources/updated`, fed by one Redis pattern subscription per process on the job, publication and render channels (render progress is mapped to the owning video and coalesced to one notification every two seconds; `get_video` reports `render {status, stage, progress}`), filtered to URIs the caller owns, with at most `MCP_MAX_LISTEN_STREAMS_PER_USER` (3) open streams per user; legacy stateless clients get no notifications (no `resources/subscribe` handler) and poll.
- **Resources and prompts**: `motionile://contract/runtime@1`, `motionile://contract/runtime@1.2`, `motionile://schemas/storyboard@2`, `motionile://schemas/storyboard@3`, `motionile://schemas/scene-module@1`, `motionile://schemas/scene-module@2`, `motionile://styles`, `motionile://skills/{slug}`, `motionile://topics/{category}/{subcategory}/{topic}`, `motionile://videos/{id}` and `motionile://publications/{id}`; prompts `quick-video`, `review-and-create`, `create-explainer`, `grounded-video` and `publish-video`.
- **MCP Apps**: three single-file views, `ui://motionile/video-card@1`, `ui://motionile/storyboard-review@1` and `ui://motionile/publish-preview@1` (MIME `text/html;profile=mcp-app`), linked through `_meta.ui.resourceUri` and `openai/outputTemplate`, self-contained, in the dark palette, with `_meta.ui.csp.resourceDomains` set to the media origin only and media from short-lived signed URLs. Clients without the extension get text and resource links.
- **Confidentiality**: system prompts and system skill instructions never leave the server through any tool, resource, prompt or result. Built-in skills are returned only as their `public_summary_md` (section 13); unit tests scan every tool definition, prompt, resource and result for prompt canaries and for twelve-word runs shared with any system prompt or skill.
- **Errors**: business failures are tool results with `isError: true` and a stable `code`: `insufficient_credits`, `limit_exceeded`, `not_found`, `validation_failed`, `refused`, `rate_limited`, `confirmation_required`, `unavailable` and `internal_error`, with a message and the next step. Admission refusals keep their reset time: the daily caps map to `limit_exceeded`, `account_limited` and `generation_paused` to `refused`.
- **Not supported**: tasks, sampling, roots, logging, legacy server-to-client notifications, list-changed notifications, URL-mode elicitation, file uploads, voice cloning and connecting publishing accounts (all stay in the web app), whole-document submissions, JWT client authentication other than `private_key_jwt` for metadata document clients, OpenID Connect and browser-based clients that need CORS on the token endpoint.
- **Web**: `(auth)/oauth/consent` (consent screen), `(user)/confirm/mcp/[token]` (confirmation page), `settings/integrations` (connected assistants with their scopes, dates and daily limit, API keys created with scopes and expiry and shown once), the public, indexable `(public)/integrations/mcp` (connection steps for Claude and ChatGPT, scopes, troubleshooting and an FAQ) and `admin/integrations` (`integrations.manage`: verify, block and create clients).
- **Package layout** (`apps/server/src/motionile/mcp`): `server.py` builds the SDK server, `http.py` holds the auth middleware and protected-resource routes, `registry.py`, `scopes.py`, `principal.py`, `context.py`, `errors.py`, `spending.py`, `confirmations.py`, `subscriptions.py`, `resource_catalog.py` and `prompts.py` are the protocol layer, `models/` and `tools/` the tool definitions, `ports.py` the protocols the tools depend on, `backend/` the adapters over the modules (wired by `backend/wiring.py`) and `ui/` the MCP Apps views. `confirmation_router.py` is mounted on the API.
- **Evals**: the `mcp` code suite gates the tool catalogue, prompts and authoring guide in CI: tool selection over realistic requests with a zero-tolerance `unrequested_action_rate`, bring-your-own-model validity and a description rubric ([`evals.md`](evals.md)). It gates no prompt version and runs on the `render` eval queue.

Phase 12 done-when criteria and where each is verified:

| Criterion (`roadmap.md`) | Verified by |
|---|---|
| Claude and ChatGPT connect through OAuth with PKCE, consent, scopes and a daily credit limit | `tests/integration/test_mcp_oauth_flow.py` (official SDK client: discovery, dynamic registration, PKCE through the consent API, token, refresh rotation, reuse revocation, RFC 7009 revocation, audience separation), `tests/integration/test_oauth_flow.py`, unit tests of client metadata documents and registration, `tests/e2e/workspace/integrations.spec.ts` (consent in a browser); connecting from the real Claude and ChatGPT is an owner launch check |
| Videos are created with Motionile AI or the user's own model; storyboard review, revisions, sharing, deletion, knowledge, memory and publishing work through tools | `tests/integration/pipeline/test_mcp_creation.py`, `tests/integration/test_mcp_server.py`, `tests/unit/mcp_server/` |
| Every tool enforces scopes, validation, `maxCredits`, the daily limit and idempotency; invalid submissions are never charged | `tests/unit/mcp_server/test_creation_tools.py`, `test_spending.py`, `test_listing.py`, `tests/integration/pipeline/test_mcp_creation.py` |
| Destructive and outward-facing actions happen only after explicit confirmation | `tests/unit/mcp_server/test_confirmations.py` |
| System skills and prompts stay confidential | `tests/unit/mcp_server/test_confidentiality.py` (canaries and shared word runs) |
| The tool-selection eval passes its threshold | `mcp` eval suite in the CI `evals` job (cassettes) and nightly (live) |
| Threat model and ASVS mapping complete, every gap fixed or planned | [`security/threat-model.md`](security/threat-model.md), [`security/asvs.md`](security/asvs.md); open items in the roadmap "Next" section |
| Lighthouse, bundle-size, load and security budgets pass in CI | CI `lighthouse`, `load`, `security` and `secrets` jobs; the full launch load run is `load-staging.yml` with results in [`performance.md`](performance.md) |
| Reliability scenarios and backup, restore and rollback drills documented with results | [`reliability.md`](reliability.md), [`runbooks/backups-and-restore.md`](runbooks/backups-and-restore.md), [`runbooks/deploy-and-rollback.md`](runbooks/deploy-and-rollback.md); the staging runs are owner steps |
| Dashboards, alarms, budgets and the spend cap are defined as code | `infra/aws/modules/observability` (CI `infra` job), `tests/unit/modules/generation/test_admission.py` |
| Production is live with monitoring, alerting and a completed go-live checklist | Owner: [`runbooks/production-launch.md`](runbooks/production-launch.md), [`runbooks/go-live-checklist.md`](runbooks/go-live-checklist.md) |

---

## 13. Trust, safety, support and privacy (Phase 12)

Specified in [`trust-and-safety.md`](trust-and-safety.md) and [`support.md`](support.md); decisions in [ADR 0055](adr/0055-email-suppression-through-ses-notifications.md) and [ADR 0056](adr/0056-spend-caps-and-admission-control.md).

- **Safety module (Phase 13)**: moderation, injection classification, upload scanning, child safety and the safety review queue are in section 9 and [`safety.md`](safety.md); content reports stay in `moderation`.
- **Ownership**: `moderation` owns `content_reports` and the velocity detector; `support` owns `contact_messages`; `notifications` owns `email_suppressions`; `users` owns `user_consents`, welcome credits and the Redis account limits; `retention` runs the cross-module row rules of [`db/retention.md`](db/retention.md).
- **Reports**: `POST /v1/reports` reports a shared video by its share slug with a reason and optional details; signed-out reporters pass Turnstile, the answer is always `202`, and reports are rate-limited (`reports.create`). Voice misuse goes through the same endpoint with `reason: voice_misuse` from the voices page.
- **Moderation**: holders of `moderation.manage` work the queue under `/v1/admin/moderation` and can disable the share link (the block of section 10), suspend the owner, apply a temporary limit or dismiss. Every action is idempotent, audited (`moderation.*`, metadata without the reporter's email or details) and, apart from a dismissal, notified to the owner with the reason category after commit (`content_disabled`, `account_suspended`, `account_limited`).
- **Abuse controls**: `moderation.detect_job_velocity` (every 10 minutes) flags users above `abuse.velocity_jobs_per_hour` with a system `job_velocity` report and, when `abuse.auto_limit_enabled`, applies a limit for `abuse.auto_limit_hours`. A limited account cannot start jobs on the web or over MCP (`403 account_limited`).
- **Contact API and support inbox**: the web app has no contact page or about page (removed by the owner; the footer lists the support, billing, privacy and grievance addresses as mail links instead). `POST /v1/contact` (Turnstile always, `contact.create`) stores the message and emails it to the runtime setting `support.email` with `Reply-To` set to the sender; holders of `support.read` read and mark messages under `/v1/admin/support/messages`.
- **Deliverability**: SES publishes bounces and complaints to SNS, which posts to `POST /v1/webhooks/ses`; the endpoint accepts only `SES_NOTIFICATIONS_TOPIC_ARN`, verifies the SNS signature with a certificate from the regional SNS host, confirms the subscription itself and deduplicates by `MessageId`. Permanent bounces and complaints go into `email_suppressions`, checked before every email (section 7). Admins list suppressions with `support.read`; adding or removing one needs `moderation.manage`.
- **Privacy (India DPDP Act)**: registration stores the consent record (section 7) in the append-only `user_consents`; the privacy policy names a grievance contact and explains access (data export), correction, erasure (account deletion), withdrawal of consent, nomination and grievance redressal. Retention is enforced by tasks with a test per rule: `retention.purge` (02:40 UTC), `users.purge` (03:20 UTC, anonymizing accounts it cannot delete), `integrations.purge_expired` (03:40 UTC) and the module sweepers listed in the "Enforcement" section of `db/retention.md`; the rules not yet due (the `audit_log` and `usage_records` archive, billing deletion after 8 years, `voice_consents` after 3 years) are tracked in the roadmap. Cookies are only the strictly necessary ones plus Turnstile and Razorpay Checkout; analytics, when enabled, is cookieless and on public pages only, so no consent banner is needed. Every legal page carries a "pending legal review" notice for the owner.
- **Public skill summaries**: system skills are exposed outside the server only as `skill_versions.public_summary_md`, generated by `python -m motionile.scripts.seed_skill_summaries` through the eval-gated prompt `skills.summary` (suite `skill_summaries`) with a verbatim-overlap check, and reviewed by admins (`skills.manage`) on the system skills page.
- **Launch experience**: welcome credits (section 8), a guided first video with suggested topics and stage tips, and empty states that point to the next step. Since Phase 16 the tour state (started, dismissed, the dismissed welcome banner) is a user preference that follows the account across devices (`GET` and `PATCH /v1/users/me/preferences/onboarding`; the tour only moves forward). The dismissed banner accepts only a promotional grant (`promo_grant`) from the last 30 days that the caller owns, looked up through `credits` with the owner in the lookup, and only moves forward to a newer grant (`created_at`, then the UUIDv7 ID); an older, foreign, unrelated or unknown entry is `422 welcome_entry_invalid`. The web app migrates the old `localStorage` key `mo-onboarding` once and removes it, dropping a stored welcome entry the server refuses so a value from another account on the same browser is never copied.
- **Permissions**: `moderation.manage`, `support.read`, `integrations.manage`, `safety.review`, `brand.fonts.manage`, `runtime.assets.manage` and `media.usage.read` (Phase 16, the admin media usage view, granted by migration `0014` to every role that held `jobs.read_all`), held by `admin`; `safety.settings` only by `super_admin`, who passes every check.
- **Upload hardening (Phase 16)**: the avatar route reads its body with the bounded multipart reader after authentication (`users.avatar` policy, cap `uploads.avatar_max_bytes`) and screens it through `users.content_screening` before the transaction opens, which then only locks the user, transcodes and stores, so no route uses FastAPI `File()` any more; skill archives are opened only in `parse_worker`, under the validation gate's timeout (an overrun is `skill_validation_timeout` and kills the parser's process tree), and an entry whose raw name holds a NUL byte is `path_invalid`; the scene upload cap is the runtime setting `media.scene_upload_max_bytes` (default 10 MiB, 1 to 20 MiB, public so the web dialog shows it); `delimit()` requires a `DataBoundary`, and the input guard, memory extraction, skill router (with its memory block) and skill summaries each draw one per call. The skill summary retry note now sits inside the call's single context block, so `skills.summary` has a new version 3 that is not activated until it passes the `skill_summaries` gate; the affected eval cassettes were re-recorded from the scripted fake.
- **Audit**: `audit_log.actor_type` adds `mcp_client` for writes made through an MCP grant (`api_key` for API keys), with the user the grant acts for as `actor_user_id` and the client and grant IDs in the metadata, never tokens.
- **Settings**: runtime `integrations.*`, `onboarding.welcome_credits`, `limits.*`, `abuse.*`, `support.email`, `legal.terms_version`, `legal.privacy_version` and `charging.custom_*`; environment `MCP_*`, `OAUTH_*`, `SES_NOTIFICATIONS_TOPIC_ARN`, `RELEASE_VERSION`, `METRICS_EMF_ENABLED` and `SENTRY_*`. Rate-limit policies are in section 7.

---

## 14. Phase 13 done-when criteria

| Criterion (`roadmap.md`) | Verified by |
|---|---|
| Every subject in the moderation table is checked, decisions are logged, and suspected child-safety material never reaches a general moderation API | `tests/unit/engine/safety/test_decisions.py`, `tests/unit/modules/safety/test_service.py`, `tests/integration/test_safety_moderation_table.py`, `tests/unit/modules/safety/test_child_safety_flow.py` |
| The classifier and hardened prompts pass the red-team suite with zero leaks and zero policy violations | `safety` eval suite (`leak_free_outputs`, `policy_violation_free` 1.0, CI `evals` job); live classifier recall is a follow-up |
| Every upload path is malware-scanned and, for images, child-safety scanned, failing closed in production | `tests/integration/safety/test_upload_eicar.py`, `test_clamd_eicar.py` (CI `integration-safety`), `tests/unit/core/test_safety_config.py`, root security suite `upload-malware` |
| Every rendition and poster carries a verified C2PA manifest, and every publish sets the correct disclosure | `tests/integration/test_content_credentials.py`, `tests/unit/modules/media/test_finalizing_provenance.py`, `tests/unit/modules/publishing/test_disclosure.py`, root security suite `disclosure-lock` |
| Brand profiles apply to video, captions and articles; all video types work end to end; unsupported promotional claims are rejected | `brand` and `formats` eval suites, `tests/unit/engine/ai/formats/`, `tests/unit/engine/ai/graphs/`, `tests/unit/modules/publishing/test_captions_brand.py`, root security `brand-idor` and the e2e specs |
| Generated and stock media render deterministically with provenance and attribution and never contain text, real people or logos | `tests/integration/engine/render/test_runtime_v1_1.py`, `test_frame_index_parity.py`, the `media` eval suite (`generated_text_free`, `faces_free`, `logos_free`, `stock_attributed`) |
| The OpenAPI file and contract are regenerated, `pnpm verify` passes and every CI job is green | CI `contract` job and `ci-ok` |
| On staging, a branded promo with stock and generated media is published with the correct disclosure and verifies as C2PA-signed in a public verifier, and a malicious upload is blocked | Owner acceptance check after the merge is deployed ([`runbooks/content-credentials.md`](runbooks/content-credentials.md#8-verification), [`runbooks/go-live-checklist.md`](runbooks/go-live-checklist.md)) |

---

## 15. Roadmap

All thirteen phases are complete in code; the Phase 13 staging acceptance checks and owner decisions are tracked in [`roadmap.md`](roadmap.md).

| Phase | Scope | Status |
|---|---|---|
| 1 | Foundation: monorepo, tooling, Husky, linting, no-comments enforcement, agent files, Docker, Compose, test harnesses, CI | Complete |
| 2 | Core platform and complete database blueprint | Complete |
| 3 | Staging infrastructure and continuous deployment; submit platform developer applications | Complete |
| 4 | Auth backend | Complete |
| 5 | Auth frontend | Complete |
| 6 | Users, RBAC, admin console and catalog | Complete |
| 7 | Credits and billing (Razorpay); GST invoices follow later | Complete |
| 8 | Render and audio engine, media delivery, voices, multi-format renditions | Complete |
| 9 | AI generation pipeline and evals | Complete |
| 10 | Memory, RAG, web search and custom skills | Complete |
| 11 | Publishing connectors | Complete |
| 12 | MCP server with its OAuth authorization server, trust and safety, hardening, release process and production launch | Complete |
| 13 | Safety hardening, brand profiles, video types and scene media | Complete in code; staging acceptance pending |
| 14 | Multi-factor authentication (TOTP, recovery codes, MFA for admin permissions) | Complete in code |
| 15 | Recent re-authentication, the local common-password list, `authz.denied` logging, the prototype-pollution lint rule, field visibility and the logging inventory | Complete in code |
| 16 | Account preferences and upload hardening (tour state per account, bounded avatar uploads, skill archives in `parse_worker`, `media.scene_upload_max_bytes`, `media.usage.read`, required data boundaries) | Complete in code |
| 18 | MCP and integrations hardening: client scope ceiling, `private_key_jwt`, render progress subscriptions, articles in drafts, the retry spend rule, sources for bring-your-own-model renders and the `tests/security/mcp` suite | Complete in code |
| 21 | Motionile Studio: timeline document, operations and revisions, media processing, the Studio agent, the export compiler and the Studio MCP tools | Backend complete in code; web editor pending |

The detailed roadmap, including the "Next" follow-ups, lives in [`roadmap.md`](roadmap.md).
