# CodeBuild pipeline

GitHub Actions cannot run while the organization's billing is blocked, so AWS CodePipeline and CodeBuild apply the infrastructure, run CI and build and deploy the images instead ([ADR 0093](../adr/0093-codebuild-delivery-and-production-first-launch.md)). This runbook takes an account with only the CodeConnections GitHub connection and the GitHub OIDC provider to a running production, with no staging environment, and then covers every later release and rollback. The GitHub workflows stay in the repository unchanged; when Actions returns, [github-setup.md](github-setup.md) and [deploy-and-rollback.md](deploy-and-rollback.md) apply again.

Everything runs in `ap-south-1`. Every command below is an AWS CLI v2 call that an administrator runs, from a workstation, from AWS CloudShell or as the same API call through any other client; none needs OpenTofu or Docker locally. Replace `<ACCOUNT_ID>` (here `351405419440`), `<CONNECTION_ARN>` (the `motionile-github` connection, `arn:aws:codeconnections:ap-south-1:351405419440:connection/d0b0e5c6-c848-4534-93cc-c99a83ee6279`) and the other placeholders.

## What runs where

| Pipeline or project                         | Created by                                          | Started by                                                    | Service role (rights)                                                                                                                                                           |
| ------------------------------------------- | --------------------------------------------------- | ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `motionile-seed` (project)                  | you, once, by hand (section 1)                      | you, once, from `prod`                                        | `motionile-seed-codebuild` (`AdministratorAccess`), deleted with the project                                                                                                    |
| `motionile-infra` (pipeline)                | `modules/delivery`, called by `infra/aws/bootstrap` | `start-pipeline-execution` with `STACK` and `ACTION`          | `motionile-infra-pipeline`: the connection for this repository, its artifact bucket, start the two projects below                                                               |
| `motionile-infra-plan`                      | `modules/delivery`                                  | the Plan stage of `motionile-infra` only                      | `motionile-infra-plan-codebuild`: `ReadOnlyAccess` minus the denies of section 10, the state lock files, the pipeline artifacts, the full clone; no CodePipeline permission     |
| `motionile-infra-apply`                     | `modules/delivery`                                  | the Apply stage of `motionile-infra` only, after the approval | `motionile-infra-apply-codebuild` (`AdministratorAccess`); applies only the saved plan whose digest was approved                                                                |
| `motionile-ci`                              | `modules/delivery`                                  | a webhook: pull requests, pushes to `develop` and `prod`      | `motionile-ci-codebuild`: its log group and the connection; no secrets                                                                                                          |
| `motionile-<env>-release` (pipeline)        | `modules/pipeline`, `codebuild_pipeline`            | `start-pipeline-execution`                                    | `motionile-<env>-release-pipeline`: the connection for this repository, its artifact bucket, start the release and smoke projects                                               |
| `motionile-<env>-release`                   | `modules/pipeline`, `codebuild_pipeline`            | the Release stage of its pipeline only, after the approval    | `motionile-<env>-release-codebuild`: the GitHub deploy role's statements plus its release parameters, the trust records, the CI lookup and the SBOM prefix                      |
| `motionile-<env>-smoke`                     | `modules/pipeline`, `codebuild_pipeline`            | the Smoke stage of its pipeline only, after the release       | `motionile-<env>-smoke-codebuild`: its log group and the approved commit, nothing else                                                                                          |
| `motionile-<env>-ssh-rule-sweeper` (Lambda) | `modules/pipeline`, `codebuild_pipeline`            | EventBridge Scheduler, every 15 minutes                       | `motionile-<env>-ssh-rule-sweeper`: list the security group rules, read release builds, revoke on the application security group, publish to the alert topic, its own log group |

Every CodeBuild call on the plan, apply, CI, release and smoke projects that CodePipeline did not make (`StartBuild`, `RetryBuild`, `StartBuildBatch`, `RetryBuildBatch`, `UpdateProject`) sends an alert: to `motionile-delivery-alerts` for the plan, apply and CI projects and to `motionile-<env>-alerts` for the release and smoke projects. Every `CreatePipeline`, `UpdatePipeline`, `DeletePipeline`, `CreateProject`, `DeleteProject`, `CreateWebhook`, `UpdateWebhook`, `DeleteWebhook` and `ImportSourceCredentials` in the account alerts `motionile-delivery-alerts` too. An apply that changes those projects or pipelines alerts as well. The plan, apply, release and smoke buildspecs refuse to run unless `CODEBUILD_INITIATOR` is `codepipeline/<their pipeline>`.

