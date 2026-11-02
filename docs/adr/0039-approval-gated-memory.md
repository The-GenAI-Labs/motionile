# 39. Memory is approval-gated and built only from the user's own words

- Status: Accepted
- Date: 2026-10-31
- Refines: [ADR 0032](0032-revisions-as-child-jobs.md)

## Context

Personal videos need the user's context: their audience, their level, the examples they like. A memory that fills itself from model output would drift away from what the user said, could store sensitive personal data, and would feed model-written text back into later prompts as if the user had written it.

## Decision

- `memories` has a `status` of `proposed`, `active` or `rejected`. Only `active` memories are ever recalled or placed in a prompt.
- A memory comes only from text the user wrote: a manual entry, a query, a storyboard edit, a revision instruction or a feedback comment. Model output, system skills, documents and web pages are never a source.
- A manual entry is `active` at once. An extracted candidate starts as `proposed` and becomes `active` only when the user approves it, with or without an edit.
- Candidates pass a sensitive-data filter (contact details, identifiers, health, financial and other sensitive personal categories) before they are stored, and a similarity check that merges near-duplicates of existing memories and skips anything similar to a rejected one.
- `user_preferences.memory_enabled` (default true) switches both recall and proposals off.
- A job records the memory IDs it used (`job_memories`); deleting a memory removes it from that record.
- Memories are exported with the user's data and deleted on purge.

## Consequences

- The inbox adds a step for the user, so the memory grows slower than an automatic one; in return nothing enters a prompt without consent.
- The extraction model never sees model-written text, which keeps injected text from reaching a memory.
- Rejected rows are kept (content only) so the same candidate is not proposed again; "clear all" deletes them with the rest.
