# 76. Orange brand accent and black canvas on public pages

- Status: Accepted
- Date: 2026-11-12
- Amends: [ADR 0008](0008-single-dark-monochrome-theme.md)
- Amended by: [ADR 0087](0087-paper-theme-on-auth-pages.md)

## Context

The owner redesigned the marketing site around an orange and black look: a black page background, orange calls to action and glows, a pricing page with glowing plan cards and a compare table, and an explore page laid out as a video gallery. ADR 0008 allows only the monochrome tokens, so the redesign needs a recorded exception.

## Decision

- Four tokens are added to `apps/web/src/app/globals.css` and mapped to Tailwind: `--ink` (`#000000`, the canvas of public pages), `--brand` (`#FF5A1F`), `--brand-strong` (`#FF7A45`, hover and highlights) and `--brand-foreground` (`#0A0A0A`, text on `--brand`).
- The `(public)` route group (home, explore, pricing, integrations, legal pages and the share page) uses `bg-ink` as its page background and may use the brand tokens for calls to action, eyebrows, glows, focus accents and decorative lines. The `(auth)` route group (sign in, sign up, verification, password reset and OAuth consent) uses the same canvas and accent in a split layout: the form on the left, and on large screens a showcase panel on the right with rising, floating sample video cards and a prompt that types itself. The signed-in workspace, the admin area, the MCP Apps views and generated videos keep the monochrome palette of ADR 0008.
- The landing hero headline sits on two lines: Geist for the first line and Instrument Serif Italic (`font-display`) for the orange accent line. The font is self-hosted from `apps/web/src/lib/fonts` through `next/font/local` with its SIL Open Font License, and only the home page and the auth pages load it; the auth page headings use it too.
- The Motionile wordmark beside the play button logo is set in Sora SemiBold, self-hosted from `apps/web/src/lib/fonts` through `next/font/local` with its SIL Open Font License, wherever `SiteLogo` appears.
- There is still one dark theme: no light mode, no theme toggle and no theme provider. The `theme-color` stays `#0E0E10`.
- Scroll effects on public pages are CSS scroll-driven animations (`animation-timeline: view()` and `scroll()`), declared in `globals.css` inside `prefers-reduced-motion: no-preference` and `@supports` guards, so they ship no JavaScript, never hide content in browsers without support and never animate the largest contentful element.
- Sample gallery videos are short silent loops served from `public/videos/gallery` with posters in `public/images/gallery`, so no media origin is added to the CSP. They load with `preload="none"` and play only on hover, focus, or while mostly visible on devices without hover.
- Public pages show no testimonials, customer logos or usage numbers until real ones exist; social proof sections describe who the product is for and the platforms it publishes to instead.

## Consequences

- The public site and the workspace look related but different; the play button mark and the dark surfaces tie them together.
- `#FF5A1F` on `#000000` has a contrast ratio above 6:1, and `--brand-foreground` on `--brand` above 7:1, so orange text and orange buttons meet WCAG 2.2 AA.
- Replacing a sample video with a hosted one needs that origin in `media-src` (ADR 0010) or a copy under `public/videos`.
