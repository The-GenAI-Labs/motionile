# Scale-out infrastructure

Phase 20 adds four OpenTofu flags to the shared `environment` module. Each defaults to `false`, so an apply of this code without changing `terraform.tfvars` changes nothing except creating the API and MCP certificate (which waits, unvalidated and unused, for its DNS records). Applying is an owner step: CI never applies OpenTofu. Do every step on `staging` first, run a video end to end, then repeat on `production` with the same values.

It assumes [bootstrap-aws.md](bootstrap-aws.md) and [deploy-and-rollback.md](deploy-and-rollback.md). Commands run from the repository root with `export AWS_PROFILE=<AWS_PROFILE>`, `env=staging` (or `production`) and `cd infra/aws/envs/$env` for `tofu`. Host commands run in an SSM session on the application instance (`aws ssm start-session --target <instance_id>`), as in [access-and-operations.md](access-and-operations.md).

## What each flag turns on

| Flag                                 | Creates                                                                                                                                                                                                                                                                           | Changes on the application instance                                                                                                                                                                  | Needs                                                                      |
| ------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| `private_endpoints`                  | Interface endpoints with private DNS for `kms`, `ssm`, `ecr.api`, `ecr.dkr`, `logs`, `monitoring`, `ecs`, `ecs-agent` and `ecs-telemetry` in the private subnets, one endpoint security group (443 from the VPC), an endpoint policy limited to principals of the account         | AWS SDK calls from the instance resolve to the endpoints instead of the public service addresses                                                                                                     | nothing                                                                    |
| `managed_redis` and `redis_cut_over` | ElastiCache (`redis_engine`, default `valkey` 8.2) with TLS required in transit, encryption at rest, `noeviction`, Multi-AZ when `redis_node_count >= 2`, daily snapshots; a security group open only to the instance and the render tasks; the cache alarms                      | With `redis_cut_over`, the infra parameters `REDIS_URL` (`rediss://`, no credentials) and `REDIS_REQUIRE_TLS=true`; every process switches to ElastiCache at the next deploy                         | the owner parameter `REDIS_AUTH_TOKEN`                                     |
| `render_on_ecs`                      | An ECS cluster on its own Auto Scaling group (capacity provider with managed scaling and draining), the render task definition and service, the task, execution and host roles, the egress allowlist security group, one NAT gateway, the queue-depth scaling alarms              | The instance role loses `kms:Sign`; the infra parameter `RENDER_ON_ECS=true` makes `deploy.sh` keep the Compose `worker-render` at zero replicas; the deploy role may roll out the render service    | `managed_redis`, `redis_cut_over`, `private_endpoints`, `render_image_tag` |
| `edge_load_balancer`                 | An internet-facing Application Load Balancer (HTTPS with the ACM certificate, HTTP redirects to HTTPS), the `api` and `mcp` target groups with `/health/ready` and `/health/live` health checks, the REGIONAL WAF, access logs under `alb/` in the backup bucket, the edge alarms | The public 80 and 443 rules of the instance security group are removed; the infra parameter `PROXY_CADDYFILE=Caddyfile.edge` makes Caddy serve plain HTTP on 8080 and 8081 to the load balancer only | the certificate validation records                                         |

Apply them in the order below. `render_on_ecs` refuses to plan without `managed_redis`, `redis_cut_over` and `private_endpoints`, and `redis_cut_over` without `managed_redis`.

## Before you start

1. Deploy a commit that contains this change, so the host bundle has `Caddyfile.edge`, the new `deploy.sh` and `parameters.csv` (an ordinary push to `develop`).
2. Run `tofu plan` with no tfvars change. Expect only `module.environment.module.edge.aws_acm_certificate.hosts` to be added and the WAF resources to move from `module.waf[0]` to `module.waf` (no replacement). Apply it.
3. Read the new validation records with `tofu output -json dns_validation_records` (keys `api-<domain>-certificate-validation` and `mcp-<domain>-certificate-validation`). With `manage_dns = true` they already exist; otherwise add them at the DNS provider now, so the certificate is issued long before step 4.

