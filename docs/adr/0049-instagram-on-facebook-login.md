# 49. Instagram publishing on Facebook Login

- Status: Accepted
- Date: 2026-11-03
- Refines: [ADR 0007](0007-official-apis-only-for-publishing.md)
- Supersedes: the Phase 11 brief, which asked for Instagram Login for professional accounts

## Context

The Phase 11 brief called for "Instagram Login for professional (Business/Creator) accounts", which lets a creator connect without a Facebook Page. Meta's migration guide for the Instagram API with Instagram Login, read on 2026-11-02, states that newly created apps cannot use that product; only apps created before the change keep it. Motionile's Meta app is new, so connecting Instagram through `graph.instagram.com` and an Instagram app ID is not possible.

## Decision

- Instagram uses the Instagram API with Facebook Login. The user signs in with Facebook and grants `instagram_basic`, `instagram_content_publish`, `pages_show_list` and `pages_read_engagement`. Motionile stores the access token of the Facebook Page linked to the user's Instagram professional (Business or Creator) account and sends every call to `graph.facebook.com`. `graph.instagram.com` and the Instagram app ID are never used.
- Facebook Pages and Instagram share one Meta app (`PUBLISHING_FACEBOOK_APP_ID`, `PUBLISHING_FACEBOOK_APP_SECRET`), so the user connects once and one App Review covers both. Threads has its own app.
- A personal Instagram account, or a Page without a linked professional account, is refused with the stable code `instagram_professional_required` and an explanation of how to link the account to a Page.
- With `PUBLISHING_FACEBOOK_LOGIN_CONFIG_ID` set, the login dialog uses a Facebook Login for Business configuration (`config_id`) instead of the scope list.
- The Graph API version is pinned in `PUBLISHING_GRAPH_API_VERSION` (`v26.0` on 2026-11-02) and shared by Facebook and Instagram; Threads uses its own `v1.0` path.

## Consequences

- Solo creators must link their Instagram professional account to a Facebook Page before connecting. The connections page and the error message say so.
- Meta App Review needs the Pages and Instagram permissions with Advanced Access and a screencast per permission ([`runbooks/platform-applications.md`](../runbooks/platform-applications.md) section 8.2).
- If Meta reopens Instagram Login to new apps it can be added as a second variant of the Instagram provider without changing the contract.
- The deviation from the brief is recorded in the Phase 11 pull request.
