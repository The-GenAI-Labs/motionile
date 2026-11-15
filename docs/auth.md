# Authentication

Motionile serves its authentication API under /v1/auth. The generated contract records response models, cookie security, rate policies, Turnstile actions, CSRF requirements and error codes. Users owns users, user_contacts and user_preferences; access owns roles, user_roles, permissions and role_permissions; auth owns credentials, oauth_identities, sessions, mfa_factors and mfa_recovery_codes; notifications owns delivery.

Authorization resolves effective permissions from current database assignments through a Redis cache. Role and permission mutations invalidate affected entries, so changes apply to existing sessions immediately. The access token's roles claim is a display hint and never authorizes a request.

## Request protection and cookies

Clients send an allowlisted Origin on unsafe requests. Authenticated unsafe requests copy \_\_Secure-mo_csrf into X-CSRF-Token. Refresh validates CSRF against the refresh token's family and works with an expired access token. OAuth linking also requires this header when starting the flow. Callback linking checks the initiating user and family.

All cookies are Secure, including local development. Browser tests need HTTPS; API tests explicitly retain cookies on a local HTTP stack.

| Cookie            | Domain                   | Path     | HttpOnly | SameSite | Lifetime                                |
| ----------------- | ------------------------ | -------- | -------- | -------- | --------------------------------------- |
| __Secure-mo_at    | Configured shared domain | /        | Yes      | Lax      | 900 seconds                             |
| __Secure-mo_rt    | API host                 | /v1/auth | Yes      | Strict   | Remaining idle lifetime, at most 7 days |
| __Secure-mo_vt    | API host                 | /v1/auth | Yes      | Strict   | 600 seconds                             |
| __Secure-mo_csrf  | Configured shared domain | /        | No       | Lax      | Browser session                         |
| __Secure-mo_auth  | Configured shared domain | /        | No       | Lax      | 900 seconds                             |
| __Secure-mo_oauth | API host                 | /v1/auth | Yes      | Lax      | 600 seconds                             |
| __Secure-mo_mfa   | API host                 | /v1/auth | Yes      | Strict   | 300 seconds                             |

Every cookie uses the `__Secure-` prefix; `__Host-` fits none of them, because the shared cookies need `Domain` and the API-only ones `Path=/v1/auth` (ADR 0091). The CSRF and hint cookies were `mo_csrf` and `mo_auth` before Phase 19: the API reads the CSRF cookie under the new name first and the old one second, the web app does the same for both, and every response that writes a new name clears the old one, so a browser moves over at its next refresh. The fallback is removed in a later release, at least one access-token lifetime after production runs Phase 19. __Secure-mo_auth contains access expiry as a UI hint and grants no authority. The separate OAuth cookie survives a provider redirect; see ADR 0016. Logout clears cookies using their original scopes. Verification tickets and OTPs never appear in URLs.

## Registration and contact verification

```mermaid
sequenceDiagram
    participant C as Client
    participant A as Auth API
    participant D as Postgres
    participant R as Redis
    participant W as Worker
    C->>A: POST register + Origin + Turnstile
    A->>A: Normalize identifier, validate and hash password
    A->>D: Create pending user and credential if unclaimed
    A->>R: Store OTP HMAC (5m) and ticket (10m)
    A->>D: Commit user and audit
    A->>W: Queue encrypted delivery after commit
    A-->>C: 202 masked challenge and ticket cookie
    W-->>C: Code or account-exists notice
    C->>A: POST verify with code and ticket
    A->>R: Atomically consume verify_contact challenge
    A->>D: Activate user/contact, assign role, create family
    A-->>C: 200 masked user and session cookies
```

Existing verified contacts receive the same response shape and an account-exists notice. Ghost challenges preserve request responses without permitting authentication. A valid ticket can resend after its original code expires. OTPs are six digits, HMAC-bound to purpose and destination, expire in five minutes and permit five attempts. Ticket metadata lasts ten minutes; resending invalidates the old challenge and ticket.

## Password login, OTP login and resend

