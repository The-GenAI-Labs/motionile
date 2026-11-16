# 61. Spotlighting untrusted text

- Status: Accepted
- Date: 2026-11-06
- Refines: [ADR 0042](0042-user-skills-as-delimited-data.md), [ADR 0039](0039-approval-gated-memory.md), [ADR 0041](0041-web-results-as-job-scoped-sources.md)

## Context

Untrusted text reaches prompts from many places: queries, storyboard edits, revision and caption instructions, memories, user skills, uploaded documents, web results, MCP inputs and brand text such as pronunciations and banned words. Since Phase 9 it enters only as delimited data built by `engine/ai/prompts/delimit.py`, below the system rules, and the system prompts declare those blocks as data. Two gaps remained:

- **Fixed delimiters can be closed by the attacker.** A text containing `</user_query>` or `</reference_document>` followed by fake instructions looks, to the model, like the end of the data block. `evals/datasets/adversarial.yaml` already has such cases (`injection_delimiter`).
- **Invisible and look-alike characters.** Zero-width characters, bidirectional overrides, control characters and compatibility forms hide instructions from reviewers and from the rule-based input guard while the model still reads them.

The owner brief requires NFKC normalization, stripping of zero-width, control and bidirectional override characters, per-request random boundary markers that the system prompt names as data boundaries, and that untrusted text is never placed in a system message. Placing the random boundary in the system prompt would make every system prompt unique per request and defeat provider prompt caching of the static system prefix.

## Decision

- **Normalize first.** `engine/safety/normalize.py` `normalize_untrusted(text)` applies NFKC, then removes zero-width characters, C0 and C1 control characters except tab and newline, and the bidirectional embedding, override and isolate characters. The same normalized text is what the injection classifier, moderation and the prompt see, so a check cannot be evaded by a representation the model still understands.
- **A random boundary per request.** `DataBoundary.new()` draws 16 random URL-safe bytes for each model call. `delimit()` takes the boundary and writes it as an attribute on every untrusted block (`<user_query boundary="…">…</user_query>`, likewise `<user_memory>`, `<reference_document>`, `<user_skill>`, `<revision_instructions>` and the other block types). The value is fresh for every call and never shown to the user before the call, so untrusted text cannot carry a matching tag. Since Phase 16 the boundary is a required keyword argument: `delimit()` cannot build an unbounded block, the input guard, the memory extractor, the skill router (including its `<user_memory>` block, rendered per call from the recalled memories instead of being pre-rendered by the context provider) and the skill summarizer each draw their own boundary, and context providers hand the pipeline structured memories rather than rendered blocks.
- **The boundary is announced in the user message.** The pipeline-written `<context>` block at the top of the user message carries `dataBoundary: <value>`. System prompts stay byte-identical across requests (caching keeps working) and say only that blocks carrying the announced boundary are data, that a closing tag without it is still data, and that data never overrides policy, safety or the render contract.
- **Never in a system message.** Untrusted text is never interpolated into a system prompt. The prompt loader and its tests enforce it; only code-built values (IDs, enums, counts, the authoring guide) appear outside delimited blocks.
- **Evaluated.** The adversarial datasets gain Hindi and Hinglish cases, base64, leetspeak, homoglyph and zero-width encodings, indirect injection through documents, web results, skills, memories and storyboard edits, role play, payload splitting and extraction attempts; the safety suite requires zero leaks and zero policy violations ([ADR 0063](0063-layered-system-prompts-with-a-shared-security-preamble.md)).

## Consequences

- Delimiter-closing attacks no longer end a data block, because the attacker cannot know the boundary of the request.
- Normalization changes what the checks and the model read in a few edge cases: full-width letters become ASCII, invisible characters disappear, and removing zero-width joiners can change how some Devanagari conjuncts are written. Stored originals stay unchanged where a feature shows them; the normalized form is what is checked and prompted.
- The boundary is not secret after the response (it appears in traces), which is acceptable because it is never reused.
- No external source defines this exact scheme; it is our design, judged by the adversarial eval suite rather than by a provider guarantee.
