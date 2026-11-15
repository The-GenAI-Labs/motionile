variable "name" {
  description = "Prefix for resource names, for example motionile-staging."
  type        = string
}

variable "environment" {
  description = "Environment name, staging or production."
  type        = string
}

variable "log_retention_days" {
  description = "Retention of the environment log group."
  type        = number
  default     = 30
}

variable "alert_email" {
  description = "Email address subscribed to the alert topic."
  type        = string
}

variable "instance_id" {
  description = "ID of the application instance."
  type        = string
}

variable "data_mount_path" {
  description = "Mount path of the data volume."
  type        = string
  default     = "/srv/motionile/data"
}

variable "cpu_threshold_percent" {
  description = "CPU utilisation that raises an alarm."
  type        = number
  default     = 80
}

variable "memory_threshold_percent" {
  description = "Memory use that raises an alarm."
  type        = number
  default     = 80
}

variable "disk_threshold_percent" {
  description = "Disk use on the root and data volumes that raises an alarm."
  type        = number
  default     = 80
}

variable "server_error_rate_threshold_percent" {
  description = "Share of API responses with status 5xx that raises an alarm."
  type        = number
  default     = 5
}

variable "server_error_minimum_requests" {
  description = "Requests needed in a period before the 5xx rate is evaluated."
  type        = number
  default     = 20
}

variable "task_failure_threshold" {
  description = "Failed worker tasks in 15 minutes that raise an alarm."
  type        = number
  default     = 5
}

variable "runbook_base_url" {
  description = "URL of docs/runbooks in the repository; every alarm description links to an anchor in alarms.md below it."
  type        = string
  default     = "https://github.com/The-GenAI-Labs/motionile/blob/develop/docs/runbooks"
}

variable "monthly_budget_usd" {
  description = "Monthly AWS cost budget of the environment in US dollars."
  type        = number
}

variable "budget_email" {
  description = "Address that receives budget notifications next to the alert topic; not a secret."
  type        = string
}

variable "api_p95_latency_threshold_ms" {
  description = "API p95 latency in milliseconds that raises an alarm after five consecutive minutes."
  type        = number
  default     = 1000
}

variable "queue_depth_thresholds" {
  description = "Jobs waiting in each procrastinate queue for 15 minutes that raise an alarm."
  type        = map(number)
  default = {
    default    = 200
    billing    = 50
    publishing = 100
    generation = 40
    render     = 20
  }
}

variable "job_failure_rate_threshold_percent" {
  description = "Share of finished video jobs that failed in 30 minutes that raises an alarm."
  type        = number
  default     = 20
}

variable "job_minimum_outcomes" {
  description = "Finished jobs needed in 30 minutes before the failure rate is evaluated."
  type        = number
  default     = 5
}

variable "render_failure_threshold" {
  description = "Failed renders in 30 minutes that raise an alarm."
  type        = number
  default     = 3
}

variable "render_seconds_per_video_minute_threshold" {
  description = "Render seconds per minute of finished video over one hour that raise an alarm."
  type        = number
  default     = 600
}

variable "payment_failure_threshold" {
  description = "Failed payment attempts in one hour that raise an alarm."
  type        = number
  default     = 10
}

variable "webhook_failure_threshold" {
  description = "Razorpay webhook events that failed processing in 15 minutes that raise an alarm."
  type        = number
  default     = 1
}

variable "publishing_failure_threshold" {
  description = "Publication targets that failed in one hour that raise an alarm."
  type        = number
  default     = 5
}

variable "llm_daily_spend_alarm_usd" {
  description = "LLM provider spend in US dollars over 24 hours that raises an alarm; keep it at or below the limits.llm_daily_spend_micros_usd runtime cap; 0 disables the alarm."
  type        = number
  default     = 0
}

variable "mcp_error_rate_threshold_percent" {
  description = "Share of MCP tool calls that returned an error in two consecutive 5-minute periods that raises an alarm."
  type        = number
  default     = 25
}

variable "mcp_minimum_requests" {
  description = "MCP tool calls needed in a 5-minute period before the error rate is evaluated."
  type        = number
  default     = 10
}

variable "safety_checks" {
  description = "Safety checks that get a scanner-unavailable alarm; values of the Check dimension written by core/metrics.py."
  type        = list(string)
  default     = ["moderation", "injection", "child_safety", "malware", "likeness"]
}

variable "scanner_unavailable_threshold" {
  description = "Unavailable results of one safety check in 5 minutes that raise an alarm."
  type        = number
  default     = 1
}

variable "malware_signature_age_threshold_hours" {
  description = "Age in hours of the ClamAV signature database that raises an alarm."
  type        = number
  default     = 48
}

variable "render_scaling_enabled" {
  description = "Create the alarms that scale the ECS render service on the render queue depth."
  type        = bool
  default     = false
}

variable "render_scale_out_policy_arn" {
  description = "Step scaling policy invoked while renders wait; required when render_scaling_enabled is true."
  type        = string
  default     = null
}

variable "render_scale_in_policy_arn" {
  description = "Step scaling policy invoked when the render queue is idle; required when render_scaling_enabled is true."
  type        = string
  default     = null
}

variable "render_idle_minutes" {
  description = "Minutes with no render waiting or running before the render service returns to its minimum."
  type        = number
  default     = 15

  validation {
    condition     = var.render_idle_minutes >= 5 && var.render_idle_minutes <= 1440
    error_message = "render_idle_minutes must be between 5 and 1440."
  }
}

variable "edge_alarms_enabled" {
  description = "Create the load balancer alarms."
  type        = bool
  default     = false
}

variable "edge_load_balancer_arn_suffix" {
  description = "ARN suffix of the load balancer when edge_alarms_enabled is true."
  type        = string
  default     = null
}

variable "edge_target_group_arn_suffixes" {
  description = "ARN suffixes of the api and mcp target groups, keyed by api and mcp."
  type        = map(string)
  default     = {}
}

variable "edge_5xx_threshold" {
  description = "5xx responses generated by the load balancer itself in 5 minutes that raise an alarm."
  type        = number
  default     = 10
}

variable "cache_alarms_enabled" {
  description = "Create the ElastiCache alarms."
  type        = bool
  default     = false
}

variable "cache_cluster_ids" {
  description = "Cache cluster IDs of the ElastiCache nodes."
  type        = list(string)
  default     = []
}

variable "cache_memory_threshold_percent" {
  description = "ElastiCache memory use that raises an alarm."
  type        = number
  default     = 80
}

variable "cache_cpu_threshold_percent" {
  description = "ElastiCache engine CPU use that raises an alarm."
  type        = number
  default     = 80
}

variable "signing_certificate_days_threshold" {
  description = "Days before the C2PA signing certificate expires at which an alarm is raised."
  type        = number
  default     = 30
}
