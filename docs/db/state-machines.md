# State machines

Every status column follows an explicit state machine. Services change a status only through a transition function that checks the current state, and every transition is a single `UPDATE ... WHERE id = :id AND status = :expected`, so concurrent writers cannot skip a state. An event that arrives for a transition that is no longer allowed is recorded and ignored, never applied.

Terminal states are marked with `[*]` as an exit.

## `users.status`

```mermaid
stateDiagram-v2
    [*] --> pending_verification: register
    pending_verification --> active: contact verified
    pending_verification --> deleted: abandoned (retention) or deleted by user
    active --> suspended: admin suspends
    suspended --> active: admin reinstates
    active --> deleted: user deletes account
    suspended --> deleted: admin deletes account
    deleted --> [*]
```

- OAuth sign-up with a provider-verified email starts directly in `active`.
- Moving to `suspended` or `deleted` revokes every session with reason `user_suspended` or `logout_all`.
- `deleted` sets `deleted_at`; the row is anonymized or purged by retention.

## `jobs.status`

```mermaid
stateDiagram-v2
    [*] --> queued: created, credits reserved
    queued --> planning: worker picks up
    queued --> voicing: MCP job with narration text only
    queued --> validating: MCP job with narration audio
    planning --> awaiting_approval: storyboard ready, review requested
    planning --> voicing: storyboard ready, review not requested
    awaiting_approval --> planning: user edits and regenerates
    awaiting_approval --> voicing: user approves
    planning --> held: a query, instruction or storyboard needs a safety review
    generating --> held: generated text needs a safety review before rendering
    held --> planning: review approved before the storyboard was ready
    held --> voicing: review approved after the storyboard was ready
    voicing --> generating: narration ready
    generating --> validating: scenes generated
    validating --> generating: scene repair (at most ai.max_repairs per scene)
    validating --> rendering: all scenes valid
    rendering --> completed: renditions uploaded
    queued --> cancelled
    planning --> cancelled
    awaiting_approval --> cancelled
    held --> cancelled: user cancels, or the hold expires
    voicing --> cancelled
    generating --> cancelled
    validating --> cancelled
    rendering --> cancelled
    awaiting_approval --> failed: approved but the resume never ran
    held --> failed: review rejected
    planning --> failed
    voicing --> failed
    generating --> failed
    validating --> failed
    rendering --> failed
    queued --> failed: sweeper gives up
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

- MCP jobs (`source = 'mcp'`) skip planning: `queued --> voicing` when only narration is submitted, `queued --> validating` when narration audio already exists.
- A job whose `options.reviewStoryboard` is off goes from `planning` straight to `voicing`; otherwise it waits in `awaiting_approval`, and a regeneration returns it to `planning`.
- Cancellation is allowed from every non-terminal state. `awaiting_approval` ends by approval, regeneration, cancellation or the approval timeout, which cancels; it fails only when the storyboard was approved and the resume task never ran within `ai.stage_timeout_minutes`, which the stalled-job sweeper detects with the `job_stalled` code.
- `modules/generation/domain.py` (`JOB_TRANSITIONS`) is the code form of this diagram; a unit test compares the two.
- `completed` commits the charged credits and releases the rest; `failed` and `cancelled` release the whole reservation.
- `awaiting_approval` jobs expire to `cancelled` after 7 days.
- `held` (Phase 13, ADR 0075) means a safety check returned `review` for something the job guards: the query or a revision instruction (from `planning`), or generated narration, on-screen text or the storyboard before TTS and rendering are paid for (from `planning` or `generating`). Nothing runs while a job is held; its reservation stays. Resolving the review publishes `safety.review_resolved`: approval resumes the job (`planning` when the hold came before the storyboard was ready, `voicing` otherwise) and rejection fails it with the review's reason code. A hold that is not resolved within `safety.review_hold_hours` is cancelled by `generation.expire_held_jobs`, which releases the reservation. The stalled-job sweeper exempts `held` the way it exempts `awaiting_approval`. A held job still counts toward `jobs.max_active_per_user`.

## `scenes.status`

```mermaid
stateDiagram-v2
    [*] --> pending: scene row created from the approved storyboard
    pending --> voiced: narration synthesized, duration and word timings stored
    voiced --> generated: scene module generated, or the fallback built
    generated --> validated: composition checks pass for the scene
    validated --> generated: scene repaired after a later check
    generated --> generated: scene repaired
    pending --> failed
    voiced --> failed
    generated --> failed
    validated --> failed
    validated --> [*]
    failed --> [*]
