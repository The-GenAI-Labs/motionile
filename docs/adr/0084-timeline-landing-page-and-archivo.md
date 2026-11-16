# 84. Timeline landing page and the Archivo display face

- Status: Accepted
- Date: 2026-11-16
- Superseded by: [ADR 0085](0085-paper-theme-and-editor-landing-page.md)
- Amends: [ADR 0076](0076-orange-brand-accent-on-public-pages.md), [ADR 0083](0083-cobalt-and-orange-landing-page.md)

## Context

The landing page of ADR 0083 took its layout from another product of the owner: a rounded hero panel with an overlapping app window, a pinned horizontal feature reel, sticky stacking step cards, a marquee and serif italic accents. The owner kept the cobalt and orange palette and rejected the layout, because Motionile needs a page of its own. Motionile makes videos, so the page now borrows from a video editor and from film: a timeline, a playhead, frames, lower thirds and a countdown leader.

## Decision

- The palette, the `panel-cobalt`, `panel-ember` and `grain` utilities and the tokens of ADR 0083 stay. Cobalt and ember are full-width bands with square edges instead of rounded panels; `panel-cobalt` takes `--leak-at` to move its orange light away from text.
- Archivo (variable, width 62% to 125%, weight 100 to 900, SIL Open Font License) is self-hosted from `apps/web/src/lib/fonts` through `next/font/local` as `posterDisplay`. `type-poster` sets it condensed, heavy and uppercase for the landing headings; `type-wide` sets it expanded for labels and for the accent phrase of a heading (`Wide`). The home page and `ChannelBoard` load it, so the pricing page loads it too. Instrument Serif Italic is no longer used on the landing page and stays on the auth pages. Geist remains the text face.
- The hero is a full-height cobalt band. Its headline ends in a prompt field that holds "from one question", and `RecutFrame` beside it plays a sample video while cutting it to 16:9, 9:16 and 1:1 with `clip-path`. The headline lines never wrap and are sized in container units, so the fallback font cannot shift the layout.
- `PageScrubber` is a fixed chapter bar on the home page: one segment per section, a link to that section, filled by the section's own view timeline through `timeline-scope`, with a timecode from a registered integer property on the root scroll timeline. It shows from 48rem wide, only with scroll-driven animations, `timeline-scope` and motion allowed (the `scrubbing:` variant), fades in after the first scroll and out before the footer, and sets `scroll-padding-bottom` so it cannot cover a focused element.
- The channels are a board of cells with a publish tick that cycles (`ChannelBoard`, shared with pricing). The features are the tracks of one timeline with a playhead that the page scroll moves (`FeatureTracks`), falling back to the timed playhead. The steps are four storyboard frames on a cobalt band. The gallery tiles sit on an arc. The audiences are lower thirds over sample stills, wiped in on scroll. The categories are bins with a tab. The closing band is an ember end card with a countdown leader. The footer has no wordmark.
- The pinned reel, the sticky step cards, the marquee, `LandingHeading`, `StudioPreview` and their styles are removed.
- The motion rules of ADR 0076 still hold: CSS only, behind `prefers-reduced-motion: no-preference` and `@supports`, no JavaScript, nothing hidden without support, and the largest contentful element is never animated.

## Consequences

- The landing page shares a palette with the rest of the public site and nothing else with the page it replaced.
- The display face adds one 90 kB font file to the home and pricing pages. It is preloaded by `next/font` and swaps in; the condensed fallback stack (`Impact`, `Haettenschweiler`, `Arial Narrow Bold`) keeps the headline inside its lines until then.
- Browsers without scroll-driven animations get the same content with a timed playhead, no chapter bar and no drift.
