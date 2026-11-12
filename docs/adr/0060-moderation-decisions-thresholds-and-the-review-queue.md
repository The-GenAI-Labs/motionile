# 60. Moderation decisions, thresholds and the review queue

- Status: Accepted
- Date: 2026-11-06
- Refines: [ADR 0038](0038-model-provider-http-and-the-uuid-utils-override.md), [ADR 0033](0033-eval-gated-prompt-activation.md)

## Context

Every check must return `allow`, `review` or `block` with category scores, the provider and model and a reason code; thresholds live in settings per category and per subject type; `review` items go to an admin queue while the action they guard waits or degrades. Motionile needs a moderation provider for text and images that is affordable at every request and does not keep our data.

OpenAI's moderation endpoint (guide https://developers.openai.com/api/docs/guides/moderation, reference https://developers.openai.com/api/reference/resources/moderations/methods/create, model page https://developers.openai.com/api/docs/models/omni-moderation-latest, all verified 2026-11-05):

- `omni-moderation-latest` is an alias; the only pinned snapshot is `omni-moderation-2024-09-26`. The guide warns the model "will be upgraded over time", so thresholds tuned on `category_scores` can drift.
- Text and image input; images as a URL or a base64 `data:` URL, up to 20 MB. Images per request are not documented.
- 13 categories. `harassment*`, `hate*`, `illicit*` and `sexual/minors` are **text only**; `self-harm*`, `sexual`, `violence*` cover text and image.
- "The moderation endpoint is free to use." Default rate limits from 250 RPM / 10,000 TPM (Free) to 5,000 RPM / 500,000 TPM (Grow); images count toward TPM.
- The data-controls table (https://developers.openai.com/api/docs/guides/your-data, verified 2026-11-05) lists `/v1/moderations` as not used for training, no abuse-monitoring retention, no application state, Zero Data Retention eligible.
- "Do not send known or suspected child sexual abuse material (CSAM) to the Moderation API."

Options for the client: the `openai` SDK (3.46.0, https://pypi.org/pypi/openai/json, verified 2026-11-05) or a small adapter. The SDK is not a dependency and would make its own HTTP calls outside `SafeHttpClient`; the call is one JSON POST.

## Decision

- **Provider and pin.** OpenAI moderation with `SAFETY_MODERATION_MODEL=omni-moderation-2024-09-26`, called by a small adapter over `SafeHttpClient` (`api.openai.com` only) with our own Pydantic response models that alias the slash keys. It reuses `OPENAI_API_KEY`. A snapshot change is treated like a prompt change: it ships only after the safety eval suite passes on the new snapshot.
- **Images one at a time, never by URL.** Each image is sent alone as a base64 `data:` URL built from bytes we already hold, with its caption if any, so OpenAI never fetches our storage and no object is made public. Images reach moderation only after child-safety scanning cleared them ([ADR 0065](0065-child-safety-scanning-legal-hold-and-fail-closed-uploads.md)). `sexual/minors` is text-only and is never treated as the child-safety control.
- **Accounting.** Every call records a `usage_records` row (cost 0) and a trace span, like every other model call, so volume and latency are visible.
- **Decisions from thresholds.** For each category the score is compared with a `(review, block)` pair in thousandths from the runtime setting `safety.thresholds` (`ModerationThresholds`, version 1): a subject override if one exists, else the default. The highest outcome over all categories wins; the top category and the reason code are recorded. Defaults (review/block): harassment 500/850, harassment/threatening 300/700, hate 400/800, hate/threatening 200/600, illicit 400/800, illicit/violent 200/600, self-harm 300/700, self-harm/intent 200/500, self-harm/instructions 100/400, sexual 300/700, sexual/minors 10/100, violence 500/850, violence/graphic 300/700; image subjects (`image_generated`, `image_stock`, `clip_frame`, `avatar`, `logo`, `scene_image`) lower sexual to 100/300, violence/graphic to 150/400 and self-harm to 150/400. **These values are UNVERIFIED tuning placeholders**: OpenAI publishes no thresholds, so they are conservative starting points for eval calibration.
- **Subject table.** `docs/safety.md` lists every `SubjectType` (32 values, from `query` to `render_upload`), where it is checked and what `review` means for it: the job is held (new job status `held`, ADR 0075), the item stays unpublished or proposed, or the upload is refused. A subject without a waiting state treats `review` as `block`.
- **Review queue.** A `review` or a held `block` opens a `safety_reviews` row linked one-to-one to its `moderation_events` row. Admins with `safety.review` list open reviews (cursor pagination, filters by status, check and subject type), see context and the user's safety history, and approve or reject with notes; `safety.review_resolved` releases or fails what waited. Child-safety reviews are restricted: the UI never shows their content ([ADR 0065](0065-child-safety-scanning-legal-hold-and-fail-closed-uploads.md)). Statistics by check, category and decision are read-only. `safety.review_hold_hours` (48) bounds how long a held job waits before it fails and releases its credits.
- **Settings page.** Only `safety.settings` (held by `super_admin` alone) changes thresholds, the fail-closed switches and the injection model choice. Changes are audited.
- **Retention.** `allow` events are kept 90 days, `review` and `block` events 400 days, resolved reviews 400 days; child-safety events stay while their review holds `legal_hold_until`. These periods are owner decision 12 and enforced by `retention.purge` with frozen-clock tests (`docs/db/retention.md`).

## Consequences

- Moderation costs nothing per call but consumes the account's moderation rate limit; the shared TPM and the added latency need the OpenAI usage tier confirmed (owner decision 11) and a staging load test.
- A future snapshot or provider change re-runs the eval gate before thresholds are trusted again.
- Because OpenAI is the only moderation provider, an OpenAI outage holds or blocks guarded actions in production ([ADR 0059](0059-safety-module-and-fail-closed-checks.md)).
- Reviewers see a bounded excerpt for text subjects and the decision metadata, never full stored content beyond what the guarded feature already shows the admin.
