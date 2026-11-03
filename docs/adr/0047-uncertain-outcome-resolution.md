# 47. Uncertain outcomes: unknown, fetch_status and user resolution

- Status: Accepted
- Date: 2026-11-03
- Refines: [ADR 0007](0007-official-apis-only-for-publishing.md)

## Context

Posting is not idempotent on any supported platform: no create call accepts an idempotency key. When the call that creates the post times out, resets or returns a 5xx, the post may or may not exist. Retrying can create a duplicate public post under the user's name; giving up can leave a published post recorded as failed and credits released for a service that was delivered. A worker killed between the call and its bookkeeping produces the same ambiguity.

## Decision

- A failure that is ambiguous (timeout, connection reset, 5xx) in the `publish` stage, or a worker found dead while a target is `publishing`, moves the target to `unknown`. The post-creation call is never repeated automatically.
- The attempt is recorded before the call (status `publishing`, `last_attempt_at`, checkpoint), so the reconciler knows the time window and the upload handle.
- `publishing.reconcile_target` calls the provider's `fetch_status` immediately and once more after `publishing.reconcile_delay_seconds` (default 300). `fetch_status` looks the post up by ID when known, otherwise searches the account's recent posts in the window and matches the caption or title. A conclusive match moves the target to `published` (credits committed); a platform-reported failure moves it to `failed`.
- If both checks are inconclusive the target stays `unknown`, its reservation is released and the publication settles. The user resolves it in the UI: mark it published with the post link (credits are charged late) or retry (a new reservation and a new attempt). Both actions are idempotent.
- Platforms that cannot look a post up again (LinkedIn member posts without the restricted read scope, TikTok without a publish ID) remain `unknown` until the user decides.
- `unknown` is never counted as success: the publication is `partially_failed` or `failed` while a target is `unknown`, and the summary email asks for action.

## Consequences

- No duplicate posts from blind retries; every ambiguity ends in a conclusive lookup or a human decision.
- Users sometimes have to look at their own account to settle a target. The UI links to the platform account and explains why.
- Providers must implement `fetch_status` for every platform and keep their matching conservative: a wrong match would mark a different post as ours.
- Credits are released while a target is `unknown` and charged late on a positive resolution, so a user is never charged for an uncertain post.
