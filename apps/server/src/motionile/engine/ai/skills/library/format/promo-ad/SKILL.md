---
name: promo-ad
description: Fast paid-social advertisement of fifteen to thirty seconds - a scroll-stopping hook inside two seconds, one benefit, an optional offer worded exactly as supplied, then a lone call to action. Copy comes strictly from the brief's product fields and attached sources; ad claims are never embellished. Use for Reels, Shorts and story ads promoting a product, sale or service.
metadata:
  layer: format
  format:
    duration_presets: [15, 20, 30]
    default_aspects: ["9:16", "1:1"]
    fields_kind: product
    promotional: true
    hook_window_ms: 2000
    single_cta: true
    max_media_requests: 4
---

# Promo ad

## When to use

A short advertisement for a product, service or sale. The job fields carry the product name, optional URL, key features, optional offer and the call-to-action text. The ad persuades with what is true and given, never with invented proof.

## Structure

1. Hook (first scene): stop the scroll with the viewer's problem or desire.
2. Benefit: one benefit, taken from a key feature in the fields.
3. Proof or detail: a second feature or a sourced fact, only if the input has one; otherwise show the benefit in action.
4. Offer: only when the fields carry an offer, quoted as given, with its conditions.
5. Call to action (final scene).

Three to five scenes. A 15-second ad is hook, benefit, call to action.

## Pacing

- Cut every two to four seconds; each scene has one visual change.
- Big type, few words: a scene's on-screen text is a short phrase, not a sentence list.
- Narration is optional per scene but the hook and the call to action are always spoken.

## Hook

The opening sentence lands within 2 seconds: five words or fewer, also shown as on-screen text in the first scene from the first frame. Lead with the viewer ("Hate slow mornings?"), not with the brand name. No fake urgency the input does not support.

## Call to action

- Exactly one call to action: the text from the job fields, word for word, in the final scene's on-screen text, optionally spoken in that scene.
- The URL from the fields, if given, appears in the final scene only.
- Never "buy now", "limited time" or "only today" unless that is the given text or in the given offer.

## Durations and aspects

Presets: 15, 20 and 30 seconds. Default aspects 9:16 and 1:1. Keep the call to action and any text clear of the bottom fifth in 9:16, where platform buttons sit.

## Honesty

- The ad states only what the user's input, the fields, attached knowledge sources or cited web sources contain.
- Every claim goes into the claim list with its source and scenes: fields and the request are `user_input`, attached documents `knowledge_chunk`, cited pages `web_source`.
- Never invent statistics, discounts, prices, deadlines, stock levels, customer counts, star ratings, reviews, testimonials, awards, rankings ("number one", "best-selling") or endorsements. An offer is repeated exactly, never rounded or improved.
- No comparison with a named competitor unless the input makes it.

## Media

Up to four media requests: mood backgrounds, generic lifestyle settings without people, abstract product-category imagery. Never the product itself, its packaging, real people, faces, logos, celebrities or readable text. Stock with people or logos is not used for ads.

## Worked example

Fields: product "Brewly Cold Brew Kit", features "Brews overnight in the fridge", "Reusable steel filter", offer "20% off your first kit with code FIRST20", call to action "Shop the kit".

- Scene `hook`: on screen "Hate slow mornings?"; narration "Hate slow mornings?"
- Scene `benefit`: a jar fills with dark coffee while a moon sets; narration "Brewly brews overnight in the fridge."
- Scene `detail`: the filter lifts out and rinses; narration "A reusable steel filter, no paper."
- Scene `offer`: on screen "20% off your first kit" and "Code FIRST20".
- Scene `cta`: on screen "Shop the kit".

Claims: features and the offer as `user_input`, each with its scene.

## Don't

- Add a second call to action or a mid-roll "tap now".
- Round, enlarge or invent an offer.
- Claim "loved by thousands" or show star ratings.
- Use the hook to show the logo.