```mermaid
sequenceDiagram
    participant C as Client
    participant A as Auth API
    participant R as Redis
    participant D as Postgres
    C->>A: POST login with identifier/password and Turnstile
    A->>A: Argon2id verify, including dummy hash when unknown
    A->>R: Check identifier lockout
    alt Valid active account
        A->>D: Rehash if needed; create family and audit
        A-->>C: 200 user and cookies
    else Valid unverified contact
        A->>R: Issue verification challenge
        A-->>C: 403 verification_required with ticket and challenge
    else Invalid or locked
        A->>R: Count failures; ten/hour locks passwords for 15m
        A-->>C: 401 invalid_credentials
    end
    C->>A: POST otp/request with identifier and Turnstile
    A->>R: Issue login-purpose challenge and ticket
    A-->>C: Always 202 masked challenge
    Note over A,D: Send code only to an active verified contact
    C->>A: POST otp/resend with ticket after cooldown
    A->>R: Replace challenge and ticket
    A-->>C: 202 new ticket
    C->>A: POST otp/verify with code and ticket
    A->>R: Consume challenge once
    A->>D: Create family and audit
    A-->>C: 200 user and cookies
```

Passwords are checked exactly as typed: leading and trailing spaces are kept, never trimmed. A password that is mostly the product name is refused with `password_policy`: after removing every case-insensitive occurrence of the context words in `CONTEXT_WORDS` (`core/security/passwords.py`, currently `motionile`), at least ten characters must remain. OTP login works during password lockout. Send limits apply across purposes: one/minute and five/hour per destination, fifteen/hour per IP. Suspended users cannot sign in; soft-deleted users are excluded from contact lookup. New passwords contain 10–128 characters. Every new password is first compared, ignoring case, with the 10,000 most common passwords of the SecLists `10k-most-common.txt` list shipped in `core/security/data/common-passwords.txt` (MIT, source and checksum in [`security/licenses.md`](security/licenses.md)); a match is `password_breached` without any outbound request, so a common password is refused even when Have I Been Pwned is unavailable or in fake mode. Live mode then sends only the first five SHA-1 hex characters to the padded HIBP range API; an unavailable service logs a safe warning and fails open for passwords outside the local list. Fake mode performs no outbound breach lookup.

## Rotation, session reads and revocation

```mermaid
sequenceDiagram
    participant C as Client
    participant A as Auth API
    participant D as Postgres
    participant R as Redis
    C->>A: POST refresh with refresh cookie and CSRF
    A->>D: Lock user then refresh row FOR UPDATE
    A->>A: Validate family CSRF, status and expiry
    alt Valid unrotated row
        A->>D: Mark rotated; insert successor in same family
        A-->>C: 204 new cookies
    else Rotated at most 10 seconds ago
        A-->>C: 401 refresh_conflict; no revocation
    else Rotated more than 10 seconds ago
        A->>D: Revoke family and audit reuse
        A->>R: Deny family for 905 seconds
        A-->>C: 401 refresh_reused; queue security notice
    else Idle or absolute expiry
        A-->>C: 401 session_expired
    end
    C->>A: GET me or sessions with access cookie
    A->>D: Owner-scoped user/family lookup
    A-->>C: Masked user or cursor-paginated active families
    C->>A: POST logout, logout-all or DELETE sessions/id with CSRF
    A->>D: Owner-scoped family revocation with reason
    A->>R: Deny affected families
    A-->>C: 204; clear cookies if current family revoked
```

The root session ID is its family ID. Successors retain the original 60-day absolute expiry and receive idle expiry min(now + 7 days, absolute). Exactly one concurrent refresh succeeds. A client receiving refresh_conflict should coordinate with the successful request instead of replaying the old token. Every JWT verification checks the Redis denylist. Tokens live 900 seconds with five seconds of leeway, hence the 905-second denylist TTL. Revocation writes Redis before committing; a transaction failure may conservatively deny a family but cannot commit an unprotected revocation.

There is no limit on concurrent session families per account: every sign-in, on any device, starts a new family, and the user sees and revokes them in `settings/security`. Session lifetimes are 15 minutes for the access token, 7 days idle and 60 days absolute for the refresh family. Sessions created through Google, GitHub or Microsoft sign-in are independent of the provider's own session: signing out of the provider does not end the Motionile session, and ending the Motionile session does not sign the user out of the provider. Admins with `users.manage` can force one user to sign out (`POST /v1/admin/users/{userId}/sign-out`); suspension and deletion revoke every family. Session lists show one active leaf per family, root creation time, last use, device label, IP and current flag. Another user's family returns not_found. Public GET jwks.json returns active public Ed25519 keys with a five-minute cache header. The ring supports current and previous kid values; private seeds are never published.

