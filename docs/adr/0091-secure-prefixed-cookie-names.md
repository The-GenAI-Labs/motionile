# 91. `__Secure-` prefixed cookie names

- Status: Accepted
- Date: 2026-11-16
- Refines: [ADR 0003](0003-cookie-based-auth.md)

## Context

The access, refresh, verification, OAuth binding and MFA cookies already carry the `__Secure-` prefix, which makes browsers refuse them unless they are set with `Secure` from a secure origin, so a network attacker or a script on a sibling plain-HTTP host cannot plant them. The CSRF cookie `mo_csrf` and the expiry hint `mo_auth` were `Secure` but unprefixed (ASVS 5.0 V3.3.1 partial). A planted `mo_csrf` would still fail the family-bound HMAC check, but nothing stopped a sibling host from overwriting it and breaking the double-submit.

`__Host-` is stronger (no `Domain`, `Path=/`), but it fits none of the Motionile cookies: the access, CSRF and hint cookies are shared between the web host and the API host with `Domain=.<root>`, and the refresh, verification, OAuth and MFA cookies are scoped to `Path=/v1/auth` on the API host only.

## Decision

- **Names.** `mo_csrf` becomes `__Secure-mo_csrf` and `mo_auth` becomes `__Secure-mo_auth`, with the same attributes (`Domain=.<root>`, `Path=/`, `Secure`, `SameSite=Lax`, readable by JavaScript). Every Motionile cookie now uses `__Secure-`:

  | Cookie              | Prefix      | Why not `__Host-`                   |
  | ------------------- | ----------- | ----------------------------------- |
  | `__Secure-mo_at`    | `__Secure-` | Shared with the web host (`Domain`) |
  | `__Secure-mo_csrf`  | `__Secure-` | Shared with the web host (`Domain`) |
  | `__Secure-mo_auth`  | `__Secure-` | Shared with the web host (`Domain`) |
  | `__Secure-mo_rt`    | `__Secure-` | `Path=/v1/auth`                     |
  | `__Secure-mo_vt`    | `__Secure-` | `Path=/v1/auth`                     |
  | `__Secure-mo_oauth` | `__Secure-` | `Path=/v1/auth`                     |
  | `__Secure-mo_mfa`   | `__Secure-` | `Path=/v1/auth`                     |

- **Transition.** The server always writes the new names and clears the old ones with their original scope whenever it writes the CSRF cookie (sign-in, refresh) or the hint (every access cookie), and on sign-out. It reads the CSRF cookie through `csrf_cookie_of`: the new name first, the old name second. The web app reads the hint and the CSRF token the same way (`lib/auth/cookie-names.ts`, `readSessionHint`, `readCsrfToken`), in the proxy, the server guard, the refresh coordinator, the API client and the checkout link. A browser that signed in before the release refreshes within one access-token lifetime (15 minutes) and from then on holds only the new names.
- **Removal.** The fallback to the old names is removed in a later release, no earlier than one access-token lifetime after this one is deployed to production. A browser that comes back later with only the old CSRF cookie is asked to sign in again once; nothing else changes for it.

## Consequences

- V3.3.1 is met for every cookie; V3.3.3 stays an accepted deviation for the shared cookies, as before.
- Tests that set cookies in jsdom set `Secure` on the prefixed names, because jsdom enforces the prefix rules like a browser.
