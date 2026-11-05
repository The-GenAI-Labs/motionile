# Secret and vulnerability scanning

How Motionile keeps secrets out of the repository and known vulnerabilities out of its images and infrastructure. The first part covers gitleaks, the second covers Trivy.

## Secret scanning

### Tooling and configuration

| Item               | Value                                                                                                                                                      |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Scanner            | gitleaks 8.30.1, run from the pinned image `zricethezav/gitleaks:v8.30.1`                                                                                  |
| Wrapper            | `scripts/run-gitleaks.sh [log-opts]`. It mounts the repository read-only and runs `gitleaks git --redact --verbose --exit-code 1`. The default is `--all`. |
| Rules              | `.gitleaks.toml` extends the default gitleaks rule set (`useDefault = true`) and adds `motionile-api-key` for `mtl_<8>_<43>` MCP API keys (Phase 12)       |
| Fingerprint ignore | `.gitleaksignore`, five fingerprints for known test material                                                                                               |
| Output             | Always `--redact`. Reports and logs never contain a secret value.                                                                                          |

`.gitleaks.toml` has three allowlists:

| Allowlist                      | Scope                                                                                                   | Why                                                                                            |
| ------------------------------ | ------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| Vendored render runtime        | `apps/server/src/motionile/engine/render/runtime/v1/vendor/`, every rule                                | Third-party minified code that the render runtime ships unchanged                              |
| Fake publishing credentials    | `apps/server/tests/`, rules `generic-api-key` and `jwt` only                                            | The tests need token-shaped strings to prove that tokens never reach logs, errors or responses |
| Typed settings without a value | Rule `linkedin-client-id`, lines that declare an `OptionalText` or `OptionalSecret` field set to `None` | The rule matches the field name in `core/config.py`. The field has no value.                   |

`.gitleaksignore` fingerprints:

| Fingerprint (commit, path, rule, line)                                                                              | Classification                                                                                                                                                                                                                                           |
| ------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `4665e81`, `apps/server/tests/unit/modules/billing/razorpay/test_signatures.py`, `generic-api-key`, 23              | False positive. The public Razorpay signature test vector from the Razorpay documentation. Also covered by the `apps/server/tests/` allowlist, so this fingerprint is redundant.                                                                         |
| any commit, `apps/server/tests/fixtures/cloudfront/rsa-test-key.txt`, `private-key`, 1                              | False positive. A throwaway RSA key generated for the CloudFront signed cookie unit tests and loaded only by `tests/unit/modules/media/support.py`. The real CloudFront key lives only in SSM. Needed: the tests allowlist does not cover `private-key`. |
| `772d06b`, `apps/server/tests/unit/engine/ai/llm/test_redaction.py`, `jwt`, 10                                      | False positive. A sample JWT that the redaction tests must scrub. Also covered by the `apps/server/tests/` allowlist, so this fingerprint is redundant.                                                                                                  |
| any commit, `apps/server/evals/datasets/skill_fixtures/adversarial/encoded-payload/SKILL.md`, `generic-api-key`, 11 | False positive. An adversarial skill fixture whose encoded "reference token" tests that the skills scanner rejects hidden payloads. Needed: the path is outside `apps/server/tests/`.                                                                    |
| any commit, `apps/server/tests/fixtures/skills/adversarial/encoded-payload/SKILL.md`, `generic-api-key`, 11         | False positive. The same adversarial fixture used by the unit tests. Also covered by the `apps/server/tests/` allowlist, so this fingerprint is redundant.                                                                                               |

The three redundant fingerprints are harmless. They can be removed in a later clean-up; removing them makes no finding reappear.

The `motionile-api-key` rule has no allowlist, including under `apps/server/tests/`: no committed file holds a key-shaped literal, and tests must keep building keys at run time. On 2026-11-05 the rule was checked against a generated fake key in a scratch directory (one finding, rule `motionile-api-key`), and `git grep`, the untracked files and `git log --all -G` found no match in the repository or its history.

### What CI runs

