# Go-live checklist

The go/no-go list for the production launch. Every box is the owner's to tick, with evidence (a link, a screenshot or a command output) in the launch issue. Launch only when every item is ticked or explicitly waived with a reason recorded in the issue. The order of operations is in [production-launch.md](production-launch.md).

## Release

- [ ] Every CI job is green on the release commit (`ci-ok` on the `develop` commit being pushed to `prod`): `gh run list --repo "$repo" --workflow ci.yml --commit <SHA>`.
- [ ] "Deploy staging" succeeded for the same commit, and staging reports the same `sha-<12>` version on `/health/live`.
- [ ] The production release run computed the expected version and passed the version check; the tag and GitHub Release exist.
- [ ] The migration checklist in [deploy-and-rollback.md](deploy-and-rollback.md#migration-safe-rollback-checklist) holds for the release.

## Drills

- [ ] Reliability scenarios run on staging with observed outcomes recorded: [reliability.md](../reliability.md#results).
- [ ] Rollback drill done within its target: [deploy-and-rollback.md](deploy-and-rollback.md#drill-roll-back-a-production-like-release-by-hand) and the automatic rollback drill above it.
- [ ] Backup and restore drill done, every measured RPO and RTO inside its target: [backups-and-restore.md](backups-and-restore.md#8-launch-restore-drill).
- [ ] A test incident followed [incident-response.md](incident-response.md#practise) end to end, with a mini postmortem.
- [ ] The launch load test passed its thresholds on staging, results recorded in [performance.md](../performance.md#results).

## Monitoring and alarms

- [ ] The alert email subscription of `motionile-production-alerts` is confirmed and a forced alarm (`set-alarm-state`) reached the owner's inbox.
- [ ] The dashboard `motionile-production-overview` shows data in every application widget (embedded metric extraction confirmed, see [alarms.md](alarms.md#where-the-numbers-come-from)), and `queue-metrics-missing` is `OK`.
- [ ] Every alarm is `OK` or `INSUFFICIENT_DATA` for a reason you understand: `aws cloudwatch describe-alarms --alarm-name-prefix motionile-production- --query 'MetricAlarms[].[AlarmName,StateValue]' --output table`.
- [ ] The budget `motionile-production-monthly` exists, the `Environment` cost allocation tag is active, and the budget email address is confirmed.
- [ ] `llm_daily_spend_alarm_usd` and the runtime cap `limits.llm_daily_spend_micros_usd` are set to launch values.
- [ ] Error tracking decision made: `SENTRY_DSN` and `NEXT_PUBLIC_SENTRY_DSN` set (and a test error seen in Sentry or GlitchTip), or deliberately left off.

## Safety, content credentials and media

- [ ] A child-safety provider is contracted and configured (`SAFETY_CHILD_SAFETY_PROVIDER` and its keys), or the launch accepts that every user image upload (avatars, logos, scene images, skill images) stays disabled with `image_uploads_unavailable` ([child-safety.md](child-safety.md)).
- [ ] The child-safety reporting owner is named and legal counsel confirmed every open item of [child-safety.md](child-safety.md#9-items-for-legal-counsel-to-confirm).
- [ ] ClamAV is healthy (`compose.sh ps clamav`), `malware-signatures-stale` is `OK`, and an EICAR upload built at runtime is refused with `upload_malware_detected` on production, then removed from the audit trail of the test account.
- [ ] Fail-closed holds: with `clamav` stopped for a minute, an upload is refused (`safety_unavailable`) instead of accepted, and `scanner-unavailable-malware` fires; then restart it.
- [ ] `brand_fonts` is seeded (`deploy.sh` runs `seed_brand_fonts`): **Admin → Fonts** lists the 19 curated fonts and none with a reserved font name is enabled.
- [ ] `runtime_assets` is seeded (`deploy.sh` runs `seed_runtime_assets`): **Admin → Runtime assets** lists the 17 CC0 starter assets with their licences, and `render.runtime_1_2_enabled` stays off until the owner has reviewed a runtime@1.2 render on staging.
- [ ] The `HF_TOKEN` secret of the `staging` environment belongs to the Hugging Face account that accepted the Llama 4 Community License ([github-setup.md](github-setup.md)), the API image passed the Prompt Guard parity gate (`parity.json` in the deploy-staging build log) and `safety.injection_model` names a model that passed.
- [ ] The C2PA signing certificate is installed (`PROVENANCE_CERT_CHAIN_PEM`) with `PROVENANCE_TRUST_ANCHORS_PEM` set to its root, its expiry is more than 90 days away, recent renditions are `c2pa_status = verified`, and a production rendition and poster verify in a public verifier ([content-credentials.md](content-credentials.md)). Record whether the certificate is on the C2PA trust list or still from the private CA.
- [ ] The TSA URL is the one the certificate's CA provides, or signing without a timestamp is a recorded decision.
- [ ] Pexels and Pixabay attribution is visible wherever stock results are shown ("Photos provided by Pexels", "Images and videos from Pixabay") and per-asset credits appear on the job and share pages.
- [ ] Image providers and their terms are approved by the owner (OpenAI organisation verification, the second provider or none) and listed as subprocessors in the privacy policy.
- [ ] "Built with Llama" is shown on the third-party notices page and the Llama 4 licence and NOTICE ship in the API image.

## Backups

- [ ] Neon history window (or RDS `rds_backup_retention_days`) matches the decision, and a point-in-time restore into a new branch or instance was done on production.
- [ ] The newest Redis backup in `s3://motionile-production-<ACCOUNT_ID>-backup/redis/production/` is less than 26 hours old.
- [ ] The newest EBS snapshot tagged `Snapshot=motionile-production-data` is less than 26 hours old.
- [ ] Media and state bucket versioning is `Enabled`.
- [ ] Every owner parameter has a current copy in the password manager (names checked against `deploy/parameters.csv`, never values in the issue).

## Legal and privacy

- [ ] Privacy policy reviewed by the owner's legal counsel (grievance contact, access, correction, erasure and grievance rights, retention, cookieless analytics statement).
- [ ] Terms of service reviewed.
- [ ] Data deletion page and the Meta and Threads data deletion callbacks reviewed.
- [ ] Refund and cancellation policy and contact details published as Razorpay requires.
- [ ] Only essential cookies and Turnstile are set (check the browser storage on the home page, sign-in and checkout); analytics, if enabled, is cookieless.

## Payments

- [ ] A Razorpay live-mode test payment succeeded, granted credits, and was then refunded successfully with the credits clawed back ([razorpay-setup.md](razorpay-setup.md#45-first-live-smoke-test)).
- [ ] The live webhook shows successful deliveries in the Razorpay dashboard, and `webhook-failures` is `OK`.
- [ ] Real products and plans exist in production and match the pricing page.

## Email, sign-in and bot protection

- [ ] SES production access granted; DKIM and MAIL FROM verified; DMARC published.
- [ ] The SES feedback subscription to `/v1/webhooks/ses` is confirmed and a simulator bounce landed in `email_suppressions`.
- [ ] Google, GitHub and Microsoft sign-in work on production with production redirect URIs.
- [ ] Turnstile production widget works on sign-up and the contact form.
- [ ] WhatsApp OTP template approved and a test OTP delivered.

## MCP

- [ ] The MCP connector was added from Claude and completed a quick video, a reviewed video and a confirmed publish.
- [ ] The MCP connector was added from ChatGPT and completed the same three journeys.
- [ ] `https://mcp.<PRODUCTION_DOMAIN>/.well-known/oauth-protected-resource` and `https://api.<PRODUCTION_DOMAIN>/.well-known/oauth-authorization-server` return the production URLs.

## Platform app reviews

One row per publishing platform; enable its flag only when the review is approved.

| Platform                           | App review status | Approved on | Flag `publishing.<platform>` on | Smoke post link |
| ---------------------------------- | ----------------- | ----------- | ------------------------------- | --------------- |
| YouTube                            | not submitted     |             | [ ]                             |                 |
| Facebook Pages                     | not submitted     |             | [ ]                             |                 |
| Instagram                          | not submitted     |             | [ ]                             |                 |
| Threads                            | not submitted     |             | [ ]                             |                 |
| LinkedIn (member)                  | not submitted     |             | [ ]                             |                 |
| LinkedIn Pages                     | not submitted     |             | [ ]                             |                 |
| X                                  | not submitted     |             | [ ]                             |                 |
| TikTok                             | not submitted     |             | [ ]                             |                 |
| Blogger                            | not submitted     |             | [ ]                             |                 |
| Dev.to, Hashnode, WordPress, Ghost | no review needed  |             | [ ]                             |                 |

- [ ] At least one approved platform published a real video end to end.

## Launch smoke checks

- [ ] Production is live on the production domains with valid TLS (`api`, `mcp`, `cdn`, web) and every health check is green.
- [ ] A real video was generated, played, shared and published to at least one approved platform.
- [ ] The admin console overview shows the release version; the first super admin exists and the role grant is in the audit log.
- [ ] Staging still sends `X-Robots-Tag: noindex, nofollow` and production does not; production `robots.txt` and `sitemap.xml` are correct; Search Console verified.

## Decision

| Date | Release | Decision (go / no-go) | Waived items and reasons | Owner |
| ---- | ------- | --------------------- | ------------------------ | ----- |
|      |         |                       |                          |       |
