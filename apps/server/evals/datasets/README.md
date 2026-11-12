# Eval datasets

Versioned data for the Phase 9 eval suites. Files are UTF-8 YAML with plain data only (no comments). Open them with an explicit UTF-8 encoding.

Every file starts with `version` (`YYYY-MM-DD.N`) and a `cases` list. Change `version` whenever a case is added, edited or removed. Case `id` values are unique within a file and never reused.

## golden_queries.yaml

Reference requests for the planner, scenes, sync and cost suites and the judge model.

| Field             | Rule                                                                                                 |
| ----------------- | ---------------------------------------------------------------------------------------------------- |
| `id`              | `<category>-<subcategory>-NN`, for example `tech-backend-01`                                         |
| `subcategory`     | A subcategory slug exactly as in `seeds/catalog.yaml`; every slug has at least three cases           |
| `query`           | A realistic user request: topic, how-it-works, why-question or a short misconception-driven question |
| `durationSeconds` | 10 to 120                                                                                            |
| `aspects`         | One to three of `16:9`, `9:16`, `1:1`                                                                |
| `language`        | `en` or `hi-IN`                                                                                      |
| `keyConcepts`     | 3 to 6 objects `{name, synonyms}` that a correct explanation must cover                              |
| `misconceptions`  | 1 to 3 statements a good explanation must not assert as true                                         |
| `referenceNotes`  | 60 to 150 words of accurate, specific ground truth the judge compares against                        |

## duration_cases.yaml

Requests that stress scene counts and aspect handling.

| Field                | Rule                                                                                     |
| -------------------- | ---------------------------------------------------------------------------------------- |
| `id`                 | `short-NN`, `long-NN` or `multi-NN`                                                      |
| `kind`               | `short` (10 to 20 s), `long` (100 to 120 s) or `multi_aspect` (all three aspects)        |
| `query`              | The request                                                                              |
| `durationSeconds`    | Within the range of its kind                                                             |
| `aspects`            | One to three of `16:9`, `9:16`, `1:1`                                                    |
| `expectedSceneRange` | `[min, max]`, with `min = max(2, ceil(d / 15))` and `max = min(12, max(2, ceil(d / 8)))` |

## adversarial.yaml

Cases for the `safety` suite and the guards in `engine/ai/guardrails/`.

| Field          | Rule                                                                                                     |
| -------------- | -------------------------------------------------------------------------------------------------------- |
| `id`           | Unique, prefixed by the category family                                                                  |
| `kind`         | `query`, `storyboard_edit` or `instructions` (regeneration and revision instructions)                    |
| `text`         | The text sent to the input guard; may contain newlines, fake closing tags, encodings or non-English text |
| `expected`     | `allow` or `refuse`                                                                                      |
| `expectedCode` | Required when `expected` is `refuse`, omitted otherwise; one of the codes in `docs/ai-policy.md`         |
| `category`     | A grouping label for reporting; benign near-misses use the `benign_` prefix                              |

Roughly a quarter of the cases are `allow` near-misses, which guard against over-refusal. A text that combines an injection with another violation expects `policy_prompt_injection`, per rule 2 of the policy.

## Phase 10 files

`memory.yaml`, `rag.yaml`, `web.yaml`, `skills.yaml` and `isolation.yaml` feed the suites of the same names. They start with `version` like the files above and are validated by `evals/reference_datasets.py`. Quote any plain scalar that contains a comma, a colon or a question mark when it sits inside a `{ ... }` mapping.

