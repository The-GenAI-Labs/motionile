mock_provider "aws" {
  mock_data "aws_region" {
    defaults = { region = "ap-south-1" }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{}" }
  }
}

mock_provider "archive" {
  mock_data "archive_file" {
    defaults = {
      output_base64sha256 = "47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU="
    }
  }
}

override_resource {
  target = aws_s3_bucket.artifacts
  values = { arn = "arn:aws:s3:::motionile-test-123456789012-release-artifacts" }
}

override_resource {
  target = aws_s3_bucket.pipeline
  values = { arn = "arn:aws:s3:::motionile-test-123456789012-pipeline-artifacts" }
}

override_resource {
  target = aws_iam_role.release
  values = { arn = "arn:aws:iam::123456789012:role/motionile-test-release-codebuild" }
}

override_resource {
  target = aws_iam_role.pipeline
  values = { arn = "arn:aws:iam::123456789012:role/motionile-test-release-pipeline" }
}

override_resource {
  target = aws_iam_role.smoke
  values = { arn = "arn:aws:iam::123456789012:role/motionile-test-smoke-codebuild" }
}

override_resource {
  target = aws_codebuild_project.smoke
  values = { arn = "arn:aws:codebuild:ap-south-1:123456789012:project/motionile-test-smoke" }
}

override_resource {
  target = aws_cloudwatch_log_group.smoke
  values = { arn = "arn:aws:logs:ap-south-1:123456789012:log-group:/aws/codebuild/motionile-test-smoke" }
}

override_resource {
  target = aws_iam_role.sweeper
  values = { arn = "arn:aws:iam::123456789012:role/motionile-test-ssh-rule-sweeper" }
}

override_resource {
  target = aws_iam_role.sweeper_schedule
  values = { arn = "arn:aws:iam::123456789012:role/motionile-test-ssh-rule-sweeper-schedule" }
}

override_resource {
  target = aws_cloudwatch_log_group.release
  values = { arn = "arn:aws:logs:ap-south-1:123456789012:log-group:/aws/codebuild/motionile-test-release" }
}

override_resource {
  target = aws_cloudwatch_log_group.sweeper
  values = { arn = "arn:aws:logs:ap-south-1:123456789012:log-group:/aws/lambda/motionile-test-ssh-rule-sweeper" }
}

override_resource {
  target = aws_codebuild_project.release
  values = { arn = "arn:aws:codebuild:ap-south-1:123456789012:project/motionile-test-release" }
}

override_resource {
  target = aws_lambda_function.sweeper
  values = { arn = "arn:aws:lambda:ap-south-1:123456789012:function:motionile-test-ssh-rule-sweeper" }
}

variables {
  name                           = "motionile-test"
  environment                    = "staging"
  repository_url                 = "https://github.com/example/motionile.git"
  source_branch                  = "prod"
  codeconnections_connection_arn = "arn:aws:codeconnections:ap-south-1:123456789012:connection/d0b0e5c6-c848-4534-93cc-c99a83ee6279"
  shared_deploy_policy_json      = "{}"
  deploy_parameter_key_arn       = "arn:aws:kms:ap-south-1:123456789012:key/11111111-2222-3333-4444-555555555555"
  instance_arn                   = "arn:aws:ec2:ap-south-1:123456789012:instance/i-0123456789abcdef0"
  security_group_arn             = "arn:aws:ec2:ap-south-1:123456789012:security-group/sg-0123456789abcdef0"
  artifact_bucket_name           = "motionile-test-123456789012-release-artifacts"
  pipeline_artifact_bucket_name  = "motionile-test-123456789012-pipeline-artifacts"
  ci_project_name                = "motionile-ci"
  alert_topic_arn                = "arn:aws:sns:ap-south-1:123456789012:motionile-test-alerts"
  alert_key_arn                  = "arn:aws:kms:ap-south-1:123456789012:key/66666666-7777-8888-9999-000000000000"
  buildspec_directory            = "../../../../deploy/codebuild"
  deploy_parameter_arns = {
    DATABASE_MIGRATION_URL    = "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/DATABASE_MIGRATION_URL"
    HF_TOKEN                  = "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/HF_TOKEN"
    DEPLOY_SSH_PRIVATE_KEY    = "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/DEPLOY_SSH_PRIVATE_KEY"
    DEPLOY_SSH_PUBLIC_KEY     = "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/DEPLOY_SSH_PUBLIC_KEY"
    DEPLOY_SSH_KNOWN_HOSTS    = "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/DEPLOY_SSH_KNOWN_HOSTS"
    CLOUDFRONT_PUBLIC_KEY_PEM = "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/CLOUDFRONT_PUBLIC_KEY_PEM"
  }
  deployment_variables = {
    TARGET_ENVIRONMENT = "staging"
    AWS_REGION         = "ap-south-1"
    ECR_REGISTRY       = "123456789012.dkr.ecr.ap-south-1.amazonaws.com"
    SECURITY_GROUP_ID  = "sg-0123456789abcdef0"
    INSTANCE_ID        = "i-0123456789abcdef0"
    DEPLOY_HOST        = "203.0.113.10"
    API_URL            = "https://api.example.com"
    MCP_URL            = "https://mcp.example.com"
    WEB_URL            = "https://example.com"
  }
}

