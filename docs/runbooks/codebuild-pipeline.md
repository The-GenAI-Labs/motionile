# CodeBuild pipeline

GitHub Actions cannot run while the organization's billing is blocked, so AWS CodeBuild applies the infrastructure and builds and deploys the images instead ([ADR 0093](../adr/0093-codebuild-delivery-and-production-first-launch.md)). This runbook takes an account with only the CodeConnections GitHub connection and the GitHub OIDC provider to a running production, with no staging environment, and then covers every later release and rollback. The GitHub workflows stay in the repository unchanged; when Actions returns, [github-setup.md](github-setup.md) and [deploy-and-rollback.md](deploy-and-rollback.md) apply again.

Everything runs in `ap-south-1`. Every command below is an AWS CLI v2 call that an administrator runs, from a workstation, from AWS CloudShell or as the same API call through any other client; none needs OpenTofu or Docker locally. Replace `<ACCOUNT_ID>` (here `351405419440`), `<CONNECTION_ARN>` (the `motionile-github` connection) and the other placeholders.

## What runs where

| Project                   | Created by                               | Buildspec                      | Service role                                                                                     | Started by                                                                          |
| ------------------------- | ---------------------------------------- | ------------------------------ | ------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------- |
| `motionile-seed`          | you, once, by hand (section 1)           | `deploy/codebuild/infra.yml`   | `motionile-seed-codebuild`, `AdministratorAccess`, deleted with the project                      | you, once                                                                           |
| `motionile-infra`         | `infra/aws/bootstrap`                    | `deploy/codebuild/infra.yml`   | `motionile-infra-codebuild`, `AdministratorAccess`                                               | administrators only, with `StartBuild`; no webhook                                  |
| `motionile-<env>-release` | `modules/pipeline`, `codebuild_pipeline` | `deploy/codebuild/release.yml` | `motionile-<env>-release-codebuild`, the GitHub deploy role's rights plus its release parameters | administrators with `StartBuild`; a push webhook only with `pipeline_build_on_push` |

`motionile-infra` reads two environment variables, which `StartBuild` overrides:

| Variable                                | Values                                               | Default      |
| --------------------------------------- | ---------------------------------------------------- | ------------ |
| `STACK`                                 | `bootstrap`, `staging`, `production`                 | `production` |
| `ACTION`                                | `plan`, `apply`, `keys` (environments only)          | `plan`       |
| `STATE_BUCKET`                          | set by OpenTofu: `motionile-tofu-state-<ACCOUNT_ID>` |              |
| `TF_VAR_codeconnections_connection_arn` | set by OpenTofu: `<CONNECTION_ARN>`                  |              |

`motionile-<env>-release` gets these plain variables from OpenTofu and never a secret: `TARGET_ENVIRONMENT`, `AWS_REGION`, `ECR_REGISTRY`, `SECURITY_GROUP_ID`, `INSTANCE_ID`, `DEPLOY_HOST` (the Elastic IP), `API_URL`, `MCP_URL`, `WEB_URL`, `IMAGE_REPOSITORY_WORKER`, `ARTIFACT_BUCKET`, `BUILDCACHE_REPOSITORY`, and `RENDER_ECS_CLUSTER`, `RENDER_ECS_SERVICE` and `RENDER_TASK_FAMILY` only while `render_on_ecs` is on. It reads `DATABASE_MIGRATION_URL`, `HF_TOKEN`, `DEPLOY_SSH_PRIVATE_KEY` and `DEPLOY_SSH_KNOWN_HOSTS` from `/motionile-deploy/<env>/` at run time.

Where the state and the variables live:

| Object                                                                | Holds                                                                            |
| --------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| `s3://motionile-tofu-state-<ACCOUNT_ID>/bootstrap/terraform.tfstate`  | the bootstrap state, downloaded and saved again by every `STACK=bootstrap` build |
| `s3://motionile-tofu-state-<ACCOUNT_ID>/production/terraform.tfstate` | the production state (S3 backend with lockfile locking)                          |
| `s3://motionile-tofu-state-<ACCOUNT_ID>/config/production.tfvars`     | the production variables; no secrets, only public keys and settings              |

