# Infrastructure

Motionile runs one AWS environment per stage in `ap-south-1`, built from the same OpenTofu module. The web app runs on Vercel; Postgres runs on Neon (or RDS when `enable_rds` is set). This page describes the topology; the [runbooks](runbooks/) say how to build and operate it.

| Branch    | Environment  | Web                       | API and MCP                               |
| --------- | ------------ | ------------------------- | ----------------------------------------- |
| `develop` | `staging`    | Vercel, staging domain    | EC2 `motionile-staging`, `c7i.xlarge`     |
| `prod`    | `production` | Vercel, production domain | EC2 `motionile-production`, `c7i.2xlarge` |

The phase brief calls these branches `staging` and `main`; this repository names them `develop` and `prod`.

## Topology

The diagram shows every [scale-out flag](#scale-out-phase-20) off. With them on, `worker-render` runs as ECS tasks in the private subnets, Redis is ElastiCache there, AWS APIs are reached through interface endpoints, and `api` and `mcp` sit behind an Application Load Balancer with a REGIONAL WAF instead of the Elastic IP.

```mermaid
flowchart LR
    user([Browser])
    platforms([YouTube, Meta, LinkedIn, X, TikTok])

    subgraph vercel[Vercel]
        web[Next.js web app]
    end

    subgraph neon[Neon]
        pg[(PostgreSQL 17<br/>pooled and direct)]
    end

    subgraph aws_global[AWS global and us-east-1]
        cf[CloudFront cdn.domain]
        waf[WAF web ACL]
        acm[ACM certificate]
    end

    subgraph aws[AWS ap-south-1]
        subgraph vpc[VPC, two AZs]
            subgraph public[Public subnet]
                eip[Elastic IP]
                subgraph ec2[EC2 instance, Ubuntu 24.04]
                    caddy[Caddy TLS]
                    api[api]
                    mcp[mcp]
                    wd[worker-default]
                    wg[worker-generation]
                    wr[worker-render]
                    redis[(Redis AOF)]
                end
                data[(EBS data volume<br/>/srv/motionile/data)]
            end
            private[Private subnets<br/>reserved for RDS, ElastiCache, ECS]
            s3e[S3 gateway endpoint]
        end
        ecr[ECR motionile-api<br/>motionile-worker]
        media[(S3 media)]
        backup[(S3 backup)]
        ssm[SSM Parameter Store<br/>/motionile/env]
        ses[SES domain identity]
        cw[CloudWatch logs, metrics, alarms]
        sns[SNS alerts]
    end

    user --> web
    user -->|api, mcp| eip --> caddy
    caddy --> api & mcp
    user -->|signed cookies or URLs| cf
    waf --- cf
    acm --- cf
    cf -->|origin access control| media
    api & mcp & wd & wg & wr --> pg
    api & wd & wg & wr --> redis
    api & wd & wg & wr -->|SafeHttpClient| platforms
    api & wr -->|via S3 endpoint| s3e --> media
    redis -. daily backup .-> backup
    ec2 --> ecr
    ec2 --> ssm
    api & wd --> ses
    ec2 --> cw --> sns
    data --- redis
    data --- caddy
```

## Deployment flow

```mermaid
sequenceDiagram
    autonumber
    participant Dev as Merge into develop
    participant GH as GitHub Actions
    participant ECR as ECR (staging)
    participant EC2 as Staging instance
    participant Rev as Reviewer
    participant ECRP as ECR (production)
    participant EC2P as Production instance

    Dev->>GH: push
    GH->>GH: buildx api and worker, Trivy scan
    GH->>ECR: push :commit-sha
    GH->>EC2: OIDC role, open port 22 for runner IP
    GH->>EC2: rsync deploy/, deploy.sh commit-sha
    EC2->>EC2: render .env from SSM, migrate, compose up --wait
    EC2-->>GH: success, or rollback to previous tag and fail
    GH->>GH: revoke port 22, health checks, Playwright smoke
    Note over GH,EC2P: Release: fast-forward prod to the same commit
    GH->>GH: verify the commit is on develop and Deploy staging succeeded
    GH->>GH: git-cliff computes vMAJOR.MINOR.PATCH
    GH->>Rev: production environment approval
    Rev->>GH: approve
    GH->>ECR: verify :commit-sha exists
    GH->>ECRP: copy manifests (no rebuild)
    GH->>EC2P: same deploy steps as staging, RELEASE_VERSION=vX.Y.Z
    GH->>GH: annotated tag and GitHub Release with git-cliff notes
```

Releases follow [ADR 0057](adr/0057-release-versioning-and-observability.md): `prod` only moves by fast-forward to a commit that is on `develop` and was deployed to staging, the image is never rebuilt, and the version is computed from Conventional Commits, passed to the deploy as `RELEASE_VERSION`, reported by `/health/live` and the admin console, and recorded as an annotated tag after the deployment succeeded. Details in [deploy-and-rollback.md](runbooks/deploy-and-rollback.md#releases-and-versions).

## Components

| Concern             | Implementation                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Code                                                  |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------- |
| State               | S3 bucket with versioning, encryption, TLS-only policy; native S3 lockfile locking; one key per environment                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | `infra/aws/bootstrap`, `envs/*/backend.tf`            |
| Network             | VPC, two public and two private subnets, internet gateway, S3 gateway endpoint, rejected-traffic flow logs; one NAT gateway only with `render_on_ecs`; interface endpoints (KMS, SSM, ECR, Logs, monitoring, ECS agent) with private DNS and an account-only endpoint policy with `private_endpoints`                                                                                                                                                                                                                                                                                                         | `modules/network`                                     |
| Compute             | One EC2 instance, IMDSv2 hop limit 2 ([ADR 0011](adr/0011-imdsv2-hop-limit-two.md)), encrypted root and data volumes, daily snapshots, auto-recovery                                                                                                                                                                                                                                                                                                                                                                                                                                                          | `modules/compute`                                     |
| Bootstrap           | cloud-init installs Docker, the Compose plugin, AWS CLI, CloudWatch agent, fail2ban, unattended upgrades, the `deploy` user and systemd timers                                                                                                                                                                                                                                                                                                                                                                                                                                                                | `modules/compute/templates`                           |
| Images              | ECR `<env>/motionile-api` and `<env>/motionile-worker`, immutable tags, scan on push, keep 30 tagged, expire untagged after 7 days                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | `modules/registry`                                    |
| Media and backups   | Private buckets, ownership enforced, TLS only, SSE-S3, versioning, lifecycle rules (including `work/` and `voice/`), CORS for the web origin; `legal-hold/` denies reads, deletes and overwrites to every principal except the optional custodian roles ([child-safety.md](runbooks/child-safety.md))                                                                                                                                                                                                                                                                                                         | `modules/storage`                                     |
| CDN                 | CloudFront with OAC; `/media/*` signed cookies, `/share/*` signed URLs, everything else 403; range requests; HTTP/2 and HTTP/3; logs to the backup bucket                                                                                                                                                                                                                                                                                                                                                                                                                                                     | `modules/cdn`                                         |
| Edge protection     | WAF on CloudFront: IP reputation list, per-IP rate limit, `/media/*` referer rule, AWS core rule set (body and query string size rules in count mode, because signed media URLs carry long query strings) and known bad inputs, logs with cookies and query strings redacted. With `edge_load_balancer` a REGIONAL web ACL on the load balancer adds the IP reputation list, a per-IP rate limit (`edge_rate_limit_per_5_minutes`), the common rule set with the body rules counting only, and known bad inputs; without it the API and MCP limits are Caddy's `request_body` and the application rate limits | `modules/waf`                                         |
| Email               | SES identity with Easy DKIM, MAIL FROM, configuration set, bounces and complaints to a Standard SNS topic (signature version 2, publish limited to the configuration set) with an HTTPS subscription to `/v1/webhooks/ses` once `ses_feedback_webhook_enabled` is true                                                                                                                                                                                                                                                                                                                                        | `modules/email`                                       |
| Observability       | Log group, awslogs driver ([ADR 0012](adr/0012-container-logs-through-awslogs.md)), agent metrics, log metric filters, embedded-metric-format application metrics, the dashboard `motionile-<env>-overview`, alarms with runbook links ([alarms.md](runbooks/alarms.md)), the monthly budget, encrypted alert topic                                                                                                                                                                                                                                                                                           | `modules/observability`                               |
| CI access           | GitHub OIDC provider, one deploy role per environment trusting only that GitHub environment; while GitHub Actions is unavailable, the CodePipeline pipelines `motionile-infra` (bootstrap: read-only plan, manual approval, administrator apply of the saved plan) and `motionile-<env>-release` (`codebuild_pipeline`: manual approval, then the release), which build only commits on `prod` (`develop` for staging), the `motionile-ci` project and an alert on any CodeBuild call made outside the pipelines ([ADR 0093](adr/0093-codebuild-delivery-and-production-first-launch.md))                     | `modules/iam-github`, `modules/pipeline`, `bootstrap` |
| Configuration       | `/motionile/<env>/*` from the catalog `deploy/parameters.csv` ([ADR 0013](adr/0013-one-environment-module-and-parameter-catalog.md)); `/motionile-deploy/<env>/*` for the deploy-only parameters (the owner database URL and, for the CodeBuild release, `HF_TOKEN`, the deploy SSH key pair, the pinned host key and the CloudFront public key), readable only by the deploy roles ([ADR 0090](adr/0090-migration-owner-and-dml-only-runtime-role.md), [ADR 0093](adr/0093-codebuild-delivery-and-production-first-launch.md))                                                                               | `modules/secrets`, `deploy/scripts`                   |
| DNS                 | Route 53 records when `manage_dns` is true, otherwise every record as an output                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | `modules/dns`                                         |
| Content credentials | Asymmetric KMS key `ECC_NIST_P256` (`alias/motionile-<env>-content-credentials`) that the render worker calls through `kms:Sign` with `ECDSA_SHA_256` and `MessageType=DIGEST` only ([ADR 0074](adr/0074-c2pa-content-credentials-kms-signer-and-tsa-egress-exception.md))                                                                                                                                                                                                                                                                                                                                    | `modules/signing`                                     |
| Database            | Neon by default; optional RDS PostgreSQL 17 in the private subnets with `pg_stat_statements` preloaded, deletion protection and `rds_backup_retention_days` of point-in-time recovery                                                                                                                                                                                                                                                                                                                                                                                                                         | `modules/database`                                    |
| Render cluster      | With `render_on_ecs`: ECS cluster on an EC2 Auto Scaling group of ECS-optimized Amazon Linux 2023 hosts (capacity provider with managed scaling, termination protection and draining), the `worker-render` task definition and service, step scaling on `QueueDepth` (`Queue=render`, `Status=todo`), separate host, execution and task roles and the egress allowlist ([ADR 0082](adr/0082-render-egress-allowlist-and-task-role.md))                                                                                                                                                                        | `modules/render-cluster`                              |
| Cache               | With `managed_redis`: ElastiCache (`valkey` 8.2 by default, `redis` 7.1 optional) in the private subnets, TLS required in transit, encryption at rest, `noeviction`, Multi-AZ replica, daily snapshots; AUTH token from the owner parameter `REDIS_AUTH_TOKEN`, applied by `infra/scripts/set-redis-auth-token.sh`; `redis_cut_over` writes `REDIS_URL` and `REDIS_REQUIRE_TLS`                                                                                                                                                                                                                               | `modules/cache`                                       |
| Load balancer       | With `edge_load_balancer`: internet-facing ALB for `api` and `mcp` with the ACM certificate (DNS validated, created before the flag), `ELBSecurityPolicy-TLS13-1-2-Res-2021-06` (TLS 1.3 and 1.2 with ECDHE AES-GCM only), HTTP to HTTPS redirect, host rules to the `api` (`/health/ready`) and `mcp` (`/health/live`) target groups on Caddy's 8080 and 8081, invalid header dropping, access logs under `alb/` in the dedicated `<prefix>-alb-logs` bucket (30 days), REGIONAL WAF                                                                                                                         | `modules/edge`, `modules/waf`                         |

## Server layout

| Path                          | Contents                                                                                                                                              |
| ----------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/srv/motionile/bundle`       | The `deploy/` directory, synced on every deployment                                                                                                   |
| `/srv/motionile/.env`         | Rendered from SSM by `render-env.sh`, mode 600                                                                                                        |
| `/srv/motionile/.env.migrate` | The owner `DATABASE_MIGRATION_URL`, written by `deploy.sh` from its stdin for the `migrate` runs of one deployment and deleted when it ends, mode 600 |
| `/srv/motionile/state`        | `current-tag`, `previous-tag`, `current-release`, `previous-release`, `images.env` (image references and `RELEASE_VERSION`), `deploy.lock`            |
| `/srv/motionile/logs`         | `deploy.log`, shipped to CloudWatch                                                                                                                   |
| `/srv/motionile/data`         | EBS data volume: `redis/`, `caddy/data`, `caddy/config`                                                                                               |
| `/etc/motionile/environment`  | `MOTIONILE_ENVIRONMENT` and `AWS_REGION`, written by cloud-init                                                                                       |

## Observability, release and launch parameters

Phase 12 adds these to `deploy/parameters.csv`:

| Parameter                                                                                      | Source          | Meaning                                                                                                                                                                                                                                                                                            |
| ---------------------------------------------------------------------------------------------- | --------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `METRICS_EMF_ENABLED`                                                                          | infra (`true`)  | The API, MCP server and workers write CloudWatch embedded metric format lines to stdout; the awslogs driver ships them and CloudWatch extracts the metrics in `Motionile/<env>` ([alarms.md](runbooks/alarms.md#where-the-numbers-come-from)). No `cloudwatch:PutMetricData` permission is needed. |
| `SES_NOTIFICATIONS_TOPIC_ARN`                                                                  | infra           | The SES feedback topic; `/v1/webhooks/ses` rejects notifications from any other topic.                                                                                                                                                                                                             |
| `MCP_RESOURCE_URL`                                                                             | infra           | `https://mcp.<domain>/mcp`, the resource MCP tokens are bound to.                                                                                                                                                                                                                                  |
| `MCP_REQUEST_STATE_KEYS`                                                                       | owner, required | Secrets that seal MCP request state.                                                                                                                                                                                                                                                               |
| `MCP_ALLOWED_ORIGINS`, `MCP_ALLOWED_HOSTS`, `MCP_MAX_REQUEST_BYTES`, `MCP_VERIFIED_CLIENT_IDS` | owner, optional | MCP transport limits; Caddy reads `MCP_MAX_REQUEST_BYTES` too, so the proxy and the application enforce the same body limit.                                                                                                                                                                       |
| `SENTRY_DSN`, `SENTRY_TRACES_SAMPLE_RATE`                                                      | owner, optional | Error tracking with any Sentry-compatible backend (Sentry or GlitchTip); off while the DSN is unset, traces off by default, personal data scrubbed before sending.                                                                                                                                 |

`RELEASE_VERSION` is deliberately **not** a parameter: `deploy.sh` writes it to `/srv/motionile/state/images.env` from the version the workflow computed, so it always matches the images that run. `REDIS_MAXMEMORY` (default `1gb`) can be set in the same way as other Compose interpolation values if capacity planning changes it ([performance.md](performance.md#capacity)).

Containers receive the rendered `/srv/motionile/.env` through `env_file` in `deploy/compose.prod.yml` (`api`, `mcp`, `worker-default`, `worker-generation` and `migrate`), so every parameter in the catalog reaches the processes that read it; `worker-render` does not get the file and keeps its explicit minimal environment.

## Search and knowledge parameters

Web search and URL ingestion (Phase 10) add owner parameters to `deploy/parameters.csv`, uploaded with `infra/scripts/put-parameters.sh` like every other secret:

- `SEARCH_PROVIDER` (required): `tavily` or `exa`. `fake` is accepted only when `PROVIDERS_MODE=fake`, so a deployed environment cannot start with it.
- `SEARCH_TAVILY_API_KEY` or `SEARCH_EXA_API_KEY`: the key of the selected provider; the service refuses to start without it.
- `SEARCH_USER_AGENT` and `KNOWLEDGE_USER_AGENT` (optional): the identifying `User-Agent` of search fetches and of user-supplied URL fetches. Each must name a contact URL as `(+https://...)`; the default is `MotionileBot/1.0 (+https://motionile.com/bot)`.

`KNOWLEDGE_ALLOW_PRIVATE_FETCH_FOR_TESTS` exists only for the local and CI stacks, where URL ingestion must reach a fixture server; the settings reject it unless the environment is `local` or `ci` and `PROVIDERS_MODE` is `fake`, `deploy/compose.prod.yml` hard-codes it to `"false"` (it is not interpolated from the host), it reaches only the fixture origin `http://127.0.0.1:8765`, and it is not in the catalog. The instance needs no new network path: both fetch kinds leave through `SafeHttpClient` over HTTPS, and the allow and block lists for search domains are runtime settings (`search.domain_allowlist`, `search.domain_blocklist`), not parameters.

The Phase 10 migration needs pgvector 0.8.0 or newer on the database (Neon ships 0.8.x; the local and CI image is `pgvector/pgvector:0.8.7-pg17-trixie`) and stops with a clear error otherwise.

## Safety, media and provenance parameters

Phase 13 adds the `clamav` service and these rows to `deploy/parameters.csv` ([safety.md](safety.md), [ADR 0064](adr/0064-upload-scanning-order-clamav-and-sandboxed-parsing.md), [ADR 0074](adr/0074-c2pa-content-credentials-kms-signer-and-tsa-egress-exception.md)):

| Parameter                                                                                                                         | Source          | Meaning                                                                                                                                                                                                                                                                      |
| --------------------------------------------------------------------------------------------------------------------------------- | --------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `PROVENANCE_SIGNER`, `PROVENANCE_KMS_KEY_ARN`                                                                                     | infra, required | `kms` and the ARN of the content credentials key in `modules/signing`.                                                                                                                                                                                                       |
| `PROVENANCE_CERT_CHAIN_PEM`                                                                                                       | owner, required | The signing certificate chain, leaf first, stored on one line with `\n` escapes because `render-env.sh` refuses multi-line values. A private CA chain until the C2PA conformance programme issues a trusted one ([content-credentials.md](runbooks/content-credentials.md)). |
| `PROVENANCE_TSA_URL`, `PROVENANCE_TRUST_ANCHORS_PEM`                                                                              | owner, optional | The RFC 3161 timestamp URL of the certificate's CA and the roots the round-trip verification trusts.                                                                                                                                                                         |
| `SAFETY_CHILD_SAFETY_PROVIDER`, `SAFETY_HIVE_CSAM_KEY`, `SAFETY_HIVE_CALLBACK_SECRET`                                             | owner, optional | The child-safety scanner. `none` (the default) keeps every user image upload disabled in production ([child-safety.md](runbooks/child-safety.md)).                                                                                                                           |
| `SAFETY_MODERATION_MODEL`, `SAFETY_INJECTION_THREADS`, `SAFETY_CLAMD_TIMEOUT_SECONDS`, `SAFETY_PARSER_*`                          | owner, optional | Tuning with safe defaults. A moderation snapshot change needs a full safety eval run.                                                                                                                                                                                        |
| `IMAGES_OPENAI_MODEL`, `IMAGES_SECOND_PROVIDER`, `IMAGES_BFL_API_KEY`, `IMAGES_GEMINI_API_KEY`, `IMAGES_COST_FALLBACK_MICROS_USD` | owner, optional | Scene image generation; the OpenAI key is the existing `OPENAI_API_KEY`.                                                                                                                                                                                                     |
| `STOCK_PIXABAY_API_KEY`, `STOCK_PEXELS_API_KEY`                                                                                   | owner, optional | Stock search skips a provider whose key is unset.                                                                                                                                                                                                                            |

Values that must not differ by environment are fixed in `deploy/compose.prod.yml` instead of parameters: `SAFETY_FAIL_CLOSED=true`, `SAFETY_MODERATION_PROVIDER=openai`, `SAFETY_INJECTION_MODEL_DIR=/opt/models/prompt-guard-2`, `SAFETY_CLAMD_HOST=clamav`, `SAFETY_CLAMD_PORT=3310` for the service containers, and `PROVENANCE_ENABLED=true` for `worker-render`, which receives the `PROVENANCE_*` values explicitly because it never reads the env file.

**ClamAV.** `clamav/clamav:1.5.4-debian` pinned by digest, on the backend network without a published port, signatures on the named volume `clamav-db` (root volume, not snapshotted), `CLAMD_CONF_StreamMaxLength=64M` and `CLAMD_CONF_AlertExceedsMax=yes`, `FRESHCLAM_CHECKS=6`, a 4 GiB memory limit in production and the image's `clamdcheck.sh` health check with a 10-minute start period. It runs the image's root entrypoint, which rewrites `clamd.conf` from the `CLAMD_CONF_*` variables and then drops to the `clamav` user, with every capability dropped except `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `SETGID` and `SETUID`. `deploy.sh` waits up to `DEPLOY_SCANNER_WAIT_TIMEOUT_SECONDS` (900 s) for it to be healthy before it starts the application. The staging host (`c7i.xlarge`, 8 GiB) runs it next to a 6 GiB `worker-render`; whether to upsize staging or move the scanner is owner decision 7. Locally it is behind the Compose profile `scanning`; fake mode uses the fake scanner unless `SAFETY_CLAMD_HOST=clamav` is set.

**Prompt Guard model.** The API image carries `/opt/models/prompt-guard-2` built by the Dockerfile stages `promptguard-onnx` and `promptguard-export` when the build argument `PROMPTGUARD_SOURCE=export` and the BuildKit secret `HF_TOKEN` are given (deploy-staging always, CI when the secret is available). Without them the image has an empty directory that only `PROVIDERS_MODE=fake` accepts; deployed services refuse to start with it.

## Logging inventory

Every log Motionile writes, at each layer (ASVS V16.1.1). Application logs are structlog JSON lines on stdout with `event`, `level`, `timestamp` and `request_id`; the redaction processor of `core/logging.py` replaces sensitive keys (passwords, tokens, secrets, codes, cookies, contacts, payment fields) and token-shaped values with `[REDACTED]` before anything is written, and Sentry events use the same rules. No log line carries a password, code, token, API key, cookie, contact value, prompt text or provider payload.

| Layer and source                                     | Events                                                                                                                                                                                                                                                                   | Fields                                                                                                                                                                         | Destination                                       | Retention                                                                      | Access                                                        |
| ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------- | ------------------------------------------------------------------------------ | ------------------------------------------------------------- |
| Caddy (`proxy`)                                      | TLS and proxy errors                                                                                                                                                                                                                                                     | Host, upstream, error                                                                                                                                                          | awslogs `/motionile/<env>`                        | `log_retention_days` (30)                                                      | IAM on the log group; the owner and on-call                   |
| API and MCP access (`core/middleware/access_log.py`) | `http.request` per request                                                                                                                                                                                                                                               | Method, path with OAuth callback queries removed, route, status, duration, client IP, request ID                                                                               | awslogs `/motionile/<env>`                        | 30 days                                                                        | As above                                                      |
| Authorization denials (`core/security/denials.py`)   | `authz.denied` from `RequirePermission` (`permission_denied`, `mfa_enrollment_required`, `unauthenticated`) and from the MCP scope checks in `mcp/http.py`, `mcp/server.py` and `confirmation_router.py` (`insufficient_scope`), at warning level                        | Reason, route (`METHOD /v1/...` template or `mcp <method> <name>`), principal kind, user ID, permission or required and missing scopes, MCP client ID and grant ID, request ID | awslogs `/motionile/<env>`                        | 30 days                                                                        | As above                                                      |
| Application events (API, MCP, workers)               | Module events such as `mcp.tool_call`, `auth.password_breach_check_unavailable`, `auth.rejection_audit_unavailable`, task failures, provider outages, safety `unavailable` verdicts                                                                                      | Codes, IDs, counts and durations only                                                                                                                                          | awslogs `/motionile/<env>`                        | 30 days                                                                        | As above                                                      |
| Metrics (`core/metrics.py`)                          | Embedded metric format lines                                                                                                                                                                                                                                             | Bounded dimensions only (service, route template, outcome, queue)                                                                                                              | awslogs, extracted into `Motionile/<env>` metrics | Log lines 30 days; metrics per CloudWatch                                      | As above; dashboards in `infra/aws/modules/observability`     |
| Audit log (`modules/audit`)                          | Security and business actions: `auth.*` (sign-in, refresh, reuse, revocation, `mfa.*`, `reauthenticated`, `reauthentication_failed`, every rejected auth route), `users.*`, `moderation.*`, `billing.*`, `publishing.*`, MCP writes with actor `mcp_client` or `api_key` | Action, actor type and user, target, request ID, IP, user agent, metadata without secrets                                                                                      | Postgres `audit_log`, append-only by trigger      | 2 years online, billing entries 8 years ([`db/retention.md`](db/retention.md)) | `audit.read` holders in the admin console; database operators |
| Safety decisions (`modules/safety`)                  | `moderation_events` per check                                                                                                                                                                                                                                            | Subject type, verdict, scores, at most a 200-character excerpt where the schema allows                                                                                         | Postgres, append-only                             | [`db/retention.md`](db/retention.md)                                           | `safety.review` holders                                       |
| Host (CloudWatch agent)                              | The host log files of `local.host_log_files` (`host/<instance>/<stream>`), memory and disk metrics                                                                                                                                                                       | Host fields                                                                                                                                                                    | The same `/motionile/<env>` log group             | 30 days                                                                        | IAM                                                           |
| VPC flow logs (`modules/network`)                    | Accepted and rejected flows                                                                                                                                                                                                                                              | Addresses, ports, action                                                                                                                                                       | CloudWatch                                        | `flow_log_retention_days` (30)                                                 | IAM                                                           |
| WAF (`modules/waf`)                                  | CloudFront web ACL matches                                                                                                                                                                                                                                               | Rule, action, request metadata                                                                                                                                                 | CloudWatch                                        | 30 days                                                                        | IAM                                                           |
| Error tracking (optional `SENTRY_DSN`)               | Unhandled exceptions                                                                                                                                                                                                                                                     | Stack frames without local variables, bodies or personal data, scrubbed with the redaction rules                                                                               | The configured Sentry-compatible backend          | The backend's setting                                                          | The owner                                                     |
| Web app (Vercel)                                     | Build and function logs; browser errors only with `NEXT_PUBLIC_SENTRY_DSN`                                                                                                                                                                                               | No tokens; the browser never sees them                                                                                                                                         | Vercel, optional Sentry                           | Vercel plan                                                                    | The owner                                                     |

`authz.denied` and the `auth.*.rejected` audit entries are the signal for authorization probing; the access log alone records 401 and 403 by status. Log groups are not immutable (ASVS V16.4.2 is an accepted partial); `audit_log` is append-only by trigger.

## Security boundaries

- No secret is stored in code, OpenTofu state, logs or workflow output. Secrets are SecureString parameters uploaded by the owner, and GitHub holds only the SSH deploy key and `HF_TOKEN`, the build secret that downloads the Prompt Guard weights (never written into an image layer). The CodeBuild release reads the same two from `/motionile-deploy/<env>/` instead, and its projects hold no secret in their environment variables ([ADR 0093](adr/0093-codebuild-delivery-and-production-first-launch.md)).
- Port 22 is closed. Deployments open it for the runner's or the CodeBuild build's IP and always revoke it; every CodeBuild release first revokes any `codebuild-*` rule left behind, and the `motionile-<env>-ssh-rule-sweeper` function revokes those older than the release timeout every 15 minutes; humans use Session Manager.
- The GitHub deploy role can push to its environment's repositories and change only port 22 on its environment's security group. Production's role can also read staging's repositories to promote images.
- The CodeBuild release role shares those statements (`shared_policy_json` of `modules/iam-github`) and adds only its log group, `UseConnection` on the one CodeConnections connection for this repository, reading its pipeline artifacts, reading `DATABASE_MIGRATION_URL`, `HF_TOKEN`, `DEPLOY_SSH_PRIVATE_KEY`, `DEPLOY_SSH_KNOWN_HOSTS` and the image trust records, creating `DEPLOY_SSH_KNOWN_HOSTS` and the trust records only without `Overwrite`, the instance's console output, listing the security group rules, the builds and the project of `motionile-ci` and `sbom/` of its artifact bucket, whose policy denies writes and deletes to everyone else but the account root. The `motionile-infra-plan` role has `ReadOnlyAccess` and the state lock, with explicit denies on `kms:Decrypt` outside S3, deploy and owner parameters, objects outside the state and artifact buckets, log reads, secret values, image layers, console output and function code; the `motionile-infra-apply` role has `AdministratorAccess` and runs only after a manual approval, on the plan artifact whose digest was approved. The `motionile-<env>-smoke` role, which runs the Playwright smoke test, writes only its logs. Every role trusts only its service for its own project, pipeline, function or schedule and account.
- The instance role can only pull its images, read its parameters, use its two buckets (never `legal-hold/` reads or deletes), sign content-credential digests with its KMS key, send from its SES identity and write its logs. The role is shared by every container, so the signing key is not isolated from the render worker host process; the browser sandbox itself has no network or credentials.
- With `render_on_ecs` the instance role loses `kms:Sign`: only the render task role signs, and it can reach only its media prefixes and the key, while the execution role reads only the render task's parameters. Render tasks get their own security group with no ingress and egress only to the endpoints, S3, Redis, Postgres and the listed provider and TSA addresses, through one NAT gateway ([ADR 0082](adr/0082-render-egress-allowlist-and-task-role.md)).
- With `edge_load_balancer` the instance has no public 80 or 443; only the load balancer security group reaches Caddy on 8080 and 8081.
- With `redis_cut_over` every process speaks TLS to ElastiCache with certificate and host name verification and refuses a plain `redis://` URL (`REDIS_REQUIRE_TLS`).
- Media is reachable only through CloudFront with a valid signature; the bucket policy trusts only that distribution.
- Generated compositions run in a Chromium sandbox inside `worker-render`, a non-root, read-only container with a single capability (`SYS_CHROOT`), no network access for the page and Playwright's seccomp profile ([ADR 0026](adr/0026-render-sandbox-design.md)).

## Media delivery

The media bucket holds several kinds of object under separate prefixes. Only `media/` and `share/` are reachable through CloudFront.

| Prefix                                 | Contents                                               | CDN | Lifecycle                                                                         |
| -------------------------------------- | ------------------------------------------------------ | --- | --------------------------------------------------------------------------------- |
| `media/u/<userId>/renders/<renderId>/` | Renditions, posters, subtitles, audio, composition     | yes | Kept; noncurrent versions follow `noncurrent_version_retention_days`              |
| `share/`                               | Objects published through signed share URLs            | yes | Kept                                                                              |
| `work/renders/<renderId>/`             | Render checkpoints and intermediate files              | no  | Expire after 7 days; old versions and delete markers removed within a day         |
| `voice/u/<userId>/<voiceId>/`          | Voice samples and the consent recording                | no  | Noncurrent versions removed after 1 day, so a deleted sample is gone within a day |
| `knowledge/u/<userId>/<sourceId>/`     | Uploaded knowledge documents ([rag.md](rag.md))        | no  | Kept until the user deletes the source or the account is purged                   |
| `tts/`, `music/`, `voice-preview/`     | Cached narration, licensed tracks, voice preview clips | no  | Kept; the application prunes `tts/` ([audio.md](audio.md))                        |
| `tmp/`                                 | Temporary uploads                                      | no  | Expire after 1 day                                                                |

Incomplete multipart uploads are aborted after 1 day in every prefix.

How the CDN keeps the private prefixes private:

- The distribution has two cache behaviors, `/media/*` and `/share/*`, both with a trusted key group, `https-only` viewers and the `GET`, `HEAD` and `OPTIONS` methods. The default behavior answers 403 from a CloudFront function, so no other path reaches the origin.
- The bucket policy lets only this distribution read, and only `media/*` and `share/*` ([ADR 0028](adr/0028-media-delivery-and-microphone-policy.md)). Even a request that got past the default behavior could not read `work/`, `voice/`, `tts/`, `music/` or `voice-preview/`.
- Cookies are signed per user for `https://cdn.<domain>/media/u/<userId>/*`. The key group trusts every public key in `cloudfront_public_keys`, which is how rotation works ([secrets-rotation.md](runbooks/secrets-rotation.md#5-cloudfront-signing-key-pair)).
- Range requests work for seeking. The cache policy needs no `Range` handling because CloudFront serves ranges itself; `Range` is an allowed request header and `Accept-Ranges`, `Content-Length` and `Content-Range` are exposed to the web origin.
- The instance role reads, writes and deletes every prefix of the media bucket (`ReadWriteObjects` on `<bucket>/*` and `ListBucket` on the bucket). The API and `worker-render` share that role.

`MEDIA_DELIVERY_MODE` is written by OpenTofu: `cloudfront` when `enable_cdn` is true, `presigned` otherwise. In `presigned` mode the API returns per-asset presigned S3 URLs, which rely on the bucket CORS rule for the web origin.

## Render worker

`worker-render` runs generated HTML in Chromium and encodes with ffmpeg. Its container settings in `deploy/compose.yml`:

| Setting                                              | Why                                                                                                                                                                                                                                                                                                                                                    |
| ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `user: 10001:10001`                                  | Chromium's own sandbox needs a non-root user                                                                                                                                                                                                                                                                                                           |
| `security_opt: seccomp=seccomp/playwright.json`      | Docker's default profile plus permission to create user namespaces, which the Chromium sandbox needs. Copied unchanged from Playwright's `utils/docker/seccomp_profile.json`                                                                                                                                                                           |
| `security_opt: no-new-privileges:true`               | No privilege gain through setuid binaries                                                                                                                                                                                                                                                                                                              |
| `cap_drop: [ALL]` and `cap_add: [SYS_CHROOT]`        | All capabilities are dropped except `SYS_CHROOT`. Docker-style seccomp profiles allow `chroot` only for a container that holds it, and Chromium's sandbox calls `chroot` inside its own user namespace, so without it the zygote dies. The capability is not usable for anything else because the container is non-root and `no-new-privileges` is set |
| `read_only: true` with `tmpfs` at `/tmp` and `/work` | The image is immutable. `/tmp` (512 MB) holds the Chromium profile and `HOME`; `/work` (4 GB, owned by the app user) is `RENDER_WORK_DIRECTORY`; both vanish when the container stops                                                                                                                                                                  |
| `shm_size: 1gb`                                      | Chromium's renderer shared memory, instead of the weaker `--ipc=host`                                                                                                                                                                                                                                                                                  |
| `mem_limit` and `memswap_limit: 6g`                  | A runaway render is killed alone. The tmpfs mounts and shared memory count towards this limit                                                                                                                                                                                                                                                          |
| `pids_limit: 1024`                                   | Bounds fork bombs from the browser or ffmpeg                                                                                                                                                                                                                                                                                                           |
| `init: true`                                         | Reaps Chromium and ffmpeg children                                                                                                                                                                                                                                                                                                                     |

Chromium is never started with `--no-sandbox`, and the container is never privileged or AppArmor-unconfined. `api`, `mcp`, `worker-default` and `migrate` also drop all capabilities and set `no-new-privileges`; `proxy` and `redis` do not, because their entrypoints need `NET_BIND_SERVICE` and `CHOWN`, `SETUID` and `SETGID`.

The seccomp file travels with the rest of `deploy/` (the deploy workflow rsyncs the whole directory to `/srv/motionile/bundle`). Compose reads it relative to the project directory, so `seccomp/playwright.json` resolves to `/srv/motionile/bundle/seccomp/playwright.json` in production and to `deploy/seccomp/playwright.json` locally and in CI.

### Host requirements

- Ubuntu 24.04 restricts unprivileged user namespaces with AppArmor (`kernel.apparmor_restrict_unprivileged_userns=1`). The restriction hits processes that have no AppArmor profile. Containers keep Docker's `docker-default` profile, which allows user namespaces, so the instance needs no sysctl change. cloud-init installs the current `docker-ce` from Docker's apt repository; keep it current, because an older `docker-default` may lack the `userns` rule.
- If Chromium reports `No usable sandbox` in `worker-render`, follow [Check the render sandbox](runbooks/access-and-operations.md#7-check-the-render-sandbox). The last resort there is the host sysctl, which weakens a kernel default for every process on the instance and belongs in the operations log.
- GitHub-hosted `ubuntu-24.04` runners run Chromium without a profile in the integration tests, so the `setup` action with `render: "true"` sets the sysctl to `0` on the runner, for that job only.
- Sizing: a render may use up to the 6 GB limit (browser, tmpfs and shared memory). Keep the instance at 8 GB of memory or more; production's `c7i.2xlarge` has 16 GB.

### Software WebGL

Compositions that load `three` or `pixi` (`runtime@1.2`) need WebGL 2. The instances have no GPU, so `worker-render` starts a second Chromium with `--use-angle=swiftshader --use-gl=angle --enable-unsafe-swiftshader`, which renders WebGL on the CPU through ANGLE and SwiftShader, inside the same container and sandbox ([`render.md`](render.md) section 5b.9, threat model row R-10). The worker logs `render.webgl_probe` with the renderer string when that browser first starts; a host without WebGL 2 fails such renders with `webgl_unavailable`. WebGL pages are capped by `RENDER_WEBGL_PARALLEL_PAGES` (2) and by available memory over `RENDER_WEBGL_PAGE_MEMORY_MB` (512), so a WebGL render uses fewer cores than a plain one. No instance or container setting changed for this.

### GPU worker option (not provisioned)

If the benchmark of [`render.md`](render.md) section 16.1 shows that 3D on SwiftShader is too slow on the staging host, `worker-render` can move to a GPU host. Nothing below exists today; it is the plan for that change.

- **Host.** A GPU instance type (an NVIDIA G-family instance) for `worker-render` only, preferably as its own capacity provider of the render cluster ([Scale-out](#scale-out-phase-20)), so the API and the other workers stay on CPU instances. The OpenTofu change lives in `infra/aws` like every other resource, with a runbook update in the same pull request.
- **Image and container.** The NVIDIA driver's user-space GL and Vulkan libraries in the `motionile-worker` image, and GPU device access for the container (the NVIDIA container toolkit). Device access is a new privilege for the sandbox container and needs a security review; the non-root user, read-only filesystem, seccomp profile, dropped capabilities and `no-new-privileges` stay.
- **Chromium switches.** The WebGL browser would use the hardware path that Chrome documents for GPU testing on Linux (`--use-angle=vulkan --enable-features=Vulkan --disable-vulkan-surface`, https://developer.chrome.com/blog/supercharge-web-ai-testing, checked 2026-11-08) instead of `--enable-unsafe-swiftshader`. Today `WEBGL_LAUNCH_ARGS` is a constant in `engine/render/sandbox.py`, so the switches would become part of `RenderEngineConfig` with a setting. That article also passes `--no-sandbox`; that switch is never copied. The probe must report a GPU renderer, not SwiftShader, and the render must fail closed otherwise.
- **Determinism.** GPU output can differ between GPU models and driver versions, so the instance type and driver are pinned, the WebGL goldens are re-checked on that host, and renders of one job never mix GPU and CPU hosts.
- **Capacity.** `RENDER_WEBGL_PARALLEL_PAGES` and `RENDER_WEBGL_PAGE_MEMORY_MB` are re-measured on the GPU host, and the library weights are re-measured from its benchmark.

## Scale-out (Phase 20)

Four flags of the `environment` module move parts of the single host onto managed services. They default to `false`, are independent except where noted, and are applied by the owner in the order of [runbooks/scale-out.md](runbooks/scale-out.md), which also has the cut-over and the rollback of each.

| Flag                                   | Turns on                                                                                                                                                                  | Fixed cost added per environment (ap-south-1)                                                |
| -------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| `private_endpoints`                    | Nine interface endpoints in two subnets                                                                                                                                   | 18 endpoint-hours per hour plus data processed                                               |
| `managed_redis`, then `redis_cut_over` | ElastiCache with a replica; then every process uses it                                                                                                                    | Two `cache.t4g.small` nodes by default                                                       |
| `render_on_ecs`                        | `worker-render` as an ECS service on its own hosts, scaled 1 to 4 by queue depth by default, and Route 53 Resolver query logging for the VPC; needs the three flags above | One NAT gateway, `render_min_tasks` hosts of `render_instance_type`, DNS query log ingestion |
| `edge_load_balancer`                   | ALB and REGIONAL WAF in front of `api` and `mcp`; Caddy switches to `Caddyfile.edge`                                                                                      | One ALB, one web ACL with four rules                                                         |

**Render task.** The ECS task mirrors the Compose `worker-render`: the same command (`--queues=render --concurrency=1`), user `10001:10001`, read-only root file system, all capabilities dropped except `SYS_CHROOT`, `/tmp` (512 MB) and `/work` (4 GB) as tmpfs, 1 GB `/dev/shm`, a 6 GB hard memory limit without swap, `nproc` 1024, `initProcessEnabled`, and a 600-second `stopTimeout` with `--shutdown-graceful-timeout=570`. It is never privileged: the hosts set `ECS_DISABLE_PRIVILEGED=true`, the deploy role may register the family only with `ecs:privileged=false`, and `deploy-render-ecs.sh` refuses a privileged revision. The hosts install Playwright's seccomp profile as the Docker default with `no-new-privileges`, block the instance metadata service for tasks (`ECS_AWSVPC_BLOCK_IMDS`), and enable user namespaces only if the AMI disables them. The task never reads the rendered env file: plain settings come from OpenTofu outputs and secrets are injected from the named SSM parameters by the ECS agent. Logs go to the environment log group under `containers/render/`, where the embedded metric lines are extracted as before.

**Deployments.** OpenTofu registers the first task definition from `render_image_tag` and ignores later revisions. Each deploy runs `deploy.sh` on the instance (which keeps the Compose `worker-render` at zero while `RENDER_ON_ECS` is true), then `deploy/scripts/deploy-render-ecs.sh` from the workflow, which registers a revision with the new image and `RELEASE_VERSION` and waits for the service; the deployment circuit breaker rolls back a revision whose tasks fail.

**Without any flag.** Two security controls apply from the first apply of this code. The S3 gateway endpoint, which serves both route tables and therefore the application instance too, allows any action only on buckets of this account (`aws:ResourceAccount`) and otherwise only `s3:GetObject` on the AWS-owned buckets the hosts download from: ECR layers, the Amazon Linux 2023 repositories (the render hosts run the ECS-optimized AL2023 AMI; the application instance runs Ubuntu, whose mirrors are not S3), the CloudWatch agent package and the SSM agent buckets of the region. A bucket of another account in the region cannot be read or written from the VPC. The load balancer access log bucket `<prefix>-alb-logs` exists (private, SSE-S3, versioned, 30-day expiry); only Elastic Load Balancing may write to it, only under `alb/AWSLogs/<account>/`, and no application role can read it.

**DNS.** Security groups do not see queries to the Route 53 Resolver, so the render egress allowlist cannot stop DNS tunnelling. With `render_on_ecs`, Resolver query logging writes every query in the VPC to `/<prefix>/dns-queries` (30 days); DNS Firewall and Network Firewall are roadmap items ([ADR 0082](adr/0082-render-egress-allowlist-and-task-role.md)).

**Redis cut-over.** `deploy/scripts/copy-redis-state.sh` copies the security key families (revocations, deny keys, account limits, lockouts, multi-factor counters and rate-limit windows) to ElastiCache with their remaining TTL, and the cut-over deploy replaces `AUTH_JWT_KEYS` so no access token issued before it survives ([runbooks/scale-out.md](runbooks/scale-out.md#2-managed-redis)). With `REDIS_REQUIRE_TLS` the application also requires `REDIS_AUTH_TOKEN` or a password in `REDIS_URL`, and OpenTofu warns after `redis_cut_over` while the replication group has no AUTH token.

**Infrastructure tests.** `infra/aws/modules/*/tests/*.tftest.hcl` run with `tofu test` and a mock provider in the `infra` CI job; `modules/network` checks the S3 endpoint policy and the DNS query logging.

**Caddy behind the load balancer.** `PROXY_CADDYFILE=Caddyfile.edge` mounts the edge configuration: no automatic HTTPS, plain HTTP on `:8080` for the API and `:8081` for MCP with the same body limits, compression, stream flushing and security headers as before, client IPs taken from `X-Forwarded-For` with `trusted_proxies_strict` from private ranges only and passed on as the single client address. HSTS still reaches browsers because the load balancer forwards the header.

The GPU worker option above would become a second capacity provider of the render cluster.