```

- Scene rows exist only for the approved storyboard version and are created when voicing starts, so every row starts at `pending`.
- A repair increments `repair_attempts` (at most `ai.max_repairs`, itself at most 3) and appends to `attempt_log`; reaching the limit replaces the module with the fallback scene and sets `is_fallback`. A fallback scene follows the same path as any other scene.
- `failed` is reserved for a scene that cannot be voiced or whose fallback still has blocking issues; it fails the job with `error_code` copied to the scene.

## `eval_runs.status`

```mermaid
stateDiagram-v2
    [*] --> running: run started
    running --> finished: scores computed, passed set
    running --> errored: infrastructure or dataset error
    finished --> [*]
    errored --> [*]
```

- `passed` is null until the run is `finished`; an `errored` run never counts toward activation and never has `passed`.
- `finished_at` is set exactly when the run leaves `running`.
- Activation of a prompt version requires, for every suite required for its template, a `finished` row with `passed = true` whose `prompt_version_ids` contain the version.

## `orders.status`

```mermaid
stateDiagram-v2
    [*] --> created: order row inserted
    created --> pending: Razorpay order or subscription created
    created --> failed: Razorpay creation rejected
    pending --> paid: payment settled (checkout, webhook or reconciliation)
    pending --> failed: reconciliation finds only failed payments past expiry
    pending --> expired: reconciliation after expires_at
    pending --> cancelled: user abandons checkout
    created --> expired: reconciliation after expires_at
    created --> paid: payment settled before the order was marked pending
    expired --> paid: late payment
    failed --> paid: late payment
    cancelled --> paid: late payment
    paid --> [*]
    failed --> [*]
    expired --> [*]
    cancelled --> [*]
```

- A captured payment for an `expired`, `failed` or `cancelled` order still settles it: the order moves to `paid` and an audit entry records the late settlement, because the customer was charged. This is the only transition out of those states.
- `payment.failed` never changes the order. Razorpay allows retries on the same order, so the order stays `pending` until it is paid or expires.
- A captured payment whose amount or currency differs from the order is recorded, grants no credits and sets `flagged_at` and `flag_reason`; the order keeps its status, leaves the reconciliation queue and raises an alert. An admin resolves it by refunding the payment.
- A second captured payment for an order that is already `paid` is recorded without credits and flags the order `duplicate_payment`; the order keeps its status and an alert is raised. An admin resolves it by refunding the extra payment.
- A subscription order moves to `paid` when the first `subscription.charged` payment settles.

## `payments.status`

```mermaid
stateDiagram-v2
    [*] --> authorized: payment.authorized
    [*] --> captured: payment.captured seen first
    [*] --> failed: payment.failed
    authorized --> captured: auto-capture
    authorized --> failed: authorization expired
    captured --> partially_refunded: refund processed, amount < total
    captured --> refunded: refund processed, amount = total
    partially_refunded --> partially_refunded: another partial refund
    partially_refunded --> refunded: refunds reach the total
    failed --> [*]
    refunded --> [*]
```

## `subscriptions.status`

```mermaid
stateDiagram-v2
    [*] --> created: subscription created at Razorpay
    created --> authenticated: verify endpoint
    created --> active: activated or charged seen first
    created --> expired: never authorized
    created --> cancelled
    authenticated --> active: subscription.activated or subscription.charged
    active --> active: subscription.charged (grants credits)
    active --> pending: charge failed, retrying
    pending --> active: retry succeeded
    pending --> halted: retries exhausted
    active --> halted: pending event missed or out of order
    halted --> active: payment method updated and charged
    active --> paused: subscription.paused
    paused --> active: subscription.resumed
    active --> cancelled: period end after cancellation
    pending --> cancelled
    halted --> cancelled
    paused --> cancelled
    authenticated --> cancelled
    active --> completed: all billing cycles done
    cancelled --> [*]
    completed --> [*]
    expired --> [*]