## Before you start

1. The connection must be authorized: **Developer Tools → Settings → Connections → motionile-github** shows **Available**, or:

   ```bash
   aws codeconnections get-connection --region ap-south-1 --connection-arn <CONNECTION_ARN> \
     --query Connection.ConnectionStatus --output text
   ```

   Expected result: `AVAILABLE`. A `PENDING` connection cannot clone; finish **Update pending connection** in the console first.

2. Decide which commit the infra project builds. It builds `prod` by default. Until this change is on `prod`, pass `--source-version <BRANCH_OR_COMMIT>` (for example `feat/codebuild-pipeline`) to every `start-build` below and use that value as `sourceVersion` of the seed project.

## 1. Seed the account once

The bootstrap stack creates `motionile-infra`, so something has to apply it the first time. Create a temporary project that is identical to `motionile-infra`, run it once, and delete it with its role.

1. Create the temporary role. Its trust policy names only CodeBuild, this account and the seed project:

   ```bash
   cat > seed-trust.json <<'JSON'
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Sid": "CodeBuildForTheSeedProjectOnly",
         "Effect": "Allow",
         "Principal": { "Service": "codebuild.amazonaws.com" },
         "Action": "sts:AssumeRole",
         "Condition": {
           "StringEquals": { "aws:SourceAccount": "<ACCOUNT_ID>" },
           "ArnEquals": { "aws:SourceArn": "arn:aws:codebuild:ap-south-1:<ACCOUNT_ID>:project/motionile-seed" }
         }
       }
     ]
   }
   JSON
   aws iam create-role --role-name motionile-seed-codebuild --max-session-duration 3600 \
     --description "Temporary: seeds infra/aws/bootstrap once, then deleted (ADR 0093)" \
     --assume-role-policy-document file://seed-trust.json
   aws iam attach-role-policy --role-name motionile-seed-codebuild \
     --policy-arn arn:aws:iam::aws:policy/AdministratorAccess
   ```

2. Create the project with exactly the settings of `motionile-infra`:

   ```bash
   cat > seed-project.json <<'JSON'
   {
     "name": "motionile-seed",
     "description": "Temporary: applies infra/aws/bootstrap once (ADR 0093)",
     "source": {
       "type": "GITHUB",
       "location": "https://github.com/The-GenAI-Labs/motionile.git",
       "gitCloneDepth": 1,
       "buildspec": "deploy/codebuild/infra.yml",
       "reportBuildStatus": false,
       "auth": { "type": "CODECONNECTIONS", "resource": "<CONNECTION_ARN>" }
     },
     "sourceVersion": "prod",
     "artifacts": { "type": "NO_ARTIFACTS" },
     "environment": {
       "type": "LINUX_CONTAINER",
       "image": "aws/codebuild/standard:7.0",
       "computeType": "BUILD_GENERAL1_SMALL",
       "privilegedMode": false,
       "imagePullCredentialsType": "CODEBUILD",
       "environmentVariables": [
         { "name": "STACK", "value": "bootstrap", "type": "PLAINTEXT" },
         { "name": "ACTION", "value": "apply", "type": "PLAINTEXT" },
         { "name": "TF_VAR_codeconnections_connection_arn", "value": "<CONNECTION_ARN>", "type": "PLAINTEXT" }
       ]
     },
     "serviceRole": "arn:aws:iam::<ACCOUNT_ID>:role/motionile-seed-codebuild",
     "timeoutInMinutes": 60,
     "queuedTimeoutInMinutes": 60,
     "concurrentBuildLimit": 1,
     "logsConfig": {
       "cloudWatchLogs": { "status": "ENABLED", "groupName": "/aws/codebuild/motionile-seed" },
       "s3Logs": { "status": "DISABLED" }
     }
   }
   JSON
   aws codebuild create-project --region ap-south-1 --cli-input-json file://seed-project.json
   ```

   Set `sourceVersion` to the branch from "Before you start" when this change is not on `prod` yet. If CodeBuild answers that it is not authorized to assume the role, IAM has not propagated yet; wait ten seconds and run `create-project` again.

