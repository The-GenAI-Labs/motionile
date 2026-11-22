locals {
  watched_project_names  = [local.infra_plan_project_name, local.infra_apply_name, local.ci_project_name]
  direct_build_rule_name = "${var.project}-infra-direct-codebuild-call"
  config_change_rule     = "${var.project}-delivery-config-change"
  delivery_rule_arns     = [for name in [local.direct_build_rule_name, local.config_change_rule] : "arn:${local.partition}:events:${local.region}:${local.account_id}:rule/${name}"]
  watched_config_events = {
    "codepipeline.amazonaws.com" = ["CreatePipeline", "UpdatePipeline", "DeletePipeline"]
    "codebuild.amazonaws.com"    = ["CreateProject", "DeleteProject", "CreateWebhook", "UpdateWebhook", "DeleteWebhook", "ImportSourceCredentials"]
  }
  delivery_topic_name = "${var.project}-delivery-alerts"
  trail_name          = "${var.project}-management-events"
  trail_arn           = "arn:${local.partition}:cloudtrail:${local.region}:${local.account_id}:trail/${local.trail_name}"

  direct_build_pattern = {
    source        = ["aws.codebuild"]
    "detail-type" = ["AWS API Call via CloudTrail"]
    detail = {
      eventSource = ["codebuild.amazonaws.com"]
      eventName   = ["StartBuild", "RetryBuild", "StartBuildBatch", "RetryBuildBatch", "UpdateProject"]
      userIdentity = {
        "$or" = [
          { invokedBy = [{ exists = false }] },
          { invokedBy = [{ "anything-but" = ["codepipeline.amazonaws.com"] }] },
        ]
      }
      "$or" = [
        { requestParameters = { projectName = local.watched_project_names } },
        { requestParameters = { name = local.watched_project_names } },
        { requestParameters = { id = [for name in local.watched_project_names : { prefix = "${name}:" }] } },
      ]
    }
  }

  config_change_pattern = {
    source        = ["aws.codebuild", "aws.codepipeline"]
    "detail-type" = ["AWS API Call via CloudTrail"]
    detail = {
      eventSource = keys(local.watched_config_events)
      eventName   = flatten(values(local.watched_config_events))
    }
  }
}

data "aws_iam_policy_document" "delivery_key" {
  statement {
    sid       = "AccountAdministration"
    actions   = ["kms:*"]
    resources = ["*"]

    principals {
      type        = "AWS"
      identifiers = ["arn:${local.partition}:iam::${local.account_id}:root"]
    }
  }

  statement {
    sid       = "EventBridgePublishesDeliveryAlerts"
    actions   = ["kms:GenerateDataKey*", "kms:Decrypt"]
    resources = ["*"]

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }

  statement {
    sid       = "CloudTrailEncryptsTheManagementTrail"
    actions   = ["kms:GenerateDataKey*"]
    resources = ["*"]

    principals {
      type        = "Service"
      identifiers = ["cloudtrail.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceArn"
      values   = [local.trail_arn]
    }

    condition {
      test     = "StringLike"
      variable = "kms:EncryptionContext:aws:cloudtrail:arn"
      values   = ["arn:${local.partition}:cloudtrail:*:${local.account_id}:trail/*"]
    }
  }

  statement {
    sid       = "CloudTrailDescribesTheKey"
    actions   = ["kms:DescribeKey"]
    resources = ["*"]

    principals {
      type        = "Service"
      identifiers = ["cloudtrail.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceArn"
      values   = [local.trail_arn]
    }
  }
}

resource "aws_kms_key" "delivery" {
  description             = "Encrypts the ${var.project} delivery alert topic and the management event trail (ADR 0093)"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy                  = data.aws_iam_policy_document.delivery_key.json
}

resource "aws_kms_alias" "delivery" {
  name          = "alias/${var.project}-delivery"
  target_key_id = aws_kms_key.delivery.key_id
}

resource "aws_sns_topic" "delivery_alerts" {
  name              = local.delivery_topic_name
  kms_master_key_id = aws_kms_key.delivery.arn
}

data "aws_iam_policy_document" "delivery_alerts" {
  statement {
    sid       = "TheDirectBuildRulePublishes"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.delivery_alerts.arn]

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = local.delivery_rule_arns
    }
  }
}

