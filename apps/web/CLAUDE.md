# apps/web

Rules local to the Next.js frontend. The root `AGENTS.md` and `CLAUDE.md` still apply.

## Layout

- `src/app/` uses route groups: `(public)`, `(auth)`, `(user)` and `(super-admin)`. Auth pages are static; user and admin layouts verify the session dynamically. Navigation for every area lives in `src/config/navigation.ts`.
- `src/lib/api/` holds the browser Axios client, `ApiError` and the server-only `serverFetch`; `src/lib/query/` holds the TanStack Query client factories; `src/lib/seo/` holds `buildMetadata()` and the JSON-LD builders.
- `src/components/shared/` holds page header, empty state, spinner, confirm dialog, virtualized data table, cursor pagination and permission gate.
- `src/config/security-headers.ts` builds the CSP and security headers; see ADR 0010 before adding an origin.
- `src/components/ui/` holds shadcn/ui primitives. Add new ones with `pnpm dlx shadcn@latest add <name>` and then remove any comments the generator writes.
- `src/features/<feature>/` follows `api/<feature>.api.ts`, `components/`, `hooks/`, `schemas/<feature>.schema.ts`, `types/<feature>.types.ts`, `query-keys.ts`.
- `src/config/` holds `env-schema.ts` (Zod validation), `env.ts` (validated values) and `site.ts` (brand constants).
- `tests/unit/` holds Vitest and Testing Library tests.

## Commands

Run from the repository root:

| Command                                  | Purpose                                           |
| ---------------------------------------- | ------------------------------------------------- |
| `pnpm --filter @motionile/web dev`       | Dev server on port 3000 (uses `.env.development`) |
| `pnpm --filter @motionile/web build`     | Production build; requires `NEXT_PUBLIC_SITE_URL` |
| `pnpm --filter @motionile/web lint`      | ESLint with the Next.js preset                    |
| `pnpm --filter @motionile/web typecheck` | Route type generation and `tsc`                   |
| `pnpm --filter @motionile/web test:unit` | Vitest with coverage                              |

## Rules

- Style only with Tailwind utilities mapped to the brand tokens (`bg-background`, `bg-surface`, `text-muted-foreground`, `text-subtle-foreground`, `border`, `ring-ring`). Never use raw hex values or arbitrary colors.
- Add a new public environment variable in three places: `src/config/env-schema.ts`, `src/types/env.d.ts` and the root `.env.example`. Reference it as `process.env.NEXT_PUBLIC_*` so Next.js inlines it.
- Export `metadata` from every page through `buildMetadata()` with a unique description and canonical path.
- Normalize every API failure into `ApiError`; components never read Axios errors directly.
- Set `NEXT_PUBLIC_API_URL` in every deployed environment; it defaults to `http://localhost:8000` and feeds both the Axios base URL and `connect-src`. `API_INTERNAL_URL` is optional and server-only.
- The legal pages are drafts pending the owner's legal review; keep the visible draft notice until they are approved.
- Prefer Server Components. Client components are leaves that need state, effects or browser APIs.
- Import the API contract from `@motionile/api-contract`; never hand-write API types.
- Every component test asserts through accessible roles and names, not class names.

## Billing and credits

- `features/billing` and `features/credits` follow the standard feature shape. Money is integer paise; format it only for display with `formatPaise` in `src/lib/utils/format.ts` and show "incl. GST" wherever a price appears. Never hold money as a float.
- Creating an order or subscription sends an `Idempotency-Key` that `useCheckout` generates when the user clicks and reuses for retries of that click. Verification keys are `verify:<razorpayPaymentId>`.
- `lib/razorpay` loads Checkout lazily and once (`load-checkout.ts`). `checkout-launcher.tsx` loads the real checkout with `next/dynamic` and, only when `NEXT_PUBLIC_PROVIDERS_MODE=fake`, the simulated one that calls the API's `/v1/_test/razorpay` routes. The checkout never settles a payment: the success handler verifies, then always navigates to `/billing/status/[orderId]`, which polls the order until the webhook or verification settles it.
- `NEXT_PUBLIC_PROVIDERS_MODE` is `live` unless set. `fake` is rejected unless `NEXT_PUBLIC_SITE_URL` is a local address, so CI can serve a production build with fake providers and a deployed build cannot.
- The pricing page is static: it fetches `GET /v1/billing/products` with the `billing-products` tag and a five-minute revalidate. `/api/revalidate` only accepts `billing-products` and `catalog` tags. A failed fetch while building renders the page without products; a failed revalidation keeps the last good page.
- The Razorpay theme colour comes from `siteConfig.themeColor`. It is the only place a hex value reaches Razorpay.

