# 83. Cobalt and orange landing page with a pinned feature reel

- Status: Accepted
- Date: 2026-11-16
- Superseded by: [ADR 0085](0085-paper-theme-and-editor-landing-page.md)
- Amends: [ADR 0076](0076-orange-brand-accent-on-public-pages.md)
- Amended by: [ADR 0084](0084-timeline-landing-page-and-archivo.md), which keeps the palette and replaces the layout

## Context

The owner asked for the landing page to be redesigned: the same sections and copy, with a new layout, new colours and more motion and texture. ADR 0076 gave public pages a black canvas with one orange accent, centred headings and a grid of feature cards. The sample gallery videos are orange on black, so a new palette has to sit next to orange instead of replacing it. Blue and orange is the complementary pair film colour grading is built on, which suits a video product.

## Decision

- Three tokens are added to `apps/web/src/app/globals.css` and mapped to Tailwind: `--cobalt` (`#1D36C9`), `--cobalt-bright` (`#3B63FF`) and `--cobalt-deep` (`#0A1456`). `--ink`, the canvas of public and auth pages, changes from `#000000` to `#05070F`; `brandPalette.ink` in `src/config/site.ts` follows it. The orange brand tokens are unchanged, and so is the `theme-color`.
- Two panel utilities carry the look: `panel-cobalt` (cobalt with an orange light leak in the lower right corner) and `panel-ember` (orange, with `--brand-foreground` text). Both take the `grain` utility, an overlay of `public/images/textures/grain.svg`, which is a same-origin file so the CSP does not change. Panels are the only places the cobalt tokens are used as a background, apart from hover states and the footer wordmark.
- The landing page keeps every section and its copy. Headings are left-aligned through `LandingHeading`; the accent phrase of each landing heading is set in Instrument Serif Italic (`Serif`), so the font variable is set once on the page instead of on the hero. The other public pages keep `SectionHeading`.
- The features are a horizontal reel (`FeatureReel`). Where the browser supports scroll-driven animations, the pointer is fine, the viewport is at least 64rem wide and 46rem tall and motion is allowed, the section pins and the page scroll moves the reel sideways (`pin-scroll`, `pin-stage`, `pin-track`, and the `pinned:` Tailwind variant for the layout differences). Everywhere else the reel is a native scroll-snap row that the keyboard can focus and scroll. Nothing is hidden in either mode.
- The steps are sticky cards that stack while the list scrolls, only on viewports at least 40rem tall. The audiences are full-width rows, and the closing call to action is an ember panel.
- The rules of ADR 0076 for motion still hold: scroll effects are CSS only, sit behind `prefers-reduced-motion: no-preference` and `@supports`, ship no JavaScript and never animate the largest contentful element. The hero adds two floating sample renditions that reuse `HoverVideo`.
- `buttonVariants` gains the `ink` and `ink-outline` variants for buttons on an ember panel and the `pill-lg` size; `pill` and `pill-lg` force the full radius so they win over the base radius.

## Consequences

- The landing page no longer looks like the other public pages section for section; the shared header, footer, canvas and orange accent tie them together. Pricing, explore and the auth pages can adopt the panels later without new tokens.
- `--text` on `--cobalt` has a contrast ratio above 7:1, and the brightest part of a cobalt panel inside its own box stays above 4.5:1; `--brand-foreground` on `--brand` is above 6:1, and so is `--brand` on the new `--ink`. Text is kept away from the orange light leak of a cobalt panel, where white would fall to 3:1.
- Browsers without scroll-driven animations, touch devices and short viewports get the same content without the pinned reel or the drift.
