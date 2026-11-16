# Auth operations

## Deploying Phase 4

Follow the existing infrastructure/deployment runbooks. The repository deploys staging from develop, so the phase branch targets develop; there is no staging branch. Apply 20261015_0003 before starting the API/worker. It creates seven auth/identity tables, seeds user/admin/super_admin and adds users foreign keys to audit_log and idempotency_records. Downgrade removes these additions and their auth data; follow backup and rollback procedures.

Upload owner parameters through infra/scripts/put-parameters.sh to the environment's SSM prefix. Never place secrets in OpenTofu, committed files, logs or shell history. deploy/parameters.csv is authoritative.

| Parameters                                                           | Required value                                                                       |
| -------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| AUTH_JWT_KEYS                                                        | JSON map of kid to base64 random 32-byte Ed25519 private seed                        |
| AUTH_JWT_CURRENT_KID                                                 | Entry in that ring                                                                   |
| AUTH_JWT_ISSUER, AUTH_JWT_AUDIENCE                                   | Environment-specific HTTPS API issuer and audience                                   |
| AUTH_COOKIE_DOMAIN                                                   | Shared web/API cookie domain; avoid overlap across environments                      |
| AUTH_WEB_ORIGIN, AUTH_API_ORIGIN                                     | Exact HTTPS origins with no path/trailing slash; web origin must be CORS-allowlisted |
| AUTH_OTP_PEPPER, AUTH_CSRF_SECRET                                    | Independent random secrets, at least 32 characters                                   |
| AUTH_HIBP_ENABLED                                                    | true                                                                                 |
| AUTH_GOOGLE_CLIENT_ID, AUTH_GOOGLE_CLIENT_SECRET                     | Google web OAuth client                                                              |
| AUTH_GITHUB_CLIENT_ID, AUTH_GITHUB_CLIENT_SECRET                     | GitHub OAuth app                                                                     |
| AUTH_MICROSOFT_CLIENT_ID, AUTH_MICROSOFT_CLIENT_SECRET               | Microsoft app registration                                                           |
| NOTIFICATIONS_EMAIL_BACKEND                                          | ses                                                                                  |
| NOTIFICATIONS_SENDER, NOTIFICATIONS_SES_REGION                       | Verified sender and SES region                                                       |
| NOTIFICATIONS_WHATSAPP_TOKEN, NOTIFICATIONS_WHATSAPP_PHONE_NUMBER_ID | Meta system-user token and sending number ID                                         |
| NOTIFICATIONS_WHATSAPP_TEMPLATE, NOTIFICATIONS_WHATSAPP_LANGUAGE     | Approved authentication template and language                                        |
| NOTIFICATIONS_WHATSAPP_NOTICE_TEMPLATE                               | Approved utility/security template with one body parameter                           |
| NOTIFICATIONS_WHATSAPP_API_VERSION                                   | Supported pinned Graph version                                                       |

SES_CONFIGURATION_SET is infrastructure-owned and passed to SES v2 sends. The instance role supplies AWS credentials. Confirm SES identity/configuration-set IAM scopes, domain verification/DKIM and sandbox recipient restrictions. Workers need the existing ENCRYPTION_KEYS to decrypt queued messages.

## Provider consoles

Create separate clients per environment with these exact redirects, replacing the origin:

- Google: <api-origin>/v1/auth/oauth/google/callback
- GitHub: <api-origin>/v1/auth/oauth/github/callback
- Microsoft: <api-origin>/v1/auth/oauth/microsoft/callback

Google uses openid email profile; GitHub uses read:user user:email; Microsoft uses openid email profile for organizational and personal accounts. Configure Microsoft's xms_edov optional claim when organizational automatic email linking is required. Without trustworthy email verification, sign in another way and link from settings. No offline-access or write permissions are needed.

All outbound traffic uses SafeHttpClient and per-provider host allowlists in core/resources.py. No issuer URL from an unverified token is fetched.

