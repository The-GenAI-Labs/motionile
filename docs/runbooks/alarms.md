# Alarms

Every CloudWatch alarm of an environment, what it watches, and the first steps when it fires. Each alarm's description links to its section here. The alarms and the dashboard are defined in `infra/aws/modules/observability` (`main.tf`, `alarms.tf`, `dashboard.tf`, `budgets.tf`); thresholds are module variables with the defaults shown.

All alarms notify `motionile-<ENV>-alerts`, which emails `alert_email`. Treat a production alarm as an incident and follow [incident-response.md](incident-response.md); staging alarms are worked in office hours.

## Where the numbers come from

- **Host metrics** (`AWS/EC2`, `CWAgent`): the CloudWatch agent on the instance.
- **Log metrics** (`Motionile/<ENV>`, `ApiRequests`, `Api5xx`, `TaskFailures`): metric filters on the JSON access and task logs in `/motionile/<ENV>`.
- **Application metrics** (`Motionile/<ENV>`, everything else): CloudWatch embedded metric format lines that the API, the MCP server and the workers write to stdout when `METRICS_EMF_ENABLED=true`; the Docker `awslogs` driver ships them and CloudWatch Logs extracts the metrics. The helpers live in `apps/server/src/motionile/core/metrics.py`:

  | Metric                                            | Dimensions                                                                                       | Written by                                                                                           |
  | ------------------------------------------------- | ------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------- |
  | `Requests`, `ServerErrors`, `RequestLatency` (ms) | `Service` = `api` or `mcp`                                                                       | the access log middleware, for every request except `/health/*`; event streams carry no latency      |
  | `QueueDepth`                                      | `Queue` (`default`, `billing`, `publishing`, `generation`, `render`), `Status` (`todo`, `doing`) | the periodic task `ops.publish_queue_depths`, every minute on `worker-default`                       |
  | `Jobs`, `JobsWithFallback`, `FallbackScenes`      | `Outcome` = `completed`, `failed` or `cancelled`                                                 | `GenerationService` when a video job finishes                                                        |
  | `Renders`, `RenderSeconds`, `VideoSeconds`        | `Outcome` = `completed` or `failed`                                                              | the render runner when a render finishes                                                             |
  | `Failures`                                        | `Kind` = `payment`, `webhook` or `publishing`                                                    | failed payment attempts, failed Razorpay webhook processing, failed publication targets              |
  | `ProviderSpendMicros` (micro-USD)                 | `Kind` = `llm` or `other`                                                                        | every usage record with a cost                                                                       |
  | `McpRequests`                                     | `Outcome` = `ok` or `error`                                                                      | `emit_mcp_request(tool, outcome)` from the MCP server                                                |
  | `SafetyChecks`, `SafetyCheckLatency` (ms)         | `Check`, `Decision`                                                                              | every safety check (`emit_safety_check`)                                                             |
  | `ScannerUnavailable`                              | `Check` = `moderation`, `injection`, `child_safety`, `malware` or `likeness`                     | a checker that returned `unavailable` (`emit_scanner_unavailable`); the `provider` property names it |
  | `MalwareSignatureAgeHours`                        | `Scanner` = `clamav`                                                                             | the hourly task `safety.malware_signature_age`, from clamd `VERSION`                                 |
  | `SigningCertificateDaysLeft`                      | `Signer` = `c2pa`                                                                                | the render worker after every signed render and hourly (`media.report_signing_certificate_expiry`)   |
  | `LegalHoldEvidenceMissing` (log metric filter)    | none                                                                                             | the log event `safety.legal_hold_evidence_missing`                                                   |
  | `MediaItems`, `MediaSpendMicros` (micro-USD)      | `Kind` = `generated_image`, `stock_search` or `stock_download`                                   | scene media generation and stock requests                                                            |

  Properties such as `route`, `status`, `code`, `tool` and `provider` are in the same log line but are not dimensions, so they cost nothing and are searchable in Logs Insights.

**After the first deploy of an environment**, confirm the extraction works: open **CloudWatch → Metrics → All metrics → Motionile/<ENV>** and check that `QueueDepth` has data within five minutes. If it does not, check **CloudWatch → Metrics → AWS/Logs** for `EMFParsingErrors` or `EMFValidationErrors` on `/motionile/<ENV>`, and check in Logs Insights that the lines start with `{"_aws"` or another JSON key and carry no prefix. Until this is confirmed, the application alarms below cannot fire, and `queue-metrics-missing` fires on purpose.

## cpu-high

`motionile-<ENV>-cpu-high`: CPU above 80 percent for 15 minutes; missing data counts as breaching.

