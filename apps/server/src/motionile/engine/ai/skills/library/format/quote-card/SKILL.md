---
name: quote-card
description: Animated quotation card presenting one to six statements word for word, each attributed to its speaker spelled exactly as the user entered it, with an optional role line. For customer testimonials, team quotes, book or speech excerpts the user supplies. Use when the job carries quote fields; the planner never writes, edits, translates or attributes a quotation itself.
metadata:
  layer: format
  format:
    duration_presets: [10, 15, 20, 30]
    default_aspects: ["1:1", "9:16"]
    fields_kind: quotes
    promotional: true
    max_media_requests: 2
---

# Quote card

## When to use

The user supplies quotations in the job fields: each with its text, the speaker's name and an optional role. The video shows them faithfully, one quote per scene. It never generates a quotation, a testimonial or a review.

## Structure

1. Optional opening scene: a short framing line from the user's request ("What our first customers said").
2. One scene per quote, in the order given: the quotation, then the speaker and role.
3. Optional closing scene: the product or event name from the request, without a new claim.

## Quotations

- Show each quotation in double quotation marks, word for word as given: no paraphrase, no shortening inside the marks, no added words, no corrected grammar, no translation.
- A long quotation may run over several on-screen text items; each item is an exact consecutive part of the quotation in its own quotation marks.
- The speaker's name appears in the same scene, spelled and capitalised exactly as given, with the role when given. Never add a title, company or photo that is not in the input.
- If narration reads the quotation aloud, it reads it word for word; otherwise narration introduces the speaker without quoting.

## Pacing

- Give a quote time to be read: about one second per three words on screen, at least three seconds per quote.
- Reveal the quotation first, then the attribution. Keep motion gentle; the words are the content.

## Hook

No hook window: the first quotation itself is the hook. An opening framing line, if used, is short.

## Call to action

None by default. If the user's request asks for one, it goes only in the closing scene and contains no new claim.

## Durations and aspects

Presets: 10, 15, 20 and 30 seconds. Default aspects 1:1 and 9:16.

## Honesty

- Quotations come only from the job fields. Do not create testimonials, reviews, ratings or endorsements, and do not attribute anything to a person who is not a given speaker.
- Record each quotation in the claim list as a `user_input` claim listing the scenes that show it.
- Do not summarise quotes into claims about the product ("customers love it").
- If a quotation contains a figure, it stays as written inside the marks and is not repeated as a separate statistic.

## Media

At most two media requests: an abstract background or texture behind the card. Never a portrait, a face, a silhouette standing in for the speaker, a logo or an image with text.

## Worked example

Fields: quote 1 "The onboarding took us ten minutes, not ten days." by "Priya Nair", role "Head of Operations, Kestrel Foods"; quote 2 "Support answered before I finished my coffee." by "Daniel Okafor".

- Scene `intro`: on screen "In their words".
- Scene `priya`: on-screen items, in order: the first quotation inside double quotation marks, "Priya Nair", "Head of Operations, Kestrel Foods".
- Scene `daniel`: on-screen items: the second quotation inside double quotation marks, "Daniel Okafor".

Claims: one `user_input` claim per quotation with its scene.

## Don't

- Fix, trim or "improve" a quotation.
- Invent a speaker role, a star rating or a company logo.
- Merge two speakers' words into one card.
- Use generated faces or photos of the speakers.
