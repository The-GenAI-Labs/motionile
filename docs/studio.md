# Motionile Studio

Motionile Studio is the browser video editor of Phase 21: the Studio agent in a chat panel beside a multi-track timeline. The design and its reasons are in [ADR 0092](adr/0092-studio-timeline-document-operations-and-export-compiler.md). This document is the reference for the timeline document, the operations, the API, the events, the settings, the storage layout and the web editor.

## 1. Ownership

`modules/studio` owns `studio_projects`, `studio_revisions` (append-only), `studio_assets` and `studio_exports` ([`db/schema.md`](db/schema.md)). The pure parts live in `engine/studio` (document, operations, inverse, ffmpeg compiler, media helpers, transcript captions) and `engine/ai/studio` (the agent). `studio` imports `auth`, `credits`, `generation`, `integrations`, `media`, `platform`, `safety` and `users` through their packages; no module imports `studio` (import-linter contract `nothing-imports-studio`). The MCP server reaches it through `mcp/backend/studio.py`.

## 2. Timeline document (`studio-timeline@1`)

The server owns the document; clients change it only through operations. Times are integer milliseconds. IDs are UUIDv7 strings.

| Object   | Fields                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| -------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Document | `schema` (`studio-timeline@1`), `name` (1 to 120 characters), `aspect` (`16:9`, `9:16`, `1:1`), `fps` (24, 25, 30, 60), `width` and `height` (set from the aspect at 1080p), `tracks`, derived `durationMs`                                                                                                                                                                                                                                                      |
| Track    | `id`, `kind` (`video`, `overlay`, `audio`, `caption`), `name` (at most 60), `muted`, `locked`, `hidden`, `clips`                                                                                                                                                                                                                                                                                                                                                 |
| Clip     | `id`, `assetId` or null, `kind` (`video`, `image`, `audio`, `text`, `caption`), `startMs`, `durationMs` (at least 50), `inMs`, `speed` (0.25 to 4), `volume` (0 to 2), `fadeInMs`, `fadeOutMs` (at most 10,000 and the clip length), `transitionIn` (`crossfade`, `fade_black`, `slide_left`, `zoom` with `durationMs` 100 to 5,000) or null, `transform` (`x`, `y`, `scale`, `rotation`, `opacity`), `filters` (`brightness`, `contrast`, `saturation`), `text` |
| Text     | `content` (1 to 500 characters), `font` (`sans`, `mono`, `display`), `size`, `weight`, `color` (a colour token), `align`, `background`                                                                                                                                                                                                                                                                                                                           |

Invariants, checked after every operation and when a document is loaded:

- at most 20 tracks, 500 clips and a 30-minute timeline;
- clips on one track never overlap;
- `inMs + durationMs × speed` stays inside the asset's duration (images have no source range);
- `video` tracks hold `video` and `image` clips, `overlay` tracks also `text` clips, `audio` tracks `audio` clips, `caption` tracks `caption` clips; text and caption clips have no asset, every other clip has a ready asset of the project;
- a transition needs a clip that ends where it starts on the same track and enough source on both sides for its length.

The width and height follow from the aspect and the export resolution: 1280 × 720 or 1920 × 1080 for 16:9, 720 × 1280 or 1080 × 1920 for 9:16, 720 × 720 or 1080 × 1080 for 1:1. The project view returns the 1080p size.

## 3. Operations

A request sends `ops` (1 to 200) that are applied in order as one revision: if any operation fails, nothing is saved.

