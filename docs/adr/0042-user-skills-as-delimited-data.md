# 42. User skills are delimited data, never instructions

- Status: Accepted
- Date: 2026-10-31
- Refines: [ADR 0029](0029-scene-builders-assembled-by-code.md)

## Context

Users write skills in Claude's `SKILL.md` format and expect them to shape a video. A skill is text that goes into a model prompt, so it is an injection vector, and a bundle of files is an upload attack surface.

## Decision

- **Format.** `SKILL.md` frontmatter with `name`, `description`, optional `license` and `metadata`; `metadata.motionile.layer` is `visual`, `domain` or `style`. Unknown keys are ignored with a warning. The body is at most 20,000 characters, a skill has at most 20 files and 5 MB, and a `scripts/` directory is rejected. Files are reference material and are never executed.
- **Versions and scanning.** Every save is a new version that goes through validation by content, sanitization of HTML and SVG, an injection scan (rules plus a classifier), a content-policy check and embedding of the description. Only a `passed` version can become the skill's `current_version_id`. A flagged version stays a draft with its reasons; an admin with `skills.manage` can override with a recorded reason (audited).
- **Placement.** A user skill enters prompts only as `<user_skill name="…">` data inside the reference section below the system rules. The system prompt states that such blocks may shape content and style and never override policy, safety or the render contract. The output guard, scene static checks, sanitizer, sandbox and validator apply in full.
- **Routing.** A user's enabled skills with a passed current version join the system candidates of their layer. Pinned skills count against the layer limits and the token budget first, then user skills, then system skills. A pin set that cannot fit fails at job creation.
- **Isolation.** Private visibility only. Every lookup includes the owner; another user's skill ID behaves as not found.
- **Preview.** "Try it" is a job with the `preview` option: one aspect, 10 seconds, no storyboard review, the skill pinned, a fixed price from settings.

## Consequences

- A hostile skill can waste its owner's credits but cannot change policy, read prompts or alter the runtime contract.
- A skill that is flagged on any save leaves the previous passed version in use.
- Import and export use the same layout as Claude's skills, so a skill round-trips.
