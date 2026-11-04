# 53. MCP server on the official SDK

- Status: Accepted
- Date: 2026-11-04
- Refines: [ADR 0052](0052-oauth-authorization-server-for-mcp.md), [ADR 0051](0051-bring-your-own-model-render-path.md)

## Context

Phase 12 lets users drive Motionile from Claude, ChatGPT and scripts over the Model Context Protocol. The current revision is `2026-07-28`, which is stateless (no `initialize`, no `Mcp-Session-Id`, per-request `_meta`, multi round-trip requests for elicitation, `subscriptions/listen` for change notifications). Claude and ChatGPT document the `2025-xx` revisions for their connectors; whether they speak `2026-07-28` today is unverified. The official Python SDK `mcp` 2.3.0 serves both eras on one Streamable HTTP endpoint. Its high-level `MCPServer` does not document per-request tool filtering, generates schemas from function signatures and puts its own auth middleware in front, which emits challenges without `scope=` and names only the first missing scope.

## Decision

- **Revision.** Implement `2026-07-28` and keep serving `2025-11-25` legacy clients from the same endpoint (`https://mcp.<domain>/mcp`, `motionile.entrypoints.mcp:app`).
- **Low-level server.** Use the SDK's low-level `Server` with `on_list_tools`, `on_call_tool`, `on_list_resources`, `on_list_resource_templates`, `on_read_resource`, `on_list_prompts`, `on_get_prompt` and `on_subscriptions_listen`. Every tool is declared once in a registry with Pydantic input and output models (JSON Schema 2020-12, `additionalProperties: false`, bounded fields), explicit annotations, a description written for tool selection, its scopes and its rate-limit policies. The registry validates arguments, maps business failures to tool errors with stable codes, logs, emits the `McpRequests` metric and audits every write.
- **Stateless.** `stateless_http=True` for the legacy leg, so any replica serves any request; modern requests are sessionless by construction.
- **Our auth in front.** An ASGI middleware authenticates the bearer token through `IntegrationsService.authenticate_bearer` (OAuth access JWTs and `mtl_` API keys), answers `401` with `WWW-Authenticate: Bearer error="invalid_token", scope=..., resource_metadata=...`, answers `403 insufficient_scope` naming every scope a `tools/call` or `resources/read` needs, rejects `Mcp-Method`/`Mcp-Name` that disagree with the body (`400`, `-32020`) and caps the body at `MCP_MAX_REQUEST_BYTES`. The SDK's transport security checks Host and Origin. Protected resource metadata is served at both well-known paths.
- **Per-principal limits as tool errors.** `mcp.read` applies to every call, `mcp.submit` to spending tools, `mcp.validate*` to validation tools, and each write also takes its web policy (`jobs.write`, `share.manage`, `knowledge.write`, `memory.write`, `publishing.write`, `publishing.publish`). A limit returns a tool error `rate_limited` with `retryAfterSeconds`, which models can read and act on; raw transport abuse is left to Caddy and the WAF.
- **Confirmations.** `delete_video`, `publish` and `add_memory` act only after explicit confirmation. Clients that declare form elicitation on a `2026-07-28` request get an `InputRequiredResult` with one boolean `confirm` field and a message that states exactly what will happen; the `requestState` is sealed by the SDK `RequestStateBoundary` (`MCP_REQUEST_STATE_KEYS`, ten minutes, bound to the principal, method, tool and argument digest) and made single use in Redis. Legacy and capability-less clients get no action and a tool error `confirmation_required` with a single-use, user-bound, thirty-minute link to the web app; `add_memory` instead saves a `proposed` memory for the existing approval flow.
- **Spending.** Spending tools need `maxCredits` and `idempotencyKey`. The estimate is checked against `maxCredits` and the connection's remaining daily credits before anything is reserved, the reservation hook records the spend in the same transaction as the credit reservation, and a repeated key returns the stored structured result from `idempotency_records` under scope `mcp.<tool>`.
- **No tasks.** The tasks extension is Beta, has no Python implementation and is not documented by Claude or ChatGPT. Long work returns an ID and `pollAfterSeconds`; clients poll `get_video` and `get_publication`. `motionile://videos/{id}` and `motionile://publications/{id}` are subscribable for `2026-07-28` clients through a Redis-backed subscription bus fed by the existing job and publication channels; legacy stateless clients poll.

## Consequences

- Tool listing, schemas, errors and challenges are fully ours and tested; the SDK provides transport, era routing, sealing and listen streams.
- The provisional SDK middleware API (`Server.middleware`) is used for request-state sealing; an SDK upgrade must re-run the confirmation tests.
- Legacy clients cannot be elicited, so every confirmation through Claude or ChatGPT on `2025-11-25` goes through the web link until they adopt `2026-07-28`.
- Sampling, roots, logging and legacy server-to-client notifications are not used.
