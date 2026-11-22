data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

data "aws_region" "current" {}

locals {
  account_id               = data.aws_caller_identity.current.account_id
  partition                = data.aws_partition.current.partition
  region                   = data.aws_region.current.region
  codebuild_project_prefix = "arn:${local.partition}:codebuild:${local.region}:${local.account_id}:project"
  full_repository_id       = regex("^https://github\\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\\.git$", var.repository_url)[0]
  buildspec_directory      = var.buildspec_directory

  infra_pipeline_name     = "${var.project}-infra"
  infra_pipeline_arn      = "arn:${local.partition}:codepipeline:${local.region}:${local.account_id}:${local.infra_pipeline_name}"
  infra_plan_project_name = "${var.project}-infra-plan"
  infra_plan_project_arn  = "${local.codebuild_project_prefix}/${local.infra_plan_project_name}"
  infra_apply_name        = "${var.project}-infra-apply"
  infra_apply_project_arn = "${local.codebuild_project_prefix}/${local.infra_apply_name}"
  ci_project_name         = "${var.project}-ci"
  ci_project_arn          = "${local.codebuild_project_prefix}/${local.ci_project_name}"

  infra_project_variables = merge(
    {
      STATE_BUCKET                          = var.state_bucket_name
      SOURCE_BRANCH                         = var.infra_source_branch
      TF_VAR_codeconnections_connection_arn = var.codeconnections_connection_arn
    },
    var.alert_email == null ? {} : { TF_VAR_alert_email = var.alert_email },
  )
  infra_buildspec_variables = join("\n", [
    for name in sort(keys(local.infra_project_variables)) : "    ${name}: ${jsonencode(local.infra_project_variables[name])}"
  ])
  baseline_marker = "deploy/codebuild/release.yml.tftpl"
  infra_buildspecs = {
    for stage in ["plan", "apply"] : stage => templatefile("${local.buildspec_directory}/infra-${stage}.yml.tftpl", {
      pipeline_name   = local.infra_pipeline_name
      source_branch   = var.infra_source_branch
      baseline_marker = local.baseline_marker
      variables       = local.infra_buildspec_variables
    })
  }
  plan_output_prefix     = "${substr(local.infra_pipeline_name, 0, 20)}/${substr("PlanOutput", 0, 10)}"
  plan_output_objects    = "${aws_s3_bucket.pipeline_artifacts.arn}/${local.plan_output_prefix}/*"
  gated_buildspec_checks = ["codepipeline/${local.infra_pipeline_name}", "merge-base --is-ancestor HEAD", "= \"$SOURCE_COMMIT\"", local.baseline_marker]

  parameter_catalog    = csvdecode(file(var.parameter_catalog_path))
  infra_parameter_arns = [for row in local.parameter_catalog : "arn:${local.partition}:ssm:${local.region}:${local.account_id}:parameter/${var.project}/*/${row.name}" if row.source == "infra"]
  plan_readable_parameter_arns = concat(local.infra_parameter_arns, [
    "arn:${local.partition}:ssm:${local.region}::parameter/aws/service/*",
    "arn:${local.partition}:ssm:${local.region}:${local.account_id}:parameter/AmazonCloudWatch-${var.project}-*",
  ])
  plan_readable_bucket_objects = ["${var.state_bucket_arn}/*", "${aws_s3_bucket.pipeline_artifacts.arn}/*"]
  plan_readable_functions = [
    "arn:${local.partition}:lambda:${local.region}:${local.account_id}:function:${var.project}-*-ssh-rule-sweeper",
    "arn:${local.partition}:lambda:${local.region}:${local.account_id}:function:${var.project}-*-ssh-rule-sweeper:*",
  ]

  plan_action_variables = jsonencode([
    { name = "STACK", value = "#{variables.STACK}", type = "PLAINTEXT" },
    { name = "ACTION", value = "#{variables.ACTION}", type = "PLAINTEXT" },
    { name = "SOURCE_COMMIT", value = "#{SourceVariables.CommitId}", type = "PLAINTEXT" },
  ])
  apply_action_variables = jsonencode([
    { name = "STACK", value = "#{variables.STACK}", type = "PLAINTEXT" },
    { name = "ACTION", value = "#{variables.ACTION}", type = "PLAINTEXT" },
    { name = "SOURCE_COMMIT", value = "#{SourceVariables.CommitId}", type = "PLAINTEXT" },
    { name = "PLAN_SHA256", value = "#{PlanVariables.PLAN_SHA256}", type = "PLAINTEXT" },
  ])
}

