# Integrations: the OAuth authorization server for MCP

Motionile's API is the OAuth 2.1 authorization server for the Motionile MCP server. The MCP server (`https://mcp.<domain>/mcp`, see [`mcp.md`](mcp.md)) is the protected resource and accepts only the access tokens described here and `mtl_` API keys. The module is `apps/server/src/motionile/modules/integrations`; the decision records are [ADR 0052](adr/0052-oauth-authorization-server-for-mcp.md) and, for the scope ceiling, `private_key_jwt` and the retry rule, [ADR 0088](adr/0088-mcp-client-scope-ceiling-key-clients-and-progress-subscriptions.md). Tables are documented in [`db/schema.md`](db/schema.md#integrations) and their lifecycles in [`db/state-machines.md`](db/state-machines.md).

## Endpoints

| Method and path                                                            | Purpose                                                                                                                                                                | Auth                  | Rate limit           |
| -------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------- | -------------------- |
| `GET /.well-known/oauth-authorization-server`                              | RFC 8414 metadata (origin root, not under `/v1`)                                                                                                                       | none                  | `oauth.metadata`     |
| `GET /v1/oauth/authorize`                                                  | Validate the request, store it in Redis for 10 minutes, redirect to the consent page                                                                                   | none                  | `oauth.authorize`    |
| `POST /v1/oauth/token`                                                     | `authorization_code` and `refresh_token` grants (form-urlencoded)                                                                                                      | client                | `oauth.token`        |
| `POST /v1/oauth/register`                                                  | RFC 7591 dynamic client registration (JSON)                                                                                                                            | none                  | `oauth.register`     |
| `POST /v1/oauth/revoke`                                                    | RFC 7009 revocation (form-urlencoded)                                                                                                                                  | client                | `oauth.revoke`       |
| `GET /v1/oauth/requests/{requestId}`                                       | Consent page data                                                                                                                                                      | session               | `api.default`        |
| `POST /v1/oauth/requests/{requestId}/approve`                              | Approve with scopes and a daily credit limit; returns `{redirectUrl}`; `403 reauthentication_required` without a confirmation from the last 10 minutes (ADR 0086)      | session + CSRF        | `integrations.write` |
| `POST /v1/oauth/requests/{requestId}/deny`                                 | Deny; returns `{redirectUrl}` with `error=access_denied`                                                                                                               | session + CSRF        | `integrations.write` |
| `GET /v1/integrations/grants`                                              | Connected clients (cursor page)                                                                                                                                        | session               | `api.default`        |
| `PATCH /v1/integrations/grants/{id}`                                       | Change `dailyCreditLimit`                                                                                                                                              | session + CSRF        | `integrations.write` |
| `DELETE /v1/integrations/grants/{id}`                                      | Disconnect and revoke                                                                                                                                                  | session + CSRF        | `integrations.write` |
| `GET /v1/integrations/api-keys`                                            | API keys without secrets (cursor page)                                                                                                                                 | session               | `api.default`        |
| `POST /v1/integrations/api-keys`                                           | Create a key; the full key is returned once with `Cache-Control: no-store`; `403 reauthentication_required` without a confirmation from the last 10 minutes (ADR 0086) | session + CSRF        | `integrations.write` |
| `DELETE /v1/integrations/api-keys/{id}`                                    | Revoke a key                                                                                                                                                           | session + CSRF        | `integrations.write` |
| `GET /v1/admin/integrations/clients`                                       | Search clients (`query`, `registrationType`, `verified`, `blocked`)                                                                                                    | `integrations.manage` | `api.default`        |
| `POST /v1/admin/integrations/clients`                                      | Create a manual client; returns a confidential client's secret once                                                                                                    | `integrations.manage` | `integrations.write` |
| `GET /v1/admin/integrations/clients/{id}`                                  | One client with its authentication method, `jwksUri`, scope ceiling and live grant count                                                                               | `integrations.manage` | `api.default`        |
| `PUT /v1/admin/integrations/clients/{id}/scopes`                           | Set the scope ceiling (`allowedScopes`, `null` for none) with a reason; narrows or revokes live grants; `403 reauthentication_required` without a recent confirmation  | `integrations.manage` | `integrations.write` |
| `POST /v1/admin/integrations/clients/{id}/block`                           | Block with a reason and revoke every grant                                                                                                                             | `integrations.manage` | `integrations.write` |
| `POST /v1/admin/integrations/clients/{id}/unblock`, `/verify`, `/unverify` | Admin controls                                                                                                                                                         | `integrations.manage` | `integrations.write` |