## 1. Private endpoints

1. Set `private_endpoints = true` in `terraform.tfvars`, then `tofu plan` and `tofu apply`. Expect nine `aws_vpc_endpoint.interface` resources and the endpoint security group.
2. Check: `aws ec2 describe-vpc-endpoints --filters Name=vpc-id,Values=<vpc_id> --query 'VpcEndpoints[].[ServiceName,State]' --output table` shows every endpoint `available`; on the host, `getent hosts ssm.ap-south-1.amazonaws.com` returns a `10.` address; `deploy.sh` still renders the env file on the next deploy.

**Rollback:** set `private_endpoints = false` and apply. Private DNS goes away with the endpoints, so the instance falls back to the public endpoints at once. `render_on_ecs` must be off first.

## 2. Managed Redis

ElastiCache needs an AUTH token, which never passes through OpenTofu. `managed_redis` creates the cache without one; it accepts only TLS and only from the instance and the render tasks. The token is added with `ROTATE` before any process connects, `redis_cut_over` then points every process at the cache, and `SET` makes the token mandatory once every process sends it.

1. Generate a token of 64 letters and digits, for example `openssl rand -base64 96 | tr -dc 'A-Za-z0-9' | head -c 64`, and upload it: add `REDIS_AUTH_TOKEN=<token>` to your owner values file and run `infra/scripts/put-parameters.sh $env <values-file>`.
2. Set `managed_redis = true` (optionally `redis_node_type`, `redis_node_count`, `redis_engine`), plan and apply. Creating the replication group takes about 15 minutes. Nothing uses it yet.
3. Add the token: `infra/scripts/set-redis-auth-token.sh $env "$(tofu output -raw cache_replication_group_id)" rotate`. It waits until the group is available.
4. Set `redis_cut_over = true`, plan and apply. Expect only the `REDIS_URL` (`rediss://<primary endpoint>:6379/0`) and `REDIS_REQUIRE_TLS` parameters to be added.
5. Cut over in a quiet hour by deploying (push to the branch, or re-run the last deploy with `gh workflow run deploy-staging.yml --ref develop`). `deploy.sh` renders the parameters, every container restarts on `rediss://` with the token and refuses plain `redis://` (`REDIS_REQUIRE_TLS`), and `/health/ready` checks Redis. The Compose `redis` service keeps running, unused, as the rollback target.
6. Make the token mandatory: `infra/scripts/set-redis-auth-token.sh $env <replication-group-id> set`, then confirm `aws elasticache describe-replication-groups --replication-group-id <id> --query 'ReplicationGroups[0].[AuthTokenEnabled,TransitEncryptionMode]'` prints `True` and `required`.

To rotate the token later: upload the new value, run the script with `rotate`, deploy, run it with `set`.

What the cut-over drops: everything in Redis is short-lived, but the cache starts empty. Rate-limit windows reset, OTPs, OAuth states, MCP authorization codes, pending consents and confirmations in flight expire (users retry), live progress streams reconnect, and revocation deny keys are gone, so a session revoked within 15 minutes or an MCP grant revoked within 60 minutes before the cut-over could use its unexpired access token until it expires. Avoid revoking sessions or grants in the hour before step 5, or note the IDs and check the audit log afterwards. `backup-redis.sh` keeps backing up the idle Compose instance; ElastiCache snapshots (7 days) replace it.

**Rollback:** `render_on_ecs` must be off first. Set `redis_cut_over = false`, plan and apply (removes the two parameters only), deploy so every process returns to the Compose `redis` service, then set `managed_redis = false`, plan and apply to delete the cache. The same data as above is lost in each direction.

## 3. Render worker on ECS

