# 73. Computed AI disclosure and platform mapping

- Status: Accepted
- Date: 2026-11-06
- Refines: [ADR 0007](0007-official-apis-only-for-publishing.md), [ADR 0050](0050-provider-contract-and-credential-vault.md)

## Context

Every Motionile video is AI-assisted: the script is written by a model, narration is synthetic and scenes are generated code. Phase 13 adds photographic generated images, stock clips and continues to allow cloned voices, which platforms treat as realistic synthetic media. Platforms ask creators to disclose realistic AI content and may label posts automatically when they find C2PA credentials, and creators then cannot remove the label. India's IT Rules, as amended on 10 February 2026, require synthetically generated information to be prominently labelled and to carry permanent provenance metadata (https://www.meity.gov.in/static/uploads/2026/02/550681ab908f8afb135b0ad42816a1c9.pdf, verified 2026-11-05). The existing providers already send their platform fields: `containsSyntheticMedia` (YouTube), `is_ai_generated` (Instagram containers and Facebook Reels), `is_made_with_ai` (Threads containers), `is_aigc` (TikTok Direct Post, true by default) and `made_with_ai` (X, true by default). Nothing computed the values: they were provider defaults or the user's own target settings.

Platform fields from the current official references:

| Platform           | Field                                                | Source (verified 2026-11-05)                                                                                                                                                 |
| ------------------ | ---------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| YouTube            | `status.containsSyntheticMedia`                      | https://developers.google.com/youtube/v3/docs/videos ("realistic Altered or Synthetic content"); policy: https://support.google.com/youtube/answer/14328491                  |
| Instagram          | `is_ai_generated` on the container, only at creation | https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media                                                                          |
| Facebook Reels     | `is_ai_generated` on `video_reels`                   | https://developers.facebook.com/docs/graph-api/reference/page/video_reels/                                                                                                   |
| Threads            | `is_made_with_ai` on the container                   | https://developers.facebook.com/documentation/threads/reference/publishing                                                                                                   |
| TikTok Direct Post | `post_info.is_aigc`                                  | https://developers.tiktok.com/doc/content-posting-api-reference-direct-post (live fetch returned 503; text from the official page via the search index)                      |
| TikTok inbox       | none; the creator labels in the app                  | https://developers.tiktok.com/doc/content-posting-api-reference-upload-video                                                                                                 |
| X                  | `made_with_ai` on `POST /2/tweets`                   | https://api.x.com/2/openapi.json, https://docs.x.com/x-api/posts/create-post                                                                                                 |
| LinkedIn           | none; shows a C2PA icon                              | https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/post-api-schema?view=li-lms-2026-10, https://www.linkedin.com/help/linkedin/answer/a6282984 |
| Dev.to             | none; guidelines require an in-article disclosure    | https://dev.to/guidelines-for-ai-assisted-articles-on-dev                                                                                                                    |
| Other blogs        | none in the endpoints used                           | `docs/publishing.md` section 19                                                                                                                                              |

## Decision

- **Computed on completion, server-side.** `compute_disclosure(DisclosureInputs)` sets `jobs.ai_disclosure` when a job completes: `realistic_synthetic` if the job used any photographic generated image, any generated clip or a cloned voice; otherwise `ai_assisted`. Stock photos and clips are not AI and do not raise it. A legacy job with a null value is read as `ai_assisted`. Clients can only raise a disclosure, never lower a computed one.
- **Strictest field per platform.** `platform_disclosure(disclosure, platform, *, inbox_upload)` returns the field, value, whether it is required and locked, and the method:
  - YouTube `containsSyntheticMedia`: true only for `realistic_synthetic` (required and locked); false otherwise, because the field means realistic altered or synthetic content.
  - Instagram and Facebook Reels `is_ai_generated`, Threads `is_made_with_ai`, TikTok Direct Post `is_aigc` and X `made_with_ai`: true by default for every job, which the user may switch off for `ai_assisted`; true and locked for `realistic_synthetic`.
  - LinkedIn: content credentials, plus a disclosure caption line for `realistic_synthetic`.
  - Dev.to: an in-article line ("This article was created with the help of AI") is always required, because Motionile articles are AI-written. Other blogs: an in-article line, required for `realistic_synthetic`.
  - TikTok inbox upload: no API field; the composer warns the creator to label in the app (`creator_in_app`).
- **Stored and enforced on the target.** `publication_targets.ai_disclosure_required`, `ai_disclosure_applied` and `ai_disclosure_method` (`platform_field`, `caption_line`, `article_line`, `content_credentials`, `creator_in_app`) are set at creation. Database checks enforce `NOT required OR applied` and `applied = (method IS NOT NULL)`, so no path can drop a required disclosure. Turning off a required disclosure in the composer or through MCP `draft_publication` and `publish` answers `422 disclosure_required`. The API response carries `disclosure {required, applied, method, field, locked}`.
- **Agree with the manifest.** Every output carries a C2PA manifest with a generative-AI source type and the custom assertion `com.motionile.disclosure` ([ADR 0074](0074-c2pa-content-credentials-kms-signer-and-tsa-egress-exception.md)); API flags never contradict it.
- **Shown to viewers.** The job page, library and share page show "Made with AI" with details.

## Consequences

- YouTube, TikTok, Meta and LinkedIn may label posts automatically from the C2PA credentials, even where the API flag is false; that label cannot be removed by the creator (https://support.google.com/youtube/answer/14328491, https://support.tiktok.com/en/using-tiktok/creating-videos/ai-generated-content, verified 2026-11-05).
- The providers keep reading the same setting keys (`contains_synthetic_media`, `is_ai_generated`, `is_made_with_ai`, `is_aigc`, `made_with_ai`); Phase 13 computes the value, writes it into the target settings on create and on every update, and locks it when required. No provider request shape changes, and the `platform_specs` seeds keep their sources and dates.
- Owner decision open (design section 5, item 9): label every output as synthetically generated information under IT Rules 3(3), or only `realistic_synthetic`. Until decided, platform fields default to true and in-article lines appear where listed above.
- Graph API v27.0 adds post-edit disclosure on Page posts; Motionile pins v26.0, so the Facebook disclosure is set at publish only.
