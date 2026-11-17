# MCP server

Motionile exposes its product to AI assistants (Claude, ChatGPT, Claude Code and scripts) as a Model Context Protocol server. The OAuth authorization server that issues its tokens is described in [integrations.md](integrations.md). Decisions: [ADR 0053](adr/0053-mcp-server-on-the-official-sdk.md), [ADR 0054](adr/0054-mcp-apps-ui-resources.md), [ADR 0051](adr/0051-bring-your-own-model-render-path.md), [ADR 0052](adr/0052-oauth-authorization-server-for-mcp.md), [ADR 0088](adr/0088-mcp-client-scope-ceiling-key-clients-and-progress-subscriptions.md).

## Revision and transport

- Protocol revision **2026-07-28** (current), plus **2025-11-25** legacy clients on the same endpoint. Built on the official Python SDK `mcp==2.3.0`, low-level `Server`.
- Streamable HTTP only, at `https://mcp.<domain>/mcp` (`MCP_RESOURCE_URL`), served by `motionile.entrypoints.mcp:app`. No redirects on that URL. `/health/live` and `/health/ready` stay on the same process.
- Stateless: `2026-07-28` requests are sessionless; legacy requests run with `stateless_http=True`, so any replica answers any request and no sticky sessions are needed.
- Host and Origin are checked by the SDK transport security (`MCP_ALLOWED_HOSTS`, default the host of `MCP_RESOURCE_URL`; `MCP_ALLOWED_ORIGINS`, default none, so browser origins are refused while server-side clients that send no Origin work). Bodies above `MCP_MAX_REQUEST_BYTES` (default 2 MiB) get `413`.

## Authorization

The MCP server is an OAuth 2.1 protected resource.

- Protected resource metadata (RFC 9728) at `/.well-known/oauth-protected-resource/mcp` and `/.well-known/oauth-protected-resource`: `resource`, one `authorization_servers` entry (the API origin), the fourteen `scopes_supported` (never `offline_access`), `bearer_methods_supported: ["header"]`, `resource_name`, `resource_documentation`.
- An ASGI middleware runs before the SDK. It reads the bearer token from the `Authorization` header only and calls `IntegrationsService.authenticate_bearer`, which accepts MCP access JWTs and `mtl_` API keys.
- Missing, invalid or expired token: `401` with `WWW-Authenticate: Bearer error="invalid_token", error_description=..., scope="catalog:read skills:read videos:read credits:read", resource_metadata="<PRM URL>"`. Never a `200` with an error result.
- A `tools/call` or `resources/read` that needs scopes the token lacks: `403` with `error="insufficient_scope"` and every scope the operation needs, so the client can step up once.
- `Mcp-Method` or `Mcp-Name` that disagree with the JSON-RPC body: `400` with JSON-RPC error `-32020`.
- `tools/list`, `resources/list` and `resources/templates/list` only show what the token's scopes allow and are returned with `cacheScope: "private"`.
- Logs carry the tool, outcome, request ID, client ID and grant or API key ID; never a token.

## Tools

Every tool declares a Pydantic input model (JSON Schema 2020-12, `additionalProperties: false`, every value bounded) and an output model; every result returns `structuredContent` that matches the output schema, a one-line text summary, the serialized JSON as a second text block, and `resource_link` blocks for playable videos and pages. Annotations are explicit booleans.