1. Collect the inputs:
   - `render_image_tag`: the commit SHA currently deployed (`cat /srv/motionile/state/current-tag` on the host). Later deploys register newer revisions; OpenTofu ignores them.
   - `render_optional_parameter_names`: every optional owner parameter the Compose `worker-render` reads that exists in SSM, for example `PROVENANCE_TSA_URL`, `PROVENANCE_TRUST_ANCHORS_PEM`, `AUDIO_TTS_PROVIDER`, `OPENAI_API_KEY` or `RENDER_FPS`. List what exists with `aws ssm get-parameters-by-path --path /motionile/$env --query 'Parameters[].Name' --output text`. ECS refuses to start a task that names a missing parameter.
   - `render_provider_egress_cidrs`: the addresses of the speech provider API, `render_tsa_egress_cidrs`: the addresses of the host in `PROVENANCE_TSA_URL` (leave empty without a TSA), `render_postgres_egress_cidrs` or `render_postgres_egress_prefix_list_ids`: the Neon endpoint addresses (not needed with `enable_rds`). Resolve each host with `dig +short <host>` and ask the provider for its published ranges; [ADR 0082](../adr/0082-render-egress-allowlist-and-task-role.md) explains why the allowlist is by address.
   - Optionally `render_min_tasks` (default 1; 0 lets the cluster scale to zero hosts at the cost of a cold start of a few minutes), `render_max_tasks` (default 4) and `render_instance_type` (default `c7i.xlarge`, one task per host).
2. Drain the Compose render worker so no render is mid-way when the instance role loses `kms:Sign`: `compose.sh stop worker-render` on the host. It waits up to 10 minutes for the render in progress. New renders wait in the queue.
3. Set `render_on_ecs = true` and the inputs, plan and apply. Expect the cluster, the Auto Scaling group, the capacity provider, the task definition, the service, the three roles, two security groups, the NAT gateway and the scaling alarms; the instance role loses `SignContentCredentials`; `RENDER_ON_ECS` is written.
4. Allowlist `tofu output -raw nat_public_ip` at Neon if its IP allow list is on.
5. Copy `RENDER_ECS_CLUSTER`, `RENDER_ECS_SERVICE` and `RENDER_TASK_FAMILY` from `tofu output -json github_environment_variables` to the GitHub environment ([github-setup.md](github-setup.md)). From now on `_deploy.yml` rolls the render service out after `deploy.sh` with `deploy/scripts/deploy-render-ecs.sh`.
6. Check: `aws ecs describe-services --cluster <render_cluster_name> --services <render_service_name> --query 'services[0].[runningCount,deployments[0].rolloutState]'` shows `1` and `COMPLETED`; render logs arrive in `/motionile/$env` under `containers/render/worker-render/<task-id>`; create a short video and check that it completes and its content credentials verify ([content-credentials.md](content-credentials.md)). Queue a few renders and watch `motionile-$env-render-scale-out` go to `ALARM` and the service add tasks and hosts; after `render_idle_minutes` (15) of an empty queue `motionile-$env-render-scale-in` returns it to `render_min_tasks`.
7. Run the next deploy normally; it keeps the Compose `worker-render` at zero and rolls out ECS.

Scaling: `QueueDepth` with `Queue=render, Status=todo` above 0 for two minutes adds 1, 2 or 4 tasks (up to `render_max_tasks`), with a two-minute cooldown; managed scaling then adds hosts. Scale-in happens only when `todo + doing` is 0 for the idle period, so a running render is never stopped by scaling; managed termination protection keeps a host with a task, and managed draining moves tasks off a host before it is terminated. A task stops with SIGTERM and gets `stopTimeout` 600 seconds, of which procrastinate uses 570 to finish the render ([reliability.md](../reliability.md)).

**Rollback:**

1. Remove `RENDER_ECS_SERVICE` (and the two other variables) from the GitHub environment, so deploys stop rolling out ECS: `gh variable delete RENDER_ECS_SERVICE --env $env`.
2. Set `render_on_ecs = false`, plan and apply. The instance role gets `kms:Sign` back, `RENDER_ON_ECS` is removed and the service is deleted: its tasks get SIGTERM and up to 10 minutes to finish. If the capacity provider deletion waits on protected instances, remove the protection: `aws autoscaling set-instance-protection --auto-scaling-group-name <render_autoscaling_group_name> --instance-ids <ids> --no-protected-from-scale-in`, then apply again.
3. Start the Compose worker at once: `compose.sh up --detach worker-render` on the host. The next deploy keeps it running because `RENDER_ON_ECS` is gone.

