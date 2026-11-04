# 51. Bring-your-own-model render path

- Status: Accepted
- Date: 2026-11-04
- Refines: [ADR 0009](0009-narration-first-generation-pipeline.md), [ADR 0029](0029-scene-builders-assembled-by-code.md), [ADR 0030](0030-graceful-degradation-with-fallback-scenes.md), [ADR 0031](0031-predictable-charging.md), [ADR 0035](0035-composition-checks-run-on-the-render-queue.md)

## Context

Phase 12 exposes Motionile through MCP. Besides asking Motionile's own AI to plan and write a video, an assistant such as Claude or ChatGPT can write the storyboard and the scenes itself and only use Motionile for narration, validation and rendering. ADR 0009 already says the MCP path enters at sanitization after narration. That path receives untrusted code and text from a model we do not control, must never charge for a submission that cannot be rendered, and must not open a second way into the pipeline that skips the guards, the sandbox or the credit rules.

## Decision

- **Same contracts.** The client submits `storyboard@2` and one `scene-module@1` per scene. Modules are preferred over whole documents: the code composer assembles the page (ADR 0029), so the contract is correct by construction and repair and fallback keep working per scene. A complete composition document is not accepted in this version.
- **Free, bounded checks.** Storyboard validation (deterministic rules, citations against the caller's own sources, the input guard) and scene validation (static checks, then one sandbox check for one aspect on the render queue through the composition check gateway of ADR 0035, with narration estimated from the storyboard) cost no credits and create no job. The scene check waits at most 55 seconds and otherwise reports `sandboxChecked: false` with a retry hint; its objects live under a per-user scope ID in `work/`.
- **A graph variant, not a bypass.** A custom render is a job with `source = 'mcp'` and `options.customRender`. Its storyboard is stored approved with origin `user` and its modules on the scene rows. `run_graph` builds a second graph that starts at `intake` (output guard on the storyboard, output scanner on every module), then reuses `voice`, `compose`, `validate`, `visual_review`, `repair`, `render` and `finalize`. Planning, context, skill routing and scene writing never run.
- **Failure is free unless repair is asked for.** Without `autoRepair` the first blocking issue ends the job `failed` with `validation_failed`, the report stays on the job and the reservation is released in full. With `autoRepair` the existing repair loop and fallback scenes run (ADR 0030) and the job pays a published repair allowance.
- **Predictable price.** Custom renders use their own published formula (`charging.custom_base_credits`, `charging.custom_credits_per_second`, `charging.custom_repair_percent`, plus the shared aspect and cloned voice parameters). The reservation is the estimate and the charge never exceeds it (ADR 0031).
- **Spend limits stay outside generation.** `max_credits` rejects an estimate above the caller's limit before anything is reserved. An `on_reserved` hook runs in the reserving transaction and settlement hooks run in the completing, failing and cancelling transactions, so the integrations module can enforce per-client daily limits atomically without generation importing it.
- **Confidential by construction.** The authoring guide given to external models is written separately from the system prompts and skills; a test fails on any canary or any twelve-word run shared with a system prompt, the runtime reference of the scene prompt or a system skill.

## Consequences

- External models get full creative control and a lower price, and quality depends on them; Motionile AI stays the default.
- Every rule of the web path (guards, sandbox, ownership, reservations, idempotency) applies to submitted content, because the submission becomes an ordinary job.
- Render workers carry the free scene checks as well as generation checks; MCP rate limits bound that load.
- A whole-document submission, if ever needed, means a storage port in the pipeline and a path without per-scene repair; it would get its own ADR.
- Three runtime settings are added to the platform registry for the custom formula.