| Operation                      | Effect                                                                                                                                                                                                                 |
| ------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `add_clip`                     | Adds `clip` to `trackId`                                                                                                                                                                                               |
| `move_clip`                    | Moves `clipId` to `startMs`, optionally to another track that accepts it (`trackId`)                                                                                                                                   |
| `trim_clip`                    | Moves the `edge` (`start` or `end`) of `clipId` to the timeline position `toMs`; the start edge also moves `inMs`                                                                                                      |
| `split_clip`                   | Splits `clipId` at the timeline position `atMs`; the right part gets `newClipId` or a server ID                                                                                                                        |
| `delete_clips`                 | Removes `clipIds`                                                                                                                                                                                                      |
| `ripple_delete`                | Removes `clipIds` and closes the gaps on their tracks                                                                                                                                                                  |
| `set_clip_properties`          | Sets any of `speed`, `volume`, `fadeInMs`, `fadeOutMs`, `transform`, `filters`, `text` on `clipId`                                                                                                                     |
| `set_transition`               | Sets or clears (`transition: null`) the incoming transition of `clipId`                                                                                                                                                |
| `add_track`                    | Adds `track` at `index` (default: the end)                                                                                                                                                                             |
| `update_track`                 | Sets any of `name`, `muted`, `locked`, `hidden` on `trackId`                                                                                                                                                           |
| `delete_track`                 | Removes `trackId` and its clips                                                                                                                                                                                        |
| `reorder_tracks`               | Sets the track order to `trackIds` (all of them, once each); the first track is drawn on top                                                                                                                           |
| `add_captions_from_transcript` | Adds caption clips for the words heard in `sourceClipId`, from its asset's transcript, to the caption track `trackId` or to a new caption track (`newTrackId`), with an optional `style`; the server computes the cues |
| `set_project`                  | Sets any of `name`, `aspect`, `fps`                                                                                                                                                                                    |

Clip operations and `delete_track` on a locked track fail with `studio_track_locked`; `update_track` can unlock it. A client may send placeholder IDs for new tracks and clips; the response's `ops` carry the IDs the server assigned and the captions it created.

Failures answer `422` with one of these codes and `opIndex`, the index of the failing operation: `studio_invalid_document`, `studio_duplicate_id`, `studio_limit_exceeded`, `studio_track_not_found`, `studio_clip_not_found`, `studio_track_kind_mismatch`, `studio_clip_kind_mismatch`, `studio_clip_overlap`, `studio_source_range_exceeded`, `studio_trim_out_of_range`, `studio_split_out_of_range`, `studio_fade_too_long`, `studio_property_not_applicable`, `studio_transition_unsupported`, `studio_transition_needs_neighbour`, `studio_transition_too_long`, `studio_transition_needs_handle`, `studio_invalid_track_order`, `studio_transcript_unresolved` and `studio_empty_change`; `studio_track_locked`, `studio_asset_not_found` and `studio_transcript_unavailable` answer `409`.

The web port of the operations is checked against `tests/fixtures/studio/ops-parity.json` (`studio-ops-parity@1`): a set of assets and cases, each with a starting document, the operations and either the expected document or the expected error `code` and `opIndex`. The server test `tests/unit/engine/studio/test_ops_parity.py` reads the same file. Regenerate it from the server implementation, never by hand.

## 4. Revisions, undo and restore

Every change writes one revision and increments the project `version`. Requests carry `baseVersion`; when the project moved, the answer is `409 studio_version_conflict` with `currentVersion`, and nothing is saved. A revision has a `number` (equal to the version it produced), `author` (`user` or `agent`), `kind` (`create`, `edit`, `undo`, `redo`, `restore`), a `summary` and, for undo, redo and restore, `targetNumber`.

- **Undo** applies the inverse of the newest revision on the undo stack; **redo** re-applies the newest undone revision. Both answer `409 studio_nothing_to_undo` or `studio_nothing_to_redo` when the stack is empty. A new edit clears the redo stack. The stacks keep 100 entries.
- **Restore** rebuilds the timeline of an earlier revision `number` and saves it as a new revision; `409 studio_restore_unavailable` when the earlier timeline no longer fits the project's media.

## 5. API

Every route needs a signed-in session, answers RFC 9457 problems and uses the `api.default` policy unless noted. `studio.enabled` off answers `503 studio_unavailable`, `studio.agent_enabled` off `503 studio_agent_unavailable`. Another user's project, asset or export answers `404`.

