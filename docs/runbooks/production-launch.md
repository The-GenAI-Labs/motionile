# Production launch

The owner's order of operations for taking Motionile live on `<PRODUCTION_DOMAIN>`. Each step names the commands or console path and the runbook that holds the detail; do them in this order, because later steps depend on values the earlier ones create. Staging must already run the release you are launching (every runbook below was done for staging first), and the go/no-go list in [go-live-checklist.md](go-live-checklist.md) is checked before step 12.

Conventions: run commands from the repository root with `export AWS_PROFILE=<AWS_PROFILE>` and `repo=<GITHUB_OWNER>/<GITHUB_REPOSITORY>`. Never commit `terraform.tfvars`, `infra/parameters/*.env` or plans.

**While GitHub Actions is unavailable** ([ADR 0093](../adr/0093-codebuild-delivery-and-production-first-launch.md)), production may launch before staging exists, and AWS CodeBuild replaces the workstation applies and the deploy workflows. Follow [codebuild-pipeline.md](codebuild-pipeline.md) for steps 1, 2 and 12: it seeds the account from `prod`, generates the keys, keeps the variables in `s3://<STATE_BUCKET_NAME>/config/production.tfvars` instead of `terraform.tfvars`, applies through the `motionile-infra` pipeline after a manual approval and deploys through the `motionile-production-release` pipeline. Wherever a step below runs `tofu ... apply`, edit and upload that file and start `motionile-infra` with `ACTION=apply` instead; wherever it mentions a GitHub environment or its required reviewers, the pipeline and its approval replace it ([codebuild-pipeline.md](codebuild-pipeline.md#what-replaces-the-github-variables-and-secrets)). Every other step is the same.

## 1. Apply production infrastructure

Follow [bootstrap-aws.md](bootstrap-aws.md#part-d-production), steps 22 to 24, with these production choices in `infra/aws/envs/production/terraform.tfvars` (the example file lists every variable):

| Variable                       | Production value                                                                                                                                                                                                                                                                                                         |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `instance_type`                | `c7i.2xlarge` (8 vCPU, 16 GiB); sizing in [performance.md](../performance.md#capacity)                                                                                                                                                                                                                                   |
| `enable_rds`                   | `false` for Neon (default). `true` creates RDS PostgreSQL 17 with `pg_stat_statements` preloaded, deletion protection, Performance Insights and `rds_backup_retention_days` (14) of point-in-time recovery; set `rds_instance_class` (`db.m7g.large`), `rds_multi_az` and `database_statement_cache_size = 100` with it. |
| `monthly_budget_usd`           | The monthly AWS budget, for example `600`                                                                                                                                                                                                                                                                                |
| `budget_email`                 | The address for budget emails (not a secret); defaults to `alert_email`                                                                                                                                                                                                                                                  |
| `llm_daily_spend_alarm_usd`    | At or below the runtime cap `limits.llm_daily_spend_micros_usd` divided by 1,000,000; `0` leaves the alarm off                                                                                                                                                                                                           |
| `ses_feedback_webhook_enabled` | `false` now; it becomes `true` in step 9                                                                                                                                                                                                                                                                                 |
| `enable_cdn`                   | `false` for the first apply; `true` in step 2 once the certificate exists                                                                                                                                                                                                                                                |

```bash
tofu -chdir=infra/aws/envs/production init -lockfile=readonly -backend-config=bucket=<STATE_BUCKET_NAME>
tofu -chdir=infra/aws/envs/production plan -out=production.tfplan
tofu -chdir=infra/aws/envs/production apply production.tfplan
tofu -chdir=infra/aws/envs/production output
```

Expected result: the apply succeeds and the outputs list `elastic_ip`, `dashboard_name` (`motionile-production-overview`), `budget_name` (`motionile-production-monthly`), `ses_feedback_topic_arn` and `github_environment_variables`. Then:

- Confirm the alert email subscription ([bootstrap-aws.md](bootstrap-aws.md#14-confirm-the-alert-email-subscription)) and the budget email address.
- Activate the cost allocation tag once per account: **Billing and Cost Management → Cost allocation tags → User-defined**, select `Environment`, **Activate**. The budgets filter on it; until it is active (it can take 24 hours to appear) they track nothing.
- Fill the GitHub `production` environment from `github_environment_variables` ([github-setup.md](github-setup.md#3-create-the-production-environment) and [step 4](github-setup.md#4-add-the-production-secret-and-variables)).

## 2. DNS and certificates

Follow [bootstrap-aws.md](bootstrap-aws.md#25-finish-production-with-the-staging-steps) items 1 to 5:

```bash
tofu -chdir=infra/aws/envs/production output -json dns_records
```

Create every record at the DNS provider (or set `manage_dns = true` with `route53_zone_id`): `api` and `mcp` A records to the Elastic IP, the ACM validation CNAME, the three SES DKIM CNAMEs, the MAIL FROM MX and SPF records and the DMARC record. Wait for `cdn.<PRODUCTION_DOMAIN>` to be `ISSUED` in ACM (us-east-1), set `enable_cdn = true`, apply again and add the `cdn` CNAME. Caddy obtains the Let's Encrypt certificates for `api` and `mcp` on the first deployment (step 12).

Check: `dig +short A api.<PRODUCTION_DOMAIN>` and `dig +short A mcp.<PRODUCTION_DOMAIN>` print the Elastic IP; `curl -sI https://cdn.<PRODUCTION_DOMAIN>/` returns `403`.

## 3. SSM secrets

Build `infra/parameters/production.env` with **new** production values for every `owner` row of `deploy/parameters.csv` that is required, plus the optional ones you use, and upload them ([bootstrap-aws.md](bootstrap-aws.md#19-store-the-secrets-in-ssm), [secrets-rotation.md](secrets-rotation.md#upload-owner-parameters)):

```bash
AWS_REGION=ap-south-1 infra/scripts/put-parameters.sh production infra/parameters/production.env
aws ssm get-parameters-by-path --region ap-south-1 --path /motionile/production --query 'Parameters[].Name' --output text | tr '\t' '\n' | sort
```

Phase 12 adds: `MCP_REQUEST_STATE_KEYS` (required; two or more comma-separated values from `openssl rand -base64 48`), and the optional `MCP_ALLOWED_ORIGINS`, `MCP_ALLOWED_HOSTS`, `MCP_MAX_REQUEST_BYTES`, `MCP_VERIFIED_CLIENT_IDS`, `SENTRY_DSN` and `SENTRY_TRACES_SAMPLE_RATE`. OpenTofu writes `SES_NOTIFICATIONS_TOPIC_ARN`, `METRICS_EMF_ENABLED=true` and `MCP_RESOURCE_URL=https://mcp.<PRODUCTION_DOMAIN>/mcp` itself. Check that the list contains every `required` name: `deploy.sh` stops with `missing required parameters` otherwise.

## 4. Vercel production domain and environment variables

Follow [vercel-setup.md](vercel-setup.md) steps 3 to 6 for the **Production** environment (branch `prod`): `NEXT_PUBLIC_SITE_URL`, `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_CDN_URL`, `NEXT_PUBLIC_TURNSTILE_SITE_KEY` (step 8), `API_INTERNAL_URL`, `CATALOG_REVALIDATION_SECRET`, `SHARE_INTERNAL_SECRET`, `ENABLE_EXPERIMENTAL_COREPACK`. Optional Phase 12 values: `NEXT_PUBLIC_SENTRY_DSN`, `NEXT_PUBLIC_ANALYTICS_SRC` with `NEXT_PUBLIC_ANALYTICS_WEBSITE_ID` (self-hosted Umami, cookieless) and `NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION`. Add `<PRODUCTION_DOMAIN>` (and `www` if used) under **Settings → Domains** for Production.

Check: `curl -sI https://<PRODUCTION_DOMAIN>` returns `200` with a `content-security-policy` whose `connect-src` contains `https://api.<PRODUCTION_DOMAIN>`, and **no** `x-robots-tag` header (only non-production deployments send `X-Robots-Tag: noindex, nofollow`); `curl -s https://<PRODUCTION_DOMAIN>/robots.txt` allows crawling and names the sitemap.

## 5. RDS or Neon production database with extensions

- **Neon:** follow [neon-setup.md](neon-setup.md) for the `production` project: history window (step 3), the extensions (step 4: `vector`, `citext`, `pgcrypto`, plus `CREATE EXTENSION IF NOT EXISTS pg_stat_statements;`), the pooled and direct URLs uploaded as `DATABASE_URL` and `DATABASE_DIRECT_URL` (steps 5 and 6) for the `motionile_app` login, and the owner as `DATABASE_MIGRATION_URL` ([database-roles.md](database-roles.md) section 1.2).
- **RDS** (the default, `enable_rds = true`): the instance exists after step 1. Follow [database-roles.md](database-roles.md#11-rds-production-and-staging-enable_rds--true) section 1.1: as the master user `motionile_admin` (password in the secret of `tofu output -raw database_master_secret_arn`, rotated by RDS) run `CREATE ROLE motionile WITH LOGIN CREATEROLE`, `GRANT motionile TO motionile_admin`, `ALTER DATABASE motionile OWNER TO motionile` and `ALTER SCHEMA public OWNER TO motionile`, create the extensions `vector`, `citext`, `pgcrypto` and `pg_stat_statements`, then create `motionile_app` as `motionile`, never as the master user, and never use the master user as the migration user. Check `SHOW shared_preload_libraries;` contains `pg_stat_statements` (reboot the instance once if the parameter group is still `pending-reboot`). Upload three URLs with `?sslmode=verify-full`: `DATABASE_URL` and `DATABASE_DIRECT_URL` as `motionile_app` (both the instance endpoint, RDS has no pooler) and `DATABASE_MIGRATION_URL` as `motionile`, which `put-parameters.sh` stores under `/motionile-deploy/production/`. The RDS certificate chains to the Amazon RDS CAs: both images carry the RDS global bundle at `/etc/motionile/certs/rds-global-bundle.pem`, downloaded from AWS at build time and pinned by sha256 (confirm the pin once with [database-roles.md](database-roles.md) section 1.4), and OpenTofu sets `DATABASE_CA_CERT_PATH` to it and `DATABASE_STATEMENT_CACHE_SIZE` to `100`, for the compose services and the ECS render task.

Check: `psql "<DIRECT_URL>" -c "SELECT extname FROM pg_extension ORDER BY 1;"` lists the four extensions (plus `plpgsql`).

## 6. Razorpay live keys, webhooks and real products

Follow [razorpay-setup.md](razorpay-setup.md#4-go-live-checklist-production) sections 4.1 to 4.4: activate the account, generate the live key pair, create the live webhook to `https://api.<PRODUCTION_DOMAIN>/v1/webhooks/razorpay` with its secret, upload `BILLING_RAZORPAY_KEY_ID`, `BILLING_RAZORPAY_KEY_SECRET` and `BILLING_RAZORPAY_WEBHOOK_SECRET` to `/motionile/production`, and create the real products and plans in the admin console after step 11. The live smoke test (4.5) runs in step 13.

## 7. OAuth apps' production redirect URIs

Follow [platform-applications.md](platform-applications.md) sections 4 (sign-in) and 8 (publishing) with the production values from its section 2: every app gets `https://api.<PRODUCTION_DOMAIN>/v1/auth/oauth/<provider>/callback` or `https://api.<PRODUCTION_DOMAIN>/v1/publishing/oauth/<platform>/callback`, the production privacy, terms and data deletion URLs, and its credentials go to `/motionile/production` ([platform-applications.md](platform-applications.md#11-where-credentials-go)).

## 8. Turnstile production keys

Follow [platform-applications.md](platform-applications.md#53-cloudflare-turnstile): a production widget for `<PRODUCTION_DOMAIN>`; `TURNSTILE_SECRET_KEY` to SSM, `NEXT_PUBLIC_TURNSTILE_SITE_KEY` to Vercel Production. Redeploy the web app afterwards (Vercel inlines `NEXT_PUBLIC_*` at build time).

## 9. SES production access with SPF, DKIM and DMARC

1. Follow [platform-applications.md](platform-applications.md#6-email-amazon-ses-production-access) to request production access for `ap-south-1`; the identity is `<PRODUCTION_DOMAIN>` with the configuration set `motionile-production`.
2. The records from step 2 provide DKIM (three CNAMEs `<token>._domainkey`), SPF on the MAIL FROM domain `mail.<PRODUCTION_DOMAIN>` (`v=spf1 include:amazonses.com -all` plus its MX) and DMARC (`_dmarc`, `v=DMARC1; p=quarantine; adkim=s; aspf=s`). Check: **SES → Identities → <PRODUCTION_DOMAIN>** shows DKIM "Successful" and MAIL FROM "Success".
3. After the first deployment (step 12) is healthy, subscribe the API to bounce and complaint notifications: set `ses_feedback_webhook_enabled = true` and apply. The endpoint `/v1/webhooks/ses` verifies the SNS signature and confirms the subscription itself.

   ```bash
   tofu -chdir=infra/aws/envs/production apply
   aws sns list-subscriptions-by-topic --region ap-south-1 \
     --topic-arn "$(tofu -chdir=infra/aws/envs/production output -raw ses_feedback_topic_arn)" \
     --query 'Subscriptions[].[Protocol,Endpoint,SubscriptionArn]' --output table
   ```

   Expected result: the `https` row has a full subscription ARN, not `PendingConfirmation`. Send a test to `bounce@simulator.amazonses.com` from **SES → Identities → Send test email** and check that the address appears in `email_suppressions`.

## 10. Platform flags for approved apps

For each publishing platform whose app review is approved ([platform-applications.md](platform-applications.md#12-tracking-table)), turn on `publishing.<platform>` and then `publishing.enabled` in **Admin → Flags** after step 11, as described in [publishing-operations.md](publishing-operations.md#4-enabling-a-platform-after-approval). Leave every other platform off; seeding never enables a flag.

## 11. Create the first super admin

After step 12 has deployed the API, register the owner account on `https://<PRODUCTION_DOMAIN>`, verify its email, then follow [bootstrap-admin.md](bootstrap-admin.md). Steps 6 (products) and 10 (flags) are done in the admin console after this.

## 12. First production deploy

1. Check every item of [go-live-checklist.md](go-live-checklist.md) that can be checked before launch.
2. Release the commit already running on staging ([github-setup.md](github-setup.md#release-procedure-develop-to-prod)):

   ```bash
   git fetch origin
   git push origin origin/develop:prod
   gh run watch "$(gh run list --repo "$repo" --workflow deploy-production.yml --limit 1 --json databaseId --jq '.[0].databaseId')" --repo "$repo" --exit-status
   ```

   For the very first release, start it manually instead to set the version explicitly: `gh workflow run deploy-production.yml --repo "$repo" --ref prod -f bump=auto` (the first version is `v1.0.0`).

3. Approve the `production` environment when the run waits. The run verifies the commit is on `develop` and deployed to staging, computes the version, promotes the images, deploys, checks `/health/ready` and the reported version, runs the smoke test, then tags the commit and publishes the GitHub Release ([deploy-and-rollback.md](deploy-and-rollback.md#releases-and-versions)).

Expected result: every job green, a tag `v1.0.0` on `prod` and a GitHub Release with notes.

Without GitHub Actions, start the `motionile-production-release` pipeline and approve it instead ([codebuild-pipeline.md](codebuild-pipeline.md#8-release)). Expected result: the execution `Succeeded` and `/health/live` reports `sha-<12 characters>`; no tag or GitHub Release is created until a release runs on Actions again.

## 13. Smoke checks

```bash
curl -fsS https://api.<PRODUCTION_DOMAIN>/health/live
curl -fsS https://api.<PRODUCTION_DOMAIN>/health/ready
curl -fsS https://mcp.<PRODUCTION_DOMAIN>/health/live
curl -fsS https://mcp.<PRODUCTION_DOMAIN>/.well-known/oauth-protected-resource
curl -fsS https://api.<PRODUCTION_DOMAIN>/.well-known/oauth-authorization-server
curl -sI https://api.<PRODUCTION_DOMAIN>/health/live | grep -i strict-transport-security
```

Expected result: both `/health/live` report the release (for example `{"status":"ok","version":"v1.0.0"}`), `/health/ready` reports `ok` for Postgres and Redis, both metadata documents are JSON with `https://` URLs on the production domains, and HSTS is present. Then, in a browser:

1. Sign up with a new account, verify the email (the message arrives, proving SES), sign in with Google, GitHub and Microsoft.
2. Buy the smallest credit pack with a real card and refund it ([razorpay-setup.md](razorpay-setup.md#45-first-live-smoke-test)); the credits appear and are clawed back.
3. Create a real video, play it, open its share page, publish it to one approved platform and open the live post.
4. Connect Motionile from Claude and from ChatGPT ([MCP integration page](https://<PRODUCTION_DOMAIN>/integrations/mcp)): a quick video, a reviewed video and a confirmed publish.
5. Open the dashboard `motionile-production-overview`: request, queue, job and render widgets show data (this proves the embedded metric extraction, see [alarms.md](alarms.md#where-the-numbers-come-from)). Force one alarm and check the email arrives:

   ```bash
   aws cloudwatch set-alarm-state --region ap-south-1 --alarm-name motionile-production-task-failures \
     --state-value ALARM --state-reason "Launch alarm test"
   ```

6. Check the admin console overview shows the release version.

Record the results in [go-live-checklist.md](go-live-checklist.md). If anything fails, follow [incident-response.md](incident-response.md) and, if needed, [deploy-and-rollback.md](deploy-and-rollback.md#roll-back-by-hand).