3. Run it and wait for the result:

   ```bash
   build_id=$(aws codebuild start-build --region ap-south-1 --project-name motionile-seed --query build.id --output text)
   aws codebuild batch-get-builds --region ap-south-1 --ids "$build_id" --query 'builds[0].buildStatus' --output text
   aws logs tail /aws/codebuild/motionile-seed --region ap-south-1 --follow
   ```

   Expected result: `SUCCEEDED` after a few minutes. The log shows OpenTofu 1.13.1 installed after the digest check, `no bootstrap state at s3://motionile-tofu-state-<ACCOUNT_ID>/bootstrap/terraform.tfstate; starting from an empty state`, a plan with `1 to import, 11 to add` (plus a tag change on the connection), `Apply complete!` and `saved the bootstrap state to s3://motionile-tofu-state-<ACCOUNT_ID>/bootstrap/terraform.tfstate`, then the outputs `infra_project_name = "motionile-infra"` and `codeconnections_connection_status = "AVAILABLE"`. If the state bucket could not be written, the log prints the state between `BEGIN BOOTSTRAP STATE` and `END BOOTSTRAP STATE`: copy it to that key before anything else.

4. Prove the new project reproduces it: run `motionile-infra` with `STACK=bootstrap ACTION=plan` (section 6 shows the command). Expected result: `No changes.`

5. Delete the seed project, its role and its log group:

   ```bash
   aws codebuild delete-project --region ap-south-1 --name motionile-seed
   aws iam detach-role-policy --role-name motionile-seed-codebuild --policy-arn arn:aws:iam::aws:policy/AdministratorAccess
   aws iam delete-role --role-name motionile-seed-codebuild
   aws logs delete-log-group --region ap-south-1 --log-group-name /aws/codebuild/motionile-seed
   rm -f seed-trust.json seed-project.json
   ```

   Expected result: `aws iam get-role --role-name motionile-seed-codebuild` answers `NoSuchEntity`.

From now on, grant `codebuild:StartBuild` on `motionile-infra` only to administrators: its role has `AdministratorAccess`, and `StartBuild` can override the buildspec.

## 2. Generate the production keys

```bash
aws codebuild start-build --region ap-south-1 --project-name motionile-infra \
  --environment-variables-override name=STACK,value=production,type=PLAINTEXT name=ACTION,value=keys,type=PLAINTEXT
aws logs tail /aws/codebuild/motionile-infra --region ap-south-1 --follow
```

Expected result: `stored` lines for `/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY` (SecureString), `/motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY` (String), `/motionile/production/CLOUDFRONT_PRIVATE_KEY` (SecureString, base64 on one line, the owner parameter the API signs with) and `/motionile-deploy/production/CLOUDFRONT_PUBLIC_KEY_PEM` (String), then a ready-to-paste block with `ci_ssh_public_key` and `cloudfront_public_keys`. Private values are never printed. A second run prints `keeping ...` for both pairs and changes nothing; the script never overwrites a key. Before the first apply the deploy private key is on the default SSM key; the first `ACTION=apply` moves it to `alias/motionile-production-deploy-parameters`.

The public values can also be read at any time:

```bash
aws ssm get-parameter --region ap-south-1 --name /motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY --query Parameter.Value --output text
aws ssm get-parameter --region ap-south-1 --name /motionile-deploy/production/CLOUDFRONT_PUBLIC_KEY_PEM --query Parameter.Value --output text
```

## 3. Write `config/production.tfvars`

Production launches without staging, so it reuses the existing OIDC provider, promotes from nowhere and turns the release project on. Write the file outside the repository and upload it to the state bucket; it contains no secrets.