1. `compose.sh stats --no-stream` on the instance ([access-and-operations.md](access-and-operations.md#3-logs-status-and-restarts-on-the-instance)): renders and generation are the usual cause. If `worker-render` dominates and the render queue is deep, this is load, not a fault; see [performance.md](../performance.md#capacity).
2. If the API dominates, check the dashboard for a request spike and the WAF and rate-limit counters for abuse.

## memory-high

`motionile-<ENV>-memory-high`: memory above 80 percent for 15 minutes. `worker-render` is capped at 6 GiB by Compose; look for a process outside the caps (`docker stats`, `top -o %MEM`). Restart the offending container if memory keeps growing, and open an issue with the heap profile or logs.

## disk-high

`motionile-<ENV>-disk-root-high` and `-disk-data-high`: `/` or `/srv/motionile/data` above 80 percent. Follow [access-and-operations.md](access-and-operations.md#4-recover-disk-space).

## api-5xx-rate

`motionile-<ENV>-api-5xx-rate`: more than 5 percent of API responses were 5xx in two consecutive 5-minute periods (at least 20 requests).

1. Logs Insights "5xx count per route" ([access-and-operations.md](access-and-operations.md#logs-insights-queries)) or the dashboard widget "Routes answering 5xx".
2. `curl -fsS https://api.<DOMAIN>/health/ready`: if Postgres or Redis is `unavailable`, follow [reliability.md](../reliability.md#failure-scenarios).
3. If it started with a deployment, roll back ([deploy-and-rollback.md](deploy-and-rollback.md#roll-back-by-hand)).

## api-p95-latency

`motionile-<ENV>-api-p95-latency`: API p95 above 1000 ms for five consecutive minutes (event streams excluded).

1. Logs Insights "Slowest routes".
2. Neon or RDS dashboard: CPU, connections, slow queries; `SELECT query, calls, mean_exec_time FROM pg_stat_statements ORDER BY mean_exec_time DESC LIMIT 20;` (see [performance.md](../performance.md#database)).
3. Check the pool: `DATABASE_POOL_SIZE` and the host CPU.

## queue-depth

`motionile-<ENV>-queue-<queue>-depth`: more than the threshold of jobs waiting (`todo`, ready to run) in one queue for 15 minutes. Defaults: `default` 200, `billing` 50, `publishing` 100, `generation` 40, `render` 20.

1. Is the worker for that queue running? `compose.sh ps`: `worker-default` serves `default`, `billing` and `publishing`; `worker-generation` serves `generation`; `worker-render` serves `render`.
2. Is it busy or stuck? The dashboard widget "Queue depth: running jobs" shows `doing`. Busy means load (see [performance.md](../performance.md#capacity)); zero `doing` with a deep `todo` means the worker is not fetching: read its logs and restart it.
3. A deep `billing` queue delays credit grants from webhooks; tell support if it lasts.

## queue-metrics-missing

`motionile-<ENV>-queue-metrics-missing`: no `QueueDepth` data for 10 minutes. Either `worker-default` is down (it runs the minute task `ops.publish_queue_depths` and every other periodic task), procrastinate's periodic deferrer is stuck, or metric extraction broke. Check `compose.sh ps worker-default`, its logs for `ops.publish_queue_depths`, then the extraction checks at the top of this page.

## job-failure-rate

`motionile-<ENV>-job-failure-rate`: more than 20 percent of finished video jobs failed in 30 minutes (at least 5 jobs).

1. Logs Insights: `filter event = "task.failed" | stats count(*) by task` and the job error codes in the admin console (**Admin → Jobs**, filter failed).
2. A provider outage (Anthropic, OpenAI, ElevenLabs) shows as one error code across users: see [ai-pipeline-operations.md](ai-pipeline-operations.md#5-troubleshooting). Credits are released on failure, so no user is charged.

## render-failures

`motionile-<ENV>-render-failures`: 3 or more renders failed in 30 minutes. `media.render_finished` log lines carry the code. `browser_crash` or `network_violation` across many renders points at the host or the sandbox: run [Check the render sandbox](access-and-operations.md#7-check-the-render-sandbox). `validation_failed` on one user's renders is content, not infrastructure.

## render-speed

`motionile-<ENV>-render-seconds-per-video-minute`: completed renders took more than 600 seconds per minute of video over one hour. The host is overloaded or `RENDER_PARALLEL_PAGES` is too high for its CPUs. Check CPU and the render queue; see [performance.md](../performance.md#capacity).

## payment-failures

`motionile-<ENV>-payment-failures`: 10 or more failed payment attempts in one hour. Most declines are the customer's bank. Check the `code` property (`filter Kind = "payment"` in Logs Insights) and the Razorpay dashboard for an outage or a misconfigured method; see [billing-operations.md](billing-operations.md).

## webhook-failures

`motionile-<ENV>-webhook-failures`: at least one Razorpay webhook event failed processing in 15 minutes. Money may have been received without credits. Follow [billing-operations.md](billing-operations.md#stuck-and-failed-webhooks) the same hour.

## publishing-failures

`motionile-<ENV>-publishing-failures`: 5 or more publication targets failed in one hour. Group by `code` in Logs Insights (`filter Kind = "publishing"`). One platform failing for everyone is a platform outage or an expired app credential: see [publishing-operations.md](publishing-operations.md#5-platform-outages); turn off `publishing.<platform>` if it keeps failing.

## llm-daily-spend

`motionile-<ENV>-llm-daily-spend`: LLM provider spend over 24 hours above `llm_daily_spend_alarm_usd` (off while that variable is 0). Keep it at or below the runtime cap `limits.llm_daily_spend_micros_usd`, which pauses new jobs and MCP submissions when exceeded. Check **Admin → Analytics → cost** for the users and stages driving it, look for a runaway client in the MCP grants, and raise the cap only on purpose.

## mcp-error-rate

`motionile-<ENV>-mcp-error-rate`: more than 25 percent of MCP tool calls returned an error in two consecutive 5-minute periods (at least 10 calls). The `code` property says which: `rate_limited` and `limit_exceeded` bursts are one client misbehaving (block it in the admin console if it is abusive); `validation_failed` across clients after a release points at a schema change.

## mcp-5xx

`motionile-<ENV>-mcp-5xx`: the MCP server answered 5 or more requests with a 5xx in 5 minutes. Check `compose.sh logs --tail 200 mcp` and `curl -fsS https://mcp.<DOMAIN>/health/live`.

## scanner-unavailable

`motionile-<ENV>-scanner-unavailable-<check>` (one alarm each for `moderation`, `injection`, `child-safety`, `malware` and `likeness`): the check returned `unavailable` at least once in 5 minutes. In production every guarded action fails closed, so users see `safety_unavailable`, `image_uploads_unavailable` or a held job instead of a skipped check ([safety.md](../safety.md)). The `provider` property in Logs Insights (`filter Check = "<check>"`) says which adapter failed.

1. `malware`: `compose.sh ps clamav` and `compose.sh logs --tail 200 clamav`. A container that is still `starting` is loading signatures (minutes after a restart with a cold volume). An `OOM` kill means the 4 GiB limit was too small during a database reload; see [safety-operations.md](safety-operations.md) for the memory options.
2. `moderation`: OpenAI 429 or 5xx. Check the OpenAI status page and the usage tier's moderation limits; the adapter retries within the repository retry policy.
3. `injection`: the Prompt Guard model failed to load or score. `compose.sh logs api | grep -i injection` shows the load reason (`parity_missing`, `model_checksum_mismatch`); the image was built without the model or with a model that failed parity. Rebuild with `PROMPTGUARD_SOURCE=export` ([github-setup.md](github-setup.md)).
4. `child_safety`: the provider is down or unconfigured. With `SAFETY_CHILD_SAFETY_PROVIDER=none` every image upload attempt counts; that is expected until a provider is contracted ([child-safety.md](child-safety.md)).

## malware-signatures-stale

`motionile-<ENV>-malware-signatures-stale`: the ClamAV daily database is older than 48 hours. freshclam runs six checks a day (`FRESHCLAM_CHECKS=6`); a stale database means it cannot reach the ClamAV mirrors or is rate-limited. Check `compose.sh logs clamav | grep -i freshclam`, outbound HTTPS from the instance, and the disk space of the root volume that holds the `clamav-db` volume. `compose.sh restart clamav` forces an update at start-up. Scanning continues with the old signatures, so this is not an outage, but treat it as urgent in production.

## signing-certificate-expiry

`motionile-<ENV>-signing-certificate-expiry`: the C2PA signing certificate expires in fewer than 30 days. Renew or rotate it before it lapses: after expiry, renditions signed without a trusted timestamp no longer verify and new renders fail with `provenance_failed`. Follow [content-credentials.md](content-credentials.md).

## legal-hold-evidence-missing

`motionile-<ENV>-legal-hold-evidence-missing`: a child-safety match was recorded, the account suspended and the restricted review opened, but the evidence could not be written to `legal-hold/` after three attempts. Always an incident, in staging too. Follow [child-safety.md](child-safety.md#31-evidence-write-failed); never open or download anything under `legal-hold/`.

## task-failures

`motionile-<ENV>-task-failures`: 5 or more `task.failed` events in 15 minutes across all queues. Logs Insights `filter event = "task.failed" | stats count(*) by task` names the task; sweepers retry by design, so a single noisy task usually has its own runbook (billing, publishing, media).

## instance-recovery

`motionile-<ENV>-system-status-recovery`: the host failed its system status check and EC2 recovered the instance onto new hardware. Confirm the services came back (`compose.sh ps`, `/health/ready`), then follow [reliability.md](../reliability.md#failure-scenarios) for anything in flight. Never test this alarm with `set-alarm-state`.

## budget

The budget `motionile-<ENV>-monthly` emails `budget_email` and notifies the alert topic at 50, 80 and 100 percent of `monthly_budget_usd` actual spend and when the forecast passes 100 percent. It filters on the `Environment` cost allocation tag, which must be activated once in **Billing → Cost allocation tags** (see [production-launch.md](production-launch.md)). Open **Cost Explorer**, group by service and tag `Environment`, and compare with [bootstrap-aws.md](bootstrap-aws.md#approximate-monthly-cost-drivers).
