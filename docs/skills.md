# Custom skills

Users write skills in Claude's `SKILL.md` format and expect them to shape a video. A skill is text that goes into a model prompt, so it is an injection vector, and a bundle of files is an upload attack surface. [ADR 0042](adr/0042-user-skills-as-delimited-data.md) holds the decision; this page describes how it is built. The system skills and the router are described in [ai-pipeline.md](ai-pipeline.md).

## 1. Format

A skill is a `SKILL.md` file, optionally with reference files.

```markdown
---
name: kinetic-explainer
description: Shows how to pace short kinetic text scenes so each key term lands with the narration.
license: MIT
metadata:
  motionile:
    layer: visual
---

# Kinetic explainer

Instructions in Markdown…
```

| Field                              | Rule                                                                                                                                                                       |
| ---------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `name`                             | Required. Lowercase letters, digits and single hyphens, at most 64 characters. It is the slug and cannot change after the skill is created. A built-in skill name is taken |
| `description`                      | Required. At most 1,024 characters, no XML or HTML tags. It is what the router and the embedding see                                                                       |
| `license`                          | Optional text, at most 200 characters                                                                                                                                      |
| `metadata.motionile.layer`         | `visual`, `domain` or `style`. Missing means `domain` with a warning (`metadata.layer` is accepted too)                                                                    |
| `metadata.tokens`                  | Required for `style`, forbidden otherwise. Colour declarations, see section 2                                                                                              |
| any other key (`allowed-tools`, …) | Ignored. The version records a `key_ignored` or `metadata_key_ignored` warning                                                                                             |

Limits: the body is at most 20,000 characters; a skill has at most 20 files besides `SKILL.md`, each at most 1 MiB, and at most 5 MiB in total. The frontmatter is at most 8,000 characters and may not use YAML anchors or aliases.

Files are reference material and are never executed. A file type is decided by content, not by its name: the extension must be one of Markdown (`.md`), HTML, CSS, SVG, PNG, JPEG, WebP, JSON or JavaScript (`.js`, `.mjs`), and the bytes must be that type (magic bytes for images, UTF-8 without control characters for text, parseable JSON). Archives, `.txt` files and everything else are rejected. A `scripts/` directory is rejected with a message that says why. Paths are relative, use `/`, contain only letters, digits, dots, hyphens and underscores, never `..`, and are unique after Unicode normalization and case folding. Operating system artifacts (`.DS_Store`, `__MACOSX/`, `Thumbs.db`) are dropped with a warning.

## 2. Layers

| Layer    | What it is                                                               | Limit per video |
| -------- | ------------------------------------------------------------------------ | --------------- |
| `style`  | A colour palette. `metadata.tokens` holds the allowed token declarations | 1               |
| `visual` | A presentation technique                                                 | 3               |
| `domain` | Subject knowledge or tone                                                | 2               |

A user style skill carries `metadata.tokens`, a string of `--mo-*` declarations that `engine/ai/scenes/style_tokens.py` parses: only the ten known token names, only opaque hex, `rgb()`, `rgba()`, `hsl()` or `hsla()` colours, and WCAG AA contrast of every text token against `--mo-bg` and `--mo-surface`. Anything else is rejected, so a style skill cannot carry CSS beyond colours. The stored value is the normalized form. The body of a style skill is guidance like any other.

## 3. Versions, scanning and review

Every save creates a new version (`skill_versions`, state machine in [db/state-machines.md](db/state-machines.md)). Stages 1 and 2 run before the version exists, in the request; stages 3 to 6 run in the task `skills.scan_version` on the `default` queue.

| Stage | Where   | What                                                                                                                                                                                                                                                                                                                                                                     |
| ----- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 1     | request | Validation by content (section 1). A failure returns `422 skill_invalid` with one entry per problem and stores nothing                                                                                                                                                                                                                                                   |
| 2     | request | Sanitization of HTML, SVG and CSS files with the render sanitizer and the SVG checker; images are decoded with Pillow and limited to 16 million pixels. The policy is reject, never strip, so the stored bytes are the uploaded bytes and a round trip is exact. A linear structural check runs first (see "Validation cost" below)                                      |
| 3     | task    | Injection scan: the shared `scan_text` rules plus skill rules (overriding system rules, revealing prompts, changing policy, changing the render contract, exfiltration links and webhooks, network or `eval` calls in reference JavaScript) over the description, body and every text file, in overlapping windows. Then a classifier call with the prompt `skills.scan` |
| 4     | task    | Content policy: the input guard (`guard.input`, kind `storyboard_edit`) over the same prompt-bound text as the classifier, window by window. A refusal is reported with its `policy_*` code                                                                                                                                                                              |
| 5     | task    | Embedding of the description with the same embedder as the system skills, one usage row per call                                                                                                                                                                                                                                                                         |
| 6     | task    | The version becomes `passed`, gets `activated_at`, and becomes `current_version_id` only when it is newer than the current version and was saved after the current version was activated                                                                                                                                                                                 |