Approve a Meta AUTHENTICATION template with a six-digit body substitution and OTP COPY_CODE button. Sending uses body text plus a button component with sub_type=url, index=0 and the same code. The unit contract test asserts the complete request shape. Configure matching language/template names. Approve a separate utility template with one body text parameter for Motionile security notices. See [Meta's official template example](https://www.postman.com/meta/whatsapp-business-platform/request/6vkv46u/create-authentication-template-w-otp-copy-code-button). Provider acceptance does not prove recipient delivery.

## Local verification

Run the Compose development stack and migrations. Fake mode queues encrypted jobs; worker-default must run for OTP delivery. The fake inbox is available only in local/CI fake mode. Root API helpers carry Secure cookies explicitly over local HTTP; browser flows require HTTPS.

For Mailpit, use local APP_ENV and PROVIDERS_MODE=live, NOTIFICATIONS_EMAIL_BACKEND=smtp, NOTIFICATIONS_SMTP_HOST=mailpit inside containers (localhost from the host), port 1025 and STARTTLS false. Use Cloudflare dummy Turnstile credentials with matching action/hostname. SMTP username/password are optional local settings. Open http://localhost:8025 and inspect HTML and plain text for every template: readable monochrome layout, code and Motionile signature. The fake inbox is unavailable in live mode.

Run pnpm verify, pnpm test:integration and the root e2e/security suites. AUTH_LOAD_ACCOUNTS is a securely injected JSON array of preverified identifier/password objects, one per VU (five smoke, fifty full). Run bash tests/load/run-smoke.sh auth against local/CI fake mode only. The full profile needs an isolated load-environment override for the shared source IP's login quota; preserve per-session refresh limits. The scenario refreshes every three seconds and retains common p95<300ms, failure<1%, checks>99% thresholds.

## Key rotation

1. Add a new random seed under a new kid to AUTH_JWT_KEYS on every instance, retaining the old seed and current kid.
2. Switch AUTH_JWT_CURRENT_KID and roll every API instance. Confirm public JWKS contains both keys and new tokens use the new kid.
3. Wait at least 905 seconds after the last old-key issuer stops, plus the five-minute JWKS cache duration.
4. Remove the old seed and roll again. Never reuse a kid for a different seed.

OTP pepper rotation invalidates outstanding codes. CSRF secret rotation invalidates existing CSRF values until fresh sign-in. Retain AES-GCM key versions until their queued jobs drain.

## Sign out everyone

Use it when every session must end at once: a leaked `AUTH_JWT_KEYS` or CSRF secret, a stolen database or Redis copy, or a compromised web deployment (ASVS V7.4.5). One user is signed out from the admin panel instead (`POST /v1/admin/users/{userId}/sign-out`).

1. If the signing key leaked, rotate it first ([Key rotation](#key-rotation) and [secrets-rotation.md](secrets-rotation.md#3-jwt-signing-key-phase-4)): access tokens signed with the old key stop verifying, and the script below ends the refresh tokens.
2. Count what would be revoked (writes nothing). The script runs in `worker-default`, which has the runtime database role and Redis but never the owner URL (`migrate` only gets that during a deployment):

   ```bash
   /srv/motionile/bundle/scripts/compose.sh run --rm --no-deps worker-default python -m motionile.scripts.sign_out_everyone
   ```

   Expected result: `sign-out-everyone: dry run: <F> session families of <U> users would be revoked; ...`.

3. Revoke, with the incident issue in the reason (at most 200 characters, no secrets) and your handle as the operator (1 to 100 letters, digits or `. _ @ + -`, for example your work email):

   ```bash
   /srv/motionile/bundle/scripts/compose.sh run --rm --no-deps worker-default python -m motionile.scripts.sign_out_everyone \
     --confirm-sign-out-everyone --reason 'incident #<ISSUE>: <short cause>' --operator '<YOUR_HANDLE>'
   ```

   In batches of 500 families it writes the Redis deny key of each family (`auth.revoked`, 905 seconds) and removes its re-authentication proof before the transaction that marks the sessions revoked (`revoke_reason` `admin`) commits, so a family's access token stops working at once. Only families that started before the run are revoked; users who sign in again afterwards keep their new session. Before the first batch it writes the `audit_log` row `auth.sessions.sign_out_everyone_started` (actor `system`, reason, operator, whether integrations are revoked), so a run that dies halfway is still on record; at the end it writes `auth.sessions.signed_out_everyone` with the counts, reason and operator, and prints `sign-out-everyone: revoked <F> session families of <U> users; ...`.

4. MCP connections: by default the script publishes `sessions.revoked_everywhere` for every user it signed out, so `worker-default` revokes their MCP grants (with refresh tokens) and API keys through the same task as "Sign out everywhere" (`integrations.revoke_after_sessions_revoked`, revoke reason `user`). Watch `compose.sh logs --follow worker-default` until the `events.dispatch` tasks finish. Pass `--keep-integrations` when only web sessions are affected (for example a CSRF secret leak), so scripts and assistants keep working. A user who holds MCP grants or API keys but had no live web session is not reached: after a signing key leak, rotating `AUTH_JWT_KEYS` already invalidates every MCP access token, and an admin blocks a suspicious client in **Admin → Integrations**, which revokes every grant of that client.
5. Verify: the dry run of step 2 reports `0 session families`, `GET /v1/auth/me` with an old cookie answers `401`, and **Admin → Audit logs** shows both rows. Users sign in again; nothing else is lost. Running the script twice is harmless: the second run revokes nothing and writes two more audit rows. A `started` row without its `signed_out_everyone` row means the run stopped: run step 3 again.

## Multi-factor authentication resets

A user who lost both the authenticator and every recovery code asks through the contact form. Prove identity at the level of enrolment before resetting (ASVS V6.4.4): the request must come from the account's verified primary contact, and the user signs in with their password or an OTP while support watches the audit log for a fresh `auth.mfa.challenged` entry on the account, which shows they still hold the first factor. For an admin account, a second admin confirms the request out of band.

Reset with `POST /v1/admin/users/{userId}/mfa/reset` and a reason of 1 to 500 characters (needs `users.manage` and an MFA-verified session). The factor and recovery codes are deleted, every session of the user is revoked, `auth.mfa.reset` is audited with the reason and the user gets the `mfa_reset` notice. Record the support ticket in the reason; never paste codes or secrets into it.

The reset refuses two cases before it looks at the factor. `409 mfa_self_reset_forbidden`: nobody resets their own factor; an admin who lost theirs asks another admin. `403 mfa_reset_forbidden`: the target holds the `super_admin` role and the caller does not, or the target holds an admin permission the caller lacks; ask an admin whose permissions cover the target's (a super admin covers everyone). Neither refusal changes the account or writes `auth.mfa.reset`.

A user who reports `429` on the MFA step has had ten wrong codes in the last hour, from any ticket or from disable and recovery-code replacement. `Retry-After` shows the seconds left; the budget is not reset by support. Repeated lockouts with `auth.mfa.failed` audits the user does not recognise mean the password is known to someone else: ask the user to reset it, and force a sign-out from the admin panel.

Enrolment needs no admin permission, so an admin without a factor can always enrol from **Settings → Security**. An admin who lost the factor needs another MFA-verified admin with `users.manage` whose permissions cover theirs to reset it; a super admin needs another super admin, so keep at least two enrolled super admins. `auth.mfa_required_for_admins` is changed only through the admin settings API, which itself needs an MFA-verified admin session.

## Troubleshooting and staging acceptance

Use request IDs and auth audit events. Never paste codes, tokens or passwords into logs. Access logs omit queries and use route templates; uvicorn runs with `--no-access-log`, and a filter on `uvicorn.access` replaces the query of the OAuth callback paths (`/v1/auth/oauth/*/callback`, `/v1/publishing/oauth/*/callback`) with `[REDACTED]` should it ever be enabled; verbose third-party HTTP logging is suppressed. refresh_conflict indicates competing refresh calls; refresh_reused revokes the entire family and requires sign-in. Redis failures fail closed for auth protections.

Observe notification retries on the default queue. After-commit enqueue has the crash window described in ADR 0014; resend is the recovery path. Do not manually replay captured OTP payloads.

After staging deploys, check health/readiness, JWKS, registration with a real delivered SES code, verification, me, refresh and logout. Test each real OAuth client and security notices; inspect SES/WhatsApp delivery evidence. Record deployment SHA and results in the PR. Local tests do not replace these environment-dependent acceptance checks.

## Frontend deployment verification

Set the Vercel API and site origins, Turnstile site key, and matching AUTH_JWT_ISSUER and AUTH_JWT_AUDIENCE. Leave NEXT_PUBLIC_JWKS_URL unset to use the public API JWKS path, or configure its explicit server-reachable URL. Keep AUTH_COOKIE_DOMAIN empty on localhost and set the shared staging domain on deployed instances.

For container builds, pass NEXT_PUBLIC_TURNSTILE_SITE_KEY and the optional NEXT_PUBLIC_JWKS_URL as Docker build arguments alongside the site and API origins. Public values are compiled into the frontend; changing only runtime environment variables does not update them. Set AUTH_JWT_ISSUER and AUTH_JWT_AUDIENCE in the running web container.

Browser CI uses the HTTPS reverse proxy and AUTH_TEST_ACCESS_SECONDS=75 with fake providers. Never configure this test override on staging or production; startup rejects it. After deploying Phase 5, register a staging account through real email OTP, sign out and back in, wait for silent refresh, revoke another session, and check account linking. CI and local fakes do not replace this real-delivery acceptance check.
