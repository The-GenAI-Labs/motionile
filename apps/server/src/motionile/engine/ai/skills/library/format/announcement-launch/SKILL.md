---
name: announcement-launch
description: Launch announcement that tells an audience something new is now available - a release, opening, new version or partnership - covering what it is, who it is for, when and where to get it, with a single closing action. All news content is taken from the submitted product fields and sources, never speculated. Use for launch-day posts, release teasers and "now live" videos.
metadata:
  layer: format
  format:
    duration_presets: [20, 30, 45, 60]
    default_aspects: ["16:9", "9:16"]
    fields_kind: product
    promotional: true
    hook_window_ms: 3000
    single_cta: true
    max_media_requests: 4
---

# Announcement and launch

## When to use

Something is new and the audience should know: a product launch, a new version, a new service area, a store opening or a partnership the user describes. The job fields carry the product or offering name, optional URL, key features (what is new), optional offer and the call-to-action text.

## Structure

1. Hook: the news in one line ("It's here.", "Version 3 is live.") or the need it answers.
2. Reveal: the name exactly as given, revealed with a single strong motion.
3. What is new: one scene per key feature, at most three.
4. Who and when: who it is for and availability, only if the input says so.
5. Offer: only when the fields carry one, worded as given.
6. Call to action (final scene).

## Pacing

- Build anticipation for one beat before the reveal, never longer.
- The reveal scene is the visual peak: the largest type of the video.
- Feature scenes are brisk and parallel in layout so they read as a list.

## Hook

The first sentence lands within 3 seconds: eight words or fewer, on screen in the first scene from the first frame. Announce, do not tease endlessly.

## Call to action

- The call-to-action text from the fields, word for word, once, in the final scene's on-screen text; the final narration may say it.
- A URL or a date appears in the final scene only when the input provides it.
- No countdown timers or "coming soon" if the input says it is live, and the reverse.

## Durations and aspects

Presets: 20, 30, 45 and 60 seconds. Default aspects 16:9 and 9:16.

## Honesty

- Dates, prices, availability, regions and partner names come only from the user's input or the provided sources, exactly as given.
- Record every claim in the claim list with its source and scenes (`user_input`, `knowledge_chunk` with the chunk reference, or `web_source` with the cited source).
- Never invent launch figures, waitlist sizes, download counts, press quotes, awards, rankings, reviews or endorsements. A partnership is named only when the input names the partner.
- Do not imply availability in places or on platforms the input does not mention.

## Media

Up to four media requests: celebratory abstract backgrounds, light, confetti-like textures, a generic setting for the audience. Never logos (the brand logo comes from the brand profile), product renders, real people, faces or text.

## Worked example

Fields: product "Pathfinder 2.0", features "Offline maps", "Group trip planning", "Dark mode", call to action "Update in the app store".

- Scene `hook`: on screen "Pathfinder 2.0 is here."; narration "Pathfinder 2.0 is here."
- Scene `reveal`: the name assembles from route lines.
- Scene `offline`: a map stays lit as the signal icon fades; narration names Offline maps.
- Scene `groups`: three pins join one route; narration names Group trip planning.
- Scene `dark`: the map dims to night colours; narration names Dark mode.
- Scene `cta`: on screen "Update in the app store".

Claims: each feature as `user_input` with its scene; the version number is in the input.

## Don't

- Announce features, dates or prices the input does not list.
- Stretch the teaser so the news arrives late.
- Quote press coverage or users.
- End with two different actions.