```hcl
domain                  = "<PRODUCTION_DOMAIN>"
web_origin              = "https://<PRODUCTION_DOMAIN>"
additional_cors_origins = []
instance_type           = "c7i.2xlarge"
alert_email             = "<ALERT_EMAIL>"
acme_email              = "<ACME_EMAIL>"
github_repository       = "The-GenAI-Labs/motionile"
ci_ssh_public_key       = "<DEPLOY_SSH_PUBLIC_KEY>"
enable_cdn              = false
manage_dns              = false
route53_zone_id         = null
enable_rds              = true
monthly_budget_usd      = 600
budget_email            = "<BUDGET_EMAIL>"

llm_daily_spend_alarm_usd    = 0
ses_feedback_webhook_enabled = false
legal_hold_custodian_arns    = []

create_oidc_provider             = false
oidc_provider_arn                = "arn:aws:iam::<ACCOUNT_ID>:oidc-provider/token.actions.githubusercontent.com"
promotion_source_repository_arns = []

codebuild_pipeline     = true
pipeline_source_branch = "prod"
pipeline_build_on_push = false

cloudfront_active_key = "initial"
cloudfront_public_keys = {
  initial = <<-EOT
  -----BEGIN PUBLIC KEY-----
  <CLOUDFRONT_PUBLIC_KEY_PEM LINES>
  -----END PUBLIC KEY-----
  EOT
}
```

`codeconnections_connection_arn` comes from the project's `TF_VAR_codeconnections_connection_arn`; set it in the file only to override it. The other variables keep the defaults of `infra/aws/envs/production/variables.tf`; [production-launch.md](production-launch.md#1-apply-production-infrastructure) explains the production choices.

```bash
aws s3 cp production.tfvars s3://motionile-tofu-state-<ACCOUNT_ID>/config/production.tfvars
```

To change a variable later, download the file, edit it and upload it again; every plan reads the current object. The bucket is versioned, so earlier versions stay recoverable for 90 days.

## 4. Apply production in two phases

The CloudFront distribution needs a validated certificate, and the certificate needs a DNS record that exists only after the first apply.

1. Plan and read it:

   ```bash
   aws codebuild start-build --region ap-south-1 --project-name motionile-infra \
     --environment-variables-override name=STACK,value=production,type=PLAINTEXT name=ACTION,value=plan,type=PLAINTEXT
   ```

   Expected result: a plan that creates the environment, the release project `motionile-production-release`, its role, the bucket `motionile-production-<ACCOUNT_ID>-release-artifacts` and the repository `production/buildcache`, and no `aws_iam_openid_connect_provider`. A missing variables file fails at once with `s3://.../config/production.tfvars is missing`.

2. Apply. The build plans again and applies exactly that plan; RDS and the first CloudFront resources take tens of minutes:

   ```bash
   aws codebuild start-build --region ap-south-1 --project-name motionile-infra \
     --environment-variables-override name=STACK,value=production,type=PLAINTEXT name=ACTION,value=apply,type=PLAINTEXT
   ```

   Expected result: `Apply complete!`, then `re-encrypted /motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY with alias/motionile-production-deploy-parameters` and the outputs, including `dns_records`, `elastic_ip` and `release_pipeline`.

