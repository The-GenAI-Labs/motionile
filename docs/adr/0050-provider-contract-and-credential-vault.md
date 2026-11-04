# 50. Provider contract and credential vault

- Status: Accepted
- Date: 2026-11-03
- Refines: [ADR 0007](0007-official-apis-only-for-publishing.md)

## Context

Twelve platforms differ in authentication, upload mechanics, limits and failure modes, yet the engine must treat them uniformly: resume uploads, classify errors, never retry blindly and keep tokens secret. Twelve ad-hoc integrations would each reinvent retry rules, token handling and logging hygiene.

## Decision

- Every platform implements `PublisherProvider` (`connect`, `refresh`, `validate`, `limits`, `prepare`, `upload`, `publish`, `fetch_status`, `revoke`, `classify_error`; OAuth providers add `authorization_url`). A `ProviderDescriptor` declares kind, outbound host allowlist, PKCE use, variants, credential fields, whether the user picks among several accounts and whether revocation exists. Providers register themselves in `provider_registry` when `providers/__init__.py` imports them.
- Providers are built per request from an explicit `ProviderConfig` and an HTTP client limited to the descriptor's allowlist (`SafeHttpClient`, private addresses refused, redirects revalidated). They never read settings or the environment. User-supplied sites (WordPress, Ghost) use no allowlist but pass `normalize_site_url` and a redirect guard.
- Failures are values: providers raise `ProviderCallError` or `ProviderRejectedError`, and `classify_error(error, stage)` turns any exception into a `ClassifiedError` (`auth`, `rate_limited` with a retry time, `validation`, `transient`, `rejected`, plus `ambiguous`) using per-platform `error_rules` tables. The engine decides what to do, never the provider.
- Progress is data: `UploadHandle` (state, bytes sent, completed) is serialized into `publication_targets.state` after every step by a `CheckpointSink`, so a restarted task resumes.
- Credentials live only in `account_credentials`, sealed by `CredentialVault` with AES-256-GCM from the Phase 2 key ring, the account ID as associated data and a recorded key version. Rows are re-encrypted lazily when read under an older key. Tokens are `SecretStr`, redacted in `repr`, scrubbed by value from logs, errors and audit metadata, and never returned by any endpoint.
- Platform specs (limits, counting method, rate limits, required settings, API version, source URLs, verification date) are data in `platform_specs`, seeded from reviewed files and admin-editable, so a limit change is not a deployment.

## Consequences

- Adding a platform is a provider module, a scope set, a spec seed, a fixture test and a flag; the engine is untouched.
- One error classification table per platform drives retries, rescheduling, `unknown` handling and account expiry, which makes the behaviour testable per platform.
- A provider cannot reach a host outside its allowlist, so a malicious platform response cannot steer a request to an internal address.
- Lazy re-encryption means an idle account keeps an old key version until it is read; the secrets runbook says how to count the rows and force them before retiring a key.