```

- `subscription.updated` changes plan or period fields without changing status.
- A transition to the state the subscription is already in is a no-op recorded as `processed`; a transition the diagram does not allow is recorded as `ignored` with reason `invalid_transition` and never applied.
- `subscription.activated` after the subscription already left `created` and `authenticated` is a no-op recorded as `processed`: a `charged` event that arrived first has already activated it.
- Period fields only move forward: an event or sync whose `current_end` is older than the stored one leaves them alone.
- A subscription that leaves a live status needs no further events: `cancelled`, `completed` and `expired` rows no longer count toward the one-live-subscription-per-user index, so a new subscription can be started.
- A `charged` event for a subscription that already ended (`cancelled`, `completed`, `expired`) still records the payment and grants the credits, leaves the status alone and raises an alert.
- A subscription left in `created` by reordered events (for example an activation older than an already applied update) is repaired by the daily sync, which also covers `created` subscriptions that already have a Razorpay ID.
- The daily subscription sync and the finalization task use the same machine; when Razorpay is further along than a webhook told us, the sync walks the shortest path of allowed transitions to the Razorpay state and never moves a subscription backwards.
- A subscription event whose `created_at` is older than `subscriptions.last_event_at` never changes status, period or plan; it is stored with `webhook_events.status = 'ignored'` and `ignored_reason = 'stale'`.
- A `subscription.charged` event is applied in full even when stale: recording the payment and granting credits is idempotent per payment ID, and money received is never ignored. Only its status and period effects are skipped when stale.
- `subscription.cancelled` records `cancelled_at` and `cancel_at_period_end`. The status becomes `cancelled` immediately when there is no paid period left; otherwise it changes when the period ends, through the periodic finalization task, so access lasts to the end of the paid period.
- Every transition is a single `UPDATE ... WHERE status = :expected` checked against this diagram; a transition the diagram does not allow is ignored.

## `refunds.status`

```mermaid
stateDiagram-v2
    [*] --> pending: admin initiates, Razorpay accepts
    pending --> processed: refund.processed
    pending --> failed: refund.failed or API error
    processed --> [*]
    failed --> [*]
```

## `webhook_events.status`

```mermaid
stateDiagram-v2
    [*] --> received: signature verified, stored
    received --> processing: task starts
    processing --> processed: applied
    processing --> ignored: stale, unknown entity or unhandled event type
    processing --> failed: error
    failed --> processing: retry with backoff
    failed --> processing: admin reprocess
    processed --> processing: admin reprocess
    ignored --> processing: admin reprocess
```

- A delivery whose `(provider, event_id)` already exists returns 200 without creating a row; it never reaches this machine again. A duplicate whose stored row is still `received` after 60 seconds is queued again.
- After 10 failed attempts the event stays `failed` and raises an alert.
- Reprocessing is safe because every handler is idempotent.

## `credit_reservations.status`

```mermaid
stateDiagram-v2
    [*] --> active: reserve
    active --> committed: commit (actual up to the reserved amount)
    active --> released: release
    active --> expired: TTL passed, released by the sweeper
    committed --> [*]
    released --> [*]
    expired --> [*]
```

- `commit` consumes the actual amount from lots in expiry order and releases the rest in the same ledger row.
- A repeated call with the same idempotency key returns the original result; any other call on a settled reservation fails with `reservation_not_active`.

## `billing_reconciliation_runs.status`

```mermaid
stateDiagram-v2
    [*] --> running
    running --> completed
    running --> failed
    failed --> running: settlement run resumed
    completed --> [*]
```

- A `settlement` run is unique per UTC day. A `failed` run, or a `running` run older than one hour, is resumed by the next attempt; a `completed` run is never repeated.

## `renders.status`

```mermaid
stateDiagram-v2
    [*] --> queued: created
    queued --> preparing: worker picks up
    preparing --> voicing: composition sanitized and validated
    voicing --> mixing: narration synthesized or uploaded
    mixing --> capturing: audio mixed
    capturing --> encoding: frames captured
    encoding --> finalizing: video segments joined and muxed
    finalizing --> completed: renditions uploaded
    queued --> cancelled
    preparing --> cancelled
    voicing --> cancelled
    mixing --> cancelled
    capturing --> cancelled
    encoding --> cancelled
    finalizing --> cancelled
    preparing --> failed
    voicing --> failed
    mixing --> failed
    capturing --> failed
    encoding --> failed
    finalizing --> failed
    queued --> failed: sweeper gives up
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