| Method and path                                              | Operation ID              | Request                                                                 | Response                     | Policy          |
| ------------------------------------------------------------ | ------------------------- | ----------------------------------------------------------------------- | ---------------------------- | --------------- |
| `GET /v1/studio/projects?cursor&limit`                       | `studio_list_projects`    |                                                                         | `200 ProjectPage`            |                 |
| `POST /v1/studio/projects`                                   | `studio_create_project`   | `ProjectCreateRequest {name, aspect?, fps?}`                            | `201 ProjectView`            | `studio.write`  |
| `GET /v1/studio/projects/{projectId}`                        | `studio_get_project`      |                                                                         | `200 ProjectView`            |                 |
| `PATCH /v1/studio/projects/{projectId}`                      | `studio_rename_project`   | `ProjectRenameRequest {name, baseVersion}`                              | `200 RevisionResultView`     | `studio.write`  |
| `DELETE /v1/studio/projects/{projectId}`                     | `studio_delete_project`   |                                                                         | `204`                        | `studio.write`  |
| `GET /v1/studio/projects/{projectId}/revisions?cursor&limit` | `studio_list_revisions`   |                                                                         | `200 RevisionPage`           |                 |
| `POST /v1/studio/projects/{projectId}/revisions`             | `studio_create_revision`  | `RevisionCreateRequest {baseVersion, ops, summary?}`                    | `201 RevisionResultView`     | `studio.write`  |
| `GET /v1/studio/projects/{projectId}/revisions/{number}`     | `studio_get_revision`     |                                                                         | `200 RevisionDetailView`     |                 |
| `POST /v1/studio/projects/{projectId}/undo`                  | `studio_undo_revision`    | `HistoryRequest {baseVersion}`                                          | `201 RevisionResultView`     | `studio.write`  |
| `POST /v1/studio/projects/{projectId}/redo`                  | `studio_redo_revision`    | `HistoryRequest {baseVersion}`                                          | `201 RevisionResultView`     | `studio.write`  |
| `POST /v1/studio/projects/{projectId}/restore`               | `studio_restore_revision` | `RestoreRequest {baseVersion, number}`                                  | `201 RevisionResultView`     | `studio.write`  |
| `GET /v1/studio/projects/{projectId}/assets`                 | `studio_list_assets`      |                                                                         | `200 AssetList`              |                 |
| `GET /v1/studio/projects/{projectId}/assets/events`          | `studio_follow_assets`    |                                                                         | `text/event-stream`          |                 |
| `GET /v1/studio/projects/{projectId}/assets/{assetId}`       | `studio_get_asset`        |                                                                         | `200 AssetView`              |                 |
| `POST /v1/studio/projects/{projectId}/assets/imports`        | `studio_import_job`       | `JobImportRequest {jobId, aspect?}`                                     | `202 AssetView`              | `studio.upload` |
| `PUT /v1/studio/projects/{projectId}/assets/uploads`         | `studio_upload_asset`     | multipart, one `file` part                                              | `201 AssetView`              | `studio.upload` |
| `DELETE /v1/studio/projects/{projectId}/assets/{assetId}`    | `studio_delete_asset`     |                                                                         | `204`                        | `studio.write`  |
| `POST /v1/studio/projects/{projectId}/agent`                 | `studio_run_agent_turn`   | `AgentTurnCreateRequest {message, baseVersion}`                         | `text/event-stream`          | `studio.agent`  |
| `POST /v1/studio/projects/{projectId}/exports/estimate`      | `studio_estimate_export`  | `ExportEstimateRequest {resolution?}`                                   | `200 ExportEstimateView`     |                 |
| `POST /v1/studio/projects/{projectId}/exports`               | `studio_create_export`    | `ExportCreateRequest {resolution?, baseVersion?}` and `Idempotency-Key` | `202 ExportView`, `Location` | `studio.export` |
| `GET /v1/studio/projects/{projectId}/exports?cursor&limit`   | `studio_list_exports`     |                                                                         | `200 ExportPage`             |                 |
| `GET /v1/studio/exports/{exportId}`                          | `studio_get_export`       |                                                                         | `200 ExportView`             |                 |
| `POST /v1/studio/exports/{exportId}/cancel`                  | `studio_cancel_export`    |                                                                         | `200 ExportView`             | `studio.write`  |
| `GET /v1/studio/exports/{exportId}/events`                   | `studio_follow_export`    |                                                                         | `text/event-stream`          |                 |

Views:

