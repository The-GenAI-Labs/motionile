---
name: feature-highlight
description: Short social clip that spotlights exactly one capability of a product - a single before-and-after moment told in a few seconds - drawn from one key feature the user listed in the job fields, closing on their own call-to-action wording. Use when a team ships or wants to promote one specific improvement rather than tour the whole app.
metadata:
  layer: format
  format:
    duration_presets: [15, 20, 30, 45]
    default_aspects: ["9:16", "1:1"]
    fields_kind: product
    promotional: true
    hook_window_ms: 2000
    single_cta: true
    max_media_requests: 3
---

# Feature highlight

## When to use

One feature deserves its own clip: a new export, a faster search, a keyboard shortcut. The job fields name the product and list key features; the first key feature is the one to highlight unless the user's request names another listed feature.

## Structure

1. Hook: the moment of friction the feature removes.
2. Before: the slow or awkward way, shown briefly.
3. After: the feature doing the same task, drawn as code, with the feature named as written in the fields.
4. Payoff: one sentence on what that changes for the viewer, using only the input's wording or plain description of the motion shown.
5. Call to action: the final scene.

Four or five scenes in total. Never tour other features; at most one sentence mentions that the product does more.

## Pacing

- Before is short (one beat); After gets the most time.
- The transformation is one continuous motion: the same element changes state rather than cutting to a new layout.
- Keep on-screen text to a few words; the motion carries the meaning.

## Hook

The first sentence lands within 2 seconds: five words or fewer, shown on screen from the first frame ("Exports took forever."). No logo sting before the hook; the brand intro is added by the renderer when the profile asks for one.

## Call to action

- The call-to-action text from the job fields, word for word, exactly once, in the final scene's on-screen text; the final narration may repeat it.
- The URL from the fields, if given, sits under it in the same scene.
- Nothing else asks the viewer to act.

## Durations and aspects

Presets: 15, 20, 30 and 45 seconds. Default aspects 9:16 and 1:1; keep the transforming element centred so both crops work.

## Honesty

- Describe the feature with the words in the fields. A speed or size claim needs a figure in the user's input or a cited source; otherwise describe what the viewer sees ("one click") without numbers.
- Record each claim in the claim list with source and scenes. Feature names from the fields are `user_input` claims.
- Never invent benchmarks, percentages, user counts, ratings, reviews, testimonials, awards or endorsements.

## Media

Up to three media requests, all decorative: a texture or a soft background for the before and after. The interface itself is drawn as code. No real people, faces, logos, product photos with text, or screenshots.

## Worked example

Fields: product "Notebook Pro", features "One-click PDF export", "Shared tags"; call to action "Try it today".

- Scene `hook`: on screen "Exporting is a chore."; narration "Exporting is a chore. Not anymore."
- Scene `before`: a page splits into scattered pieces that stack slowly.
- Scene `after`: one button press; the page folds into a PDF icon; narration names One-click PDF export.
- Scene `payoff`: "Your notes, ready to share."
- Scene `cta`: on screen "Try it today" under "Notebook Pro".

Claims: `user_input` claim for the export feature, scenes `after` and `payoff`.

## Don't

- Highlight two features with equal weight; that is a product demo.
- Add numbers to sound impressive.
- Show the call to action before the final scene.
- Generate images of the product, its logo or its screens.
