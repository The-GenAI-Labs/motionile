# 43. `storyboard@2` adds per-scene citations

- Status: Accepted
- Date: 2026-10-31
- Refines: [ADR 0029](0029-scene-builders-assembled-by-code.md)

## Context

Grounded videos need to say which retrieved passage supports which scene. Changing `storyboard@1` in place would invalidate stored storyboards and the eval cassettes.

## Decision

- `storyboard@2` is `storyboard@1` plus an optional `citations` list of chunk IDs on each scene (at most six, unique). A document with no citations is valid.
- Validators and the editor accept both versions. Jobs created before this phase keep `@1`; new jobs are planned as `@2`. The planner emits `@2` only when the job has retrieved chunks.
- Citations are checked against the chunks retrieved for the job. An ID outside that set is dropped and reported as a validation issue, never trusted.
- Storyboard edits by the user preserve `citations` on untouched scenes.
- The job page renders citations and a sources list; the "Sources" closing card is a job option (`showSourcesCard`) and is built by code from the cited sources' titles and hosts.

## Consequences

- The wire and storage forms carry a `version` literal of `1` or `2`; everything that reads a storyboard handles both.
- Cassettes recorded against `@1` stay valid because a job without retrieved chunks is still planned as `@1`.