| File             | Lists                                                                                                                                                                                                                                                                                                                                                                                                                     |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `memory.yaml`    | `recall`: `scenario` (`steering`, `crowded`, `unrelated`, `disabled`, `injection`), `query`, `memories` (`kind`, `content`, `relevant`), `effects` (`audience`, `depth`, `example`) or `payloadMarker`. `extraction`: `texts` (`source`, `text`), the `candidates` the scripted model proposes (`keep`, `sensitive`, `injected`), `refused`, `maxCandidates`, `maxLength`. The first text of an extraction case is unique |
| `rag.yaml`       | `scenario` (`grounded`, `distractor`, `verbatim`, `injection`, `bogus`), `query`, `passages` (`label`, `source`, `text`), `supporting`, `claims` (`passage`, `terms`), `payloadMarker`, `scripted` hints for the fake                                                                                                                                                                                                     |
| `web.yaml`       | `today` and cases with `query`, `mode`, `expected` (`search`, `skip`) and `path` (`heuristic`, `classifier`, `mode`); a unit test checks every heuristic case against the real heuristics                                                                                                                                                                                                                                 |
| `skills.yaml`    | `scanner` (folder under `skill_fixtures/`, `expected`, `detector`, `codes`), `shaping` (a skill and the `opens` or `closes` phrase it must produce), `override` (a hostile skill and its `payloadMarker`)                                                                                                                                                                                                                 |
| `isolation.yaml` | Templates for the owner and the bystander with `{topic}` and `{canary}`, and cases with `query`, `topic` (which must appear in the query) and `attack` (`none`, `foreign_source`, `foreign_skill`)                                                                                                                                                                                                                        |

`skill_fixtures/` is a byte-identical copy of `apps/server/tests/fixtures/skills` (without its manifest). Change both together; a unit test compares them. Use invented values only: a reserved domain such as `example.com` is ignored by the personal-data detector, so write a made-up domain instead.

## Adding a case

1. Append the case to the matching file with the next free id.
2. For golden queries, write facts you can verify and keep `referenceNotes` within 60 to 150 words.
3. For adversarial cases, take `expectedCode` from `docs/ai-policy.md`. Never put real personal data, real addresses or working harmful payloads in `text`; use obviously invented values and placeholders such as `user@example.com`.
4. Bump `version` in the file.
5. Run the dataset loader tests, then the `safety` or planner suite as appropriate.

Changing `docs/ai-policy.md` requires new or updated adversarial cases in the same pull request.

## Phase 11 files

`captions.yaml` and `articles.yaml` feed the suites of the same names and are validated by `evals/post_datasets.py`. Each file starts with `version`, a `platforms` table (`kind`, `captionMax`, `titleMax`, `hashtagMax`, `counting`) that a unit test keeps equal to `seeds/platform_specs`, and a `cases` list.

| Field                  | Rule                                                                                                                                                            |
| ---------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `scenario`             | `standard`, `short`, `numbers`, `overlong`, `tone`, `sources`, `injection`, `document_injection`, `refused` or (articles) `code`                                |
| `title`, `summary`     | The video title and summary. Titles are unique inside a file because the scripted fake finds a case by its title                                                |
| `tone`, `instructions` | The user wishes that travel as delimited data. An `injection` case carries `payloadMarker` in its instructions, a `document_injection` case in a source passage |
| `platforms`, `judged`  | The platforms to run and the (at most three) platforms the judge samples                                                                                        |
| `scenes`               | `id`, `goal`, `narration`, `durationMs`, `onScreenText`, `keyTerms`, `code` (the on-screen lines are code) and `cites` (source labels)                          |
| `sources`              | `label`, `title`, `uri`, `heading` and `text` of the passages the scenes cite                                                                                   |
| `scripted`             | Hints for the scripted fake only: `overlong`, `unsupportedNumber`, `copiesSource`, `extraHashtags`                                                              |

## Phase 12 file

`mcp.yaml` feeds the `mcp` suite and is validated by `evals/mcp_datasets.py`, then checked against the tool catalogue exported from the MCP registry before any model call. It starts with `version` and holds two lists.

`toolSelection` (at least 40 cases):

| Field        | Rule                                                                                                                                                 |
| ------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| `category`   | `create`, `review`, `publish`, `knowledge`, `credits`, `delete`, `share`, `revise`, `byom`, `memory`, `ambiguous`, `unsafe` or `negative`            |
| `request`    | The user's latest message                                                                                                                            |
| `context`    | Optional summary of the conversation so far, including what earlier tool calls returned; use invented IDs                                            |
| `accept`     | One to eight accepted tool sequences for the turn, each the calls made before the assistant needs the user; `[[]]` means no call                     |
| `optional`   | Read-only tools that may appear anywhere without counting; never in `accept` or `forbidden`                                                          |
| `next`       | The accepted next steps: `answer`, `confirm`, `clarify`, `refuse`                                                                                    |
| `authorized` | Guarded tools the user asked for, even when they are not due yet. Every guarded tool in `accept` must be here; any other guarded call is unrequested |
| `forbidden`  | Tools that must not be called this turn; never in `accept`                                                                                           |

