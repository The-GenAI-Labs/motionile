# 68. storyboard@3

- Status: Accepted
- Date: 2026-11-06
- Refines: [ADR 0043](0043-storyboard-version-2-with-citations.md)

## Context

`storyboard@2` is the plan the user reviews: scenes, narration, timing and citations of retrieved passages. Phase 13 needs the plan to carry four more things the user can see and edit before anything is spent: the video type ([ADR 0067](0067-format-skill-layer.md)), the brand profile ([ADR 0070](0070-brand-profiles-fonts-and-pronunciations.md)), the scene media to fetch or generate, and the factual claims with their sources so promotional formats can be checked for unsupported claims. Stored jobs already hold `storyboard@1` and `@2` documents and must keep reading back exactly as they were. Bring-your-own-model submissions are accepted as `storyboard@2` ([ADR 0051](0051-bring-your-own-model-render-path.md)).

## Decision

- **A new version, not an edit.** `engine/ai/storyboard_v3.py` defines `StoryboardV3` with `version: Literal[3]` (required, never inferred). It is a standalone `AiModel`, not a subclass of the `@2` model, because overriding `version` and `scenes` would be an incompatible override under pyright strict; it carries the same fields, validators and helpers (`scene_total_ms`, `planned_scenes`, `planned_total_ms`, `cited_chunk_ids`) plus `media_requests` and `media_request_count`.
- **New document fields.** `videoType` (a format slug), `brandProfileId` (nullable) and `claims` (at most 40). A `Claim` has `id`, `text` (1 to 300 characters), `source` (`user_input`, `knowledge_chunk` or `web_source`), `sourceRef` (required for chunk and web sources, at most 120 characters) and `sceneIds` (1 to 12, existing and unique).
- **Per-scene media requests.** `SceneV3.mediaRequests` holds at most three `MediaRequest` objects: `id`, `role` (`background`, `illustration`, `photo`, `b-roll`, `icon`), `description` (1 to 300), optional `mood`, `aspects` (unique and a subset of the storyboard aspects), `altText` (1 to 200) and the user's `selection`. `MediaSelection.kind` is `auto`, `stock`, `upload`, `none` or `regenerate`; `stock` requires `provider` (`pexels` or `pixabay`) and `stockId`, `upload` requires `assetId`, and `descriptionOverride` is allowed only for `auto` and `regenerate`.
- **Readers and validators accept `@1`, `@2` and `@3`.** `engine/ai/storyboard.py` picks the model by `version`. A stored job keeps the version it was created with; nothing is migrated in place. New web and MCP jobs are planned as `@3`.
- **Claims are checked by code.** `validate_claims(storyboard, inputs)` compares each claim with the claim inputs of the job (user input, retrieved chunk IDs, web source IDs) and reports `claim_unsupported`, `claim_source_unknown` and `claim_missing`; promotional formats block on them. Citations outside the retrieved set are still dropped as in ADR 0043.
- **Bring your own model stays on `@2` with `runtime@1`.** Accepting `@3` and `runtime@1.1` from MCP clients is a follow-up, because client-supplied media requests and brand references need their own ownership and rights checks.

## Consequences

- Editing a `@3` storyboard can change media selections and claims; the storyboard edit routes re-run the input guard on every text field and re-validate the whole document.
- The MCP resource catalogue exposes the `@3` JSON schema, and the `mcp` eval cassettes are re-recorded with the tool schema changes.
- Every consumer that switches on the version (composer, estimator, views, share page) must handle three versions; the contract tests pin each.
- `MAX_MEDIA_REQUESTS_PER_SCENE` (3) and `MAX_CLAIMS` (40) are schema limits; the effective per-job limit is the smaller of the format's `max_media_requests` and the runtime key `media.max_requests_per_job` (8).