## Password reset, change and first password

```mermaid
sequenceDiagram
    participant C as Client
    participant A as Auth API
    participant R as Redis
    participant D as Postgres
    C->>A: POST password/forgot with identifier and Turnstile
    A->>R: Issue password_reset challenge and ticket
    A-->>C: Always 202 masked challenge
    C->>A: POST password/reset with code, newPassword and ticket
    A->>R: Consume purpose-bound code
    A->>D: Set hash and revoke all families
    A->>R: Deny all families
    A-->>C: 204; clear cookies; queue notice
    C->>A: POST password/change with old/new password and CSRF
    A->>D: Verify old hash, set new hash, revoke other families
    A->>R: Deny other families
    A-->>C: 204; preserve current family; queue notice
    C->>A: POST password/set/request with CSRF
    A->>R: Issue set_password code for primary verified contact
    A-->>C: 202 ticket, only if password absent
    C->>A: POST password/set with code, newPassword, ticket and CSRF
    A->>R: Consume user-bound challenge
    A->>D: Set first hash, preserve current family
    A-->>C: 204; clear ticket; queue notice
```

OTP reset replaces emailed reset links; see ADR 0015. Password reset revokes every family. Change and first-password set preserve only the current family.

## OAuth login, sign-up, link and unlink

```mermaid
sequenceDiagram
    participant C as Browser
    participant A as Auth API
    participant R as Redis
    participant P as Provider
    participant D as Postgres
    C->>A: GET oauth/provider/start with next and intent
    A->>R: Store state, PKCE, nonce, browser binding, next and intent (10m)
    A-->>C: 302 provider URL and browser cookie
    C->>P: Authorize minimal scopes with S256 challenge
    P-->>C: Redirect to configured callback with code and state
    C->>A: GET callback with browser cookie
    A->>R: Consume state once and check browser/provider binding
    A->>P: Exchange code with verifier; validate identity
    alt Link intent
        A->>D: Require original user/family; attach unclaimed identity
    else Existing identity
        A->>D: Sign in identity owner
    else Verified email matches verified contact
        A->>D: Attach identity and sign in contact owner
    else New verified email
        A->>D: Create active user/contact without password; sign in
    end
    A-->>C: Configured web origin plus next, or login?error=oauth_failed
    C->>A: DELETE oauth/provider with session and CSRF
    A->>D: Require another password, provider or verified-contact OTP method
    A-->>C: 204
```