| Where                           | Job                                    | Command                                                 | When                                            |
| ------------------------------- | -------------------------------------- | ------------------------------------------------------- | ----------------------------------------------- |
| `.github/workflows/ci.yml`      | `secrets`, step "pull request commits" | `bash scripts/run-gitleaks.sh "<base sha>..<head sha>"` | Every pull request into `develop` or `prod`     |
| `.github/workflows/ci.yml`      | `secrets`, step "full history"         | `bash scripts/run-gitleaks.sh --all`                    | Every pull request into `develop` or `prod`     |
| `.github/workflows/nightly.yml` | `secrets`                              | `bash scripts/run-gitleaks.sh --all`                    | Every night at 21:30 UTC and on manual dispatch |

Both jobs check out with `fetch-depth: 0`, so `--all` covers every branch and tag on GitHub, not only the pull request. The `secrets` job has no path filter: a pull request that touches only `docs/` or `infra/` is scanned too. `ci-ok` requires the job.

The pull request step runs first because its output names only the commits the pull request adds. The full-history step is cheap (about 400 commits, under a minute on a hosted runner) and catches a secret pushed to any other branch. The nightly job covers days without pull requests.

Trivy's `secret` scanner also runs on the working tree in the `scan` job. See the second part.

### Full-history scan of 2026-11-05

| Item                                | Result                                                                       |
| ----------------------------------- | ---------------------------------------------------------------------------- |
| Date                                | 2026-11-05                                                                   |
| gitleaks version                    | 8.30.1 (`zricethezav/gitleaks:v8.30.1`)                                      |
| Commits reachable from all refs     | 417 (`git rev-list --all --count`), of which 12 are merges                   |
| Commits scanned by gitleaks         | 402 (gitleaks skips merge commits and commits with no patch)                 |
| Bytes scanned                       | about 24.8 MB                                                                |
| Findings with the repository config | 0                                                                            |
| Working tree scan (`gitleaks dir`)  | 3,858 tracked and untracked files (107 untracked Phase 12 files), 0 findings |

To check what the configuration suppresses, the history was scanned a second time with only the default rules (no `.gitleaks.toml` allowlists; `.gitleaksignore` still applied). That run reported 18 matches in 13 file and rule pairs. Each one is classified below. No value is shown.

| Rule                 | File                                                                 | Commit    | Classification | Justification                                                                        |
| -------------------- | -------------------------------------------------------------------- | --------- | -------------- | ------------------------------------------------------------------------------------ |
| `generic-api-key`    | `apps/server/tests/fakes/platforms/articles.py`                      | `e4ce016` | False positive | Fake dev.to key for the fake platform server, contains the words test and devto      |
| `generic-api-key`    | `apps/server/tests/fakes/platforms/sites.py`                         | `e4ce016` | False positive | Fake Ghost admin key secret for the fake platform server                             |
| `generic-api-key`    | `apps/server/tests/integration/publishing/test_key_connections.py`   | `b027bda` | False positive | Fake API keys in a parametrized connection test                                      |
| `generic-api-key`    | `apps/server/tests/integration/publishing/test_outcomes.py`          | `b719c9d` | False positive | Fake dev.to key, contains the words test and devto                                   |
| `generic-api-key`    | `apps/server/tests/integration/test_publications_flow.py`            | `aaff251` | False positive | Fake API key used to connect a test account                                          |
| `generic-api-key`    | `apps/server/tests/unit/core/test_secret_scrubbing.py`               | `5366fce` | False positive | Secret-shaped strings that the scrubber tests must redact                            |
| `jwt`                | `apps/server/tests/unit/core/test_secret_scrubbing.py`               | `5366fce` | False positive | Sample JWT that the scrubber tests must redact                                       |
| `generic-api-key`    | `apps/server/tests/unit/modules/publishing/test_accounts_service.py` | `5366fce` | False positive | Fake API key in a unit test                                                          |
| `generic-api-key`    | `apps/server/tests/unit/modules/publishing/test_routes.py`           | `5366fce` | False positive | Fake API keys in route tests                                                         |
| `generic-api-key`    | `apps/server/tests/unit/modules/publishing/test_devto.py`            | `e502b5d` | False positive | Fake dev.to key, contains the word devto                                             |
| `generic-api-key`    | `apps/server/tests/unit/modules/publishing/test_ghost.py`            | `f808738` | False positive | Fake Ghost admin key secret paired with a made-up key ID                             |
| `jwt`                | `apps/server/tests/unit/core/test_error_tracking.py`                 | `208b885` | False positive | Sample JWT that the Sentry scrubber tests must redact                                |
| `linkedin-client-id` | `apps/server/src/motionile/core/config.py`                           | `9e61a0a` | False positive | Settings field names typed `OptionalText` and `OptionalSecret` with the value `None` |

