resource "aws_cloudwatch_log_group" "smoke" {
  name              = "/aws/codebuild/${local.smoke_project_name}"
  retention_in_days = var.log_retention_days
}

data "aws_iam_policy_document" "smoke_assume" {
  statement {
    sid     = "CodeBuildForTheSmokeProjectOnly"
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
      values   = [local.smoke_project_arn]
    }
  }
}

resource "aws_iam_role" "smoke" {
  name                 = "${local.smoke_project_name}-codebuild"
  description          = "Assumed only by the ${local.smoke_project_name} CodeBuild project: writes its logs and reads the approved commit, nothing else (ADR 0093)"
  assume_role_policy   = data.aws_iam_policy_document.smoke_assume.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "smoke" {
  statement {
    sid       = "WriteBuildLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [aws_cloudwatch_log_group.smoke.arn, "${aws_cloudwatch_log_group.smoke.arn}:*"]
  }

  statement {
    sid       = "CloneTheApprovedCommitThroughTheConnection"
    actions   = ["codeconnections:UseConnection", "codestar-connections:UseConnection"]
    resources = [var.codeconnections_connection_arn]

    condition {
      test     = "StringEquals"
      variable = "codeconnections:FullRepositoryId"
      values   = [local.full_repository_id]
    }
  }

  statement {
    sid       = "ReadThePipelineSource"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${aws_s3_bucket.pipeline.arn}/*"]
  }
}

resource "aws_iam_role_policy" "smoke" {
  name   = "smoke"
  role   = aws_iam_role.smoke.id
  policy = data.aws_iam_policy_document.smoke.json
}

resource "aws_codebuild_project" "smoke" {
  name                   = local.smoke_project_name
  description            = "Runs the Playwright smoke project against ${var.deployment_variables["WEB_URL"]} after a release, with a role that can only write logs (ADR 0093)"
  service_role           = aws_iam_role.smoke.arn
  build_timeout          = 60
  queued_timeout         = 60
  concurrent_build_limit = 1

  artifacts {
    type = "CODEPIPELINE"
  }

  environment {
    compute_type                = "BUILD_GENERAL1_MEDIUM"
    image                       = var.image
    type                        = "LINUX_CONTAINER"
    image_pull_credentials_type = "CODEBUILD"
    privileged_mode             = false
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.smoke.name
      status     = "ENABLED"
    }

    s3_logs {
      status = "DISABLED"
    }
  }

  source {
    type      = "CODEPIPELINE"
    buildspec = local.smoke_buildspec
  }

  lifecycle {
    precondition {
      condition     = strcontains(local.smoke_buildspec, "codepipeline/${local.pipeline_name}")
      error_message = "The smoke buildspec must refuse builds the release pipeline did not start."
    }
  }

  depends_on = [aws_iam_role_policy.smoke]
}