- Completing a stage records its checkpoint and moves the status to the next stage in one transaction, so the status always names the first incomplete stage. A retried task resumes there and never repeats a checkpointed stage.
- The pipeline keeps frame and per-aspect checkpoints inside `capturing` and `encoding`; they live in storage under `work/renders/<id>/` and are named in `checkpoints`.
- Deterministic failures (`network_violation`, `timeout`, `validation_failed`, `page_error`, `unsupported_composition`) end in `failed` immediately. Infrastructure failures raise, the task retries and resumes; the sweeper fails a render whose `updated_at` has not moved for the stall limit.
- Cancellation sets `cancel_requested_at`; the worker stops between frames and moves the render to `cancelled`.

## `connected_accounts.status`

```mermaid
stateDiagram-v2
    [*] --> active: connected
    active --> expired: refresh or validation rejected by the platform
    active --> revoked: platform reports the grant removed
    active --> error: unclassified platform failure
    expired --> active: reconnected or validated again
    revoked --> active: reconnected
    error --> active: reconnected or validated again
    active --> disconnected: user disconnects
    expired --> disconnected: user disconnects
    revoked --> disconnected: user disconnects
    error --> disconnected: user disconnects
    disconnected --> active: reconnected
```

- A successful connect for an external account that already has a row reuses the row, sets it `active` and clears `last_error`, `refresh_failures` and `disconnected_at`.
- A transient refresh failure only increments `refresh_failures` and keeps the account `active`; a failure the platform answers as authentication or rejection moves it to `expired` and publishes `publishing.account_needs_reconnect` so the user can be told.
- `disconnected` deletes the credentials row in the same transaction and never returns the account to a usable state without a new authorization.

## `publications.status`

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> scheduled: schedule set
    scheduled --> draft: schedule removed
    draft --> publishing: publish now
    scheduled --> publishing: schedule reached
    publishing --> completed: every planned target published
    publishing --> partially_failed: some targets published
    publishing --> failed: no target published
    partially_failed --> publishing: retry failed targets
    failed --> publishing: retry
    partially_failed --> completed: an unknown target is resolved as published
    failed --> completed: an unknown target is resolved as published
    failed --> partially_failed: an unknown target is resolved as published
    draft --> cancelled
    scheduled --> cancelled
    completed --> [*]
    cancelled --> [*]
```

- Once publishing starts the status is derived from the targets by `derive_publication_status`: any `pending`, `uploading` or `publishing` target keeps it `publishing`; otherwise it is `cancelled` when every target is cancelled, `completed` when every non-cancelled target is `published`, `failed` when none is, and `partially_failed` in between. An `unknown` target counts as not published, so the publication shows `partially_failed` or `failed` while the user decides, and moves forward when the target resolves.
- `completed_at` is set while the status is `completed`, `partially_failed` or `failed` and cleared when a retry moves the publication back to `publishing`; `cancelled_at` is set exactly when it is `cancelled`.
- Only `draft` and `scheduled` publications can be cancelled; cancellation sets every pending target to `cancelled` and releases their reservations.

## `publication_targets.status`

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> uploading: task starts
    pending --> failed: validation or dependency failure before any upload
    uploading --> publishing: media uploaded
    uploading --> pending: transient failure or rate limit, resumed from the checkpoint
    uploading --> failed: upload rejected
    publishing --> published: post created
    publishing --> unknown: timeout or ambiguous error
    publishing --> failed: platform refused the post
    publishing --> pending: refused before anything was created (rate limit or expired token)
    unknown --> published: fetch_status finds the post or the user supplies its link
    unknown --> failed: fetch_status confirms no post
    unknown --> pending: user chooses to retry
    failed --> pending: user retries
    pending --> cancelled: publication cancelled
    published --> [*]
    cancelled --> [*]
```

