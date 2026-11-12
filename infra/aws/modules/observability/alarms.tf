locals {
  alarm_actions = [aws_sns_topic.alerts.arn]
  failure_alarms = {
    payment = {
      threshold   = var.payment_failure_threshold
      period      = 3600
      description = "At least ${var.payment_failure_threshold} payment attempts failed in one hour."
      anchor      = "payment-failures"
    }
    webhook = {
      threshold   = var.webhook_failure_threshold
      period      = 900
      description = "At least ${var.webhook_failure_threshold} Razorpay webhook event failed processing in 15 minutes."
      anchor      = "webhook-failures"
    }
    publishing = {
      threshold   = var.publishing_failure_threshold
      period      = 3600
      description = "At least ${var.publishing_failure_threshold} publication targets failed in one hour."
      anchor      = "publishing-failures"
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "api_latency" {
  alarm_name          = "${var.name}-api-p95-latency"
  alarm_description   = "API p95 latency above ${var.api_p95_latency_threshold_ms} ms for 5 minutes. Runbook: ${local.runbook}#api-p95-latency"
  namespace           = local.metric_namespace
  metric_name         = "RequestLatency"
  extended_statistic  = "p95"
  period              = 60
  evaluation_periods  = 5
  datapoints_to_alarm = 5
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.api_p95_latency_threshold_ms
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    Service = "api"
  }
}

resource "aws_cloudwatch_metric_alarm" "queue_depth" {
  for_each = var.queue_depth_thresholds

  alarm_name          = "${var.name}-queue-${each.key}-depth"
  alarm_description   = "More than ${each.value} jobs waiting in the ${each.key} queue for 15 minutes. Runbook: ${local.runbook}#queue-depth"
  namespace           = local.metric_namespace
  metric_name         = "QueueDepth"
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 3
  comparison_operator = "GreaterThanThreshold"
  threshold           = each.value
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    Queue  = each.key
    Status = "todo"
  }
}

resource "aws_cloudwatch_metric_alarm" "queue_metrics_missing" {
  alarm_name          = "${var.name}-queue-metrics-missing"
  alarm_description   = "No queue depth was published for 10 minutes: worker-default or the ops.publish_queue_depths task is down, or metric extraction broke. Runbook: ${local.runbook}#queue-metrics-missing"
  namespace           = local.metric_namespace
  metric_name         = "QueueDepth"
  statistic           = "SampleCount"
  period              = 300
  evaluation_periods  = 2
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  treat_missing_data  = "breaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    Queue  = "default"
    Status = "todo"
  }
}