## Authentication

- Auth API calls use generated writable request schemas so password fields remain present. Challenge UI metadata lives in a per-tab Zustand store; verification tickets remain HttpOnly cookies.
- `lib/auth` owns JWT server verification, guards, safe destinations, refresh coordination and cross-tab events. Mount `SessionKeepalive` once per protected shell.
- `NEXT_PUBLIC_SITE_URL` is the web origin; `NEXT_PUBLIC_API_URL` is the browser API origin. `NEXT_PUBLIC_JWKS_URL` optionally overrides the API JWKS endpoint for server verification. `AUTH_JWT_ISSUER` and `AUTH_JWT_AUDIENCE` must match the API. Never put signing keys in the web environment.
- Set `NEXT_PUBLIC_TURNSTILE_SITE_KEY` explicitly when deployed. Local and CI use Cloudflare's dummy site key.
- Local `AUTH_COOKIE_DOMAIN` is empty. Host-only localhost cookies are shared between ports 3000 and 8000; cookies do not isolate ports. All auth cookies remain Secure, so browser auth uses HTTPS, including the CI reverse proxy at https://localhost:3443.
- OAuth sign-in uses the API GET start URL. Linking uses the CSRF-protected POST start endpoint, then navigates to its validated URL.

## Media and voices

- `features/library` owns playback: `RenderPlayer` (data-aware, takes `renderId`) wraps `VideoPlayer` (presentational, takes `renditions` and `deliveryMode`), which loads through `next/dynamic` in `lazy-video-player.tsx`. Hooks are `useRender`, `useRenditions` and `useMediaSession`; never call the render or media endpoints from components.
- `useMediaSession` shares one TanStack Query across players. In `cloudfront` mode it refreshes the signed cookies about 60 seconds before `expiresAt` while the tab is visible, re-checks when the tab becomes visible again, and adopts a newer session another tab recorded in `localStorage` under a Web Lock. In `presigned` mode it only exposes the mode; `useRenditions` re-fetches the list before the earliest presigned URL expires. `refresh()` forces a renewal and is what the player calls after a playback error.
- `SHARE_INTERNAL_SECRET` is server only (never `NEXT_PUBLIC_`, read in `share.server.api.ts`, not in `env-schema.ts`): `loadSharedVideo` sends it as `X-Motionile-Internal` so the API neither rate-limits nor counts the Vercel server as a visitor, and production throws when it is missing. The browser counts the view once on first `play` through `useRecordShareView`, which posts to `/v1/share/<slug>/views` and ignores failures (ADR 0037).
- `VideoPlayer` sets `crossOrigin="use-credentials"` in `cloudfront` mode and `anonymous` otherwise, never autoplays, keeps the position when the aspect changes, and applies refreshed presigned URLs only while paused or after an error.
- `NEXT_PUBLIC_MEDIA_ORIGIN` is the storage origin for presigned media, posters and admin music previews. Together with `NEXT_PUBLIC_CDN_URL` it feeds `media-src` and `img-src`. Text tracks are covered by `media-src`; do not widen `connect-src` for media. `media-src` also allows `blob:` (and only `media-src`) so the cloning wizard can play back a recording; `tests/unit/security-headers.test.ts` fails if `blob:` appears in any other directive.
- The global `Permissions-Policy` is `microphone=()`. Only `/settings/voices` and its nested paths send `microphone=(self)`, through the second rule in `buildHeaderRules`. Never allow the microphone anywhere else; `tests/unit/security-headers.test.ts` enforces it.
- `features/admin-music` backs `/admin/music` (permission `music.manage`): cursor-paginated table, upload and edit dialogs, confirmed activate and deactivate, and an inline preview from the presigned `previewUrl`. Problem codes map to guidance in `errors.ts`.
- Reusable filter controls live in `components/shared/filter-fields.tsx`.
- `features/admin-render` backs `/admin/render` and `/admin/render/[renderId]` (permission `render.testbed`). `extractScenes` reads `[data-scene]` values with `DOMParser`; `buildTestbedForm` sends the `composition` file, the `options` JSON string and one audio part per scene named `audio-<index>` (the `audioPart` in the options). Creating a render, golden or uploaded, navigates to the render page. The page loads the render once, then `useRenderEvents` follows `GET .../events` with `fetch` and the session cookie (`sse.ts` parses frames by hand; the generation job page uses `@microsoft/fetch-event-source`), reconnecting with exponential backoff and refreshing the session on a 401. After four consecutive failures `connection` becomes `polling` and `useTestbedRender` re-fetches the render every three seconds. The terminal event invalidates the render query, which supplies the validation report, stage timings and renditions; completed renders play through `RenderPlayer`. Failure codes map to guidance in `errors.ts`.
- `features/voices` backs `/settings/voices` and `/settings/voices/new`. The gallery lists built-in and cloned voices through one `useAllVoices` query that loads every page and polls every four seconds while a clone is `pending`; one hidden `<audio>` element plays one presigned preview at a time (`useVoicePreviewPlayer`). Setting or clearing the default voice goes through `useDefaultVoice`, which sends the full preferences update with the new `defaultVoiceId`; any other preferences update must also send `defaultVoiceId` or the default is cleared.
- The cloning wizard (`clone-wizard.tsx`, loaded with `next/dynamic`) keeps its steps, consent clip and upload list in the per-tab Zustand store `clone-wizard.store.ts`; the attempt and its samples stay in TanStack Query. The consent statement and version come from the public setting keys `voices.consent_statement` and `voices.consent_statement_version`; `POST /v1/voices/clones` sends that version and its response is authoritative. Recordings are `Blob`s that only leave the browser through the upload requests. `useAudioRecorder` feature-detects `MediaRecorder`, exposes an `AnalyserNode` level for the `role="meter"`, enforces the maximum length and stops every track and the `AudioContext` on stop and on unmount. Submitting reuses one `Idempotency-Key` per click for retryable failures (`useCloneSubmit`).
- `features/admin-voices` backs `/admin/voices` (permission `voices.manage`): built-in catalog table with status and language filters, sync with added and unchanged counts, an edit dialog with a tag input and an expose switch (exposing generates the preview), and regenerate preview. Inline playback uses the user preview endpoint, so only exposed (`ready`) voices with a preview can be played.

