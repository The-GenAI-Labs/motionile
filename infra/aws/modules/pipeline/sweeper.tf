locals {
  sweeper_name          = "${var.name}-ssh-rule-sweeper"
  sweeper_function_arn  = "arn:${local.partition}:lambda:${local.region}:${local.account_id}:function:${local.sweeper_name}"
  sweeper_schedule_arn  = "arn:${local.partition}:scheduler:${local.region}:${local.account_id}:schedule/default/${local.sweeper_name}"
  sweeper_log_group     = "/aws/lambda/${local.sweeper_name}"
  sweeper_package_path  = "${path.root}/.terraform/build/${local.sweeper_name}.zip"
  security_group_id     = try(var.deployment_variables["SECURITY_GROUP_ID"], "")
  sweeper_interval_text = "rate(${var.sweeper_interval_minutes} minutes)"
}

data "archive_file" "sweeper" {
  type        = "zip"
  output_path = local.sweeper_package_path

  source {
    content  = file("${path.module}/files/ssh_rule_sweeper.py")
    filename = "ssh_rule_sweeper.py"
  }
}

resource "aws_cloudwatch_log_group" "sweeper" {
  name              = local.sweeper_log_group
  retention_in_days = var.log_retention_days
}

data "aws_iam_policy_document" "sweeper_assume" {
  statement {
    sid     = "LambdaForTheSweeperOnly"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [local.sweeper_function_arn]
    }
  }
}

resource "aws_iam_role" "sweeper" {
  name                 = local.sweeper_name
  description          = "Revokes codebuild-* port 22 rules of ${var.environment} older than a release can run and reports them (ADR 0093)"
  assume_role_policy   = data.aws_iam_policy_document.sweeper_assume.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "sweeper" {
  statement {
    sid       = "WriteItsOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.sweeper.arn}:*"]
  }

  statement {
    sid       = "ListTheSecurityGroupRules"
    actions   = ["ec2:DescribeSecurityGroupRules"]
    resources = ["*"]
  }

  statement {
    sid       = "RevokeStaleRulesOfTheApplicationSecurityGroup"
    actions   = ["ec2:RevokeSecurityGroupIngress"]
    resources = [var.security_group_arn]
  }

  statement {
    sid       = "SeeWhetherTheReleaseThatOpenedARuleStillRuns"
    actions   = ["codebuild:BatchGetBuilds"]
    resources = [local.project_arn]
  }

  statement {
    sid       = "ReportRevokedRules"
    actions   = ["sns:Publish"]
    resources = [var.alert_topic_arn]
  }

  statement {
    sid       = "EncryptTheReport"
    actions   = ["kms:GenerateDataKey", "kms:Decrypt"]
    resources = [var.alert_key_arn]

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["sns.${local.region}.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "sweeper" {
  name   = "sweeper"
  role   = aws_iam_role.sweeper.id
  policy = data.aws_iam_policy_document.sweeper.json
}

resource "aws_lambda_function" "sweeper" {
  function_name    = local.sweeper_name
  description      = "Backstop for codebuild-release.sh: revokes codebuild-* port 22 rules older than the release timeout (ADR 0093)"
  role             = aws_iam_role.sweeper.arn
  runtime          = "python3.13"
  handler          = "ssh_rule_sweeper.handler"
  filename         = data.archive_file.sweeper.output_path
  source_code_hash = data.archive_file.sweeper.output_base64sha256
  timeout          = 60
  memory_size      = 128

  environment {
    variables = {
      SECURITY_GROUP_ID    = local.security_group_id
      ALERT_TOPIC_ARN      = var.alert_topic_arn
      MAX_AGE_SECONDS      = tostring(local.release_timeout_second)
      RELEASE_PROJECT_NAME = local.project_name
    }
  }

  depends_on = [aws_cloudwatch_log_group.sweeper, aws_iam_role_policy.sweeper]
}

data "aws_iam_policy_document" "sweeper_schedule_assume" {
  statement {
    sid     = "SchedulerForTheSweeperScheduleOnly"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [local.sweeper_schedule_arn]
    }
  }
}

resource "aws_iam_role" "sweeper_schedule" {
  name                 = "${local.sweeper_name}-schedule"
  description          = "Lets EventBridge Scheduler invoke ${local.sweeper_name} and nothing else"
  assume_role_policy   = data.aws_iam_policy_document.sweeper_schedule_assume.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "sweeper_schedule" {
  statement {
    sid       = "InvokeTheSweeper"
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.sweeper.arn]
  }
}

resource "aws_iam_role_policy" "sweeper_schedule" {
  name   = "invoke"
  role   = aws_iam_role.sweeper_schedule.id
  policy = data.aws_iam_policy_document.sweeper_schedule.json
}

resource "aws_scheduler_schedule" "sweeper" {
  name                = local.sweeper_name
  description         = "Runs ${local.sweeper_name} every ${var.sweeper_interval_minutes} minutes"
  schedule_expression = local.sweeper_interval_text

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.sweeper.arn
    role_arn = aws_iam_role.sweeper_schedule.arn

    retry_policy {
      maximum_retry_attempts = 0
    }
  }

  depends_on = [aws_iam_role_policy.sweeper_schedule]
}
