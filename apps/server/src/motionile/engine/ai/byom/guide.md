# Authoring guide for Motionile videos

This guide is for a model that writes a Motionile video itself instead of asking Motionile's own AI to plan it. You write a `storyboard@2` document and one `scene-module@1` or `scene-module@2` object per scene, check both for free, then submit them for rendering. The JSON Schemas of the documents come with this guide; the page contract is the `runtime@1` document, and the `runtime@1.2` document adds bundled libraries and components for `scene-module@2`.

## Workflow

1. Write the storyboard: the narration and the timing of every scene.
2. Validate the storyboard. It is free. Fix every error and reread the warnings.
3. Write one scene module per storyboard scene, timed to the words of its narration.
4. Validate the scenes. It is free, compiles the page and runs it in the sandbox for one aspect. When the report says the sandbox was not checked yet, wait the suggested number of seconds and validate again with the same input.
5. Ask for an estimate, tell the user the price and get their agreement.
6. Submit the render with a maximum credit amount and an idempotency key. Credits are held when the job starts and are returned in full when the scenes fail validation. Without automatic repair a failing submission stops with a report and costs nothing. With automatic repair Motionile fixes failing scenes itself and the estimate includes that work.
7. Poll the video until it is completed or failed. A failed render carries its validation report.

## Storyboard rules

- The video lasts between 10 seconds and 2 minutes: `targetDurationMs` is between 10000 and 120000.
- Use 2 to 12 scenes with unique IDs written as lowercase letters, digits and hyphens, starting with a letter, at most 32 characters. Positions run from 0 upwards in order. The ID `sources` is reserved.
- The scene durations should add up to `targetDurationMs`, give or take 10 percent.
- Every scene is spoken at a natural pace: the number of narration words divided by the scene seconds must stay inside the speaking range the validation report states (by default 2.0 to 2.8 words per second). A 10 second scene therefore carries 20 to 28 words.
- `aspects` lists one to three of `16:9`, `9:16` and `1:1`, without repeats, and every scene has a layout note for each of them.
- `language` is a supported language code such as `en` or `hi`, and `styleSkill` is the slug of a built-in style such as `minimal-dark`, or the slug of one of the user's own style skills when you also pass its ID as `styleSkillId`.
- On-screen text per scene stays short: at most six lines, and all lines of a scene together stay within 160 characters in landscape (16:9), 120 in square (1:1) and 90 in portrait (9:16).
- `citations` may only list passage IDs that belong to the knowledge sources you pass with the request. Leave it empty when you do not cite. With `showSourcesCard`, a cited storyboard closes with a sources card that Motionile builds and narrates itself; never write that scene.
- Narration is spoken text: write numbers, symbols and abbreviations the way they should sound, and keep personal data out.

## Scene module rules

A module is `{ "sceneId", "builder", "css", "assets" }`. Its `sceneId` equals the storyboard scene ID.

- `builder` is plain JavaScript, synchronous, at most 20000 characters. Do not wrap it in a function, and do not use `this`, `async`, `await`, generators, `with`, `import` or `export`.
- Names a builder may use besides its own declarations, listed alphabetically: `Array`, `Boolean`, `Error`, `Infinity`, `JSON`, `Map`, `Math`, `NaN`, `Number`, `Object`, `RegExp`, `Set`, `String`, `Symbol`, `ctx`, `document`, `gsap`, `isFinite`, `isNaN`, `parseFloat`, `parseInt` and `undefined`. Browser globals, timers, dates, consoles, storage and network calls are rejected.
- `document` serves only to build and find nodes: `createElement`, `createElementNS`, `createTextNode`, `createDocumentFragment`, `getElementById`, `querySelector` and `querySelectorAll`.
- Set text with `textContent`; never assign HTML strings. These member names are rejected wherever they appear: `__defineGetter__`, `__defineSetter__`, `__lookupGetter__`, `__lookupSetter__`, `__proto__`, `constructor`, `contentDocument`, `contentWindow`, `cookie`, `defaultView`, `delayedCall`, `getRootNode`, `innerHTML`, `insertAdjacentHTML`, `outerHTML`, `ownerDocument`, `random`, `srcdoc` and `ticker`. Read properties by name (`ctx.words`), not with a computed key on a global.
- Never create script, style, frame, object, embed, link, meta, base, form, media or `foreignObject` elements, never set `on...` attributes, and never write HTML comment markers.
- `css` is at most 20000 characters. Every rule starts with `.mo-s-<sceneId>`, sibling combinators (`+` and `~`) are not allowed, and the same holds inside `@media`, `@container`, `@supports` and `@layer`. A `@keyframes` name starts with `mo-s-<sceneId>-`. Imports, font faces and other at-rules are rejected. `url()` accepts only `data:image/` URIs and `#fragment` references. `position: fixed` and `!important` are not allowed on the scene root.
- `assets` holds at most eight SVG documents of at most 60000 characters each, with IDs in the same format as scene IDs. Each must be well-formed XML with a single `svg` root, without scripts, embedded HTML or external references, and links may only point at `#fragment` IDs inside it.
- A whole module stays under 120000 characters.