The token, registration and revocation endpoints are exempt from the Origin guard (`CORS_ORIGIN_GUARD_EXEMPT_PREFIXES`) because assistants call them server to server. They answer errors in the OAuth format `{"error", "error_description"}` with `Cache-Control: no-store`: `invalid_request`, `invalid_client` (401 with `WWW-Authenticate: Basic`), `invalid_grant`, `unauthorized_client`, `unsupported_grant_type`, `invalid_scope`, `invalid_target`, `invalid_client_metadata` and `invalid_redirect_uri`. Every other route returns RFC 9457 problems.

## Metadata

`issuer` (= `AUTH_API_ORIGIN`), `authorization_endpoint`, `token_endpoint`, `registration_endpoint`, `revocation_endpoint`, `scopes_supported` (the fourteen scopes and `offline_access`), `response_types_supported: ["code"]`, `response_modes_supported: ["query"]`, `grant_types_supported: ["authorization_code", "refresh_token"]`, `code_challenge_methods_supported: ["S256"]`, `token_endpoint_auth_methods_supported` and `revocation_endpoint_auth_methods_supported: ["none", "client_secret_post", "client_secret_basic", "private_key_jwt"]`, `token_endpoint_auth_signing_alg_values_supported` and `revocation_endpoint_auth_signing_alg_values_supported: ["ES256", "RS256", "EdDSA"]`, `client_id_metadata_document_supported: true`, `authorization_response_iss_parameter_supported: true`, `service_documentation` (the public `/integrations/mcp` page). The response is cached for five minutes. `/.well-known/openid-configuration` is not served: Motionile is not an OpenID provider.

## Flow

```mermaid
sequenceDiagram
    participant A as Assistant (Claude, ChatGPT)
    participant M as MCP server
    participant B as Browser
    participant API as Motionile API
    participant W as Web consent page
    participant R as Redis
    A->>M: POST /mcp without a token
    M-->>A: 401 WWW-Authenticate resource_metadata, scope
    A->>M: GET /.well-known/oauth-protected-resource/mcp
    A->>API: GET /.well-known/oauth-authorization-server
    alt client_id is a metadata document URL
        API->>API: fetched on first authorize through SafeHttpClient
    else dynamic registration
        A->>API: POST /v1/oauth/register
    end
    A->>B: open /v1/oauth/authorize?client_id&redirect_uri&code_challenge&resource&scope&state
    B->>API: GET /v1/oauth/authorize
    API->>R: pending request (10 min)
    API-->>B: 302 /oauth/consent?request=<id>
    B->>W: consent page (signed-in session)
    W->>API: GET /v1/oauth/requests/<id>
    W->>API: POST /v1/oauth/requests/<id>/approve (CSRF)
    API->>R: hashed code (60 s, single use)
    API-->>W: {redirectUrl: redirect_uri?code&state&iss}
    W->>A: browser follows redirectUrl
    A->>API: POST /v1/oauth/token (code, code_verifier, redirect_uri, resource)
    API-->>A: access_token (JWT, 1 h), refresh_token, scope
    A->>M: POST /mcp Authorization: Bearer
    A->>API: POST /v1/oauth/token grant_type=refresh_token (rotation)
```

Requests that cannot be redirected safely (missing or unknown `client_id`, unregistered `redirect_uri`, a client document that cannot be fetched or is invalid) send the browser to `<consent page>?error=<code>` instead. Every other error is redirected to the client with `error`, `error_description`, `state` and `iss`.