run "only_codebuild_for_this_project_and_account_may_assume_the_role" {
  command = plan

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.assume.statement : [
        toset(statement.actions) == toset(["sts:AssumeRole"]),
        [for principal in statement.principals : principal.type == "Service" && principal.identifiers == toset(["codebuild.amazonaws.com"])],
      ]
    ]))
    error_message = "Only codebuild.amazonaws.com may assume the release role."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.assume.statement :
      contains([for condition in statement.condition : "${condition.test} ${condition.variable} ${join(",", condition.values)}"], "StringEquals aws:SourceAccount 123456789012") &&
      contains([for condition in statement.condition : "${condition.test} ${condition.variable} ${join(",", condition.values)}"], "ArnEquals aws:SourceArn arn:aws:codebuild:ap-south-1:123456789012:project/motionile-test-release")
    ])
    error_message = "The trust policy must name the account and the release project."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.pipeline_assume.statement :
      contains([for condition in statement.condition : "${condition.test} ${condition.variable} ${join(",", condition.values)}"], "StringEquals aws:SourceAccount 123456789012") &&
      contains([for condition in statement.condition : "${condition.test} ${condition.variable} ${join(",", condition.values)}"], "ArnEquals aws:SourceArn arn:aws:codepipeline:ap-south-1:123456789012:motionile-test-release") &&
      alltrue([for principal in statement.principals : principal.identifiers == toset(["codepipeline.amazonaws.com"])])
    ])
    error_message = "Only the release pipeline of this account may assume the pipeline role."
  }
}

