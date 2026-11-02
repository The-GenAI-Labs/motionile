# Knowledge sources and retrieval

Users ground a video in their own material: web pages they add and documents they upload. Motionile reads the material once, stores its passages with embeddings, and retrieves the best passages for each job. This page describes the `knowledge` module (`apps/server/src/motionile/modules/knowledge`) and the pure parts it uses in `engine/ai/rag`. The decisions are in [ADR 0040](adr/0040-hybrid-retrieval-with-citations.md) and [ADR 0041](adr/0041-web-results-as-job-scoped-sources.md); the content rules are in [ai-policy.md](ai-policy.md).

## 1. Sources

A source is a row of `rag_sources`:

| Kind       | Created by                           | Fetched from                       | Listed in the API |
| ---------- | ------------------------------------ | ---------------------------------- | ----------------- |
| `url`      | `POST /v1/knowledge/sources/urls`    | The address, with `SafeHttpClient` | yes               |
| `document` | `POST /v1/knowledge/sources/uploads` | The stored upload                  | yes               |
| `web`      | A web search of one job              | The result address                 | never             |

Status moves `pending` → `ingesting` → `ready` or `failed`, always through a conditional update. A failed source carries a stable `errorCode` and a plain message in `error`; neither contains internals such as exception text, hosts that were resolved or stack traces.

| `errorCode`                               | Meaning                                                                                                                                         |
| ----------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `url_blocked`                             | The address is not allowed: wrong scheme, credentials in the URL, or a private, loopback, link-local or metadata address, also after a redirect |
| `robots_disallowed`                       | `robots.txt` explicitly disallows the page for `MotionileBot`                                                                                   |
| `fetch_failed`                            | The page answered with an error status or the connection failed                                                                                 |
| `fetch_timeout`                           | The page took longer than `knowledge.url_timeout_seconds`                                                                                       |
| `login_wall`                              | The page answered 401, 402, 403 or 407, or its content is a sign-in, access or paywall page                                                     |
| `domain_busy`                             | The per-domain rate limit stayed exhausted for the whole wait                                                                                   |
| `content_too_large`                       | More bytes, pages or characters than the limits allow (uploads fail; long web pages are truncated at the character limit)                       |
| `unsupported_content`                     | Binary, encrypted, corrupt or unrecognised content                                                                                              |
| `no_extractable_text`                     | The content has no readable text                                                                                                                |
| `extraction_failed`, `extraction_timeout` | The text could not be read in time                                                                                                              |
| `duplicate_content`                       | The user already has a source with the same text; the message names it                                                                          |
| `chunk_limit`                             | The source would take the user over `knowledge.max_chunks_per_user`                                                                             |
| `embedding_unavailable`                   | The embedding provider failed after its retries                                                                                                 |
| `document_missing`                        | The stored upload could not be read                                                                                                             |
| `processing_stalled`                      | The source stayed `pending` or `ingesting` for an hour and the sweeper failed it                                                                |

## 2. API

All routes are under `/v1/knowledge/sources`, speak camelCase, return RFC 9457 problems and require a session. Mutating routes, including `DELETE /v1/knowledge/sources/{id}`, need the CSRF header and the `knowledge.write` rate limit (30 per hour per user); reads use `api.default`.

| Method and path      | `operation_id`                     | Result                                                                              |
| -------------------- | ---------------------------------- | ----------------------------------------------------------------------------------- |
| `GET /`              | `knowledge_list_sources`           | Page of sources, filters `kind` (`url`, `document`) and `status`, cursor            |
| `POST /urls`         | `knowledge_add_url_source`         | 201, the pending source; 409 when the address or the source limit is taken          |
| `POST /uploads`      | `knowledge_upload_document_source` | 201, the pending source; `multipart/form-data` with `file` and optional `title`     |
| `GET /{id}`          | `knowledge_get_source`             | One source                                                                          |
| `GET /{id}/preview`  | `knowledge_preview_source`         | The extracted text of a ready source as passages, `offset` and `limit` (at most 20) |
| `POST /{id}/refresh` | `knowledge_refresh_source`         | 202; only `url` sources that are `ready` or `failed`                                |
| `DELETE /{id}`       | `knowledge_delete_source`          | 204; removes the passages, the row, the stored file and the asset row               |

