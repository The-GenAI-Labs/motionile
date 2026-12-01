# 85. Paper theme for public pages and an editor-led landing page

- Status: Accepted
- Date: 2026-11-16
- Amends: [ADR 0008](0008-single-dark-monochrome-theme.md), [ADR 0076](0076-orange-brand-accent-on-public-pages.md)
- Amended by: [ADR 0094](0094-edit-bay-sections-below-the-editor-hero.md)
- Supersedes: [ADR 0083](0083-cobalt-and-orange-landing-page.md), [ADR 0084](0084-timeline-landing-page-and-archivo.md)

## Context

The owner rejected three dark landing pages in a row (orange on black, cobalt and orange, the timeline page) as flat and generic: a colour field, type and one small abstract video. He lifted every constraint on colour and theme, asked for the page to be studied against the best product sites, and asked for Motionile to be presented as an AI video editor that runs in the browser and is driven by instructions, the way Cursor is for code.

The sites studied (Cursor, Descript, Jitter, Runway) share three things: a light canvas with near-black type, very large grotesque headlines, and the real product interface as the picture, dark and detailed against the light page. None of them rely on a background gradient.

## Decision

- Tokens keep their names and gain a second set of values. `:root` and `.theme-night` hold the dark values; `.theme-paper` holds light ones (`--ink` and `--bg` `#F5F4EF`, `--surface` `#FFFFFF`, `--text` `#111110`) and turns the brand accent black (`--brand` `#111110`, `--brand-foreground` `#F5F4EF`). The public layout carries `.theme-paper`, so every public page is light without a change to its components. The workspace, admin, MCP Apps views and auth pages stay dark. There is still no theme toggle and no theme provider, and the `theme-color` is unchanged.
- A dark surface inside a public page (the editor mock-up, video tiles, the "edit by asking" band) is a `.theme-night` island.
- New tokens colour the landing page: `--hot` (the playhead orange), five tints for highlighter marks and feature cards, and four clip colours for the timeline. The cobalt tokens, `panel-cobalt`, `panel-ember`, `grain` and the grain texture are removed.
- Bricolage Grotesque (variable, optical size and weight, SIL Open Font License) replaces Archivo as the display face, self-hosted through `next/font/local` as `headlineDisplay` and applied with `type-display`. The accent phrase of a heading is a highlighter mark (`mark`, `Mark`).
- The hero is a centred headline, "The video editor you just talk to", over `EditorMock`: an assistant panel whose messages arrive in order, a preview with an animated scene, an inspector, and a timeline of scenes, narration, captions and music with a moving playhead. It tilts flat as the page scrolls and two cards drift beside it. The copy presents Motionile as an AI video editor in the browser and names Cursor once as the comparison.
- `AskEdits` is a new dark band of three example instructions with a small animation each. The features are a bento of tinted cards (`FeatureBento`). The channel board, storyboard steps, gallery arc, lower thirds, topic bins and chapter scrubber stay, restyled for the paper theme. The closing band is lime.
- The motion rules of ADR 0076 hold: CSS only, behind `prefers-reduced-motion: no-preference` and `@supports`, nothing hidden without support, and the largest contentful element is never animated.

## Consequences

- Moving from a public page to sign-in or the app goes from light to dark. The logo, the type and the editor mock-up carry the link between them.
- Pricing, explore, the integration guide and the legal pages changed appearance without being redesigned: they are now black on paper, and their orange glows are hidden in the paper theme.
- `--text-muted` on paper is `#66655F`, above 4.5:1 on both `--bg` and `--surface`. Orange is never used for text on paper, where it would fall to 3:1.
- The hero headline and the comparison with Cursor are marketing claims; they have to stay true to what the editor can do.