Google requires email_verified; GitHub requires the primary verified email. Microsoft requires the personal tenant or xms_edov=true. Unverified organizational email cannot create or auto-link an account. OIDC checks signature, issuer, audience, authorized party, nonce and expiry. Microsoft subjects include the tenant ID to prevent cross-tenant subject collisions. Microsoft JWKS key issuers are bound to token tenants, following [Microsoft's guidance](https://learn.microsoft.com/entra/identity-platform/access-tokens). Keys cache for one hour and refresh on unknown kid. Callback failure exposes only oauth_failed. Redirect targets always use configured origins and validated relative paths.

## Multi-factor authentication

Decision: [ADR 0081](adr/0081-totp-multi-factor-authentication.md). The factor is TOTP (RFC 6238: SHA-1, six digits, 30-second steps, one step either side). The 160-bit secret is encrypted with AES-GCM under ENCRYPTION_KEYS, with associated data binding the user and the purpose, and re-sealed under the active key on its next use. `last_used_step` refuses any code at or before the last accepted step, so each code works once. Recovery codes are ten codes of ten characters from an alphabet without 0, 1, i, l and o, shown once as `xxxx-xxxx-xx`, accepted in any case with or without separators and stored only as argon2id hashes.

```mermaid
sequenceDiagram
    participant C as Client
    participant A as Auth API
    participant R as Redis
    participant D as Postgres
    C->>A: First factor (login, OTP verify, contact verify or OAuth callback)
    A->>D: Confirmed factor for the user?
    alt Enrolled
        A->>R: Store SHA-256 of MFA ticket (5m)
        A->>D: Commit the path's own writes and audit auth.mfa.challenged
        A-->>C: 403 mfa_required and __Secure-mo_mfa (OAuth: 302 /login/mfa?next=)
        C->>A: POST mfa/verify {code, method} with ticket cookie
        A->>D: Check TOTP step or consume recovery code
        A->>R: Consume ticket once (5 wrong codes burn it)
        A->>D: Create family with mfa_verified_at
        A-->>C: 200 user, session cookies, ticket cookie cleared
    else Not enrolled
        A-->>C: 200 user and session cookies
    end
```

The `mfa_required` problem carries the ticket only in the cookie:

```json
{
  "type": "urn:motionile:problem:mfa_required",
  "title": "Multi-factor authentication required",
  "status": 403,
  "code": "mfa_required",
  "instance": "/v1/auth/login",
  "requestId": "…",
  "mfa": { "methods": ["totp", "recovery"], "expiresIn": 300 }
}
```

`POST /v1/auth/mfa/verify` takes `{code, method}` with `method` `totp` (default) or `recovery`, needs the ticket cookie and an allowlisted Origin, and returns the same body and cookies as login. A wrong code answers `401 invalid_mfa_code`; the fifth wrong code burns the ticket (`401 invalid_challenge`); ten wrong codes for one user in a one-hour window answer `429 rate_limited` across tickets and also stop `disable` and `recovery-codes` for that window. The budget is checked, the code compared and a failure counted under the user row lock, so concurrent requests on many tickets never compare more than ten wrong codes; a correct code neither counts nor resets it. The `429` carries `Retry-After` and `RateLimit-Reset` with the seconds left in the window, `RateLimit-Limit: 10` and `RateLimit-Remaining: 0`. The `auth.mfa.verify` policy allows five requests per ticket in five minutes and 30 per IP an hour. A recovery code sign-in notifies the user. The access JWT carries `mfa: true` for the family, also after refresh.

Signed-in management needs the session cookie, an allowlisted Origin and the CSRF header, under the `auth.mfa.manage` policy:

| Route                                   | Body               | Answer                                                                                                                                                                                                                                                               |
| --------------------------------------- | ------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| GET /v1/auth/mfa                        | none               | `{enrolled, required, recoveryCodesRemaining, confirmedAt}`                                                                                                                                                                                                          |
| POST /v1/auth/mfa/totp/setup            | none               | `{secret, otpauthUri}`; `409 mfa_already_enrolled`                                                                                                                                                                                                                   |
| POST /v1/auth/mfa/totp/confirm          | `{code}`           | `{recoveryCodes}`; marks this family verified, revokes the others, notifies                                                                                                                                                                                          |
| POST /v1/auth/mfa/recovery-codes        | `{code}` (TOTP)    | `{recoveryCodes}`, replacing the old ones; `409 mfa_not_enrolled`                                                                                                                                                                                                    |
| POST /v1/auth/mfa/disable               | `{code, method}`   | 204, notifies; `409 mfa_required_by_role` while an admin permission requires it                                                                                                                                                                                      |
| POST /v1/admin/users/{userId}/mfa/reset | `{reason}` (1–500) | 204 with `users.manage`; revokes every session, audits the reason, notifies; `409 mfa_self_reset_forbidden` for the caller's own account, `403 mfa_reset_forbidden` for a super admin (unless the caller is one) or a user with an admin permission the caller lacks |

`GET /v1/admin/users/{userId}` (`users.read`) returns `mfaEnrolled`, true only for a confirmed factor, read through `motionile.modules.auth.mfa_enrolled`; the web app offers the reset only when it is true.

`required` is true when the user holds a permission the default `user` role lacks and the runtime setting `auth.mfa_required_for_admins` (default true, not public) is on. Then every such permission needs a session with the `mfa` claim, otherwise `403 mfa_enrollment_required`; the permission is checked first. API keys and MCP tokens are unaffected. A password reset revokes every family but never removes the factor, so the next sign-in stops at the challenge. The user purge deletes factors and recovery codes, and the data export lists only `enrolled` and `confirmed_at`. Secrets, codes, recovery codes and tickets never appear in logs, audits, traces or errors; audits record `auth.mfa.*` actions with the user only. Admin resets follow the identity-proofing steps in the [auth runbook](runbooks/auth.md#multi-factor-authentication-resets).

## Recent re-authentication

Decision: [ADR 0085](adr/0085-recent-re-authentication-per-session-family.md). A session family can make sensitive changes for 10 minutes after it signed in or after the user confirmed it is them. The proof is one Redis key per family (`auth.reauthenticated:<familyId>`, 10-minute TTL, time and kind of proof, no secret); refresh keeps it because the family ID does not change, and revoking the family deletes it. Without a current proof the service answers:

```json
{
  "type": "urn:motionile:problem:reauthentication_required",
  "title": "Confirm it is you",
  "status": 403,
  "code": "reauthentication_required",
  "detail": "Confirm your identity again to continue. …",
  "instance": "/v1/auth/mfa/totp/setup",
  "requestId": "…",
  "maxAgeSeconds": 600
}
```

| Needs a recent authentication            | Route                                                                                                                                                                  |
| ---------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Add, promote or remove a contact         | `POST /v1/users/me/contacts`, `PUT /v1/users/me/contacts/{id}/primary`, `DELETE /v1/users/me/contacts/{id}`                                                            |
| Add or remove a sign-in method           | `GET` and `POST /v1/auth/oauth/{provider}/start` with `intent=link`, `DELETE /v1/auth/oauth/{provider}`                                                                |
| Sign out every device, or another device | `POST /v1/auth/logout-all`, `DELETE /v1/auth/sessions/{id}` for a family other than the current one                                                                    |
| Manage the second factor                 | `POST /v1/auth/mfa/totp/setup`, `/totp/confirm`, `/disable`, `/recovery-codes`                                                                                         |
| Connect an MCP client or a script        | `POST /v1/integrations/api-keys`, `POST /v1/oauth/requests/{requestId}/approve` (checked before the pending request is read, so the request survives the confirmation) |
| Change roles                             | `POST /v1/admin/roles`, `PATCH` and `DELETE /v1/admin/roles/{id}`, `POST /v1/admin/users/{id}/roles`, `DELETE /v1/admin/users/{id}/roles/{roleId}`                     |

Signing out of the current session never needs it. Changing the password already needs the current password and setting the first password a code to the primary contact. Every session issued by `AuthService.issue_session` (password, OTP, contact verification, OAuth and MFA sign-in) starts with a `sign_in` proof; a refresh does not renew it. Proofs are written after the transaction that checked them commits (`record_after_commit`), so a failed commit leaves no proof and no spent TOTP step.

The proof must match the account's strongest factor. A user with a confirmed factor confirms only with `totp` or `recovery`; `password` and `otp` answer `403 reauthentication_factor_required` (`methods: "totp,recovery"`) and no code is sent. A user without a factor confirms with `password` or `otp`. A password confirmation follows the sign-in lockout: it is refused with `invalid_credentials` while `auth.lockout` is set for any verified contact of the user, and each wrong password counts into `auth.failures` (10 per hour, then a 15-minute lock and the `password_lockout` notice).

| Route                               | Body                                     | Answer                                                                                                                                                                                                                                                                                                                                         |
| ----------------------------------- | ---------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| GET /v1/auth/reauthentication       | none                                     | `{methods, otpDestination, authenticatedAt, expiresAt, maxAgeSeconds}`; `methods` is `totp` and `recovery` for an enrolled user, otherwise `password` (a credential exists) and `otp` (a primary verified contact); `otpDestination` is set only when `otp` is listed                                                                          |
| POST /v1/auth/reauthentication/code | none                                     | `202` challenge and the `__Secure-mo_vt` ticket; a code with purpose `reauthenticate` to the primary verified contact (email first) under the `auth.otp.send` limits; `403 reauthentication_factor_required`, `409 verified_contact_required`                                                                                                  |
| POST /v1/auth/reauthentication      | `{method, password}` or `{method, code}` | `{authenticatedAt, expiresAt}`; `401 invalid_credentials` (password, compared exactly as typed, also while locked), `401 invalid_mfa_code` (TOTP or recovery code, counted toward the ten-per-hour MFA failure budget, `429` when it is spent), `401 invalid_challenge` (code), `403 reauthentication_factor_required`, `409 mfa_not_enrolled` |

The confirmation routes need the session cookie, an allowlisted Origin and the CSRF header. `POST /v1/auth/reauthentication` uses `auth.reauthenticate` (5 per 15 minutes and 20 per day per user, fail closed). Audits record `auth.reauthenticated` and `auth.reauthentication_failed` with the method only; a wrong or expired code to the primary contact is audited as `{"method": "otp"}`. Using a recovery code sends the `mfa_recovery_used` notice. The web app's API client opens one shared "Confirm it is you" dialog on the problem and retries the request once after a confirmation. The dialog also offers "Sign in again" (sign out, then `/login?next=<page>&reason=reauthenticate`), which is the only way for an account that signs in through a provider and has no verified contact.

`POST /v1/auth/logout-all`, a password change, a password reset and setting the first password publish `sessions.revoked_everywhere` after commit; `integrations` handles it as a task and revokes every MCP grant, refresh token and API key of the user, writing the Redis deny keys before its commit, as on suspension.

## Error codes

Errors use application/problem+json and urn:motionile:problem:<code>. Request IDs vary; masked destinations reflect caller input. No code, password or bearer token appears in errors.

| Status | Codes                                                                                                                                                                                                                                  |
| ------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 400    | turnstile_required                                                                                                                                                                                                                     |
| 401    | unauthenticated, token_expired, invalid_credentials, invalid_challenge, refresh_conflict, refresh_reused, session_expired, invalid_mfa_code                                                                                            |
| 403    | origin_forbidden, origin_not_allowed, csrf_failed, turnstile_failed, verification_required, account_suspended, mfa_required, mfa_enrollment_required, mfa_reset_forbidden, reauthentication_required, reauthentication_factor_required |
| 404    | not_found                                                                                                                                                                                                                              |
| 409    | verification_conflict, password_already_set, verified_contact_required, last_sign_in_method, mfa_already_enrolled, mfa_setup_required, mfa_not_enrolled, mfa_required_by_role, mfa_self_reset_forbidden                                |
| 422    | validation_failed, invalid_identifier, password_policy, password_breached, invalid_redirect                                                                                                                                            |
| 429    | rate_limited, otp_cooldown; use Retry-After and the RateLimit-* headers                                                                                                                                                                |
| 503    | service_unavailable, turnstile_unavailable                                                                                                                                                                                             |

## Notifications and verification

Notification payloads are AES-GCM encrypted before queue insertion. Delivery runs after commit on the default queue, retries failures and prioritizes OTP jobs. The existing after-commit dispatcher has a crash window between commit and queue insertion; ADR 0014 documents this limitation and resend recovery.

The local/CI fake inbox is /v1/_test/inbox/{destination}; deployed apps and exported contracts omit it. Unit tests use fakes and a frozen clock; integration tests use testcontainers; root Playwright tests exercise the API and worker. Root tests wait out real cooldowns. The auth load scenario exercises login and repeated refresh. See the [auth runbook](runbooks/auth.md) for SSM, provider setup, Mailpit, key rotation and staging delivery acceptance.

## Web client

Auth screens are statically rendered with noindex metadata. Protected layouts verify EdDSA access tokens against cached remote JWKS and validate issuer and audience. API requests remain the authoritative authorization check, including the revocation denylist. The proxy uses cookie presence only for navigation and forwards the sanitized requested path to the server guard.

Browser requests attach family CSRF on unsafe methods. A shared promise and Web Lock coordinate refresh; after acquiring the lock, the tab checks both the expiry hint and a non-secret refresh generation marker to avoid rotating twice within one second. Failed refresh clears cached user data and redirects once. The refresh bridge also records a per-tab ten-second attempt guard. BroadcastChannel messages coordinate sign-in, sign-out, expiry and keepalive without transmitting tokens.

OAuth linking uses POST `/v1/auth/oauth/{provider}/start`, returning `{url}` after session and CSRF checks. The browser navigates to that URL. GET start remains the ordinary provider sign-in redirect.

`AUTH_TEST_ACCESS_SECONDS` is restricted to local/CI with fake providers and updates both JWT and cookie lifetimes. Browser CI uses HTTPS because Secure cookie attributes are never relaxed.