There is no true positive.

### How to rerun

Docker must be running. From the repository root:

```sh
bash scripts/run-gitleaks.sh
bash scripts/run-gitleaks.sh origin/develop..HEAD
```

The first command scans the full history. The second scans only the commits on the current branch. To write a JSON report, run the image directly:

```sh
docker run --rm -v "$PWD:/repo:ro" -v "$PWD/../gitleaks-out:/out" --entrypoint sh zricethezav/gitleaks:v8.30.1 -c \
  'git config --global --add safe.directory /repo && gitleaks git /repo --redact --config /repo/.gitleaks.toml --log-opts="--all" --report-format json --report-path /out/gitleaks-history.json -v'
```

Keep the report outside the repository. On Windows with Git Bash, prefix the command with `MSYS_NO_PATHCONV=1` and use a Windows path for the volume.

### What to do on a true positive

1. Treat the secret as compromised from the moment it was pushed. Do not wait to clean the history.
2. Rotate it first: revoke the value at the provider, issue a new one, store it only as a SecureString parameter (see `deploy/parameters.csv` and `infra/scripts/put-parameters.sh`) and redeploy.
3. Check the provider's audit log for use of the old value between the push and the rotation.
4. Remove the value from the code in a normal pull request.
5. Purge it from the history only after rotation, with `git filter-repo`, coordinated with everyone who has a clone, because it rewrites shared branches. Ask GitHub support to drop cached views and pull request refs that still hold it.
6. Never add a `.gitleaksignore` fingerprint or an allowlist entry for a real secret.

A new allowlist entry or fingerprint is only for test material. It needs a description that says why the value is fake, and the repository owner reviews it in the pull request.

## Vulnerability scanning with Trivy

### Scan targets and gates

Every Trivy run uses the image `aquasec/trivy:0.75.0` through `docker run`. The repository does not use `aquasecurity/trivy-action`.

| Target                                                                     | Workflow and job                        | Scanners                      | Severity        | Exit code | Unfixed        | Ignore file         |
| -------------------------------------------------------------------------- | --------------------------------------- | ----------------------------- | --------------- | --------- | -------------- | ------------------- |
| Repository filesystem (lockfiles, Dockerfiles, compose, OpenTofu, secrets) | `ci.yml` `scan`                         | `vuln`, `secret`, `misconfig` | `HIGH,CRITICAL` | 1         | ignored        | `.trivyignore.yaml` |
| `infra/` and `deploy/` configuration                                       | `ci.yml` `infra`                        | `config`                      | `HIGH,CRITICAL` | 1         | not applicable | `.trivyignore.yaml` |
| `motionile-api`, `motionile-worker`, `motionile-web` images                | `ci.yml` `build`, one matrix entry each | `vuln`                        | `HIGH,CRITICAL` | 1         | ignored        | none                |
| `motionile-api`, `motionile-worker` images before the staging push         | `deploy-staging.yml` `build`            | `vuln`                        | `HIGH,CRITICAL` | 1         | ignored        | none                |

Notes:

- Every target fails the build on a fixable HIGH or CRITICAL finding. `ci-ok` requires `scan`, `infra` and `build`.
- The filesystem scan skips `node_modules`, `.venv` and `tests/fixtures`.
- The image scans pass no ignore file. That is stricter than the repository scans, and it is correct because `.trivyignore.yaml` holds only misconfiguration entries.
- Production never rebuilds an image. `_deploy.yml` promotes the exact image that staging scanned.
- The `scan` job runs when application code changes and the `infra` job runs when `infra/`, `deploy/`, scripts or `.trivyignore.yaml` change. The `build` job runs when anything that goes into an image changes.

### Ignore-unfixed policy