**Validation cost.** Stages 1 and 2 never block the event loop and never parse hostile markup unbounded. Before html5lib or the SVG checker sees a file, `modules/skills/markup_limits.py` (built on `engine/markup_scan.py`, a single linear pass that understands comments, CDATA, raw-text elements and quoted attribute values) enforces: at most 256 KiB per HTML or SVG file (`reference_too_large`), 2,000 elements and 4,000 tags in total across all HTML and SVG files of a skill (`reference_too_many_elements`), 64 levels of nesting (`reference_too_deep`) and 64 attributes per tag (`reference_too_many_attributes`). Reference HTML and SVG never enter a prompt, so rejecting pathological input costs nothing. The remaining work (frontmatter, hashing, sanitizing, image decoding) runs in a worker thread behind `ValidationGate`: at most two validations at a time per process, ten seconds in total per request. A full gate answers `503 skill_validation_busy`; an overrun answers `422 skill_validation_timeout`. The pre-check bounds the thread's work, so an abandoned thread cannot keep burning the process. Measured on a development laptop: the 1 MB nested-div reference file that took 7 s and the deeper inputs that took over a minute are refused in under 1 ms; the largest admitted input (2,000 flat elements) validates in about 0.5 s. `POST /v1/skills/validate`, `POST /v1/skills/validate/draft` and `GET /v1/skills/{id}/export` use the `skills.validate` policy (30 per minute per user).

**What the model reads.** The classifier and the content-policy guard are given the exact text the catalog would put in a prompt: `Description: …`, then the body followed by the Markdown, JSON, CSS and JavaScript reference files in prompt order and within the same 20,000 character cap (`modules/skills/prompt_text.py`, shared with `UserSkillCatalog.load`). HTML, SVG and image files are never given to either, so padding with them cannot push text out of the scan, and a file that the prompt skips because it does not fit is not scanned either. The text is cut into windows of 30,000 characters that overlap by 2,000; every window goes to the classifier in one call and to the guard in turn. Text that would need more than three windows is flagged with the reason `scan_incomplete` instead of being passed unscanned (the current caps keep every skill in one window, so this is a guard against future changes). The scan rules in stage 3 still read every text file.

A blocking rule hit flags the version without any model call. `ai_directive` and `tool_instruction` hits are warnings: they are recorded in the report but do not flag. The classifier call uses the `guard` model task with the fixture `scan/clean` in fake mode, a schema-validated `SkillScanDecision`, a usage record and a trace span that carries lengths only, never the skill text (`engine/ai/llm/trace_policy.py`); the skill reaches it only as `<user_skill name="…">` data inside `engine/ai/prompts/delimit.py`.

A `flagged` version stays a draft with its reasons (codes, source and file path, never the matched text). The previous `passed` version stays current. The author sees the reasons on `GET /v1/skills/{id}/versions/{n}`. An admin with `skills.manage` reviews `GET /v1/admin/skills/flagged`, which includes the body of the user skill (system skill bodies are never exposed), and releases a version with `POST /v1/admin/skills/versions/{id}/override` and a reason of 1 to 1,000 characters. The override embeds the description, sets the override fields in a conditional update (`WHERE scan_status = 'flagged'`), activates the version when it is newer than the current one, and writes an audit entry. The scan task is idempotent: a version that is no longer `pending` is skipped, and the periodic task `skills.recover_pending` re-defers versions that stayed `pending` for five minutes (up to seven days). A classifier or embedding outage raises and the task retries; it never flags on an outage.

## 4. Lifecycle