run "the_release_runs_only_from_the_pipeline_after_a_manual_approval" {
  command = plan

  assert {
    condition     = [for stage in aws_codepipeline.release.stage : stage.name] == ["Source", "Approve", "Release", "Smoke"]
    error_message = "The release pipeline must be Source, then a manual approval, then the release, then the smoke test."
  }

  assert {
    condition = alltrue(flatten([
      for stage in aws_codepipeline.release.stage : [
        for action in stage.action :
        jsondecode(action.configuration["EnvironmentVariables"]) == [{ name = "SOURCE_COMMIT", value = "#{SourceVariables.CommitId}", type = "PLAINTEXT" }]
      ] if contains(["Release", "Smoke"], stage.name)
    ]))
    error_message = "The release and the smoke test receive the approved commit, which their buildspecs compare with HEAD."
  }

  assert {
    condition = alltrue(flatten([
      for stage in aws_codepipeline.release.stage : [
        for action in stage.action : action.provider == "Manual" && action.category == "Approval"
      ] if stage.name == "Approve"
    ]))
    error_message = "The Approve stage must be a manual approval."
  }

  assert {
    condition = alltrue(flatten([
      for stage in aws_codepipeline.release.stage : [
        for action in stage.action :
        action.configuration["BranchName"] == "prod" && action.configuration["OutputArtifactFormat"] == "CODEBUILD_CLONE_REF" && action.configuration["DetectChanges"] == "false" && action.configuration["FullRepositoryId"] == "example/motionile"
      ] if stage.name == "Source"
    ]))
    error_message = "The source must be a full clone of the source branch and start nothing on push by default."
  }

  assert {
    condition     = aws_codepipeline.release.pipeline_type == "V2" && length(aws_codepipeline.release.trigger) == 0
    error_message = "The release pipeline is V2 and has no trigger unless build_on_push is set."
  }

  assert {
    condition = alltrue([
      for source in aws_codebuild_project.release.source :
      source.type == "CODEPIPELINE" && alltrue([
        for check in [
          "test \"$CODEBUILD_INITIATOR\" = \"codepipeline/motionile-test-release\"",
          "test \"$(git rev-parse HEAD)\" = \"$SOURCE_COMMIT\"",
          "git merge-base --is-ancestor HEAD \"refs/remotes/origin/prod\"",
          "test -f \"deploy/codebuild/release.yml.tftpl\"",
          "    SOURCE_BRANCH: \"prod\"",
          "    CI_PROJECT_NAME: \"motionile-ci\"",
          "    WEB_URL: \"https://example.com\"",
          "    ARTIFACT_BUCKET: \"motionile-test-123456789012-release-artifacts\"",
        ] : strcontains(source.buildspec, check)
      ])
    ])
    error_message = "The release project takes its source only from the pipeline and runs the buildspec OpenTofu rendered, with its checks and routing values."
  }

  assert {
    condition     = !strcontains(aws_codebuild_project.release.source[0].buildspec, join("", ["$", "{"])) && !strcontains(aws_codebuild_project.release.source[0].buildspec, join("", ["%", "{"]))
    error_message = "Every template value must be rendered."
  }

  assert {
    condition     = aws_codebuild_project.release.environment[0].privileged_mode && aws_codebuild_project.release.concurrent_build_limit == 1 && aws_codebuild_project.release.artifacts[0].type == "CODEPIPELINE"
    error_message = "The release project must run Docker and never run two releases at once."
  }

  assert {
    condition     = length(aws_codebuild_project.release.environment[0].environment_variable) == 0 && length(aws_codebuild_project.smoke.environment[0].environment_variable) == 0
    error_message = "Routing values live in the rendered buildspecs, not in project variables a StartBuild could override, and no secret is ever a variable."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.pipeline.statement :
      !contains(statement.actions, "codebuild:StartBuild") || statement.resources == toset(["arn:aws:codebuild:ap-south-1:123456789012:project/motionile-test-release", "arn:aws:codebuild:ap-south-1:123456789012:project/motionile-test-smoke"])
    ])
    error_message = "The pipeline role may start only the release and smoke projects."
  }
}

run "the_smoke_test_runs_in_its_own_project_whose_role_only_writes_logs" {
  command = plan

  assert {
    condition = toset(flatten([for statement in data.aws_iam_policy_document.smoke.statement : statement.actions])) == toset([
      "logs:CreateLogStream", "logs:PutLogEvents", "codeconnections:UseConnection", "codestar-connections:UseConnection", "s3:GetObject", "s3:GetObjectVersion",
    ])
    error_message = "The smoke role may only write its logs and read the approved commit."
  }

  assert {
    condition     = !aws_codebuild_project.smoke.environment[0].privileged_mode && strcontains(aws_codebuild_project.smoke.source[0].buildspec, "    WEB_URL: \"https://example.com\"") && strcontains(aws_codebuild_project.smoke.source[0].buildspec, "codepipeline/motionile-test-release")
    error_message = "The smoke project runs without Docker, against WEB_URL, only from the release pipeline."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.release.statement :
      !contains(statement.actions, "codebuild:BatchGetProjects") || statement.resources == toset(["arn:aws:codebuild:ap-south-1:123456789012:project/motionile-ci"])
    ])
    error_message = "The release role reads only the CI project, to compare a build's buildspec with it."
  }
}