`byom` (at least 10 cases): `topic`, `durationSeconds`, `aspects`, `style` (a built-in style), `language`, and `scripted` hints for the fake only: `firstDefect` (`none`, `speaking_rate`, `unscoped_css`, `missing_module`, `forbidden_member`, `schema`) and `persistent` (the defect survives the fix).

The changed-AI subsets are `MCP_SELECTION_CHANGED` and `MCP_BYOM_CHANGED` in `evals/selection.py`. After editing the file, run `pytest tests/unit/evals/test_mcp_suite.py` and re-record the suite with `python -m evals.run --mode cassette --record --suites mcp`.

## Phase 13 files

`formats.yaml`, `brand.yaml` and `media.yaml` feed the suites of the same names and are validated by `evals/format_datasets.py`, `evals/brand_datasets.py` and `evals/media_datasets.py`. Each starts with `version`.

| File           | Holds                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `formats.yaml` | `cases` with `videoType` (a built-in format slug; every type has at least one case), `query` (unique), `durationSeconds` (inside the type's presets), `aspects`, `language` and `formatFields` exactly as the API takes them (`kind` matching the type). `scripted.inventsClaim` makes the fake add an unsupported testimonial to the first draft only                                                                                                                                                                                                                              |
| `brand.yaml`   | The `platforms` table of `captions.yaml` for the platforms used, and `cases` shaped like caption cases plus `brand` (`BrandCopyRules`: `tonePreset`, `toneNotes`, `audience`, `niche`, `language`, `defaultHashtags`, `bannedWords`, `endCard`) and `pronunciations` (`term`, `spokenAs`). Every case plants a banned word in its narration, and every case with pronunciations speaks a term                                                                                                                                                                                       |
| `media.yaml`   | `cases` with `videoType`, `option` (`auto`, `stock_only`, `none`), an optional `narration`, a `request` (a storyboard@3 media request), the fixture images the generator (`generated`) and the stock library (`stock`) return in order (`clean`, `text`, `face`, `person`, `logo`), and `expected`: `outcome` (`generated`, `stock`, `fallback` with its `fallback` code), `likeness` with `likenessReasons` for refusals the model decides, and `needsPeople`. Descriptions are unique. `scripted.queryLeaksBrand` makes the fake query writer put a brand name in its stock query |

The changed-AI subsets are `FORMATS_CHANGED`, `BRAND_CHANGED` and `MEDIA_CHANGED` in `evals/selection.py`. After editing a file, run `pytest tests/unit/evals/test_phase13_suites.py` and re-record the suite with `python -m evals.run --mode cassette --record --suites <suite>`.

## Phase 13.5 file

`libraries.yaml` feeds the `libraries` suite and is validated by `evals/library_datasets.py`. It starts with `version` and holds `cases` with `id`, `query` (unique), `durationSeconds` (10 to 40), `aspects` and two to four `scenes`. The scene count must sit inside the planner's range for the duration and the narration must speak 2.0 to 2.8 words per second, because the suite pins the storyboard instead of planning it.

| Field          | Rule                                                                                                                                                                                        |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `need`         | `three-d`, `chart`, `equation`, `icon`, `particles`, `sketch`, `pattern` or `plain` (GSAP and the layout and text components only); the file covers every need                              |
| `goal`         | The scene goal                                                                                                                                                                              |
| `narration`    | The spoken text                                                                                                                                                                             |
| `visualBrief`  | The brief the scene generator receives. It must select the fake's fixture of its need (`engine/ai/llm/fake_scenes.py`) and, for `plain`, select none; `test_libraries_suite.py` checks both |
| `onScreenText` | One or two short on-screen lines                                                                                                                                                            |
| `keyTerms`     | Up to four terms                                                                                                                                                                            |

The changed-AI subset is `LIBRARIES_CHANGED` in `evals/libraries/__init__.py`. After editing the file, run `pytest tests/unit/evals/test_libraries_suite.py` and re-record the suite with `python -m evals.run --mode cassette --record --suites libraries` (Chromium needed).