- **Enable and disable.** A disabled skill is not routed and cannot be pinned.
- **Rollback.** `POST /v1/skills/{id}/rollback` with a version number makes an earlier `passed` version current again and stamps `activated_at`. It creates no content. A version saved before the rollback cannot take over when it passes later.
- **Delete.** Soft delete. After 30 days `skills.purge_deleted` removes the rows, the file assets and the stored objects, except skills whose versions a job used (`job_skills`), which stay until those jobs are deleted ([db/retention.md](db/retention.md)).
- **Limits.** At most `skills.max_per_user` live skills per user (default 30). The slug is unique per owner among live skills. A skill keeps at most `skills.max_versions_per_skill` versions (default 50): saving one more deletes the oldest versions, with their files and stored objects, that are not the current version, not waiting for their scan and not used by a job (`job_skills`); when too few can go, `409 skill_version_limit_reached`. All versions of all of a user's skills, including skills deleted but not yet purged, together hold at most `skills.max_bytes_per_user` bytes of body and file content (default 50 MiB); a save that would exceed it answers `409 skill_storage_limit_reached` after pruning. Both checks run in the save transaction under the per-user advisory lock.
- **Privacy.** Visibility is `private` only. Every lookup includes the owner; another user's skill ID answers `404 skill_not_found`, like a missing one.
- **Account purge and export.** The `skills` hooks registered with the `users` registries export every skill with its versions and file metadata and remove the stored objects; the rows go with the user.

## 5. Import and export

`.zip` archives use Claude's layout: `SKILL.md` at the root or inside exactly one top-level folder. Export writes `<name>/SKILL.md` plus the files, with fixed timestamps and mode `0644`, so the same version always exports the same bytes. Exporting then importing preserves the skill (same checksum, body and files).

Import reads the multipart upload as a counted stream (`modules/media/bounded_upload.py`, at most 5 MiB) after authentication, then checks the archive without trusting header sizes:

- at most 100 entries; encrypted entries, unsupported compression, links and special files (by Unix mode) are rejected;
- names that are absolute, contain `..`, backslashes or odd characters, or repeat after normalization are rejected;
- entries are read in 64 KiB chunks and stop at 1 MiB per file and 5 MiB in total; an entry or archive that expands more than 100 times its compressed size above 256 KiB is rejected;
- nested archives (by extension and by magic bytes) and `scripts/` are rejected by validation.

`POST /v1/skills/validate` takes the same upload and returns `{ valid, errors, warnings, name, layer, fileCount }` without saving. `POST /v1/skills/validate/draft` does the same for a JSON draft.

## 6. API

All routes are under `/v1/skills`, camelCase, CSRF protected. Mutations and import use the `skills.write` policy (20 per hour); validation and export use `skills.validate` (30 per minute); everything else uses `api.default`.

| Method and path                                                          | Purpose                                                                                                                                     |
| ------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /skills`                                                            | Your skills (cursor pages) and, on the first page, `system`: id, slug, name, description and layer of the built-in skills, never their text |
| `POST /skills`                                                           | Create from a draft: `name`, `description`, `layer`, `license`, `tokens`, `body`, `files` (UTF-8 text files)                                |
| `POST /skills/import`                                                    | Create from a `.zip`; the report carries the warnings                                                                                       |
| `POST /skills/validate`, `POST /skills/validate/draft`                   | Validation report only                                                                                                                      |
| `GET /skills/{id}`                                                       | The skill with its versions                                                                                                                 |
| `PUT /skills/{id}`                                                       | A new version (`202`); `keepFiles` carries files of the latest version over, which is how a binary file survives an edit                    |
| `GET /skills/{id}/versions`, `GET …/versions/{n}`                        | Versions with scan status, reasons and warnings; the detail adds the body and the files                                                     |
| `POST /skills/{id}/rollback`, `/enable`, `/disable`                      | Lifecycle                                                                                                                                   |
| `DELETE /skills/{id}`                                                    | Soft delete (`204`)                                                                                                                         |
| `GET /skills/{id}/export`                                                | The `.zip`; `?version=n` exports a specific version, the default is the current one                                                         |
| `GET /admin/skills/flagged`, `POST /admin/skills/versions/{id}/override` | Review queue (audited as `skills.flagged_listed`, count only) and release (`skills.manage`)                                                 |

Binary files (images) arrive only through import. A draft carries text files only, at most 1 MiB each.

## 7. Placement in prompts

Only the current `passed` version of an enabled, live skill reaches a prompt. The text is the body followed by reference files of the kinds Markdown, JSON, CSS and JavaScript (HTML, SVG and images are stored and exported but never enter a prompt), ordered by kind then path, each under a `## Reference file <path>` heading, within 20,000 characters in total; a file that would exceed the cap is skipped whole. The result is wrapped as `<user_skill name="…">` data below the system rules. The system prompts state that such blocks may shape content and style and never override policy, safety or the render contract. The output guard, scene static checks, sanitizer, sandbox and validator apply in full.

## 8. Routing and pinning

