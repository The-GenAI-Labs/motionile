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

override_resource {
  target = aws_s3_bucket.pipeline_artifacts
  values = { arn = "arn:aws:s3:::motionile-pipeline-artifacts-123456789012" }
}

override_resource {
  target = aws_iam_role.infra_plan
  values = { arn = "arn:aws:iam::123456789012:role/motionile-infra-plan-codebuild" }
}

override_resource {
  target = aws_iam_role.infra_apply
  values = { arn = "arn:aws:iam::123456789012:role/motionile-infra-apply-codebuild" }
}

override_resource {
  target = aws_iam_role.infra_pipeline
  values = { arn = "arn:aws:iam::123456789012:role/motionile-infra-pipeline" }
}

override_resource {
  target = aws_iam_role.ci
  values = { arn = "arn:aws:iam::123456789012:role/motionile-ci-codebuild" }
}

override_resource {
  target = aws_kms_key.delivery
  values = { arn = "arn:aws:kms:ap-south-1:123456789012:key/11111111-2222-3333-4444-555555555555" }
}

override_resource {
  target = aws_sns_topic.delivery_alerts
  values = { arn = "arn:aws:sns:ap-south-1:123456789012:motionile-delivery-alerts" }
}

variables {
  codeconnections_connection_arn = "arn:aws:codeconnections:ap-south-1:123456789012:connection/d0b0e5c6-c848-4534-93cc-c99a83ee6279"
  alert_email                    = "alerts@example.com"
  state_bucket_name              = "motionile-tofu-state-123456789012"
  state_bucket_arn               = "arn:aws:s3:::motionile-tofu-state-123456789012"
  buildspec_directory            = "../../../../deploy/codebuild"
  parameter_catalog_path         = "../../../../deploy/parameters.csv"
}

run "the_plan_role_cannot_read_secrets_or_data_before_the_approval" {
  command = plan

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.infra_plan_deny.statement : statement.effect == "Deny"
    ])
    error_message = "Every statement of the plan deny policy must deny."
  }

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.infra_plan_deny.statement : [
        for condition in statement.condition :
        condition.test == "StringNotEquals" && condition.variable == "kms:ViaService" && toset(condition.values) == toset(["s3.ap-south-1.amazonaws.com"])
      ] if contains(statement.actions, "kms:Decrypt")
    ]))
    error_message = "kms:Decrypt is denied for everything but the S3 artifact store."
  }

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.infra_plan_deny.statement : [
        contains(statement.not_resources, "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile/*/APP_ENV"),
        contains(statement.not_resources, "arn:aws:ssm:ap-south-1::parameter/aws/service/*"),
        !contains(statement.not_resources, "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile/*/ENCRYPTION_KEYS"),
        !contains(statement.not_resources, "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile/*/DATABASE_URL"),
        toset(statement.actions) == toset(["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath", "ssm:GetParameterHistory"]),
      ] if statement.sid == "ReadOnlyTheParametersOpenTofuManagesOrLooksUp"
    ]))
    error_message = "The plan may read only the infra rows, the AWS public parameters and the CloudWatch agent configuration."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.infra_plan_deny.statement :
      statement.resources == toset(["arn:aws:ssm:*:123456789012:parameter/motionile-deploy/*"]) if statement.sid == "NeverReadDeployParameters"
    ])
    error_message = "The plan never reads a deploy-only parameter."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.infra_plan_deny.statement :
      statement.not_resources == toset(["arn:aws:s3:::motionile-tofu-state-123456789012/*", "arn:aws:s3:::motionile-pipeline-artifacts-123456789012/*"]) if statement.sid == "ReadObjectsOnlyFromTheStateAndArtifactBuckets"
    ])
    error_message = "The plan reads objects only from the state and artifact buckets."
  }

  assert {
    condition = toset(flatten([for statement in data.aws_iam_policy_document.infra_plan_deny.statement : statement.actions])) == toset([
      "kms:Decrypt", "ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath", "ssm:GetParameterHistory", "s3:GetObject*",
      "logs:GetLogEvents", "logs:FilterLogEvents", "logs:StartQuery", "logs:GetQueryResults", "logs:StartLiveTail", "logs:GetLogRecord", "logs:Unmask",
      "rds:DownloadDBLogFilePortion", "rds:DownloadCompleteDBLogFile", "secretsmanager:GetSecretValue",
      "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ec2:GetConsoleOutput", "ec2:GetConsoleScreenshot", "ec2:GetPasswordData",
      "ssm:GetCommandInvocation", "lambda:GetFunction",
    ])
    error_message = "The plan deny policy covers decrypt, parameters, objects, logs, secrets, image layers, consoles and function code."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.infra_plan_deny.statement :
      statement.not_resources == toset(["arn:aws:lambda:ap-south-1:123456789012:function:motionile-*-ssh-rule-sweeper", "arn:aws:lambda:ap-south-1:123456789012:function:motionile-*-ssh-rule-sweeper:*"]) if statement.sid == "ReadFunctionCodeOnlyOfTheSweepers"
    ])
    error_message = "The plan refreshes only the sweeper functions, whose code is in the repository."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.infra_plan_deny.statement :
      statement.resources == toset(["*"]) && length(setsubtract(toset([
        "rds:DownloadDBLogFilePortion", "rds:DownloadCompleteDBLogFile", "logs:StartLiveTail", "logs:GetLogRecord", "logs:Unmask",
        "ec2:GetConsoleScreenshot", "ssm:GetCommandInvocation",
      ]), statement.actions)) == 0 if statement.sid == "NeverReadLogsSecretsImagesOrConsoles"
    ]) && length([for statement in data.aws_iam_policy_document.infra_plan_deny.statement : statement if statement.sid == "NeverReadLogsSecretsImagesOrConsoles"]) == 1
    error_message = "The plan never reads database logs, live tails, log records, unmasked logs, console screenshots or command output."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.infra_plan.statement :
      !contains(statement.actions, "s3:PutObject") || statement.resources == toset(["arn:aws:s3:::motionile-pipeline-artifacts-123456789012/motionile-infra/PlanOutput/*"]) || statement.sid == "HoldTheStateLockWhilePlanning"
    ])
    error_message = "The plan role writes only the PlanOutput prefix of the artifact bucket."
  }

  assert {
    condition     = !anytrue([for statement in data.aws_iam_policy_document.infra_plan.statement : anytrue([for action in statement.actions : startswith(action, "codepipeline:")])])
    error_message = "The plan role has no CodePipeline write; a stage condition ends plan-only executions."
  }
}

