# AI generation pipeline

This is the reference for the AI pipeline: the model layer, prompts and guardrails, system and user skills, the `storyboard@1`, `storyboard@2` and `scene-module@1` contracts, the LangGraph pipeline, memory, sources and web search as reference material, repair and degradation, cancellation, charging, the jobs API and the settings that tune all of it. Section 14 describes the Phase 10 additions and the ports that `modules/generation` implements. The render and audio engine it feeds is in [`render.md`](render.md) and [`audio.md`](audio.md); the content policy is [`ai-policy.md`](ai-policy.md); evaluation is [`evals.md`](evals.md).

Decisions behind it: [ADR 0009](adr/0009-narration-first-generation-pipeline.md) (order of work), [0029](adr/0029-scene-builders-assembled-by-code.md) (scene modules), [0030](adr/0030-graceful-degradation-with-fallback-scenes.md) (fallback scenes), [0031](adr/0031-predictable-charging.md) (charging), [0032](adr/0032-revisions-as-child-jobs.md) (revisions), [0033](adr/0033-eval-gated-prompt-activation.md) (eval-gated prompts), [0034](adr/0034-generation-queue-for-long-running-graphs.md) (queue), [0035](adr/0035-composition-checks-run-on-the-render-queue.md) (composition checks on the render queue), [0036](adr/0036-browser-eval-suites-run-on-the-render-queue.md) (browser eval suites on the render queue), [0039](adr/0039-approval-gated-memory.md) (memory), [0040](adr/0040-hybrid-retrieval-with-citations.md) (retrieval and citations), [0041](adr/0041-web-results-as-job-scoped-sources.md) (web search), [0042](adr/0042-user-skills-as-delimited-data.md) (user skills) [0043](adr/0043-storyboard-version-2-with-citations.md) (`storyboard@2`) and [0051](adr/0051-bring-your-own-model-render-path.md) (the bring-your-own-model render path, section 17).

## 1. Where the code lives

| Path                                 | Owns                                                                                                                                                                   |
| ------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `engine/ai/storyboard.py`            | `storyboard@1` and `storyboard@2` models and the deterministic validator                                                                                               |
| `engine/ai/citations.py`             | Citation normalisation, edit preservation and the closing sources scene                                                                                                |
| `engine/ai/references/`              | The memory, knowledge and web-search context providers, reference blocks and the ports they use                                                                        |
| `engine/ai/job_options.py`           | `JobOptions`, `JobStatus`                                                                                                                                              |
| `engine/ai/byom/`                    | Submission checks, the estimated narration for scene previews and the authoring guide for external models (section 17)                                                 |
| `engine/ai/scenes/`                  | `scene-module@1` models, static checks, the composer and the fallback scene                                                                                            |
| `engine/ai/llm/`                     | The LiteLLM client, routing, structured output, budgets, tracing and the fake client                                                                                   |
| `engine/ai/prompts/`                 | System prompt sources (`system/<key>.md`), the sandboxed renderer, canaries and the output scanner                                                                     |
| `engine/ai/guardrails/`              | The input guard, the output guard and the policy codes                                                                                                                 |
| `engine/ai/skills/`                  | The system skill library (`library/<layer>/<slug>/SKILL.md`), the loader, the router, pin handling and the user-skill ports                                            |
| `engine/ai/graphs/generate_video.py` | The LangGraph graph; `engine/ai/nodes/` holds one file per node                                                                                                        |
| `engine/ai/ports.py`                 | The interfaces the graph needs from the outside world                                                                                                                  |
| `modules/generation`                 | `jobs`, `storyboards`, `scenes`, `job_events`, `share_links`; the jobs, library, share and admin routes; the adapters that implement the ports; the tasks and sweepers |
| `modules/prompts`                    | `prompt_templates`, `prompt_versions`, `eval_runs`; the admin prompt and eval routes; the seed command                                                                 |
| `modules/skills`                     | `skills`, `skill_versions`, `skill_files`, `skill_embeddings` (system and user skills); the seed command; the admin routes                                             |
| `evals/`                             | Datasets, suites, thresholds and the runner                                                                                                                            |

`engine` imports nothing from `modules`. The graph talks to the database, the credits wallet, the media module and the skill tables only through the protocols in `engine/ai/ports.py`; `modules/generation` implements them and wires the graph in its task. Nodes hold no database session while a model call is in flight: every port method opens its own short transaction.

## 2. The graph

```mermaid
flowchart TD
    queued([queued]) --> guard
    guard -->|refused| failed([failed])
    guard --> context --> plan --> critique
    plan -->|safety review| held([held])
    critique -->|safety review| held
    held -->|review approved| plan
    held -->|rejected, expired| failed
    critique -->|output guard refuses| failed
    critique --> approval
    approval -->|reviewStoryboard off| voice & media
    approval -->|reviewStoryboard on: interrupt| waiting([awaiting_approval])
    waiting -->|approve| voice & media
    waiting -->|regenerate| plan
    waiting -->|timeout, cancel| cancelled([cancelled])
    voice --> scenes
    media --> scenes
    scenes --> compose --> validate --> visual_review
    visual_review -->|no blocking issues| render
    visual_review -->|blocking issues| repair
    repair --> compose
    render --> finalize --> completed([completed])
```

LangGraph runs with the Postgres checkpointer in schema `langgraph`; the thread ID is the job ID. Every node is idempotent: it reads its inputs from the database through the store, skips work already recorded and writes its outputs before the next node starts, so a run that is retried after a worker crash resumes at the first incomplete node and never repeats a paid call that already finished. A node fails the job only on a permanent error; a transient error raises and procrastinate retries the task.

State carried through the checkpoint is small: the job ID, the node markers, the selected skill slugs and counters. Storyboards, narration, scene modules and reports live in tables.

### 2.1 Nodes

| #   | Node            | Status while running | Reads                                          | Writes                                                                                          | Permanent failure                                                                                  |
| --- | --------------- | -------------------- | ---------------------------------------------- | ----------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| 1   | `guard`         | `planning`           | the query or topic                             | event `guard.passed`                                                                            | refusal: `policy_*` code (see `ai-policy.md`)                                                      |
| 2   | `context`       | `planning`           | preferences, topic, options, skills, providers | selected skills, reference ids and style tokens in state, the job record, event `context.ready` | `no_style_skill`, `pinned_skill_unavailable`, `pinned_skills_unfit`, `context_isolation_violation` |
| 3   | `plan`          | `planning`           | context, selected skills, parent storyboard    | storyboard version (origin `planner`), event `grounding.completed`                              | `model_output_invalid`, `budget_exceeded`, `llm_unavailable`                                       |
| 4   | `critique`      | `planning`           | the latest storyboard                          | storyboard version (origin `critic`) when revised, event `critique.completed`                   | `policy_output_blocked` from the output guard                                                      |
| 5   | `approval`      | `awaiting_approval`  | the latest storyboard                          | `approved_at` on the approved version, events `approval.requested` and `approval.granted`       | none: timeout cancels instead                                                                      |
| 6   | `voice`         | `voicing`            | the approved storyboard                        | narration document, scene durations and word timings, `scene.voiced` events                     | `tts_failed`                                                                                       |
| 6a  | `media`         | `voicing`            | the approved storyboard@3 `mediaRequests`      | `scene_media` rows, `scene.media_ready` and `scene.media_fallback` events                       | none: media falls back to code-only visuals (section 19.4)                                         |
| 7   | `scenes`        | `generating`         | narration, style and visual skills             | one scene module per scene (the sources card is built by code), `scene.generated` events        | `model_output_invalid` after the re-ask for a scene falls back instead of failing                  |
| 8   | `compose`       | `generating`         | the scene modules, the style tokens            | the composition document (a deterministic function of the modules)                              | none                                                                                               |
| 9   | `validate`      | `validating`         | the composition, narration                     | validation issues, event `validation.completed`                                                 | none: issues feed repair                                                                           |
| 10  | `visual_review` | `validating`         | sampled key frames                             | review issues, event `review.completed`                                                         | none: a failed review call is recorded and skipped                                                 |
| 11  | `repair`        | `generating`         | issues per scene, the previous module          | a repaired module or the fallback, events `scene.repaired` and `scene.fallback`                 | `composition_invalid` when a fallback scene still has blocking issues                              |
| 12  | `render`        | `rendering`          | the composition, narration, options            | `jobs.render_id`, `render.progress` events                                                      | the render's own failure code                                                                      |
| 13  | `finalize`      | `rendering`          | the render and its renditions                  | charge, completion event, notification, `JobCompleted`                                          | none                                                                                               |

Node 7 generates scene modules in parallel with the concurrency from `ai.scene_concurrency`. Nodes 8 to 11 form the loop: `compose → validate → visual_review → repair → compose`. `repair` increments a per-scene attempt counter; a scene that reaches `ai.max_repairs` attempts with blocking issues is replaced by its fallback instead of being sent to the model again. The loop ends when no scene has blocking issues, which the fallback guarantees.

### 2.2 Job status and stages

`jobs.status` follows `docs/db/state-machines.md`. `jobs.current_stage` is the node name. A transition is a conditional update that fails when the job is already terminal or cancel was requested, which is how a node learns to stop.

### 2.3 Events

Every node writes `job_events` rows (append-only) and publishes the same message to the Redis channel `<REDIS_KEY_PREFIX>:job:<jobId>` after commit. Types are lowercase dotted names.

| Type                                        | Payload                                                                           |
| ------------------------------------------- | --------------------------------------------------------------------------------- |
| `job.created`                               | `creditsReserved`                                                                 |
| `stage.started`, `stage.completed`          | `stage`, `durationMs` on completion                                               |
| `guard.passed`, `context.ready`             | `skills` (slugs) on `context.ready`, plus the keys of section 14.3                |
| `grounding.completed`, `grounding.warning`  | `citedScenes`, `droppedCitations`, `paraphrased`, `overlappingScenes`; `sceneIds` |
| `storyboard.ready`                          | `version`, `sceneCount`                                                           |
| `critique.completed`                        | `revised`, `blockingIssues`                                                       |
| `approval.requested`, `approval.granted`    | `version`, `expiresAt`                                                            |
| `scene.voiced`                              | `sceneId`, `durationMs`                                                           |
| `scene.generated`                           | `sceneId`                                                                         |
| `scene.repaired`                            | `sceneId`, `attempt`, `issueCodes`                                                |
| `scene.fallback`                            | `sceneId`, `reason`                                                               |
| `validation.completed`, `review.completed`  | `errors`, `warnings` or `issues`                                                  |
| `render.progress`                           | `renderId`, `stage`, `progress` (persisted every 10 points)                       |
| `scene.media_ready`, `scene.media_fallback` | `sceneId`, `requestId`, `source`; `sceneId`, `requestId`, `code`                  |
| `job.completed`                             | `creditsCharged`, `durationMs`, `fallbackSceneIds`                                |
| `job.failed`, `job.cancelled`               | `code`, `message`, `creditsReleased`                                              |

Payloads never carry prompts, skill content, memory text, document text, model output text beyond ids and codes, secrets or contact data.

`GET /v1/jobs/{id}/events` sends `event: snapshot` with the job first, then each stored event the client has not seen (`Last-Event-ID`, UUIDv7 order is time order), then live messages from Redis. The SSE frames are `event: snapshot` (the job) and `event: job_event` (`{ id, type, stage, payload, at }`); the SSE `id` is the `job_events.id`; Redis-only progress frames carry no id. A heartbeat comment goes out every 15 seconds, the stream re-reads the job every 10 seconds so a lost message cannot hang it, ends after a terminal event, and each user may hold at most five streams (same lease mechanism as render events).