| Tool                      | Scope              | Read-only | Destructive | Idempotent | Open world | Credits                                                             |
| ------------------------- | ------------------ | --------- | ----------- | ---------- | ---------- | ------------------------------------------------------------------- |
| `list_categories`         | `catalog:read`     | yes       | no          | yes        | no         | free                                                                |
| `search_topics`           | `catalog:read`     | yes       | no          | yes        | no         | free                                                                |
| `get_topic`               | `catalog:read`     | yes       | no          | yes        | no         | free                                                                |
| `list_styles`             | `skills:read`      | yes       | no          | yes        | no         | free                                                                |
| `list_formats`            | `skills:read`      | yes       | no          | yes        | no         | free                                                                |
| `list_skills`             | `skills:read`      | yes       | no          | yes        | no         | free                                                                |
| `get_skill`               | `skills:read`      | yes       | no          | yes        | no         | free                                                                |
| `get_authoring_guide`     | `skills:read`      | yes       | no          | yes        | no         | free                                                                |
| `list_brand_profiles`     | `skills:read`      | yes       | no          | yes        | no         | free                                                                |
| `list_voices`             | `videos:read`      | yes       | no          | yes        | no         | free                                                                |
| `get_credits`             | `credits:read`     | yes       | no          | yes        | no         | free                                                                |
| `estimate`                | `credits:read`     | yes       | no          | yes        | no         | free                                                                |
| `create_video`            | `videos:create`    | no        | no          | yes        | no         | standard formula, `maxCredits`, `idempotencyKey`                    |
| `get_storyboard`          | `videos:read`      | yes       | no          | yes        | no         | free                                                                |
| `update_storyboard`       | `videos:manage`    | no        | no          | yes        | no         | free                                                                |
| `regenerate_storyboard`   | `videos:manage`    | no        | no          | no         | no         | free, the creation reservation stays                                |
| `approve_storyboard`      | `videos:manage`    | no        | no          | yes        | no         | free, the creation reservation stays                                |
| `revise_video`            | `videos:create`    | no        | no          | yes        | no         | standard formula, `maxCredits`, `idempotencyKey`                    |
| `validate_storyboard`     | `videos:create`    | yes       | no          | yes        | no         | free, `mcp.validate`                                                |
| `validate_scenes`         | `videos:create`    | yes       | no          | yes        | no         | free, `mcp.validate_scenes`                                         |
| `render_custom_video`     | `videos:create`    | no        | no          | yes        | no         | custom formula (+ repair allowance), `maxCredits`, `idempotencyKey` |
| `list_videos`             | `videos:read`      | yes       | no          | yes        | no         | free                                                                |
| `get_video`               | `videos:read`      | yes       | no          | yes        | no         | free                                                                |
| `cancel_video`            | `videos:manage`    | no        | yes         | yes        | no         | free, releases the reservation                                      |
| `delete_video`            | `videos:manage`    | no        | yes         | yes        | no         | free, needs confirmation                                            |
| `create_share_link`       | `videos:manage`    | no        | no          | no         | yes        | free                                                                |
| `revoke_share_link`       | `videos:manage`    | no        | yes         | yes        | no         | free                                                                |
| `list_sources`            | `knowledge:read`   | yes       | no          | yes        | no         | free                                                                |
| `get_source`              | `knowledge:read`   | yes       | no          | yes        | no         | free                                                                |
| `add_source_url`          | `knowledge:write`  | no        | no          | no         | yes        | free                                                                |
| `list_memories`           | `memory:read`      | yes       | no          | yes        | no         | free                                                                |
| `add_memory`              | `memory:write`     | no        | no          | no         | no         | free, needs confirmation or saves a proposal                        |
| `list_connected_accounts` | `publishing:read`  | yes       | no          | yes        | no         | free                                                                |
| `draft_publication`       | `publishing:write` | no        | no          | no         | no         | free (captions and blog articles), never posts                      |
| `publish`                 | `publishing:write` | no        | no          | yes        | yes        | per target, needs confirmation, `maxCredits`, `idempotencyKey`      |
| `get_publication`         | `publishing:read`  | yes       | no          | yes        | no         | free                                                                |
| `list_studio_projects`    | `studio:read`      | yes       | no          | yes        | no         | free                                                                |
| `get_studio_project`      | `studio:read`      | yes       | no          | yes        | no         | free                                                                |
| `edit_studio_project`     | `studio:write`     | no        | no          | no         | no         | free, one undoable revision, `baseVersion`                          |
| `export_studio_project`   | `studio:write`     | no        | no          | yes        | no         | export formula, `maxCredits`, `idempotencyKey`                      |

### Creating videos

Two ways, and every description tells the client's model which to pick:

- **Motionile AI (default):** `create_video` takes `topicId` or `query` and `options`, the same `JobOptionsRequest` the web app sends (`durationSeconds`, `aspects`, `style`, `voiceId`, `language`, `reviewStoryboard`, `sourceIds`, `webSearch`, `pinnedSkillIds`, `musicTrackId`, `subtitles`, `burnInSubtitles`, `showSourcesCard`, `videoType`, `formatFields`, `brandProfileId`, `useBrand`, `media`). `list_formats` lists the enabled video types with their duration presets, default aspects and the `formatFields` kind each needs (`none`, `product`, `event`, `data_table`, `quotes`); `list_brand_profiles` lists the user's brand profiles (the default applies when `brandProfileId` is omitted, `useBrand: false` turns branding off; profiles and logos are managed only in the web app). `media` is `auto` (stock and generated scene images; the estimate's `mediaCredits` reserves the generated images), `stock_only` or `none`. Pass the same `options` to `estimate` (`kind: create`) first. With `reviewStoryboard` the job stops at `awaiting_approval`: `get_storyboard` returns the version, every scene's narration, brief, target seconds, word count and media request count, the storyboard@3 `videoType` and `claims`, the validation issues and `editable`; `update_storyboard` takes the whole edited `content` (storyboard@2 or storyboard@3) and `expectedVersion` (guarded, validated, version-checked). In a storyboard@3 the client may change claims and each scene's `mediaRequests[].selection` to `auto`, `stock` (with `provider` and `stockId`), `none` or `regenerate`; an `upload` selection is accepted only when the same upload is already in the current storyboard (uploads happen in the web app), otherwise the edit is a `validation_failed` tool error with reason `media_upload_not_supported` and nothing is saved; `regenerate_storyboard` passes the user's instructions as delimited data to the planner; `approve_storyboard` takes `expectedVersion` and resumes the pipeline. `revise_video` creates a child of a completed video from `instructions`, optional `sceneIds` and option overrides (`estimate` with `kind: revise` and `parentJobId`).
- **Bring your own model:** read `get_authoring_guide`, write a `storyboard@2` and check it with `validate_storyboard` (schema, scene count, durations, speaking rate, on-screen text, citations, style, policy; free, `mcp.validate`), write one `scene-module@1` per scene and check them with `validate_scenes` (static checks plus a sandbox check on one aspect; free, `mcp.validate_scenes`, up to about a minute), price it with `estimate` (`kind: custom`, `durationSeconds` = the storyboard's target rounded up, its aspects, `autoRepair`), then call `render_custom_video` with `storyboard`, `scenes` and `options` (`voiceId`, `musicTrackId`, `subtitles`, `burnInSubtitles`, `sourceIds`, `autoRepair`, `styleSkillId`, `webSearch`, `showSourcesCard`). `styleSkillId` names one of the user's own enabled style skills whose slug is the storyboard's `styleSkill` (it is also accepted by `validate_storyboard` and `validate_scenes`, which composes with the skill's tokens; anything else is `custom_style_required`). `webSearch: on` searches the web for the storyboard title in a `context` step after `intake`, keeps the pages as job-scoped sources and adds `charging.web_search_credits` to the estimate (`estimate` takes `webSearch` with `kind: custom`), charged only when a usable page was found. `showSourcesCard` closes a storyboard that cites at least one passage with the sources card, built and narrated by code from the cited passages and the web pages; its seconds are not reserved. The cited sources, the web pages and the style skill are recorded on the job (`usedSources`, `usedSkills`). Only scene modules are accepted, never a complete HTML composition (ADR 0051). Duration, aspects, language and style come from the storyboard. An invalid submission is a `validation_failed` tool error with `reason: submission_invalid`, `problemCount` and up to 20 `errors` `{field, message, code}`; nothing is reserved. Problems found later stop the job with error `validation_failed` and release the credits; `get_video` then carries `validation` `{valid, errors, warnings, issues}`. With `autoRepair: true` Motionile's repair loop runs and the repair allowance is part of the estimate.