Vulnerability scans pass `--ignore-unfixed`. A finding with no fixed version gives the team nothing to upgrade to. Failing on it would block every build until the upstream maintainer ships a fix, and the usual answer would be an ignore entry, which hides the finding for good. With `--ignore-unfixed`, the finding fails the build on the first run after a fix is published, and Dependabot proposes the upgrade. Misconfiguration scans have no fixed or unfixed state, so the flag does not apply to them.

### `.trivyignore.yaml` review

The file has two entries. Both are misconfiguration entries; there is no vulnerability or secret ignore. Neither entry has an expiry date.

| ID         | Paths                                                        | Statement summary                                                                                                                                                                                                                          | Still needed                                                                                                          |
| ---------- | ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------- |
| `AWS-0104` | `**/aws/modules/compute/main.tf`                             | The single instance has no NAT gateway and needs internet egress for provider APIs, ECR, SSM, Docker and Ubuntu mirrors. `SafeHttpClient` blocks private, loopback, link-local and metadata ranges, and the render sandbox has no network. | Yes. `aws_vpc_security_group_egress_rule.all` still allows `0.0.0.0/0` and `::/0`.                                    |
| `AWS-0132` | `**/aws/bootstrap/main.tf`, `**/aws/modules/storage/main.tf` | Buckets use SSE-S3 by design. State holds no secrets, media is served through CloudFront origin access control, and SSE-KMS would add per-request cost and key policy coupling without changing who can read the objects.                  | Yes. Both files still set `sse_algorithm = "AES256"`, and no other bucket in `infra/aws` sets server-side encryption. |

Recommendation: give both entries an `expired_at` date (Trivy supports it in the YAML ignore file) so the justification is reviewed at least once a year. That change belongs to the infrastructure owner and is not made here.

### Local results

Trivy is not installed on the workstation used for the 2026-11-05 review and no Trivy image was present locally, so no Trivy scan ran locally. The filesystem, configuration and image scans are CI-only for this review. The images also need a Docker build that the CI runners do. To run the same scans locally with Docker:

```sh
docker run --rm -v "$PWD:/repo" aquasec/trivy:0.75.0 fs /repo --scanners vuln,secret,misconfig \
  --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 --ignorefile /repo/.trivyignore.yaml \
  --skip-dirs "**/node_modules" --skip-dirs "**/.venv" --skip-dirs "**/tests/fixtures"
docker run --rm -v "$PWD:/src" --workdir /src aquasec/trivy:0.75.0 config --severity HIGH,CRITICAL \
  --exit-code 1 --ignorefile /src/.trivyignore.yaml infra
```

### Rule for new ignores

No entry is added to `.trivyignore.yaml` without a `statement` that explains why the finding does not apply or what compensates for it, scoped to the narrowest `paths` that match, and reviewed by the repository owner in the pull request. A vulnerability is fixed by upgrading, not by ignoring it. The same rule applies to `.gitleaks.toml` allowlists and `.gitleaksignore` fingerprints.

## Remediation time frames

These time frames apply from the day a finding is published (Trivy, `pnpm audit`, `pip-audit`, Dependabot or a vendor advisory) or a secret is found. They were proposed on 2026-11-05 for the launch and the owner confirms or changes them in the go-live review.

| Finding                                                        | Fix or mitigate within | Notes                                                                                      |
| -------------------------------------------------------------- | ---------------------- | ------------------------------------------------------------------------------------------ |
| A leaked secret (true positive)                                | Same day               | Rotate first, then purge from history; see "What to do on a true positive".                |
| CRITICAL vulnerability with a fix, reachable from the internet | 2 days                 | CI already fails, so no release ships until it is fixed.                                   |
| CRITICAL or HIGH vulnerability with a fix                      | 7 days                 | CI fails on the first run after the fix is published.                                      |
| HIGH vulnerability without a fix                               | Review within 7 days   | Document a mitigation in the pull request or the incident log; no ignore entry by default. |
| MEDIUM vulnerability                                           | 30 days                | Usually through the next Dependabot batch.                                                 |
| LOW vulnerability, routine library and base image updates      | 90 days                | Dependabot weekly; Chromium (Playwright) and ffmpeg images at least monthly.               |
