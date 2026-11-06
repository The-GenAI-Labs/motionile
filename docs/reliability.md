# Reliability

How each Motionile container shuts down, what survives the loss of a dependency, and the failure drills the owner runs on staging before launch. The expected outcomes below are derived from the code at Phase 12; the "Observed outcome" column is filled in on staging and stays "not yet run on staging" until then.

## Graceful shutdown

Docker sends `SIGTERM`, waits for the container's `stop_grace_period` (in `deploy/compose.yml`) and then sends `SIGKILL`. Every process is configured to finish its in-flight work inside that window, with a margin.

| Container           | Stop period | What the process does on `SIGTERM`                                                                                                                                                                                                  | What resumes afterwards                                                                                                                                                                                                                                                                                                                                                                     |
| ------------------- | ----------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `api`               | 30 s        | uvicorn stops accepting connections and waits up to `--timeout-graceful-shutdown 20` seconds for open requests, then closes the rest, including server-sent event streams.                                                          | Clients of `GET /v1/jobs/{id}/events` and `GET /v1/publications/{id}/events` reconnect and send `Last-Event-ID`; the stream replays the missed `job_events` from Postgres. Ordinary requests that were cut off are retried by the client; creating requests carry an `Idempotency-Key`.                                                                                                     |
| `mcp`               | 30 s        | Same as `api` (`--timeout-graceful-shutdown 20`). Streamable HTTP responses still open after 20 s are closed.                                                                                                                       | MCP clients retry the request; spending tools carry an `idempotencyKey`, so a retry returns the original result instead of spending twice. Long work never runs inside a request: tools return a job ID that the client polls.                                                                                                                                                              |
| `worker-default`    | 60 s        | procrastinate stops fetching jobs and waits for running ones up to `--shutdown-graceful-timeout=45`, then aborts what is left with the reason "shutdown". Jobs here are short (emails, sweeps, billing webhooks, publishing steps). | procrastinate retries a job aborted by a shutdown according to its retry strategy. Billing webhooks are deduplicated by event ID, publishing targets resume from their checkpoint in `publication_targets.state`, and an ambiguous post becomes `unknown` and is reconciled, never posted twice.                                                                                            |
| `worker-generation` | 5 min       | Same, with `--shutdown-graceful-timeout=280`. A generation step (planning, writing scenes, repair) normally finishes well inside it.                                                                                                | The LangGraph checkpointer keeps the graph state in Postgres; the retried task continues from the last completed node. A job whose task cannot be retried is failed by `generation.fail_stalled_jobs` and its credits are released.                                                                                                                                                         |
| `worker-render`     | 10 min      | Same, with `--shutdown-graceful-timeout=570`. Most renders of a video up to two minutes finish inside it; a render longer than the grace period is aborted at 570 s.                                                                | The retried `render.run` resumes at the first incomplete stage from its checkpoint: every stage checkpoint is recorded in `renders.checkpoints` in the transaction that advances the status, and `capturing` skips the segments already uploaded. If no retry is left, `media.fail_stalled_renders` fails the render after `RENDER_STALL_SECONDS` (900 s) and the job releases its credits. |
| `proxy` (Caddy)     | 10 s        | Caddy finishes in-flight proxying and closes listeners.                                                                                                                                                                             | Nothing to resume; certificates are on the data volume.                                                                                                                                                                                                                                                                                                                                     |
| `redis`             | 10 s        | Redis writes the append-only file (`appendfsync everysec`) and exits.                                                                                                                                                               | Redis reloads the AOF on start; at most the last second of writes is lost.                                                                                                                                                                                                                                                                                                                  |
| `clamav`            | 30 s        | clamd finishes the scans in progress (each is bounded by `SAFETY_CLAMD_TIMEOUT_SECONDS`, 30 s) and freshclam stops.                                                                                                                 | An upload whose scan was cut off fails closed with `safety_unavailable`; the user uploads again. The signature database stays on the `clamav-db` volume, so a restart reloads it without a download (one to two minutes before the health check passes).                                                                                                                                    |

`deploy.sh` replaces containers with `docker compose up --wait`, so a deployment triggers exactly these shutdowns. A render that is aborted during a deployment is not lost; it continues on the new worker image from its checkpoint.

Two Phase 13 paths add waits that are not containers: a document parse runs in a short-lived `parse_worker` subprocess that the parent kills with its process group after `SAFETY_PARSER_WALL_SECONDS` (30 s), so a hostile file cannot take the worker down; and a Hive child-safety scan keeps the upload request open for up to 60 seconds before it fails closed.

## Failure scenarios

