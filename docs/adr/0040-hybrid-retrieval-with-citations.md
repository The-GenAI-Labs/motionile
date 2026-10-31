# 40. Hybrid retrieval with citations and filtered vector search

- Status: Accepted
- Date: 2026-10-31
- Refines: [ADR 0009](0009-narration-first-generation-pipeline.md)

## Context

Users attach URLs and documents so a video is grounded in their material. Vector similarity alone misses exact terms (names, versions, identifiers); full-text alone misses paraphrase. Every query must also be limited to one owner, and a pgvector HNSW index with a `WHERE` filter returns fewer rows than requested unless the scan continues past the filter.

## Decision

- **Module boundary.** `knowledge` owns `rag_sources` and `rag_chunks`, their ingestion tasks, retrieval and the `/v1/knowledge` API. `memory` owns `memories`. `engine/ai/rag` holds the pure parts (extraction, chunking, fusion, injection scan, overlap check) and imports nothing from `modules`. `generation` reaches both only through ports.
- **Hybrid search.** `rag_chunks.content_tsv` is a generated `tsvector` (`simple` configuration, so every language tokenizes the same way) with a GIN index. Retrieval runs a vector query and a full-text query, each limited to the owner and the sources attached to the job, and fuses the two rankings with reciprocal rank fusion (`score = Σ 1 / (k + rank)`, `k = 60`). An optional cheap-model rerank follows when the setting is on.
- **Isolation at the query level.** Every retrieval function takes `user_id` and puts it in the `WHERE` clause of both queries. There is no retrieval entry point without an owner.
- **Filtered vector search.** Each retrieval transaction sets `hnsw.iterative_scan = relaxed_order` and a bounded `hnsw.max_scan_tuples`, so a filtered HNSW scan keeps going until it has enough rows. This needs pgvector 0.8.0 or newer: the local and CI image is `pgvector/pgvector:0.8.7-pg17-trixie`, Neon ships 0.8.x, and the migration refuses to run on an older extension.
- **Citations.** The planner may record `citations` (chunk IDs) per scene in `storyboard@2` ([ADR 0043](0043-storyboard-version-2-with-citations.md)). Cited IDs must belong to the chunks retrieved for the job; others are dropped.
- **Injection defence.** Chunks are scanned for instruction-like text. A flagged chunk is marked, ranked below unflagged ones and still enters prompts only inside `<reference_document>` blocks that the system prompt declares as reference material.
- **Grounding.** An output check flags long verbatim runs shared by narration and a cited chunk and asks the model to paraphrase.

## Consequences

- One extra index (GIN) and one generated column per chunk; both are maintained by Postgres.
- Retrieval cost grows with the owner's corpus only through the index scans, not through application-side filtering.
- A deployment on an older pgvector fails at migration time instead of silently returning too few rows.
