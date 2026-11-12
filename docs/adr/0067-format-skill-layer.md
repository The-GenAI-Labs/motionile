# 67. Format skill layer

- Status: Accepted
- Date: 2026-11-06
- Refines: [ADR 0042](0042-user-skills-as-delimited-data.md), [ADR 0029](0029-scene-builders-assembled-by-code.md)

## Context

Until Phase 13 every job was an educational explainer. The skill loader accepts exactly three system layers (5 `style`, 10 `visual`, 15 `domain`, `docs/ai-pipeline.md` section 7), and the explainer structure (hook, explanation, recap) is baked into the planner prompt. Phase 13 adds product demos, promos, announcements, tutorials, listicles, data stories and more. Each of these differs in structure, pacing, hook rules, call to action, duration presets, default aspects and the honesty rules for claims, so a single prompt with conditionals would grow without bound and could not be evaluated per type. The owner brief names ten video types; the eleventh, `feature-highlight`, is an owner decision (design section 5, item 13).

Options considered:

| Option                                                         | Verdict                                                                                                                             |
| -------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| Branches inside the planner prompt per video type              | Rejected. Every type would change every prompt version and every eval gate; a type cannot be added without re-activating prompts.   |
| Let the LLM skill router pick a format like it picks domains   | Rejected. The format decides fields, validation and charging limits; a wrong pick by a model would silently change what is checked. |
| A fourth system skill layer chosen by code from the job option | Adopted.                                                                                                                            |

## Decision

- **A fourth layer, `format`.** Next to `style`, `visual` and `domain`, a `format` skill defines a video type: structure, pacing, hook window, call to action, duration presets, default aspects, whether it is promotional, numbered steps, the type-specific fields and the maximum media requests. The loader counts become 5 style, 10 visual, 15 domain and 11 format, and a format skill is capped at 6,000 characters. The database check on `skills.layer` and `skill_versions.layer` accepts `format` (migration 0011).
- **Eleven system formats** in `engine/ai/skills/library/format/<slug>/SKILL.md`: `educational-explainer`, `product-demo`, `feature-highlight`, `promo-ad`, `announcement-launch`, `tutorial-how-to`, `tips-listicle`, `data-story`, `changelog-recap`, `event-invite` and `quote-card`. The existing explainer behaviour becomes `educational-explainer`, which is the default `videoType`.
- **Exactly one format per job, chosen by code.** `JobOptionsRequest.videoType` (a slug) selects the format deterministically; the LLM router never adds, removes or swaps a format. Style, visual and domain routing are unchanged.
- **A machine-readable spec beside the prose.** `engine/ai/formats/spec.py` holds a `FormatSpec` per slug (`slug`, `title`, `description`, `duration_presets_s`, `default_aspects`, `fields_kind` of `none`, `product`, `event`, `data_table` or `quotes`, `promotional`, `hook_window_ms`, `single_cta`, `numbered_steps`, `max_media_requests`, `example_thumbnail`). Code validates against the spec, never against the skill text: `validate_format_fields` checks the typed `formatFields` (`ProductFields`, `EventFields`, `DataTableFields`, `QuoteFields`), and `structure_issues` reports `hook_too_late`, `cta_count`, `steps_unnumbered` and `duration_preset`.
- **Honesty for promotional formats.** Claims in promotional formats must trace to user input, a knowledge chunk or a web source through the `storyboard@3` claim list ([ADR 0068](0068-storyboard-version-3.md)); `validate_claims` rejects `claim_unsupported`, `claim_source_unknown` and `claim_missing`.
- **User format skills extend a system format.** A pinned user skill of layer `format` declares `metadata.format.base`, the system slug whose fields and validation apply. User text in it still enters prompts only as a delimited `<user_skill>` block ([ADR 0042](0042-user-skills-as-delimited-data.md)).
- **Public catalogue.** `GET /v1/formats` (tag `formats`, public, `catalog.read` rate limit) returns a `FormatSummary` per enabled format for the type picker and MCP.

## Consequences

- Adding a video type is a new skill folder and a `FormatSpec` entry, seeded like every system skill and gated by the `formats` eval suite (`structure_compliance` and `duration_compliance` at least 0.95, `hook_quality` and `cta_quality` at least 4.0, `unsupported_claims` 0).
- The migration downgrade refuses while any `format` skill or skill version exists.
- The format count of eleven is pending owner confirmation; removing `feature-highlight` later means disabling it, not deleting rows that jobs reference.
- Stock with people or logos is refused for formats whose spec is `promotional` ([ADR 0072](0072-licensed-stock-media-and-attribution.md)), so the spec flag has safety weight and is covered by unit tests.