Pipeline variables of `motionile-infra`:

| Variable | Values                                                                                                                                                          | Default      |
| -------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------ |
| `STACK`  | `bootstrap`, `staging`, `production`                                                                                                                            | `production` |
| `ACTION` | `plan` (the Approve entry condition fails the execution after Plan), `apply` (applies the saved plan after the approval), `keys` (environments only; section 4) | `plan`       |

The plan and apply projects have no project environment variables: OpenTofu renders `STATE_BUCKET`, `SOURCE_BRANCH` (`prod`), `TF_VAR_codeconnections_connection_arn` and `TF_VAR_alert_email` into their buildspecs. Each pipeline action passes `STACK`, `ACTION` and `SOURCE_COMMIT`, and the Apply action also `PLAN_SHA256`, the digest the Plan stage exported as `PlanVariables.PLAN_SHA256`.

`motionile-<env>-release` has no pipeline variables, and its projects have no environment variables. OpenTofu renders these plain values into the release buildspec and never a secret: `TARGET_ENVIRONMENT`, `AWS_REGION`, `ECR_REGISTRY`, `SECURITY_GROUP_ID`, `INSTANCE_ID`, `DEPLOY_HOST` (the Elastic IP), `API_URL`, `MCP_URL`, `WEB_URL`, `IMAGE_REPOSITORY_WORKER`, `ARTIFACT_BUCKET`, `SOURCE_BRANCH`, `CI_PROJECT_NAME` (`motionile-ci`), and `RENDER_ECS_CLUSTER`, `RENDER_ECS_SERVICE` and `RENDER_TASK_FAMILY` only while `render_on_ecs` is on; the smoke buildspec gets `WEB_URL`. The Release and Smoke actions pass `SOURCE_COMMIT`. The release reads `DATABASE_MIGRATION_URL`, `HF_TOKEN`, `DEPLOY_SSH_PRIVATE_KEY`, `DEPLOY_SSH_KNOWN_HOSTS` and `images/<sha>` from `/motionile-deploy/<env>/` at run time.

Where the state and the variables live:

| Object                                                                | Holds                                                                                |
| --------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| `s3://motionile-tofu-state-<ACCOUNT_ID>/bootstrap/terraform.tfstate`  | the bootstrap state, downloaded by every bootstrap plan and apply and saved after it |
| `s3://motionile-tofu-state-<ACCOUNT_ID>/production/terraform.tfstate` | the production state (S3 backend with lockfile locking)                              |
| `s3://motionile-tofu-state-<ACCOUNT_ID>/config/production.tfvars`     | the production variables; no secrets, only public keys and settings                  |
| `s3://motionile-pipeline-artifacts-<ACCOUNT_ID>/`                     | the `motionile-infra` source references and saved plans, kept 30 days                |
| `/motionile-deploy/production/images/<sha>`                           | the trust record of a released commit: both image digests, written once              |

## Before you start

1. The connection must be authorized: **Developer Tools → Settings → Connections → motionile-github** shows **Available**, or:

   ```bash
   aws codeconnections get-connection --region ap-south-1 --connection-arn <CONNECTION_ARN> \
     --query Connection.ConnectionStatus --output text
   ```

   Expected result: `AVAILABLE`. A `PENDING` connection cannot clone; finish **Update pending connection** in the console first.

2. Limit the AWS Connector for GitHub app to this repository: **GitHub → The-GenAI-Labs → Settings → GitHub Apps → AWS Connector for GitHub → Configure → Repository access → Only select repositories → `motionile`**. The roles may use the connection only for `The-GenAI-Labs/motionile` (`codeconnections:FullRepositoryId`), and the installation keeps the connection itself from reading any other repository.

3. This change must be merged to `prod`. The seed and every pipeline build only commits on `prod`; no step of this runbook runs another branch with administrator rights.

## 1. Seed the account once

