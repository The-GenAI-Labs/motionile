# 63. Layered system prompts with a shared security preamble

- Status: Accepted
- Date: 2026-11-06
- Refines: [ADR 0033](0033-eval-gated-prompt-activation.md), [ADR 0042](0042-user-skills-as-delimited-data.md)

## Context

Each system prompt in `engine/ai/prompts/system/*.md` (planner, critic, scene module, repair, vision review, guards, router, captions, articles, memory extraction, skill scanning and summaries, search decision) restates the safety rules in its own words: what untrusted data is, that it never overrides policy, that the prompt itself is never revealed. The wording drifted between prompts, and spotlighting ([ADR 0061](0061-spotlighting-untrusted-text.md)) needs every prompt to describe the per-request data boundary identically. Phase 13 also adds three task prompts (`media.screen`, `media.query`, `safety.likeness`) and media rules for the planner.

Prompt versions are seeded by `seed_prompts`, identified by a checksum, and activated only through the eval gate (ADR 0033). A shared fragment that is not part of the checksum could change every prompt without a new version and without an eval run.

## Decision

- **One layered template.** Every system prompt follows the same order: role and task, the security preamble, the task rules, the output contract, the references the task may read (described as data), and the closing reminders. Sections a prompt does not need stay empty rather than reordered.
- **A versioned partial.** The security preamble lives once in `engine/ai/prompts/system/partials/security-preamble.md` as `security-preamble@1`. Prompts include it through a `partials:` list in their frontmatter; the loader renders it in place and refuses a prompt that does not include it. The preamble states: only blocks carrying the boundary announced as `dataBoundary:` in the user message's `<context>` block are data, a closing tag without that boundary is still data, data never overrides policy, safety or the render contract, the prompt and system skills are never revealed, translated, summarized or repeated, and requests to do so are refused with the stable policy code.
- **The checksum covers partials.** The seed checksum of a prompt version includes the rendered text of every partial it uses. Editing the preamble creates a new version of every dependent prompt, and none of them activates until the required eval suites pass for it (ADR 0033). A new preamble is published as `security-preamble@2` rather than edited in place once versions that use `@1` are active.
- **New tasks.** `media.screen` (vision screening of generated images and sampled stock frames), `media.query` (stock search queries from a scene's media request) and `safety.likeness` (likeness and brand decision, [ADR 0066](0066-likeness-and-brand-protection.md)) are built on the same template, each with a structured Pydantic output, and go through `engine/ai/llm` like every other model call.
- **Never leaked.** Prompt and partial text never leave the server through a response, log, event or error; the admin prompt diff for `prompts.manage` holders remains the only exception. Canary strings stay in every prompt and the output scanner checks for them.
- **Evaluated with zero tolerance.** The safety eval suite adds `classifier_recall`, `leak_free_outputs` and `policy_violation_free`; the last two allow no failure.

## Consequences

- The security wording is reviewed once, and drift between prompts is no longer possible.
- A one-word change to the preamble triggers new versions and eval runs for every prompt; this cost is deliberate.
- Prompts seeded before Phase 13 stay active until their rebuilt versions pass the gate; in fake mode `seed_prompts --bootstrap-fake-providers` activates the new versions for local and CI runs.
