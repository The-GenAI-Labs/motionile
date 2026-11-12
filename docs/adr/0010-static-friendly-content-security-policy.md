# 10. Static-friendly Content Security Policy

- Status: Accepted; the script policy of signed-in and admin routes is superseded by [ADR 0058](0058-content-security-policy-revisited.md)
- Date: 2026-10-13

## Context

Public pages are statically rendered for speed and SEO. Next.js inlines small bootstrap scripts (`self.__next_f.push(...)`) into every page. A nonce-based CSP needs a fresh nonce per response, which forces dynamic rendering of every page and removes static caching. Hashes do not work either, because the inline payloads change with every build and Next.js subresource integrity only covers external chunks. Later phases need Cloudflare Turnstile, Razorpay Checkout, an API on another origin and media from a CDN.

## Decision

`apps/web/src/config/security-headers.ts` builds one policy for every route, applied from `next.config.ts`:

- `default-src 'self'`, `object-src 'none'`, `base-uri 'self'`, `form-action 'self'`, `frame-ancestors 'none'`, `font-src 'self'`.
- `script-src 'self' 'unsafe-inline' https://challenges.cloudflare.com https://checkout.razorpay.com`. No nonce, hash or `'strict-dynamic'` is listed, so `'unsafe-inline'` takes effect for the Next.js bootstrap scripts.
- `'unsafe-eval'` only in development, for React Refresh and error overlays. A unit test fails if it appears in the production policy.
- `style-src 'self' 'unsafe-inline'` for inline style attributes from Radix positioning, virtualized rows and toasts.
- `connect-src 'self'`, the API origin (`NEXT_PUBLIC_API_URL`) and `https://api.razorpay.com`.
- `img-src 'self' data:` and `media-src 'self'`, plus the CDN origin when `NEXT_PUBLIC_CDN_URL` is set.
- `frame-src https://challenges.cloudflare.com https://api.razorpay.com https://checkout.razorpay.com`.
- `upgrade-insecure-requests` and HSTS only outside development, and `upgrade-insecure-requests` only when the site URL is https, so local and CI production builds on `http://localhost` keep working.
- `Referrer-Policy: strict-origin-when-cross-origin`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and a `Permissions-Policy` that disables unused features, allows the microphone for our own origin (voice samples) and payment for Razorpay. No `X-Powered-By`.
- `Cross-Origin-Opener-Policy` is not set, because Razorpay Checkout relies on `window.opener` in its popup flow.

### Razorpay Checkout origins

Checkout is loaded lazily from `lib/razorpay/load-checkout.ts` by injecting `https://checkout.razorpay.com/v1/checkout.js`. The policy lists exactly these Razorpay origins and nothing broader, with no wildcard:

| Directive     | Origin                          | Why                                                                                                          |
| ------------- | ------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| `script-src`  | `https://checkout.razorpay.com` | The Checkout script itself.                                                                                  |
| `frame-src`   | `https://api.razorpay.com`      | The script opens the payment window as an iframe on `https://api.razorpay.com/v1/checkout/public`.           |
| `frame-src`   | `https://checkout.razorpay.com` | Razorpay's documented frame origin for Checkout; kept so a change of the frame host does not break payments. |
| `connect-src` | `https://api.razorpay.com`      | The Checkout script requests payment preferences from the Razorpay API.                                      |

Checked against the published Checkout bundle in October 2026. The bundle also posts usage telemetry to `https://lumberjack.razorpay.com`. That origin is deliberately not allowed: telemetry is not needed to pay, a blocked request only logs a console violation, and allowing it would widen `connect-src` for no product benefit. Adding it later needs this ADR to change.

The Razorpay origins are never added to `img-src`, `media-src`, `font-src`, `style-src` or `default-src`; images and fonts used inside the payment window are governed by the iframe's own policy. `tests/unit/security-headers.test.ts` fails when a Razorpay origin appears anywhere else or when a wildcard is introduced.

### Simulated checkout

When `NEXT_PUBLIC_PROVIDERS_MODE=fake`, a simulated checkout dialog replaces Razorpay Checkout and calls the API's test routes, so the Razorpay script is never requested. `NEXT_PUBLIC_PROVIDERS_MODE` is rejected by `env-schema.ts` unless the site URL is a local address, so a deployed build cannot ship it.

### Optional error tracking and analytics origins

Both are off unless their public variables are set, and the policy is unchanged when they are unset:

| Directive                   | Origin                                                      | When                                                                         |
| --------------------------- | ----------------------------------------------------------- | ---------------------------------------------------------------------------- |
| `connect-src`               | Origin of `NEXT_PUBLIC_SENTRY_DSN`, without the key or path | Error tracking is configured. The browser SDK posts events to that host.     |
| `script-src`, `connect-src` | Origin of `NEXT_PUBLIC_ANALYTICS_SRC`                       | Both analytics variables are set. The Umami tracker loads and reports there. |

No Sentry tunnel route, Session Replay or `worker-src` entry is added. `tests/unit/security-headers.test.ts` checks that each origin appears only in these directives and that the DSN key and project never reach the header.

### Stock search previews on the job page (Phase 13)

The storyboard editor on `/jobs/<id>` shows stock search results from Pixabay and Pexels while the user picks a scene photo, and both providers serve their preview images only from their own hosts. The policy adds exactly two origins, only to `img-src` and only in the per-request nonce policy (ADR 0058) of `/jobs/<id>`:

| Directive | Origin                      | When                                                                              |
| --------- | --------------------------- | --------------------------------------------------------------------------------- |
| `img-src` | `https://cdn.pixabay.com`   | `allowsStockPreviews(path)` is true, which matches `/jobs/<id>` and no other path |
| `img-src` | `https://images.pexels.com` | Same                                                                              |

- `STOCK_PREVIEW_ORIGINS` in `security-headers.ts` is added only when `stockPreviews: true`, which only `nonce-csp.ts` sets for that path. The static policy, every other page and every other directive never include them; `tests/unit/stock-preview-csp.test.ts` and `tests/unit/security-headers.test.ts` enforce it.
- Previews are shown only in the stock picker and never stored. Chosen assets are downloaded server-side, and the video only ever uses Motionile's own copy served from the media origin (ADR 0072).
- A client-side navigation keeps the policy of the starting document (ADR 0058), so after `/create` → `/jobs/<id>` the previews stay blocked until a reload. The picker listens for `securitypolicyviolation` on those hosts, offers "Reload page", and shows "Preview not available" for an image that fails. Older Pixabay video thumbnails on other hosts are not allowed and show the same fallback.

## Consequences

- Public pages stay static and cacheable.
- Inline script injection is not blocked by CSP. Defence relies on React escaping, no `dangerouslySetInnerHTML` except the escaped JSON-LD serializer, strict input validation, and the restricted script origins, `object-src`, `base-uri` and `frame-ancestors`.
- When authenticated, dynamically rendered areas arrive, they can move to a per-request nonce with `'strict-dynamic'` in `proxy.ts` while public pages keep this policy. That change needs a new ADR.
- Adding a third-party origin means editing `security-headers.ts` and its tests, which keeps every exception reviewed.
