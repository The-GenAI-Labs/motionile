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
  description = "Branch the motionile-infra project builds unless StartBuild overrides the source version; the protected prod branch by default (ADR 0093)."
  type        = string
  default     = "prod"
}

variable "infra_build_timeout_minutes" {
  description = "Minutes an infra build may run; an environment apply creates RDS and CloudFront, which take tens of minutes each."
  type        = number
  default     = 240

  validation {
    condition     = var.infra_build_timeout_minutes >= 60 && var.infra_build_timeout_minutes <= 480
    error_message = "infra_build_timeout_minutes must be between 60 and 480."
  }
}

variable "infra_log_retention_days" {
  description = "Retention of the motionile-infra build log group."
  type        = number
  default     = 365
}
