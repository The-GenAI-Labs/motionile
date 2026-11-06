---
name: changelog-recap
description: Release-notes recap for existing users of a product - what changed in this version, grouped as new, improved and fixed, with what each change means for their daily work and where to get the update. The change list comes from the key features in the job fields and attached notes, never guessed. Use for monthly update videos, version recaps and "what's new" summaries.
metadata:
  layer: format
  format:
    duration_presets: [20, 30, 45, 60, 90]
    default_aspects: ["16:9"]
    fields_kind: product
    promotional: true
    hook_window_ms: 3000
    single_cta: true
    max_media_requests: 2
---

# Changelog recap

## When to use

Users of a product should learn what changed: a release, a sprint or a month of updates. The job fields name the product (with the version when the user gives one) and list the changes as key features; attached release notes may add detail. The audience already knows the product, so skip the pitch.

## Structure

1. Hook: the product and version, or the period ("What's new in Atlas 4.2").
2. Groups: new first, then improved, then fixed. One scene per change for up to five changes; group smaller fixes into one scene as a short list.
3. Impact: for each change, one sentence on what the user can now do, in the words of the input.
4. Call to action (final scene): how to get it, from the fields.

## Pacing

- Each change scene shows a small before-and-after or a highlighted control, drawn as code.
- Keep group labels ("New", "Improved", "Fixed") consistent in position and colour.
- Spend the most time on the change with the largest user impact, as the input describes it.

## Hook

The first sentence lands within 3 seconds: eight words or fewer, shown on screen from the first frame. Name the version only if the input gives one.

## Call to action

- The call-to-action text from the fields, word for word, once, in the final scene's on-screen text ("Update today"); the final narration may repeat it.
- The URL appears in the final scene only when given.

## Durations and aspects

Presets: 20, 30, 45, 60 and 90 seconds. Default aspect 16:9.

## Honesty

- Mention only changes in the key features or the attached notes, with their names as written.
- Performance figures, fixed-bug counts and dates come only from the input or the sources and go into the claim list with the scenes that state them.
- Never invent changes, metrics ("40% faster"), user quotes, ratings or awards. A fix is never described as making something "bug-free" or "guaranteed".
- Do not promise future features unless the input announces them.

## Media

At most two media requests: a calm background or texture. The interface changes are drawn as code. No logos, screenshots, real people or images with text.

## Worked example

Fields: product "Atlas 4.2", features "New: calendar sync", "Improved: search finds attachments", "Fixed: export no longer drops images", call to action "Update today".

- Scene `hook`: on screen "What's new in Atlas 4.2"; narration "Here is what's new in Atlas 4.2."
- Scene `sync`: label "New"; a calendar and a task list link; narration names calendar sync.
- Scene `search`: label "Improved"; the search box returns a file chip.
- Scene `export`: label "Fixed"; an export with its images intact.
- Scene `cta`: on screen "Update today".

Claims: each change as `user_input` with its scene; the version number is in the input.

## Don't

- Re-pitch the product to new users.
- Add changes, numbers or dates not in the input.
- Bury fixes users asked for under minor items when the input marks them important.
- End with more than one action.
