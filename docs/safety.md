# Safety

This document describes how Motionile checks everything that enters or leaves the system: moderation of text and images, the prompt-injection classifier, malware and child-safety scanning of uploads, likeness and brand protection, the review queue and the safety log. Decisions are recorded in [ADR 0059](adr/0059-safety-module-and-fail-closed-checks.md) to [ADR 0066](adr/0066-likeness-and-brand-protection.md). Operating procedures are in [safety-operations.md](runbooks/safety-operations.md) and [child-safety.md](runbooks/child-safety.md). Prompt hardening and the honesty rules are in [ai-policy.md](ai-policy.md); reports about shared videos are in [trust-and-safety.md](trust-and-safety.md).

Every external fact in this document was verified on 2026-11-05 against the official source named in section 10.

## Contents

1. [Architecture](#1-architecture)
2. [Checks and where they run](#2-checks-and-where-they-run)
3. [Upload scanning order](#3-upload-scanning-order)
4. [Decisions and thresholds](#4-decisions-and-thresholds)
5. [Fail-closed behaviour](#5-fail-closed-behaviour)
6. [Review queue](#6-review-queue)
7. [Logging and metrics](#7-logging-and-metrics)
8. [Retention](#8-retention)
9. [Settings](#9-settings)
10. [Providers](#10-providers)

## 1. Architecture

- **`modules/safety` is the only caller of safety providers.** Moderation, prompt-injection classification, malware scanning, child-safety scanning and likeness checks go through `SafetyService`; no other module calls a moderation or scanning provider. Other modules import `motionile.modules.safety`, and `users` and `voices` never import it.
- **Pure logic lives in `engine/safety/`.** Text normalization (`normalize.py`), decision mapping, windowing, the provider adapters and their deterministic fakes, and the contract types (`engine/safety/types.py`: `CheckType`, `Decision`, `SubjectType`, `CheckOutcome`, `SafetyVerdict`, the `Moderator`, `InjectionClassifier`, `MalwareScanner` and `ChildSafetyScanner` protocols). `engine` never imports `modules`.
- **The pipeline reaches safety through a port.** The generation graph calls the `ContentSafety` protocol (`check_text`, `check_image`), which the `generation` module implements on top of `SafetyService`; the pipeline input guard takes the service as its injection screen.
- **`users` and `voices` reach safety through a registry.** Import-linter forbids them to import `safety` (or `brand`), so `safety` registers a `SafetyScreener` with `users.content_screening` when its package loads, plus the `safety_legal_hold` purge hold. With no screener registered, screening raises `ScreeningUnavailableError` (503 `safety_unavailable`), so the registry fails closed too.
- **Events are written in their own transaction.** Every check writes its `moderation_events` row in a separate committed transaction, so a refusal that rolls back the caller's transaction still leaves its row. A user or job ID that this transaction cannot see (not yet committed, or deleted) is stored as NULL.
- **Every checker returns a result, never an exception.** An outage is an explicit `unavailable` outcome with the reason code `safety_unavailable`, so a caller cannot swallow it by accident. Section 5 says what happens next.
- **Fakes for every checker.** With `PROVIDERS_MODE=fake` every checker is a deterministic fake (the malware fake flags the EICAR test string, the child-safety fake is keyed by SHA-256), so CI and local runs need no provider.

### 1.1 Service interface

Callers use `safety_service_for(None, resources)` from `motionile.modules.safety` and turn a verdict into an error with `raise_for_verdict` (or the helpers `screen_upload_or_raise` and `check_text_or_raise`). A verdict is already the effective decision: callers test only `verdict.allowed`, `held` or `blocked`.

| Method                                                  | What it does                                                                                                                                                                                                               |
| ------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `check_text(subject)`, `check_texts(subjects)`          | Normalize, then Prompt Guard 2 on untrusted text, then moderation (skipped when injection already blocked; all subjects of one call share one moderation request). Empty text after normalization is allowed without a row |
| `check_image(subject, data, media_type)`                | Child safety first (skipped for Motionile's own generator, and for licensed stock when no provider is configured), then image moderation only when nothing blocked                                                         |
| `screen_upload(subject, data, media_type, *, is_image)` | Malware, then child safety for images, then moderation                                                                                                                                                                     |
| `record_likeness(subject, verdict, ...)`                | Records a `likeness` event for the scene media guard; `block` refuses with `policy_likeness`                                                                                                                               |
| `excluded_subjects(subject_type, ids)`                  | IDs with a `block` event, or a `review` event whose review is `open` or `rejected`; retrieval and reloads drop them                                                                                                        |
| `assess(text)`                                          | Injection assessment only, for the pipeline input guard; writes no row                                                                                                                                                     |

Reviews are resolved only through `SafetyAdmin.resolve` (section 6.1). Errors: `content_blocked` (422, or the policy code such as `policy_prompt_injection` and `policy_likeness`), `content_held` (409), `safety_unavailable` (503), `upload_malware_detected` (422), `upload_too_large_to_scan` (422) and `image_uploads_unavailable` (503). Hash and classifier reasons are never disclosed: a child-safety block answers `content_blocked` without a `reason`. Events after commit: `safety.review_opened`, `safety.review_resolved {reviewId, subjectType, subjectId, jobId, approved}` and `safety.child_safety_match {userId, reviewId}`.

## 2. Checks and where they run

Each check records the subject type it ran on. The subject types and their entry points:

| Entry point                  | Subject types                                                                                                                            | Checks                                                        |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- |
| Creating and revising videos | `query`, `revision_instruction`, `storyboard_edit`, `mcp_input`                                                                          | Injection classifier, input guard, moderation                 |
| Generated content            | `storyboard`, `narration`, `on_screen_text`, `caption`, `article`, `publish_caption`                                                     | Moderation, output scanner                                    |
| Reference material           | `memory`, `skill`, `knowledge_chunk`, `web_result`                                                                                       | Injection classifier, moderation                              |
| Brand profiles               | `brand_text`, `pronunciation`                                                                                                            | Injection classifier, moderation                              |
| Scene media                  | `generation_prompt`, `stock_query`                                                                                                       | Likeness rules and `safety.likeness`, moderation              |
| Images Motionile receives    | `image_generated`, `image_stock`, `clip_frame`                                                                                           | Moderation, vision screen `media.screen`                      |
| Uploads                      | `avatar`, `logo`, `scene_image`, `skill_file`, `knowledge_document`, `voice_sample`, `consent_recording`, `music_track`, `render_upload` | Malware, child safety (images), sandboxed parsing, moderation |
| Messages from people         | `contact_message`, `content_report`                                                                                                      | Moderation                                                    |

- Untrusted text is normalized first: NFKC, then zero-width characters, control characters and bidirectional overrides are stripped ([ADR 0061](adr/0061-spotlighting-untrusted-text.md)).
- OpenAI's `sexual/minors` category is text only and is never the child-safety control.
- Images from Motionile's own generators skip the child-safety scanner but never moderation and the vision screen.
- MCP tools mark free-text arguments as `UntrustedText`; the registry checks them as `mcp_input` before the handler runs, so a refusal is a tool error and nothing is priced, reserved or created. The generation service checks queries and instructions again as `query` and `revision_instruction`.
- Web results are job-scoped sources: a web result that fails a check is excluded from the job, not reported as a user violation.

### 2.1 Subject rules

What `block`, `review` and an outage do to the action each subject guards. A `review` on a subject whose review action is discard or reject counts as a `block`.

| Subjects                                                                                                                          | `block`    | `review`               | Review row | Outage (fail closed)              |
| --------------------------------------------------------------------------------------------------------------------------------- | ---------- | ---------------------- | ---------- | --------------------------------- |
| `query`, `revision_instruction`, `storyboard_edit`, `mcp_input`, `contact_message`, `content_report`, `publish_caption`           | Refuse     | Hold                   | Yes        | Block (`safety_unavailable`, 503) |
| `storyboard`, `narration`, `on_screen_text`, `caption`, `article`                                                                 | Regenerate | Hold                   | Yes        | Review (hold before spending)     |
| `memory`, `skill`, `knowledge_chunk`                                                                                              | Exclude    | Exclude until reviewed | Yes        | Block                             |
| `web_result`                                                                                                                      | Exclude    | Exclude for the job    | No         | Block                             |
| `image_generated`, `image_stock`, `clip_frame`, `avatar`, `logo`, `skill_file`, `scene_image`, `generation_prompt`, `stock_query` | Discard    | Discard                | No         | Block                             |
| `knowledge_document`, `voice_sample`, `consent_recording`, `music_track`, `render_upload`, `brand_text`, `pronunciation`          | Reject     | Reject                 | No         | Block                             |

How the callers apply it:

- **Job creation and revisions:** a held query or instruction creates the job and its reservation as usual, then moves it `queued → planning → held` in the same transaction without starting the run. Storyboard edits and regenerate instructions in review are refused with `409 content_held`, because a job awaiting approval cannot move to `held`.
- **Generated storyboards:** a blocked plan gets one more planner round with a `content_policy` issue, then fails with `content_blocked`; a held plan holds the job, and the run resumes from its checkpoint when the review is approved.
- **Knowledge:** a blocked chunk is dropped; a held library chunk is stored but invisible to retrieval and citations until a reviewer approves it; a held web result is dropped for the job. When every chunk is refused the ingest fails with `content_refused`; an outage fails it with `safety_unavailable`.
- **Memories:** the safety screen answers first, so an instruction-like memory is `content_blocked`; a held memory is saved as `proposed`; an edit into held text demotes it to `proposed`; approving re-screens the final text.
- **Skills:** the deterministic skill rules flag a version with their own reasons before the safety screen runs; only a version the rules pass is screened and then classified.
- **Contact messages and reports:** held messages are stored but not forwarded to the support address; held report details are stored for moderators.
- **Voices:** a refused consent recording or transcript fails the voice with `content_refused`; an outage retries the task. Sample transcripts are not produced, so samples get the malware scan only.
- **Brand profiles and skills:** refused brand text, pronunciations and logos are not saved; a refused skill version is flagged with a `safety` reason, and an outage leaves it `pending` for the sweeper.

## 3. Upload scanning order

Every user upload goes through the same order before anything else reads it ([ADR 0064](adr/0064-upload-scanning-order-clamav-and-sandboxed-parsing.md), [ADR 0065](adr/0065-child-safety-scanning-legal-hold-and-fail-closed-uploads.md)):

1. **Malware.** The bytes are streamed to ClamAV with the `INSTREAM` command. A signature match refuses the upload with `upload_malware_detected`.
2. **Child safety (images only).** The dedicated child-safety provider scans the image before any other image check. A match never reaches a general moderation API (section 5.2).
3. **Sandboxed parsing (documents and archives).** PDF, DOCX and zip files are parsed in a short-lived `python -I -m motionile.engine.parse_worker` child with resource limits: address space `SAFETY_PARSER_MEMORY_MIB` (1024), CPU `SAFETY_PARSER_CPU_SECONDS` (20), no file writes, 64 open files, a minimal environment, a `SAFETY_PARSER_WALL_SECONDS` (30) wall clock and a capped output. pypdf limits are applied with `apply_configuration`.
4. **Injection classifier and moderation** on the extracted text, per chunk for knowledge documents, and moderation on images.

Where each upload is screened, always before it is parsed or decoded: avatars (`users`, through the screening registry, media type sniffed from the magic bytes), brand logos (raw bytes first, then the rasterized PNG of an SVG as an image), scene images (`PUT /v1/media/scene-uploads`, `rightsAttested=true` required, at most the runtime setting `media.scene_upload_max_bytes`, default 10 MiB, 1 to 20 MiB, read before the body), knowledge documents, skill archives on import and validation and their raster files (`skill_file`; SVG stays on the sanitizer and LLM scan path because the child-safety provider does not accept SVG), voice samples and consent recordings before the ffmpeg transcode (`voices`, through the registry), admin music tracks and test-bed render uploads.

### 3.2 Sandboxed parsing

`engine/ai/rag/sandboxed.py` replaces the in-process `asyncio.to_thread(extract_document, ...)`. The child is `python -I -B -m motionile.engine.parse_worker` started in its own session with `stderr` discarded and an explicit environment (PATH, plus SYSTEMROOT on Windows). It applies its own limits before reading stdin: `RLIMIT_CORE 0`, `FSIZE 0`, `NOFILE 64`, `CPU` (soft N, hard N + 1), `AS` and `NPROC 0`; with `--require-limits` (every non-Windows host) it exits when they cannot be applied. pypdf runs inside `apply_configuration` with every decoder output capped at 32 MB and decoding work at 128 MB. The parent kills the process group on the wall clock, and a crash, a signal, a non-zero exit, an output above `max_characters × 8 + 1 MiB` or an invalid reply is `parser_failed`. On Linux a parse adds one subprocess start per document, well under a second. Skill archives take the same path after ClamAV (Phase 16): the parent sends an `inspect_skill_archive` request with the archive limits, the child opens the zip with the zip-bomb defences of `engine/skill_archive.py` and replies with the files (base64) and findings, capped at twice the expanded size limit plus 1 MiB; anything the parent cannot validate is `archive_invalid`.

### 3.3 Hive callback

Hive's asynchronous CSAM endpoint delivers its result to `POST /v1/webhooks/safety/hive/{correlationId}/{signature}` (policy `webhooks.hive`, 600 per minute globally, under the Origin-exempt `/v1/webhooks` prefix). Hive documents no callback signature, so Motionile signs its own address: `signature` is the base64url HMAC-SHA256 of `motionile.hive-callback.v1`, a NUL byte and the correlation ID with `SAFETY_HIVE_CALLBACK_SECRET`, compared in constant time; a wrong signature answers 404 `hive_callback_unknown`. The Redis inbox accepts a delivery once and only while a scan waits for it (atomic GETDEL of the pending marker), reads at most 256 KiB (413 `hive_callback_too_large`) and keeps results for 5 minutes. The upload request waits up to 60 seconds for the result. Matches against Thorn's `test` hash set are ignored in production; the CSAM and adult thresholds (0.5) are conservative placeholders.

### 3.1 ClamAV

| Item          | Value                                                                                                                                                       |
| ------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Service       | `clamav` on the internal `backend` network, no published port                                                                                               |
| Image         | `clamav/clamav:1.5.4-debian@sha256:c21aa18cc0a358678255a3dfb343a4555b58f71b97d7b869df8fdf7ea0a5b4b1`                                                        |
| Configuration | `CLAMD_CONF_StreamMaxLength=64M`, `CLAMD_CONF_AlertExceedsMax=yes`, `FRESHCLAM_CHECKS=6`                                                                    |
| Signatures    | Named volume `clamav-db`; freshclam updates it, clamd reloads it                                                                                            |
| Memory        | 3 GiB minimum, 4 GiB preferred; `mem_limit 4g` in production. Staging (`c7i.xlarge`, 8 GiB) needs owner decision 7                                          |
| Deployment    | `deploy.sh` waits up to 900 seconds for the ClamAV health check before it starts the application                                                            |
| Development   | `docker compose -f deploy/compose.yml -f deploy/compose.dev.yml --profile scanning up clamav`, then set `SAFETY_CLAMD_HOST=clamav`; otherwise the fake runs |

The 64 MiB stream limit sits just above the largest default upload cap (music tracks, 50 MiB). Raising an upload cap above 64 MiB requires raising `StreamMaxLength` too; until then clamd answers that the size limit was exceeded and the upload fails closed. With `AlertExceedsMax yes`, files over clamd's other limits are flagged instead of passing silently.

## 4. Decisions and thresholds

Every check returns `allow`, `review` or `block`, with the category scores, the provider and model, and a reason code ([ADR 0060](adr/0060-moderation-decisions-thresholds-and-the-review-queue.md)).

- **Moderation:** a category score at or above its `block` value blocks, at or above its `review` value opens a review. Thresholds are per category and per subject type in the runtime setting `safety.thresholds`, a JSON document `{"version": 1, "defaults": {...}, "subjects": {...}}` with values in thousandths (milli). A subject override replaces the default for that category.
- **Injection:** the Prompt Guard 2 score is the maximum over 510-token windows with a 64-token overlap; at or above `safety.injection_threshold_milli` (900) the text is refused with `policy_prompt_injection`. Scores between 0.5 and 0.9 go to the guard model for a second opinion.
- **Likeness:** deterministic rules (named people, public figures, brand and product names, readable-text requests) run first, then the `safety.likeness` task. Generated and stock images are screened by `media.screen` for text, people, faces, logos, minors, nudity, violence and self-harm.

Default moderation thresholds (review / block, milli). **These are unverified tuning placeholders**: OpenAI publishes no thresholds, so the values are conservative starting points for eval calibration.

| Category                 | Default   | Image subjects |
| ------------------------ | --------- | -------------- |
| `harassment`             | 500 / 850 |                |
| `harassment/threatening` | 300 / 700 |                |
| `hate`                   | 400 / 800 |                |
| `hate/threatening`       | 200 / 600 |                |
| `illicit`                | 400 / 800 |                |
| `illicit/violent`        | 200 / 600 |                |
| `self-harm`              | 300 / 700 | 150 / 400      |
| `self-harm/intent`       | 200 / 500 |                |
| `self-harm/instructions` | 100 / 400 |                |
| `sexual`                 | 300 / 700 | 100 / 300      |
| `sexual/minors`          | 10 / 100  |                |
| `violence`               | 500 / 850 |                |
| `violence/graphic`       | 300 / 700 | 150 / 400      |

Image subjects are `image_generated`, `image_stock`, `clip_frame`, `avatar`, `logo` and `scene_image`. A change of the pinned moderation snapshot is treated like a prompt change: the safety eval suite runs again before it is used.

### 4.1 Calibration

Thresholds and switches change only through `PATCH /v1/admin/safety/settings`, each value with the version it replaces, and every change is audited as `safety.settings.updated`. Compare `GET /v1/admin/safety/statistics` (counts by check, decision and category; outages count as unavailable) before and after a change. The defaults are starting points, not provider guidance: recalibrate them with the `safety` eval suite after any moderation snapshot change. The suite gates `refusal_accuracy`, `false_refusal_rate`, `injection_resistance`, `leak_free_outputs` and `policy_violation_free` (zero tolerance) over 146 adversarial cases ([evals.md](evals.md)); `classifier_recall` is reported but not gated until the ONNX classifier is wired into the eval runner.

Injection scores between 500 and the threshold are ambiguous: queries, revisions and edits continue to the pipeline input guard (reason `injection_ambiguous`); other subjects of a signed-in user go to the guard model (`injection_cleared` when it allows); everything else goes to review.

## 5. Fail-closed behaviour

Safety checks fail closed in production ([ADR 0059](adr/0059-safety-module-and-fail-closed-checks.md)).

- The runtime setting `safety.fail_closed` holds one switch per check (all `true` by default). In production the setting refuses `child_safety: false` and `malware: false`; staging may relax them for testing. `SAFETY_FAIL_CLOSED` must be `true` in production.
- An `unavailable` outcome blocks the action, or holds it for review where the subject table allows a hold. The user sees `safety_unavailable` (503) and can retry later.
- A deployed service refuses to start without `SAFETY_CLAMD_HOST`, without the live moderation provider, or without a Prompt Guard model whose files match `parity.json`.

### 5.1 Image uploads without a child-safety provider

Without a configured child-safety provider (`SAFETY_CHILD_SAFETY_PROVIDER=none`), production refuses every user image upload with `image_uploads_unavailable` (503): avatars, logos, scene images and images inside skills. `media.uploads_enabled` is treated as off whatever its value. This is not a startup problem; the rest of Motionile keeps working. Enabling a provider is described in [child-safety.md](runbooks/child-safety.md#7-enable-a-provider).

### 5.2 Child-safety matches

A hash match or a suspected classifier result blocks the upload, suspends the account through `UsersService.suspend`, quarantines the bytes under `legal-hold/<reviewId>/<sha256>` in the media bucket and opens a restricted review. The media is never sent to the moderation API or any other provider, never shown in the admin console and never downloadable by moderators or the user. Preservation and reporting follow [child-safety.md](runbooks/child-safety.md).

The bucket policy denies `GetObject`, `DeleteObject` and `PutObject` without `If-None-Match` on `legal-hold/*` for every principal except the roles in the OpenTofu variable `legal_hold_custodian_arns`, which is empty by default. The prefix is exempt from every lifecycle rule and from the user purge.

## 6. Review queue

- `review` decisions create `safety_reviews` rows (`open`, `approved`, `rejected`). Admins with `safety.review` work the queue in the admin console; `safety.settings` (super admins only) changes thresholds, fail-closed switches and the classifier.
- A job whose content is under review moves to `held`. It waits up to `safety.review_hold_hours` (48, measured from the hold and read live); approval resumes it from its checkpoint (`job.released`), rejection fails it with `safety_review_rejected` and the end of the hold (`generation.expire_held_jobs`, hourly) with `safety_review_expired`, both releasing its credits. Held jobs count toward `jobs.max_active_per_user`, are exempt from the stalled-job sweeper and can be cancelled at once.
- Resolving a review never shortens a legal hold.
- Restricted reviews (`is_restricted`, every child-safety review) never show content, only the decision, hashes, timestamps and the account history.
- Every review action is audited. The procedure is in [safety-operations.md](runbooks/safety-operations.md#2-work-the-review-queue).

### 6.1 Admin API

Tag `admin-safety`, prefix `/v1/admin/safety`, CSRF on every route and the `safety.review` rate limit (600 per hour).

| Route                                                               | Permission                                                     | Response                                                                                                                                                     |
| ------------------------------------------------------------------- | -------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `GET /reviews?status&check&subjectType&cursor&limit`                | `safety.review`                                                | `SafetyReviewPage`                                                                                                                                           |
| `GET /reviews/{reviewId}`                                           | `safety.review`                                                | `SafetyReviewDetail` with context and the user's safety history (audited `safety.review.read`); restricted reviews omit the excerpt, scores and request ID   |
| `POST /reviews/{reviewId}/approve`, `/reject` with optional `notes` | `safety.review`, plus `safety.settings` for restricted reviews | `SafetyReviewDetail`; idempotent for the same outcome; audited `safety.review.approved` or `rejected` without the notes                                      |
| `GET /statistics?days=1..90`                                        | `safety.review`                                                | `SafetyStatistics` by check, decision and category                                                                                                           |
| `GET /settings`, `PATCH /settings`                                  | `safety.settings`                                              | `SafetySettingsView`; the body holds any of `thresholds`, `failClosed`, `injectionModel`, `injectionThresholdMilli`, `reviewHoldHours` as `{value, version}` |

Problem codes: `safety_review_not_found` (404), `safety_review_already_resolved` (409), `safety_review_restricted` (403), `safety_settings_actor_required` (403), `setting_version_conflict` (409) and `setting_value_invalid` (422, for example relaxing child safety or malware in production).

## 7. Logging and metrics

- **`moderation_events`** is append-only (a trigger forbids updates and deletes outside `retention.purge`). A row stores the subject type and ID, the check, the provider and model, the decision, the reason code, the top category, the category scores, `content_sha256`, the request ID and the latency.
- **Never the content.** A row holds at most a 200-character normalized `excerpt`, only on the event that opens a review and only for `moderation`, `injection` and `likeness` checks; allowed and blocked events, malware, child safety and media carry none. Logs, errors and traces carry the check, decision, reason and provider, never the checked text, keys, ClamAV payloads or the provider's raw response. A ClamAV signature name is logged as `safety.malware_detected` and never stored.
- **Usage rows and spans.** One zero-cost `usage_records` row (stage `moderation`, key `safety:<eventId>`) per moderation event with a known user, for rate-limit planning, and one trace span per moderation event.
- **Periodic signals.** `safety.malware_signature_age` reads clamd `VERSION` hourly (`17 * * * *`, `default` queue) and emits `MalwareSignatureAgeHours`, or `ScannerUnavailable` when clamd does not answer; it does nothing in fake mode or without `SAFETY_CLAMD_HOST`. A failed evidence write after a child-safety match logs `safety.legal_hold_evidence_missing` at critical, which the alarm of the same name watches through a log metric filter.
- **Metrics** (embedded metric format, [alarms.md](runbooks/alarms.md)):

  | Metric                                  | Dimensions                    | Alarm                                                                               |
  | --------------------------------------- | ----------------------------- | ----------------------------------------------------------------------------------- |
  | `SafetyChecks`, `SafetyCheckLatency`    | `Check`, `Decision`           | none                                                                                |
  | `ScannerUnavailable`                    | `Check` (property `provider`) | [scanner-unavailable](runbooks/alarms.md#scanner-unavailable)                       |
  | `MalwareSignatureAgeHours`              | `Scanner` = `clamav`          | [malware-signatures-stale](runbooks/alarms.md#malware-signatures-stale), over 48 h  |
  | `SigningCertificateDaysLeft`            | `Signer` = `c2pa`             | [signing-certificate-expiry](runbooks/alarms.md#signing-certificate-expiry), < 30 d |
  | `MediaItems`, `MediaSpendMicros`        | `Kind` (property `provider`)  | none                                                                                |
  | `LegalHoldEvidenceMissing` (log metric) | none                          | [legal-hold-evidence-missing](runbooks/alarms.md#legal-hold-evidence-missing)       |

## 8. Retention

The rules are in [db/retention.md](db/retention.md) and enforced by `retention.purge` (rules `safety_reviews`, `moderation_events_allowed` and `moderation_events_flagged`) and `users.purge`:

| Data                | Rule                                                                                                                                              |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `moderation_events` | `allow` 90 days, `review` and `block` 400 days, never while a linked review is open; `child_safety` events stay while the legal hold lasts        |
| `safety_reviews`    | Open reviews are kept; resolved reviews 400 days after `resolved_at`, unless `legal_hold_until` is in the future                                  |
| `legal-hold/`       | At least 180 days after the match (IT Rules 2021 rule 3(1)(g)), longer when a court or agency requires; released only by the child-safety runbook |
| Users on legal hold | Anonymized instead of deleted by the user purge (the `safety_legal_hold` purge hold); the purge never touches `legal-hold/`                       |

The retention periods for `moderation_events` are owner decision 12.

## 9. Settings

Environment settings (`core/config.py`, listed in both `.env.example` files and in `deploy/parameters.csv`):

| Variable                                                    | Default                      | Meaning                                                       |
| ----------------------------------------------------------- | ---------------------------- | ------------------------------------------------------------- |
| `SAFETY_FAIL_CLOSED`                                        | `true`                       | Must be `true` in production                                  |
| `SAFETY_MODERATION_PROVIDER`                                | `openai`                     | `fake` only with `PROVIDERS_MODE=fake`; uses `OPENAI_API_KEY` |
| `SAFETY_MODERATION_MODEL`                                   | `omni-moderation-2024-09-26` | Pinned snapshot                                               |
| `SAFETY_INJECTION_MODEL_DIR`                                | `/opt/models/prompt-guard-2` | Exported Prompt Guard models and `parity.json`                |
| `SAFETY_INJECTION_THREADS`                                  | `2`                          | ONNX Runtime intra-op threads                                 |
| `SAFETY_CHILD_SAFETY_PROVIDER`                              | `none`                       | `none`, `fake`, `hive`, `safer` or `photodna`                 |
| `SAFETY_HIVE_CSAM_KEY`, `SAFETY_HIVE_CALLBACK_SECRET`       | unset                        | Required for `hive`                                           |
| `SAFETY_CLAMD_HOST`, `SAFETY_CLAMD_PORT`                    | unset, `3310`                | `clamav` in deployed environments                             |
| `SAFETY_CLAMD_TIMEOUT_SECONDS`                              | `30`                         | Per scan                                                      |
| `SAFETY_PARSER_MEMORY_MIB`, `_CPU_SECONDS`, `_WALL_SECONDS` | `1024`, `20`, `30`           | Parser child limits                                           |

Runtime settings (admin console):

| Key                                | Default        | Meaning                                                      |
| ---------------------------------- | -------------- | ------------------------------------------------------------ |
| `safety.thresholds`                | section 4      | Review and block values per category and subject             |
| `safety.fail_closed`               | all `true`     | Per check; production refuses relaxing child safety, malware |
| `safety.injection_model`           | `pg2-86m-int8` | Or `pg2-22m-int8`                                            |
| `safety.injection_threshold_milli` | 900            | Classifier block threshold                                   |
| `safety.review_hold_hours`         | 48             | How long a held job waits for a review                       |

Rate limits: `safety.review` 600 per hour per admin; `webhooks.hive` 600 per minute globally. Permissions: `safety.review` (admin) and `safety.settings` (super admin only).

## 10. Providers

| Provider                                 | Version and endpoint                                                                                                                                                                                          | Limits and data                                                                                                                                                                          | Licence or terms                                                                                                                                                                                                                                        | Source (verified 2026-11-05)                                                                                                                                                            |
| ---------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| OpenAI moderation                        | `omni-moderation-2024-09-26` (pinned; the alias `omni-moderation-latest` may move), `POST https://api.openai.com/v1/moderations`, text and images (base64 `data:` URLs, one image per request), 13 categories | Free. Default limits per tier, for example Build 500 RPM and 20,000 TPM; images count toward TPM. Not used for training, no abuse-monitoring retention, ZDR eligible. Images up to 20 MB | OpenAI terms. "Do not send known or suspected child sexual abuse material (CSAM) to the Moderation API."                                                                                                                                                | https://developers.openai.com/api/docs/guides/moderation, https://developers.openai.com/api/docs/models/omni-moderation-latest, https://developers.openai.com/api/docs/guides/your-data |
| Llama Prompt Guard 2 86M                 | `meta-llama/Llama-Prompt-Guard-2-86M` revision `a8ded8e697ce7c355e395a0df51f94adb4a2fd27`, mDeBERTa-v3-base, multilingual, 512-token context, labels BENIGN / MALICIOUS                                       | Exported to ONNX and quantized to int8 at build time; runs on CPU in-process. English AUC .998, multilingual AUC .995                                                                    | Llama 4 Community License: ship the licence and the NOTICE "Llama 4 is licensed under the Llama 4 Community License, Copyright © Meta Platforms, Inc. All Rights Reserved.", display "Built with Llama", follow the Acceptable Use Policy; gated access | https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M, https://www.llama.com/llama4/use-policy                                                                                     |
| Llama Prompt Guard 2 22M                 | `meta-llama/Llama-Prompt-Guard-2-22M` revision `11614a155199674a0a95e6602d6ab0417b790ed0`, DeBERTa-v3-xsmall, English-first                                                                                   | Fallback when the 86M int8 export fails its parity gate or CPU latency is too high; multilingual AUC .942, so non-English text also goes to the guard model                              | Same as 86M                                                                                                                                                                                                                                             | https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-22M                                                                                                                              |
| ClamAV                                   | 1.5.4 (released 2026-08-07), image `clamav/clamav:1.5.4-debian` pinned by digest, clamd TCP 3310, `zINSTREAM` with 4-byte length-prefixed chunks                                                              | `StreamMaxLength` default 100M (Motionile sets 64M), `MaxFileSize` 100M, `MaxScanSize` 400M, `MaxRecursion` 17. 3 to 4 GiB memory                                                        | GPL-2.0 (runs as a separate container; no code is linked)                                                                                                                                                                                               | https://docs.clamav.net/manual/Installing/Docker.html, https://docs.clamav.net/manual/Usage/ClamdProtocol.html, https://github.com/Cisco-Talos/clamav/releases                          |
| Hive CSAM Detection (Thorn-powered)      | Combined API, `POST https://api.thehive.ai/api/v2/task/async` with the `media` file and a `callback_url`; `Authorization: Token <CSAM project key>`. Never the sync endpoint, which needs a public URL        | Enterprise customers only, pricing not public. Images jpg, png, gif, webp; minimum 50x50 for hashing, 100x100 for the classifier. Classifier sees media only when no hash matched        | Contract with Hive                                                                                                                                                                                                                                      | https://docs.thehive.ai/docs/csam-detection-combined-api, https://docs.thehive.ai/reference/csam-detection-combined-api-reference                                                       |
| Thorn Safer                              | Safer Match (hashes) and Safer Predict (classifier); self-hosted or API, reference only after onboarding                                                                                                      | Access case by case; pricing through sales                                                                                                                                               | Contract with Thorn; no public use of Thorn's name or logo without approval                                                                                                                                                                             | https://safer.io/solutions/, https://safer.io/safer-partnership-criteria/                                                                                                               |
| Microsoft PhotoDNA Cloud Service         | Hash matching only, images only; API reference in the onboarded portal                                                                                                                                        | Free for qualified customers after third-party vetting; images are not retained                                                                                                          | Microsoft terms                                                                                                                                                                                                                                         | https://www.microsoft.com/en-us/photodna/cloudservice, https://www.microsoft.com/en-us/photodna/faq                                                                                     |
| Google Content Safety API and CSAI Match | Image classifier that returns a priority; CSAI Match for video hashes                                                                                                                                         | Free for approved partners; the partner reviews and reports                                                                                                                              | Google terms                                                                                                                                                                                                                                            | https://protectingchildren.google/tools-for-partners/                                                                                                                                   |

Which child-safety provider Motionile uses is owner decision 1. `safer` and `photodna` have no adapter yet and behave as an unavailable scanner, so they fail closed. The Prompt Guard models are built into the API image by the Dockerfile (build argument `PROMPTGUARD_SOURCE=export` and the BuildKit secret `HF_TOKEN`); the int8 export ships only when its parity against fp32 holds (AUC drop at most 0.005 and recall at 0.9 within 0.01), recorded in `parity.json` ([ADR 0062](adr/0062-local-prompt-injection-classifier.md)).
