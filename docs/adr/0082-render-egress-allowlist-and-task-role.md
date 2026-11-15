# 82. Render egress allowlist and the render task role

- Status: Accepted
- Date: 2026-11-15
- Refines: [ADR 0074](0074-c2pa-content-credentials-kms-signer-and-tsa-egress-exception.md), [ADR 0057](0057-release-versioning-and-observability.md)

## Context

Until Phase 20 every container on the application instance shares one instance role and one security group with all egress open. `worker-render` runs untrusted generated HTML in Chromium, signs content credentials with the KMS key and makes the one outbound call outside `SafeHttpClient` (the RFC 3161 timestamp request of the native C2PA library, ADR 0074). The threat model lists this as residual risks 2 (single host, all egress open) and 11 (plain-text hops on the host), and ADR 0074 left "a host-level egress allowlist for `worker-render`" as a follow-up because the container could not be separated from the services that need wider egress.

Phase 20 moves `worker-render` to ECS on its own EC2 hosts, which makes a per-task role and a per-task security group possible. Facts that shaped the decision:

- With the `awsvpc` network mode every task gets its own elastic network interface and security group, and `ECS_AWSVPC_BLOCK_IMDS=true` stops tasks from reaching the instance metadata service and therefore the host role (https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs-agent-config.html).
- Security groups filter by address, prefix list or security group, never by host name. S3 has a gateway endpoint with a managed prefix list; KMS, SSM, ECR, CloudWatch Logs, CloudWatch metrics and the ECS agent endpoints are interface endpoints reachable through one endpoint security group.
- The render worker also needs Postgres (Neon over the internet, or RDS in the VPC), Redis (ElastiCache in the VPC after Phase 20), the speech provider (ElevenLabs or OpenAI) for narration, and the TSA host when `PROVENANCE_TSA_URL` is set. These last two are public services whose addresses the owner must supply.
- ECS injects SSM parameters named in `secrets` through the execution role at task start; the task role is what the application's AWS SDK uses. The ECS `ecs:privileged` condition key on `RegisterTaskDefinition` refuses privileged containers in the deploy role, and `ECS_DISABLE_PRIVILEGED=true` refuses them on the host.

## Decision

- **Separate roles.** The render host role registers the instance with its own cluster and nothing else. The execution role pulls only the `motionile-worker` repository, writes only `containers/render/*` streams of the environment log group, and reads (`ssm:GetParameters`, `kms:Decrypt` through SSM bound to each parameter ARN) only the parameters the render task names: `DATABASE_URL`, `DATABASE_DIRECT_URL`, `ENCRYPTION_KEYS`, `REDIS_AUTH_TOKEN`, `ELEVENLABS_API_KEY`, `PROVENANCE_CERT_CHAIN_PEM` and the optional names in `render_optional_parameter_names`. The task role may only read and write `media/`, `work/` and `tts/`, read `music/`, `private/`, `brand/` and `runtime-assets/` in the media bucket, and call `kms:Sign` (with `ECDSA_SHA_256` on digests) and `kms:GetPublicKey` on the content credentials key. It has no SSM, SES, backup bucket or `legal-hold/` access. While `render_on_ecs` is on, the application instance role loses its `kms:Sign` grant.
- **Egress allowlist.** The render task security group has no ingress and allows egress on TCP only to: the S3 prefix list on 443, the interface endpoint security group on 443, the ElastiCache security group on its port, PostgreSQL on 5432 to the RDS security group or to `render_postgres_egress_cidrs` and `render_postgres_egress_prefix_list_ids`, and 443 to `render_provider_egress_cidrs`, `render_tsa_egress_cidrs` and `render_https_egress_prefix_list_ids`. Traffic outside the VPC leaves through one NAT gateway, so the database provider can allowlist a single address (`nat_public_ip`). The render hosts reach only the S3 prefix list and the interface endpoints. Everything else, including DNS-named destinations that are not listed, is dropped.
- **Defence in depth, not a replacement.** `SafeHttpClient` and its host allowlists stay the application control; the security group bounds what a compromised render process can reach even if it bypasses them, and Chromium keeps its own sandbox with every request intercepted. The TSA call stays the single exception of ADR 0074, now also bounded by address.
- **No secrets in OpenTofu.** The task definition names parameter ARNs; values stay SecureString parameters with source `owner`. The ElastiCache AUTH token is the owner parameter `REDIS_AUTH_TOKEN`, applied with `infra/scripts/set-redis-auth-token.sh` and ignored by OpenTofu, so it never enters state.
- **Deployments.** OpenTofu registers the first task definition (with `skip_destroy`) and ignores later revisions; each deploy registers a revision that changes only the image and `RELEASE_VERSION` with `deploy/scripts/deploy-render-ecs.sh` under the deploy role, which may register only that family, only non-privileged containers, pass only the two render roles to ECS and update only the render service.

## Consequences

- Residual risks 2, 5 and 11 move from planned to mitigated once the flags are applied; what remains is recorded in the threat model: address-based egress cannot follow providers that rotate addresses behind a CDN, so a wrong or stale CIDR fails narration or timestamping (a render failure, never an open path), and widening it is an owner change reviewed like any other infrastructure change. A domain-based egress filter (AWS Network Firewall) is the next step if providers make address lists unworkable.
- The NAT gateway and interface endpoints have a fixed hourly cost per environment; `docs/infrastructure.md` lists the components each flag adds.
- `render_optional_parameter_names` must name only parameters that exist, because ECS refuses to start a task with a missing one; the scale-out runbook covers adding one.
- Error tracking from the render task needs `SENTRY_DSN` in `render_optional_parameter_names` and the ingest address in the egress lists; until then render errors reach CloudWatch Logs only.