resource "aws_cloudwatch_metric_alarm" "job_failure_rate" {
  alarm_name          = "${var.name}-job-failure-rate"
  alarm_description   = "More than ${var.job_failure_rate_threshold_percent}% of finished video jobs failed in 30 minutes. Runbook: ${local.runbook}#job-failure-rate"
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.job_failure_rate_threshold_percent
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  metric_query {
    id          = "rate"
    expression  = "IF(completed + failed >= ${var.job_minimum_outcomes}, 100 * failed / (completed + failed), 0)"
    label       = "Job failure rate"
    return_data = true
  }

  metric_query {
    id = "failed"

    metric {
      namespace   = local.metric_namespace
      metric_name = "Jobs"
      period      = 1800
      stat        = "Sum"
      dimensions  = { Outcome = "failed" }
    }
  }

  metric_query {
    id = "completed"

    metric {
      namespace   = local.metric_namespace
      metric_name = "Jobs"
      period      = 1800
      stat        = "Sum"
      dimensions  = { Outcome = "completed" }
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "render_failures" {
  alarm_name          = "${var.name}-render-failures"
  alarm_description   = "At least ${var.render_failure_threshold} renders failed in 30 minutes. Runbook: ${local.runbook}#render-failures"
  namespace           = local.metric_namespace
  metric_name         = "Renders"
  statistic           = "Sum"
  period              = 1800
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = var.render_failure_threshold
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    Outcome = "failed"
  }
}

resource "aws_cloudwatch_metric_alarm" "render_speed" {
  alarm_name          = "${var.name}-render-seconds-per-video-minute"
  alarm_description   = "Completed renders took more than ${var.render_seconds_per_video_minute_threshold} seconds per minute of video over one hour. Runbook: ${local.runbook}#render-speed"
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.render_seconds_per_video_minute_threshold
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  metric_query {
    id          = "speed"
    expression  = "IF(video > 0, 60 * render / video, 0)"
    label       = "Render seconds per video minute"
    return_data = true
  }

  metric_query {
    id = "render"

    metric {
      namespace   = local.metric_namespace
      metric_name = "RenderSeconds"
      period      = 3600
      stat        = "Sum"
      dimensions  = { Outcome = "completed" }
    }
  }

  metric_query {
    id = "video"

    metric {
      namespace   = local.metric_namespace
      metric_name = "VideoSeconds"
      period      = 3600
      stat        = "Sum"
      dimensions  = { Outcome = "completed" }
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "failures" {
  for_each = local.failure_alarms

  alarm_name          = "${var.name}-${each.key}-failures"
  alarm_description   = "${each.value.description} Runbook: ${local.runbook}#${each.value.anchor}"
  namespace           = local.metric_namespace
  metric_name         = "Failures"
  statistic           = "Sum"
  period              = each.value.period
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = each.value.threshold
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    Kind = each.key
  }
}

resource "aws_cloudwatch_metric_alarm" "llm_spend" {
  count = var.llm_daily_spend_alarm_usd > 0 ? 1 : 0

  alarm_name          = "${var.name}-llm-daily-spend"
  alarm_description   = "LLM provider spend above ${var.llm_daily_spend_alarm_usd} USD in 24 hours. Runbook: ${local.runbook}#llm-daily-spend"
  namespace           = local.metric_namespace
  metric_name         = "ProviderSpendMicros"
  statistic           = "Sum"
  period              = 86400
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.llm_daily_spend_alarm_usd * 1000000
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    Kind = "llm"
  }
}

resource "aws_cloudwatch_metric_alarm" "mcp_error_rate" {
  alarm_name          = "${var.name}-mcp-error-rate"
  alarm_description   = "More than ${var.mcp_error_rate_threshold_percent}% of MCP tool calls failed in two consecutive 5-minute periods. Runbook: ${local.runbook}#mcp-error-rate"
  evaluation_periods  = 2
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.mcp_error_rate_threshold_percent
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  metric_query {
    id          = "rate"
    expression  = "IF(ok + failed >= ${var.mcp_minimum_requests}, 100 * failed / (ok + failed), 0)"
    label       = "MCP error rate"
    return_data = true
  }

  metric_query {
    id = "failed"

    metric {
      namespace   = local.metric_namespace
      metric_name = "McpRequests"
      period      = 300
      stat        = "Sum"
      dimensions  = { Outcome = "error" }
    }
  }

  metric_query {
    id = "ok"

    metric {
      namespace   = local.metric_namespace
      metric_name = "McpRequests"
      period      = 300
      stat        = "Sum"
      dimensions  = { Outcome = "ok" }
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "mcp_server_errors" {
  alarm_name          = "${var.name}-mcp-5xx"
  alarm_description   = "The MCP server answered at least 5 requests with a 5xx status in 5 minutes. Runbook: ${local.runbook}#mcp-5xx"
  namespace           = local.metric_namespace
  metric_name         = "ServerErrors"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 5
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    Service = "mcp"
  }
}

resource "aws_cloudwatch_metric_alarm" "scanner_unavailable" {
  for_each = toset(var.safety_checks)

  alarm_name          = "${var.name}-scanner-unavailable-${replace(each.key, "_", "-")}"
  alarm_description   = "The ${each.key} safety check was unavailable at least ${var.scanner_unavailable_threshold} times in 5 minutes, so the actions it guards fail closed. Runbook: ${local.runbook}#scanner-unavailable"
  namespace           = local.metric_namespace
  metric_name         = "ScannerUnavailable"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = var.scanner_unavailable_threshold
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    Check = each.key
  }
}

resource "aws_cloudwatch_metric_alarm" "malware_signatures_stale" {
  alarm_name          = "${var.name}-malware-signatures-stale"
  alarm_description   = "The ClamAV signature database is older than ${var.malware_signature_age_threshold_hours} hours, so freshclam is not updating it. Runbook: ${local.runbook}#malware-signatures-stale"
  namespace           = local.metric_namespace
  metric_name         = "MalwareSignatureAgeHours"
  statistic           = "Maximum"
  period              = 3600
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.malware_signature_age_threshold_hours
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    Scanner = "clamav"
  }
}

resource "aws_cloudwatch_metric_alarm" "signing_certificate_expiry" {
  alarm_name          = "${var.name}-signing-certificate-expiry"
  alarm_description   = "The C2PA signing certificate expires in fewer than ${var.signing_certificate_days_threshold} days. Runbook: ${local.runbook}#signing-certificate-expiry"
  namespace           = local.metric_namespace
  metric_name         = "SigningCertificateDaysLeft"
  statistic           = "Minimum"
  period              = 21600
  evaluation_periods  = 1
  comparison_operator = "LessThanThreshold"
  threshold           = var.signing_certificate_days_threshold
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    Signer = "c2pa"
  }
}

resource "aws_cloudwatch_metric_alarm" "legal_hold_evidence_missing" {
  alarm_name          = "${var.name}-legal-hold-evidence-missing"
  alarm_description   = "A child-safety match was recorded but its evidence could not be written to legal-hold/ after retries. Runbook: ${local.runbook}#legal-hold-evidence-missing"
  namespace           = local.metric_namespace
  metric_name         = "LegalHoldEvidenceMissing"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}