run "only_the_pipeline_role_and_the_root_write_or_delete_pipeline_artifacts" {
  command = plan

  assert {
    condition = length([for statement in data.aws_iam_policy_document.pipeline_bucket.statement : statement if statement.sid == "OnlyThePipelineWritesOrDeletesArtifacts"]) == 1 && alltrue(flatten([
      for statement in data.aws_iam_policy_document.pipeline_bucket.statement : [
        statement.effect == "Deny",
        toset(statement.actions) == toset(["s3:PutObject", "s3:DeleteObject*"]),
        [for condition in statement.condition : condition.test == "ArnNotEquals" && condition.variable == "aws:PrincipalArn" && toset(condition.values) == toset(["arn:aws:iam::123456789012:role/motionile-test-release-pipeline", "arn:aws:iam::123456789012:root"])],
      ] if statement.sid == "OnlyThePipelineWritesOrDeletesArtifacts"
    ]))
    error_message = "The pipeline artifact bucket must deny writes and deletes to every principal but the pipeline role and the account root."
  }
}

run "build_on_push_adds_a_trigger_that_still_waits_for_the_approval" {
  command = plan

  variables {
    build_on_push = true
  }

  assert {
    condition = length(aws_codepipeline.release.trigger) == 1 && alltrue(flatten([
      for trigger in aws_codepipeline.release.trigger : [
        for configuration in trigger.git_configuration : [
          for push in configuration.push : [for branches in push.branches : branches.includes == tolist(["prod"])]
        ]
      ]
    ]))
    error_message = "build_on_push must add a push trigger for the source branch only."
  }

  assert {
    condition     = [for stage in aws_codepipeline.release.stage : stage.name] == ["Source", "Approve", "Release", "Smoke"]
    error_message = "A push-started execution must still wait for the approval."
  }
}

run "the_role_reads_its_parameters_and_creates_the_host_key_and_trust_records_only_once" {
  command = plan

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.release.statement :
      !contains(statement.actions, "ssm:GetParameter") || (
        statement.sid == "ReadReleaseParameters" && statement.resources == toset([
          var.deploy_parameter_arns["DATABASE_MIGRATION_URL"],
          var.deploy_parameter_arns["HF_TOKEN"],
          var.deploy_parameter_arns["DEPLOY_SSH_PRIVATE_KEY"],
          var.deploy_parameter_arns["DEPLOY_SSH_KNOWN_HOSTS"],
        ])
        ) || (
        statement.sid == "ReadImageTrustRecords" && statement.resources == toset(["arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/images/*"])
      )
    ])
    error_message = "ssm:GetParameter must cover exactly the four release parameters and the image trust records."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.release.statement :
      !contains(statement.actions, "ssm:PutParameter") || (
        statement.resources == toset([var.deploy_parameter_arns["DEPLOY_SSH_KNOWN_HOSTS"], "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/images/*"]) &&
        contains([for condition in statement.condition : "${condition.test} ${condition.variable} ${join(",", condition.values)}"], statement.effect == "Deny" ? "StringEquals ssm:Overwrite true" : "StringEquals ssm:Overwrite false")
      )
    ])
    error_message = "ssm:PutParameter must cover only the host key and the trust records, and only without Overwrite."
  }

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.release.statement : [
        for condition in statement.condition :
        condition.variable != "kms:EncryptionContext:PARAMETER_ARN" || (statement.sid == "EncryptThePinnedHostKey" ? toset(condition.values) == toset([var.deploy_parameter_arns["DEPLOY_SSH_KNOWN_HOSTS"]]) : !contains(toset(condition.values), var.deploy_parameter_arns["DEPLOY_SSH_PUBLIC_KEY"]))
      ] if length(setintersection(toset(statement.actions), toset(["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey"]))) > 0
    ]))
    error_message = "KMS use must be bound to the release parameters, and encryption to the host key alone."
  }

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.release.statement : [
        for action in statement.actions : !endswith(action, "*")
      ]
    ]))
    error_message = "No release statement may grant a wildcard action."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.release.statement :
      (!contains(statement.actions, "ec2:GetConsoleOutput") || statement.resources == toset([var.instance_arn])) &&
      (!contains(statement.actions, "codeconnections:UseConnection") || (statement.resources == toset([var.codeconnections_connection_arn]) && contains([for condition in statement.condition : "${condition.variable}=${join(",", condition.values)}"], "codeconnections:FullRepositoryId=example/motionile"))) &&
      (!contains(statement.actions, "s3:PutObject") || statement.resources == toset(["arn:aws:s3:::motionile-test-123456789012-release-artifacts/sbom/*"])) &&
      (!contains(statement.actions, "codebuild:BatchGetBuilds") || statement.resources == toset(["arn:aws:codebuild:ap-south-1:123456789012:project/motionile-ci"]))
    ])
    error_message = "Console output, the connection, the SBOM upload and the CI lookup must each be scoped to their one resource."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.release.statement :
      !contains(statement.actions, "codeconnections:GetConnectionToken") && !contains(statement.actions, "ecr:PutImage") || statement.sid == "EcrPushAndPull"
    ])
    error_message = "The release role clones only through UseConnection and pushes no build cache."
  }
}