## Memory and knowledge

- `features/memory` backs `/settings/memory` (entry in `settingsNavigation`). The switch saves `memoryEnabled` through `useMemoryEnabled`, which sends the full preferences update including `defaultVoiceId` and `webSearchDefault`; the summary query is invalidated afterwards. The suggestions inbox and the list are separate cursor queries (`status=proposed` and `active` or `rejected`) rendered in `PagedTable`; every mutation invalidates `memoryKeys.all`. The character counter uses `summary.maxLength`, never more than 500. Problem codes map to guidance in `errors.ts`.
- `features/knowledge` backs `/knowledge` (entry in `userNavigation`). `useSources` polls every three seconds while any source is `pending` or `ingesting` and stops when all are terminal. Uploads go through `uploadDocumentSource`, which reports `onUploadProgress` as a percentage to `useUploadSource`; the size limit comes from the public setting `knowledge.max_upload_bytes` and the quota from `knowledge.max_sources_per_user`. The address form accepts https only; plain http on a loopback host is accepted only when `NEXT_PUBLIC_PROVIDERS_MODE=fake`, so the CI fixture site works. Failed sources show text from `knowledgeFailureGuidance`, never the server's `error` field, except for `duplicate_content`.

## Custom skills

- `features/skills` backs `/skills`, `/skills/new`, `/skills/import`, `/skills/[skillId]`, `/skills/[skillId]/edit` and `/skills/[skillId]/versions` (the `Skills` entry already lives in `userNavigation`). The list shows built-in skills as read-only cards (never their text) and your skills as a paged table with a scan badge and an enable switch; `useSkillList`, `useSkill` and `useSkillVersions` poll every four seconds while any version is `pending`.
- The editor is `markdown-editor.tsx` (CodeMirror 6) behind `lazy-markdown-editor.tsx` (`next/dynamic`, `ssr: false`); the preview is `react-markdown` behind `lazy-markdown-preview.tsx`. CodeMirror injects `<style>` elements, which the existing `style-src 'unsafe-inline'` in ADR 0010 already allows, so the CSP did not change. The theme and highlight style use only CSS variables, never hex.
- Live validation debounces the form values by 700 ms and posts them to `/v1/skills/validate/draft` only when the client schema (`skillFormSchema`) passes. The name is locked on edit, and an edit starts from the latest version; files of that version are kept through `keepFiles` (their text is not returned by the API, so a file is changed by removing it and adding one with the same path). Binary files arrive only through import.
- Import is two steps: `POST /v1/skills/validate` with upload progress, then `POST /v1/skills/import` only after a valid report and an explicit confirmation. Export downloads through `exportSkill`, which reads an `arraybuffer` and decodes problem responses in `transformResponse` so errors keep their codes.
- The version diff is an in-feature LCS line diff (`lib/line-diff.ts`) that trims the common prefix and suffix and falls back to remove-all/add-all above four million cells. Rollback is offered only for `passed` versions that are not current.
- `SkillDetail` composes `SkillSummary` and `ScanSection`; the "Try it" panel mounts as another section of `SkillDetail` after `ScanSection`.
- `features/admin-skill-reviews` backs `/admin/skill-reviews` (permission `skills.manage`, entry in `adminNavigation`): flagged versions with reasons and the user-skill text, and an override dialog that requires a reason of 1 to 1,000 characters.

