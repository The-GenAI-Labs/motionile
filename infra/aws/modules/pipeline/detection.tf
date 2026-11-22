locals {
  watched_project_names = [local.project_name, local.smoke_project_name]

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
}

resource "aws_cloudwatch_event_rule" "direct_build" {
  name          = "${var.name}-release-direct-codebuild-call"
  description   = "A build of ${join(" or ", local.watched_project_names)} was started, retried or its project changed outside the ${local.pipeline_name} pipeline (ADR 0093)"
  event_pattern = jsonencode(local.direct_build_pattern)
}

resource "aws_cloudwatch_event_target" "direct_build" {
  rule      = aws_cloudwatch_event_rule.direct_build.name
  target_id = "alerts"
  arn       = var.alert_topic_arn
}
