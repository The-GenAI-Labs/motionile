# 87. Paper theme on auth pages

- Status: Accepted
- Date: 2026-11-16
- Amends: [ADR 0076](0076-orange-brand-accent-on-public-pages.md), [ADR 0085](0085-paper-theme-and-editor-landing-page.md)

## Context

After the landing page moved to the paper theme (ADR 0085), the sign-in and sign-up pages were still the black canvas with an orange accent and Instrument Serif Italic headings of ADR 0076. Moving from the landing page to sign in switched colour scheme, accent and typeface at once. The owner asked for the auth pages to use the same colour scheme as the landing page.

## Decision

- The `(auth)` layout carries `.theme-paper`, like the public layout. Every auth page (sign in, sign up, verification, password reset, session refresh, the two-step challenge and the MCP consent screen) is light, with black calls to action from the paper value of `--brand`.
- Auth headings use Bricolage Grotesque through `type-display`, the face of the landing headings. The sign-in and sign-up headings put their last word on the lime `mark` highlighter, as the landing chapters do.
- The showcase beside the form is a light panel: a large `type-display` headline, a fan of five gallery videos (the centre card upright, the outer cards turned and lowered, two tinted topic tags) and, below it, the prompt box with typing text and tinted suggestions. Each card is a small `.theme-night` island so its caption stays readable. The orange glows are gone.
- A halftone fade (`halftone-fade`) runs along the bottom of the page, as in the landing hero.
- Instrument Serif Italic is no longer used, so its font file, licence and the `--font-display` token are removed.

## Consequences

- The public site and the auth pages share one canvas, one accent system and one display face; the signed-in workspace and admin stay dark.
- ADR 0076's auth heading face and orange auth accent no longer apply.