- The post-creation call is never retried blindly. A `publishing` target may return to `pending` only when the platform answered with a rate limit or an authentication failure, which prove that nothing was created. A timeout or an ambiguous error moves it to `unknown`, and only `fetch_status` or the user resolves `unknown`: the automatic reconciliation runs immediately and once more after `publishing.reconcile_delay_seconds`, increments `reconcile_attempts` and records `resolution = 'fetch_status'` when it finds the post. The user either supplies the link (`user_marked_published`) or retries (`user_retried`), accepting the risk of a duplicate.
- Reservations follow the status: reserved when the publication is published or scheduled, committed for the target when it becomes `published`, released when it becomes `failed` or `cancelled` and when it stays `unknown`; an `unknown` target later resolved as published commits.
- A target with `depends_on` stays `pending` until every dependency is `published`; a failed dependency lets the dependent target fall back to the public share page instead of failing.
- `state` holds the checkpoints (upload session, container ID, media ID); a task that restarts reads it and continues at the first incomplete stage.

## `skill_versions.scan_status`

```mermaid
stateDiagram-v2
    [*] --> pending: version uploaded
    pending --> passed: scanner found nothing
    pending --> flagged: scanner found a policy issue
    flagged --> passed: admin overrides after review
    passed --> [*]
```

- Only a `passed` version can become a skill's `current_version_id` or be used in a generation.
- `flagged` versions stay unusable until an admin review; the override is audited.
- A user skill goes through the same scan on every save ([ADR 0042](../adr/0042-user-skills-as-delimited-data.md)). A version that is `flagged` never replaces the previous `passed` version as `current_version_id`; the author sees the reasons and the previous version stays in use.
- An override (Phase 10) is the only `flagged --> passed` transition. It requires a user with `skills.manage`, sets `override_reason` (1 to 1000 characters) and `overridden_by` in the same conditional update (`WHERE scan_status = 'flagged'`), keeps the original findings in `scan_report`, and writes an `audit_log` entry. `ck_skill_versions_override_only_when_passed` forbids an override reason on a version that is not `passed`, so a version that carries one was released by hand; `overridden_by` alone may become null when that admin is deleted.
- `activated_at` is set when a `passed` version becomes the skill's `current_version_id`, including a rollback to an earlier version.

## `rag_sources.status`

```mermaid
stateDiagram-v2
    [*] --> pending: URL added, document uploaded or web page chosen
    pending --> ingesting: ingestion task claims the source
    ingesting --> ready: chunks embedded and stored
    ingesting --> failed: fetch, extraction or embedding error
    ingesting --> pending: sweeper after a stalled task
    ready --> ingesting: refresh task claims the source
    failed --> pending: user retries or refreshes
```

- Every transition is a conditional update. The task that wins `pending --> ingesting` owns the source; a duplicate delivery finds another status and stops.
- `failed` sets `error_code` (a stable code, never fetched text) and `error`; reaching `ready` clears both. Chunks are replaced in the transaction that returns the source to `ready`, so a reader never sees a mix of old and new chunks.
- A refresh whose content hash equals `content_sha256` only updates `fetched_at` and returns the source to `ready` without touching its chunks.
- Only `ready` sources are retrieved, so a source being refreshed or retried is skipped. `web` sources follow the same machine and are deleted by `expires_at` or with their job; they have no user-facing retry.
- `ready` and `failed` are not terminal: deleting the row is the only exit.

## `memories.status`

```mermaid
stateDiagram-v2
    [*] --> active: the user writes a memory
    [*] --> proposed: extracted from the user's own words
    proposed --> active: user approves, with or without an edit
    proposed --> rejected: user rejects
    rejected --> [*]
```

- Only `active` memories are recalled or used for duplicate checks that merge; `rejected` rows are kept for suppression so a similar candidate is skipped (`memory.dedup_similarity_milli`), and are removed by "clear all" or the user purge.
- Approving writes the final `content`, clears `embedding` and `model` when the content changed, and queues the embedding task; recall ignores a memory whose `embedding` is null until the task finishes.
- Editing an `active` memory changes `content` only and never its status. Deleting a memory removes the row and its `job_memories` records.
- A user with `memory_enabled = false` gets no new proposals and no recall; existing rows keep their status.

## `integration_usage.status`

```mermaid
stateDiagram-v2
    [*] --> reserved: spending tool reserved credits
    reserved --> committed: job completed or publication targets published
    reserved --> released: rejected, failed, cancelled or nothing published
    committed --> [*]
    released --> [*]
```