The exact sequence for a test client: `POST /v1/oauth/register` with `{"redirect_uris": [...], "token_endpoint_auth_method": "none"}`; `GET /v1/oauth/authorize` with `client_id`, `redirect_uri`, `response_type=code`, `code_challenge=<base64url(SHA-256(verifier))>`, `code_challenge_method=S256`, `resource=<MCP_RESOURCE_URL>`, `scope`, `state`; read `request` from the `Location`; as a signed-in user `GET /v1/oauth/requests/<request>` and `POST .../approve` with `X-CSRF-Token` and `{"scopes": [...], "dailyCreditLimit": n}`; read `code` from `redirectUrl`; `POST /v1/oauth/token` form `grant_type=authorization_code&code&redirect_uri&code_verifier&resource&client_id`.

## Validation rules

- `response_type` must be `code`; PKCE `S256` is required; `plain` or a missing method is `invalid_request`.
- `resource` is required on authorize and on the code exchange and must equal `MCP_RESOURCE_URL` after canonicalisation (lowercase scheme and host, no default port, no trailing slash). On refresh it is optional and validated when present, unless `OAUTH_REQUIRE_RESOURCE_ON_REFRESH=true`.
- Redirect URIs match exactly. Loopback URIs (`http://localhost`, `http://127.0.0.1`, `http://[::1]`) match with any port. Registration accepts only `https` and loopback URIs, without fragments or credentials.
- Repeated parameters are refused. `state` is at most 1024 characters. An empty `scope` requests the default set.
- Client documents must contain `client_id` equal to their URL, `client_name` and valid `redirect_uris`, and must either allow `none` (as `token_endpoint_auth_method` or in `token_endpoint_auth_methods_supported`) or name `private_key_jwt` with an `https` `jwks_uri`. A document that names `private_key_jwt` with a `jwks_uri` becomes a key client; one that names it without a `jwks_uri` but supports `none` stays public. Inline `jwks` is not used.
- Client authentication: public clients send `client_id` and no secret; confidential clients may use Basic or `client_secret_post`; key clients send a `private_key_jwt` assertion (below). Each client uses exactly its own method, and a request that combines two methods is `invalid_request`. Blocked clients get `invalid_client`.

## Scope ceiling

Every client has a ceiling, `mcp_clients.allowed_scopes` (ASVS V10.4.11). `NULL` (the default) allows every scope; otherwise it lists at least one of the fourteen scopes. Holders of `integrations.manage` set it with `PUT /v1/admin/integrations/clients/{id}/scopes` and a reason, after a recent re-authentication (ADR 0086), and it is audited as `integrations.client.scopes_changed` with the previous and new ceiling. Manual clients can be created with one.

- Authorization: requested scopes above the ceiling are dropped from the consent request; when none is left the client receives `invalid_scope`.
- Consent: approval re-checks the ceiling under the client lock, so a ceiling lowered while the page was open answers `422 scope_not_allowed`.
- Tokens: the code exchange and every refresh issue only scopes under the ceiling; a refresh that asks for more is `invalid_scope`, a grant with nothing left is `invalid_grant`. Bearer authentication intersects the grant's scopes with the ceiling too.
- Lowering the ceiling narrows every live grant of the client in the same transaction; a grant with no scope left is revoked (`scope_ceiling`). Narrowed grants keep their refresh tokens and lose the removed scopes on their next request, because the cached principal is dropped before and after the commit. Raising the ceiling never widens a grant; the user consents again.

## `private_key_jwt`

Client ID Metadata Document clients that hold a key pair authenticate at the token and revocation endpoints with an RFC 7523 assertion: `client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-bearer` and `client_assertion` (at most 8 KiB; `client_id` is optional and must match).

