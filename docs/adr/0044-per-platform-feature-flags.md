# 44. Per-platform feature flags

- Status: Accepted
- Date: 2026-11-03
- Refines: [ADR 0007](0007-official-apis-only-for-publishing.md)

## Context

Most publishing platforms need an approved developer application before real users can connect: Google verifies sensitive scopes and audits uploads, Meta reviews each permission, LinkedIn vets organisation access, TikTok reviews the app and then audits Direct Post. Approvals arrive weeks apart and some are rejected on the first try. The code for every platform ships together in Phase 11, so a single on-off switch would either hide working platforms or expose ones that cannot work yet. Several platforms (Dev.to, Hashnode, WordPress, Ghost, X) need no review at all and should be usable first.

## Decision

- Each platform has its own feature flag `publishing.<platform>`, created disabled by `seed_platform_specs`. The existing global flag `publishing.enabled` stays the master switch.
- A platform is available to a user only when three conditions hold: its `platform_specs` row is `is_enabled`, `publishing.enabled` is on for the user and `publishing.<platform>` is on for the user. `PlatformFlagGate` evaluates the flags for the connect endpoints, for validation and for publishing.
- An unavailable platform answers `409 platform_not_enabled`; `GET /v1/publishing/platforms` reports availability per caller and the web app shows "coming soon". A platform without a configured client answers `503 platform_not_configured`.
- The flags support the usual percentage and role rollout, so a platform is enabled first for the reviewer test account (the Meta, TikTok and Google reviews are recorded against production with publishing enabled for that account only), then for everyone.
- Seeding never enables a spec or a flag. Enabling after approval is an operator action recorded in the audit log ([`runbooks/publishing-operations.md`](../runbooks/publishing-operations.md)).

## Consequences

- Staging can run Dev.to, Hashnode, WordPress, Ghost and X while the other platforms wait for review, and production can follow the order in which approvals land.
- Reviewers see the real product behind a flag instead of a special build.
- Three switches can disagree, so the operations runbook lists the exact order and a checklist, and the platform list endpoint reports what blocks a platform.
- Availability is checked when a publication is validated and published. A publication that was already published or scheduled keeps running if a flag is turned off afterwards; to stop it the owner cancels it while it is scheduled, or an operator reprocesses or waits for its targets. Turning a flag off is not an emergency stop for work in flight.
