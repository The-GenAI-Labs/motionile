# Memory

This is the reference for user memory: what a memory is, how it is captured and approved, how it is filtered, how it is recalled into a prompt, what the user can see and control, and the API, settings and limits. The decision behind it is [ADR 0039](adr/0039-approval-gated-memory.md). Recalled memories enter prompts as reference data, never instructions ([ADR 0042](adr/0042-user-skills-as-delimited-data.md) covers the same rule for user skills).

## 1. What a memory is

A short statement about the user that helps later videos: how they like explanations paced or worded, the level of their audience, their field, the examples they like. One row of `memories` per statement.

| Field                | Meaning                                                                                                                             |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| `kind`               | `preference` (how videos should be made), `fact` (stable fact about the audience or field), `episodic` (a lasting project or event) |
| `content`            | 1 to 500 characters, at most `memory.max_length`                                                                                    |
| `status`             | `proposed`, `active` or `rejected`; only `active` is ever recalled or placed in a prompt                                            |
| `source`             | `user` (manual entry), `job` (extracted after a job), `feedback` (extracted from a feedback comment), `import`                      |
| `source_ref`         | The job ID for `job` and `feedback`, otherwise null                                                                                 |
| `embedding`, `model` | The vector and the embedding model that produced it; both null until the embedding task runs                                        |
| `last_used_at`       | Set when a generation recalled the memory                                                                                           |

Rejected rows are kept (content only) so the same candidate is not proposed again. "Clear all" deletes them with the rest.

## 2. Capture

```
manual entry ──────────────────────────────► active (embedded in a task after commit)
job completed ──► memory.propose_from_job ──► proposed ──► user approves ──► active
feedback saved ─► memory.propose_from_feedback ─┘                      └──► rejected
```

- **Manual.** `POST /v1/memory` creates an `active` memory at once. The text is checked with the deterministic input rules (prompt injection patterns, hidden characters, personal data such as contact details) and rejected with `memory_content_rejected` when it fails. The embedding is computed by the `memory.embed` task on the `default` queue after the transaction commits; until it runs, the memory is recalled by recency only.
- **From a job.** When a job reaches a terminal success state, the generation module defers `memory.propose_from_job(job_id)` after commit. The task loads the user-written texts of the job through the `user_text_sources` registry, which `generation` fills when its package loads (`async load(session, job_id) -> JobUserTexts(user_id, items)`). The items are the query, the storyboard edits and the revision instructions. Nothing the model wrote and nothing from documents, web pages or system skills is ever a source.
- **From feedback.** `MemoryService.propose_from_feedback(session, user_id, job_id, comment)` is called by the feedback endpoint in the same transaction as the upsert. It returns without effect when the comment has fewer than 12 characters, the user switched memory off, or the job already produced a feedback proposal; otherwise it defers `memory.propose_from_feedback(job_id)` after commit. The comment itself never goes into the task queue: the task reads it through the same loader (item source `feedback`).
- **At most once.** A job proposes at most once per origin. The task checks for an existing row with the same `source` and `source_ref` and re-checks it after taking an advisory lock on `(user, origin, job)`, so a retried or duplicated task adds nothing. A job whose proposals were all filtered out leaves no row; a retry repeats only the model call.
- **Switch.** `user_preferences.memory_enabled` (default true, `memoryEnabled` on the preferences endpoints) turns recall and proposals off. Manual management stays available.

## 3. Filtering a candidate

The extraction call uses the cheap `route` model route with the system prompt `memory.extract` (key `memory.extract`, output `MemoryExtraction`). User text enters the prompt only as delimited data through `engine/ai/prompts/delimit.py`: `<user_query>`, `<storyboard_edit>`, `<revision_instructions>` and `<feedback_comment>`, plus a `<context>` block with `maxCandidates` and `maxCharacters`. Each text passes the input guard first (`guard.input`; a feedback comment is judged as instructions); a refused text is dropped and never reaches the extractor. The call carries no job ID, so it does not count against the job token budget, and a usage record and a trace span are written like for any model call.

The model may return up to `memory.proposals_per_job` candidates. Each candidate then passes, in order:

1. **Cleaning and length.** Whitespace is collapsed; empty text and text longer than `memory.max_length` are dropped.
2. **Sensitive-data filter.** `assess_sensitivity` drops candidates with contact details, identifiers, credentials, health, religion, politics, sexuality, ethnicity, biometric, criminal, financial, immigration, union and minor-related content.
3. **Output scanner.** The canary and verbatim overlaps with the extraction prompt are dropped.
4. **Input rules.** Injection patterns and personal data are dropped again as a second layer.
5. **Batch duplicates.** Candidates equal after case and spacing normalisation are collapsed.
6. **Similarity.** All survivors are embedded in one batch. For each one, the nearest live (`active` or `proposed`) memory and the nearest `rejected` memory of the same user and embedding model are looked up with cosine similarity. A candidate whose similarity to a rejected memory reaches `memory.dedup_similarity_milli` (default 920, i.e. 0.92) is suppressed; one whose similarity to a live memory or to an earlier candidate of the batch reaches it is merged, which means no new row. Exact normalised text matches are caught even when a vector is missing. Only what remains is stored as `proposed`, with its vector.
7. **Limit.** Storing stops when the user holds `memory.max_per_user` active and proposed memories.

Dropped candidates are logged by reason and count only, never by text.

## 4. Approval and edits

A `proposed` memory waits in the inbox. `POST /v1/memory/{id}/approve` makes it `active`, with optional replacement text (checked like a manual entry and re-embedded); `POST /v1/memory/{id}/reject` sets `rejected`. Only a `proposed` memory can be approved or rejected (`memory_not_proposed`). `PATCH` edits the kind or text of an `active` or `proposed` memory (`memory_not_editable` otherwise); changing the text clears the vector and defers a new embedding. A text equal to another live memory of the same user is refused with `memory_duplicate`.

## 5. Recall

`MemoryService.recall(session, user_id, query, *, topic=None, token_budget=None, limit=None, job_id=None) -> RecalledMemories` runs on the caller's session, so the `last_used_at` update commits with the generation that asked. The query embedding writes its usage record in its own short transaction.

1. Returns nothing when `memory_enabled` is false.
2. `query` is the text to match (joined with `topic` when given) or a precomputed vector. A text is embedded with the configured embedding model; if the provider fails, recall falls back to recency only.
3. Candidates are the nearest `active` memories by cosine distance (pool of four times the limit, at least 16) plus the most recent `active` ones, always filtered by `user_id` in the SQL. The vector query sets `hnsw.iterative_scan = relaxed_order` and `hnsw.max_scan_tuples` for the transaction ([ADR 0040](adr/0040-hybrid-retrieval-with-citations.md)) and only compares vectors made by the current embedding model.
4. Score = 0.7 × cosine similarity (clamped at 0; 0 without a vector) + 0.3 × recency, where recency halves every 45 days of age since the last edit. Ties break on newest edit, then ID.
5. Items are taken in score order while they fit `min(token_budget, memory.recall_token_budget)` (content tokens plus 4 per line) and `min(limit, memory.recall_limit)`; an item that does not fit is skipped and the next is tried.
6. `last_used_at` of the chosen memories is set to now; `updated_at` is not touched.

The result is `RecalledMemories(items: tuple[RecalledMemory(id, kind, content, token_count), ...])` with `ids` and `total_tokens`. The generation context provider renders it in a `<user_memory>` block for the skill router and records the IDs in `job_memories`.

`MemoryService.recall_by_ids(session, user_id, memory_ids, *, token_budget=None) -> RecalledMemories` re-reads memories chosen earlier. It returns only `active` memories of that user, in the given order, within `min(token_budget, memory.recall_token_budget)` and `memory.recall_limit`; a deleted, rejected, proposed or foreign memory is simply absent, nothing is returned when `memory_enabled` is false, and `last_used_at` is not touched. The pipeline uses it through the `MemoryRecall.by_ids(job, ids)` port at the start of every planner and critic call, so the prompt always shows the current content and never a memory that is gone.

## 6. Transparency and privacy

