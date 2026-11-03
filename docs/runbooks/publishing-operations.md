# Publishing operations

How to run publishing day to day: resolve `unknown` targets, handle token and reconnect problems, ride out platform outages, enable a platform after its approval, tune rate limits, answer deletion requests and rotate the secrets involved. The design is in [`../publishing.md`](../publishing.md); the platform applications and reviews are in [`platform-applications.md`](platform-applications.md); the manual live checks are in [`publishing-smoke.md`](publishing-smoke.md).

Placeholders:

| Placeholder    | Meaning                                                                                                                               |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `<ENV>`        | `staging` or `production`                                                                                                             |
| `<WEB_DOMAIN>` | The web host of the environment; the admin console is at `/admin`                                                                     |
| `<API_DOMAIN>` | `api.<DOMAIN>` or `api.<STAGING_DOMAIN>`                                                                                              |
| `<platform>`   | One of `youtube`, `blogger`, `linkedin`, `instagram`, `facebook`, `threads`, `x`, `tiktok`, `devto`, `hashnode`, `wordpress`, `ghost` |

Rules for everything here:

- Use the admin console and the API. Never edit publishing rows with SQL; the monitor and the user actions keep the state machines and the credit reservations consistent.
- Never ask a user for a token or a password. Credentials are encrypted and no operator can read them.
- Never re-send a create call to a platform by hand to "retry". Look at the account first; the application does the same.

## 1. What runs where

| Service          | Image              | Work                                                                                                                                                                 |
| ---------------- | ------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `worker-default` | `motionile-api`    | Queue `publishing`: `publishing.run_target`, `publishing.reconcile_target`, `publishing.dispatch_due` (every minute), `publishing.refresh_tokens` (every 10 minutes) |
| `worker-render`  | `motionile-worker` | Render-only renditions that publications ask for (queue `render`)                                                                                                    |
| `api`            | `motionile-api`    | Publications API, OAuth callbacks, platform callbacks, server-sent events                                                                                            |

Restarting `worker-default` is safe. A target that was uploading resumes from its checkpoint; a target that was inside the post-creation call becomes `unknown` with the code `worker_interrupted` and is reconciled. The dispatcher re-queues targets that have been in flight for 15 minutes without progress.

Permissions: `publishing.read_all` (admin, super_admin) opens the monitor and statistics; `publishing.specs.manage` (super_admin) edits platform specs. Audited actions include `publication.*`, `publishing.target_reprocessed`, `publishing.platform_deauthorized`, `publishing.data_deletion_requested`, and account connect, validate and disconnect.

## 2. Daily routine