The three spending tools return `VideoJob` `{id, title, status, stage, terminal, kind (motionile_ai, custom, revision), reviewStoryboard, estimatedCredits, reservedCredits, parentVideoId, pollAfterSeconds, nextStep, webUrl, resourceUri}` at once, with `resource_link`s to `motionile://videos/{id}` and the web page and the video card view; poll `get_video` every `pollAfterSeconds` (10, 30 while awaiting approval, 60 while `held`). A safety review can move a job to `held`; `get_video` then carries `hold` `{reason, heldAt, expiresAt}`, and the job resumes on approval or fails and releases its credits on rejection or expiry. While a render runs, `get_video` returns `render` `{status, stage, progress}`. `get_video` also returns `videoType`, `brandProfileId`, `aiDisclosure` (`ai_assisted` or `realistic_synthetic` once completed), the `media` summary (each item with its `failureCode` when it fell back), the number of `claims` and `claimDetails` (each claim with its `source`, `sourceRef` and `sceneIds`), and titles the video by its storyboard title (the query until a storyboard exists); `list_videos` titles every video the same way, with one lookup of the latest storyboard titles for the page. The generation idempotency key is `mcp:<idempotencyKey>` under the service's `create:`, `revise:<parentId>:` and `custom:` scopes, so web and MCP keys never collide. Rate limits: `mcp.read`, `mcp.submit` and the web `jobs.create` policy on the spending tools; `mcp.read` and `jobs.write` on storyboard edits.

### Studio projects

`list_studio_projects` and `get_studio_project` read Motionile Studio projects ([`studio.md`](studio.md)): `get_studio_project` returns the `studio-timeline@1` document, the media with their status and transcript state, the five newest exports and the `version` to send as `baseVersion`. `edit_studio_project` takes `{projectId, baseVersion, ops, summary?}` with the operations of `studio.md` section 3 and saves them as one revision that the user can undo in Motionile; a stale `baseVersion` and an invalid operation are `validation_failed` with the Studio code, and clip text is checked as `mcp_input` before anything runs. `export_studio_project` takes `{projectId, resolution, baseVersion?, maxCredits, idempotencyKey}`, records the spend under `integration_usage.reference_type = 'studio_export'` and returns `{exportId, projectId, status, resolution, creditsReserved, pollAfterSeconds, webUrl}`; poll `get_studio_project` for the export. Rate limits: `mcp.read` and `studio.write` on edits, `mcp.read`, `mcp.submit` and `studio.export` on exports.

### Errors

Business failures are tool results with `isError: true` and `structuredContent` `{code, message, nextStep?, reason?, errors?, requestId, ...details}`. Codes: `insufficient_credits` (with a link to the credits page), `limit_exceeded` (`max_credits_exceeded` with `estimate` and `maxCredits`, or `daily_limit_exceeded` with `remaining`), `not_found`, `validation_failed` (field paths such as `arguments.query`), `refused` (policy refusals, conflicts, used confirmations, `content_blocked`, `content_held`, `disclosure_required`), `rate_limited` (`retryAfterSeconds`), `confirmation_required` (`confirmationUrl`, `expiresInSeconds`), `unavailable` and `internal_error` (a generic message and the request ID, never internals). Unknown or hidden tools are JSON-RPC errors (`-32602`).

### Untrusted input

Free-text tool arguments are typed `UntrustedText` (`mcp/models/common.py`): `create_video.query`, the `instructions` of `revise_video` and `regenerate_storyboard`, `draft_publication.tone` and `instructions`, and `add_memory.content`; `create_video` also screens the text of its `formatFields`. After the arguments validate and before the handler runs, `ToolRegistry` checks every such value with `SafetyService.check_texts` as subject `mcp_input` (Prompt Guard 2, then moderation; one `moderation_events` row each). A block is `refused` (`content_blocked` or the policy code, such as `policy_prompt_injection`), a review is `refused` with `content_held` (a review is opened), an outage is `unavailable` with `safety_unavailable`; nothing is priced, reserved or created. Storyboard edits and bring-your-own-model submissions are structured documents: the generation service checks them with its own subjects (`storyboard_edit` and the submission guard), like web requests. The service checks queries and instructions again with their own subjects.