## 4. Load balancer and WAF in front of the API and MCP

Caddy changes role: with `Caddyfile.edge` it no longer obtains certificates or listens on 80 and 443. It serves plain HTTP on `:8080` (API, 160 MiB body limit, compression) and `:8081` (MCP, `MCP_MAX_REQUEST_BYTES`, streams flushed immediately) to the load balancer only, keeps the security headers, trusts `X-Forwarded-For` only from private addresses with `trusted_proxies_strict` (the right-most untrusted address is the client) and replaces the header with that one address, so uvicorn and the rate limits see the real client IP and never the load balancer's. The load balancer terminates TLS with `ELBSecurityPolicy-TLS13-1-2-2021-06`, drops invalid headers and uses the defensive desync mode. The WAF runs the IP reputation list, the per-IP rate limit (`edge_rate_limit_per_5_minutes`, default 3000, with `edge_rate_limit_exempt_cidrs` not counted), the AWS common rule set (with `SizeRestrictions_BODY`, `CrossSiteScripting_BODY` and `GenericLFI_BODY` counting only, because uploads, storyboards and scene modules trip them) and known bad inputs. WAF logs go to `aws-waf-logs-motionile-$env-edge` with cookies, `Authorization` and query strings redacted.

The switch has a short outage for API and MCP clients: from the apply (which closes 80 and 443 on the instance) until Caddy runs `Caddyfile.edge` and DNS points at the load balancer. Plan a window and, with an external DNS provider, lower the TTL of the `api` and `mcp` records to 60 seconds a day before.

1. Check the certificate is issued: `aws acm list-certificates --query "CertificateSummaryList[?DomainName=='api.<domain>'].Status"` prints `ISSUED`.
2. Set `edge_load_balancer = true` (and `edge_rate_limit_exempt_cidrs` if you know a shared egress range), plan and apply. With `manage_dns = true` the `api` and `mcp` records become CNAMEs to the load balancer in the same apply.
3. On the host, switch Caddy at once: `sudo /srv/motionile/bundle/scripts/render-env.sh && sudo /srv/motionile/bundle/scripts/compose.sh up --detach proxy`.
4. With an external DNS provider, replace the `A` records of `api` and `mcp` with `CNAME` records to `tofu output -raw load_balancer_dns_name` (see `tofu output -json dns_records`).
5. Check: `aws elbv2 describe-target-health --target-group-arn <arn>` is `healthy` for both target groups; `curl -fsS https://api.<domain>/health/ready` and `https://mcp.<domain>/health/live` answer; an API access log line in Logs Insights shows your own public IP as `client_ip`, not a `10.` address; WAF metrics `motionile-$env-edge-*` have data; access logs appear under `alb/AWSLogs/` in the backup bucket within five minutes; an MCP client completes a tool call (Streamable HTTP through the 300-second idle timeout).

**Rollback:** set `edge_deletion_protection = false` first if you turned it on, then set `edge_load_balancer = false`, plan and apply (the instance gets 80 and 443 back, `PROXY_CADDYFILE` is removed, the DNS records return to the Elastic IP with `manage_dns`), run step 3 again so Caddy serves `Caddyfile` with its stored certificates (or issues new ones over port 80), and restore the `A` records at an external DNS provider. The certificate stays for the next attempt.

## After applying

- Record in the environment's tfvars history which flags are on, and update the residual-risk status in [`security/threat-model.md`](../security/threat-model.md) section 5 if production differs from staging.
- The new alarms are documented in [alarms.md](alarms.md): `render-scale-out`, `render-scale-in`, `edge-unhealthy-targets`, `edge-5xx`, `cache-memory-high` and `cache-cpu-high`.
