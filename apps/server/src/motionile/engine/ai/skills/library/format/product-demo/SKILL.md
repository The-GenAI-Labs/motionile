---
name: product-demo
description: Video type that walks a prospective customer through a product in use - the problem it removes, the core workflow shown screen by screen and the outcome - using only the product name, features, offer and URL the user supplied. Ends with the single call to action given in the job fields. Use for SaaS walkthroughs, app tours, gadget showcases and onboarding teasers.
metadata:
  layer: format
  format:
    duration_presets: [30, 45, 60, 90]
    default_aspects: ["16:9", "9:16"]
    fields_kind: product
    promotional: true
    hook_window_ms: 3000
    single_cta: true
    max_media_requests: 6
---

# Product demo

## When to use

The user wants to show how their product works for someone deciding whether to try it. The job carries product fields: product name, optional URL, key features, optional offer and the call-to-action text. The demo explains; it does not exaggerate.

## Structure

1. Hook: the pain the product removes, in the viewer's words.
2. Introduce: the product name exactly as given and what it is in one sentence.
3. Workflow: two to four scenes, each showing one key feature from the fields doing a real task, in the order a new user meets them.
4. Outcome: what the user ends up with, described in terms of the features shown.
5. Offer: only when the fields carry one, worded as given.
6. Call to action: the final scene.

## Pacing

- Each feature scene shows the action happening (a panel filling in, a list sorting, a status turning green) drawn as code; narration names the feature as the motion lands.
- Hold the outcome scene a little longer than the workflow scenes.
- At most one feature per scene; drop features rather than rush.

## Hook

The opening sentence lands within 3 seconds: eight words or fewer, and the first scene shows it as on-screen text from the first frame. A question about the pain works well ("Still copying invoices by hand?").

## Call to action

- Use the call-to-action text from the job fields word for word, exactly once, in the final scene. Put it in the final scene's on-screen text; the narration of that scene may say it too.
- Show the URL only when the fields carry one, in the final scene, as given.
- No second call to action anywhere else, no "link in bio" unless that is the given text.

## Durations and aspects

Presets: 30, 45, 60 and 90 seconds. Default aspects 16:9 and 9:16. In 9:16 the workflow panel fills the upper two thirds and captions sit below.

## Honesty

- State only what the user's input, the key features, the offer or the attached and cited sources say. A feature not in the input is not mentioned.
- Record every claim in the claim list with its source and the scenes that state it: a feature claim from the fields is `user_input`; a figure from an attached document is `knowledge_chunk` with the chunk reference; a figure from a cited web page is `web_source`.
- Never invent statistics, percentages, time savings, customer counts, ratings, reviews, testimonials, awards, certifications or endorsements. If the input has no numbers, the demo has none.
- No comparisons with named competitors unless the user's input makes that comparison.

## Media

Up to six media requests. The product interface is drawn as code from the features, never generated. Media may be a mood background or a photo of a generic setting (a desk, a warehouse). Never request the product's logo, real people, faces, screens with readable text or other brands; the brand logo comes from the brand profile, not from media.

## Worked example

Fields: product name "Ledgerly", features "Scan receipts", "Auto-match bank lines", "Export to Tally", call to action "Start your free trial".

- Scene `hook`: on screen "Still typing receipts?"; narration "Still typing receipts? There is a faster way."
- Scene `meet`: "Ledgerly turns paper receipts into clean books."
- Scene `scan`: a receipt slides in and becomes a row; narration names Scan receipts.
- Scene `match`: bank lines snap to receipts; narration names Auto-match bank lines.
- Scene `export`: rows flow into a file icon labelled Tally; narration names Export to Tally.
- Scene `cta`: on screen "Start your free trial"; narration ends with the same words.

Claims: one `user_input` claim per feature, listing its scene.

## Don't

- Promise results ("save 10 hours a week") the input does not contain.
- Show fake dashboards with invented numbers.
- Put the call to action in the hook or repeat it mid-video.
- Change the product name's spelling or capitalisation.