- `ProjectView`: `id`, `name`, `aspect`, `fps`, `width`, `height`, `durationMs`, `version`, `document`, `assets` (`AssetView[]`), `canUndo`, `canRedo`, `mediaExpiresAt` (when the signed URLs in the response stop working; read the project again before then), `createdAt`, `updatedAt`.
- `AssetView`: `id`, `kind` (`video`, `audio`, `image`), `source` (`upload`, `motionile_job`), `status` (`pending`, `processing`, `ready`, `failed`), `label`, `durationMs`, `width`, `height`, `hasAudio`, `transcript` (`none`, `pending`, `ready`, `unavailable`, `limit_reached` when the daily transcription allowance is spent), `thumbnailCount`, `errorCode`, and once ready the signed `proxyUrl` (720p H.264 and AAC, a keyframe every second), `posterUrl`, `thumbnailsUrl` (a strip of `thumbnailCount` frames side by side) and `waveformUrl` (JSON peaks).
- `RevisionResultView`: `revision` (`StudioRevisionView`), `ops` (as applied, with server IDs) and `project` (`ProjectView`).
- `ExportView`: `id`, `projectId`, `projectVersion`, `status` (`queued`, `preparing`, `encoding`, `signing`, `storing`, `completed`, `failed`, `cancelled`), `progress` (0 to 100), `resolution`, `width`, `height`, `durationMs`, `creditsEstimated`, `creditsReserved`, `creditsCharged`, `aiDisclosure`, `contentCredentials` (`status` `unsigned`, `verified` or `failed`, `trust`), `videoUrl` (signed, only once delivered), `errorCode`, `errorMessage`, `createdAt`, `updatedAt`, `completedAt`, `deliveredAt` (when the signed MP4 reached `media/`; a `completed` export may briefly have no `deliveredAt` and no `videoUrl`).

Other problem codes: `409 studio_project_limit_reached` (`studio.max_projects_per_user`), `409 studio_asset_limit_reached` (`studio.max_assets_per_project`), `409 studio_asset_in_use` (deleting an asset that clips use), `409 studio_asset_not_ready`, `404 studio_job_not_found` (no such video of yours), `409 studio_job_not_importable` (your video is not completed or has no such rendition), `409 studio_daily_asset_limit_reached` (`studio.max_assets_per_user_per_day` uploads and imports since UTC midnight, deleted media included), `413 studio_upload_too_large`, `422 studio_upload_rejected` with the reasons `studio_upload_unreadable`, `studio_upload_format_unsupported`, `studio_upload_too_long` and `studio_upload_resolution_too_large`, the safety codes of [`safety.md`](safety.md) for malware, child-safety and moderation refusals, `422 studio_project_empty` (exporting an empty timeline), `409 studio_export_in_progress` (one active export per project), `409 studio_export_not_cancellable` (the export finished, or its signed file already exists: status `storing` or checkpoint `signed`), `402 insufficient_credits`, the admission codes of the generation caps, and `429 too_many_streams` when a user already follows five Studio event streams.

## 6. Events

Every stream sends `: heartbeat` comments every 15 seconds and counts towards the five Studio streams a user may hold.