resource "aws_s3_bucket" "pipeline_artifacts" {
  bucket = "${var.project}-pipeline-artifacts-${local.account_id}"
}

resource "aws_s3_bucket_ownership_controls" "pipeline_artifacts" {
  bucket = aws_s3_bucket.pipeline_artifacts.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "pipeline_artifacts" {
  bucket                  = aws_s3_bucket.pipeline_artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "pipeline_artifacts" {
  bucket = aws_s3_bucket.pipeline_artifacts.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "pipeline_artifacts" {
  bucket = aws_s3_bucket.pipeline_artifacts.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "pipeline_artifacts" {
  bucket = aws_s3_bucket.pipeline_artifacts.id

  rule {
    id     = "expire-pipeline-artifacts"
    status = "Enabled"

    filter {}

    expiration {
      days = var.pipeline_artifact_retention_days
    }

    noncurrent_version_expiration {
      noncurrent_days = 1
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  depends_on = [aws_s3_bucket_versioning.pipeline_artifacts]
}

data "aws_iam_policy_document" "pipeline_artifacts" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.pipeline_artifacts.arn, "${aws_s3_bucket.pipeline_artifacts.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  statement {
    sid       = "DenyOutdatedTls"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.pipeline_artifacts.arn, "${aws_s3_bucket.pipeline_artifacts.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "NumericLessThan"
      variable = "s3:TlsVersion"
      values   = ["1.2"]
    }
  }

  statement {
    sid       = "OnlyThePipelineAndThePlanWriteOrDeleteArtifacts"
    effect    = "Deny"
    actions   = ["s3:PutObject", "s3:DeleteObject*"]
    resources = ["${aws_s3_bucket.pipeline_artifacts.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "ArnNotEquals"
      variable = "aws:PrincipalArn"
      values   = [aws_iam_role.infra_pipeline.arn, aws_iam_role.infra_plan.arn, "arn:${local.partition}:iam::${local.account_id}:root"]
    }
  }

  statement {
    sid           = "ThePlanWritesOnlyItsPlanOutput"
    effect        = "Deny"
    actions       = ["s3:PutObject", "s3:DeleteObject*"]
    not_resources = [local.plan_output_objects]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:PrincipalArn"
      values   = [aws_iam_role.infra_plan.arn]
    }
  }
}

resource "aws_s3_bucket_policy" "pipeline_artifacts" {
  bucket = aws_s3_bucket.pipeline_artifacts.id
  policy = data.aws_iam_policy_document.pipeline_artifacts.json

  depends_on = [aws_s3_bucket_public_access_block.pipeline_artifacts]
}

data "aws_iam_policy_document" "infra_plan_assume" {
  statement {
    sid     = "CodeBuildForThePlanProjectOnly"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["codebuild.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [local.infra_plan_project_arn]
    }
  }
}

data "aws_iam_policy_document" "infra_apply_assume" {
  statement {
    sid     = "CodeBuildForTheApplyProjectOnly"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["codebuild.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [local.infra_apply_project_arn]
    }
  }
}

resource "aws_iam_role" "infra_plan" {
  name                 = "${local.infra_plan_project_name}-codebuild"
  description          = "Assumed only by the ${local.infra_plan_project_name} CodeBuild project: reads the account and saves a plan, never changes infrastructure (ADR 0093)"
  assume_role_policy   = data.aws_iam_policy_document.infra_plan_assume.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy_attachment" "infra_plan_read_only" {
  role       = aws_iam_role.infra_plan.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/ReadOnlyAccess"
}

data "aws_iam_policy_document" "infra_plan" {
  statement {
    sid       = "WriteBuildLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [aws_cloudwatch_log_group.infra_plan.arn, "${aws_cloudwatch_log_group.infra_plan.arn}:*"]
  }

  statement {
    sid       = "ReadTheStateAndTheVariables"
    actions   = ["s3:GetObject", "s3:ListBucket"]
    resources = [var.state_bucket_arn, "${var.state_bucket_arn}/*"]
  }

  statement {
    sid       = "HoldTheStateLockWhilePlanning"
    actions   = ["s3:PutObject", "s3:DeleteObject"]
    resources = ["${var.state_bucket_arn}/staging/terraform.tfstate.tflock", "${var.state_bucket_arn}/production/terraform.tfstate.tflock"]
  }

  statement {
    sid       = "ReadPipelineArtifacts"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${aws_s3_bucket.pipeline_artifacts.arn}/*"]
  }

  statement {
    sid       = "WriteOnlyThePlanOutput"
    actions   = ["s3:PutObject"]
    resources = [local.plan_output_objects]
  }

  statement {
    sid       = "CloneThroughTheConnection"
    actions   = ["codeconnections:UseConnection", "codestar-connections:UseConnection"]
    resources = [var.codeconnections_connection_arn]

    condition {
      test     = "StringEquals"
      variable = "codeconnections:FullRepositoryId"
      values   = [local.full_repository_id]
    }
  }
}

resource "aws_iam_role_policy" "infra_plan" {
  name   = "plan"
  role   = aws_iam_role.infra_plan.id
  policy = data.aws_iam_policy_document.infra_plan.json
}

data "aws_iam_policy_document" "infra_plan_deny" {
  statement {
    sid       = "NeverDecryptOutsideTheArtifactStore"
    effect    = "Deny"
    actions   = ["kms:Decrypt"]
    resources = ["*"]

    condition {
      test     = "StringNotEquals"
      variable = "kms:ViaService"
      values   = ["s3.${local.region}.amazonaws.com"]
    }
  }

  statement {
    sid       = "NeverReadDeployParameters"
    effect    = "Deny"
    actions   = ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath", "ssm:GetParameterHistory"]
    resources = ["arn:${local.partition}:ssm:*:${local.account_id}:parameter/${var.project}-deploy/*"]
  }

  statement {
    sid           = "ReadOnlyTheParametersOpenTofuManagesOrLooksUp"
    effect        = "Deny"
    actions       = ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath", "ssm:GetParameterHistory"]
    not_resources = local.plan_readable_parameter_arns
  }

  statement {
    sid           = "ReadObjectsOnlyFromTheStateAndArtifactBuckets"
    effect        = "Deny"
    actions       = ["s3:GetObject*"]
    not_resources = local.plan_readable_bucket_objects
  }

  statement {
    sid    = "NeverReadLogsSecretsImagesOrConsoles"
    effect = "Deny"
    actions = [
      "logs:GetLogEvents", "logs:FilterLogEvents", "logs:StartQuery", "logs:GetQueryResults", "logs:StartLiveTail", "logs:GetLogRecord", "logs:Unmask",
      "rds:DownloadDBLogFilePortion", "rds:DownloadCompleteDBLogFile", "secretsmanager:GetSecretValue", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer",
      "ec2:GetConsoleOutput", "ec2:GetConsoleScreenshot", "ec2:GetPasswordData", "ssm:GetCommandInvocation",
    ]
    resources = ["*"]
  }

  statement {
    sid           = "ReadFunctionCodeOnlyOfTheSweepers"
    effect        = "Deny"
    actions       = ["lambda:GetFunction"]
    not_resources = local.plan_readable_functions
  }
}

resource "aws_iam_role_policy" "infra_plan_deny" {
  name   = "deny-secrets-and-data"
  role   = aws_iam_role.infra_plan.id
  policy = data.aws_iam_policy_document.infra_plan_deny.json
}

resource "aws_iam_role" "infra_apply" {
  name                 = "${local.infra_apply_name}-codebuild"
  description          = "Assumed only by the ${local.infra_apply_name} CodeBuild project, which applies an approved saved plan of infra/aws (ADR 0093)"
  assume_role_policy   = data.aws_iam_policy_document.infra_apply_assume.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy_attachment" "infra_apply_administrator" {
  role       = aws_iam_role.infra_apply.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/AdministratorAccess"
}

resource "aws_cloudwatch_log_group" "infra_plan" {
  name              = "/aws/codebuild/${local.infra_plan_project_name}"
  retention_in_days = var.infra_log_retention_days
}

resource "aws_cloudwatch_log_group" "infra_apply" {
  name              = "/aws/codebuild/${local.infra_apply_name}"
  retention_in_days = var.infra_log_retention_days
}

resource "aws_codebuild_project" "infra_plan" {
  name                   = local.infra_plan_project_name
  description            = "Plans an infra/aws stack read-only for the ${local.infra_pipeline_name} pipeline and saves the plan as its artifact (ADR 0093)"
  service_role           = aws_iam_role.infra_plan.arn
  build_timeout          = 60
  queued_timeout         = 60
  concurrent_build_limit = 1

  artifacts {
    type = "CODEPIPELINE"
  }

  environment {
    compute_type                = "BUILD_GENERAL1_SMALL"
    image                       = "aws/codebuild/standard:7.0"
    type                        = "LINUX_CONTAINER"
    image_pull_credentials_type = "CODEBUILD"
    privileged_mode             = false
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.infra_plan.name
      status     = "ENABLED"
    }

    s3_logs {
      status = "DISABLED"
    }
  }

  source {
    type      = "CODEPIPELINE"
    buildspec = local.infra_buildspecs["plan"]
  }

  lifecycle {
    precondition {
      condition     = alltrue([for check in concat(local.gated_buildspec_checks, ["PLAN_SHA256"]) : strcontains(local.infra_buildspecs["plan"], check)])
      error_message = "The plan buildspec must check the initiator, the commit, the source branch and the baseline, and publish PLAN_SHA256."
    }
  }

  depends_on = [aws_iam_role_policy.infra_plan, aws_iam_role_policy.infra_plan_deny, aws_iam_role_policy_attachment.infra_plan_read_only]
}

resource "aws_codebuild_project" "infra_apply" {
  name                   = local.infra_apply_name
  description            = "Applies the approved saved plan of the ${local.infra_pipeline_name} pipeline and nothing else (ADR 0093)"
  service_role           = aws_iam_role.infra_apply.arn
  build_timeout          = var.infra_build_timeout_minutes
  queued_timeout         = 60
  concurrent_build_limit = 1

  artifacts {
    type = "CODEPIPELINE"
  }

  environment {
    compute_type                = "BUILD_GENERAL1_SMALL"
    image                       = "aws/codebuild/standard:7.0"
    type                        = "LINUX_CONTAINER"
    image_pull_credentials_type = "CODEBUILD"
    privileged_mode             = false
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.infra_apply.name
      status     = "ENABLED"
    }

    s3_logs {
      status = "DISABLED"
    }
  }

  source {
    type      = "CODEPIPELINE"
    buildspec = local.infra_buildspecs["apply"]
  }

  lifecycle {
    precondition {
      condition     = alltrue([for check in concat(local.gated_buildspec_checks, ["= \"$PLAN_SHA256\""]) : strcontains(local.infra_buildspecs["apply"], check)])
      error_message = "The apply buildspec must check the initiator, the commit, the approved plan digest, the source branch and the baseline before running anything from the checkout."
    }
  }

  depends_on = [aws_iam_role_policy_attachment.infra_apply_administrator]
}

data "aws_iam_policy_document" "infra_pipeline_assume" {
  statement {
    sid     = "CodePipelineForTheInfraPipelineOnly"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["codepipeline.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [local.infra_pipeline_arn]
    }
  }
}

resource "aws_iam_role" "infra_pipeline" {
  name                 = "${local.infra_pipeline_name}-pipeline"
  description          = "Assumed only by the ${local.infra_pipeline_name} pipeline: reads prod through the connection and starts the plan and apply projects (ADR 0093)"
  assume_role_policy   = data.aws_iam_policy_document.infra_pipeline_assume.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "infra_pipeline" {
  statement {
    sid       = "ReadTheSourceBranch"
    actions   = ["codeconnections:UseConnection", "codestar-connections:UseConnection"]
    resources = [var.codeconnections_connection_arn]

    condition {
      test     = "StringEquals"
      variable = "codeconnections:FullRepositoryId"
      values   = [local.full_repository_id]
    }
  }

  statement {
    sid       = "StoreArtifacts"
    actions   = ["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject", "s3:PutObjectAcl"]
    resources = ["${aws_s3_bucket.pipeline_artifacts.arn}/*"]
  }

  statement {
    sid       = "LocateTheArtifactBucket"
    actions   = ["s3:GetBucketAcl", "s3:GetBucketVersioning", "s3:GetBucketLocation", "s3:ListBucket"]
    resources = [aws_s3_bucket.pipeline_artifacts.arn]
  }

  statement {
    sid       = "RunThePlanAndApplyProjects"
    actions   = ["codebuild:StartBuild", "codebuild:BatchGetBuilds", "codebuild:StopBuild"]
    resources = [aws_codebuild_project.infra_plan.arn, aws_codebuild_project.infra_apply.arn]
  }
}

resource "aws_iam_role_policy" "infra_pipeline" {
  name   = "pipeline"
  role   = aws_iam_role.infra_pipeline.id
  policy = data.aws_iam_policy_document.infra_pipeline.json
}

resource "aws_codepipeline" "infra" {
  name           = local.infra_pipeline_name
  role_arn       = aws_iam_role.infra_pipeline.arn
  pipeline_type  = "V2"
  execution_mode = "QUEUED"

  artifact_store {
    location = aws_s3_bucket.pipeline_artifacts.bucket
    type     = "S3"
  }

  variable {
    name          = "STACK"
    default_value = "production"
    description   = "bootstrap, staging or production"
  }

  variable {
    name          = "ACTION"
    default_value = "plan"
    description   = "plan (stops after Plan), apply or keys (both apply only after the manual approval)"
  }

  stage {
    name = "Source"

    action {
      name             = "Source"
      category         = "Source"
      owner            = "AWS"
      provider         = "CodeStarSourceConnection"
      version          = "1"
      namespace        = "SourceVariables"
      output_artifacts = ["SourceOutput"]

      configuration = {
        ConnectionArn        = var.codeconnections_connection_arn
        FullRepositoryId     = local.full_repository_id
        BranchName           = var.infra_source_branch
        OutputArtifactFormat = "CODEBUILD_CLONE_REF"
        DetectChanges        = "false"
      }
    }
  }

  stage {
    name = "Plan"

    action {
      name             = "Plan"
      category         = "Build"
      owner            = "AWS"
      provider         = "CodeBuild"
      version          = "1"
      namespace        = "PlanVariables"
      input_artifacts  = ["SourceOutput"]
      output_artifacts = ["PlanOutput"]

      configuration = {
        ProjectName          = aws_codebuild_project.infra_plan.name
        EnvironmentVariables = local.plan_action_variables
      }
    }
  }

  stage {
    name = "Approve"

    before_entry {
      condition {
        result = "FAIL"

        rule {
          name = "OnlyApplyOrKeysGoesOn"

          rule_type_id {
            category = "Rule"
            owner    = "AWS"
            provider = "VariableCheck"
            version  = "1"
          }

          configuration = {
            Variable = "#{variables.ACTION}"
            Value    = "plan"
            Operator = "NE"
          }
        }
      }
    }

    action {
      name     = "Approve"
      category = "Approval"
      owner    = "AWS"
      provider = "Manual"
      version  = "1"

      configuration = {
        CustomData = "Read the Plan log first. Approving runs ACTION=#{variables.ACTION} on STACK=#{variables.STACK} at #{SourceVariables.CommitId} with AdministratorAccess, applying only the plan artifact with SHA-256 #{PlanVariables.PLAN_SHA256}."
      }
    }
  }

  stage {
    name = "Apply"

    action {
      name            = "Apply"
      category        = "Build"
      owner           = "AWS"
      provider        = "CodeBuild"
      version         = "1"
      input_artifacts = ["SourceOutput", "PlanOutput"]

      configuration = {
        ProjectName          = aws_codebuild_project.infra_apply.name
        PrimarySource        = "SourceOutput"
        EnvironmentVariables = local.apply_action_variables
      }
    }
  }

  depends_on = [aws_iam_role_policy.infra_pipeline]
}

data "aws_iam_policy_document" "ci_assume" {
  statement {
    sid     = "CodeBuildForTheCiProjectOnly"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["codebuild.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [local.ci_project_arn]
    }
  }
}

resource "aws_iam_role" "ci" {
  name                 = "${local.ci_project_name}-codebuild"
  description          = "Assumed only by the ${local.ci_project_name} CodeBuild project: writes its logs and clones through the connection, nothing else (ADR 0093)"
  assume_role_policy   = data.aws_iam_policy_document.ci_assume.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "ci" {
  statement {
    sid       = "WriteBuildLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [aws_cloudwatch_log_group.ci.arn, "${aws_cloudwatch_log_group.ci.arn}:*"]
  }

  statement {
    sid       = "CloneAndReportThroughTheConnection"
    actions   = ["codeconnections:GetConnection", "codeconnections:GetConnectionToken", "codestar-connections:GetConnection", "codestar-connections:GetConnectionToken"]
    resources = [var.codeconnections_connection_arn]
  }
}

resource "aws_iam_role_policy" "ci" {
  name   = "ci"
  role   = aws_iam_role.ci.id
  policy = data.aws_iam_policy_document.ci.json
}

resource "aws_cloudwatch_log_group" "ci" {
  name              = "/aws/codebuild/${local.ci_project_name}"
  retention_in_days = var.ci_log_retention_days
}

resource "aws_codebuild_project" "ci" {
  name                   = local.ci_project_name
  description            = "Runs pnpm verify, gitleaks and the Trivy configuration scan on pull requests and on pushes to develop and prod, with no secrets (ADR 0093)"
  service_role           = aws_iam_role.ci.arn
  build_timeout          = 90
  queued_timeout         = 120
  concurrent_build_limit = var.ci_concurrent_build_limit

  artifacts {
    type = "NO_ARTIFACTS"
  }

  environment {
    compute_type                = "BUILD_GENERAL1_LARGE"
    image                       = "aws/codebuild/standard:7.0"
    type                        = "LINUX_CONTAINER"
    image_pull_credentials_type = "CODEBUILD"
    privileged_mode             = false
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.ci.name
      status     = "ENABLED"
    }

    s3_logs {
      status = "DISABLED"
    }
  }

  source {
    type                = "GITHUB"
    location            = var.repository_url
    git_clone_depth     = 0
    buildspec           = file("${local.buildspec_directory}/ci.yml")
    report_build_status = true

    build_status_config {
      context = var.ci_status_context
    }

    auth {
      type     = "CODECONNECTIONS"
      resource = var.codeconnections_connection_arn
    }
  }

  source_version = "develop"

  depends_on = [aws_iam_role_policy.ci]
}

resource "aws_codebuild_webhook" "ci" {
  project_name = aws_codebuild_project.ci.name
  build_type   = "BUILD"

  pull_request_build_policy {
    requires_comment_approval = "FORK_PULL_REQUESTS"
    approver_roles            = ["GITHUB_ADMIN", "GITHUB_MAINTAIN", "GITHUB_WRITE"]
  }

  filter_group {
    filter {
      type    = "EVENT"
      pattern = "PULL_REQUEST_CREATED, PULL_REQUEST_UPDATED, PULL_REQUEST_REOPENED"
    }
  }

  filter_group {
    filter {
      type    = "EVENT"
      pattern = "PUSH"
    }

    filter {
      type    = "HEAD_REF"
      pattern = "^refs/heads/(develop|prod)$"
    }
  }
}