- The user sees every memory, the source (`user`, `job`, `feedback`) and the job it came from, edits or deletes any of them, and sees which memories a job used on the job detail (`usedMemories`).
- Nothing enters a prompt without consent: manual entries are written by the user, extracted ones need approval.
- Every query takes the user ID; another user's ID behaves as not found (`404 memory_not_found`, the same problem as a missing ID).
- Memories are exported with the account data (section `memories`, all statuses, never the vector) and deleted on purge (both registered with the `users` registries when the package loads). Deleting a memory removes it from `job_memories` by cascade.
- Memory text is never written to logs, events or error bodies. Codes carry the reason only.
- Memory text does not reach Langfuse. A `<user_memory>` block is traced as its tag and length only, and the calls `memory.extract` and `memory.guard` (user texts and candidates) trace lengths only, input and output (`engine/ai/llm/trace_policy.py`).
- The pipeline state of a job (its LangGraph checkpoint) holds memory IDs only (`memory_ids`), never memory text. The `<user_memory>` block is rendered again from the database whenever the planner or the critic needs it, so deleting, clearing or rejecting a memory removes it from every later prompt of a job that already ran and no copy of it remains in `langgraph.*` ([db/retention.md](db/retention.md)).
- The vector is derived data and is never returned by the API.

## 7. API

All routes are under `/v1/memory`, camelCase, CSRF-protected, rate limited by `api.default`; writes also by `memory.write` (60 per hour per user).

| Method and path             | Operation ID                | Purpose                                                      |
| --------------------------- | --------------------------- | ------------------------------------------------------------ |
| `GET /memory`               | `memory_list_memories`      | List with `kind`, `status`, `cursor`, `limit`                |
| `POST /memory`              | `memory_create_memory`      | Create an active memory (`201`)                              |
| `GET /memory/summary`       | `memory_get_memory_summary` | Counts by status, `memoryEnabled`, `maxPerUser`, `maxLength` |
| `DELETE /memory`            | `memory_clear_memories`     | Delete all, or only `?status=`; returns `{deleted}`          |
| `GET /memory/{id}`          | `memory_get_memory`         | One memory                                                   |
| `PATCH /memory/{id}`        | `memory_update_memory`      | Edit `kind` and/or `content`                                 |
| `DELETE /memory/{id}`       | `memory_delete_memory`      | Delete (`204`)                                               |
| `POST /memory/{id}/approve` | `memory_approve_memory`     | Approve, optional body `{content}`                           |
| `POST /memory/{id}/reject`  | `memory_reject_memory`      | Reject                                                       |

The switch is `memoryEnabled` (and `webSearchDefault`: `auto`, `on`, `off`) on `GET` and `PUT /v1/users/me/preferences`. Both are optional on `PUT`: an omitted field keeps its stored value.

Problem codes: `memory_not_found` (404); `memory_limit_reached`, `memory_duplicate`, `memory_not_proposed`, `memory_not_editable` (409); `memory_content_too_long`, `memory_content_rejected`, `validation_failed`, `invalid_cursor` (422).

## 8. Settings and limits

Runtime settings (platform `system_settings`, admin-editable):

| Key                             | Default | Meaning                                                            |
| ------------------------------- | ------- | ------------------------------------------------------------------ |
| `memory.max_per_user`           | 500     | Active and proposed memories one user may keep                     |
| `memory.max_length`             | 500     | Maximum characters of one memory (storage limit is 500)            |
| `memory.recall_token_budget`    | 600     | Prompt tokens the recalled memories of one generation may use      |
| `memory.recall_limit`           | 8       | Memories recalled for one generation                               |
| `memory.dedup_similarity_milli` | 920     | Similarity above which a candidate merges or is suppressed         |
| `memory.proposals_per_job`      | 3       | Candidates extracted from one finished job (0 turns proposals off) |

Fixed in code: at most 8 user texts and 2,000 characters per text go to the extractor; feedback comments shorter than 12 characters are ignored; recall weights 0.7 / 0.3 with a 45-day half-life.

## 9. Wiring for the generation module

- Register the loader at import time: `user_text_sources.register("generation", load)` with `load(session, job_id) -> JobUserTexts | None` returning `None` for an unknown job. `UserText.source` is `query`, `storyboard_edit`, `revision` or `feedback`.
- On job completion call `defer_propose_from_job(session, job_id)` inside the completing transaction.
- On feedback upsert call `memory_service_for(resources).propose_from_feedback(session, user_id, job_id, comment)`.
- The `MemoryRecall` port implementation calls `memory_service_for(resources).recall(session, job.user_id, query, topic=topic, token_budget=..., limit=..., job_id=job.id)` and maps the result; it records `RecalledMemories.ids` in `job_memories`.
- The `memory.extract` prompt must pass the `memory` eval suite before activation; local and CI bootstrap it with `seed_prompts --bootstrap-fake-providers`. In fake mode the extraction returns the fixture `tests/fixtures/llm/route/memory-extract.json`.