- **Assets** (`studio_follow_assets`): `snapshot` `{assets: AssetView[]}` first and every 10 seconds, `asset` (one `AssetView`) when an item changes and `asset_removed` `{assetId}` when it is deleted.
- **Export** (`studio_follow_export`): `snapshot` (`ExportView`), then `progress` (`ExportView`) on every change; the stream ends after `failed` or `cancelled`, or after `completed` once `deliveredAt` is set.
- **Agent turn** (`studio_run_agent_turn`): `turn.started` `{turnId, creditsReserved}`, then either `turn.completed` `{turnId, reply, summary, creditsCharged, steps, result}` where `result` is a `RevisionResultView` or null when the agent changed nothing, or `turn.failed` `{turnId, code, message}`. A failed turn changes and charges nothing. Every text the agent writes (titles, captions, track and project names) is moderated as on-screen text before it is saved. Failure codes are `studio_version_conflict`, `insufficient_credits`, the admission codes, the safety codes, the `policy_*` codes of the input guard (for example `policy_prompt_injection`), `studio_agent_budget_exceeded`, the operation codes of section 3 or `studio_agent_failed` (the model's last proposal was still invalid after `studio.agent_max_steps` attempts), the LLM codes (`llm_unavailable`, `llm_timeout`) and `internal_error`.

## 7. Agent

The agent is the LLM task `studio.agent` (prompt `studio.agent`, eval suite `studio`). The message passes moderation and the input guard; the document, clip text and transcripts enter the prompt only as delimited `<studio_document>` and `<transcript>` blocks. The model answers `{reply, ops, summary}`; code validates the operations, sends a rejected batch back with its error, applies the result as one `agent` revision and scans the reply and summary. A turn reserves `charging.studio_agent_turn_credits` and commits them only with a successful turn. With `PROVIDERS_MODE=fake` the agent understands "make it 9:16" (also square and 16:9), "add title <text>", "add captions" and "cut silences"; anything else is a reply without operations.

## 8. Media

- **Uploads** are video or audio files (MP4, MOV, Matroska, WebM, 3GP, M4A, MP3 or WAV containers with H.264, HEVC, VP8, VP9, AV1, MPEG-4 or ProRes video) up to `studio.upload_max_bytes` (default 60 MiB, at most 64 MiB, the ClamAV stream limit) and `studio.upload_max_seconds`. The body is read as a counted stream, scanned for malware before anything parses it, probed with ffprobe and, for video, three sampled frames go through the child-safety scanner and then moderation.
- **Imports** reference the rendition of one of your completed videos. When the same rendition was already processed for one of your projects, its source copy, proxy, poster, strip, waveform and transcript are copied and the new item is `ready` at once, without processing or transcription.
- **Allowance.** Uploads and imports count toward `studio.max_assets_per_user_per_day` per UTC day (a Redis counter, `studio.asset_starts`), so deleting media does not restore the allowance.
- **Screening** (`studio.screen_asset`, `default` queue, `worker-default`) copies an imported rendition, probes the file with the container allowlist, sends three sampled frames of an uploaded video through the child-safety scanner and then moderation (a refusal fails the item with the safety code and deletes both its `private/` and `media/` objects; child-safety evidence goes only to the legal-hold vault of `safety`), and transcribes sounding media up to `studio.transcript_max_seconds` within `studio.transcript_daily_seconds_per_user` per UTC day (past it, `transcript` is `limit_reached` and the item still becomes ready). Every real transcription writes a `usage_records` row. A screened item moves to `processing` with `screened_at` set.
- **Processing** (`studio.process_asset`, `render` queue) refuses an item that was not screened, then writes the edit proxy, poster, thumbnail strip and waveform peaks. Without a transcript, `add_captions_from_transcript` answers `studio_transcript_unavailable`.
- **Stalls.** `studio.fail_stalled_assets` defers a stuck item again up to three times and then fails it with `studio_asset_stalled`; an unexpected error on the last attempt fails it with `studio_asset_failed`. Every terminal failure deletes the item's objects.

## 9. Export

`studio.run_export` (`render` queue) compiles the document with `engine/studio/compile.py`, encodes H.264 and AAC at the chosen resolution through `engine/ffmpeg.py`, signs the MP4 with content credentials, verifies the manifest and stores it. Text and captions are drawn with libass from the bundled runtime fonts. The disclosure is `realistic_synthetic` when any used Motionile video is, otherwise `ai_assisted`.

The signed MP4 and its signed poster stay under `work/studio-exports/<exportId>/` until the transaction that completes the export and commits its credits has committed; only then are they copied to `media/` and `deliveredAt` set. A cancellation is accepted only until the signed file exists. Stuck exports are handled by `studio.fail_stalled_exports` ([`billing.md`](billing.md#charging-motionile-studio)); an unexpected error on the last attempt fails the export with `studio_export_failed`.

Price: `charging.studio_export_base_credits + ceil(durationMs × rate / 1,000,000)` in integer arithmetic, with `rate` = `charging.studio_export_millicredits_per_second_720p` (100) or `charging.studio_export_millicredits_per_second_1080p` (200). The estimate is reserved at creation (after the generation admission caps), `min(formula, reservation)` is committed on completion and everything is released on failure or cancellation. A repeated `Idempotency-Key` returns the first export.

## 10. Settings

| Key                                                    | Default    | Purpose                                                    |
| ------------------------------------------------------ | ---------- | ---------------------------------------------------------- |
| `studio.enabled`                                       | `true`     | Accept new projects, edits, agent turns and exports        |
| `studio.agent_enabled`                                 | `true`     | Accept new agent turns                                     |
| `studio.max_projects_per_user`                         | 50         | Projects per user                                          |
| `studio.max_assets_per_project`                        | 50         | Media items per project                                    |
| `studio.upload_max_bytes`                              | 62,914,560 | Largest upload, at most 67,108,864                         |
| `studio.upload_max_seconds`                            | 1,800      | Longest upload                                             |
| `studio.transcript_max_seconds`                        | 600        | Longest transcribed audio; 0 turns transcription off       |
| `studio.agent_max_steps`                               | 3          | Model calls per turn                                       |
| `studio.agent_token_budget`                            | 40,000     | Tokens per turn                                            |
| `charging.studio_agent_turn_credits`                   | 2          | Credits per successful turn                                |
| `charging.studio_export_base_credits`                  | 2          | Base credits per export                                    |
| `charging.studio_export_millicredits_per_second_720p`  | 100        | Per-second rate at 720p                                    |
| `studio.max_assets_per_user_per_day`                   | 100        | Uploads and imports per user per UTC day, 1 to 1,000       |
| `studio.transcript_daily_seconds_per_user`             | 3,600      | Transcribed seconds per user per UTC day, 60 to 86,400     |
| `studio.transcript_cost_micros_per_minute`             | 6,000      | Recorded provider cost per transcribed minute (not public) |
| `charging.studio_export_millicredits_per_second_1080p` | 200        | Per-second rate at 1080p                                   |

Rate-limit policies: `studio.write` (600 a minute per user), `studio.upload` (30 an hour), `studio.agent` (30 an hour) and `studio.export` (10 an hour) ([`security/rate-limits.md`](security/rate-limits.md)).

## 11. Storage

| Prefix                                                    | Contents                                                                                                                                                                                                                                                   |
| --------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `private/u/<userId>/studio/<projectId>/assets/<assetId>/` | `original.<ext>`, the scanned upload, written by the API; private, never on the CDN, only read by the render worker                                                                                                                                        |
| `media/u/<userId>/studio/<projectId>/assets/<assetId>/`   | `source.mp4` (the copy of an imported rendition), `proxy.mp4` or `proxy.m4a`, `poster.jpg`, `thumbnails.jpg`, `waveform.json` and `transcript.json`, all written by the render worker; delivered only as signed URLs or through the owner's signed cookies |
| `media/u/<userId>/studio/<projectId>/exports/<exportId>/` | `video.mp4` (signed) and `poster.jpg`                                                                                                                                                                                                                      |
| `work/studio-exports/<exportId>/`                         | Checkpointed `encoded.mp4`, `signed.mp4` and the signed `poster.jpg` until delivery; the 7-day `work/` lifecycle rule removes leftovers                                                                                                                    |

Deleting a project or the account removes its rows (revisions with their project) and these prefixes, releases the reservations of active exports and commits the charge of an export whose signed file already exists. The data export of an account includes each project's document, media list and exports.

## 12. MCP

| Tool                    | Scope          | Notes                                                                                                                      |
| ----------------------- | -------------- | -------------------------------------------------------------------------------------------------------------------------- |
| `list_studio_projects`  | `studio:read`  | Free, read only                                                                                                            |
| `get_studio_project`    | `studio:read`  | Free, read only; returns the document and the `version` to send as `baseVersion`                                           |
| `edit_studio_project`   | `studio:write` | Free; the operations of section 3 as one revision; clip text is screened as `mcp_input`                                    |
| `export_studio_project` | `studio:write` | Spends credits; needs `maxCredits` and `idempotencyKey`, checks the daily limit and records the spend with `reserve_spend` |

## 13. Web editor

`apps/web/src/features/studio` backs `/studio` and `/studio/[projectId]` in the signed-in `(user)` group (entry "Studio" in `userNavigation`; `/studio` is in `NONCE_CSP_ROUTE_PREFIXES` and the proxy matcher).

### 13.1 Layout

- **`/studio`** lists your projects as cursor pages with create (name, shape and frame rate), rename (sent with the summary's `version` as `baseVersion`) and a confirmed delete. An empty list offers "Import a Motionile video" and "Upload footage": both create a project and open it with `?start=import` (the import dialog opens) or `?start=upload` (the upload control takes the focus).
- **`/studio/[projectId]`** fills the viewport without page scroll: the page marks itself `data-workspace="full"`, which hides the app sidebar and header (`globals.css`). The assistant is on the left at 25 % of the width, resizable from 20 % to 40 % with a focusable `role="separator"` (arrow keys by 1 %, Shift by 5 %, Home and End); the width is remembered per user in `localStorage` (`mo-studio-layout:<userId>`). Below 1024 px the assistant moves into a drawer opened from the top bar. The editor takes the rest: the top bar (back link, project name with inline rename, shape, save status, undo, redo, version history with restore, shortcut help and Export), then the media bin, the preview and the inspector, and the timeline across the full width. The timeline and the preview load with `next/dynamic`.
- **Media bin.** Lists the project media with poster, length and status, kept live by the assets stream (`snapshot`, `asset`, `asset_removed`; four failed reconnects fall back to polling the list every three seconds). "Import a Motionile video" lists your finished videos from the library. "Upload footage" sends `PUT .../assets/uploads` with one `file` part, shows a progress bar and states the limits (`studio.upload_max_bytes`, `studio.upload_max_seconds`) before anything is sent; `413` and the `422` reasons map to plain messages. A ready item is added at the playhead with "Add", or dragged onto a track. Deleting an item that clips use explains `studio_asset_in_use`. The daily allowance `studio.max_assets_per_user_per_day` is stated under the upload control and `409 studio_daily_asset_limit_reached` names its `limit`; an item whose `transcript` is `limit_reached` shows a plain note that today's speech-to-text allowance (`studio.transcript_daily_seconds_per_user`) is used up, not an error. Failed items explain `studio_asset_failed`, `studio_asset_stalled` and the safety codes.
- **Inspector.** With one clip selected: start, length, source in point, speed, fades, volume, position, scale, rotation, opacity, colour filters, text (words, font, size, weight, colour, alignment, background) and the incoming transition, each only where the clip kind has it. A change is committed when the field loses focus or Enter is pressed. With a track selected: name, muted, locked, hidden. With nothing selected: the project shape and frame rate.
- **Timeline.** Video, overlay, audio and caption tracks with mute, lock, hide and delete; a ruler that scrubs the playhead; zoom with Ctrl or Cmd and the mouse wheel, the slider or `=` and `-`; clips with thumbnail strips; drag to move (also onto another track), drag an edge to trim, snapping to the playhead and clip edges (`S` turns it off); split, delete, ripple delete, crossfade and add a track. Only the clips inside the visible window, plus 400 px on each side, are rendered.
- **Assistant.** The conversation is a `role="log"` live region. A message (at most 2,000 characters, with a counter) is sent as `POST .../agent` with the current `baseVersion` after pending edits are saved. The reply shows the summary of the changes, the credits charged and the number of model steps, with "Undo this change" while the agent revision is still the newest. The price per turn is the public setting `charging.studio_agent_turn_credits`; nothing is hardcoded. Suggestions fill in the message ("Add captions", "Cut silences", "Make it 9:16", "Add a title: ") so that nothing is spent without a send. Failure codes map to plain text (`policy_*`, `studio_agent_budget_exceeded`, `insufficient_credits`, `llm_*`), and `studio.agent_enabled` off disables the panel.
- **Export.** 720p or 1080p, priced by `POST .../exports/estimate`; the export is created with an `Idempotency-Key` that one submission keeps across retries of transient failures and with the current `baseVersion`, followed by `GET /v1/studio/exports/{id}/events` (progress bar and a live region), cancellable until the export is `storing` (a `409 studio_export_not_cancellable`, which also comes while `signing` once the signed file exists, removes the button and explains it), shown as "Finishing" while it is `completed` without `deliveredAt`, and offers the signed download with its Content Credentials status only once `videoUrl` is set. `studio_export_failed` and `studio_export_stalled` map to plain text. Past exports are listed. Publishing a Studio export is not offered (section 14).

### 13.2 Keyboard

| Keys                                       | Action                                                                  |
| ------------------------------------------ | ----------------------------------------------------------------------- |
| Space                                      | Play or pause (not while a button, link or other control has the focus) |
| J, K, L                                    | Play backwards, stop, play forwards; J or L again goes 2× then 4×       |
| Left arrow, Right arrow                    | Step one frame; with Shift, one second                                  |
| Home, End                                  | Go to the start or the end                                              |
| Ctrl or Cmd + K                            | Split the selected clips, or every clip, at the playhead                |
| Backspace or Delete; Shift + Backspace     | Delete the selected clips; ripple delete                                |
| Ctrl or Cmd + Z; Shift + Ctrl or Cmd + Z   | Undo; redo                                                              |
| T                                          | Add a title at the playhead                                             |
| S                                          | Turn snapping on or off                                                 |
| `=`, `-`; Ctrl or Cmd + wheel              | Zoom in or out                                                          |
| Alt + Left arrow, Alt + Right arrow        | Select the previous or next clip                                        |
| Escape                                     | Clear the selection                                                     |
| Enter, Shift + Enter (on a clip)           | Select the clip; add it to the selection                                |
| Arrow keys, Shift + arrow keys (on a clip) | Nudge the selected clips by 100 ms or one second                        |
| `[`, `]` (on a clip)                       | Trim the start or the end to the playhead                               |
| ?                                          | Show the shortcuts                                                      |

Shortcuts are ignored while the focus is in a text field, a select, the inspector or a dialog. Split is Ctrl or Cmd + K only, because `S` toggles snapping.

### 13.3 Edit model

- `lib/ops.ts` and `lib/document.ts` port `engine/studio/ops.py` and `document.py`: every public and internal operation, the settle step, the schema bounds and invariants with the same codes, and `inverseOps`. `tests/unit/studio-ops-parity.test.ts` runs every case of `tests/fixtures/studio/ops-parity.json` and checks the result, the refusal code and `opIndex`, and that the inverse restores the document exactly.
- An edit is applied locally at once; an edit the port refuses is never sent and is explained. New tracks and clips get placeholder IDs (`00000000-0000-7000-8000-…`). `lib/revision-queue.ts` debounces edits by 400 ms and sends them as one `POST .../revisions` of at most 200 operations; one request is in flight at a time. On `201` it adopts the returned project and version and rewrites pending edits and the selection to the IDs the server assigned (matched position by position against the returned `ops`). On `409 studio_version_conflict` it reloads the project and replays the sent and pending edits on top; if they no longer apply they are discarded with a message. On `422`, a safety refusal of clip text (`content_blocked`, `content_held`, `policy_*`) or a `409` operation code such as `studio_track_locked`, the batch is rolled back with the code in plain words and later edits are replayed. Safety refusals of project names (create and rename) are shown inside the form that sent them, and agent turns refused for their titles or captions show the refusal in the conversation. Network failures are retried twice, three seconds apart.
- Undo, redo, restore and rename save pending edits first and then call the server, so agent and MCP revisions are part of the same history. The editor warns before the page is closed while edits are unsaved.
- Selection, playhead, zoom, snapping, the panel width, dialogs and drag previews live in the Zustand store `studio-editor.store.ts`; the project, media, revisions and exports live in TanStack Query. The project is fetched again a minute before `mediaExpiresAt`.

### 13.4 Preview limitations

The preview composes the timeline in the browser from the 720p proxies: one `<video>` or `<audio>` element per track, re-synchronised with the playhead when it drifts more than 150 ms, so it is close to the export but not frame-exact; the export is the reference.

- Volumes above 100 % play at 100 % (media elements cannot amplify).
- Transitions preview as a fade-in of the incoming clip over the transition length; slide and zoom are not animated and the outgoing clip is not blended.
- Text uses the web fonts: `display` is shown in Geist Sans, while the export uses Space Grotesk, so line breaks can differ. Outline and box backgrounds approximate the libass styles.
- Brightness is approximated with CSS `brightness(1 + value)`; ffmpeg's `eq` adds to the luma.
- Playing backwards (J) seeks frame by frame instead of playing, and is choppy.
- Audio clips have no waveform on the timeline: `waveformUrl` is on the media origin, which the web `connect-src` (ADR 0010) does not allow to be fetched.

## 14. Not yet done

- Publishing a Studio export through the publish composer: `publications.job_id` is required today, so a Studio export cannot be a publication source yet.
- Uploads above 64 MiB, which need a streaming malware scan.
- Stock, music and image assets in the media bin, and C2PA ingredients for the imported videos.
- Waveforms on the timeline: the peaks need to reach the browser through the API (for example inline in `AssetView`) or an ADR 0010 change that lets `connect-src` read them.
