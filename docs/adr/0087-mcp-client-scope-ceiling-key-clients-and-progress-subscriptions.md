# 87. MCP client scope ceiling, key-authenticated clients and render progress subscriptions

- Status: Accepted
- Date: 2026-11-16
- Refines: [ADR 0052](0052-oauth-authorization-server-for-mcp.md), [ADR 0053](0053-mcp-server-on-the-official-sdk.md), [ADR 0051](0051-bring-your-own-model-render-path.md), [ADR 0056](0056-spend-caps-and-admission-control.md)

## Context

Phase 18 closes the MCP and integrations gaps left open by Phase 12:

- ASVS 5.0 V10.4.11 asks the authorization server to assign a client only the scopes it needs. Every MCP client could ask for all twelve scopes, and only the user's consent narrowed a grant; an admin could block a client but not limit it.
- Client ID Metadata Document clients could only be public (`none`). A client that keeps a private key, such as a hosted agent platform, had no way to prove at the token endpoint that it holds it (RFC 7523 `private_key_jwt`), so a stolen refresh token was as good as the client.
- 2026-07-28 clients can subscribe to `motionile://videos/{id}`, but the resource never said how far a render had got and render progress only reached the job channel while the generation graph relayed it.
- A retried publication target reserved its credits again, but the connection's daily limit had already been settled with the first outcome, so an assistant could keep retrying outside its limit.
- Bring-your-own-model renders refused web search, pins and the sources card, and recorded no `job_sources`, so a grounded custom video could not show or keep its sources.

## Decision

### Scope ceiling

- `mcp_clients.allowed_scopes` (`text[]`, nullable, at least one of the twelve scopes when set; `NULL` allows every scope) is the client's ceiling. It is set by `integrations.manage` holders with `PUT /v1/admin/integrations/clients/{id}/scopes` (`{allowedScopes, reason}`, `integrations.write`), after a recent re-authentication of the admin's session family (ADR 0086), audited as `integrations.client.scopes_changed` with the previous and new ceiling, the reason and the counts; `GET /v1/admin/integrations/clients/{id}` and the list return it, and manual clients can be created with one.
- The ceiling is applied everywhere a scope is granted or used: `GET /v1/oauth/authorize` drops requested scopes above it from the consent request (`invalid_scope` to the client when nothing is left), approval re-checks it under the client row lock (`422 scope_not_allowed`), the code exchange and every refresh issue only scopes under it (a refresh that asks for more is `invalid_scope`, one with nothing left is `invalid_grant`), and bearer authentication intersects the grant with it.
- **Lowering the ceiling narrows live grants; a grant with no scope left is revoked.** In the same transaction every live grant of the client is locked and its scopes are cut to the ceiling; a grant left empty is revoked with the new reason `scope_ceiling` (deny key first, refresh tokens revoked). Narrowed grants keep their refresh tokens, because the next refresh issues only the narrowed scopes, and their cached principal is dropped before and after the commit, so an access token carrying a removed scope loses it within one request. Raising the ceiling never widens an existing grant; the user consents again for new scopes. Revoking every grant on any lowering was rejected: it would disconnect assistants that never used the removed scopes and push admins towards leaving ceilings open.

### `private_key_jwt` for metadata document clients

- A metadata document whose `token_endpoint_auth_method` is `private_key_jwt` and that publishes an `https` `jwks_uri` becomes a key client (`token_endpoint_auth_method = 'private_key_jwt'`, `jwks_uri` stored; database checks tie the method to the URI and to `metadata_document` clients). A document that names `private_key_jwt` without a `jwks_uri` but supports `none` stays public, as before. Inline `jwks` is not accepted. Dynamic registration and manual clients keep their three methods.
- The token and revocation endpoints accept `client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-bearer` with `client_assertion` (at most 8 KiB, never together with Basic or `client_secret`). The assertion must be signed with ES256 (P-256), RS256 (at least 2048 bits) or EdDSA (Ed25519); `none`, HS* and every other algorithm are refused before any key is fetched. The key is chosen by `kid` (or the only matching key), must match the algorithm's key type and curve, may not carry private members, and an `alg`, `use` or `key_ops` member must allow the signature. Claims: `iss` = `sub` = `client_id`, `aud` = the token endpoint (`<issuer>/v1/oauth/token`), `iat` not in the future, `exp` not past, at most five minutes between them, five seconds of leeway, and a `jti` of at most 256 characters that is single use: its SHA-256 is claimed with `SET NX` in Redis (`integrations.assertion_jti`, per client, until the assertion expires), and that namespace is copied by the Redis cut-over.
- The key set is fetched only through `SafeHttpClient`, with the 10-second and 64 KiB limits of client documents, cached in Redis by URI for 5 minutes to 24 hours from `Cache-Control`, and fetched again at most once a minute when no key matches (key rotation). A key set that cannot be fetched or parsed refuses the client. Every failure is `401 invalid_client` in the RFC 6749 body with `Cache-Control: no-store`; a key client can never fall back to public authentication, and a public client sending an assertion is refused.
- The metadata lists `private_key_jwt` and `token_endpoint_auth_signing_alg_values_supported` (and the revocation equivalent) `["ES256", "RS256", "EdDSA"]`.

