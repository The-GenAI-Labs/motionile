# 48. Render-only renditions for missing aspects

- Status: Accepted
- Date: 2026-11-03
- Refines: [ADR 0021](0021-renders-as-an-aggregate.md)

## Context

Platforms want different aspect ratios: Instagram, Threads and Facebook want 9:16, TikTok accepts three, YouTube Shorts need square or vertical, blogs and X take 16:9. A job is rendered in the aspects the user chose at creation. Publishing must not require the user to regenerate the video, and it must not re-run the AI pipeline, which would change the story and cost a full generation.

## Decision

- When a target's aspect has no rendition, the runner asks the media service for a render-only rendition (`render_aspect_variant`): a new render of the job's stored composition with the same render options and `aspects` set to the missing aspect, queued on the `render` queue. No planning, storyboard or scene generation runs. Narration goes through the TTS cache, so identical text is not synthesized or paid for again.
- A render whose narration was uploaded by the user cannot be rendered again (`render_not_repeatable`); a target that needs another aspect of such a job fails with that code.
- The target keeps the render ID in its state, polls every 10 seconds and reuses a render of the same job and aspect that is completed or already pending, so several targets on one aspect share one render.
- The cost is the extra-aspect share of the generation charging formula, added to the estimate and reserved with the target's platform credits (the first target that needs a new aspect carries it). A failed render fails the target with `rendition_failed` and releases the reservation.
- `publication_targets.rendition_id` is nullable and the table stores `aspect`, because the rendition may not exist when the target is created.

## Consequences

- One click can publish a 16:9 job to a 9:16 platform without touching the story.
- Publishing can wait for a render, so the target shows a rendering step.
- A composition whose layout was not planned for the extra aspect may look worse than one planned for it; the composer previews the chosen aspect before publishing.
- Render-only renditions are priced in the estimate and reserved up front, never charged afterwards.
