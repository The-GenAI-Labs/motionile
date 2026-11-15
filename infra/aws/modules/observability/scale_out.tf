locals {
  render_scaling_count = var.render_scaling_enabled ? 1 : 0
  edge_target_groups   = var.edge_alarms_enabled ? var.edge_target_group_arn_suffixes : {}
  edge_count           = var.edge_alarms_enabled ? 1 : 0
  cache_nodes          = var.cache_alarms_enabled ? toset(var.cache_cluster_ids) : toset([])
  render_depth_dimensions = {
    todo  = { Queue = "render", Status = "todo" }
    doing = { Queue = "render", Status = "doing" }
  }
}

resource "aws_cloudwatch_metric_alarm" "render_backlog" {
  count = local.render_scaling_count

  alarm_name          = "${var.name}-render-scale-out"
  alarm_description   = "Renders are waiting in the render queue: adds render tasks on ECS. Runbook: ${local.runbook}#render-scale-out"
  namespace           = local.metric_namespace
  metric_name         = "QueueDepth"
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 2
  datapoints_to_alarm = 2
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.render_scale_out_policy_arn]

  dimensions = local.render_depth_dimensions.todo
}

resource "aws_cloudwatch_metric_alarm" "render_idle" {
  count = local.render_scaling_count

  alarm_name          = "${var.name}-render-scale-in"
  alarm_description   = "No render waiting or running for ${var.render_idle_minutes} minutes: returns the render service to its minimum. Runbook: ${local.runbook}#render-scale-in"
  evaluation_periods  = var.render_idle_minutes
  datapoints_to_alarm = var.render_idle_minutes
  comparison_operator = "LessThanOrEqualToThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.render_scale_in_policy_arn]

  metric_query {
    id          = "busy"
    expression  = "todo + doing"
    label       = "Render jobs waiting or running"
    return_data = true
  }

  dynamic "metric_query" {
    for_each = local.render_depth_dimensions

    content {
      id = metric_query.key

      metric {
        namespace   = local.metric_namespace
        metric_name = "QueueDepth"
        period      = 60
        stat        = "Maximum"
        dimensions  = metric_query.value
      }
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "edge_unhealthy_targets" {
  for_each = local.edge_target_groups

  alarm_name          = "${var.name}-edge-${each.key}-unhealthy"
  alarm_description   = "The load balancer has found the ${each.key} target unhealthy for 5 minutes. Runbook: ${local.runbook}#edge-unhealthy-targets"
  namespace           = "AWS/ApplicationELB"
  metric_name         = "UnHealthyHostCount"
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  datapoints_to_alarm = 5
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    LoadBalancer = var.edge_load_balancer_arn_suffix
    TargetGroup  = each.value
  }
}

resource "aws_cloudwatch_metric_alarm" "edge_5xx" {
  count = local.edge_count

  alarm_name          = "${var.name}-edge-5xx"
  alarm_description   = "The load balancer itself answered at least ${var.edge_5xx_threshold} 5xx responses in each of two 5-minute periods. Runbook: ${local.runbook}#edge-5xx"
  namespace           = "AWS/ApplicationELB"
  metric_name         = "HTTPCode_ELB_5XX_Count"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 2
  datapoints_to_alarm = 2
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = var.edge_5xx_threshold
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    LoadBalancer = var.edge_load_balancer_arn_suffix
  }
}

resource "aws_cloudwatch_metric_alarm" "cache_memory" {
  for_each = local.cache_nodes

  alarm_name          = "${var.name}-cache-memory-high-${each.key}"
  alarm_description   = "ElastiCache node ${each.key} uses more than ${var.cache_memory_threshold_percent}% of its memory for 15 minutes; with noeviction, writes fail when it is full. Runbook: ${local.runbook}#cache-memory-high"
  namespace           = "AWS/ElastiCache"
  metric_name         = "DatabaseMemoryUsagePercentage"
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 3
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.cache_memory_threshold_percent
  treat_missing_data  = "breaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    CacheClusterId = each.key
  }
}

resource "aws_cloudwatch_metric_alarm" "cache_cpu" {
  for_each = local.cache_nodes

  alarm_name          = "${var.name}-cache-cpu-high-${each.key}"
  alarm_description   = "The engine thread of ElastiCache node ${each.key} is busier than ${var.cache_cpu_threshold_percent}% for 15 minutes. Runbook: ${local.runbook}#cache-cpu-high"
  namespace           = "AWS/ElastiCache"
  metric_name         = "EngineCPUUtilization"
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 3
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.cache_cpu_threshold_percent
  treat_missing_data  = "breaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  dimensions = {
    CacheClusterId = each.key
  }
}
