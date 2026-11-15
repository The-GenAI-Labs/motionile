variable "name" {
  description = "Prefix for bucket names; must be globally unique, for example motionile-staging-123456789012."
  type        = string
}

variable "web_origin" {
  description = "Origin of the web app allowed by bucket CORS, for example https://motionile.com."
  type        = string
}

variable "cloudfront_distribution_arn" {
  description = "ARN of the CloudFront distribution allowed to read media. Null until the CDN is enabled."
  type        = string
  default     = null
}

variable "enable_cloudfront_reads" {
  description = "Grant the CloudFront distribution read access to media."
  type        = bool
  default     = false
}

variable "backup_retention_days" {
  description = "Days to keep objects in the backup bucket."
  type        = number
  default     = 30
}

variable "noncurrent_version_retention_days" {
  description = "Days to keep overwritten or deleted media versions."
  type        = number
  default     = 30
}

variable "work_retention_days" {
  description = "Days to keep render checkpoints and intermediate files under work/ before the lifecycle rule expires them."
  type        = number
  default     = 7
}

variable "load_balancer_log_prefix" {
  description = "Key prefix of the load balancer access logs in the load balancer log bucket; the only prefix Elastic Load Balancing may write."
  type        = string
  default     = "alb"
}

variable "load_balancer_log_retention_days" {
  description = "Days to keep load balancer access logs, which contain OAuth callback URLs with single-use codes (docs/db/retention.md)."
  type        = number
  default     = 30

  validation {
    condition     = var.load_balancer_log_retention_days >= 1 && var.load_balancer_log_retention_days <= 30
    error_message = "load_balancer_log_retention_days must be between 1 and 30."
  }
}

variable "legal_hold_custodian_arns" {
  description = "IAM role ARNs allowed to read or delete objects under legal-hold/ while a runbook release is in progress; empty denies everyone."
  type        = list(string)
  default     = []
}