Run each scenario on staging with `PROVIDERS_MODE=fake` (or with real providers and a test account), one at a time, with the dashboard `motionile-staging-overview` open. Commands run as `deploy` in a Session Manager shell on the instance ([access-and-operations.md](runbooks/access-and-operations.md#1-open-a-shell-on-the-instance)); `compose.sh` is `/srv/motionile/bundle/scripts/compose.sh`.

### 1. Kill the render worker mid-render

1. Start a 60-second video from the web app as a test user and wait until the job shows the stage "Rendering" (`renders.status` is `capturing`).
2. `compose.sh kill -s SIGKILL worker-render`, then `compose.sh up --detach worker-render`.
3. Watch `compose.sh logs --follow worker-render` and the job page.

Expected outcome from the code: a `SIGKILL` gives procrastinate no chance to record anything, and no stalled-job retry task is configured, so the procrastinate job stays `doing` and the render stops making progress. After `RENDER_STALL_SECONDS` (15 minutes) `media.fail_stalled_renders` fails it with `render_stalled`, the video job fails and its credits are released; the user can start it again. Repeat the drill with a graceful stop (`compose.sh stop worker-render` while it captures, then `compose.sh up --detach worker-render`): procrastinate aborts the job with the reason "shutdown" when `--shutdown-graceful-timeout` runs out, retries it, and the render resumes at `capturing`, skipping the segments already uploaded (`docs/render.md` "Checkpoints"). Either way the user is never charged for a render that did not complete. The stop periods exist so that deployments never reach `SIGKILL`.

### 2. Restart Redis

1. With a signed-in browser session, an open job event stream and a k6 smoke run against the API, run `compose.sh restart redis`.
2. Watch `/health/ready` (`curl -fsS https://api.<STAGING_DOMAIN>/health/ready` in a loop) and the API logs.

Expected outcome from the code:

- While Redis is down (a few seconds), `/health/ready` reports `redis: unavailable` with status 503. Authenticated API requests fail with 500 because every access token verification reads the revocation denylist (`core/security/jwt.py`): authentication fails closed, never open. Rate-limit policies marked fail-closed answer 503 `rate_limiter_unavailable` with `Retry-After`; the others let requests through (`core/ratelimit/limiter.py`).
- Server-sent event streams lose their Redis subscription; clients reconnect with `Last-Event-ID` and the backlog is replayed from Postgres.
- After the restart Redis reloads its AOF, so rate-limit windows, OTPs, OAuth state, verification tickets, MCP authorization codes and the denylist survive, minus at most the last second of writes.
- **Denylist gap:** a session revocation written in that last second could be lost. The refresh token of the family is already revoked in Postgres, so the gap is bounded by the access-token lifetime (900 s plus 5 s leeway) for that one family. If Redis data is lost entirely (volume restore), every revoked family of the last 15 minutes can use its current access token until it expires; after a Redis data loss, revoke the sessions of any user who reported a compromise again from the admin console.

### 3. Restart the API during an event stream

1. Open a running job in the web app (it streams `GET /v1/jobs/{id}/events`), and run `compose.sh restart api`.

Expected outcome from the code: uvicorn closes the stream after at most 20 seconds; the browser's event source reconnects to the new container with `Last-Event-ID` and receives every missed `job_event` from `job_events`, then live frames again. The job itself runs on the workers and is not affected. Caddy answers `502` for the few seconds no API container is healthy.

### 4. Lose Postgres briefly

Neon: suspend the compute from the Neon Console (**Branches → <branch> → Computes → Suspend**), wait 60 seconds, and let the next query wake it. RDS: `aws rds reboot-db-instance --db-instance-identifier motionile-staging`.

Expected outcome from the code:

- `/health/ready` reports `postgres: unavailable` (503) until the database answers. API requests that need the database fail with 500 or 503; nothing is partially written because every request runs in one transaction.
- SQLAlchemy's pool has `pool_pre_ping` and `pool_recycle`, so dead connections are replaced on the next checkout; no restart is needed.
- procrastinate workers lose their listen connection and their queries fail; a task that failed because of the outage is retried by its retry strategy (`DEFAULT_RETRY`: 5 attempts with exponential back-off). Periodic sweepers simply run again at their next tick.
- When Neon scales from zero, the first queries wait for the compute to start (a few seconds).

### 5. Stop the malware scanner

`compose.sh stop clamav`, upload an avatar or a knowledge document, then `compose.sh up --detach --wait clamav`.

Expected outcome from the code: the upload is refused with `safety_unavailable` (fail closed in production and staging), `ScannerUnavailable` with `Check=malware` is emitted and `scanner-unavailable-malware` fires within five minutes. Nothing is stored. After the restart the scanner is healthy once clamd has loaded the signatures, and the same upload succeeds.

## Results

| Scenario                                                                                 | Date | Expected                                                                       | Observed outcome       | Time to recover | Follow-up |
| ---------------------------------------------------------------------------------------- | ---- | ------------------------------------------------------------------------------ | ---------------------- | --------------- | --------- |
| Kill the render worker mid-render                                                        |      | Render resumes from its checkpoint or fails without a charge                   | not yet run on staging |                 |           |
| Restart Redis                                                                            |      | Auth fails closed for seconds, streams reconnect, AOF state survives           | not yet run on staging |                 |           |
| Restart the API during an event stream                                                   |      | Stream reconnects with `Last-Event-ID` and replays missed events               | not yet run on staging |                 |           |
| Lose Postgres briefly                                                                    |      | Readiness 503, pool and workers recover without a restart                      | not yet run on staging |                 |           |
| Stop the malware scanner                                                                 |      | Uploads refused with `safety_unavailable`, alarm fires, recovery after restart | not yet run on staging |                 |           |
| Graceful shutdown of every container (`compose.sh stop` with a job of each kind running) |      | Each container exits inside its stop period; aborted jobs are retried          | not yet run on staging |                 |           |

Backup, restore and rollback drills are in [backups-and-restore.md](runbooks/backups-and-restore.md#8-launch-restore-drill) and [deploy-and-rollback.md](runbooks/deploy-and-rollback.md#drill-roll-back-a-production-like-release-by-hand).