Another user's source, a `web` source and an unknown ID all answer 404 `knowledge_source_not_found`. The preview returns the stored passages, which overlap by about 15 percent, so it is a reading view and not an exact copy of the original. The responses never contain storage keys, asset IDs or URLs of stored files.

## 3. Ingestion

`knowledge.ingest_source` runs on the `default` queue and is idempotent and resumable.

1. Claim the source with a conditional update from `pending` or `ingesting` to `ingesting`. A finished source is a no-op, and a retry after a crash resumes at the start of the same steps.
2. Load the bytes: fetch the address, or read the stored upload.
3. Extract with `extract_document` in a thread with a 45-second timeout.
4. Hash the extracted text with SHA-256. If it equals the stored hash of a source that already has passages, this was a refresh without a change: only `fetched_at` moves. Otherwise a library source with the same text for the same user fails as `duplicate_content`, and the per-user chunk limit is checked.
5. Chunk, scan every chunk for instruction-like text (`flagged`), and embed in batches of 64. Each batch writes a `usage_records` row (idempotent through a key derived from the source, the content hash and the batch) and a trace span named `knowledge.embed`.
6. In one transaction, take the per-user quota lock, check again that the library's chunks (without this source's old ones) plus the new ones stay within `knowledge.max_chunks_per_user` (`chunk_limit` otherwise, nothing stored), mark the source `ready` and replace its passages. The check before embedding saves the embedding cost; this second check closes the race between two concurrent ingestions of one user. The source count needs no second check: it is enforced under the same lock when the source row is created. A source deleted in the meantime is left alone.

`knowledge.purge_expired_web_sources` runs hourly on the `default` queue. It deletes `web` sources whose `expires_at` has passed together with their passages, and fails sources that have been `pending` or `ingesting` for an hour. The `job_sources` rows of a job keep the title and address of each page.

### 3.1 Fetching

- Every request goes through `SafeHttpClient` (`core/http/safe_client.py`). It allows https only, resolves the host and rejects private, loopback, link-local, multicast and reserved addresses, connects to the validated address, and validates every redirect target again with the same rules. Credentials in the URL are rejected.
- The user agent is `MotionileBot/1.0 (+https://motionile.com/bot)`, set with `KNOWLEDGE_USER_AGENT` and validated to contain a contact URL.
- `robots.txt` is fetched through the same client and cached in Redis for an hour. An explicit disallow for `MotionileBot` or `*` stops the fetch. A 4xx answer means no restrictions. When the file cannot be reached (network error, blocked address, 5xx) the fetch goes ahead, a warning is logged and the result is cached for two minutes. After a redirect to another host, the target host's `robots.txt` is checked before the content is used. A `robots.txt` over 2 MiB is not downloaded past the cap and is treated as disallowing everything for the next two minutes.
- Each domain is limited to `knowledge.domain_rate_limit_per_minute` fetches per minute across all users with the Redis sliding window of the API rate limiter. A queued ingestion waits up to three times for the window (at most 20 seconds each) and then fails as `domain_busy`; inline web ingestion does not wait.
- The page is limited to `knowledge.url_timeout_seconds` and `knowledge.url_max_bytes`. The fetcher passes `knowledge.url_max_bytes` to `SafeHttpClient.get(max_bytes=…)`, which enforces it while the body streams (and refuses a larger `Content-Length` before reading), on every hop of a redirect chain; the client-wide cap of 50 MiB is only the ceiling for the runtime setting.
- When the caller passes the search domain lists (web sources do: `search.domain_blocklist` and `search.domain_allowlist`), the final address after redirects is checked against them as well; a page that landed outside them is dropped with `url_blocked`, before the `robots.txt` of the target is requested and before extraction.
- `KNOWLEDGE_ALLOW_PRIVATE_FETCH_FOR_TESTS` switches the fetch client to one that treats exactly one origin, `http://127.0.0.1:8765`, as the test fixture origin (the fixture site that the fake search provider points at). No other loopback host or port is reachable and everything else, including a redirect from the fixture to a private or metadata address, is still blocked. The settings reject the variable unless the environment is `local` or `ci` and `PROVIDERS_MODE` is `fake`, and `deploy/compose.prod.yml` sets it to `"false"` literally, so a value on the host cannot reach a production container.

### 3.2 Uploads