The bootstrap stack creates `motionile-infra`, so something has to apply it the first time. Create a temporary project that applies the bootstrap stack from `prod`, run it once, and delete it with its role.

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
           "StringEquals": { "aws:SourceAccount": "351405419440" },
           "ArnEquals": { "aws:SourceArn": "arn:aws:codebuild:ap-south-1:351405419440:project/motionile-seed" }
         }
       }
     ]
   }
   JSON
   aws iam create-role --role-name motionile-seed-codebuild --max-session-duration 3600 \
     --description "Temporary: seeds infra/aws/bootstrap once from prod, then deleted (ADR 0093)" \
     --assume-role-policy-document file://seed-trust.json
   aws iam attach-role-policy --role-name motionile-seed-codebuild \
     --policy-arn arn:aws:iam::aws:policy/AdministratorAccess
   ```

2. Create the project. It builds `prod` with `deploy/codebuild/seed.yml`, which installs OpenTofu pinned by digest and runs `infra/scripts/codebuild-infra.sh seed`:

   ```bash
   cat > seed-project.json <<'JSON'
   {
     "name": "motionile-seed",
     "description": "Temporary: applies infra/aws/bootstrap once from prod (ADR 0093)",
     "source": {
       "type": "GITHUB",
       "location": "https://github.com/The-GenAI-Labs/motionile.git",
       "gitCloneDepth": 1,
       "buildspec": "deploy/codebuild/seed.yml",
       "reportBuildStatus": false,
       "auth": {
         "type": "CODECONNECTIONS",
         "resource": "arn:aws:codeconnections:ap-south-1:351405419440:connection/d0b0e5c6-c848-4534-93cc-c99a83ee6279"
       }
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
         {
           "name": "TF_VAR_codeconnections_connection_arn",
           "value": "arn:aws:codeconnections:ap-south-1:351405419440:connection/d0b0e5c6-c848-4534-93cc-c99a83ee6279",
           "type": "PLAINTEXT"
         },
         { "name": "TF_VAR_alert_email", "value": "<ALERT_EMAIL>", "type": "PLAINTEXT" }
       ]
     },
     "serviceRole": "arn:aws:iam::351405419440:role/motionile-seed-codebuild",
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

   If CodeBuild answers that it is not authorized to assume the role, IAM has not propagated yet; wait ten seconds and run `create-project` again.

3. Run it and wait for the result:

   ```bash
   build_id=$(aws codebuild start-build --region ap-south-1 --project-name motionile-seed --query build.id --output text)
   aws logs tail /aws/codebuild/motionile-seed --region ap-south-1 --follow
   aws codebuild batch-get-builds --region ap-south-1 --ids "$build_id" --query 'builds[0].buildStatus' --output text
   ```

   Expected result: `SUCCEEDED` after a few minutes. The log shows OpenTofu 1.13.1 installed after the digest check, `seed STACK=bootstrap ACTION=apply at <SHA of prod>`, `no bootstrap state at s3://motionile-tofu-state-351405419440/bootstrap/terraform.tfstate; starting from an empty state`, a plan with `1 to import` (the connection) that adds the state bucket, the pipeline artifact bucket, the `motionile-infra` pipeline, the `motionile-infra-plan`, `motionile-infra-apply` and `motionile-ci` projects and their roles, the CI webhook, the delivery key and topic, the direct-build rule and the `motionile-management-events` trail, then `Apply complete!`, `saved the bootstrap state to s3://motionile-tofu-state-351405419440/bootstrap/terraform.tfstate` and the outputs `infra_pipeline_name = "motionile-infra"` and `codeconnections_connection_status = "AVAILABLE"`. If the state could not be saved after five attempts, the build fails with `the bootstrap state was not saved`; the state is never printed. Then the resources exist without a saved state: import them (`tofu import` from a workstation with the same variables) or delete them before seeding again.

4. Confirm the email subscription of `motionile-delivery-alerts` from the message AWS sent to `<ALERT_EMAIL>`.

5. Prove the pipeline reproduces the seed: start `motionile-infra` with `STACK=bootstrap ACTION=plan` (section 2). Expected result: the Plan log ends with `No changes.`, `ACTION=plan: the Approve stage condition ends the execution after this stage` and `PLAN_SHA256=<64 hex characters>`, and the execution is `Failed` at the entry condition `OnlyApplyOrKeysGoesOn` of the Approve stage; that failure is how a plan-only execution ends.