## Libraries and components

- Send `scene-module@2` only when a scene needs a registry library or a component; everything else stays `scene-module@1` or a `scene-module@2` with empty `libraries` and `components`.
- `library_registry` lists every library with its weight and the members it bans, `component_catalog` lists every component with its JSON Schema and examples, and `library_selection` suggests which to use for what.
- The runtime@1.2 contract explains the ctx helpers, the rules that keep frames repeatable and the budgets.

## Timing to the narration

- Build the scene once, then add tweens to `ctx.timeline` at times taken from the words: `ctx.at(3)` or `ctx.at("latency")` for the moment a word is spoken.
- Every tween ends before `ctx.duration`. Prefer short entrances (0.3 to 0.8 seconds) that land as the matching word is spoken.
- Do not fade the scene out at the end; the next scene replaces it.
- Choose words for `ctx.at` from the narration you wrote. A lookup that matches nothing fails the render with `page_error`.

## Validation codes and how to fix them

- Static checks: `builder_syntax` (the code does not parse), `builder_identifier` (a name outside the allowed list), `builder_forbidden_syntax` (a forbidden construct or member), `css_syntax`, `css_unscoped` (a rule without the scene root class), `css_forbidden`, `asset_invalid` and `module_too_large`.
- Contract checks: `scene_mismatch` and `scene_element_missing` mean the scenes do not match the storyboard; `duration_mismatch` and `scene_boundary_mismatch` mean the timeline length drifted from the narration; `scene_overflow` means a tween ends after its scene; `non_deterministic_state` means the picture changes when the same moment is drawn twice.
- Layout checks, made at the start, middle and end of every scene: `text_overflow` (text spills out of its own box), `safe_area_violation` (text crosses a safe inset), `text_overlap` (two pieces of text collide), `font_too_small` (below `--mo-text-small`), `contrast_low` (below WCAG AA against what is drawn behind it), `element_offscreen` (important content outside the canvas) and `empty_scene` (a warning: nothing visible mid-scene).
- Sandbox failures: `page_error` (an exception, often a failed word lookup), `network_violation` (any attempt to load something), `timeout` and `browser_crash`.
- Page checks: `forbidden_element`, `forbidden_attribute`, `forbidden_url`, `invalid_data_uri`, `data_uris_too_large`, `html_too_large` and `too_many_elements`.

## Quality checklist

- One idea per scene, introduced by its narration and shown at the moment it is spoken.
- A title or key phrase per scene in `--mo-text-title` or larger, supporting text in `--mo-text-body`, nothing below `--mo-text-small`.
- Layouts work in every requested aspect: test `ctx.aspect` or use container queries, and keep text inside `ctx.safeArea`.
- Colours come from the tokens, never from literal values, so contrast holds in every style.
- Diagrams use SVG assets; motion explains structure (build up, highlight, compare) rather than decorating.
- The final state of every scene stays readable until the scene ends.
- Validate the storyboard and the scenes again after every change, before you ask for an estimate.
