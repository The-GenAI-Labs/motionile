# 41. Web search results are job-scoped sources

- Status: Accepted
- Date: 2026-10-31
- Refines: [ADR 0040](0040-hybrid-retrieval-with-citations.md)

## Context

Recency-sensitive topics need fresh facts. Search snippets are too short to ground a scene, and pasting raw pages into a prompt bypasses chunking, injection scanning and citations.

## Decision

- A search result is fetched through `SafeHttpClient`, extracted, chunked and embedded exactly like a user URL, and stored as a `rag_sources` row of kind `web` with a non-null `job_id`. A `web` source never appears in the user's knowledge list and cannot be attached to another job.
- Retrieval for the job reads the user's attached sources plus that job's web sources through the same hybrid path, so web facts are cited like user facts.
- `rag_sources.expires_at` is set at creation from the setting `search.web_retention_days`. A periodic task on the `default` queue deletes expired `web` sources and their chunks; job records keep the title and URL of each page (`job_sources`).
- The `SearchProvider` interface has Tavily and Exa implementations and a fake. Safe search is always on; a domain blocklist and allowlist come from settings and are applied to search results and again to every fetch.
- A mode `on`, `off` or `auto` is a job option whose default is `user_preferences.web_search_default`. In `auto`, a cheap `route` task decides from the query and topic whether the facts may be time-sensitive.
- Cost: every provider call writes a `usage_records` row and a trace span. The charging formula adds `charging.web_search_credits` when search runs; the estimate shows it for `on` and `auto` and the charge adds it only if a search happened ([ADR 0031](0031-predictable-charging.md)).

## Consequences

- Web pages are untrusted input: they pass the same injection scan and delimited-block rules as user documents.
- Purging by `expires_at` keeps stored third-party content bounded without touching user sources.
- A job older than the retention period still lists the pages it used but can no longer show the cited passage.