run "the_apply_runs_only_the_approved_plan" {
  command = plan

  assert {
    condition     = [for stage in aws_codepipeline.infra.stage : stage.name] == ["Source", "Plan", "Approve", "Apply"]
    error_message = "The infra pipeline is Source, Plan, Approve, Apply."
  }

  assert {
    condition = alltrue(flatten([
      for stage in aws_codepipeline.infra.stage : [
        for entry in stage.before_entry : [
          for condition in entry.condition : condition.result == "FAIL" && alltrue([
            for rule in condition.rule :
            rule.rule_type_id[0].provider == "VariableCheck" && rule.configuration["Variable"] == "#{variables.ACTION}" && rule.configuration["Value"] == "plan" && rule.configuration["Operator"] == "NE"
          ])
        ]
      ] if stage.name == "Approve"
    ])) && length(flatten([for stage in aws_codepipeline.infra.stage : stage.before_entry if stage.name == "Approve"])) == 1
    error_message = "A VariableCheck before Approve ends every ACTION=plan execution."
  }

  assert {
    condition = alltrue(flatten([
      for stage in aws_codepipeline.infra.stage : [
        for action in stage.action : action.namespace == "PlanVariables"
      ] if stage.name == "Plan"
    ]))
    error_message = "The Plan action publishes its variables as PlanVariables."
  }

  assert {
    condition = alltrue(flatten([
      for stage in aws_codepipeline.infra.stage : [
        for action in stage.action : strcontains(action.configuration["CustomData"], "#{PlanVariables.PLAN_SHA256}")
      ] if stage.name == "Approve"
    ]))
    error_message = "The approval shows the digest of the plan it approves."
  }

  assert {
    condition = alltrue(flatten([
      for stage in aws_codepipeline.infra.stage : [
        for action in stage.action : contains(jsondecode(action.configuration["EnvironmentVariables"]), { name = "PLAN_SHA256", value = "#{PlanVariables.PLAN_SHA256}", type = "PLAINTEXT" })
      ] if stage.name == "Apply"
    ]))
    error_message = "The Apply action receives the approved plan digest."
  }

  assert {
    condition = alltrue([
      for check in [
        "test \"$CODEBUILD_INITIATOR\" = \"codepipeline/motionile-infra\"",
        "| sha256sum | cut -d' ' -f1)\" = \"$PLAN_SHA256\"",
        "git merge-base --is-ancestor HEAD \"refs/remotes/origin/prod\"",
        "test -f \"deploy/codebuild/release.yml.tftpl\"",
        "    STATE_BUCKET: \"motionile-tofu-state-123456789012\"",
        "    SOURCE_BRANCH: \"prod\"",
        "    TF_VAR_alert_email: \"alerts@example.com\"",
      ] : strcontains(aws_codebuild_project.infra_apply.source[0].buildspec, check)
    ])
    error_message = "The apply buildspec checks the initiator and the plan digest before anything else and carries its routing values."
  }

  assert {
    condition     = strcontains(aws_codebuild_project.infra_plan.source[0].buildspec, "exported-variables:\n    - PLAN_SHA256") && strcontains(aws_codebuild_project.infra_plan.source[0].buildspec, "test \"$CODEBUILD_INITIATOR\" = \"codepipeline/motionile-infra\"")
    error_message = "The plan buildspec exports PLAN_SHA256 and refuses other initiators."
  }

  assert {
    condition     = length(aws_codebuild_project.infra_plan.environment[0].environment_variable) == 0 && length(aws_codebuild_project.infra_apply.environment[0].environment_variable) == 0
    error_message = "Routing values live in the rendered buildspecs, not in project variables."
  }
}