- The row is written in the transaction that reserves the credits and follows the reservation of its job or publication: `committed` records `charged` (at most `credits`), `released` counts nothing toward the daily limit.
- Every transition is a conditional update `WHERE status = 'reserved'`; a repeated commit or release changes nothing.

## `mcp_grants` and `mcp_refresh_tokens` lifecycle

`mcp_grants` has no status column; its state follows from `revoked_at` and `expires_at`.

```mermaid
stateDiagram-v2
    [*] --> live: user approves on the consent page
    live --> live: re-consent updates scopes, limit and expires_at and revokes the old refresh tokens
    live --> revoked: user, admin, client, reuse_detected, client_blocked, user_suspended or user_deleted
    live --> expired: expires_at passed (90 days)
    expired --> live: re-consent to the same client
    revoked --> [*]
```

```mermaid
stateDiagram-v2
    [*] --> active: code exchange or rotation
    active --> rotated: used once at the token endpoint
    rotated --> rotated: reuse within 10 seconds is rejected without revocation
    rotated --> revoked: reuse after 10 seconds revokes the whole grant
    active --> revoked: grant revoked or re-consented
    active --> expired: idle_expires_at or absolute_expires_at passed
```

- Revocation is a conditional update `WHERE revoked_at IS NULL` on the grant plus `revoked_at` on every token of the grant, in one transaction. The Redis deny key for the grant is written before the commit, so the MCP server refuses its access tokens on the next request.
- A successor token keeps the grant's `absolute_expires_at` and gets `idle_expires_at = min(now + 30 days, absolute_expires_at)`.
- Only one grant per user and client may be unrevoked (`ix_mcp_grants_user_id_client_id`), so an expired, unrevoked grant is reused by the next consent.

## `content_reports.status`

```mermaid
stateDiagram-v2
    [*] --> open: reported by a user or flagged by the job-velocity detector
    open --> actioned: share link disabled, owner suspended, voice disabled or limits applied
    open --> dismissed: no action needed
    actioned --> [*]
    dismissed --> [*]
```

- `handled_at` and `handled_by` are set in the update that leaves `open`; `action` is set exactly when the report is `actioned` and `resolution` holds the admin's note.
- Closing a report is a conditional update `WHERE status = 'open'`, so two admins cannot act on the same report twice. Every closing is audited and the owner is notified with the reason code.

## `contact_messages.status`

```mermaid
stateDiagram-v2
    [*] --> new: submitted through the contact form
    new --> handled: an admin replied or resolved it
    new --> spam: an admin marked it as spam
    handled --> [*]
    spam --> [*]
```

- `handled_at` and `handled_by` are set in the update that leaves `new`.

## `safety_reviews.status`

```mermaid
stateDiagram-v2
    [*] --> open: a check returned review, or a child-safety scan matched
    open --> approved: a reviewer releases the subject
    open --> rejected: a reviewer confirms the block
    approved --> [*]
    rejected --> [*]
```

- `resolved_at` and `reviewer_id` are set in the update that leaves `open`, a conditional update `WHERE status = 'open'`, so two reviewers cannot resolve the same review twice. Every resolution is audited and publishes `safety.review_resolved` after commit.
- What a resolution does depends on the subject (`docs/safety.md`): an approved held job resumes and a rejected one fails; an approved memory, chunk or skill is no longer excluded.
- A restricted review (a child-safety match) can be resolved only through the runbook; approving it never releases the content, it only records that the match was a false positive, and its `legal_hold_until` stays.

## `scene_media.status`

```mermaid
stateDiagram-v2
    [*] --> pending: media request of the approved storyboard
    pending --> ready: generated, stock or uploaded media stored and screened
    pending --> fallback: every source failed or was refused; the scene uses code only
    ready --> pending: the user regenerates or picks another source
    fallback --> pending: the user regenerates or picks another source
    ready --> removed: the user removes the media
    fallback --> removed: the user removes the request
    removed --> pending: the user picks media again
```

- A failed media request never fails the job: it ends in `fallback` with a `failure_code`, and the scene generator receives no asset for it.
- `attempts` counts every generation and search, regenerations included, at most 5; the job is charged for the generated images actually produced, capped by its reservation.
- `removed` keeps the row so the request is not filled again by a retried media node; the asset references are cleared before the assets are deleted.
