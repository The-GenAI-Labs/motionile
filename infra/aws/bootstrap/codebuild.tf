data "aws_partition" "current" {}

locals {
  account_id               = data.aws_caller_identity.current.account_id
  partition                = data.aws_partition.current.partition
  codebuild_project_prefix = "arn:${local.partition}:codebuild:${var.aws_region}:${local.account_id}:project"
  full_repository_id       = regex("^https://github\\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\\.git$", var.repository_url)[0]
  buildspec_directory      = "${path.module}/../../../deploy/codebuild"

  infra_pipeline_name     = "${var.project}-infra"
  infra_pipeline_arn      = "arn:${local.partition}:codepipeline:${var.aws_region}:${local.account_id}:${local.infra_pipeline_name}"
  infra_plan_project_name = "${var.project}-infra-plan"
  infra_plan_project_arn  = "${local.codebuild_project_prefix}/${local.infra_plan_project_name}"
  infra_apply_name        = "${var.project}-infra-apply"
  infra_apply_project_arn = "${local.codebuild_project_prefix}/${local.infra_apply_name}"
  ci_project_name         = "${var.project}-ci"
  ci_project_arn          = "${local.codebuild_project_prefix}/${local.ci_project_name}"

  infra_project_variables = merge(
    {
      STATE_BUCKET                          = aws_s3_bucket.state.bucket
      SOURCE_BRANCH                         = var.infra_source_branch
      PIPELINE_NAME                         = local.infra_pipeline_name
      TF_VAR_codeconnections_connection_arn = aws_codeconnections_connection.github.arn
    },
    var.alert_email == null ? {} : { TF_VAR_alert_email = var.alert_email },
  )

  pipeline_action_variables = jsonencode([
    { name = "STACK", value = "#{variables.STACK}", type = "PLAINTEXT" },
    { name = "ACTION", value = "#{variables.ACTION}", type = "PLAINTEXT" },
    { name = "SOURCE_COMMIT", value = "#{SourceVariables.CommitId}", type = "PLAINTEXT" },
    { name = "PIPELINE_EXECUTION_ID", value = "#{codepipeline.PipelineExecutionId}", type = "PLAINTEXT" },
  ])
}

import {
  to = aws_codeconnections_connection.github
  id = var.codeconnections_connection_arn
}

resource "aws_codeconnections_connection" "github" {
  name          = var.codeconnections_connection_name
  provider_type = "GitHub"

  lifecycle {
    prevent_destroy = true
  }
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
    resources = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
  }

  statement {
    sid       = "HoldTheStateLockWhilePlanning"
    actions   = ["s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.state.arn}/staging/terraform.tfstate.tflock", "${aws_s3_bucket.state.arn}/production/terraform.tfstate.tflock"]
  }

  statement {
    sid       = "ExchangePipelineArtifacts"
    actions   = ["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject"]
    resources = ["${aws_s3_bucket.pipeline_artifacts.arn}/*"]
  }

  statement {
    sid       = "CloneThroughTheConnection"
    actions   = ["codeconnections:UseConnection", "codestar-connections:UseConnection"]
    resources = [aws_codeconnections_connection.github.arn]

    condition {
      test     = "StringEquals"
      variable = "codeconnections:FullRepositoryId"
      values   = [local.full_repository_id]
    }
  }

  statement {
    sid       = "EndAPlanOnlyExecution"
    actions   = ["codepipeline:StopPipelineExecution"]
    resources = [local.infra_pipeline_arn]
  }
}

resource "aws_iam_role_policy" "infra_plan" {
  name   = "plan"
  role   = aws_iam_role.infra_plan.id
  policy = data.aws_iam_policy_document.infra_plan.json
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

    dynamic "environment_variable" {
      for_each = local.infra_project_variables

      content {
        name  = environment_variable.key
        value = environment_variable.value
        type  = "PLAINTEXT"
      }
    }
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
    buildspec = file("${local.buildspec_directory}/infra-plan.yml")
  }

  depends_on = [aws_iam_role_policy.infra_plan, aws_iam_role_policy_attachment.infra_plan_read_only]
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

    dynamic "environment_variable" {
      for_each = local.infra_project_variables

      content {
        name  = environment_variable.key
        value = environment_variable.value
        type  = "PLAINTEXT"
      }
    }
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
    buildspec = file("${local.buildspec_directory}/infra-apply.yml")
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
    resources = [aws_codeconnections_connection.github.arn]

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
        ConnectionArn        = aws_codeconnections_connection.github.arn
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
      input_artifacts  = ["SourceOutput"]
      output_artifacts = ["PlanOutput"]

      configuration = {
        ProjectName          = aws_codebuild_project.infra_plan.name
        EnvironmentVariables = local.pipeline_action_variables
      }
    }
  }

  stage {
    name = "Approve"

    action {
      name     = "Approve"
      category = "Approval"
      owner    = "AWS"
      provider = "Manual"
      version  = "1"

      configuration = {
        CustomData = "Read the Plan log first. Approving runs ACTION=#{variables.ACTION} on STACK=#{variables.STACK} at #{SourceVariables.CommitId} with AdministratorAccess."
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
        EnvironmentVariables = local.pipeline_action_variables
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
    resources = [aws_codeconnections_connection.github.arn]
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
      resource = aws_codeconnections_connection.github.arn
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