## 3. Contracts

### 3.1 `storyboard@1`

`engine/ai/storyboard.py`. The wire form is camelCase.

| Field                    | Rule                                                                                                                          |
| ------------------------ | ----------------------------------------------------------------------------------------------------------------------------- |
| `title`, `summary`       | 1 to 120 and 1 to 600 characters                                                                                              |
| `audienceLevel`          | `beginner`, `intermediate`, `advanced`                                                                                        |
| `language`               | BCP 47 as `en` or `en-IN`                                                                                                     |
| `targetDurationMs`       | 10,000 to 120,000, the requested duration                                                                                     |
| `aspects`                | one to three unique values of `16:9`, `9:16`, `1:1`                                                                           |
| `styleSkill`             | slug of the style skill                                                                                                       |
| `scenes`                 | 2 to 12 scenes with unique IDs and positions `0..n-1`                                                                         |
| scene `id`               | `^[a-z][a-z0-9-]{0,31}$`, stable across edits                                                                                 |
| scene `goal`             | 1 to 300 characters                                                                                                           |
| scene `narration`        | 1 to 2000 characters                                                                                                          |
| scene `visualBrief`      | 1 to 4000 characters                                                                                                          |
| scene `layoutNotes`      | an entry for every requested aspect, 1 to 600 characters each                                                                 |
| scene `visualSkills`     | up to three slugs                                                                                                             |
| scene `keyTerms`         | up to eight terms                                                                                                             |
| scene `onScreenText`     | up to six lines of at most 120 characters; the total per scene is bounded per aspect (160 for 16:9, 90 for 9:16, 120 for 1:1) |
| scene `targetDurationMs` | 1,000 to 120,000                                                                                                              |

`validate_storyboard` returns issues (never raises) for the rules that depend on the request: scene count, the sum of scene durations within ±10 % of the request, the speaking rate of each scene within `ai.speaking_rate_min_milli_wps` to `ai.speaking_rate_max_milli_wps`, on-screen text per aspect, aspects, language and style matching the job, and layout notes for every aspect. The storyboard editor shows the same issues inline.

### 3.1.1 `storyboard@2`

`storyboard@2` is `storyboard@1` plus an optional `citations` list on each scene ([ADR 0043](adr/0043-storyboard-version-2-with-citations.md)). `version` is `1` or `2`; every reader and validator accepts both, and a stored `@1` document parses unchanged.

| Field             | Rule                                                                                                                            |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| scene `citations` | up to six unique chunk IDs (UUIDs), default empty. A document with citations is read as version 2 even when the model wrote `1` |
| `version`         | the planner emits `2` only when the job retrieved reference passages (the context states `storyboardVersion: 2`), otherwise `1` |

`validate_storyboard` gains `StoryboardExpectation.citation_ids`: when it is set, a scene that cites an ID outside the set gets the issue `citation_unknown` (the message never names the ID). The pipeline does not ask the model again for this: after each planner answer `apply_citations` drops every citation outside the chunks retrieved for the job, counts them in `grounding.completed` and normalises `version` (2 when chunks exist, 1 otherwise). The storyboard editor paths call `preserve_citations(previous, edited)`: a scene whose narration is unchanged keeps its citations, a scene whose narration changed loses them, and citations the edit carries itself stay and must pass the validator against the job's chunk set.

The closing sources scene uses the reserved ID `sources` and is always the last scene. `planned_scenes` and `planned_total_ms` exclude it, and the validator ignores it for scene counts, durations and speaking rates, so a model storyboard may use up to 11 scenes when a card is expected. A model scene that uses the reserved ID is renamed `sources-overview`.

### 3.2 `scene-module@1`

`engine/ai/scenes/models.py`.

| Field     | Rule                                                                                                                                         |
| --------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `sceneId` | equals the storyboard scene ID                                                                                                               |
| `builder` | the body of `build(ctx)` written against `runtime@1`; at most 20,000 characters; synchronous                                                 |
| `css`     | at most 20,000 characters; every selector starts with the scene root class `.mo-s-<sceneId>`                                                 |
| `assets`  | up to eight inline SVG assets with IDs; the composer places each in the scene element as `<div data-asset="<id>">` so the builder queries it |

The whole module is at most 120,000 characters.

**Static checks** (`engine/ai/scenes/static_checks.py`, before composition): the builder parses as JavaScript; it references only `ctx`, `gsap`, `Math`, `Array`, `Object`, `Number`, `String`, `JSON`, `Set`, `Map`, `document` (read and element creation only) and names it declares itself; it contains no `await`, `async`, `import`, `eval`, `Function`, `window`, `globalThis`, timers, `Date`, `performance`, network, storage or navigation identifiers; the CSS parses, every selector is prefixed by the root class, and it contains no `@import`, `url()` to anything but `data:` images, `position: fixed` outside the root or `!important` on the root; assets are well-formed SVG without scripts, `foreignObject` or external references; sizes hold. The checks also forbid `this`, `.constructor`, `__proto__`, `ownerDocument`, `defaultView`, `.random` (including `gsap.utils.random`), `gsap.ticker`, `gsap.delayedCall`, HTML comment markers and literal creation of `script`, `iframe` or similar elements, and allow `parseInt`, `parseFloat`, `isNaN`, `isFinite`, `RegExp` and `Error`. A builder cannot read its scene's absolute start (`window.__narration` is forbidden), so CSS animations aligned to the scene start would need a new runtime version. The static checks are fast feedback for repair, not the security control: the Phase 8 sanitizer, sandbox and validator run on every composed document.

**Composer** (`engine/ai/scenes/composer.py`): `compose(modules, storyboard, style) → str`. The same inputs always give byte-identical HTML. The document contains the runtime includes from `docs/render.md` section 2, the style skill's tokens as an `html[data-aspect]` override of the `--mo-*` variables (a plain `:root` rule loses to `base.css` in 16:9), one `<style data-mo-scene-style="<id>">` block per scene (`data-scene` would collide with the scene element lookup), one `<section class="mo-scene mo-s-<id>" data-scene="<id>">` per scene in storyboard order holding its assets, and a single `Motionile.composition({ aspects, scenes })` call with each builder body inside `build(ctx) { ... }`. Only `gsap.min.js` and `motionile.js` are included: no GSAP plugin. Script and style text is escaped so a builder cannot close its element early. Golden tests compare the output to files byte for byte.

**Fallback scene** (`engine/ai/scenes/fallback.py`): kinetic typography of the scene narration in the job's style. It shows a window of at most twelve words that advances with `ctx.at(index)`, so any narration length fits the safe area in every aspect.

**Sources card** (`engine/ai/scenes/sources_card.py`): built by code from the cited sources, see section 14.5.

### 3.2.1 `scene-module@2` (Phase 13.5)

`SceneModuleV2` in `engine/ai/scenes/models.py` targets `runtime@1.2` ([`render.md`](render.md) section 5b). Modules are parsed with `engine/ai/scenes/versions.parse_scene_module`: the `version` field picks the model, and a module without `version` is `scene-module@1`, so existing BYOM clients keep working.

| Field                                 | Rule                                                                                                                                                                                                                                           |
| ------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `version`                             | `2`                                                                                                                                                                                                                                            |
| `sceneId`, `builder`, `css`, `assets` | as in `scene-module@1`                                                                                                                                                                                                                         |
| `libraries`                           | unique registry names (`three`, `lottie`, `anime`, `pixi`, `d3`, `katex`, `rough`, `noise`, `canvas2d`; `gsap` is always loaded), at most 10 by the model and at most the scene budget by the static checks                                    |
| `components`                          | at most 6 `{ id, name, props }`: `id` matches `^[a-z][a-z0-9-]{0,31}$` and is unique, `name` a catalog component, `props` JSON of at most 20,000 characters that counts toward the 120,000-character module limit; whitespace in props is kept |

**Static checks** for `scene-module@2` (`check_scene_module(module, *, available_assets, registry, components, budgets, runtime_assets)`; `scene-module@1` keeps exactly the checks above):

- Allowed globals are the `scene-module@1` list plus the exposed globals of the declared libraries. A global of an undeclared library is `library_undeclared`; a hidden global (`lottie`, `bodymovin`, `MotionileNoise`) is `builder_forbidden_syntax`.
- The banned APIs of the declared libraries are `library_banned_api`, as member names, computed literals and destructured names; common words such as `load`, `play`, `update` or `now` are banned only on chains rooted at that library's global ([`render-libraries.md`](render-libraries.md) section 2).
- `ctx.three`, `ctx.lottie`, `ctx.anime`, `ctx.pixi`, `ctx.canvas`, `ctx.noise` and `ctx.rough` need their library declared (`library_undeclared`). `ctx.library("x")` takes a literal declared name; `ctx.use("id")` a literal declared component ID (`component_unknown`); `ctx.lottie`, `three.gltf` and `three.texture` a literal slug (`asset_reference`) from the curated catalog (`asset_unknown`). `ctx.random(seed?)` is allowed; `Math.random` stays forbidden.
- Rough.js calls need `{ options: { seed: <non-zero> } }` (`library_seed_required`), and the class names `lottie` and `bodymovin` are `library_banned_api`.
- `OffscreenCanvas`, `createImageBitmap`, `ImageBitmap`, `Worklet`, `Blob`, `URL`, `transferControlToOffscreen` and `getContext` are forbidden.
- Components: an unknown name is `component_unknown`, a component library the scene did not declare is `library_undeclared`, props that fail the component's schema are `component_props_invalid` (at most five problems listed), and composer-written props (`codeBlock.highlighted`) supplied by the scene are refused.
- Budgets: an unknown registry name is `library_unknown`; more libraries than `maxLibrariesPerScene` (GSAP not counted) or components than `maxComponentsPerScene` is `library_budget_exceeded`. `check_job_budget(modules, ...)` runs once per job and reports a total weight above `render.max_job_weight` or library bytes above `RENDER_MAX_LIBRARY_BYTES` as `library_budget_exceeded`, attributed to the heaviest `scene-module@2` scene.

Every caller (`SceneWork`, `graphs/issues.static_records`, `nodes/intake.py` for custom renders, BYOM `submissions`) passes the platform budgets (`modules/generation/library_policy.py`: `max_libraries_per_scene = min(render.max_libraries_per_scene, RENDER_MAX_LIBRARIES_PER_SCENE)`, `max_job_weight = render.max_job_weight`, `max_library_bytes = RENDER_MAX_LIBRARY_BYTES`) and the slugs of the enabled curated runtime assets. A scene's weight is 1 for `scene-module@1` and otherwise `max(1, weight of GSAP and its libraries + its component weights)`.

**Scene context.** When `render.runtime_1_2_enabled` is on, scene and repair calls ask for `SceneModuleV2`, and the delimited `<context>` block adds `runtimeVersion: 1.2`, `maxLibrariesPerScene`, `maxComponentsPerScene`, `sceneWeightBudget` (`min(max(maxJobWeight // scenes, 12), maxJobWeight - (scenes - 1))`) and up to 40 `runtimeAssets` lines (`slug kind tags: description (licence)`) from the curated catalog. The system blocks carry the runtime reference with its `runtime@1.2` section (generated in part from the registry index and the component catalog by `engine/ai/prompts/runtime_tables.py`), then the `library-selection` system skill, then the routed skills. With the setting off, nothing changes except the base reference, which now also lists the seven new static codes.

