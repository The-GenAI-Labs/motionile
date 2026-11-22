variable "project" {
  description = "Project name used as a prefix for every resource."
  type        = string
  default     = "motionile"
}

variable "aws_region" {
  description = "Region that holds the state bucket."
  type        = string
  default     = "ap-south-1"
}

variable "state_bucket_name" {
  description = "Globally unique name of the OpenTofu state bucket. Leave empty to derive one from the project and account ID."
  type        = string
  default     = ""
}

variable "noncurrent_version_retention_days" {
  description = "Days to keep superseded state versions."
  type        = number
  default     = 90
}

variable "codeconnections_connection_arn" {
  description = "ARN of the AWS CodeConnections GitHub connection created through the API and authorized by the owner; the stack imports it and keeps it under management."
  type        = string

  validation {
    condition     = can(regex("^arn:aws:codeconnections:[a-z0-9-]+:[0-9]{12}:connection/[0-9a-f-]{36}$", var.codeconnections_connection_arn))
    error_message = "codeconnections_connection_arn must be the ARN of a CodeConnections connection."
  }
}

variable "codeconnections_connection_name" {
  description = "Name of that connection exactly as it was created; a different name would replace it."
  type        = string
  default     = "motionile-github"
}

variable "repository_url" {
  description = "HTTPS clone URL of the GitHub repository the infra project builds."
  type        = string
  default     = "https://github.com/The-GenAI-Labs/motionile.git"

  validation {
    condition     = can(regex("^https://github\\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\\.git$", var.repository_url))
    error_message = "repository_url must be https://github.com/<owner>/<name>.git."
  }
}

variable "infra_source_branch" {
  description = "Branch the motionile-infra pipeline reads and every infra build must descend from; the protected prod branch (ADR 0093)."
  type        = string
  default     = "prod"

  validation {
    condition     = can(regex("^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$", var.infra_source_branch))
    error_message = "infra_source_branch must be a plain branch name."
  }
}

variable "infra_build_timeout_minutes" {
  description = "Minutes an infra apply may run; an environment apply creates RDS and CloudFront, which take tens of minutes each."
  type        = number
  default     = 240

  validation {
    condition     = var.infra_build_timeout_minutes >= 60 && var.infra_build_timeout_minutes <= 480
    error_message = "infra_build_timeout_minutes must be between 60 and 480."
  }
}

variable "infra_log_retention_days" {
  description = "Retention of the motionile-infra-plan and motionile-infra-apply build log groups."
  type        = number
  default     = 365
}

variable "pipeline_artifact_retention_days" {
  description = "Days the motionile-infra pipeline keeps its source and plan artifacts."
  type        = number
  default     = 30

  validation {
    condition     = var.pipeline_artifact_retention_days >= 7
    error_message = "Keep pipeline artifacts for at least 7 days, so an approval can still read its plan."
  }
}

variable "alert_email" {
  description = "Address subscribed to the motionile-delivery-alerts topic, which reports CodeBuild calls made outside the pipelines; null subscribes nobody. The pipeline projects pass it as TF_VAR_alert_email."
  type        = string
  default     = null
}

variable "management_trail_enabled" {
  description = "Create a multi-Region CloudTrail trail of management events, which EventBridge needs to see CodeBuild API calls; turn it off only when another trail already logs management events in this Region (ADR 0093)."
  type        = bool
  default     = true
}

variable "management_trail_retention_days" {
  description = "Days the management event trail keeps its log files."
  type        = number
  default     = 365
}

variable "ci_status_context" {
  description = "Commit status context the motionile-ci project reports to GitHub; branch protection can require it instead of ci-ok while GitHub Actions is unavailable."
  type        = string
  default     = "motionile-ci"
}

variable "ci_concurrent_build_limit" {
  description = "Builds of motionile-ci that may run at the same time."
  type        = number
  default     = 2
}

variable "ci_log_retention_days" {
  description = "Retention of the motionile-ci build log group."
  type        = number
  default     = 90
}