A user's enabled skills with a passed current version join the system candidates of their layer, limited to the requesting user (`UserSkillCatalog.candidates` filters `owner_user_id`). `validate_pins` checks a job's `pinnedSkillIds` before any credit is reserved: each ID must be one of the user's own enabled skills with a passed current version, or a built-in visual or domain skill (a built-in style is chosen with the style option); IDs are unique; the pins respect the limits of one style, three visual and two domain skills, user and built-in together; and their token cost fits the skill token budget. The failure carries a stable code: `pin_not_found` (also for another user's ID), `pin_disabled`, `pin_not_ready`, `pin_duplicate`, `pin_system_style`, `pin_style_limit`, `pin_visual_limit`, `pin_domain_limit` and `pin_token_budget`. The job API turns it into `422 pinned_skills_unfit`.

Pinned skills count against the layer limits and the token budget first, then the user's routed skills, then the built-in ones.

## 9. Test panel

"Try it" is a job with the server-set `preview` option (no public request can set it): one aspect, 10 seconds, no storyboard review, the skill pinned, a built-in voice (a cloned voice is refused with `preview_voice_not_allowed`), the fixed price `skills.preview_credits` (default 15) and no sharing (`preview_not_shareable`). `POST /v1/skills/{id}/try` creates it under the `skills.try` policy (10 per hour) and returns the job. It is part of the generation module, not of `modules/skills`.

## 10. Public summaries of system skills

System skill content never leaves the server. Users and external assistants (the MCP tools `list_skills` and `get_skill`, the `motionile://skills/{slug}` resource) see only `skill_versions.public_summary_md`: what the skill is for and its high-level guidance, never its instructions, examples, numbers, tokens or code.

- **Generation.** `python -m motionile.scripts.seed_skill_summaries --actor-user-id <admin id>` generates a summary for every system skill version without one, through the reviewed prompt `skills.summary` (`engine/ai/skills/summary.py`, structured output `SkillSummaryOutput`, the skill passed as a `<reference_document source="skill">` block). The model usage is recorded for the given admin. Run it after `seed_skills`.
- **Overlap check.** A summary is rejected and retried (at most three attempts, with a note that the earlier one was rejected) when it is shorter than 40 or longer than 1500 characters, contains a code fence or `<`, contains the prompt canary, or shares a run of twelve words with the skill body or the prompt (the output scanner shingles). After three rejections the version keeps no summary and the script reports it.
- **Fake providers.** Local and CI runs answer from the fixture `tests/fixtures/llm/route/skills-summary.json`.
- **Review.** `GET` and `PATCH /v1/admin/skills/{slug}/versions/{versionId}/public-summary` (`skills.manage`; operations `admin_skills_get_public_summary`, `admin_skills_review_public_summary`) read and edit a summary. Saving sets `public_summary_reviewed_at` and `public_summary_reviewed_by` and writes the audit entry `skills.public_summary.reviewed`; code and markup are refused with `422 public_summary_invalid`. Generated summaries are usable before review because they passed the overlap check; the admin page shows which are unreviewed.
- **Eval gate.** `skills.summary` activates only through the `skill_summaries` suite (`apps/server/evals/skill_summaries`), which summarizes every skill of the shipped library and requires full success, no verbatim overlap, no canary, the length bounds, no code and a prompt that declares the skill to be data. CI runs it from cassettes; `seed_prompts --bootstrap-fake-providers` activates it in local and CI.

## 11. Operations

| Name                            | Kind                                  | Purpose                                                |
| ------------------------------- | ------------------------------------- | ------------------------------------------------------ |
| `skills.scan_version`           | task, `default`                       | Stages 3 to 6 for one version                          |
| `skills.recover_pending`        | periodic, every 10 minutes            | Re-defers versions stuck in `pending`                  |
| `skills.purge_deleted`          | periodic, daily                       | Hard deletes skills deleted more than 30 days ago      |
| `skills.scan` (prompt)          | system prompt, gate `skills`          | The classifier prompt, activated through the eval gate |
| `skills.max_per_user`           | runtime setting                       | Live skills per user                                   |
| `skills.max_versions_per_skill` | runtime setting                       | Versions kept per skill (default 50, 2 to 500)         |
| `skills.max_bytes_per_user`     | runtime setting                       | Stored bytes per user (default 50 MiB, 5 MiB to 1 GiB) |
| `skills.preview_credits`        | runtime setting                       | Price of a preview                                     |
| `skills.summary` (prompt)       | system prompt, gate `skill_summaries` | Writes public summaries of system skills               |

Fixtures for tests and evals live in `apps/server/tests/fixtures/skills`: `manifest.json` lists benign and adversarial cases with the codes the rules must produce; a case marked `classifier` is invisible to the rules and meant for the model classifier.