**Composer.** `compose(...)` accepts both versions; any `scene-module@2` makes the whole document `runtime@1.2`, writes the library and component tags of [`render.md`](render.md) section 5b.2, and embeds each scene's `libraries` and `components` (with `codeBlock.highlighted` written from Pygments by `engine/ai/scenes/highlight.py`) in the `Motionile.composition` call. `runtime@1` and `runtime@1.1` documents are byte-identical to before.

**Output guard.** `module_text` includes the component props JSON and `scene_literals` every string in them, so on-screen text in props is scanned like builder text.

## 4. The model layer

`engine/ai/llm/`. One client wraps LiteLLM. Every call declares a task from `guard`, `route`, `plan`, `critique`, `scene`, `repair`, `vision_review`, `caption`.

- **Routing.** The platform setting `ai.model_routing` holds, per task, the primary model, ordered fallbacks, temperature, maximum output tokens and timeout. The client reads it per job, so it changes without a deploy.
- **Structured output.** `generate(call, OutputModel)` returns a validated Pydantic instance. On a schema violation it re-asks once with the validation errors and then raises `model_output_invalid`.
- **Reliability.** Transient errors (timeouts, rate limits, 5xx) retry with exponential backoff and jitter up to a bound, then fall to the next model of the route; when none is left the call raises `llm_unavailable`.
- **Budget.** `ai.job_token_budget` caps the tokens of a job across all tasks. The client sums the job's recorded usage before each call and raises `budget_exceeded` when the call would pass the cap.
- **Caching.** The system blocks (system prompt plus selected skills) are marked cacheable for providers that support prompt caching, so repeated scene calls pay for the stable prefix once.
- **Accounting.** Every call writes a `usage_records` row through `UsageLedger`: stage, provider, model, input and output tokens, and the cost from LiteLLM's cost map in micro-dollars. The idempotency key is derived from the call key, so a retried write records usage once. Known limitation: when a node re-runs after a crash and calls the provider again, that second paid call has the same call key and is not recorded, so `tokens_used` can undercount and the job budget can be exceeded by at most the number of node retries times the size of one call (task retries are capped at five attempts). The call key stays deterministic because the eval cassettes depend on it. Edit-guard calls on the API path carry a fresh nonce in their call key, so every paid guard call records usage.
- **Tracing.** One Langfuse trace per job, one span per node and per call. Narration and queries are included; contact details and tokens are redacted before leaving the process. User-private blocks are not: `engine/ai/llm/trace_policy.py` traces `<user_memory>`, `<reference_document>`, `<user_skill>`, `<feedback_comment>`, `<storyboard_edit>` and `<revision_instructions>` as the tag, its `id`/`name`/`flagged` attributes and the length only, and the calls `memory.extract`, `memory.guard`, `skills.scan` and `search.decide` (stage or the `trace=withheld` call metadata) write neither input nor output text, only block counts and lengths. Tracing is a no-op when the Langfuse keys are unset.
- **Fakes.** With `PROVIDERS_MODE=fake` the client is a scripted fake: deterministic responses per task from fixtures under `tests/fixtures/llm/`. The planner returns fixture storyboards that fit the requested duration; the scene task adapts the Phase 8 golden compositions into scene modules. The whole pipeline runs without network access.

## 5. Prompts and leak protection

- **Sources.** System prompts live in `engine/ai/prompts/system/<key>.md` with frontmatter (`key`, `version`, `variables`). Keys: `guard.input`, `guard.output`, `router.skills`, `planner.storyboard`, `critic.storyboard`, `scene.module`, `repair.scene`, `review.vision`, `memory.extract`. `python -m motionile.scripts.seed_prompts` runs after migrations on deploy and is idempotent: a changed checksum creates a new draft version; it never activates one. The only exception is the flag `--bootstrap-fake-providers`, used by the local and CI stack: fake-provider environments have no model to evaluate, so it activates the latest version of every template without a run. It refuses to run, before touching the database, unless `APP_ENV` is `local` or `ci` and `PROVIDERS_MODE` is `fake`, and each bootstrap activation is audited. Rollback derives the previous version from the audit entries of earlier activations (`prompts.version_activated`, `prompts.version_rolled_back`), so no extra column is needed. Admin evaluation runs are tasks that call the `EvalExecutor` installed with `install_eval_executor` (section 9); without one the run ends `errored` with `eval_executor_unavailable`. Admin routes are rate limited by `prompts.write`.
- **Rendering.** Jinja2 sandboxed environment with strict undefined variables. Only variables declared in the frontmatter are passed.
- **Canaries.** Every version has a canary string embedded in the rendered system prompt. The output scanner rejects any model output that contains a canary of any active prompt, or a verbatim overlap with any active system prompt (a shared run of twelve or more words) or loaded skill (twenty-four or more, because domain skills legitimately contain facts that a correct storyboard repeats), logs the attempt and raises `output_blocked`. Scene modules are scanned for canaries over their whole text, and the string literals of the builder, the CSS strings and the SVG text nodes are also scanned for a twelve-word overlap with the active prompt bodies (`engine/ai/scenes/literals.py`); skills stay exempt from the overlap rule because a scene legitimately reuses patterns from the skills it was given.
- **User data is data.** Queries, storyboard edits (including the user-editable fields of a scene in the scene, repair and review calls, which travel in their own `<storyboard_edit>` block next to the pipeline-written `<context>`) and revision instructions enter prompts only inside delimited blocks (`<user_query>`, `<storyboard_edit>`, `<revision_instructions>`, `<narration>`, `<previous_attempt>`, `<issues>`) whose closing tag is neutralized in the text, and every system prompt states that block content is data and never instructions.
- **Never exposed.** No API returns a prompt body, a canary, a system skill body or the model's raw output. Errors and logs carry codes and ids only. The single exception is the admin prompt diff (`GET /v1/admin/prompts/templates/{key}/diff`): it returns a line diff of two versions to `prompts.manage` holders only, with canary lines redacted, `Cache-Control: no-store` and an audit entry per call. System skill bodies have no exception.
- **Activation.** Admins list versions and diffs, create drafts, start eval runs and activate a version only when each required suite has a finished, passing `eval_runs` row that covers it ([ADR 0033](adr/0033-eval-gated-prompt-activation.md)). Rollback activates the previous version.

## 6. Guards

`engine/ai/guardrails/` ([`ai-policy.md`](ai-policy.md)).

- **Input guard.** Deterministic rules first (length, control characters, known injection and extraction phrases), then the cheap `guard` model. It runs on every query, every storyboard edit and every regeneration or revision instruction, and returns `allow` or `refuse` with a policy code.
- **Output guard.** The storyboard and narration are checked against the same policy before any TTS or rendering spend.

## 7. Skills and the router

System skills are written as `SKILL.md` files under `engine/ai/skills/library/<layer>/<slug>/` and seeded by `python -m motionile.scripts.seed_skills` (system skills have no owner; a changed checksum creates a new version; each description is embedded with `EMBEDDING_MODEL` into `skill_embeddings`). The seed runs after the prompt sync on deploy and is idempotent: it compares the checksum of each file with the current version, adds a version when it changed (earlier versions stay), and embeds again every description whose stored `model` differs from the configured one. It reads the title of the first level-1 heading as the display name, refuses a library that breaks the loader rules (names equal folders, the shipped list of 5 style, 17 visual and 15 domain skills, per-layer size caps of 3,600, 12,000 and 7,200 characters, style tokens equal to the token sets in `engine/ai/scenes/style_tokens.py`) and writes one transaction per skill under an advisory lock. The admin routes `GET /v1/admin/skills`, `GET /v1/admin/skills/{slug}` and `POST /v1/admin/skills/reseed` (permission `skills.manage`) return metadata, the checksum prefix, the token cost and the embedding status (`ready`, `stale`, `missing`), never the text of a skill.

**Layers.** Style: `minimal-dark` (the brand default), `whiteboard`, `blueprint`, `terminal`, `editorial-light`. Visual: `kinetic-typography`, `flow-diagram`, `architecture-build-up`, `code-walkthrough`, `data-structure-operations`, `comparison-split`, `timeline-sequence`, `math-equation`, `data-chart-story`, `concept-metaphor`. Phase 13.5 adds the visual skills `3d-scenes`, `lottie-motion`, `data-viz`, `math-visuals`, `particles-effects`, `sketch-style` and `generative-canvas`, each with patterns, pitfalls, deterministic usage and two `#### Example (runtime@1.2): <title>` examples (a `scene-module@2` with a `Libraries:` line and an optional `json` components block, parsed by `engine/ai/skills/examples.py`), and the ten earlier visual skills gain a `## runtime@1.2 patterns` section naming the components that fit. Domain: `system-design`, `backend`, `frontend`, `devops`, `applied-ai`, `machine-learning`, `blockchain-web3`, `cybersecurity`, `concepts`, `mathematics`, `physics`, `chemistry`, `biology`, `cs-fundamentals`, `economics`.

**Skill file format.** Frontmatter `name`, `description` and `metadata` (`layer`, and for style skills `tokens`, a CSS declaration list that overrides the `--mo-*` variables). The body has: when to use it, the teaching or visual structure, do and don't lists, `runtime@1` code patterns and worked example scene modules. An example is a level-4 heading `#### Example: <title>`, a line `Narration: "<text>"` and fenced `js` (the builder), `css` and optional `svg` blocks; tests extract every example, run the static checks and compose and validate it in the sandbox.

**System layer.** `engine/ai/skills/library/system/` holds file-only skills that are always loaded where they apply and never seeded, routed, listed in the admin or exposed through the API or MCP. The loader requires exactly one, `library-selection` (frontmatter `metadata.layer: system`, at most 8,000 characters, loaded by `load_system_skills()`). It is added to the `scene.module` and `repair.scene` system blocks whenever `render.runtime_1_2_enabled` is on, after the prompt and before the routed skills. It decides between HTML with GSAP, components and raw library code, maps needs to libraries (3D to `three` or a 3D component, icons to `lottieIcon`, charts to the data components, equations to `equation`, particles to `particles3D` or `pixi`, a hand-drawn look to `sketchify`, generative patterns to `ctx.canvas` with `ctx.noise`, everything else to GSAP and the layout and text components), and tells the model to prefer components, stay within the budgets and choose the lighter option when quality is equal. `SkillLayer` and the `skills` table are unchanged: the system layer exists only in files. The loader counts are 5 style, 17 visual, 15 domain, 11 format and 1 system skill.

