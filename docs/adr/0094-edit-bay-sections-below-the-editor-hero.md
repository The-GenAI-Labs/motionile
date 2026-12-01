# 94. Edit bay sections below the editor hero

- Status: Accepted
- Date: 2026-12-01
- Amends: [ADR 0085](0085-paper-theme-and-editor-landing-page.md)

## Context

The owner kept the hero of ADR 0085 (the centred headline, the orbit of examples and `EditorMock`) and asked for every section below it to be rebuilt in the style of a video edit bay: the page reads like a timeline, sections are scenes, and visitors try the product's ideas instead of reading about them. He asked for a mostly white page with very little black, the lime accent, and real images and videos only.

## Decision

- The hero, `EditorMock`, `HeroOrbit`, the paper theme, Bricolage Grotesque (`type-display`), the highlighter `Mark` and the chapter scrubber stay as ADR 0085 describes them.
- Below the hero the page is, in order: `AskSection` (a visitor types a request and `AskPlanner` shows the shape of a four-scene storyboard with the aspect and length read from the request), `StoryboardSection` (`StoryboardCut`: four real renders played as one cut, where striking a line of narration drops its scene and the runtime), `FeatureClips` (eight features as timeline clips with real renders or format stills), `FormatsSection` (`AspectSwitch` recuts a real render to 16:9, 9:16 and 1:1, beside the eleven video types), `AudienceClips`, `RenderPath` (the four steps and facts taken from the product: video length, video types, aspect ratios and the number of publishing channels from `platformList`), `ChannelBoard`, `GalleryTeaser`, `FaqList` (native `details`) and `RenderCta` on the lime band.
- `AskEdits`, `FeatureBento`, `HowItWorks`, `AudienceGrid`, `TopicShowcase` and `FinalCta` are removed, with the keyframes and utilities only they used. The scrubber chapters are Intro, Ask, Storyboard, Features, Formats, Who it is for, Gallery and Start.
- Every picture is a real Motionile render from `public/videos/gallery`, a format still from `public/images/formats` or a photo already shipped with the hero. Nothing is generated in the browser.
- The demos are client leaves with local state only (`AskPlanner`, `StoryboardCut`, `AspectSwitch`); everything else stays a Server Component. Videos load with `preload="none"`, play only while visible, never autoplay when the visitor prefers reduced motion, and `StoryboardCut` has its own play and pause control.
- The page states only what the product does. The planner says its plan is a preview and that Motionile writes the real storyboard; there are no testimonials, invented metrics or speed comparisons. A pinned horizontal reel, sticky stacking cards and a marquee stay out of the landing page.

## Consequences

- The home page ships three small client components in addition to `HoverVideo`; the shared JavaScript is unchanged and the stylesheet is smaller than before.
- The demo copy (the planner's scene shape and the narration lines of the four sample renders) is illustrative and must stay true to how storyboards work.
- The topic catalog is no longer previewed on the home page; it remains on `/explore`.