run "only_the_pipeline_and_the_plan_write_pipeline_artifacts" {
  command = plan

  assert {
    condition = length([for statement in data.aws_iam_policy_document.pipeline_artifacts.statement : statement if statement.sid == "OnlyThePipelineAndThePlanWriteOrDeleteArtifacts"]) == 1 && alltrue(flatten([
      for statement in data.aws_iam_policy_document.pipeline_artifacts.statement : [
        statement.effect == "Deny",
        toset(statement.actions) == toset(["s3:PutObject", "s3:DeleteObject*"]),
        [for condition in statement.condition : condition.test == "ArnNotEquals" && condition.variable == "aws:PrincipalArn" && toset(condition.values) == toset(["arn:aws:iam::123456789012:role/motionile-infra-pipeline", "arn:aws:iam::123456789012:role/motionile-infra-plan-codebuild", "arn:aws:iam::123456789012:root"])],
      ] if statement.sid == "OnlyThePipelineAndThePlanWriteOrDeleteArtifacts"
    ]))
    error_message = "Only the pipeline role, the plan role and the account root may write or delete pipeline artifacts; the apply role may not."
  }

  assert {
    condition = length([for statement in data.aws_iam_policy_document.pipeline_artifacts.statement : statement if statement.sid == "ThePlanWritesOnlyItsPlanOutput"]) == 1 && alltrue(flatten([
      for statement in data.aws_iam_policy_document.pipeline_artifacts.statement : [
        statement.effect == "Deny",
        statement.not_resources == toset(["arn:aws:s3:::motionile-pipeline-artifacts-123456789012/motionile-infra/PlanOutput/*"]),
        [for condition in statement.condition : condition.test == "ArnEquals" && toset(condition.values) == toset(["arn:aws:iam::123456789012:role/motionile-infra-plan-codebuild"])],
      ] if statement.sid == "ThePlanWritesOnlyItsPlanOutput"
    ]))
    error_message = "The bucket policy confines the plan role's writes to the PlanOutput prefix."
  }
}

run "codebuild_and_pipeline_changes_outside_the_pipelines_alert" {
  command = plan

  assert {
    condition     = contains(jsondecode(aws_cloudwatch_event_rule.direct_build.event_pattern).detail["$or"], { requestParameters = { projectName = ["motionile-infra-plan", "motionile-infra-apply", "motionile-ci"] } })
    error_message = "The direct-build rule watches the plan, apply and CI projects."
  }

  assert {
    condition = toset(jsondecode(aws_cloudwatch_event_rule.config_change.event_pattern).detail.eventName) == toset([
      "CreatePipeline", "UpdatePipeline", "DeletePipeline", "CreateProject", "DeleteProject", "CreateWebhook", "UpdateWebhook", "DeleteWebhook", "ImportSourceCredentials",
    ])
    error_message = "The config-change rule watches pipeline, project, webhook and source credential changes."
  }

  assert {
    condition     = aws_cloudwatch_event_target.config_change.arn == "arn:aws:sns:ap-south-1:123456789012:motionile-delivery-alerts" && aws_cloudwatch_event_target.direct_build.arn == "arn:aws:sns:ap-south-1:123456789012:motionile-delivery-alerts"
    error_message = "Both rules publish to the delivery alert topic."
  }

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.delivery_alerts.statement : [
        for condition in statement.condition : toset(condition.values) == toset([
          "arn:aws:events:ap-south-1:123456789012:rule/motionile-infra-direct-codebuild-call",
          "arn:aws:events:ap-south-1:123456789012:rule/motionile-delivery-config-change",
        ])
      ]
    ]))
    error_message = "The topic admits only the two delivery rules."
  }
}