- Algorithms: ES256 (P-256), RS256 (2048 bits or more) and EdDSA (Ed25519). `none`, HS256 and every other algorithm are refused before any key is fetched.
- Keys: fetched from the document's `jwks_uri` only through `SafeHttpClient` (10 seconds, 64 KiB), cached in Redis for 5 minutes to 1 hour from `Cache-Control`. Every fetch, the first included, holds a per-URI lock for a minute, so a URI is fetched at most once a minute; when no key matches the `kid` the set is fetched again under the same lock. A set that cannot be fetched or parsed is cached as unavailable for a minute and refuses the client without another fetch. A key must match the algorithm's type and curve and carry no private members; its `alg`, `use` and `key_ops`, when present, must allow the signature. Without a `kid` exactly one key may match.
- Header: `typ`, when present, is `client-authentication+jwt` or `JWT`.
- Claims: checked before any key set fetch on the unverified token and again after the signature. `iss` and `sub` equal the `client_id`, `aud` is the issuer identifier as a single string (an array or the token endpoint is refused, rfc7523bis), `iat` is not in the future, `exp` has not passed, at most five minutes lie between them (five seconds of leeway) and `jti` (at most 256 characters) is single use: its hash is claimed in Redis until the assertion expires.
- Every failure is `401 invalid_client` with the RFC 6749 body and `Cache-Control: no-store`. A key client cannot fall back to public authentication, and a public client cannot send an assertion.

## Scopes and consent

| Scope              | Label on the consent page       | Preselected | Spends credits |
| ------------------ | ------------------------------- | ----------- | -------------- |
| `catalog:read`     | Browse topics                   | yes         | no             |
| `skills:read`      | Read styles and skills          | yes         | no             |
| `videos:read`      | See your videos                 | yes         | no             |
| `videos:create`    | Create videos                   | no          | yes            |
| `videos:manage`    | Manage your videos              | no          | no             |
| `credits:read`     | See your credits                | yes         | no             |
| `knowledge:read`   | See your knowledge sources      | no          | no             |
| `knowledge:write`  | Add knowledge sources           | no          | no             |
| `memory:read`      | See your memories               | no          | no             |
| `memory:write`     | Propose memories                | no          | no             |
| `publishing:read`  | See your connected accounts     | no          | no             |
| `publishing:write` | Draft and publish posts         | no          | yes            |
| `studio:read`      | See your Studio projects        | no          | no             |
| `studio:write`     | Edit and export Studio projects | no          | yes            |

The consent view lists only the requested scopes; preselected ones are ticked, every scope can be unticked and at least one must remain. The grant stores exactly the approved scopes. The first signed-in user who opens a pending request owns it; approve and deny consume it. Re-consenting to a client with a live grant updates that grant and revokes its old refresh tokens. A user may connect at most `integrations.max_clients_per_user` clients.

## Tokens

| Token              | Format                                                                                                                       | Lifetime                                                                       | Storage                          |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ | -------------------------------- |
| Authorization code | 256-bit random                                                                                                               | 60 s, single use                                                               | SHA-256 in Redis                 |
| Access token       | EdDSA JWT, header `typ: at+jwt`, claims `iss`, `sub`, `aud` (MCP resource), `client_id`, `scope`, `gid`, `iat`, `exp`, `jti` | `OAUTH_ACCESS_TOKEN_SECONDS` (3600)                                            | not stored                       |
| Refresh token      | 256-bit random                                                                                                               | idle `OAUTH_REFRESH_IDLE_DAYS` (30), absolute = grant (`OAUTH_GRANT_DAYS`, 90) | SHA-256 in `mcp_refresh_tokens`  |
| API key            | `mtl_<8 lowercase letters or digits>_<43 base64url>`                                                                         | optional expiry, at most one year                                              | SHA-256 and prefix in `api_keys` |

Access tokens use the API's signing key ring, but the API verifier rejects them (different audience, type and claims) and the MCP verifier rejects API session tokens. Refresh rotation follows sessions: reuse within 10 seconds is `invalid_grant` without revocation, later reuse revokes the grant.

`IntegrationsService.authenticate_bearer` verifies an access token (signature, issuer, audience, type, expiry with five seconds of leeway, jti and grant deny keys, then grant liveness from a 60-second Redis cache: not revoked or expired, client not blocked, user active) or an API key (hash lookup, not revoked or expired, user active, also cached for 60 seconds). `last_used_at` is written at most once a minute per grant or key.

## Revocation