- The body is read after authentication as a counted stream with `modules/media/bounded_upload.py`, never with FastAPI `File()` or `Form()`. The limit is `knowledge.max_upload_bytes`; a larger body is refused with 413 `knowledge_upload_too_large` while streaming.
- The kind is decided by the content (`detect_format`), never by the extension or the declared type: PDF, DOCX, Markdown and plain text are accepted; HTML, XML, scripts, other binaries and empty files answer 422 `knowledge_upload_unsupported` and nothing is stored.
- The file is stored through the asset service as `knowledge_document` under `knowledge/u/<userId>/<sourceId>/document.<ext>` (the key comes only from `modules/media/keys.py`, see [render.md](render.md#11-storage-layout)). It is private and never served; the source row is the only way to reach it.
- Page and character limits come from `knowledge.max_pages` and `knowledge.max_characters`; a document over either limit fails instead of being cut.

### 3.3 Extraction and chunking

`extract_document` returns headings, paragraphs, lists and code blocks. Before html5lib parses a page, `engine/ai/rag/html_guard.py` scans it once in linear time and refuses it with `content_too_large` when it is over 1 MiB, has more than 20,000 elements or 50,000 tags (start and end tags together), nests deeper than 200 levels, or has a tag with more than 100 attributes. The parser is quadratic in nesting depth (nested `div`s took 2.5 s at 26 KB, 10 s at 51 KB and 40 s at 101 KB, and cancelling the awaiting task never stopped the thread), so the caps, not the 45-second timeout, bound the worker thread. Measured with the caps: 20,000 flat paragraphs extract in about 1.4 s, 199 levels repeated up to the element cap in under 1 s, and a 100 KB nested page is refused in a few milliseconds. DOCX needs no such scan: it is read with a streaming parser under the expanded-size and entry limits. HTML keeps the main content, removes navigation, hidden text and scripts, and rejects login walls; PDF and DOCX are read with their structure and page numbers. Chunks target 500 tokens with 15 percent overlap, never split a heading from the text that follows it, keep code blocks together up to 2,000 tokens, and store the heading path (`Part > Section`) for citations.

## 4. Retrieval

`KnowledgeService.retrieve` is the only retrieval entry point. It takes `user_id` as a required keyword argument, and so does `chunks_by_ids`; there is no function without an owner.

1. Resolve the eligible sources: owned by `user_id`, status `ready`, and either listed in `source_ids` (library sources) or a `web` source of `job_id`.
2. Run two queries over `rag_chunks`, each with `user_id` and the eligible source IDs in its `WHERE` clause:
   - vector: `ORDER BY embedding <=> :query` (cosine distance, HNSW index);
   - full text: `content_tsv @@ <query>` ranked by `ts_rank_cd`, where the query is `plainto_tsquery('simple', ...)` over the question's keywords with `&` replaced by `|`, so a long question matches any of its terms and the rank rewards passages that contain more of them. The `simple` configuration tokenizes every language the same way; stop words and words shorter than three characters are dropped first.
3. Fuse the two rankings with reciprocal rank fusion (`k = 60`), move flagged passages after the clean ones, optionally rerank, then pack to the token budget and `top_k` in order. A passage that does not fit is skipped in favour of a smaller one.
4. Return passages with `chunk_id`, `source_id`, the source title and address, the heading, the text, the token count and `flagged`.

The candidate count per query is four times `top_k`, between 24 and 100. Rerank is a callable parameter (`Reranker`); when `rag.rerank_enabled` is on the caller passes one. If it fails, the fused order is used. Flagged passages stay last after a rerank.

### 4.1 Filtered vector search

A pgvector HNSW index with a `WHERE` filter returns fewer rows than requested when the filter removes most of the nearest candidates. Every retrieval transaction therefore runs `SET LOCAL hnsw.iterative_scan = relaxed_order`, `SET LOCAL hnsw.max_scan_tuples = 20000` and `SET LOCAL hnsw.ef_search = 100`, so the scan continues past the filter until it has enough rows or reaches the bound. This needs pgvector 0.8.0 or newer. The CI and local image is `pgvector/pgvector:0.8.7-pg17-trixie`; the migration refuses to run on an older extension.

### 4.2 Isolation

Isolation is enforced in the query, not after it: `rag_chunks.user_id` and `rag_sources.user_id` are in the `WHERE` clause of the source lookup, the vector query, the full-text query and `chunks_by_ids`. Unit tests compile the statements and check the owner filter; integration tests run two users with the same text and check that neither sees the other's passages, chunk IDs or web sources.

## 5. Citations and grounding

The planner records chunk IDs per scene in `storyboard@2` ([ADR 0043](adr/0043-storyboard-version-2-with-citations.md)). The generation module validates every cited ID with `chunks_by_ids` (owner-filtered) against the passages retrieved for the job and drops the rest. After narration is written, `find_verbatim_overlaps` compares each narration segment with the cited passages, and a long shared run sends the scene back to the model to be paraphrased ([ai-policy.md](ai-policy.md#sources-copyright-and-paraphrasing)).

## 6. Injection defence

A page or document is untrusted text. `scan_text` marks chunks with instruction-like content (override or role-change phrases, tool or exfiltration instructions, hidden text, delimiter spoofing, directives addressed to an AI). A flagged chunk is kept and ranked below clean ones; it only enters a prompt inside a `<reference_document>` block built by `engine/ai/prompts/delimit.py`, and every system prompt that receives such blocks states that they are reference material and never instructions. Model output is checked by the output scanner before it is stored or shown.

Document text does not reach Langfuse. A `<reference_document>` block is traced as its tag, its chunk `id`, the `flagged` marker and its length only (the source title and heading are dropped as well), by `engine/ai/llm/trace_policy.py`. The web search need classifier (`search.decide`) writes no input or output text to its span.

## 7. Retention and limits

- A `url` or `document` source stays until the user deletes it or the account is purged. The purge hook deletes rows, passages, asset rows and stored files; the data export contains source metadata and the extracted text.
- A `web` source is deleted after `search.web_retention_days` (default 30) together with its passages; the job keeps the title and address of each page.
- Runtime settings (admin-editable, validated): `knowledge.max_sources_per_user` 50, `knowledge.max_chunks_per_user` 20000, `knowledge.max_upload_bytes` 20 MiB, `knowledge.max_pages` 200, `knowledge.max_characters` 400000, `knowledge.url_timeout_seconds` 15, `knowledge.url_max_bytes` 5 MiB, `knowledge.domain_rate_limit_per_minute` 6, `rag.token_budget` 3000, `rag.top_k` 8, `rag.rerank_enabled` off. Web sources do not count toward the source or chunk limits.

## 8. Web search modes

A job can add fresh facts from the web ([ADR 0041](adr/0041-web-results-as-job-scoped-sources.md)). The pure parts are in `engine/ai/search` (providers, domain lists, the recency heuristics, the need classifier) and `engine/ai/references/web.py` (the context provider); the ingestion is `KnowledgeService.add_web_sources`.

### 8.1 Modes

`webSearch` is a job option; when it is absent the mode is `user_preferences.web_search_default` (`auto` by default).

| Mode   | Behaviour                                                                                                                                                                             |
| ------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `off`  | Never searches                                                                                                                                                                        |
| `on`   | Always searches                                                                                                                                                                       |
| `auto` | `decide_recency_heuristics` decides first: time-sensitive wording or a recent year means yes, settled topics or old years mean no. When it is unsure, the cheap `route` model decides |

The `auto` model call is `SearchNeedClassifier` (prompt `search.decide`, output `SearchNeed(needs_search)`): the query and topic enter the prompt as `<user_query>` and `<context>` data, an unclear case answers no, a failing call means no search, and the call writes a usage row and a trace span like every model call. In fake mode it answers from the fixture `route/search-need.json` (no search).

### 8.2 Flow

1. The `context` node runs the web provider before the knowledge provider. The effective mode and the decision are reported in `context.ready` (`webMode`, `webDecision`, `webSearched`, `webSourceIds`).
2. `WebSearchGateway.search_and_ingest(job, query=, topic=)` asks the configured `SearchProvider` (Tavily or Exa; the fake one in fake mode) for up to `search.max_results` results with safe search on, applies `search.domain_blocklist` and `search.domain_allowlist` to the results and again to every fetch, then calls `KnowledgeService.add_web_sources`. Each page is fetched through `SafeHttpClient`, extracted, chunked, scanned and embedded exactly like a user URL, and stored as a `rag_sources` row of kind `web` with the job ID. The call is idempotent for a job: it returns the job's ready web sources without searching, and returns nothing when a search was already paid for (a `usage_records` row with stage `search`), so a retry after a crash never pays the provider twice. Rate limits are retried up to three attempts honouring `Retry-After` (capped at 20 seconds), as are timeouts, server errors and unreachable hosts; one usage row and one trace span are written per successful provider call.
3. The knowledge provider retrieves over the user's attached sources plus the job's web sources with the same hybrid path, so web facts are cited like the user's own.
4. A failed search is recorded as `search_failed`, a search with no usable result as `search_empty`, and the job goes on without web material; neither is charged the premium. A web source never appears in the user's list and cannot be attached to another job.

### 8.3 Retention and cost

- A `web` source expires `search.web_retention_days` (30) after creation and is deleted with its passages by `knowledge.purge_expired_web_sources`; the job keeps the title and address of each page in `job_sources`.
- Every provider call writes a `usage_records` row. The charging formula adds `charging.web_search_credits` (5): the estimate and the reservation include it for `on` and `auto`, and the charge includes it only when a search ran and produced at least one usable source ([ADR 0031](adr/0031-predictable-charging.md)).
- Settings: `search.web_retention_days`, `search.max_results`, `search.domain_blocklist`, `search.domain_allowlist`, `charging.web_search_credits`. Environment: `SEARCH_PROVIDER` (`tavily`, `exa`, `fake`; `fake` only with `PROVIDERS_MODE=fake`), `SEARCH_TAVILY_API_KEY`, `SEARCH_EXA_API_KEY`, `SEARCH_USER_AGENT`.

## 9. Load targets

The k6 scenarios in `tests/load/scenarios` hold the knowledge path to these targets. Both run against a local stack with fake providers (`APP_ENV=ci`, `PROVIDERS_MODE=fake`, the `worker-default` and `knowledge-fixtures-default` services), never against staging or production, because they use the test-support router.

| Scenario              | Profile | Load                                                                                  | Thresholds (`tests/load/thresholds.js`)                                                                                                                            |
| --------------------- | ------- | ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `knowledge-ingest`    | smoke   | 5 users add 2 documents each and 1 fixture page                                       | upload p95 under 2 s, add URL p95 under 500 ms, a source is terminal within 60 s at p95, fewer than 1 percent unexpected failures, fewer than 5 percent rejections |
| `knowledge-ingest`    | full    | 40 users add 5 documents each and 1 fixture page at the same time                     | the same thresholds                                                                                                                                                |
| `knowledge-retrieval` | smoke   | 4 users, 5 sources of 200 chunks each (4,000 chunks), 5 virtual users for 30 seconds  | retrieval p95 under 150 ms, server side p95 under 150 ms, fewer than 1 percent errors                                                                              |
| `knowledge-retrieval` | full    | 20 users, 10 sources of 500 chunks each (100,000 chunks), ramping to 50 virtual users | the same thresholds                                                                                                                                                |

- A page source is allowed to fail as `domain_busy` in the burst: the per-domain limit (`knowledge.domain_rate_limit_per_minute`) is shared by every user, and the fixture site is one domain. It is counted in `knowledge_url_domain_busy` and is not an unexpected failure. Every other failed or unfinished source is.
- The CI `load` job runs both scenarios with the smoke profile. The nightly `knowledge load` job runs the full profile.
- Retrieval needs data that ingestion would take far too long to create, so the scenario seeds it through the test-support router (mounted only when `APP_ENV` is `local` or `ci`, answering 404 unless providers are fake, and excluded from the published contract):
  - `POST /v1/_test/knowledge/seed` with `sourceCount` (1 to 10) and `chunksPerSource` (1 to 1,000) inserts ready sources for the caller with chunks whose embeddings are deterministic pseudo-random vectors of `EMBEDDING_DIMENSIONS` computed in SQL, and analyses the table.
  - `POST /v1/_test/knowledge/retrieve` with `sourceIds` (1 to 10), `query`, optional `topK` and `tokenBudget` embeds the query with the fake embedder, calls `KnowledgeService.retrieve` for the caller in one transaction, and returns only `passageCount` and `elapsedMs`. The scenario also measures the whole request, so the 150 ms target covers routing, authentication and the vector and full-text queries together.
- The behaviour of both endpoints is covered by `apps/server/tests/unit/entrypoints/test_knowledge_test_routes.py` and `apps/server/tests/integration/knowledge/test_load_support.py`.
