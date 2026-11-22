locals {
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
        { requestParameters = { projectName = [local.project_name] } },
        { requestParameters = { name = [local.project_name] } },
        { requestParameters = { id = [{ prefix = "${local.project_name}:" }] } },
      ]
    }
  }
}

resource "aws_cloudwatch_event_rule" "direct_build" {
  name          = "${var.name}-release-direct-codebuild-call"
  description   = "A build of ${local.project_name} was started, retried or its project changed outside the ${local.pipeline_name} pipeline (ADR 0093)"
  event_pattern = jsonencode(local.direct_build_pattern)
}

resource "aws_cloudwatch_event_target" "direct_build" {
  rule      = aws_cloudwatch_event_rule.direct_build.name
  target_id = "alerts"
  arn       = var.alert_topic_arn
}