- `POST /v1/oauth/revoke` with a refresh token revokes the grant (`client`); with an access token it denies that `jti` until it expires. Unknown tokens and tokens of another client return 200 and change nothing.
- Users disconnect a client in `settings/integrations` (`user`). Admins block a client, which revokes all its grants (`client_blocked`), or lower its scope ceiling, which revokes the grants left without a scope (`scope_ceiling`). A replayed code or refresh token revokes its grant (`reuse_detected`).
- A deletion request revokes all grants and keys of the user (`user_deleted`); the purge deletes them. A suspended user is refused within 60 seconds by the liveness cache.
- Signing out everywhere, changing or resetting the password and setting the first password publish `sessions.revoked_everywhere`; the `integrations.revoke_after_sessions_revoked` task revokes every grant, refresh token and key of the user (`user`), as for a suspension.
- Every revocation writes the Redis deny key before the database commit.

## Daily credit limits

Each grant has `daily_credit_limit`, chosen on the consent page (default `integrations.default_daily_credit_limit`, clamped to `integrations.max_daily_credit_limit`) and editable in settings. API keys use their own limit or the default. Spending tools call `reserve_spend` in the transaction that reserves the credits: the remaining amount is the limit minus the reserved and committed credits of the principal in the last 24 hours, excluding the reference being reserved, and `DailyLimitExceededError(remaining)` aborts the transaction. Generation settles job rows through `job_settlement_hooks` in the transaction that commits or releases the job's credits. Publishing settles publication rows through `publication_settlement_hooks` (registered as `integrations` by `hooks.py`), which `transitions.move_publication` calls in the transaction of every move to `completed`, `partially_failed`, `failed` or `cancelled` with the charged credits plus the credits still held by unresolved targets; a total of 0 releases the row. A reserved row older than 24 hours no longer counts, so a missed settlement never blocks a user.

A target whose spend changes after its publication settled is tracked on its own row: the `changed` target spend hook (`TargetSpendChange`: the spend the publication counted for the target before, the spend after, and whether it is still held) runs in the transaction of every such move, that is a retry, a final release of an unknown target, an unknown target found published or failed by reconciliation and an unknown target the user marks published. When the publication's `integration_usage` row is `committed`, the first change takes the target's earlier spend out of that row and records the new spend as a `publication_target` row for the same grant or key (reserved while held, then committed or released); later changes update that row. So the rolling 24-hour total always equals what was charged plus what is still held, and an unknown target that is retried or released is never counted twice. A change before the first settlement is covered by the publication's reservation. Each settlement passes the charge of every target that no longer holds credits, which settles those rows. Retries and resolutions happen in the web app as the user's own actions, so a retry of a publication an assistant made is recorded against that MCP connection's daily limit but never refused by it: the limit gates what the assistant spends, and the assistant's next spend sees the smaller remainder.

## Retention

The daily `integrations.purge_expired` task deletes refresh tokens 30 days after their absolute expiry, grants and API keys 90 days after expiry or revocation, dynamic clients without grants that were unused for 90 days, and usage rows after 400 days. The users purge hook deletes keys, grants and usage rows; the data export includes grants (client name, scopes, limit, dates) and keys (name, prefix, scopes, dates) without hashes.

## What Claude and ChatGPT use

- Claude (web, desktop, mobile) uses the CIMD client `https://claude.ai/oauth/mcp-oauth-client-metadata` with redirect `https://claude.ai/api/mcp/auth_callback`; Claude Code uses `https://claude.ai/oauth/claude-code-client-metadata` with loopback redirects. Without CIMD, Claude registers through DCR on every fresh connection.
- ChatGPT uses `https://chatgpt.com/oauth/client.json` (redirect `https://chatgpt.com/connector_platform_oauth_redirect`) when `iss` is returned, as it is here; it asks for `offline_access` to receive refresh tokens.
- All three documents are verified by default (`MCP_VERIFIED_CLIENT_IDS`).

## Not supported

JWT client authentication other than `private_key_jwt` for metadata document clients (`client_secret_jwt`, inline `jwks`, assertions for dynamic or manual clients), the `client_credentials` and JWT bearer grants, OpenID Connect (ID tokens, UserInfo, discovery), the implicit and hybrid flows, PKCE `plain`, and browser-based clients that need CORS on the token endpoint.