## Context in videos

- `/create` adds four groups to `CreateVideoForm`, composed by `context-fields.tsx`: `SourcePicker` (ready library sources from `useSources`, at most 10, link to `/knowledge`), `WebSearchField` (`auto`, `on`, `off`; the default is the preference `webSearchDefault`, so the form always sends an explicit mode), the "Add a sources card" switch (enabled only when a source is chosen or web search is not `off`; `buildCreateRequest` also drops it otherwise) and `PinnedSkillsPicker` (your enabled skills with a current version plus built-in visual and domain skills, limits 1 style, 3 visual and 2 domain, 6 in total). A pinned user style skill replaces the style option: the request sends its slug as `style`. `MemoryIndicator` reads `useMemorySummary`: "Using your memories" with a peek popover of the active memories, or "Memory is off".
- The estimate request carries `webSearch`; `EstimatePanel` says "up to" for `auto` and states the exact premium for `on`. The preview price comes from `estimate.parameters.previewCredits`. A refusal `422 pinned_skills_unfit` is mapped by `reason` (`pinnedSkillReasonMessages`) beside the picker and the offending `skillId` is marked invalid; missing or unready sources are mapped beside the source picker.
- `useJob` data is typed `CachedJob` (`Job` plus the optional detail fields). Only `GET /v1/jobs/{id}` returns `usedMemories`, `usedSources`, `usedSkills`, `citations`, `webSearch` and `feedback`; a job created, cancelled or revised carries none of them, and `newerJob` merges the snapshot of the event stream into the cached detail instead of replacing it. Completion invalidates the job query, so the panels read fresh data.
- A completed job page shows `CitationsSection` (chips per scene with an excerpt popover, plus a deduplicated source list), `UsedInVideo` (memories, library sources, web pages with host, skills; a source whose `sourceId` is null is marked as no longer in the library) and `FeedbackWidget` (rating radios 1 to 5, tag toggle buttons from the contract's fixed set, optional comment up to 1,000 characters, saved through `useSubmitFeedback`, previous feedback prefilled). Links are rendered only for `http` and `https` addresses (`safeHref`). The revise dialog never sends `options` unless the length or style is edited, so the server carries the parent's options over.
- `SkillTryPanel` (`features/skills`) mounts after `ScanSection`. It is enabled when the skill is on and has a current version, sends `POST /v1/skills/{id}/try` with one `Idempotency-Key` per attempt (`useTrySkill`, reused for retries of the same question), follows the preview job with the generation `useJob` and `useJobEvents` hooks and plays it with `RenderPlayer`. There is no storyboard review.
- `/admin/analytics/context` and `/admin/analytics/feedback` (permission `jobs.read_all`, entries "Usage statistics" and "Video feedback" in `adminNavigation`) live in `features/admin-jobs` and share the date range of `useAnalyticsRange` (`statsFrom` and `statsTo`). Recent comments never show the user.

## Publishing connections

- `features/publishing` backs `/settings/connections` (entry "Connections" in `settingsNavigation`). `platforms.ts` is the single list of platforms: kind (`video`, `social`, `blog`), connection method (`oauth` or `key`), the lucide glyph (generic, never a brand mark; lucide has none), what Motionile is allowed to do, and for the four key platforms the form fields with the steps for finding each key. Field names must equal the `credential_fields` names of the server provider (`api_key`; Hashnode adds the optional `publication_id`; WordPress uses `site_url`, `username` and `application_password`; Ghost uses `site_url` and `admin_api_key`); the server rejects unknown fields.
- Availability has no endpoint of its own. `usePlatformAvailability` reads `GET /v1/flags` and treats a platform as connectable only when `publishing.enabled` and `publishing.<platform>` are both on; every other platform shows "Coming soon" with no connect button. A platform whose flag is on but whose spec is disabled answers `409 platform_not_enabled`, which `errors.ts` explains.
- OAuth starts with the CSRF-protected `POST /v1/publishing/oauth/{platform}/start` (`useStartOAuth`) and navigates to the returned address only if `isAllowedAuthorizationUrl` accepts it (https, no credentials; plain http on a local host only when `NEXT_PUBLIC_PROVIDERS_MODE=fake`). LinkedIn has two variants (`default` for the profile, `pages` for Company Pages); reconnecting an account uses `variantForAccount`.
- The server redirects back to `/settings/connections?result=connected|selection|denied|failed&platform=<p>[&selection=<id>][&code=<problem code>]`. The page parses it on the server with `parseCallback` (unknown values are dropped), `ConnectionsManager` shows the result or the selection step (`SelectionPanel`, for Facebook Pages, LinkedIn Pages and Blogger blogs) and clears the address with `router.replace` when dismissed.
- Key forms are react-hook-form with a Zod schema built from the platform's fields (`keyFormSchema`); site addresses must be https, empty optional fields are never sent, and credentials are never stored in the browser, never put in the query cache and are cleared when the dialog closes. Server field errors named `credentials.<field>` are shown next to that field.
- Accounts never carry credentials. `avatarUrl` is rendered only when it is an https address and falls back to initials; the CSP `img-src` (ADR 0010) does not yet allow platform avatar hosts, so remote avatars show the fallback until the owner approves an allowlist.
- The public `/legal/data-deletion` page reads `?code=` through `DeletionRequestStatus` (inside `Suspense`, so the page stays static) and shows the confirmation code with how to follow up; it does not call an API yet. Wire the Meta status lookup there when the endpoint exists.
- The legal pages remain drafts pending the owner's legal review; the visible draft notice stays.
