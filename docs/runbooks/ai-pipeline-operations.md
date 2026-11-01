# AI pipeline operations

How to run, tune and troubleshoot the generation pipeline in staging and production. The design is in [`../ai-pipeline.md`](../ai-pipeline.md); the checks that gate prompts are in [`../evals.md`](../evals.md).

## 1. What runs where

| Service             | Image              | Work                                                                                        |
| ------------------- | ------------------ | ------------------------------------------------------------------------------------------- |
| `worker-generation` | `motionile-api`    | `generation.run_job`, `generation.resume_job`, the sweepers and `prompts.run_eval`          |
| `worker-render`     | `motionile-worker` | Renders and `media.check_composition` (sandbox validation and frame sampling for the graph) |
| `worker-default`    | `motionile-api`    | Notifications and billing; never generation                                                 |

Restart `worker-generation` with `compose.sh restart worker-generation`. Its stop grace period is five minutes; a job interrupted by a restart resumes from its LangGraph checkpoint when procrastinate retries the task, so no job is lost.

## 2. Required parameters

Upload with `infra/scripts/put-parameters.sh` (all `owner` parameters in `deploy/parameters.csv`): `AI_ANTHROPIC_API_KEY`, `OPENAI_API_KEY` (embeddings), `AI_LANGFUSE_PUBLIC_KEY`, `AI_LANGFUSE_SECRET_KEY`. Optional: `AI_LANGFUSE_HOST`, `AI_LANGFUSE_PROJECT_ID` (admin trace links), `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS`. `EMBEDDING_DIMENSIONS` is read by the migration that creates `skill_embeddings`; changing it later needs a new migration and a reseed.

Phase 10 adds `SEARCH_PROVIDER` (`tavily` or `exa`, required) and the matching `SEARCH_TAVILY_API_KEY` or `SEARCH_EXA_API_KEY`. Optional: `SEARCH_USER_AGENT` and `KNOWLEDGE_USER_AGENT` (identifying agents that must name a contact URL as `(+https://...)`). A deployed service refuses to start with `SEARCH_PROVIDER` unset or `fake`, or without the key of the selected provider. `EMBEDDING_DIMENSIONS` is also read by migration `0008`, which creates the `vector` columns of `memories` and `rag_chunks`; keep the value it had when `skill_embeddings` was created.

## 3. First deployment of an environment

1. Deploy. `deploy.sh` runs the migration, then `seed_prompts` (creates draft prompt versions, activates nothing) and `seed_skills` (creates the system skills and their embeddings).
2. In the admin console open **Prompts**. For each template start the required eval runs (`evals.run`) for the draft version; the suites per template are listed in `modules/prompts/gate.py`. Runs execute on `worker-generation` with live models and cost money.
3. When the runs pass, activate each version. Until every template has an active version, new jobs fail with `prompt_not_active` and release their credits.

Local and CI stacks use `seed_prompts --bootstrap-fake-providers`, which activates drafts without a run and refuses to run anywhere else.

## 4. Changing models, budgets and charging

All of these are runtime settings in **Settings** (no deploy): `ai.model_routing` (JSON; invalid documents are rejected), `ai.job_token_budget`, `ai.max_repairs`, `ai.scene_concurrency`, `ai.approval_timeout_hours`, `ai.stage_timeout_minutes`, `ai.speaking_rate_*`, `ai.skill_token_budget`, `ai.visual_review_enabled`, `charging.*` (including `charging.web_search_credits`), `jobs.max_active_per_user`. Change routing only after an eval run on the new models passes; the prompts were evaluated against the models in the routing at the time.

### Memory, knowledge, search and skills settings

Also runtime settings in **Settings**, validated and effective within the cache lifetime: `memory.max_per_user`, `memory.max_length`, `memory.recall_token_budget`, `memory.recall_limit`, `memory.dedup_similarity_milli`, `memory.proposals_per_job`; `knowledge.max_sources_per_user`, `knowledge.max_chunks_per_user`, `knowledge.max_upload_bytes`, `knowledge.max_pages`, `knowledge.max_characters`, `knowledge.url_timeout_seconds`, `knowledge.url_max_bytes`, `knowledge.domain_rate_limit_per_minute`; `rag.token_budget`, `rag.top_k`, `rag.rerank_enabled`; `search.web_retention_days`, `search.max_results`, `search.domain_blocklist`, `search.domain_allowlist`; `skills.max_per_user`, `skills.preview_credits`. `memory.max_length` cannot exceed 500 because the database constraint is 500. Lowering `search.web_retention_days` takes effect for new web sources; existing ones keep the `expires_at` they were given.

