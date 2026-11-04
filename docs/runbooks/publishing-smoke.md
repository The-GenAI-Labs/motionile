# Publishing smoke tests

A manual checklist that proves a platform works against the real service with a test account: connect, publish, verify on the platform, disconnect. Automated tests run against fake platforms ([`../publishing.md`](../publishing.md)); nothing in CI talks to a live platform, so this checklist is the only live evidence. Run it for each platform before widening its feature flag ([`publishing-operations.md`](publishing-operations.md#4-enabling-a-platform-after-approval)), after rotating a client secret, and after any change to a provider or a spec.

Placeholders:

| Placeholder    | Meaning                                                                    |
| -------------- | -------------------------------------------------------------------------- |
| `<ENV>`        | `staging` or `production`                                                  |
| `<WEB_DOMAIN>` | The web host of the environment                                            |
| `<API_DOMAIN>` | `api.<DOMAIN>` or `api.<STAGING_DOMAIN>`                                   |
| `<TESTER>`     | A Motionile user whose ID is on the platform flag rule and who has credits |

## Before any platform

1. The environment is deployed and `GET https://<API_DOMAIN>/health/ready` is healthy.
2. Create or use a Motionile test user (`<TESTER>`) with credits (a small grant through the admin credits adjustment with a reason) and a finished job with a 16:9 and a 9:16 rendition. Use a harmless topic; everything posted here becomes public unless the steps say otherwise.
3. Enable the platform for `<TESTER>` only: spec `isEnabled`, flags `publishing.enabled` and `publishing.<platform>` with a user rule (publishing-operations section 4, steps 5 and 6).
4. Have the test account of the platform ready (credentials in the password manager under `Motionile / Smoke tests / <platform>`). Never use a personal or customer account.
5. Keep the browser developer tools closed when you paste keys; never paste a credential into an issue, chat or commit.

After each platform:

- Disconnect the account, then confirm Settings › Connections no longer lists credentials and that the row shows as disconnected.
- Delete the test post on the platform unless you need it as evidence.
- Fill the result table at the end of this file in the pull request or the operations log.

Cross-platform pass criteria (apply to every section):

- The account card shows the right handle, display name and avatar after connecting, status Active and a recent "last validated" time.
- "Validate now" keeps the account Active.
- The publication reaches `completed`; the target shows the platform link and it opens the real post.
- Credits: the estimate before publishing equals the reservation; after completion the charge equals the estimate (platform credits plus any render-only rendition); a failed target releases its reservation.
- No token, key or password appears anywhere in the UI, the response bodies you inspect, or the logs for the period (search the log group for the test account's handle and the word `token`).
- Disconnect removes the account's ability to publish.

## 1. Dev.to (first, for staging acceptance)

Dev.to needs no review and is the acceptance platform for the first staging deployment of Phase 11 (acceptance criterion 8).

1. Create a Dev.to account for testing and generate an API key (Settings › Extensions › DEV Community API Keys).
2. As `<TESTER>` open `https://<WEB_DOMAIN>/settings/connections`, find Dev.to, click Connect, paste the key. Expect the account to appear with the Dev.to username.
3. Open the finished job › Publish. Select the Dev.to target. Generate the article, check the title, the four tag limit, the description, set status to `draft` first and the canonical choice to the share page.
4. Publish. Expect `completed`. Open the draft link on Dev.to and check the article body, the embedded video link or the share-page fallback, and the tags.
5. Repeat with status `published` (a second publication) and confirm the live article. Add a line that looks like a liquid tag to the article body and check that Dev.to shows it literally instead of executing it.
6. Publish to Dev.to and YouTube together if YouTube is enabled: the article must wait for YouTube and embed its live URL. With YouTube not selected, the article must contain the share page address.
7. Disconnect, revoke the key on Dev.to.

## 2. Hashnode

1. A Hashnode publication on a Pro plan is required for writes (since 2026-05-13). Create a personal access token in account settings.
2. Connect with the token (and the publication ID if the publication is not listed). Expect `hashnode_pro_required` on a free publication.
3. Publish a draft, then a published post. Check the post, tags (at most 15), the canonical address and the embed link.
4. Disconnect and revoke the token.

## 3. WordPress

1. Use a self-hosted test site with https and application passwords enabled. Create an application password for a user with `publish_posts` and `upload_files`.
2. Connect with the site address, username and application password. Check the SSRF guard: a site address on an IP literal or `http://` is refused before any request.
3. Publish a draft, then a published post. Check the featured image, tags (missing tags are created when allowed), the embedded video block and the "Originally published at" line.
4. Disconnect and delete the application password on the site.

## 4. Ghost

1. Create a custom integration on a test Ghost 5+ site and copy the Admin API key (`id:secret`) and the API URL.
2. Connect. Publish a draft, then a published post. Check the feature image, tags, excerpt, canonical address and the embedded video card (an iframe card).
3. Disconnect and delete the integration.

## 5. X

X charges per post (pay-per-use); keep a low spend cap on the test app.

1. Create a test X account, an app with the settings of platform-applications section 8.5, and a small credit balance.
2. Connect through Settings › Connections › X. Expect the handle and avatar.
3. Publish a 16:9 video with a caption of about 270 weighted characters, then a caption with an emoji and a non-Latin word to check the weighted counter against the real limit (the composer must not allow a post that X rejects).
4. Check the post on x.com and the usage dashboard (one post, no link, 0.015 USD; with a link 0.20 USD).
5. Wait two hours and publish again, to prove the refresh token path (single-use refresh tokens must be stored).
6. Disconnect and confirm the grant is revoked.

## 6. LinkedIn (member)

1. Use a test LinkedIn member who is a tester of app A (Share on LinkedIn and Sign In with LinkedIn using OpenID Connect).
2. Connect. Expect the member name. Publish a video with the visibility `PUBLIC` or `CONNECTIONS`, caption within 3000 characters with hashtags.
3. Open the post from the link and check that the author is the member (this confirms the `sub` to person URN mapping, an open item in the matrix).
4. Note the token expiry shown in the logs or admin account view (about 60 days); the reconnect path is exercised by letting a test token expire in staging.
5. Disconnect (LinkedIn has no revoke endpoint; remove the app in LinkedIn settings too).

## 7. LinkedIn Pages

After Community Management Development tier access is granted.

1. Connect through the Pages variant with a member who administers the test Page. Expect the Page selection panel to list only that Page.
2. Publish a video to the Page and confirm the post is attributed to the Page. Confirm the read-back of status (`r_organization_social`) shows the link.
3. Disconnect.

## 8. YouTube

1. Use a test Google account with a YouTube channel (phone verified, so custom thumbnails work) that is a test user of the OAuth client.
2. Connect through Settings › Connections › YouTube. Expect the channel name. If the channel list has several, pick one.
3. Publish a 9:16 video under three minutes (a Short). While `PUBLISHING_YOUTUBE_API_AUDITED` is false the video must be private and the composer must have said so. Choose the made-for-kids value explicitly.
4. Check in YouTube Studio: title, description with chapters, tags, category, the thumbnail and the Shorts classification. Expect the warning `captions_scope_missing` on the target (no caption track is uploaded).
5. Interrupt test: start a publication and restart `worker-default` during the upload (`compose.sh restart worker-default`). The target must resume from its checkpoint and end `published` with one video on the channel, not two.
6. After the audit passes and the audited setting is on, repeat with `public` and `unlisted`.
7. Disconnect and confirm the app disappears from the Google account's third-party connections.

## 9. Blogger

1. Use a test Google account with a test blog; connect Blogger separately from YouTube and confirm that connecting one does not add the other's scope (the Google consent screen lists only the Blogger permission).
2. Pick the blog, publish a draft, then a published post. Check the embed (an iframe followed by a plain watch link) and the labels.
3. Disconnect. Remove the access in Google security settings (the app does not call the revoke endpoint for Blogger).

## 10. Facebook Pages

1. Use a test Facebook user who administers a test Page and is a tester or developer of the Meta app (in development mode) or any user after App Review.
2. Connect and pick the test Page. Publish a 9:16 video of 3 to 90 seconds.
3. Open the Reel on the Page. Check the caption and that the signed address was fetched (the target ends `published`; if it fails with a media fetch error, see publishing-operations section 5 step 6).
4. Disconnect; remove the app from Facebook settings if you want to test the deauthorize callback: the account must turn `revoked` with its tokens deleted.

## 11. Instagram

1. Use an Instagram professional account (Creator or Business) linked to the test Page above; also test a personal account to confirm the refusal `instagram_professional_required`.
2. Connect through the Instagram card (Facebook Login). Expect the Instagram username and avatar.
3. Publish a 9:16 Reel with share-to-feed on and a cover offset. The target polls the container and ends `published`; open the permalink.
4. Check the publishing quota: Motionile reads the live quota before publishing and validation reports `quota_exhausted` when none is left; compare the number of Reels you posted in 24 hours with the limit in the platform spec.
5. Disconnect. The unknown-outcome path cannot be provoked on a live platform; it is covered by the automated tests against the fake platform server.

## 12. Threads

1. Use a Threads account that is a tester of the Threads app.
2. Connect. Publish a 9:16 video with a caption of up to 500 characters and one hashtag (sent as the topic tag).
3. Open the post from its link. Disconnect and confirm the uninstall flow by removing the app in Threads settings: the account becomes `revoked`.

## 13. TikTok

1. Use a TikTok sandbox or tester account. While the app is not audited, posts are private (`SELF_ONLY`).
2. Connect. Expect the nickname and avatar.
3. In the composer check every item of the audit UX checklist (platform-applications section 8.6), including that there is no default privacy level. Note the known gaps listed there (live creator options are not read by the composer).
4. Publish a 9:16 video. The target ends `published` or stays `unknown` (the public post ID is empty for private posts, so no link may exist); in that case resolve it manually and check the video in the TikTok app inbox or profile (private view).
5. Disconnect and confirm the revoke.

## Result table

Copy this table into the pull request or the operations log for each run.

| Platform        | Date | Tester | App mode (dev, live) | Connect | Publish | Verified on platform | Resume or unknown path | Disconnect | Notes |
| --------------- | ---- | ------ | -------------------- | ------- | ------- | -------------------- | ---------------------- | ---------- | ----- |
| Dev.to          |      |        |                      |         |         |                      |                        |            |       |
| Hashnode        |      |        |                      |         |         |                      |                        |            |       |
| WordPress       |      |        |                      |         |         |                      |                        |            |       |
| Ghost           |      |        |                      |         |         |                      |                        |            |       |
| X               |      |        |                      |         |         |                      |                        |            |       |
| LinkedIn member |      |        |                      |         |         |                      |                        |            |       |
| LinkedIn Pages  |      |        |                      |         |         |                      |                        |            |       |
| YouTube         |      |        |                      |         |         |                      |                        |            |       |
| Blogger         |      |        |                      |         |         |                      |                        |            |       |
| Facebook Pages  |      |        |                      |         |         |                      |                        |            |       |
| Instagram       |      |        |                      |         |         |                      |                        |            |       |
| Threads         |      |        |                      |         |         |                      |                        |            |       |
| TikTok          |      |        |                      |         |         |                      |                        |            |       |

Record unexpected platform behaviour in the matrix of [`../publishing.md`](../publishing.md#19-per-platform-matrix) and in the seed notes; every "UNVERIFIED" item that the run settles should be turned into a verified statement with the date.
