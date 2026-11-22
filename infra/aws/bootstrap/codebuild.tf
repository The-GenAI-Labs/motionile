data "aws_partition" "current" {}

locals {
  infra_project_name = "${var.project}-infra"
  infra_project_arn  = "arn:${data.aws_partition.current.partition}:codebuild:${var.aws_region}:${data.aws_caller_identity.current.account_id}:project/${local.infra_project_name}"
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

data "aws_iam_policy_document" "infra_assume" {
  statement {
    sid     = "CodeBuildForTheInfraProjectOnly"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["codebuild.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [local.infra_project_arn]
    }
  }
}

resource "aws_iam_role" "infra" {
  name                 = "${local.infra_project_name}-codebuild"
  description          = "Assumed only by the ${local.infra_project_name} CodeBuild project, which applies infra/aws (ADR 0093)"
  assume_role_policy   = data.aws_iam_policy_document.infra_assume.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy_attachment" "infra_administrator" {
  role       = aws_iam_role.infra.name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/AdministratorAccess"
}

resource "aws_cloudwatch_log_group" "infra" {
  name              = "/aws/codebuild/${local.infra_project_name}"
  retention_in_days = var.infra_log_retention_days
}

resource "aws_codebuild_project" "infra" {
  name                   = local.infra_project_name
  description            = "Plans and applies infra/aws and generates deploy keys; started only by account principals through StartBuild (ADR 0093)"
  service_role           = aws_iam_role.infra.arn
  build_timeout          = var.infra_build_timeout_minutes
  queued_timeout         = 60
  concurrent_build_limit = 1

  artifacts {
    type = "NO_ARTIFACTS"
  }

  environment {
    compute_type                = "BUILD_GENERAL1_SMALL"
    image                       = "aws/codebuild/standard:7.0"
    type                        = "LINUX_CONTAINER"
    image_pull_credentials_type = "CODEBUILD"
    privileged_mode             = false

    environment_variable {
      name  = "STACK"
      value = "production"
    }

    environment_variable {
      name  = "ACTION"
      value = "plan"
    }

    environment_variable {
      name  = "STATE_BUCKET"
      value = aws_s3_bucket.state.bucket
    }

    environment_variable {
      name  = "TF_VAR_codeconnections_connection_arn"
      value = aws_codeconnections_connection.github.arn
    }
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.infra.name
      status     = "ENABLED"
    }

    s3_logs {
      status = "DISABLED"
    }
  }

  source {
    type                = "GITHUB"
    location            = var.repository_url
    git_clone_depth     = 1
    buildspec           = "deploy/codebuild/infra.yml"
    report_build_status = false

    auth {
      type     = "CODECONNECTIONS"
      resource = aws_codeconnections_connection.github.arn
    }
  }

  source_version = var.infra_source_branch

  depends_on = [aws_iam_role_policy_attachment.infra_administrator]
}