Migration `0008` stops unless the database has pgvector 0.8.0 or newer. Its downgrade drops the Phase 10 tables and columns with their data and deletes `knowledge_document` assets rows; delete the matching objects under the knowledge prefix first, or they stay in the bucket without a row.

### Web search and knowledge fixtures

- **Provider and keys.** `SEARCH_PROVIDER` is `tavily` or `exa` in a deployed environment, with `SEARCH_TAVILY_API_KEY` or `SEARCH_EXA_API_KEY` as SecureString parameters (source `owner` in `deploy/parameters.csv`). The API and worker send search calls only to `api.tavily.com` and `api.exa.ai` through `SafeHttpClient`. A deployed service refuses to start without the key of the selected provider. `SEARCH_PROVIDER=fake` is accepted only with `PROVIDERS_MODE=fake`.
- **Cost and abuse.** Every successful provider call is a `usage_records` row with stage `search` and an estimated cost; **Admin → Analytics** (`/v1/admin/analytics/context`) shows calls, cost and the share of jobs that searched. Lower `search.max_results`, set `search.domain_blocklist` or switch a user's default to `off` to cut spend. A job calls the provider at most once.
- **Retention.** Web pages expire `search.web_retention_days` after creation; the periodic task `knowledge.purge_expired_web_sources` on the `default` queue removes them with their passages. Jobs keep the title and address of each page. If pages stay after their `expires_at`, check that `worker-default` is running.
- **Fixture site.** In `local` and `ci` the fake search provider returns `http://127.0.0.1:8765/dns-guide.html`, served by the `knowledge-fixtures-default` and `knowledge-fixtures-generation` containers that share the network of the workers, and `KNOWLEDGE_ALLOW_PRIVATE_FETCH_FOR_TESTS` lets the fetcher reach it. Without those containers a fake-mode web search finds nothing and the job continues without web sources.
- **Premium.** `charging.web_search_credits` is reserved for `on` and `auto` jobs and charged only after a search ran and produced at least one usable source. A user who sees the premium returned has a job that decided not to search, whose search failed (`search_failed`) or returned nothing usable (`search_empty`); `context.ready` shows `webDecision`, and the charge follows the last `context.ready` event of the job. The provider spend of such a search is still in `usage_records`.

## 5. Troubleshooting

| Symptom                                           | Check                                                                                                                                                                  |
| ------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Jobs stay `queued`                                | `worker-generation` running? `compose.sh logs --since 10m worker-generation`; the queue name is `generation`.                                                          |
| Jobs fail with `prompt_not_active`                | A template has no active version: section 3.                                                                                                                           |
| Jobs fail with `budget_exceeded`                  | A job used more than `ai.job_token_budget` tokens. Look at the job in **Admin → Jobs** (scene attempts, repairs). Raise the budget only if repairs are healthy.        |
| Jobs fail with `llm_unavailable`                  | Every model in the route failed after retries: provider outage or an invalid key. Check Langfuse and the routing fallbacks.                                            |
| Jobs wait in `validating` for minutes             | The composition check runs on the `render` queue: `worker-render` must be healthy; results are stored under `work/jobs/<jobId>/checks/` and expire in seven days.      |
| Jobs fail with `job_stalled`                      | The sweeper found no progress for `ai.stage_timeout_minutes`; credits are released. Inspect the last events of the job.                                                |
| Videos contain "simple text layout" scenes        | Fallback scenes: the repair loop gave up. The fallback rate is on the jobs analytics page; a rising rate means a prompt or model regression, so run the `scenes` eval. |
| Share page shows 404 for a link that should exist | The link was revoked or replaced (one active link per job and rendition) or the rendition was deleted with its job.                                                    |

Credits: reservations are held by `credit_reservations` with the job as reference; the sweepers and the credits sweeper release them. Never edit wallet rows; use `adjust` with a reason ([`../billing.md`](../billing.md)).
