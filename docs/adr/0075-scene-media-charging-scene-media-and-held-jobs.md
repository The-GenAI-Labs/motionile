# 75. Scene media charging, the scene_media table and held jobs

- Status: Accepted
- Date: 2026-11-06
- Refines: [ADR 0031](0031-predictable-charging.md), [ADR 0056](0056-spend-caps-and-admission-control.md)

## Context

Generated scene images cost real money per image ([ADR 0071](0071-scene-image-generation-providers.md)), stock costs shared quota, and brand intros and outros add seconds to a video. ADR 0031 requires that the reservation equals the published estimate and the charge never exceeds it. The media node runs beside narration and may be retried, so it needs idempotent state per media request. Safety review (ADR 0060) can hold content mid-pipeline, and a held job must neither fail nor keep running.

## Decision

- **Estimate and reservation include media.** When `media` is `auto`, the estimate and the reservation add `charging.generated_image_credits` times `min(format max_media_requests, media.max_generated_images_per_job)`. `EstimateResponse` gains `mediaCredits` and `generatedImagesReserved`. `stock_only` and `none` add nothing for generated images. `charging.generated_image_credits` is 5, a placeholder for the owner's decision.
- **Charge what was generated, capped.** On completion the charge counts images actually generated, regenerations included, and commits `min(formula, reservation)` as before; failure and cancellation release everything. A moderation-blocked or failed generation is not counted.
- **Brand seconds are free.** Brand intro and outro seconds are excluded from charged seconds, pending owner confirmation.
- **`scene_media` makes the media node idempotent.** One row per `(scene_id, request_key)` (unique) records `role`, `source` (`generated`, `stock`, `user_upload`), `status` (`pending`, `ready`, `fallback`, `removed`), `asset_id` or `sequence_asset_id`, per-aspect `variants`, `attempts` (0 to 5) and `failure_code`. A retried node skips `ready` rows and resumes `pending` ones. `asset_id` and `sequence_asset_id` are `ON DELETE NO ACTION DEFERRABLE INITIALLY DEFERRED`, not `SET NULL`, because `SET NULL` would violate the ready-has-asset check in the middle of a cascading user or job delete; media is removed by setting `status = 'removed'` and clearing the asset columns before deleting the assets. Checks require a ready row to have an asset and a source. Scene rows must exist before the media node writes.
- **A `held` job status.** Planning and generating may move to `held` when a safety check returns `review` for a subject that waits. `held` moves on to `planning`, `voicing`, `cancelled` or `failed` through the transition table with a conditional update. A held job counts toward `jobs.max_active_per_user`, keeps its reservation, is exempt from the stalled-job sweeper, and is resumed or released when `safety.review_resolved` arrives; `generation.expire_held_jobs` fails held jobs after `safety.review_hold_hours` (48) and releases their credits.

## Consequences

- A job's estimate can grow by up to 30 credits (6 images at 5 credits) with the defaults; the type picker and MCP show the media share separately.
- Admission ([ADR 0056](0056-spend-caps-and-admission-control.md)) runs before the larger reservation, so caps apply to media too.
- `held` appears in the API contract, the web job views, the library filter and the MCP `VideoStatus`; every consumer must handle it.
- The migration downgrade refuses while any job is `held`.
- Owner decisions open: the value of `charging.generated_image_credits` and whether brand intros and outros stay free (design section 5, item 10).