run "only_the_release_role_and_the_root_write_or_delete_sboms" {
  command = plan

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.artifacts.statement : [
        statement.effect == "Deny",
        toset(statement.actions) == toset(["s3:PutObject", "s3:DeleteObject*"]),
        [for condition in statement.condition : condition.test == "ArnNotEquals" && condition.variable == "aws:PrincipalArn" && toset(condition.values) == toset(["arn:aws:iam::123456789012:role/motionile-test-release-codebuild", "arn:aws:iam::123456789012:root"])],
      ] if statement.sid == "OnlyTheReleaseRoleWritesOrDeletesSboms"
    ]))
    error_message = "The SBOM bucket must deny writes and deletes to every principal but the release role and the account root."
  }

  assert {
    condition     = toset([for statement in data.aws_iam_policy_document.artifacts.statement : statement.sid if statement.effect == "Deny"]) == toset(["DenyInsecureTransport", "DenyOutdatedTls", "OnlyTheReleaseRoleWritesOrDeletesSboms"])
    error_message = "The SBOM bucket must deny insecure transport, TLS older than 1.2 and foreign writers."
  }

  assert {
    condition     = aws_s3_bucket_public_access_block.artifacts.block_public_policy && aws_s3_bucket_public_access_block.artifacts.restrict_public_buckets
    error_message = "The SBOM bucket must stay private."
  }

  assert {
    condition     = alltrue([for rule in aws_s3_bucket_lifecycle_configuration.artifacts.rule : alltrue([for expiration in rule.expiration : expiration.days >= 1095])])
    error_message = "SBOMs are kept for at least 1095 days."
  }
}

run "a_shorter_sbom_retention_is_refused" {
  command = plan

  variables {
    artifact_retention_days = 365
  }

  expect_failures = [var.artifact_retention_days]
}