6. Delete the seed project, its role and its log group:

   ```bash
   aws codebuild delete-project --region ap-south-1 --name motionile-seed
   aws iam detach-role-policy --role-name motionile-seed-codebuild --policy-arn arn:aws:iam::aws:policy/AdministratorAccess
   aws iam delete-role --role-name motionile-seed-codebuild
   aws logs delete-log-group --region ap-south-1 --log-group-name /aws/codebuild/motionile-seed
   rm -f seed-trust.json seed-project.json
   ```

   Expected result: `aws iam get-role --role-name motionile-seed-codebuild` answers `NoSuchEntity`.

From now on, grant `codepipeline:StartPipelineExecution` and `codepipeline:PutApprovalResult` on the pipelines only to administrators, and never call `codebuild:StartBuild` on `motionile-infra-apply`, `motionile-infra-plan` or a release project; a direct call raises an alert ([alarms.md](alarms.md#direct-codebuild-call)).

## 2. Start, approve and follow a pipeline execution

Every infrastructure change and every release is one execution:

```bash
execution_id=$(aws codepipeline start-pipeline-execution --region ap-south-1 --name motionile-infra \
  --variables name=STACK,value=production name=ACTION,value=apply \
  --query pipelineExecutionId --output text)
aws codepipeline get-pipeline-execution --region ap-south-1 --pipeline-name motionile-infra \
  --pipeline-execution-id "$execution_id" \
  --query 'pipelineExecution.{status: status, commit: artifactRevisions[0].revisionId, variables: variables}'
aws logs tail /aws/codebuild/motionile-infra-plan --region ap-south-1 --follow
```

A release has no variables: `aws codepipeline start-pipeline-execution --region ap-south-1 --name motionile-production-release --query pipelineExecutionId --output text`, and its log group is `/aws/codebuild/motionile-production-release`.

When the Plan stage succeeded (for a release, as soon as the source is read), read the plan in the log, the commit of the execution and, for `motionile-infra`, the plan digest. The approval message names `ACTION`, `STACK`, the commit and `PLAN_SHA256`; the same digest is the Plan action's output variable, and the Apply stage refuses any `PlanOutput` whose files do not hash to it:

```bash
aws codepipeline list-action-executions --region ap-south-1 --pipeline-name motionile-infra \
  --filter pipelineExecutionId="$execution_id" \
  --query 'actionExecutionDetails[?actionName==`Plan`].output.outputVariables.PLAN_SHA256' --output text
```

Then take the approval token and approve or reject:

```bash
aws codepipeline get-pipeline-state --region ap-south-1 --name motionile-infra \
  --query 'stageStates[?stageName==`Approve`].{status: latestExecution.status, execution: latestExecution.pipelineExecutionId, token: actionStates[0].latestExecution.token, details: actionStates[0].latestExecution.summary}'
token=$(aws codepipeline get-pipeline-state --region ap-south-1 --name motionile-infra \
  --query 'stageStates[?stageName==`Approve`].actionStates[0].latestExecution.token' --output text)
aws codepipeline put-approval-result --region ap-south-1 --pipeline-name motionile-infra \
  --stage-name Approve --action-name Approve --token "$token" \
  --result 'summary="Plan read: <what it changes>",status=Approved'
aws logs tail /aws/codebuild/motionile-infra-apply --region ap-south-1 --follow
```

Check that the `execution` of the Approve stage is your `$execution_id` before approving. Use `status=Rejected` to stop without applying. An approval waits up to seven days, and executions of one pipeline run one after another (`QUEUED`). The release pipeline's approval action is also `Approve` in stage `Approve`.

## 3. Write `config/production.tfvars`

Production launches without staging, so it reuses the existing OIDC provider, promotes from nowhere and turns the release pipeline on. Write the file outside the repository and upload it to the state bucket; it contains no secrets. The keys do not exist yet, so `ci_ssh_public_key` and `cloudfront_public_keys` hold placeholders until section 4; they are used only by resources the keys plan does not touch.

```hcl
domain                  = "<PRODUCTION_DOMAIN>"
web_origin              = "https://<PRODUCTION_DOMAIN>"
additional_cors_origins = []
instance_type           = "c7i.xlarge"
rds_instance_class      = "db.t4g.medium"
alert_email             = "<ALERT_EMAIL>"
acme_email              = "<ACME_EMAIL>"
github_repository       = "The-GenAI-Labs/motionile"
ci_ssh_public_key       = "pending"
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
oidc_provider_arn                = "arn:aws:iam::351405419440:oidc-provider/token.actions.githubusercontent.com"
promotion_source_repository_arns = []

codebuild_pipeline     = true
pipeline_source_branch = "prod"
pipeline_build_on_push = false

cloudfront_active_key = "initial"
cloudfront_public_keys = {
  initial = "pending"
}
```

`codeconnections_connection_arn` comes from the projects' `TF_VAR_codeconnections_connection_arn`; set it in the file only to override it. The other variables keep the defaults of `infra/aws/envs/production/variables.tf`; [production-launch.md](production-launch.md#1-apply-production-infrastructure) explains the production choices, and `instance_type` and `rds_instance_class` above are the lean launch sizes.

```bash
aws s3 cp production.tfvars s3://motionile-tofu-state-351405419440/config/production.tfvars
```

To change a variable later, download the file, edit it and upload it again; every plan reads the current object. The bucket is versioned, so earlier versions stay recoverable for 90 days.

## 4. Generate the production keys

Start `motionile-infra` with `STACK=production ACTION=keys` and approve it (section 2). The Plan stage plans only `module.environment.module.deploy_parameter_key`: the key `alias/motionile-production-deploy-parameters`, its alias, and the GitHub deploy role and the release role its policy names. After the approval the Apply stage applies exactly that plan and then runs `generate-keys.sh`, which refuses to run without the deploy key.

Expected result: `stored` lines for `/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY` (SecureString, under the deploy key), `/motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY` (String), `/motionile/production/CLOUDFRONT_PRIVATE_KEY` (SecureString, base64 on one line, the owner parameter the API signs with) and `/motionile-deploy/production/CLOUDFRONT_PUBLIC_KEY_PEM` (String), then a ready-to-paste block with `ci_ssh_public_key` and `cloudfront_public_keys`. Private values are never printed. A second run prints `keeping ...` for both pairs and changes nothing; the script never overwrites a key.

Put the printed values into `production.tfvars` in place of the placeholders and upload it again. The public values can also be read at any time:

```bash
aws ssm get-parameter --region ap-south-1 --name /motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY --query Parameter.Value --output text
aws ssm get-parameter --region ap-south-1 --name /motionile-deploy/production/CLOUDFRONT_PUBLIC_KEY_PEM --query Parameter.Value --output text
```

## 5. Apply production in two phases

The CloudFront distribution needs a validated certificate, and the certificate needs a DNS record that exists only after the first apply.

1. Start `motionile-infra` with `STACK=production ACTION=apply` and read the Plan log. Expected result: a plan that creates the environment, the pipeline and project `motionile-production-release`, their roles, the buckets `motionile-production-<ACCOUNT_ID>-release-artifacts` and `motionile-production-<ACCOUNT_ID>-pipeline-artifacts`, the function and schedule `motionile-production-ssh-rule-sweeper` and the rule `motionile-production-release-direct-codebuild-call`, and no `aws_iam_openid_connect_provider`. A missing variables file fails at once with `s3://.../config/production.tfvars is missing`.

2. Approve. The Apply stage applies exactly the saved plan; RDS and the first CloudFront resources take tens of minutes. Expected result: `Apply complete!` and the outputs, including `dns_records`, `elastic_ip` and `release_pipeline`. A plan that went stale because the state changed in between fails with `Saved plan is stale`; start a new execution.

3. Create the DNS records from `dns_records` and confirm the alert subscription ([bootstrap-aws.md](bootstrap-aws.md#13-create-the-dns-records), steps 13 to 15). Wait until `cdn.<PRODUCTION_DOMAIN>` is `ISSUED` in ACM in `us-east-1`.

4. Set `enable_cdn = true` in `production.tfvars`, upload it again and repeat steps 1 and 2. Then add the `cdn` CNAME ([bootstrap-aws.md](bootstrap-aws.md#17-add-the-cdn-cname)).

## 6. Secrets and the database

Follow [production-launch.md](production-launch.md) steps 3 and 5 and [database-roles.md](database-roles.md#11-rds-production-and-staging-enable_rds--true) to create the database roles and upload the owner parameters with `infra/scripts/put-parameters.sh`; it runs from any shell with the AWS CLI v2 and Bash 4, AWS CloudShell included. Add the Hugging Face read token for the Prompt Guard export to the same file, which stores it under `/motionile-deploy/production/` with the deploy key:

```text
HF_TOKEN=<HUGGING_FACE_READ_TOKEN>
DATABASE_MIGRATION_URL=postgresql://motionile:<OWNER_PASSWORD>@<RDS_ENDPOINT>:5432/motionile?sslmode=verify-full
```

`put-parameters.sh` refuses `DEPLOY_SSH_PRIVATE_KEY`, `DEPLOY_SSH_PUBLIC_KEY` and `CLOUDFRONT_PUBLIC_KEY_PEM`, which only `generate-keys.sh` writes. `DEPLOY_SSH_KNOWN_HOSTS` needs no upload: the first release stores it.

## 7. CI and branch protection

`motionile-ci` runs on every pull request and on every push to `develop` and `prod`: `pnpm verify`, gitleaks over the full history and the Trivy configuration scan of `infra/` and `deploy/`. It reports the commit status `motionile-ci` to GitHub. While Actions is unavailable, require that status context instead of `ci-ok` on `develop` and `prod`: **GitHub → Settings → Branches → the rule of `develop` (then `prod`) → Require status checks to pass → add `motionile-ci`, remove `ci-ok`**. Put `ci-ok` back when Actions returns.

Pull requests from forks build only after a maintainer comments on them. Follow a build with `aws logs tail /aws/codebuild/motionile-ci --region ap-south-1 --follow`. A release accepts a `SUCCEEDED` build of its commit only when GitHub started it (`initiator` `GitHub-Hookshot/...`) or when it ran exactly the project's buildspec, image, compute type, privileged mode, environment variables and service role; a build with any override never counts. To run CI for a commit that has no build among the last 300 (for example an old rollback target), start one without any override; the project holds no secrets, and the start raises the direct-build alert, which is expected here:

```bash
aws codebuild start-build --region ap-south-1 --project-name motionile-ci --source-version <COMMIT_SHA>
```

## 8. Release

Start `motionile-production-release` and approve it (section 2). Before the approval, check that the commit of the execution is the `prod` commit you mean to release. The build:

1. refuses, in its embedded buildspec, a build that the pipeline did not start, a checkout other than the approved commit, a commit that is not on `origin/prod` and a commit that predates the hardened pipeline (`refused - ...`); revokes every tcp port 22 rule whose description starts with `codebuild-` (`revoked the stale port 22 rule ...`); refuses a commit without a `SUCCEEDED` build of `motionile-ci` that GitHub started or that ran the project's own buildspec (`has no SUCCEEDED build`); and uses the commit as the image tag and `sha-<12 characters>` as the release;
2. when neither tag exists, builds `production/motionile-api` with the Prompt Guard export (`HF_TOKEN` as a BuildKit secret) and `production/motionile-worker` with the host Docker engine, checks the parity gate, scans both saved images with Trivy (`HIGH`, `CRITICAL`, fixed only), pushes both and writes the trust record `/motionile-deploy/production/images/<SHA>` (`wrote the trust record`); when both tags exist, deploys them only if the record exists and both digests match (`both images of <SHA> match the trust record`);
3. writes CycloneDX SBOMs of both images to `s3://motionile-production-<ACCOUNT_ID>-release-artifacts/sbom/<release>/`;
4. on the first release, reads the `ssh-ed25519` host key from the console output of the instance and stores `<ELASTIC_IP> ssh-ed25519 <KEY>` as `/motionile-deploy/production/DEPLOY_SSH_KNOWN_HOSTS` (`pinned the host key of ...`);
5. opens tcp port 22 for its own IP only (rule description `codebuild-<epoch seconds>-<build ID>`), connects with `StrictHostKeyChecking yes`, uploads `deploy/`, runs `deploy.sh <tag> <release>` with the owner URL on its standard input, and revokes port 22 and deletes the key as soon as `deploy.sh` returns;
6. rolls out the ECS render service when `render_on_ecs` is on and checks `/health/ready` and the version of both `/health/live`.

The Smoke stage then runs `motionile-production-smoke`, whose role can only write logs, which installs Node.js and pnpm pinned by digest and runs the Playwright smoke project against `WEB_URL` with every AWS credential variable unset (`the smoke test passed against ...`).

Expected result: the execution `Succeeded`, the release log ends with `released <SHA> to production as sha-<12 characters>` and the smoke log with `the smoke test passed`. `curl -fsS https://api.<PRODUCTION_DOMAIN>/health/live` reports the same version. A second release of the same commit rebuilds nothing.

If the build fails after `deploy.sh` started, read its lines in the same log ([deploy-and-rollback.md](deploy-and-rollback.md#what-deploysh-does)): a failed migration or seed changes no running service, and a failed health check inside `deploy.sh` already rolled back to the previous tag. A failed HTTPS check or smoke test after `deploy.sh` succeeded rolls back nothing; decide as in [deploy-and-rollback.md](deploy-and-rollback.md#roll-back-by-hand).

## 9. Roll back

- **Automatic:** `deploy.sh` restores the previous tag and release when the new one fails its health checks.
- **Through the pipeline, to an earlier `prod` commit:** start the release at that commit and approve it. Its images and trust record exist, so nothing is rebuilt, and its `deploy/` bundle is uploaded:

  ```bash
  aws codepipeline start-pipeline-execution --region ap-south-1 --name motionile-production-release \
    --source-revisions actionName=Source,revisionType=COMMIT_ID,revisionValue=<PREVIOUS_COMMIT_SHA> \
    --query pipelineExecutionId --output text
  ```

  Check the migrations between the two commits first ([deploy-and-rollback.md](deploy-and-rollback.md#2-check-the-migrations-between-the-two-tags)). The release reports `sha-<12 characters of PREVIOUS_COMMIT_SHA>`. The commit must still be on `prod` and have a `SUCCEEDED` `motionile-ci` build (section 7). If its images expired from ECR (only the last 30 tags are kept), the release stops with `exists but the images of`; delete its trust record (section 10) and start again to rebuild them. Commits from before the change that introduced this pipeline have no trust record, no CI build and an older release script, and cannot be rolled back this way.

- **By redeploying the previous trusted images by hand on the instance:** [deploy-and-rollback.md](deploy-and-rollback.md#3a-roll-back-with-deploysh) 3a or 3b, with `<RELEASE_VERSION_OF_TAG>` set to `sha-<first 12 characters of TAG>`. Use a tag that has a trust record: `aws ssm get-parameter --region ap-south-1 --name /motionile-deploy/production/images/<TAG> --query Parameter.Value --output text`.

## 10. Operations

- **Infrastructure changes:** merge the change to `prod` or upload the changed `config/production.tfvars`, start `motionile-infra` with `ACTION=apply`, read the plan and approve. `ACTION=plan` only plans. The S3 backend holds a lock file during a plan and an apply.
- **Bootstrap changes:** `STACK=bootstrap ACTION=apply`; the apply saves the state back to the bucket. Changes to the infra or release projects raise the direct-build alert, because the apply role updates them.
- **A configuration-change alert** ([alarms.md](alarms.md#delivery-config-change)): a pipeline, project, webhook or source credential was created, changed or deleted. Expected after an approved apply of the bootstrap stack or of an environment with `codebuild_pipeline`; anything else is an incident.
- **A direct-build alert** ([alarms.md](alarms.md#direct-codebuild-call)): someone called CodeBuild on a pipeline project outside CodePipeline. Read the event (`userIdentity.arn`, `eventName`, `requestParameters`) in the message and the build's log, and treat an unexplained call as an incident ([incident-response.md](incident-response.md)).
- **A stale port 22 rule:** the next release revokes every tcp port 22 `codebuild-*` rule first, and every 15 minutes the sweeper revokes each such rule whose release build is no longer `IN_PROGRESS`, whose time is in the future or older than the release timeout, or whose description does not name a release build, and reports it to the alert topic. To remove one at once:

  ```bash
  aws ec2 describe-security-group-rules --region ap-south-1 \
    --filters "Name=group-id,Values=<SECURITY_GROUP_ID>" \
    --query 'SecurityGroupRules[?FromPort==`22`].[SecurityGroupRuleId,CidrIpv4,Description]' --output text
  aws ec2 revoke-security-group-ingress --region ap-south-1 --group-id <SECURITY_GROUP_ID> --security-group-rule-ids <SECURITY_GROUP_RULE_ID>
  ```

- **A replaced instance** has a new host key, and the release stops with `Host key verification failed`. An administrator deletes the pinned line; the next release pins the new key from the console output. The release role can only create the pin, never overwrite or delete it:

  ```bash
  aws ssm delete-parameter --region ap-south-1 --name /motionile-deploy/production/DEPLOY_SSH_KNOWN_HOSTS
  ```

- **An image tag without a trust record** (`exist without the trust record` or `only production/motionile-api:<SHA> exists`) means a push happened outside a completed release, for example a release killed between pushing and recording. Nothing deploys it. Delete the tags of that commit, then start the release again to build, gate and record both:

  ```bash
  aws ecr batch-delete-image --region ap-south-1 --repository-name production/motionile-api --image-ids imageTag=<SHA>
  aws ecr batch-delete-image --region ap-south-1 --repository-name production/motionile-worker --image-ids imageTag=<SHA>
  ```

- **A trust record without its images** (`exists but the images of`): the tags expired. Delete the record and release again: `aws ssm delete-parameter --region ap-south-1 --name /motionile-deploy/production/images/<SHA>`.
- **A new deploy SSH key:** delete both `/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY` and `DEPLOY_SSH_PUBLIC_KEY`, run `ACTION=keys`, put the new public key in `ci_ssh_public_key` and add it to `/home/deploy/.ssh/authorized_keys` on the instance through Session Manager before the next release; cloud-init only installs the key at first boot.
- **Docker Hub rate limits** (`toomanyrequests` while pulling `python`) or a failed Trivy database download: start the release again later.
- **A plan fails with `AccessDenied`:** the plan role's `ReadOnlyAccess` lacks a read action a new resource needs, or the inline `deny-secrets-and-data` policy blocks it. That policy denies `kms:Decrypt` except through S3, every `ssm:GetParameter*` on `/motionile-deploy/*` and on any parameter except the `infra` rows, the AWS public parameters and `AmazonCloudWatch-motionile-*`, `s3:GetObject*` outside the state and pipeline artifact buckets, log reads (including live tails, log records, unmasking and RDS log downloads), `secretsmanager:GetSecretValue`, ECR layer downloads, console output, screenshots and passwords, `ssm:GetCommandInvocation`, and `lambda:GetFunction` except on the sweepers. Add a missing read action to `data.aws_iam_policy_document.infra_plan` in `infra/aws/modules/delivery/main.tf`; widen a deny only for a value that holds no secret, and say why in the pull request.
- **When GitHub Actions returns:** fill the GitHub environments as in [github-setup.md](github-setup.md), require `ci-ok` again and deploy from Actions; set `codebuild_pipeline = false` and apply once the buckets are emptied to remove the release pipeline. Only the account root can empty the SBOM bucket, or an administrator removes its bucket policy first.
- **When staging is added:** apply staging, then set `promotion_source_repository_arns` of production to staging's repositories again; production deploys only commits that staging deployed, by promotion ([ADR 0093](../adr/0093-codebuild-delivery-and-production-first-launch.md)).

## What replaces the GitHub variables and secrets

| GitHub Actions                                                  | CodePipeline and CodeBuild                                                                                            |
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
| Required reviewers on the `production` environment              | The manual approval of `motionile-<env>-release`                                                                      |
| The `ci-ok` required check                                      | The `motionile-ci` commit status, which every release also requires for its commit                                    |
| Promotion from staging ECR (`promote-from: staging`)            | Built once in the environment's own ECR until staging exists, trusted through `/motionile-deploy/<env>/images/<sha>`  |
| `release.yml` version and tag                                   | None: CodeBuild releases are `sha-<12 characters>` and create no tag                                                  |
| `release-sbom` artifact and the release attachments             | `s3://motionile-<env>-<ACCOUNT_ID>-release-artifacts/sbom/<release>/`                                                 |
| GitHub deployment record and run logs                           | Pipeline execution history and `/aws/codebuild/motionile-<env>-release`                                               |
| Repository variables `STAGING_WEB_URL`, `STAGING_API_URL`       | None: `nightly.yml` and `load-staging.yml` do not run without Actions and staging                                     |
| Applying `infra/aws` from a workstation                         | `motionile-infra` with `STACK`, `ACTION` and an approval                                                              |