### Rate limits

Per principal (OAuth grant or API key): `mcp.read` on every call, `mcp.submit` on spending tools, `mcp.validate` and `mcp.validate_scenes` on validation tools. Writes also take the web app's policy for the same action (`jobs.write`, `share.manage`, `knowledge.write`, `memory.write`, `publishing.write`, `publishing.publish`, `studio.write`, `studio.export`). A limit is a `rate_limited` tool error.

### AI disclosure

`draft_publication` writes captions for video and social targets and, for blog targets (DEV, Hashnode, WordPress, Ghost, Blogger), a full article through `engine/ai/articles` (`ArticleService`, prompt `article.generate`, the job's brand, `tone` and `instructions` as delimited data after the input guard, HTML only from `markdown_to_html` and the allowlist sanitizer, the video at the placeholder). Each `DraftTarget` of a blog carries `article` `{title, summary, markdown, wordCount}`. Writing is free; the cost of publishing is the estimate. Drafts go through `PublicationsService`, so every target gets the platform mapping of ADR 0073: each `DraftTarget` carries `disclosure` `{required, applied, method, field, locked}`. The optional `aiDisclosure` argument turns an optional label on or off for every target; `false` on a target whose platform requires the label for the video is refused (`refused`, reason `disclosure_required`) and no draft is created. The `publish` confirmation lists which targets are labelled as made with AI.

### Spending

Spending tools require `maxCredits` and `idempotencyKey`. The estimate is compared with `maxCredits` and with the connection's remaining daily credits before anything is reserved; the reservation hook records the spend in `integration_usage` in the same transaction as the credit reservation, so a concurrent call cannot overspend. Jobs settle through `generation.job_settlement_hooks`; publications through `publishing.publication_settlement_hooks`, called by `transitions.move_publication` in the transaction of every move to `completed`, `partially_failed`, `failed` or `cancelled` with the spent total (charged credits plus credits still held by unresolved targets, so the limit errs on the safe side) and `released` when that total is 0. A repeated `idempotencyKey` returns the first structured result (`idempotency_records`, scope `mcp.<tool>`); the same key with different arguments is `refused`.

## Confirmations

`delete_video`, `publish` and `add_memory` never act without the user's explicit confirmation.

- **Elicitation (2026-07-28 clients that declare form elicitation).** The tool returns an `InputRequiredResult` with one `elicitation/create` form (a single boolean `confirm`) whose message states exactly what will happen: the video to delete, the targets, captions, schedule and credits of a publish, or the memory text. The `requestState` is sealed by the SDK (`MCP_REQUEST_STATE_KEYS`, AES-GCM, ten minutes, bound to the principal, method, tool and argument digest), checked again against the user, principal, tool and arguments, and is single use in Redis. Only `accept` with `confirm: true` acts; `decline`, `cancel` or an unticked box change nothing and return `outcome: "declined"` or `"cancelled"`.
- **No elicitation (legacy clients, or clients without the capability).** Nothing happens. `delete_video` and `publish` return `confirmation_required` with a single-use, user-bound link `<web>/confirm/mcp/<token>` valid for thirty minutes. `add_memory` saves the memory as `proposed` for approval in the web app.
- **Web confirmation API** (API process, session cookie and CSRF like other session routes, `api.default` rate limit): `GET /v1/mcp-confirmations/{token}` describes the pending action (`tool`, `title`, `message`, `clientName`, `expiresAt`); `POST /v1/mcp-confirmations/{token}` runs it once as the user and returns `{tool, status: "done"|"failed", message, errorCode?, result?}`; `POST /v1/mcp-confirmations/{token}/decline` discards it (`204`). The token is stored only as a SHA-256 digest in Redis. Scopes, ownership, credits, `maxCredits`, the daily limit and idempotency are checked again when the action runs.

## Resources

| URI                                                   | Content                                                    | Scope             | Cache             |
| ----------------------------------------------------- | ---------------------------------------------------------- | ----------------- | ----------------- |
| `motionile://contract/runtime@1`                      | runtime contract, Markdown                                 | `skills:read`     | public, 1 hour    |
| `motionile://schemas/storyboard@2`                    | JSON Schema                                                | `skills:read`     | public, 1 hour    |
| `motionile://schemas/storyboard@3`                    | JSON Schema of Motionile AI storyboards (read and edit)    | `skills:read`     | public, 1 hour    |
| `motionile://schemas/scene-module@1`                  | JSON Schema                                                | `skills:read`     | public, 1 hour    |
| `motionile://styles`                                  | styles, JSON                                               | `skills:read`     | private, 1 minute |
| `motionile://skills/{slug}`                           | your skill in full; a built-in skill's public summary only | `skills:read`     | private, 1 minute |
| `motionile://topics/{category}/{subcategory}/{topic}` | topic, JSON                                                | `catalog:read`    | private, 1 minute |
| `motionile://videos/{id}`                             | `get_video` result, owner only, subscribable               | `videos:read`     | private, 1 minute |
| `motionile://publications/{id}`                       | `get_publication` result, owner only, subscribable         | `publishing:read` | private, 1 minute |
| `ui://motionile/*`                                    | MCP Apps views                                             | any               | public, 1 hour    |

A resource the caller may not read is reported as not found (`-32602`).

## Prompts

`quick-video`, `review-and-create`, `create-explainer`, `grounded-video` and `publish-video`. Each is a user message that walks the assistant through the workflow by tool name (estimate first, confirm the cost with the user, create with `maxCredits` and a new `idempotencyKey`, poll, share). Arguments are capped at 500 characters. Prompts contain no system prompt or system skill text.

## Subscriptions and long work

- Tasks (`io.modelcontextprotocol/tasks`) are not implemented: the extension is Beta, has no Python SDK support and neither Claude nor ChatGPT documents it. Long work returns an ID and `pollAfterSeconds`; clients poll `get_video` and `get_publication`.
- `2026-07-28` clients can `subscriptions/listen` to `motionile://videos/{id}` and `motionile://publications/{id}` (the revision's form of `resources/subscribe`); updates arrive as `notifications/resources/updated` on the listen stream. Each process runs one Redis pattern subscription on `<prefix>:job:*`, `<prefix>:publication:*` and `<prefix>:render:*`. A render message is mapped to the video that owns the render (one lookup per render, cached in a bounded table), so render progress reaches `motionile://videos/{id}` straight from the render worker; renders without a video publish nothing and are looked up again on their next message. Progress (non-terminal render messages and `render.progress` job events) is coalesced to one notification per video every two seconds; every other event is delivered at once. Re-reading the resource returns `render` `{status, stage, progress}`.
- Only URIs the caller owns and has the scope for are honoured (at most 50 per stream); list-changed notifications are not offered. Each open stream holds one of the user's `MCP_MAX_LISTEN_STREAMS_PER_USER` (3) slots, renewed while it is open and released when it ends; a further `subscriptions/listen` is refused with `-32600` before the acknowledgement and before any ownership check, and a request without a principal is refused. A stream whose slot Redis lost ends with `-32600`, and every stream ends gracefully after `OAUTH_ACCESS_TOKEN_SECONDS` (one hour), so revocation, scope narrowing and token expiry apply when the client listens again. Any replica serves any stream; there are no sticky sessions.
- The legacy `resources/subscribe` handler is not registered: a stateless 2025-11-25 request has no channel for later notifications, so legacy clients receive none and poll. Claude does not support subscriptions; ChatGPT does not document them.

## Inline UI (MCP Apps)

Three single-file views: `ui://motionile/video-card@1` (linked from `get_video`, `create_video`, `render_custom_video`, `revise_video`, `regenerate_storyboard` and `approve_storyboard`), `ui://motionile/storyboard-review@1` (linked from `get_storyboard` and `update_storyboard`; it calls `update_storyboard {videoId, expectedVersion, content}` and `approve_storyboard {videoId, expectedVersion}`) and `ui://motionile/publish-preview@1` (linked from `draft_publication`). Tools carry `_meta.ui.resourceUri` and `openai/outputTemplate`; resources use MIME `text/html;profile=mcp-app` and `_meta.ui.csp.resourceDomains` with the media origin only. The video card shows the hold state (reason and deadline), the scene media requests with their resolution (ready, fallback with its code, source) and the claims with their sources; the storyboard review lists each scene's media requests with their selection and the claims with their sources. The views implement the `ui/*` bridge, feature-detect `window.openai`, use the dark palette and play only signed `https://` media URLs from the structured result. See ADR 0054.

## Confidentiality

System skill instructions and system prompts never leave the server: built-in skills are returned only as their reviewed `public_summary_md`; the authoring guide is written separately; unit tests scan every tool definition, prompt, resource and tool result for prompt canaries and for twelve-word runs shared with any system prompt or system skill.

## Not supported

Tasks, sampling, roots, logging, legacy server-to-client notifications, list-changed notifications, URL-mode elicitation, file uploads (they stay in the web app, including scene media uploads and brand logos), brand profile editing, voice cloning and connecting publishing accounts (web app only).

## Settings

| Variable                          | Default                           | Notes                                                                                    |
| --------------------------------- | --------------------------------- | ---------------------------------------------------------------------------------------- |
| `MCP_RESOURCE_URL`                | `https://mcp.localhost/mcp`       | canonical URL, must be https when deployed                                               |
| `MCP_ALLOWED_HOSTS`               | host of `MCP_RESOURCE_URL`        | comma separated, `host:port` or `host:*`                                                 |
| `MCP_ALLOWED_ORIGINS`             | none                              | comma separated origins; https when deployed                                             |
| `MCP_MAX_REQUEST_BYTES`           | 2097152                           | 64 KiB to 16 MiB                                                                         |
| `MCP_REQUEST_STATE_KEYS`          | none (random per process locally) | comma separated secrets, at least 32 bytes each, the first seals; required when deployed |
| `MCP_MAX_LISTEN_STREAMS_PER_USER` | 3                                 | 1 to 20 open `subscriptions/listen` streams per user across replicas                     |

## Local stack and root tests

The development Compose stack serves the MCP endpoint at `http://127.0.0.1:8001/mcp` while tokens still name `MCP_RESOURCE_URL` (`https://mcp.localhost/mcp`) as their audience. The `mcp` service therefore gets the same `AUTH_API_ORIGIN` (the token issuer) and `AUTH_WEB_ORIGIN` (confirmation links) as `api`, the fake publishing providers, and `MCP_ALLOWED_HOSTS=mcp.localhost,localhost:*,127.0.0.1:*`.

| Suite                                                                             | Location                                       | Covers                                                                                                                                                                                                                                                                                                                       |
| --------------------------------------------------------------------------------- | ---------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `integrations-browser` (Playwright, in `pnpm --filter @motionile/tests run e2e`)  | `tests/e2e/integrations`                       | consent screen with unticked scopes and a daily limit, then the journey over MCP: review, custom render, revision, share, confirmed delete and publish, sources and memories; API keys from settings; reports and moderation; the contact inbox; the first-run tour                                                          |
| `security-mcp` (Playwright API, in `pnpm --filter @motionile/tests run security`) | `tests/security/mcp`                           | token audiences, the scope of every tool and resource, authorization rules (redirect URIs, PKCE, code replay, refresh reuse, registration flooding, consent CSRF), canary-based confidentiality, forged and unsigned client assertions, the admin scope ceiling, the listen-stream cap and listening to another user's video |
| `security` (Playwright API)                                                       | `tests/security/api/trust-rate-limits.spec.ts` | report and contact limits                                                                                                                                                                                                                                                                                                    |

The root client in `tests/support/mcp.ts` speaks the `2026-07-28` wire form (`_meta` envelope, `MCP-Protocol-Version`, `Mcp-Method` and `Mcp-Name` headers) and reads JSON or SSE replies. It declares no client capabilities, so every confirmation falls back to the web link.