### Render progress subscriptions

- The subscription bus also pattern-subscribes `<prefix>:render:*`. A render message is mapped to the job that owns the render (`VideosPort.video_of_render`, one indexed lookup per new render, kept in a bounded in-process cache) and becomes `notifications/resources/updated` for `motionile://videos/{id}`; renders without a job (previews, test bed) publish nothing. Progress messages (non-terminal render messages and the graph's `render.progress` job events) are coalesced to at most one notification per URI every two seconds; terminal and other events are always delivered. Lookups happen only while the process has a listener.
- `get_video` (and the resource) gains `render {status, stage, progress}` while a render runs, so a client that re-reads after a notification sees the progress.
- Delivery stays on the stateless 2026-07-28 wire: `subscriptions/listen` with `resourceSubscriptions` is the revision's replacement for `resources/subscribe`, and the SDK delivers the updates on the listen response stream. The legacy `resources/subscribe` handler is not registered, because a stateless 2025-11-25 request has no channel to carry later notifications; those clients keep polling. No sticky sessions or second transport are added.
- Each listen stream is owner-checked as before and now holds a per-user slot (`mcp.listen_streams`, `MCP_MAX_LISTEN_STREAMS_PER_USER`, default 3) in the Redis stream-slot structure the web event streams use, renewed while the stream is open and released when it ends; a stream above the limit is refused before the acknowledgement.

### Retried targets and the daily limit

- `publishing` gains target spend hooks on `publication_settlement_hooks`: `requeued` runs in the transaction that re-reserves a retried target, and every settlement passes each target's spend. `integrations` registers them: when the publication's `integration_usage` row has already settled (`committed` or `released`), the retry reserves a `publication_target` row for the same grant or key, which counts against the connection's rolling 24 hours and settles with the target. A retry before the first settlement is still covered by the publication's own reservation. Publications made in the web app have no usage row and count nowhere.
- The retry itself is the user's action in the web app, so it is recorded, not refused: the assistant's next spend sees the smaller remainder.

### Articles in drafts

- `draft_publication` writes a full article for every blog target (DEV, Hashnode, WordPress, Ghost, Blogger) through `ArticleService` and `engine/ai/articles` (prompt `article.generate`, the job's brand, the tone and instructions as delimited data after the input guard, `markdown_to_html` and the allowlist sanitizer), stores it on the target like the web composer does and returns it with the draft. Video targets keep the caption engine. Generation is free; its cost is part of the publish estimate, as in the web app.

### Bring-your-own-model sources

- `render_custom_video` options gain `styleSkillId` (one of the user's own enabled style skills; the storyboard's `styleSkill` must be its slug, stored as the job's one pin), `webSearch` (`off` or `on`) and `showSourcesCard`; `validate_storyboard` and `validate_scenes` take `styleSkillId` too, and `validate_scenes` composes with the skill's own tokens.
- The custom graph gains a `context` node after `intake`: it loads the pinned style skill and puts its tokens in the state, runs only the web-search context provider when `webSearch` is `on` (job-scoped web sources, ADR 0041), records the cited library sources, the web pages and the style skill in `job_sources` and `job_skills`, and emits `context.ready`, which the charge reads exactly as for Motionile AI jobs: `charging.web_search_credits` is reserved for `on` and charged only when a search found a usable page.
- With `showSourcesCard`, a storyboard that cites at least one passage is stored with the sources card scene appended by code; its module is built by code from the cited passages and the web pages, or becomes a fallback when none is left. Its seconds are not added to the reservation, and the charge never exceeds the reservation.
- Every submission still passes the submission guard, the output guard, the output scanner, the sanitizer, the sandbox and the validator; nothing the client sends reaches a prompt.

## Consequences

- One migration (`0015`) adds `jwks_uri` and `allowed_scopes` to `mcp_clients`, relaxes the authentication-method checks, adds the `scope_ceiling` revoke reason and the `publication_target` usage reference; its downgrade refuses while new values exist.
- Admins can cap a client without blocking it, and grants follow the cap at once. A client with a key pair gains a second factor at the token endpoint; Claude and ChatGPT stay public clients until they publish keys.
- Subscribed 2026-07-28 clients get live render progress without polling; legacy clients are unchanged.
- MCP tool and output schemas changed (`get_video.render`, `draft_publication` articles, the bring-your-own-model options), so the `mcp` cassettes and the API contract are regenerated.