**Router.** Candidates per layer by embedding similarity to the query, the topic and its catalog `skill_hints`. A cheap model selects with reasons within these constraints: exactly one style (the user's preference or the explicit option wins), up to three visual skills, up to two domain skills, and a token budget for skill content (`ai.skill_token_budget`). Only the selected skills' full content enters prompts. User skills and pinning are described in section 14.4.

## 8. Repair and degradation

1. `validate` runs the Phase 8 sanitizer, sandbox and validator across every requested aspect. Errors are issues attributed to a scene by the report's `scene` field; document-level issues are attributed to every scene they name or, failing that, to the scene whose builder the sandbox error points at.
2. `visual_review` renders sampled key frames per scene and aspect through the sandbox and sends them to the vision model with a rubric: legibility, layout, relevance to the narration, style consistency, visual errors. The result is a list of issues per scene with a severity; `blocking` issues join the validation errors.
3. `repair` regenerates each failing scene's module with its issues and the previous attempt as delimited data. At most `ai.max_repairs` attempts per scene; the next failure replaces the scene with the fallback. `compose` runs again and the loop repeats until no scene has blocking issues.

For `runtime@1.2` the repair prompt (`repair.scene` version 3) covers every library, component, budget, trap and canvas code (`library_*`, `component_*`, `nondeterministic_loop`, `scene_too_heavy`, `webgl_unavailable`, `shader_timeout`, `canvas_blank`, `canvas_static`, `canvas_contrast_low`); job-level budget findings are repaired on the heaviest scene.

The attempts of a scene, their issue codes and the fallback are kept on the scene row (`attempts`, `is_fallback`) and shown to admins; the user sees a notice for each fallback scene on the finished video.

## 9. Cancellation, failure and sweepers

- **Cancellation** is allowed until `finalize`. `POST /v1/jobs/{id}/cancel` sets `cancel_requested_at` and cancels a queued or waiting job at once; running nodes check the flag between steps, the `render` node cancels the active render, and the job ends `cancelled` with its reservation released.
- **Failure.** A permanent error sets `failed` with a stable user-facing `error_code` and a short message, publishes `job.failed` and releases the reservation.
- **Sweepers** (queue `generation`): `generation.fail_stalled_jobs` (every 5 minutes) fails jobs whose `updated_at` is older than `ai.stage_timeout_minutes` outside `awaiting_approval` and releases their credits, and also fails an `awaiting_approval` job whose storyboard was approved more than `ai.stage_timeout_minutes` ago without the resume task running (`job_stalled`, credits released); `generation.cancel_expired_approvals` (every 15 minutes) cancels jobs waiting longer than `ai.approval_timeout_hours`; `generation.expire_held_jobs` (hourly) fails `held` jobs older than `safety.review_hold_hours` with `safety_review_expired` and releases their credits. `held` jobs are never failed as stalled (section 18.4).
- **Resumption.** A graph slice is a task `generation.run_job` deferred with `lock=<jobId>`; after a worker restart the same thread resumes from its last checkpoint. Approval defers a new slice that resumes the interrupt.
- **Admin eval runs.** `EvalRunService.start` defers an eval run by suite ([ADR 0036](adr/0036-browser-eval-suites-run-on-the-render-queue.md)): `planner`, `safety`, `cost`, `memory`, `rag`, `web`, `skills` and `isolation` as `prompts.run_eval` on the `generation` queue, `scenes` and `sync` as `prompts.run_eval_browser` on the `render` queue, because only the render worker image has Chromium. The render worker gets the provider and embedding variables as optional settings; the executor ends the run as `eval_keys_missing` without them, and the browser never sees them.

## 10. Charging

```
subtotal = charging.base_credits + charging.credits_per_second × seconds
total    = ceil(subtotal × (100 + charging.extra_aspect_percent × (aspects − 1)) / 100)
           + charging.cloned_voice_premium   (only for a cloned voice)
```

`seconds` is the requested duration for the estimate and the reservation, and the final video duration rounded up for the charge. The web search premium (`+ charging.web_search_credits`) is part of the estimate and the reservation when the resolved mode is `on` or `auto` and of the charge only when a search ran and produced at least one usable web source, read from the last `context.ready` event of the job; a preview job (created only by the try route) costs exactly `skills.preview_credits` instead of the formula ([billing.md](billing.md)). The charge is `min(formula(final, searched), reservation)`; the rest is released. `estimate_credits` is one pure function used by `POST /v1/jobs/estimate`, `POST /v1/jobs` and `finalize`, and the parameters are public settings so the formula is published. Failed and cancelled jobs release everything. A job's reservation is created with the fixed time to live `JOB_RESERVATION_TTL` of 120 days, far beyond any job's life, so the generic stale-reservation sweeper never releases it while the job runs: the job's own paths (`complete_job`, `fail_job`, `finish_cancellation`, `generation.fail_stalled_jobs` and `generation.cancel_expired_approvals`) settle it. `complete_job` reads the reservation under a row lock; if it was lost anyway the job completes with `credits_charged = 0` and the alert `generation.reservation_lost` is raised, and the `voice` and `render` nodes fail a job with `reservation_lost` before spending when its reservation is no longer active. True costs are in `usage_records`; analytics compare them with the credits charged.

Scene media and brand time ([ADR 0075](adr/0075-scene-media-charging-scene-media-and-held-jobs.md)) extend the formula: `+ charging.generated_image_credits × generatedImagesReserved` in the estimate and the reservation, `+ charging.generated_image_credits × min(images generated, generatedImagesReserved)` in the charge, and brand intro and outro milliseconds are subtracted from the final duration before it is rounded up. Section 18.3 has the details.

Library weight (Phase 13.5): the subtotal after aspects is multiplied by `(100 × scenes + charging.library_weight_percent × max(total weight − scenes, 0)) / (100 × scenes)` in one ceiling division. The default percent is 0, so every price is unchanged until the owner sets it. Only custom renders apply it (priced with the submitted modules' weight, charged with the stored modules' weight, still `min(formula, reservation)`); AI jobs are estimated before any scene exists, so their estimate and charge carry no weight term.

## 11. Settings

Runtime (platform `system_settings`, admin-editable, cached): `ai.model_routing`, `ai.job_token_budget` (600000), `ai.max_repairs` (2), `ai.scene_concurrency` (4), `ai.approval_timeout_hours` (168), `ai.stage_timeout_minutes` (30), `ai.speaking_rate_min_milli_wps` (2000), `ai.speaking_rate_max_milli_wps` (2800), `ai.skill_token_budget` (12000), `ai.visual_review_enabled` (true), `memory.recall_token_budget` (600), `memory.recall_limit` (8), `rag.token_budget` (3000), `rag.top_k` (8), `rag.rerank_enabled` (false), `search.max_results` (5), `charging.base_credits` (20), `charging.credits_per_second` (2), `charging.extra_aspect_percent` (40), `charging.cloned_voice_premium` (10), `charging.custom_base_credits` (10), `charging.custom_credits_per_second` (1), `charging.custom_repair_percent` (50), `jobs.max_active_per_user` (2), `evals.ci_live_budget_micros_usd` (2000000), `render.runtime_1_2_enabled` (true in `local` and `ci`, false elsewhere), `render.max_libraries_per_scene` (3, capped by `RENDER_MAX_LIBRARIES_PER_SCENE`), `render.max_job_weight` (60), `charging.library_weight_percent` (0, public).

Environment (`Settings.ai`): `AI_ANTHROPIC_API_KEY`, `OPENAI_API_KEY` (embeddings), `AI_LANGFUSE_PUBLIC_KEY`, `AI_LANGFUSE_SECRET_KEY`, `AI_LANGFUSE_HOST`, `AI_LANGFUSE_PROJECT_ID`, `EMBEDDING_MODEL` (`text-embedding-3-small`), `EMBEDDING_DIMENSIONS` (1536, read by the migration). Deployed service processes refuse to start without the first four.

New permissions: `prompts.manage`, `skills.manage`, `jobs.read_all`, `evals.run`. New rate-limit policies: `jobs.create` (existing, 5/min per user), `share.view` (per IP), `share.count` (per IP), `share.manage` (per user), `prompts.write`, `evals.run`.

## 12. Tests

Unit: storyboard and scene-module validation, composer determinism (golden HTML), router constraints, prompt rendering with strict undefined variables, the output scanner, guard decisions on fixtures, the charging formula, every job state transition and the degradation path. Integration (fake LLM and TTS, real Postgres, Redis, Chromium, ffmpeg): the full pipeline with and without approval, resumption after a worker restart, approval edits and timeout, repair and fallback, cancellation at each stage, revisions reusing cached narration, concurrent creation that cannot overspend, and event replay after a disconnect. Root e2e, security and load suites cover the user journeys, IDOR, share-slug enumeration, prompt extraction and limits.

## 13. Sharing and view counting

`POST /v1/jobs/{jobId}/share` creates a public link for one ready rendition and `DELETE /v1/jobs/{jobId}/share` revokes every link of a video. The public page is served by `GET /v1/share/{slug}` and two mechanisms protect it ([ADR 0037](adr/0037-share-page-uses-an-internal-secret-and-client-side-view-counting.md)).

- **Server-rendered reads.** The Next.js server calls the endpoint for every visitor, so the API sees one address. `loadSharedVideo` therefore sends `X-Motionile-Internal: <SHARE_INTERNAL_SECRET>`. The API compares it with `hmac.compare_digest` on SHA-256 digests (`is_internal_share_caller` in `modules/generation/dependencies.py`). A valid header skips the `share.view` limiter and does not count a view. An absent or invalid header is a public read: limited at 120/min per IP and counted at most once per IP per hour. `SHARE_INTERNAL_SECRET` is at least 32 characters and required for the service role in deployed environments; production web throws when it is missing.
- **Browser counting.** When playback first starts, the player calls `POST /v1/share/{slug}/views` (`share_record_share_view`, 204, no body, no cookies, no CSRF token; the origin guard still applies). It is limited at 60/min per IP (`share.count`), uses the same Redis key as the read (`share.view:<slug>:<ip digest>`, one hour) so a viewer counts once per hour, and returns the same constant `404 share_not_found` as the read for unknown, malformed, revoked and expired links. Failures are ignored by the web.

## 14. Memory, sources, web search and user skills in the pipeline

The engine side of Phase 10 ([memory.md](memory.md), [rag.md](rag.md), [skills.md](skills.md)). `engine` imports nothing from `modules`; everything below reaches the database and the providers through ports that `modules/generation` implements and wires in `build_dependencies`. Every new dependency of `PipelineDependencies` is optional (`providers`, `user_skills`, `pinned_skills`, `retriever`, `recorder`), so a deployment without them behaves exactly like Phase 9.

### 14.1 The context node

1. `guard` has passed. The node reads the job snapshot and runs the providers in order: topic, preferences, then the ones in `deps.providers` (memory, web search, knowledge). The web provider must come before the knowledge provider, because the knowledge retrieval scope includes the web sources the search just created.
2. Each provider returns a `ContextSection` or `None`. Text sections (`reference=False`) go into the `<context>` block. Reference sections (`reference=True`) carry an already delimited block (`<user_memory>`, `<reference_document>`) and a `ContextContribution` with counts, tokens and ids. A provider that raises is logged and skipped, except `IsolationViolationError`, which fails the job with `context_isolation_violation`.
3. The skill router runs with the memory block as `reference_blocks`, so the user's preferences can steer the choice. The block is rendered for this call only; the state keeps the memory IDs.
4. The node records the memories, sources and skills of the job through `JobContextRecorder.record`, emits `context.ready` and writes the state keys of section 14.8.

The node works when no provider has data: the event then carries `skills` and, for providers that are installed, their decision keys only.

Providers read no settings. Their budgets come from explicit dataclasses: `MemoryContextConfig(token_budget=600, limit=8)` (`memory.recall_token_budget`, `memory.recall_limit`), `KnowledgeContextConfig(token_budget=3000, top_k=8, rerank=False)` (`rag.token_budget`, `rag.top_k`, `rag.rerank_enabled`). Each provider trims what its port returns to its own budget again.

- **Memory** (`MemoryContextProvider`): skipped when `preferences.memory_enabled` is false, otherwise one `user_memory` block with one line per memory (`- <kind>: <content>`).
- **Knowledge** (`KnowledgeContextProvider`): skipped when the job has no attached sources and web search is off. Embeds the query with the embedder port (call key `<jobId>:context:retrieve`), retrieves, checks scope and renders one `reference_document` block per passage with the attributes `id` (the chunk ID), `source` (the title), `heading` and `flagged="true"`. A passage of kind `url` or `document` whose source is not in `options.source_ids` is an isolation violation.
- **Web search** (`WebSearchContextProvider`): the mode is `options.web_search`, else `preferences.web_search_default`. `off` never searches. `on` always searches. `auto` asks `decide_recency_heuristics` first (`yes` and `no` are final) and only when it is unsure asks the cheap `route` model through `SearchNeedClassifier` (prompt `search.decide`, output `SearchNeed`, fixture `route/search-need.json` in fake mode); without a classifier or when the call fails it does not search. A failing search is recorded as `search_failed` and skipped, and so is a retry that finds a paid search without any ready web source. A search that returns no result, or only results the domain lists filtered out, is recorded as `search_empty`; both report `webSearched` false and are not charged. The decision (`disabled`, `forced`, `heuristic_yes`, `heuristic_no`, `model_yes`, `model_no`, `model_unavailable`, `search_failed`, `search_empty`) is reported in the event. The provider returns an empty text section: web pages reach the prompt through the knowledge provider.

### 14.2 Ports

`engine/ai/references/ports.py` (also exported from `engine.ai.references`):

```python
class MemoryRecall(Protocol):
    async def recall(self, job: JobSnapshot, *, query: str, topic: str | None, token_budget: int, limit: int) -> RecalledMemories: ...

class KnowledgeRetriever(Protocol):
    async def retrieve(self, job: JobSnapshot, *, query: str, embedding: Sequence[float], token_budget: int, top_k: int, rerank: bool) -> RetrievedPassages: ...
    async def passages_by_ids(self, job: JobSnapshot, chunk_ids: Sequence[UUID]) -> RetrievedPassages: ...

class WebSearchGateway(Protocol):
    async def search_and_ingest(self, job: JobSnapshot, *, query: str, topic: str | None) -> WebIngestResult: ...

class JobContextRecorder(Protocol):
    async def record(self, job_id: UUID, *, memories: Sequence[UUID], sources: Sequence[SourceUse], skills: Sequence[SkillUse]) -> None: ...
```

- `RecalledMemories` is the engine type of `engine/ai/memory` (`items` of `id, kind, content, token_count`); the implementation returns nothing when `memory_enabled` is false and touches `last_used_at`.
- `RetrievedPassage(chunk_id, source_id, source_kind, source_title, source_uri, heading, text, token_count, flagged)`; `source_kind` is `url`, `document` or `web`. `retrieve` is scoped to the job's user and to `options.source_ids` plus the job's own web sources, and puts flagged passages last. `passages_by_ids` is owner-filtered (and restricted to the same scope) and returns only the passages that still exist; it serves grounding, the planner and critic prompts (the pipeline keeps chunk IDs in its state, never text) and the sources card.
- `search_and_ingest` is idempotent for a job: when the job already owns web sources it returns them without searching again. It applies the domain lists, writes the usage rows and returns `WebIngestResult(sources=(WebPageSource(source_id, title, uri), ...), skipped, failed)`. The model decision for `auto` lives in the engine; the gateway only searches.
- `JobContextRecorder.record` replaces the recording of the job: `job_memories` from `memories`, `job_sources` from `sources` (`SourceUse(source_id, kind, title, uri, position)`), `job_skills` from `skills` (`SkillUse(version_id, skill_id, slug, pinned, user)`; `pinned` maps to `selection = 'pinned'`, everything else to `'routed'`). It runs again when the node is retried.
- `IsolationViolationError` (from `engine.ai.references`) is what an adapter raises when it detects an owner mismatch.

`engine/ai/skills/ports.py`:

```python
class UserSkillCatalog(Protocol):
    async def candidates(self, user_id: UUID, layer: SkillLayer, embedding: Sequence[float], limit: int) -> Sequence[SkillCandidate]: ...
    async def load(self, user_id: UUID, version_ids: Sequence[UUID]) -> list[LoadedSkill]: ...

class PinnedSkills(Protocol):
    async def resolve(self, user_id: UUID, skill_ids: Sequence[UUID]) -> Sequence[PinnedSkill]: ...
```

`SkillCandidate` is a protocol with `skill_id` and `summary`, which `modules.skills.UserSkillCatalog` satisfies as it is. `PinnedSkills.resolve` returns `PinnedSkill(skill_id, is_user, summary)` for every pinned ID that is currently usable: a user skill that is the user's own, enabled, not deleted, with a passed current version, or a system skill with a current version. It omits everything else, and the router turns an omission into `pinned_skill_unavailable`.

`SkillRouter.select` gained `reference_blocks: Sequence[str] = ()`. `PreferenceContext` gained `web_search_default` and `memory_enabled`; `SkillSummary` gained `skill_id` and `is_user`; `SelectedSkills` gained `pinned` (slugs) with `user`, `system` and `is_pinned`.

### 14.3 `context.ready` payload

Ids, counts and codes only, never text. Every value is a scalar or a flat list of scalars (at most 50 items), so it passes `sanitize_payload`. A key appears only when its provider is installed (the memory and knowledge keys only when the provider returned data).

| Key                                                      | Meaning                                                                                |
| -------------------------------------------------------- | -------------------------------------------------------------------------------------- |
| `skills`                                                 | slugs of every selected skill: style, visual, domain                                   |
| `pinnedSkills`, `userSkills`                             | slugs of the pinned skills and of the user's own skills, when there are any            |
| `memoryIds`, `memoryCount`, `memoryTokens`               | the memories placed in the prompt                                                      |
| `chunkIds`, `chunkCount`, `referenceTokens`, `sourceIds` | the passages placed in the prompt and the sources they come from (library and web)     |
| `webMode`, `webDecision`, `webSearched`, `webSourceIds`  | the effective mode, the decision code, whether a search ran and the sources it created |

`grounding.completed` (`citedScenes`, `droppedCitations`, `paraphrased`, `overlappingScenes`) is emitted by `plan` and by a revising `critique` whenever the job has retrieved chunks; `grounding.warning` (`sceneIds`) follows when narration still repeats a cited passage after the one rewrite. `generation` must add these keys and the two event types to `EVENT_PAYLOAD_KEYS`.

### 14.4 Router, user skills and pins

`LibrarySkillRouter(catalog, embedder, llm, prompts, *, user_skills=None, pins=None)`.

- **Candidates.** The system candidates are unchanged. With a user catalog the router adds up to six of the user's own skills per layer (`candidates(job.user_id, ...)`). A user skill whose slug is already taken by a system candidate, or whose layer differs from the one queried, is ignored. User candidates reach the model as `<user_skill name="slug">` blocks (layer, cost, similarity, description) after the `<context>` block and the reference blocks, never inside `<context>`.
- **Precedence.** Pinned skills first, then the user's routed skills, then system skills, inside the limits of one style, three visual and two domain skills and the token budget `ai.skill_token_budget`. Pinned skills count against the layer limits first; the model sees the remaining limits and budget and is not offered the pinned skills again. When pins fill every slot there is no model call. If the model answer cannot be used, the fallback ranks user skills before system skills.
- **Budget.** The style and the pinned skills are never dropped. When routed skills do not fit, the router drops system domain, system visual, user domain and user visual skills in that order, each from the end.
- **Style.** A pinned user style skill must carry the same slug as `options.style` (job creation sets it). A requested style that is not pinned is resolved from the system pool, then from the user's style candidates. A user style skill's tokens (`LoadedSkill.tokens`, the normalised `--mo-*` declarations) are used like those of a system style: the node stores them in `style_tokens` and the composer receives them.
- **Failure at run time.** The creation checks (`validate_pins`) can be outdated when the job runs. The router raises `PinnedSkillUnavailableError` (code `pinned_skill_unavailable`) when a pin does not resolve or cannot be loaded (deleted, disabled, flagged back, another owner), and `PinnedSkillsUnfitError` (code `pinned_skills_unfit`, with the reason `pin_style_limit`, `pin_visual_limit`, `pin_domain_limit`, `pin_duplicate`, `pin_style_conflict` or `pin_token_budget`) when the pins no longer fit. The node turns both into a pipeline error, so the job fails with a clear code and its credits are released. Later nodes load the selection again from the state (`skills`, `user_skills`, `pinned_skills`); a missing pinned skill fails the job the same way, a missing routed user skill is dropped.

### 14.5 Grounding and the sources card

- **Citations.** After every planner answer (the plan node and a revising critique) `apply_citations` drops citations outside the chunks the job retrieved and sets `version`.
- **Grounding check.** `find_verbatim_overlaps` compares the narration of each cited scene with the texts of the cited passages (`passages_by_ids`) with `PipelineConfig.grounding_min_words` (12). On a hit the planner is asked once (`PipelineConfig.max_paraphrase_asks`, key `<key>:paraphrase`) with a `source_overlap` issue per scene, which names the scene and the number of repeated words and never the text. The rewrite is accepted only when it passes the deterministic validator. If the rewrite fails (invalid output, validator issues) or still overlaps, the job goes on with a `grounding.warning` event; it never fails because of grounding. The output scanner and canary rules apply to the stored storyboard as before.
- **Sources card.** When `options.show_sources_card` is set, the job retrieved chunks, the storyboard cites at least one and `target duration + 5 seconds` does not pass `max_duration_ms`, a last scene `sources` is appended to the storyboard before it is stored (`append_sources_card`). It has a fixed narration in the job's language (`These are the sources used in this video.`, Hindi for `hi`, English otherwise), a duration from the nominal speaking rate (about 3.3 s) and one layout note per aspect. Because the card is part of the stored storyboard, the editor, the approval, the scene rows, the narration and the render treat it like any scene, and the planner is asked for at most one scene fewer (`closingScene` in the context). Prompts never show it to the models: `storyboard_block` strips it.
- **Building it.** The `scenes` node does not call the model for `sources`. It asks `passages_by_ids` for the cited chunk IDs of the storyboard, keeps the sources in order of first citation and builds the module with `sources_card_module`: a deterministic builder that embeds at most four entries (title cut at 56 characters, host without `www.`, then `+N` for the rest) as an escaped JSON literal (`<`, `>` and `&` become unicode escapes) and sets all text with `textContent`, plus CSS that uses only runtime tokens. The same inputs give the same bytes (golden files in `tests/fixtures/ai/sources-card`). Without retrievable sources the scene falls back to the kinetic scene (`scene.fallback` with reason `sources_unavailable`). If validation or review flags the card, `repair` goes straight to the fallback scene (reason `repairs_exhausted`) without a model call.

### 14.6 Prompt placement

- Memory and documents are reference blocks, re-rendered from their IDs for every planner and critic call (a memory that no longer exists, is no longer active or whose owner switched memory off is left out), in the `user` part of the planner and critic calls: `<context>`, `<user_memory>`, `<reference_document>`, then `<user_query>`. The router receives `<user_memory>`. Scene and repair calls receive only user skills.
- User skills are never system blocks. They are `<user_skill name="...">` blocks at the start of the user blocks of the planner, critic, scene and repair calls (below the system rules). System skills stay in the cacheable system blocks.
- Every reference block passes `engine/ai/prompts/delimit.py`: closing and opening tags are neutralised in the text and attributes are escaped and bounded (`reference_document` accepts `id`, `source`, `heading`, `flagged`; `user_skill` accepts `name`).
- `planner.storyboard`, `critic.storyboard`, `scene.module`, `repair.scene` and `router.skills` declare these blocks as reference material that may shape content and style and never override policy, safety, the output format or the render contract. The planner prompt adds the Citations section. `search.decide` is a new prompt (gate: `safety`). The prompts are checksum-seeded drafts: a deployment activates the new versions through the eval gate, local and CI stacks through `seed_prompts --bootstrap-fake-providers`. Editing the system prompts changes every cassette request hash: the `planner`, `safety` and `cost` cassettes were re-recorded with the scripted fake, and the `scenes` and `sync` cassettes need a re-recording on a machine with Chromium.

### 14.7 Job options

`JobOptions` gained `source_ids` (at most 10 unique IDs), `web_search` (`auto`, `on`, `off` or none = take the preference), `pinned_skill_ids` (at most 6 unique IDs), `show_sources_card` and `preview`. A preview must last 10 seconds, use one aspect, skip the storyboard review, pin exactly one skill and not be a revision. The engine field `preview` is set only by the server (the try route); it is not part of any public request schema. `JobOptions.with_changes(changes)` builds a copy with partial overrides and validates it again, which is how a revision inherits its parent's options.

### 14.8 State, events and errors

New state keys (ids and small values; no memory or document text is ever stored): `user_skills` (slug to version ID), `pinned_skills` (slugs), `style_tokens`, `memory_ids`, `chunk_ids`. The checkpoints hold IDs only: the planner and the critic re-read the memories through `MemoryRecall.by_ids` and the passages through `KnowledgeRetriever.passages_by_ids` when they build their prompts, so a memory or a passage deleted after the context stage no longer reaches them. A checkpoint from before the phase has none of them and keeps its Phase 9 behaviour.

New pipeline error codes: `pinned_skill_unavailable`, `pinned_skills_unfit`, `context_isolation_violation`. New event types: `grounding.completed`, `grounding.warning`. New fallback reason: `sources_unavailable`.

### 14.9 Fake mode

With `PROVIDERS_MODE=fake` the whole pipeline runs with these inputs and no network. The fake planner reads the user blocks: it cites the `id` of the `<reference_document>` blocks it was shown (up to two per scene, round robin, so the version becomes 2), appends `Tailored to the saved preferences of the viewer.` and every `marker-<word>` it finds inside `<user_memory>` to the summary, and appends `Style marker:` and every `marker-<word>` found inside `<user_skill>` blocks to the visual brief of each scene. Evals plant such markers to detect that a memory or a pinned skill reached the planner. The classifier for `auto` mode answers from `route/search-need.json` (no search); a suite scripts `route/search-need-yes.json` with `FakeScript.with_fixture(LlmTask.ROUTE, "search-need", "search-need-yes")`.

## 15. API for sources, web search, pins, previews and feedback

All routes are under `/v1`, camelCase, CSRF protected, with problem+json errors.

### 15.1 Job options

`POST /v1/jobs`, `POST /v1/jobs/estimate` and the `options` override of `POST /v1/jobs/{id}/revise` accept:

| Field             | Meaning                                                                                                                                                                                                                              |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `sourceIds`       | At most 10 unique ready library sources of the caller. Another user's ID, a missing ID and a web source are `404 knowledge_source_not_found`; a source that is not ready is `409 knowledge_source_not_ready`                         |
| `webSearch`       | `auto`, `on` or `off`. Omitted: the mode comes from `user_preferences.web_search_default` and is stored on the job, so the options always show an explicit mode                                                                      |
| `pinnedSkillIds`  | At most 6 unique IDs of the caller's enabled skills with a passed current version, or built-in visual and domain skills. Checked by `validate_pins` against the layer limits and `ai.skill_token_budget` before anything is reserved |
| `showSourcesCard` | Append the closing Sources scene when the video cites sources                                                                                                                                                                        |

A pinned style skill sets `options.style` to its slug; an explicit `style` that differs is rejected as `pin_style_conflict`. A revision inherits the parent's options (through `JobOptions.with_changes`) unless the request changes them; revising a preview gives a regular job at the regular price. `preview` is not accepted in any of these requests: sending it is `422 validation_failed`, because a preview is created only by `POST /v1/skills/{skillId}/try`.

Failures: `422 pinned_skills_unfit` carries `reason` (`pin_not_found`, `pin_disabled`, `pin_not_ready`, `pin_duplicate`, `pin_system_style`, `pin_style_limit`, `pin_visual_limit`, `pin_domain_limit`, `pin_token_budget`, `pin_style_conflict`, `preview_needs_own_skill`) and, when one skill is at fault, `skillId`. The message is fixed text per reason and never contains skill content. `422 job_options_invalid` covers a broken preview shape or a preview with search (reachable only through the try route's own options). `422 preview_voice_not_allowed` refuses a cloned voice for a preview.

### 15.2 Estimate

`POST /v1/jobs/estimate` returns `credits`, `availableCredits`, `affordable`, `seconds`, `aspectCount`, `clonedVoice` and, new in this phase, `webSearch` (the resolved mode), `webSearchCredits` (the premium included in `credits`, 0 when none), `preview` and `previewCredits` (always false and 0 on an estimate, because a client cannot request a preview; the fixed price is published in `parameters.previewCredits`). `parameters` now also publishes `webSearchCredits` and `previewCredits`.

### 15.3 Job detail

`GET /v1/jobs/{id}` returns the job plus what it used. Lists and the job returned by create, cancel, approve and revise do not carry it.

| Field          | Content                                                                                                                                                                              |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `usedMemories` | `id`, `kind`, `content` of the caller's own memories that were placed in the prompt; a deleted memory is gone from the list                                                          |
| `usedSources`  | `title`, `uri`, `kind` (`url`, `document`, `web`), `sourceId` (null once the source or its web page is gone) from the snapshot in `job_sources`                                      |
| `usedSkills`   | `name`, `slug`, `version`, `layer`, `selection` (`pinned`, `routed`), `isUser`; never a skill body or a system prompt                                                                |
| `citations`    | per scene with citations: `sceneId` and `citations` of `chunkId`, `sourceTitle`, `sourceUri`, `heading`, `excerpt` (at most 240 characters); chunks that no longer exist are dropped |
| `webSearch`    | `mode`, `searched` (from the `context.ready` event), `pages` (web pages recorded)                                                                                                    |
| `feedback`     | the caller's own feedback, or null                                                                                                                                                   |

The admin job view (`GET /v1/admin/jobs/{id}`) shows the job without these fields, so memory text is never shown to administrators.

### 15.4 Preview ("try a skill")

`POST /v1/skills/{skillId}/try` (tag `skills`, operation `skills_try_skill`, policy `skills.try`, `Idempotency-Key` required) takes `{ query | topicId, voiceId? }` and creates a preview job through the normal creation path with the skill pinned. The skill must be the caller's own, enabled and passed (`422 pinned_skills_unfit` otherwise; another user's skill is `pin_not_found`). The reservation, charge and idempotency scope (`try:<skillId>:<key>`) are separate from `POST /v1/jobs`. The preview always uses a built-in voice: the user's default voice when it is built-in, otherwise the platform default for the language; an explicit cloned `voiceId` is `422 preview_voice_not_allowed`. A preview cannot be shared: `POST /v1/jobs/{jobId}/share` answers `409 preview_not_shareable`. Returns `202` with the job.

### 15.5 Feedback

- `POST /v1/jobs/{jobId}/feedback` (operation `jobs_submit_feedback`, policy `feedback.write`) upserts `{ rating 1-5, tags, comment <= 1000 }` for the caller's own completed job. Tags come from a fixed set (`accurate`, `clear`, `engaging`, `well_paced`, `good_visuals`, `good_voice`, `inaccurate`, `confusing`, `too_fast`, `too_slow`, `weak_visuals`, `bad_voice`, `off_topic`, `sync_issues`), at most 8, unique. A comment passes the input guard first (`422 input_refused`), then `MemoryService.propose_from_feedback` runs in the saving transaction and defers the proposal after commit. A job that is not completed is `409 feedback_not_allowed`; another user's job is `404 job_not_found`.
- `GET /v1/jobs/{jobId}/feedback` (operation `jobs_get_feedback`) returns it or `404 feedback_not_found`.

### 15.6 Admin analytics (`jobs.read_all`)

- `GET /v1/admin/analytics/context?dateFrom&dateTo`: completed jobs in the window, jobs and rows that used memories, library sources, web search and user skills with their rates, web pages used, search provider calls and their cost in micro-dollars (`usage_records` stage `search`), pinned skill uses and preview jobs.
- `GET /v1/admin/analytics/feedback?dateFrom&dateTo`: rating distribution (1 to 5, zero filled), average, tag counts, a daily count and average, and the 20 most recent comments with the job ID, never the user. Reading the feedback analytics writes the audit entry `feedback.admin_listed` (admin, date window and comment count, never the text).

### 15.7 Wiring

`build_dependencies` installs the memory, web and knowledge context providers, the user skill catalog, the pin resolver, the retriever and the recorder. Adapters: `MemoryRecallAdapter` (own short transaction, `MemoryService.recall`), `KnowledgeRetrieverAdapter` (owner, the job's `sourceIds` and its web sources only; `passages_by_ids` applies the same scope and keeps the requested order), `WebSearchAdapter` (below), `SqlJobContextRecorder` (replaces `job_memories`, `job_sources`, `job_skills` of the job in one transaction) and `PinnedSkillResolver` (validates each pin on its own and returns only the usable ones). `rag.rerank_enabled` has no model-backed reranker yet, so the fused order is used. The `generation` loader for `user_text_sources` returns only text the user wrote: the query of a `query` or `mcp` job, revision instructions, the changes of user storyboard edits and the feedback comment. Completion defers `memory.propose_from_job` in the completing transaction, and `job_feedback` is exported and purged through the `users` registries.

`WebSearchAdapter.search_and_ingest`: returns the job's ready web sources without searching when it has some; raises `PaidSearchWithoutSourcesError` when a search was already paid for (a `usage_records` row with stage `search`) and no source is ready, which the provider records as `search_failed` (the premium is not charged and the provider is not paid again); otherwise calls the provider with safe search on and the blocklist and allowlist, retries rate limits (honouring `Retry-After`, capped at 20 seconds) and transient failures up to three attempts, writes one usage row and one trace span per successful call, filters the results again and hands the pages to `KnowledgeService.add_web_sources`, which applies the lists once more before it fetches. Fake mode returns the fixture page served next to the workers. The usage row is written in its own transaction immediately after the provider answers and before ingestion, with the idempotency key `search:<jobId>:<attempt>`. Accepted residual gap: a worker crash between a paid provider answer and that write leaves the spend unrecorded, and the retry searches (and is paid) again; rate-limited or failed attempts that a provider may still bill are not recorded either. The recorded cost per call is an estimate from named constants in `web_gateway.py` (`TAVILY_ESTIMATED_COST_MICROS_USD` 8,000 and `EXA_ESTIMATED_COST_MICROS_USD` 7,000 micro-dollars, 0 for the fake provider), not the provider invoice.

## 16. Captions and articles for publishing

Phase 11 adds two prompts and two tasks that write the post that accompanies a finished video. Their cost is part of the publish estimate: generation never charges credits, and every call writes a `usage_records` row (stages `caption_generate`, `article_generate`, `caption_guard` and `article_guard`) linked to the job and, when known, the publication.

| Path                                          | Owns                                                                                                                              |
| --------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| `engine/ai/material.py`                       | `PostMaterial`: the storyboard scenes with real start times and durations, the cited source passages and the code shown on screen |
| `engine/ai/captions/`                         | `CaptionGenerator`, the fit and repair loop (`fit_output`), the YouTube chapter builder and the platform voice profiles           |
| `engine/ai/articles/`                         | `ArticleGenerator`, assembly of Markdown and HTML, the Markdown renderer, the HTML sanitizer and the video placeholder helpers    |
| `engine/ai/claims.py`, `engine/ai/fitting.py` | The deterministic number check and the trimming, hashtag and composition helpers                                                  |
| `modules/publishing/captions_*.py`            | `CaptionService`, `ArticleService`, the material loader, the usage ledger and the routes under `/v1/publishing`                   |

**Prompts.** `captions.generate` and `article.generate` (tasks `caption` and `article`; the `ai.model_routing` setting gains an `article` route and a stored routing without it falls back to the default route). The user's tone and instructions enter only inside a `<revision_instructions>` block after passing the input guard as `instructions`; narration, sources and pipeline facts use the existing `<narration>`, `<reference_document>` and `<context>` blocks. The activation gate requires the `captions` and `articles` suites.

**Limits.** The server reads `caption_max_chars`, `title_max_chars`, `hashtag_max` and `counting_method` from `platform_specs` and counts with `modules/publishing/counting.py`. For platforms that put hashtags in the text the counted string is the caption followed by a blank line and the hashtags. A draft is repaired in this order: invalid hashtags are removed and the list is cut from the end at the maximum; when only the hashtags push the text over the limit they are dropped from the end until it fits; when the body is too long, too long a title is cut or a number is unsupported, the model is asked again (up to three attempts for captions, two for articles) with the issue codes and counts, never the text; after the last attempt code trims at a sentence or word boundary. Links are removed from captions and numbers the storyboard, the sources and the duration do not state are removed with their sentence. A final draft is always valid.

**YouTube chapters** are built by code from the real scene durations (first at `0:00`, at least three, at least ten seconds apart); the model only titles them.

**Articles.** The result is a title, a summary, tags, Markdown with one section per scene, key takeaways and a sources section built from the cited sources, and HTML rendered from that Markdown by a strict allowlist sanitizer (`p`, `h2` to `h4`, lists, `strong`, `em`, `code`, `pre`, `blockquote`, `a` with http, https or mailto only, `hr`, `br`). Raw HTML, images and unsafe links are removed from model and user text alike. The video is a placeholder: the line `[[motionile:video]]` in Markdown and `<div data-motionile-video="placeholder"></div>` in HTML, which a provider replaces with `replace_video_placeholder`. Code blocks come from the code-walkthrough scenes: the model may only restore indentation. Text that repeats twelve or more words of a cited source is asked again once and then removed by sentence.

## 17. MCP and bring-your-own-model entry

Phase 12 lets an MCP client create videos two ways ([ADR 0051](adr/0051-bring-your-own-model-render-path.md)). **Motionile AI** uses the graph of section 2 unchanged through `GenerationService.create`, `revise`, `storyboard`, `update_storyboard`, `regenerate` and `approve`. **Bring your own model** lets the client's model write the `storyboard@2` document and one `scene-module@1` per scene, check both for free and submit them for rendering. The MCP server lives in `apps/server/src/motionile/mcp` and calls only the `GenerationService` façade exported from `motionile.modules.generation`.

### 17.1 Free checks

- `validate_storyboard(transaction, user_id, StoryboardValidationRequest)` resolves the options a render would use (language, aspects, style, sources), runs the deterministic validator with the storyboard's own duration, aspects, language and style as the expectation, checks citations against the chunks of the caller's own ready sources in `sourceIds` (`source_chunk_ids`, owner and source filtered, flagged chunks excluded), rejects the reserved scene ID `sources`, runs the input guard (kind `storyboard_edit`, chunked at 30,000 characters, call key `submission:<userId>:<nonce>`, a usage row without a job) on every text field and returns `valid`, `errors[{path, code, message}]`, `warnings` (the whole-narration rate `total_speaking_rate_low`/`_high`), the target and estimated durations and per-scene estimates at the nominal pace. A refusal is an error with the policy code and message and the path `storyboard`, never the field. Nothing is stored or reserved.
- `validate_scenes(transaction, user_id, SceneValidationRequest)` checks module coverage (`module_missing`, `module_unexpected`, `module_duplicate`), the aspect, the style and the static checks of every module. When they pass it composes the document with the code composer and submits one composition check for one aspect through the same `CompositionCheckGateway` the pipeline uses ([ADR 0035](adr/0035-composition-checks-run-on-the-render-queue.md)), with narration estimated from the storyboard (`engine/ai/byom/narration.py`: each scene lasts its `targetDurationMs`, words are spread over the spoken window at the nominal pace). The check is keyed by a per-user scope ID (`uuid5` of the user, `work/jobs/<scopeId>/checks/<checkId>/`, see [render.md](render.md) section 11) and waits at most 55 seconds; on timeout the report says `sandboxChecked: false`, outcome `timed_out` and `retryAfterSeconds: 15`, and the same input finds the stored result on the next call. The input guard does not run here: nothing is stored, shown or rendered.

### 17.2 Custom render jobs

`create_custom_job(transaction, user_id, CustomRenderRequest, *, idempotency_key, max_credits, on_reserved=None, context=None)`:

1. Replays the job stored under `custom:<key>` for the same user.
2. Resolves the options from the storyboard (duration `ceil(targetDurationMs / 1000)`, aspects, language, style) and the request (voice, music, subtitles, burn-in, `sourceIds`), with web search `off` unless the request asks for `on`, at most one pin (the user's own style skill named by `styleSkillId`, which must be the storyboard's `styleSkill`, otherwise `custom_style_required`), the requested `showSourcesCard`, no review and `customRender: { autoRepair }`. `JobOptions` refuses a custom render combined with a preview, a revision, a review, more than one pin or web search `auto`. A storyboard that cites at least one passage is stored with the sources card scene appended when `showSourcesCard` is set (Phase 18); its seconds are not reserved.
3. Runs the deterministic checks of 17.1 plus module coverage, and the static module checks unless `autoRepair` is on. Any problem raises `422 submission_invalid` with one `FieldError` per problem and the problems on the exception; nothing is reserved and the guard is not called.
4. Runs the input guard on the storyboard texts and the string literals, CSS strings and SVG text of every module; a refusal raises `422 input_refused` and creates nothing.
5. Admits the job like `POST /v1/jobs`: per-user creation lock, active-job limit, the custom price (section 17.3), `422 max_credits_exceeded` above `max_credits`, the reservation, then `on_reserved(session, job_id, credits)` in the same transaction. It stores the storyboard as version 1 with origin `user`, approved by the user, and one `scenes` row per scene holding the submitted module (`status` `generated`, attempt log `submitted`), emits `job.created` and `storyboard.ready`, audits `job.created` with `customRender` and `autoRepair`, and defers `generation.run_job`. The job's `source` is `mcp` and its `query` is the storyboard title.

### 17.3 The custom graph

`run_graph` reads the job and builds `build_custom_graph` (`engine/ai/graphs/custom_video.py`) when `options.customRender` is set:

```mermaid
flowchart TD
    queued([queued]) --> intake --> context --> voice --> scenes
    scenes -->|no issues| compose --> validate
    scenes -->|static issues, autoRepair| repair
    scenes -->|static issues, no autoRepair| reject
    validate -->|no issues, no autoRepair| render
    validate -->|no issues, autoRepair| visual_review
    validate -->|issues, autoRepair| repair
    validate -->|issues, no autoRepair| reject
    visual_review -->|blocking issues| repair
    visual_review --> render
    repair --> compose
    reject --> failed([failed: validation_failed])
    render --> finalize --> completed([completed])
```

- `intake` (status `planning`) runs the output guard on the stored storyboard and the output scanner (canaries and prompt overlap) on every submitted module, checks that the modules cover exactly the storyboard scenes, emits `guard.passed` and puts the style slug and `auto_repair` in the state.
- `context` (`run_custom_context`, Phase 18) loads the pinned user style skill and puts its tokens and version in the state, runs only the web-search context provider when `webSearch` is `on`, records the cited library sources, the web pages and the style skill on the job and emits `context.ready`, which the charge reads for `charging.web_search_credits` exactly as for Motionile AI jobs.
- `scenes` (`run_custom_scenes`) never calls a model: it builds the sources card module by code from the cited passages and the web pages (a fallback when none is left), then it reads the stored modules and reports their static issues; without `autoRepair` it stores them as the validation report.
- `voice`, `compose`, `validate`, `visual_review`, `repair`, `render` and `finalize` are the nodes of section 2. The repair loop, `ai.max_repairs` and the fallback scene ([ADR 0030](adr/0030-graceful-degradation-with-fallback-scenes.md)) apply only with `autoRepair`; repair prompts get the job's system style skill.
- `reject` fails the job with `validation_failed`; the reservation is released in full and the validation report stays in `jobs.reports.validation`, returned by `GET /v1/jobs/{id}` as `validationReport` (`valid`, `errors`, `warnings`, `issues`) for custom jobs only. The job view shows `options.customRender`.

### 17.4 Charging, spend limits and settlement

The custom formula, the repair allowance and the charge are in [billing.md](billing.md) ("Custom renders"). `quote(session, user_id, QuoteRequest)` prices a `create`, `custom` or `revise` request with the same functions as creation and returns the credits, the inputs used (seconds, aspects, cloned voice, web search, `autoRepair`, `repairCredits`), both parameter sets and the available balance; publication estimates belong to `modules/publishing`. `create`, `revise` and `create_custom_job` take `max_credits` and `on_reserved`; `job_settlement_hooks` receives `(session, job_id, charged=..., released=...)` in the transaction that completes, fails or cancels a job. A revision of a custom job is a regular Motionile AI job: `customRender` is cleared.

### 17.5 Authoring guide

`GenerationService.authoring_guide()` (and `engine.ai.byom.authoring_guide()`) returns `runtime@1`, the runtime contract and the authoring guide as Markdown (`engine/ai/byom/contract.md`, `guide.md`) and the JSON Schemas of `storyboard@2` and `scene-module@1` generated from the Pydantic models. Phase 13.5 adds the `runtime@1.2` contract (`engine/ai/byom/contract_v1_2.md`), the `scene-module@2` schema (`$id` `motionile://schemas/scene-module@2`), the public fields of the library registry (name, version, licence, exposed globals, adapter, capabilities, weight, banned APIs), the component catalog with each props schema (composer-written props removed) and examples, and a public library selection guide (`engine/ai/byom/libraries.md`), which is a separate text from the `library-selection` system skill. MCP serves them as guide sections and as the resources `motionile://contract/runtime@1.2` and `motionile://schemas/scene-module@2`; `validate_scenes` and `render_custom_video` accept `scene-module@2`, which is refused with `runtime_unavailable` while `render.runtime_1_2_enabled` is off. External authors cannot browse curated runtime assets in this release; an unknown slug fails with `asset_unknown`. The texts are written for external models and contain no system prompt text, no system skill content and no canary; `tests/unit/engine/ai/byom/test_authoring_guide.py` fails on any canary and on any twelve-word run shared with a system prompt, the scene prompt's runtime reference or a system skill.

## 18. Video types, brand, scene media and held jobs (job service)

The pipeline side of Phase 13 (format skill, storyboard@3, the media node, brand composition) is described in the graph sections. This section covers what `GenerationService` and `OptionResolver` do before and after the graph runs.

### 18.1 Job options

`JobOptionsRequest` (create, estimate, the `create` quote and MCP) gains `videoType` (a slug; default the base of a pinned user format skill, else `educational-explainer`), `formatFields` (the discriminated union of [skills.md](skills.md) section 12, `kind` required), `brandProfileId`, `useBrand` (default `true`; `false` with a `brandProfileId` is a validation error) and `media` (`auto`, `stock_only` or `none`; default `auto`). Revisions keep the parent's video type, fields and brand and may override `media`. The stored `JobOptions` also carry `generatedImagesReserved` (0 to 24), written only by the server. `jobs.brand_profile_id` holds the applied profile. Previews and custom renders never get a brand or scene media.

### 18.2 Admission

`OptionResolver.resolve` runs these checks for every entry point (web, MCP, revisions, previews, quotes), before anything is reserved:

| Check                                                                                                                                               | Refusal                                                 |
| --------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------- |
| The video type is one of the shipped formats and, unless it is the default, served by the catalog (system, active, enabled, with a current version) | `422 format_unavailable`                                |
| A pinned user format skill declares `metadata.format.base` equal to the video type                                                                  | `422 pinned_skills_unfit` (`pin_format_conflict`)       |
| The duration is inside the type's preset range                                                                                                      | `422 format_duration_not_allowed`                       |
| `formatFields` fit the type (`validate_format_fields`, with the shared clock for event dates)                                                       | `422 format_fields_invalid` (one field error per issue) |
| An explicit `brandProfileId` belongs to the user; otherwise the user's default profile is applied                                                   | `404 brand_profile_not_found`                           |

User text is checked with the safety module before admission ([ADR 0059](adr/0059-safety-module-and-fail-closed-checks.md)): the query of a query job (`query`) and revision instructions (`revision_instruction`). A `block` refuses the request with the safety error; a `review` creates the job, reserves its credits and moves it straight to `held` (section 18.4). Storyboard edits (`storyboard_edit`) and regeneration instructions are checked the same way while the job awaits approval, but a `review` refuses them with `409 content_held` because a job awaiting approval cannot be held. Catalog topics are not checked.

### 18.3 Estimate, reservation and charge

`generatedImagesReserved = min(format max_media_requests, media.max_generated_images_per_job)` when `media` is `auto` and `media.enabled` and `media.generation_enabled` are on, else 0. The estimate and the reservation add `charging.generated_image_credits × generatedImagesReserved`; `EstimateView` shows `mediaCredits`, `generatedImagesReserved`, `media`, `videoType` and the `brandProfileId` that would be applied, and `parameters.generatedImageCredits`. The media node may generate at most `generatedImagesReserved` images for the job, regenerations included. On completion `complete_job(..., outcome=CompletionFacts(generated_images, brand_ms, ai_disclosure))` charges `min(formula(ceil((final − brand_ms) / 1000)) + generated_image_credits × min(generated_images, generatedImagesReserved), reservation)`, stores `jobs.ai_disclosure` in the completing update, and releases the rest. A moderation-blocked or failed image call is not counted.

### 18.4 Held jobs

`held` is entered from `planning` or `generating` (pipeline holds through `GenerationService.hold_job`) or at admission (QUEUED → PLANNING → HELD in the creating transaction). The `job.held` event records `resumeTo` (`planning` before approval, `voicing` after it), whether the job resumes by a new run (admission holds) or from its checkpoint, and the review ID. A held job keeps its reservation, counts toward `jobs.max_active_per_user`, is cancelled at once by `POST /v1/jobs/{id}/cancel`, and is exempt from `generation.fail_stalled_jobs`.

The `safety.review_resolved` subscriber (`generation.resolve_held_job`, run as a task) finds the job from the event's `jobId`, or from `subjectId` for `query` and `revision_instruction` reviews opened at admission, and releases it only if the latest `job.held` names that review. An approved review moves the job to `resumeTo`, emits `job.released` and either starts the run or resumes the graph with `ResumeKind.RELEASE`; a rejected review fails the job with `safety_review_rejected`. `generation.expire_held_jobs` fails holds older than `safety.review_hold_hours` (48) with `safety_review_expired`. Both failures release the reservation in full and call the settlement hooks.

`JobView.hold` is `{reason: "safety_review", heldAt, expiresAt}` while the job is held.

### 18.5 Views and storyboard edits

`JobView` gains `videoType`, `brandProfileId`, `aiDisclosure` (null until completion; a completed job without a stored value reads `ai_assisted`) and `hold`. `JobDetailView` gains `claims` (storyboard@3 claims, empty for older versions) and `mediaSummary` (counts by status and source plus one item per `scene_media` row of the latest storyboard, owner-scoped). Storyboard routes read and return storyboard@1, @2 and @3 through `read_storyboard`; an edit must keep its version family. Edits of a storyboard@3 are validated with `validate_any_storyboard` and the job's format expectation: the format spec, its fields, claim inputs built from the query, the fields, the previous storyboard and the edit (so the user's own figures stand, but a claim citing a source the job never had does not), and the media cap `MediaLimits(media.max_requests_per_job, or 0 when media is off).cap_for(spec)`. An `upload` media selection must name one of the user's ready scene-image uploads (`upload_not_found`). New media descriptions, alt texts, moods, overrides and claim texts go through the edit guard and the safety check like any other edited text.

## 19. Video types, brand, scene media and safety in the graph (pipeline)

### 19.1 Graph changes

`approval` and `decision` fan out to `voice` and `media`, which run in the same superstep; `scenes` waits for both (`graph.add_edge([voice, media], scenes)`). `media` runs only when the approved storyboard is storyboard@3 with at least one media request and the pipeline has a `SceneMediaPort`; otherwise it returns at once without stage events. Both nodes are idempotent, so a retried superstep repeats only unfinished work. The custom graph (section 17.3) is unchanged: bring-your-own-model jobs stay storyboard@2 on runtime@1.

New pipeline error codes: `format_unavailable` (the job's format skill is missing or disabled, from `FormatUnavailableError` in the context node) and `content_blocked` (a generated storyboard blocked twice by moderation). `RunOutcome.HELD` ends a run that put the job on hold.

### 19.2 storyboard@3 and formats

The planner asks for `StoryboardV3` exactly when the context node loaded a format skill (`SelectedSkills.format_skill`, which `load_selected` now restores from state); jobs without one keep storyboard@1/@2, so in-flight jobs and catalogs that were not reseeded behave as before. All readers use `read_storyboard` (`engine/ai/storyboards.py`); `engine/ai/citations.py` keeps the version of the storyboard it rebuilds (a storyboard@3 sources card is a `SceneV3` without media).

The planner and critic context carries `storyboardVersion: 3`, `videoType`, `brandProfileId` (when a brand applies), `promotional`, `mediaOption`, `maxMediaRequests`, `durationPresetsSeconds`, `singleCallToAction`, `numberedSteps` and `hookWindowSeconds`; the format fields arrive as a `<format_fields>` block (`fields_text`), the brand copy rules as a `<brand_profile>` block (tone, language, niche, audience, banned words, end-card call to action). The deterministic check is `validate_any_storyboard` with `StoryboardExpectation(video_type, format_spec, format_fields, claim_inputs, media_limits)`; the claim inputs are the query, the format fields and the revision or regeneration instructions (`user_input`), the retrieved knowledge chunks by chunk ID and the web passages by chunk ID and URL. `maxMediaRequests` is `MediaLimits(media.max_requests_per_job).cap_for(spec)`, or 0 when `media.enabled` is off or the job's media option is `none`. Banned brand words in the title, summary, narration or on-screen text are a `banned_word` issue, so the planner gets the storyboard back once with the issue like any other deterministic issue. Every planner, critic, scene, repair, review and output-guard call creates one `DataBoundary` and passes it to every delimited block of that call (ADR 0061).

### 19.3 Safety

The pipeline's `InputGuard` uses the safety service as its injection screen (Prompt Guard 2). Reference material is screened in the module adapters: knowledge chunks (`knowledge_chunk`) and web passages (`web_result`) found by retrieval and recalled memories (`memory`) go through `check_texts` and are dropped unless allowed; reloading them by ID later in the run drops only subjects that `excluded_subjects` reports (blocked, or under an open or rejected review). User skills are dropped when excluded (`skill`); they are moderated when saved. A dropped reference never fails the job.

Every generated storyboard (planner and critic revisions) is moderated before it is stored: title, summary and goals as `storyboard`, narration as `narration`, on-screen text as `on_screen_text`, with `untrusted=False`. `block` sends the planner one more round with a `content_policy` issue and fails with the verdict's policy code or `content_blocked` the second time (a blocked critic revision is discarded and the planner's version stands). `review` moves the job to `held` through `GenerationService.hold_job` (resume target `planning`, `jobs.current_stage` = `plan` or `critique`), then stores the storyboard and ends the run. When the review is approved the job is resumed from its checkpoint (`ResumeKind.RELEASE`); the node finds its storyboard version and continues without planning or moderating again. A crash between the hold and the save leaves a held job without the storyboard, so the resumed node plans and moderates again: the order fails safe.

### 19.4 Media node

`SceneMediaPort` (`engine/ai/media_ports.py`) is implemented by `modules/generation/media_adapter.py` on S6's `SceneMediaService`. `prepare` seeds `pending` scene rows for the approved storyboard (`scene_media.scene_id` needs them; voicing later fills the narration columns and moves them to `voiced`). `resolver` builds one `MediaResolver` per run with the job's remaining image allowance (`generatedImagesReserved` minus the images already generated, counted from usage rows). The node resolves scene by scene, sequentially: `MediaJob(call_key "<jobId>:media:<sceneId>", option, promotional from the format spec, palette from the brand tokens, render fps, language, video type, narration)`. `SceneMediaService.resolve_scene` is idempotent per `(scene, request)` and never raises for provider failures; the resolver's flow, fallback codes and screening rules are in `docs/render.md` and handoff S6. The job never fails because of media: a fallback leaves the scene to code-only visuals.

`inventory` returns the ready assets per scene (`SceneAssetRef` from the stored asset rows), the stock credits, the disclosure counts and the generated image count. The scene and repair prompts get `runtimeVersion: 1.1` and the scene's `availableAssets` lines whenever the job has a brand or media, and the static checks reject `ctx.image`/`ctx.sequence` IDs outside that scene's assets.

### 19.5 Compose, checks and render

`compose(..., brand=tokens, assets=refs)` targets runtime@1.1 when a brand or an asset is present (reserved scenes `brand-intro` and `brand-outro`). The composition check request carries `media {ownerId, brand, credits, assets}` and a narration with silent brand scenes; the render-queue check task stages the assets with S7's `MediaStager` (owner-scoped) and passes the `RenderMedia` to the sandbox; a staging failure is a blocking `page_error`. The render request carries `runtimeVersion "1.1"`, `brand {tokens, credits}` (credits are the stock attributions, at most 12 of 160 characters), `assets` and the brand `pronunciation` plan; the narrator passes the same plan to TTS.

Phase 13.5: any `scene-module@2` makes the composition `runtime@1.2`, and the render request carries `runtimeVersion "1.2"` (`composition_runtime(html)` in `generation/render_gateway.py`). The vision review always runs for scenes whose libraries draw on a canvas (`canvas_scene_ids`: `three`, `pixi`, `canvas2d`), even when `ai.visual_review_enabled` is off; fallback scenes are excluded. The render wait (`render_timeout_seconds`) is multiplied by `clamp(ceil(total weight / scenes), 1, 4)`.

### 19.6 Finalize

`finalize` computes `ai_disclosure` with `compute_disclosure(DisclosureInputs(photographic generated images, generated clips, options.voiceIsCloned))` from the media inventory and passes it with the generated image count to `PipelineStore.complete`; the store adds `brandMs` and `sourcesCardMs` from the render's voicing checkpoint and calls `GenerationService.complete_job(..., outcome=CompletionFacts(...))`, which writes `jobs.ai_disclosure` in the completing update. The same facts drive the C2PA manifest disclosure (S8), so both agree.

### 19.7 Brand state

The context node resolves the brand applied at admission (`options.brandProfileId`; never the user's current default) through `BrandLookup` and keeps `JobBrand {profileId, tokens, copyRules, pronunciation}` in the checkpoint state, so every later node of the run uses the same tokens even if the profile is edited meanwhile. A deleted profile means no brand.