1. Open the monitor with `GET https://<API_DOMAIN>/v1/admin/publishing/publications?problem=unknown` and `?problem=failed` (the console page `/admin/publishing` shows the same data, with the specs editor and the statistics). Work through the unknown ones first (section 3).
2. Read `GET /v1/admin/publishing/statistics?days=7`: success rate, average seconds to publish and credits charged per platform. A platform whose success rate falls well under the others needs section 6 or section 5.
3. In CloudWatch Logs Insights for `/motionile/<ENV>` ([access-and-operations.md](access-and-operations.md#logs-insights-queries)) check for the alert and the dispatcher:

   ```text
   fields @timestamp, alert_code, target_id, @message
   | filter alert_code = "publishing.reservation_lost"
   | sort @timestamp desc
   | limit 50
   ```

   A row means a target published but its credit reservation was gone (expired or released). Charge the user through the credits adjustment if the publication was delivered and nothing was charged ([billing-operations.md](billing-operations.md)).

4. After every deployment verify that `publishing.dispatched` and the 10-minute refresh task still log (`event` values `publishing.dispatched` and `publishing.tokens_refreshed`).

## 3. Resolving unknown targets

A target is `unknown` when creating the post may or may not have succeeded ([ADR 0047](../adr/0047-uncertain-outcome-resolution.md)). The system checks twice on its own (immediately and after `publishing.reconcile_delay_seconds`, default 300 seconds). A target that is still `unknown` after that is waiting for the user, and its credits are already released.

What the user does (publication page, target row "We could not confirm this post"):

- Open their account on the platform. If the post exists, choose "Mark as published" and paste its link (`POST /v1/publications/{id}/targets/{targetId}/resolve` with `{"outcome": "published", "url": "<https link>"}`). The credits are charged then.
- If the post does not exist, choose "Retry" (`{"outcome": "retry"}`): a new reservation is made and the target runs again from the start.

What an operator does when a user asks for help:

1. Find the publication in the monitor (filter `userId`). The target detail shows the platform, the attempt count, `unknown_since`, the classified error code and the reconcile count; it never shows credentials or checkpoint contents.
2. Ask the user, in the support channel, to check the account (or check the account yourself only on a test platform you own). Do not guess from timing.
3. If the platform was down at the time and has recovered, re-run the automatic check: `POST /v1/admin/publishing/targets/{targetId}/reprocess` resets the reconcile counter and queues `fetch_status` again. It is audited. It only applies to `unknown` targets and to `pending` or `uploading` targets of a publication that is still `publishing`.
4. If `fetch_status` cannot work, tell the user to resolve it themselves. Platforms that cannot look a post up again:
   - LinkedIn member posts (the lookup needs the restricted `r_member_social` scope);
   - TikTok posts for which no publish ID was received (the lookup needs `video.list`, not requested);
   - Dev.to when the create answer carried neither ID nor URL and the lookup in the user's articles found no match.
5. Do not edit the target or the credits. If a user marked a target published by mistake, the post is simply recorded with their link; there is no automated undo, and credits already charged follow the billing process.

Typical causes: a platform timeout during `media_publish`, `threads_publish` or `POST /2/tweets`; a worker restart during the post-creation call; a response body that could not be read.

## 4. Enabling a platform after approval

Do this in staging first, then in production. A platform is available to a user only when all of the following are true: client credentials configured, spec `is_enabled`, flag `publishing.enabled` and flag `publishing.<platform>` on for that user ([ADR 0044](../adr/0044-per-platform-feature-flags.md)).

1. Confirm the approval in the platform console (the "Verify" line of the platform in [platform-applications.md](platform-applications.md) section 8) and update its row in the tracking table.
2. Upload the client values for the environment with `infra/scripts/put-parameters.sh` ([secrets-rotation.md](secrets-rotation.md#upload-owner-parameters)): `PUBLISHING_<PLATFORM>_CLIENT_ID` and `_SECRET` (or the app or key equivalents listed in platform-applications section 8.0). Redeploy with the current tag ([secrets-rotation.md](secrets-rotation.md#redeploy-with-the-current-tag)). Until the pair exists the platform answers `503 platform_not_configured`.
3. Set the platform-specific environment values, in the same upload:
   - Meta (Facebook Pages and Instagram): `PUBLISHING_PULL_URL_TTL_SECONDS=7200`. Instagram requires the video address to stay valid for at least two hours, and Meta fetches it on its own schedule ([ADR 0045](../adr/0045-signed-urls-for-pull-based-platforms.md)). Check `PUBLISHING_GRAPH_API_VERSION` against the Graph API changelog before the first live call.
   - YouTube: leave `PUBLISHING_YOUTUBE_API_AUDITED=false` until the compliance audit passes. While it is off every upload is private and the composer says so. Set it to `true` only after the audit email, then redeploy.
   - TikTok: leave `PUBLISHING_TIKTOK_API_AUDITED=false` until the Direct Post audit passes. While it is off posts are private (`SELF_ONLY`) and commercial content is refused. Set it to `true` after the audit, then redeploy.
   - LinkedIn: confirm `api_version` in the seed is still inside LinkedIn's support window (platform-applications 8.4).
4. Check the spec against the live platform. Open `GET /v1/admin/publishing/specs` and compare the limits and `metadata.verifiedOn` with the console and the docs linked in `metadata.sourceUrls`. The seeds contain conservative limits that Motionile chose where a platform publishes none (the seed notes say which); adjust through `PATCH /v1/admin/publishing/specs/{platform}` (send the current `version`) once a live account shows the real figures. The CDN check for pull platforms belongs here too: the media path must not be blocked by `robots.txt` and the CDN must answer a direct `200 video/mp4` to the platform fetchers.
5. Run the manual smoke test for the platform in [publishing-smoke.md](publishing-smoke.md) with a test account while the platform is still disabled for everyone else: enable the spec (`PATCH ... {"version": <n>, "isEnabled": true}`) and set the flags for the test user only in the admin console under **Feature flags**: `publishing.enabled` (if not already on) and `publishing.<platform>` with `enabled` true, `rolloutPercentage` 0 and a `user` rule holding the test user's ID (a `role` rule can hold a role instead). The percentage applies only to users without a matching rule.
6. After the smoke test passes, widen the flag: raise `rolloutPercentage` in steps (10, 50, 100) while watching the statistics, or add the role that should see it. The web app shows "coming soon" until the user passes all three checks.
7. Record the date and the person in the operations log. Meta requires the Data Use Checkup every year; add a calendar reminder for each Meta app.

Disabling: set the spec `isEnabled` to `false` (or the flag off) to stop new connections and new publications for the platform. Publications that already started or are scheduled keep running (availability is checked at validation and publish time), so also cancel scheduled ones through support if the cause is serious, and expect in-flight targets to fail with the platform's own error.

## 5. Platform outages

Symptoms: a platform's success rate drops, targets fail with `transient` classes, the log shows repeated retries for one platform.

1. Confirm on the platform's status page or developer community. Transient failures retry with exponential backoff (`publishing.retry_backoff_seconds`, default 30, doubling up to one hour) up to `publishing.max_attempts` (default 4); after that the target is `failed` with the platform's code and the user can retry it.
2. A failure during the post-creation call is never retried; it becomes `unknown` and is reconciled once the platform answers (section 3, step 3 for a manual re-check after recovery).
3. For a long outage, raise `publishing.max_attempts` and `publishing.retry_backoff_seconds` temporarily in **Settings** (the effect applies to new retries), or disable the platform for new publications (section 4, "Disabling"). Reset the values after the outage.
4. After recovery, ask affected users to use "Retry" on failed targets, or reprocess `unknown` targets. Credits were released on failure, so nothing is charged twice.
5. X: if calls fail with a usage-capped error, the prepaid balance is empty. Top up in the X developer console; failed targets can be retried by the users.
6. Meta: error subcodes for media fetch failures (`2207052`, `2207003`) point at the signed URL or the CDN, not at a Meta outage; check section 4 step 3.

## 6. Rate limit tuning

Three layers apply: the platform's own limits (read from responses and, for Instagram, Threads and TikTok, from the live quota), the Motionile throttle from the spec (`rate_limit_per_hour` and `rate_limit_per_day` per platform for every user together, `account_limit_per_day` per connected account), and the API limits of Motionile itself (`publishing.publish` 30 per hour per user).

- A target that exceeds a spec window is rescheduled for when the window frees a slot, without using an attempt, up to 48 times. It shows "waiting for the platform limit" and the code `platform_rate_limited`.
- To raise or lower a limit use `PATCH /v1/admin/publishing/specs/{platform}` with the current `version` and the new `rateLimitPerHour`, `rateLimitPerDay` or `accountLimitPerDay`. Values must be positive; the change is audited. Never raise a limit above what the platform documents or what your quota in the console shows:
  - YouTube: 100 uploads per day for the whole project until the audit grants more; raise `rate_limit_per_day` only with the quota shown in the Google console.
  - Instagram: the provider reads the live quota; `account_limit_per_day` is the documented 50.
  - TikTok: about 15 posts a day per creator; the init endpoint allows 6 per minute per token.
  - X: 100 posts per 15 minutes per user and 10000 per day per application.
  - LinkedIn: the only published figures are 150 requests per member per day and 100000 per application per day; read the real numbers in the developer portal analytics tab after a test call.
- The seed values for Meta hourly limits, LinkedIn, Blogger, Dev.to, Hashnode, WordPress and Ghost are conservative Motionile throttles, not platform limits. Loosen them one step at a time while watching the failure rate.
- The seed revision wins only when it is newer than the stored `seed_revision` and the spec was never edited by an admin (`version` 1). After an admin edit, later seed changes do not overwrite the spec; apply them through the editor.

## 7. Token and reconnect issues

| Symptom                                                                               | Cause                                                                                                                                           | Action                                                                                                                                   |
| ------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| Account status `expired`, reconnect email received                                    | The refresh was rejected, the token ended (LinkedIn after 60 days, Threads after 60 days unrefreshed), or a publish got an authentication error | The user opens Settings › Connections and reconnects. Nothing else is needed. The email is sent at most once per account every six hours |
| Account status `revoked`                                                              | The user removed Motionile on the platform, a Meta or Threads deauthorization callback arrived, or validation was rejected                      | The user reconnects. Tokens were deleted already                                                                                         |
| Targets fail with `scopes_missing` or `account_needs_reconnect`                       | The scope set in code changed after the account connected, or the account is not active                                                         | Reconnect; the new consent screen asks for the current scopes                                                                            |
| Connect fails with `platform_not_configured`                                          | No client ID and secret for the platform in this environment                                                                                    | Section 4 step 2                                                                                                                         |
| Connect fails with `platform_not_enabled`                                             | Spec disabled or one of the flags is off for the user                                                                                           | Section 4 step 5 and 6                                                                                                                   |
| Connect returns to the page with `result=failed&code=instagram_professional_required` | The Instagram account is personal, or its Page has no linked professional account                                                               | Tell the user to switch to a professional account and link it to a Facebook Page, then connect again                                     |
| OAuth callback shows `denied`                                                         | The user cancelled, or the platform denied a permission                                                                                         | Try again; for Meta check that the tester or live status of the app allows the account                                                   |
| Many accounts of one platform expire together                                         | The platform revoked the app, changed scopes, or a client secret changed                                                                        | Check the platform console and the secret in SSM; after fixing it users reconnect                                                        |
| Refresh keeps failing with transient errors                                           | The platform is down or the secret is wrong                                                                                                     | `refresh_failures` grows without expiring the account; see section 5                                                                     |

X refresh tokens are single use; if two refreshes ran at once the account would break. Refreshes are serialized per account in the service, so never run a second copy of the refresh task by hand.

## 8. Deletion requests

- A user disconnecting an account revokes the grant at the platform where an API exists (YouTube, X, TikTok) and deletes the credentials at once; the row stays with status `disconnected` so history still names it.
- Meta and Threads send signed callbacks when a user removes Motionile or requests deletion. The API verifies the signature with the app secret and revokes the matching accounts or erases their stored profile fields and credentials. A deletion request returns a confirmation code and a status page at `https://<WEB_DOMAIN>/legal/data-deletion?code=<code>` (the same data at `GET https://<API_DOMAIN>/v1/publishing/callbacks/data-deletion/<code>`). Each request is audited as `publishing.data_deletion_requested` with only the source and the account count. If a user cannot find the code, search the audit log for that action.
- A request that arrives by email (`privacy@motionile.com`) for a platform without a callback is handled by disconnecting the user's accounts from the admin user page or asking the user to disconnect; account deletion cancels the user's draft and scheduled publications at once and purges accounts and credentials after 30 days ([`../db/retention.md`](../db/retention.md)). A user cannot delete a video while one of its publications is scheduled or publishing (`409 job_has_active_publication`); ask them to cancel or wait.
- If a callback arrives with an invalid signature the API answers an error and logs `publishing.callback_rejected` with the reason only. Do not forward payloads. A flood of rejects usually means the wrong app secret is configured for the platform: compare the secret in SSM with the app console.

## 9. Secrets rotation hooks

| Secret                                                                                                                             | Where it lives               | Effect and procedure                                                                                                                                                                            |
| ---------------------------------------------------------------------------------------------------------------------------------- | ---------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `PUBLISHING_*_CLIENT_SECRET`, `PUBLISHING_FACEBOOK_APP_SECRET`, `PUBLISHING_THREADS_APP_SECRET`, `PUBLISHING_TIKTOK_CLIENT_SECRET` | SSM and the platform console | [secrets-rotation.md](secrets-rotation.md#11-publishing-client-secrets). Existing access and refresh tokens keep working for most platforms; the Meta and Threads secrets also verify callbacks |
| `ENCRYPTION_KEYS`                                                                                                                  | SSM                          | Lazy re-encryption of `account_credentials` ([secrets-rotation.md](secrets-rotation.md#4-encryption-key-ring-encryption_keys))                                                                  |
| User API keys and application passwords                                                                                            | `account_credentials`        | The user rotates them at the platform and pastes the new value (Settings › Connections › the account › "Validate now" after a reconnect with the new key). Operators cannot see or change them  |

After rotating a client secret, connect one test account of that platform and publish once ([publishing-smoke.md](publishing-smoke.md)).

## 10. Troubleshooting by code

| Code                                                                   | Meaning                                                                    | Action                                                                                |
| ---------------------------------------------------------------------- | -------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| `platform_not_enabled`, `platform_not_configured`                      | Availability, section 4                                                    | Enable or configure                                                                   |
| `platform_rate_limited`                                                | A Motionile window is full                                                 | Wait, or tune section 6                                                               |
| `worker_interrupted`                                                   | The worker stopped during the post-creation call                           | The target is `unknown`; section 3                                                    |
| `upload_session_expired`                                               | The platform dropped the upload session                                    | The engine checks `fetch_status`, then prepares again; no action                      |
| `rendition_failed`, `render_not_repeatable`                            | A render-only rendition failed, or the render used uploaded narration      | Retry the target once; otherwise ask the user to render that aspect from the job page |
| `hashnode_pro_required`                                                | The Hashnode publication has no Pro plan                                   | The user upgrades or uses another platform                                            |
| `instagram_professional_required`                                      | Account type                                                               | Section 7                                                                             |
| `privacy_forced_self_only`, `tiktok_commercial_content_requires_audit` | TikTok app not audited yet                                                 | Expected until the audit passes                                                       |
| `captions_scope_missing`, `thumbnail_unavailable`                      | YouTube warnings, not failures                                             | None; captions need a scope the product does not request                              |
| `etag_missing`, `signed_url_required`                                  | LinkedIn upload part without an ETag; a pull platform without a signed URL | Report to engineering with the publication ID                                         |
| `publishing_failed`                                                    | An unexpected error, scrubbed of details                                   | Check the logs for the target ID; report to engineering                               |
