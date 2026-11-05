# 57. Release versioning and observability

- Status: Accepted
- Date: 2026-11-05

## Context

Phase 12 takes Motionile to production. The owner needs to know which release is running, to promote exactly what staging ran, and to be told when something goes wrong, with a runbook for each signal. The repository promotes `develop` to `prod` by fast-forward only (ADR 0013, `docs/runbooks/github-setup.md`), images are built once on staging and copied to production, and containers log JSON to CloudWatch through the awslogs driver (ADR 0012). Any versioning tool that commits to the release branch would break fast-forward promotion. Metrics must not add a network call or an IAM permission to the request path, and error tracking must stay optional and must not leak personal data.

## Decision

- **Versions come from Conventional Commits with git-cliff.** `release.yml` (called by `deploy-production.yml`) computes the next `vMAJOR.MINOR.PATCH` from the commits since the last `v*` tag (`cliff.toml`, first release `v1.0.0`; a manual run can force `patch`, `minor` or `major`), passes it to the production deploy and, after the deploy succeeded, creates an annotated tag on the deployed `prod` commit through the GitHub API and a GitHub Release with generated notes. No commit is added to any branch. release-please was rejected because its release pull request adds commits to the target branch.
- **Production deploys only what staging deployed.** "Deploy production" refuses any ref but `prod`, a commit that is not on `develop`, and a commit for which "Deploy staging" has not succeeded; images are promoted, never rebuilt.
- **`RELEASE_VERSION` is a deployment fact, not a parameter.** `deploy.sh` writes it to `images.env` next to the image references (staging: `sha-<12 characters>`), rollbacks restore the version with the tag, `/health/live` and the admin analytics response report it, Sentry events carry it, and the deploy workflow fails when a process reports another version.
- **Application metrics are CloudWatch embedded metric format lines on stdout**, written by `core/metrics.py` only when `METRICS_EMF_ENABLED=true`, under the namespace `Motionile/<env>` with low-cardinality dimensions (service, outcome, kind, queue and status); everything else is a non-dimension property. A minute task, `ops.publish_queue_depths`, publishes procrastinate queue depths, which are also the scaling signal for the later ECS move.
- **Dashboards, alarms and budgets are OpenTofu** in `modules/observability`, identical for both environments apart from variables; every alarm description links to its section in `docs/runbooks/alarms.md`.
- **Error tracking is any Sentry-compatible backend, enabled only by a DSN** (`SENTRY_DSN` on the server, `NEXT_PUBLIC_SENTRY_DSN` on the web). The server sends no default personal data, no local variables and no request bodies, and scrubs every event with the log redaction rules; traces are off by default. The web SDK sets every data collection category to off explicitly, because v11 defaults are permissive.

## Consequences

- A tag always names a commit that was deployed to production; a failed deploy leaves no tag, and a re-run reuses the computed version.
- A release with only `chore`, `ci` or `test` commits needs a manual run with a forced bump.
- Metric extraction depends on CloudWatch parsing EMF from awslogs lines on plain Docker. It must be confirmed on the first staging deploy; until then the application alarms cannot fire and `queue-metrics-missing` is the signal that extraction is broken.
- Dimension values are bounded by code, so the number of billed custom metrics is fixed (about 60 per environment).
- GlitchTip works with the same DSN setting as long as tracing stays off.