3. Create the DNS records from `dns_records` and confirm the alert subscription ([bootstrap-aws.md](bootstrap-aws.md#13-create-the-dns-records), steps 13 to 15). Wait until `cdn.<PRODUCTION_DOMAIN>` is `ISSUED` in ACM in `us-east-1`.

4. Set `enable_cdn = true` in `production.tfvars`, upload it again and repeat step 2. Then add the `cdn` CNAME ([bootstrap-aws.md](bootstrap-aws.md#17-add-the-cdn-cname)).

## 5. Secrets and the database

Follow [production-launch.md](production-launch.md) steps 3 and 5 and [database-roles.md](database-roles.md#11-rds-production-and-staging-enable_rds--true) to create the database roles and upload the owner parameters with `infra/scripts/put-parameters.sh`; it runs from any shell with the AWS CLI v2 and Bash 4, AWS CloudShell included. Add the Hugging Face read token for the Prompt Guard export to the same file, which stores it under `/motionile-deploy/production/` with the deploy key:

```text
HF_TOKEN=<HUGGING_FACE_READ_TOKEN>
DATABASE_MIGRATION_URL=postgresql://motionile:<OWNER_PASSWORD>@<RDS_ENDPOINT>:5432/motionile?sslmode=verify-full
```

`put-parameters.sh` refuses `DEPLOY_SSH_PRIVATE_KEY`, `DEPLOY_SSH_PUBLIC_KEY` and `CLOUDFRONT_PUBLIC_KEY_PEM`, which only `generate-keys.sh` writes. `DEPLOY_SSH_KNOWN_HOSTS` needs no upload: the first release stores it.

## 6. Release

```bash
build_id=$(aws codebuild start-build --region ap-south-1 --project-name motionile-production-release --query build.id --output text)
aws logs tail /aws/codebuild/motionile-production-release --region ap-south-1 --follow
```

Add `--source-version <BRANCH_OR_COMMIT>` to release something other than the tip of `prod`. The build:

1. resolves the commit, uses it as the image tag and `sha-<12 characters>` as the release;
2. builds `production/motionile-api` with the Prompt Guard export (`HF_TOKEN` as a BuildKit secret) and `production/motionile-worker` only when the tag is missing, with the registry cache in `production/buildcache`, checks the parity gate, scans both with Trivy (`HIGH`, `CRITICAL`, fixed only) and pushes them;
3. writes CycloneDX SBOMs of both images to `s3://motionile-production-<ACCOUNT_ID>-release-artifacts/sbom/<release>/`;
4. on the first release, reads the `ssh-ed25519` host key from the console output of the instance and stores `<ELASTIC_IP> ssh-ed25519 <KEY>` as `/motionile-deploy/production/DEPLOY_SSH_KNOWN_HOSTS` (`pinned the host key of ...`);
5. opens port 22 for its own IP only (rule description `codebuild-<build number>`), connects with `StrictHostKeyChecking yes`, uploads `deploy/`, runs `deploy.sh <tag> <release>` with the owner URL on its standard input, and revokes port 22 and deletes the key as soon as `deploy.sh` returns;
6. rolls out the ECS render service when `render_on_ecs` is on, checks `/health/ready` and the version of both `/health/live`, and runs the Playwright smoke project against `WEB_URL`.

Expected result: the build `SUCCEEDED` and the log ends with `released <SHA> to production as sha-<12 characters>`. `curl -fsS https://api.<PRODUCTION_DOMAIN>/health/live` reports the same version. A second release of the same commit rebuilds nothing.

If the build fails after `deploy.sh` started, read its lines in the same log ([deploy-and-rollback.md](deploy-and-rollback.md#what-deploysh-does)): a failed migration or seed changes no running service, and a failed health check inside `deploy.sh` already rolled back to the previous tag. A failed HTTPS check or smoke test after `deploy.sh` succeeded rolls back nothing; decide as in [deploy-and-rollback.md](deploy-and-rollback.md#roll-back-by-hand).

## 7. Roll back

- **Automatic:** `deploy.sh` restores the previous tag and release when the new one fails its health checks.
- **To an earlier commit:** start the release with that commit; its images exist, so nothing is rebuilt, and its `deploy/` bundle is uploaded:

  ```bash
  aws codebuild start-build --region ap-south-1 --project-name motionile-production-release --source-version <PREVIOUS_COMMIT_SHA>
  ```

  Check the migrations between the two commits first ([deploy-and-rollback.md](deploy-and-rollback.md#2-check-the-migrations-between-the-two-tags)). The release reports `sha-<12 characters of PREVIOUS_COMMIT_SHA>`. Only roll back to commits whose images are still in ECR (the last 30 tags).

- **By hand on the instance:** [deploy-and-rollback.md](deploy-and-rollback.md#3a-roll-back-with-deploysh) 3a or 3b, with `<RELEASE_VERSION_OF_TAG>` set to `sha-<first 12 characters of TAG>`.

## 8. Operations

- **Infrastructure changes:** upload the changed `config/production.tfvars` or merge the change to `prod`, run `ACTION=plan`, read it, then `ACTION=apply`. The infra project runs one build at a time, and the S3 backend holds a lock file during an apply.
- **Bootstrap changes:** `STACK=bootstrap ACTION=plan`, then `ACTION=apply`; the build saves the state back to the bucket.
- **A stale port 22 rule** after a build was stopped or timed out (the `finally` block usually removes it):

  ```bash
  aws ec2 describe-security-group-rules --region ap-south-1 \
    --filters "Name=group-id,Values=<SECURITY_GROUP_ID>" \
    --query 'SecurityGroupRules[?FromPort==`22`].[SecurityGroupRuleId,CidrIpv4,Description]' --output text
  aws ec2 revoke-security-group-ingress --region ap-south-1 --group-id <SECURITY_GROUP_ID> --security-group-rule-ids <SECURITY_GROUP_RULE_ID>
  ```

- **A replaced instance** has a new host key, and the release stops with `Host key verification failed`. Delete the pinned line; the next release pins the new key from the console output. The release role cannot delete it, by design:

  ```bash
  aws ssm delete-parameter --region ap-south-1 --name /motionile-deploy/production/DEPLOY_SSH_KNOWN_HOSTS
  ```

- **A new deploy SSH key:** delete both `/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY` and `DEPLOY_SSH_PUBLIC_KEY`, run `ACTION=keys`, put the new public key in `ci_ssh_public_key` and add it to `/home/deploy/.ssh/authorized_keys` on the instance through Session Manager before the next release; cloud-init only installs the key at first boot.
- **Docker Hub rate limits** (`toomanyrequests` while pulling `python`, `aquasec/trivy` or `moby/buildkit`): start the release again later.
- **When GitHub Actions returns:** fill the GitHub environments as in [github-setup.md](github-setup.md) and deploy from Actions again; set `codebuild_pipeline = false` and apply once the SBOM bucket is emptied to remove the release project.
- **When staging is added:** apply staging, then set `promotion_source_repository_arns` of production to staging's repositories again; production deploys only commits that staging deployed, by promotion ([ADR 0093](../adr/0093-codebuild-delivery-and-production-first-launch.md)).

## What replaces the GitHub variables and secrets

| GitHub Actions                                                  | CodeBuild                                                                                                             |
| --------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| Environment variable `AWS_REGION`                               | Project variable `AWS_REGION`                                                                                         |
| Environment variable `AWS_DEPLOY_ROLE_ARN` (OIDC role)          | The project's service role `motionile-<env>-release-codebuild`                                                        |
| Environment variable `ECR_REGISTRY`                             | Project variable `ECR_REGISTRY`                                                                                       |
| Environment variable `EC2_SECURITY_GROUP_ID`                    | Project variable `SECURITY_GROUP_ID`                                                                                  |
| Environment variable `DEPLOY_HOST`                              | Project variable `DEPLOY_HOST`                                                                                        |
| Environment variable `DEPLOY_SSH_KNOWN_HOSTS`                   | `/motionile-deploy/<env>/DEPLOY_SSH_KNOWN_HOSTS`, pinned by the first release from the console output (`INSTANCE_ID`) |
| Environment variables `API_URL`, `MCP_URL`, `WEB_URL`           | Project variables of the same names                                                                                   |
| Environment variables `IMAGE_REPOSITORY_WORKER`, `RENDER_ECS_*` | Project variables of the same names; the render ones only with `render_on_ecs`                                        |
| Environment secret `DEPLOY_SSH_PRIVATE_KEY`                     | `/motionile-deploy/<env>/DEPLOY_SSH_PRIVATE_KEY`, created by `generate-keys.sh`                                       |
| Environment secret `HF_TOKEN`                                   | `/motionile-deploy/<env>/HF_TOKEN`, uploaded with `put-parameters.sh`                                                 |
| Required reviewers on the `production` environment              | Only administrators may call `codebuild:StartBuild`                                                                   |
| Promotion from staging ECR (`promote-from: staging`)            | Built once in the environment's own ECR until staging exists                                                          |
| `release.yml` version and tag                                   | None: CodeBuild releases are `sha-<12 characters>` and create no tag                                                  |
| `release-sbom` artifact and the release attachments             | `s3://motionile-<env>-<ACCOUNT_ID>-release-artifacts/sbom/<release>/`                                                 |
| GitHub deployment record and run logs                           | CodeBuild build history and `/aws/codebuild/motionile-<env>-release`                                                  |
| Repository variables `STAGING_WEB_URL`, `STAGING_API_URL`       | None: `nightly.yml` and `load-staging.yml` do not run without Actions and staging                                     |
| Applying `infra/aws` from a workstation                         | `motionile-infra` with `STACK` and `ACTION`                                                                           |