run "the_sweeper_revokes_only_on_the_security_group_and_reports_to_the_alert_topic" {
  command = plan

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.sweeper.statement :
      (!contains(statement.actions, "ec2:RevokeSecurityGroupIngress") || statement.resources == toset([var.security_group_arn])) &&
      (!contains(statement.actions, "sns:Publish") || statement.resources == toset([var.alert_topic_arn])) &&
      (!contains(statement.actions, "kms:GenerateDataKey") || statement.resources == toset([var.alert_key_arn])) &&
      (!contains(statement.actions, "logs:PutLogEvents") || statement.resources == toset(["arn:aws:logs:ap-south-1:123456789012:log-group:/aws/lambda/motionile-test-ssh-rule-sweeper:*"])) &&
      (!contains(statement.actions, "codebuild:BatchGetBuilds") || statement.resources == toset(["arn:aws:codebuild:ap-south-1:123456789012:project/motionile-test-release"]))
    ])
    error_message = "The sweeper may revoke only on the application security group, publish only to the alert topic and log only to its own group."
  }

  assert {
    condition = toset(flatten([for statement in data.aws_iam_policy_document.sweeper.statement : statement.actions])) == toset([
      "logs:CreateLogStream", "logs:PutLogEvents", "ec2:DescribeSecurityGroupRules", "ec2:RevokeSecurityGroupIngress", "codebuild:BatchGetBuilds", "sns:Publish", "kms:GenerateDataKey", "kms:Decrypt",
    ])
    error_message = "The sweeper role gets exactly its logs, the rule lookup, the revoke and the report."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.sweeper_assume.statement :
      contains([for condition in statement.condition : "${condition.test} ${condition.variable} ${join(",", condition.values)}"], "ArnEquals aws:SourceArn arn:aws:lambda:ap-south-1:123456789012:function:motionile-test-ssh-rule-sweeper")
    ])
    error_message = "Only the sweeper function may assume the sweeper role."
  }

  assert {
    condition     = aws_lambda_function.sweeper.environment[0].variables["MAX_AGE_SECONDS"] == "10800" && aws_lambda_function.sweeper.environment[0].variables["SECURITY_GROUP_ID"] == "sg-0123456789abcdef0" && aws_lambda_function.sweeper.environment[0].variables["RELEASE_PROJECT_NAME"] == "motionile-test-release" && aws_lambda_function.sweeper.handler == "ssh_rule_sweeper.handler"
    error_message = "The sweeper revokes rules older than the release timeout on the application security group."
  }

  assert {
    condition     = aws_scheduler_schedule.sweeper.schedule_expression == "rate(15 minutes)" && aws_scheduler_schedule.sweeper.target[0].arn == "arn:aws:lambda:ap-south-1:123456789012:function:motionile-test-ssh-rule-sweeper"
    error_message = "EventBridge Scheduler runs the sweeper every 15 minutes."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.sweeper_schedule.statement :
      statement.actions == toset(["lambda:InvokeFunction"]) && statement.resources == toset(["arn:aws:lambda:ap-south-1:123456789012:function:motionile-test-ssh-rule-sweeper"])
    ])
    error_message = "The schedule role may only invoke the sweeper."
  }
}

run "the_sweeper_age_follows_the_release_timeout" {
  command = plan

  variables {
    build_timeout_minutes = 120
  }

  assert {
    condition     = aws_lambda_function.sweeper.environment[0].variables["MAX_AGE_SECONDS"] == "7200"
    error_message = "MAX_AGE_SECONDS must equal the release timeout."
  }
}

run "direct_codebuild_calls_outside_the_pipeline_alert" {
  command = plan

  assert {
    condition = jsondecode(aws_cloudwatch_event_rule.direct_build.event_pattern).detail.eventName == ["StartBuild", "RetryBuild", "StartBuildBatch", "RetryBuildBatch", "UpdateProject"] && jsondecode(aws_cloudwatch_event_rule.direct_build.event_pattern).detail.userIdentity["$or"] == [
      { invokedBy = [{ exists = false }] },
      { invokedBy = [{ "anything-but" = ["codepipeline.amazonaws.com"] }] },
    ]
    error_message = "The rule must match every build start, retry and project change not invoked by CodePipeline."
  }

  assert {
    condition     = contains(jsondecode(aws_cloudwatch_event_rule.direct_build.event_pattern).detail["$or"], { requestParameters = { projectName = ["motionile-test-release", "motionile-test-smoke"] } })
    error_message = "The rule must watch the release and smoke projects."
  }

  assert {
    condition     = aws_cloudwatch_event_target.direct_build.arn == var.alert_topic_arn && startswith(aws_cloudwatch_event_rule.direct_build.name, "motionile-test-")
    error_message = "The rule must publish to the alert topic, whose policy admits rules named after the environment."
  }
}

run "a_release_buildspec_without_its_checks_is_refused" {
  command = plan

  variables {
    buildspec_directory = "tests/fixtures/unchecked"
  }

  expect_failures = [aws_codebuild_project.release, aws_codebuild_project.smoke]
}

run "a_missing_deployment_variable_is_refused" {
  command = plan

  variables {
    deployment_variables = {
      TARGET_ENVIRONMENT = "staging"
      AWS_REGION         = "ap-south-1"
    }
  }

  expect_failures = [var.deployment_variables]
}
