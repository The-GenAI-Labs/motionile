locals {
  region = data.aws_region.current.region
  queues = ["default", "billing", "publishing", "generation", "render"]
  ns     = local.metric_namespace

  dashboard_widgets = [
    {
      type = "metric", x = 0, y = 0, width = 12, height = 6
      properties = {
        title = "API latency (ms)", view = "timeSeries", region = local.region, period = 60
        yAxis = { left = { min = 0 } }
        metrics = [
          [local.ns, "RequestLatency", "Service", "api", { stat = "p50", label = "p50" }],
          [local.ns, "RequestLatency", "Service", "api", { stat = "p95", label = "p95" }],
          [local.ns, "RequestLatency", "Service", "api", { stat = "p99", label = "p99" }],
        ]
        annotations = { horizontal = [{ label = "p95 alarm", value = var.api_p95_latency_threshold_ms }] }
      }
    },
    {
      type = "metric", x = 12, y = 0, width = 12, height = 6
      properties = {
        title = "5xx rate (%)", view = "timeSeries", region = local.region, period = 300
        yAxis = { left = { min = 0 } }
        metrics = [
          [{ expression = "100 * apiErrors / apiRequests", label = "API", id = "apiRate" }],
          [{ expression = "100 * mcpErrors / mcpRequests", label = "MCP", id = "mcpRate" }],
          [local.ns, "ServerErrors", "Service", "api", { stat = "Sum", id = "apiErrors", visible = false }],
          [local.ns, "Requests", "Service", "api", { stat = "Sum", id = "apiRequests", visible = false }],
          [local.ns, "ServerErrors", "Service", "mcp", { stat = "Sum", id = "mcpErrors", visible = false }],
          [local.ns, "Requests", "Service", "mcp", { stat = "Sum", id = "mcpRequests", visible = false }],
        ]
      }
    },
    {
      type = "metric", x = 0, y = 6, width = 12, height = 6
      properties = {
        title   = "Queue depth: waiting jobs", view = "timeSeries", region = local.region, period = 60, stat = "Maximum"
        metrics = [for queue in local.queues : [local.ns, "QueueDepth", "Queue", queue, "Status", "todo", { label = queue }]]
      }
    },
    {
      type = "metric", x = 12, y = 6, width = 12, height = 6
      properties = {
        title   = "Queue depth: running jobs", view = "timeSeries", region = local.region, period = 60, stat = "Maximum"
        metrics = [for queue in local.queues : [local.ns, "QueueDepth", "Queue", queue, "Status", "doing", { label = queue }]]
      }
    },
    {
      type = "metric", x = 0, y = 12, width = 12, height = 6
      properties = {
        title = "Video jobs: success, failure and fallback rates (%)", view = "timeSeries", region = local.region, period = 3600
        yAxis = { left = { min = 0, max = 100 } }
        metrics = [
          [{ expression = "100 * completed / (completed + failed + cancelled)", label = "success", id = "success" }],
          [{ expression = "100 * failed / (completed + failed + cancelled)", label = "failure", id = "failure" }],
          [{ expression = "100 * fallback / completed", label = "completed with fallback scenes", id = "fallbackRate" }],
          [local.ns, "Jobs", "Outcome", "completed", { stat = "Sum", id = "completed", visible = false }],
          [local.ns, "Jobs", "Outcome", "failed", { stat = "Sum", id = "failed", visible = false }],
          [local.ns, "Jobs", "Outcome", "cancelled", { stat = "Sum", id = "cancelled", visible = false }],
          [local.ns, "JobsWithFallback", "Outcome", "completed", { stat = "Sum", id = "fallback", visible = false }],
        ]
      }
    },
    {
      type = "metric", x = 12, y = 12, width = 12, height = 6
      properties = {
        title = "Render seconds per minute of video", view = "timeSeries", region = local.region, period = 3600
        yAxis = { left = { min = 0 } }
        metrics = [
          [{ expression = "60 * renderSeconds / videoSeconds", label = "render s / video min", id = "speed" }],
          [local.ns, "RenderSeconds", "Outcome", "completed", { stat = "Sum", id = "renderSeconds", visible = false }],
          [local.ns, "VideoSeconds", "Outcome", "completed", { stat = "Sum", id = "videoSeconds", visible = false }],
          [local.ns, "Renders", "Outcome", "failed", { stat = "Sum", label = "failed renders", yAxis = "right" }],
        ]
      }
    },
    {
      type = "metric", x = 0, y = 18, width = 12, height = 6
      properties = {
        title = "Payment, webhook and publishing failures", view = "timeSeries", region = local.region, period = 900, stat = "Sum"
        metrics = [
          [local.ns, "Failures", "Kind", "payment", { label = "payments" }],
          [local.ns, "Failures", "Kind", "webhook", { label = "webhooks" }],
          [local.ns, "Failures", "Kind", "publishing", { label = "publishing targets" }],
        ]
      }
    },
    {
      type = "metric", x = 12, y = 18, width = 12, height = 6
      properties = {
        title = "Provider spend per day (USD)", view = "bar", region = local.region, period = 86400
        metrics = [
          [{ expression = "llm / 1000000", label = "LLM", id = "llmUsd" }],
          [{ expression = "other / 1000000", label = "speech, search and other", id = "otherUsd" }],
          [local.ns, "ProviderSpendMicros", "Kind", "llm", { stat = "Sum", id = "llm", visible = false }],
          [local.ns, "ProviderSpendMicros", "Kind", "other", { stat = "Sum", id = "other", visible = false }],
        ]
      }
    },
    {
      type = "metric", x = 0, y = 24, width = 12, height = 6
      properties = {
        title = "MCP tool calls", view = "timeSeries", region = local.region, period = 300, stat = "Sum"
        metrics = [
          [local.ns, "McpRequests", "Outcome", "ok", { label = "ok" }],
          [local.ns, "McpRequests", "Outcome", "error", { label = "errors" }],
          [local.ns, "Requests", "Service", "mcp", { label = "HTTP requests" }],
        ]
      }
    },
    {
      type = "metric", x = 12, y = 24, width = 12, height = 6
      properties = {
        title = "Instance CPU and memory (%)", view = "timeSeries", region = local.region, period = 300, stat = "Average"
        yAxis = { left = { min = 0, max = 100 } }
        metrics = [
          ["AWS/EC2", "CPUUtilization", "InstanceId", var.instance_id, { label = "CPU" }],
          ["CWAgent", "mem_used_percent", "InstanceId", var.instance_id, { label = "memory" }],
        ]
      }
    },
    {
      type = "log", x = 0, y = 30, width = 24, height = 6
      properties = {
        title = "Routes answering 5xx (last period)", region = local.region, view = "table"
        query = "SOURCE '${aws_cloudwatch_log_group.this.name}' | filter event = 'http.request' and status >= 500 | stats count(*) as errors by route, status | sort errors desc | limit 20"
      }
    },
  ]
}

resource "aws_cloudwatch_dashboard" "overview" {
  dashboard_name = "${var.name}-overview"
  dashboard_body = jsonencode({ widgets = local.dashboard_widgets })
}
