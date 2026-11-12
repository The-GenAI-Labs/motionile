variable "project" {
  description = "Project name used in resource names."
  type        = string
  default     = "motionile"
}

variable "aws_region" {
  description = "Region of every regional resource."
  type        = string
  default     = "ap-south-1"
}

variable "domain" {
  description = "Registrable domain of production; api, mcp and cdn are created below it."
  type        = string
}

variable "web_origin" {
  description = "Origin of the production web app on Vercel."
  type        = string
}

variable "additional_cors_origins" {
  description = "Extra https origins allowed by the API."
  type        = list(string)
  default     = []
}

variable "vpc_cidr" {
  description = "CIDR block of the VPC."
  type        = string
  default     = "10.50.0.0/16"
}

variable "instance_type" {
  description = "EC2 instance type."
  type        = string
  default     = "c7i.2xlarge"
}

variable "data_volume_size_gb" {
  description = "Size of the data volume."
  type        = number
  default     = 200
}

variable "snapshot_retention_days" {
  description = "Daily data volume snapshots to keep."
  type        = number
  default     = 7
}

variable "ci_ssh_public_key" {
  description = "OpenSSH public key of the production CI deploy key."
  type        = string
}

variable "cloudfront_public_keys" {
  description = "PEM public keys that verify signed cookies and URLs, keyed by label; add the new key next to the old one when rotating."
  type        = map(string)
}

variable "cloudfront_active_key" {
  description = "Label in cloudfront_public_keys the application signs with."
  type        = string
  default     = "initial"
}

variable "enable_cdn" {
  description = "Create CloudFront and WAF once the certificate validation record exists."
  type        = bool
  default     = false
}

variable "manage_dns" {
  description = "Manage every record in Route 53."
  type        = bool
  default     = false
}

variable "route53_zone_id" {
  description = "Hosted zone ID when manage_dns is true."
  type        = string
  default     = null
}

variable "alert_email" {
  description = "Address that receives alarms."
  type        = string
}

variable "acme_email" {
  description = "Address registered with Let's Encrypt."
  type        = string
}

variable "github_repository" {
  description = "Repository in owner/name form."
  type        = string
}

variable "create_oidc_provider" {
  description = "Create the GitHub OIDC provider here; exactly one environment per account does."
  type        = bool
  default     = false
}

variable "oidc_provider_arn" {
  description = "Existing GitHub OIDC provider ARN when create_oidc_provider is false."
  type        = string
  default     = null
}

variable "promotion_source_repository_arns" {
  description = "ECR repositories images are promoted from."
  type        = list(string)
  default     = []
}

variable "waf_rate_limit_per_5_minutes" {
  description = "Requests per IP in 5 minutes before the CDN blocks it."
  type        = number
  default     = 2000
}

variable "log_level" {
  description = "Server log level."
  type        = string
  default     = "INFO"
}

variable "database_statement_cache_size" {
  description = "asyncpg statement cache size; 0 behind Neon's pooler, 100 with RDS."
  type        = number
  default     = 0
}

variable "enable_rds" {
  description = "Create RDS PostgreSQL instead of using Neon."
  type        = bool
  default     = false
}

variable "rds_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.m7g.large"
}

variable "rds_multi_az" {
  description = "Run RDS with a Multi-AZ standby."
  type        = bool
  default     = false
}

variable "rds_backup_retention_days" {
  description = "Days of RDS automated backups and point-in-time recovery."
  type        = number
  default     = 14
}

variable "monthly_budget_usd" {
  description = "Monthly AWS cost budget in US dollars."
  type        = number
  default     = 600
}

variable "budget_email" {
  description = "Address that receives budget notifications; defaults to alert_email."
  type        = string
  default     = null
}

variable "llm_daily_spend_alarm_usd" {
  description = "LLM spend in US dollars over 24 hours that raises an alarm; 0 disables it."
  type        = number
  default     = 0
}

variable "ses_feedback_webhook_enabled" {
  description = "Subscribe the API SES webhook to the feedback topic once the API is deployed."
  type        = bool
  default     = false
}

variable "legal_hold_custodian_arns" {
  description = "IAM role ARNs allowed to read or delete child-safety evidence under legal-hold/ during a release described in docs/runbooks/child-safety.md; keep empty otherwise."
  type        = list(string)
  default     = []
}