resource "aws_sns_topic_policy" "delivery_alerts" {
  arn    = aws_sns_topic.delivery_alerts.arn
  policy = data.aws_iam_policy_document.delivery_alerts.json
}

resource "aws_sns_topic_subscription" "delivery_alerts_email" {
  count = var.alert_email == null ? 0 : 1

  topic_arn = aws_sns_topic.delivery_alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

resource "aws_cloudwatch_event_rule" "direct_build" {
  name          = local.direct_build_rule_name
  description   = "A build of ${join(" or ", local.watched_project_names)} was started, retried or its project changed outside the ${local.infra_pipeline_name} pipeline (ADR 0093)"
  event_pattern = jsonencode(local.direct_build_pattern)
}

resource "aws_cloudwatch_event_target" "direct_build" {
  rule      = aws_cloudwatch_event_rule.direct_build.name
  target_id = "delivery-alerts"
  arn       = aws_sns_topic.delivery_alerts.arn

  depends_on = [aws_sns_topic_policy.delivery_alerts]
}

resource "aws_cloudwatch_event_rule" "config_change" {
  name          = local.config_change_rule
  description   = "A CodePipeline pipeline or a CodeBuild project, webhook or source credential was created, changed or deleted anywhere in the account (ADR 0093)"
  event_pattern = jsonencode(local.config_change_pattern)
}

resource "aws_cloudwatch_event_target" "config_change" {
  rule      = aws_cloudwatch_event_rule.config_change.name
  target_id = "delivery-alerts"
  arn       = aws_sns_topic.delivery_alerts.arn

  depends_on = [aws_sns_topic_policy.delivery_alerts]
}

resource "aws_s3_bucket" "trail" {
  count = var.management_trail_enabled ? 1 : 0

  bucket = "${var.project}-management-events-${local.account_id}"
}

resource "aws_s3_bucket_ownership_controls" "trail" {
  count = var.management_trail_enabled ? 1 : 0

  bucket = aws_s3_bucket.trail[0].id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "trail" {
  count = var.management_trail_enabled ? 1 : 0

  bucket                  = aws_s3_bucket.trail[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "trail" {
  count = var.management_trail_enabled ? 1 : 0

  bucket = aws_s3_bucket.trail[0].id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "trail" {
  count = var.management_trail_enabled ? 1 : 0

  bucket = aws_s3_bucket.trail[0].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "trail" {
  count = var.management_trail_enabled ? 1 : 0

  bucket = aws_s3_bucket.trail[0].id

  rule {
    id     = "expire-management-events"
    status = "Enabled"

    filter {}

    expiration {
      days = var.management_trail_retention_days
    }

    noncurrent_version_expiration {
      noncurrent_days = 30
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  depends_on = [aws_s3_bucket_versioning.trail]
}

data "aws_iam_policy_document" "trail" {
  count = var.management_trail_enabled ? 1 : 0

  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.trail[0].arn, "${aws_s3_bucket.trail[0].arn}/*"]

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
    sid       = "CloudTrailChecksTheBucketAcl"
    actions   = ["s3:GetBucketAcl"]
    resources = [aws_s3_bucket.trail[0].arn]

    principals {
      type        = "Service"
      identifiers = ["cloudtrail.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceArn"
      values   = [local.trail_arn]
    }
  }

  statement {
    sid       = "CloudTrailWritesTheAccountLogs"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.trail[0].arn}/AWSLogs/${local.account_id}/*"]

    principals {
      type        = "Service"
      identifiers = ["cloudtrail.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceArn"
      values   = [local.trail_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "s3:x-amz-acl"
      values   = ["bucket-owner-full-control"]
    }
  }
}

resource "aws_s3_bucket_policy" "trail" {
  count = var.management_trail_enabled ? 1 : 0

  bucket = aws_s3_bucket.trail[0].id
  policy = data.aws_iam_policy_document.trail[0].json

  depends_on = [aws_s3_bucket_public_access_block.trail]
}

resource "aws_cloudtrail" "management" {
  count = var.management_trail_enabled ? 1 : 0

  name                          = local.trail_name
  s3_bucket_name                = aws_s3_bucket.trail[0].id
  is_multi_region_trail         = true
  include_global_service_events = true
  enable_log_file_validation    = true
  kms_key_id                    = aws_kms_key.delivery.arn

  event_selector {
    read_write_type           = "All"
    include_management_events = true
  }

  depends_on = [aws_s3_bucket_policy.trail]
}
