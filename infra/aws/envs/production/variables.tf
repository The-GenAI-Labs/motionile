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
  description = "asyncpg statement cache size; null picks 100 with RDS and 0 behind Neon's pooler."
  type        = number
  default     = null
}

variable "enable_rds" {
  description = "Create RDS PostgreSQL 17 (the default); false uses Neon."
  type        = bool
  default     = true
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

variable "private_endpoints" {
  description = "Create the interface VPC endpoints in the private subnets."
  type        = bool
  default     = false
}

variable "managed_redis" {
  description = "Move Redis to ElastiCache with TLS; see docs/runbooks/scale-out.md."
  type        = bool
  default     = false
}

variable "redis_cut_over" {
  description = "Point every process at ElastiCache from the next deploy; see docs/runbooks/scale-out.md."
  type        = bool
  default     = false
}

variable "redis_engine" {
  description = "ElastiCache engine: valkey or redis."
  type        = string
  default     = "valkey"
}

variable "redis_node_type" {
  description = "ElastiCache node type."
  type        = string
  default     = "cache.t4g.small"
}

variable "redis_node_count" {
  description = "ElastiCache nodes; 2 or more adds a Multi-AZ replica."
  type        = number
  default     = 2
}

variable "render_on_ecs" {
  description = "Run worker-render on ECS; needs managed_redis, private_endpoints and render_image_tag."
  type        = bool
  default     = false
}

variable "render_image_tag" {
  description = "motionile-worker image tag of the first render task definition, the deployed commit SHA."
  type        = string
  default     = null
}

variable "render_instance_type" {
  description = "Instance type of the render hosts."
  type        = string
  default     = "c7i.xlarge"
}

variable "render_min_tasks" {
  description = "Render tasks kept running while the render queue is idle."
  type        = number
  default     = 1
}

variable "render_max_tasks" {
  description = "Most render tasks and render hosts at once."
  type        = number
  default     = 4
}

variable "render_optional_parameter_names" {
  description = "Optional parameters the render task also reads; each must exist in SSM."
  type        = list(string)
  default     = []
}

variable "render_postgres_egress_cidrs" {
  description = "IPv4 CIDR blocks of the managed PostgreSQL endpoints the render tasks may reach."
  type        = list(string)
  default     = []
}

variable "render_postgres_egress_prefix_list_ids" {
  description = "Managed prefix lists of the PostgreSQL endpoints the render tasks may reach."
  type        = list(string)
  default     = []
}

variable "render_provider_egress_cidrs" {
  description = "IPv4 CIDR blocks of the speech provider API the render tasks may reach on 443."
  type        = list(string)
  default     = []
}

variable "render_tsa_egress_cidrs" {
  description = "IPv4 CIDR blocks of the PROVENANCE_TSA_URL host the render tasks may reach on 443."
  type        = list(string)
  default     = []
}

variable "render_https_egress_prefix_list_ids" {
  description = "Managed prefix lists the render tasks may reach on 443."
  type        = list(string)
  default     = []
}

variable "edge_load_balancer" {
  description = "Put the Application Load Balancer and its WAF in front of the API and MCP hosts."
  type        = bool
  default     = false
}

variable "edge_rate_limit_per_5_minutes" {
  description = "Requests per client IP in 5 minutes before the load balancer WAF blocks it."
  type        = number
  default     = 3000
}

variable "edge_rate_limit_exempt_cidrs" {
  description = "IPv4 CIDR blocks, /16 or narrower and operator-controlled, that the load balancer's per-IP limit does not count."
  type        = list(string)
  default     = []

  validation {
    condition = alltrue([
      for cidr in var.edge_rate_limit_exempt_cidrs :
      can(cidrnetmask(cidr)) && try(tonumber(split("/", cidr)[1]) >= 16, false)
    ])
    error_message = "edge_rate_limit_exempt_cidrs must hold valid IPv4 CIDR blocks of prefix /16 or narrower; 0.0.0.0/0, IPv6 ranges and wide blocks are refused."
  }
}

variable "edge_deletion_protection" {
  description = "Refuse to delete the load balancer."
  type        = bool
  default     = false
}

variable "codebuild_pipeline" {
  description = "Create the release pipeline that builds and deploys production after a manual approval while GitHub Actions is unavailable (ADR 0093)."
  type        = bool
  default     = false
}

variable "codeconnections_connection_arn" {
  description = "ARN of the CodeConnections GitHub connection, the codeconnections_connection_arn output of infra/aws/bootstrap; the motionile-infra project passes it as TF_VAR_codeconnections_connection_arn."
  type        = string
  default     = null
}

variable "pipeline_source_branch" {
  description = "Branch the release pipeline reads; the release refuses any commit that is not on it."
  type        = string
  default     = "prod"
}

variable "pipeline_build_on_push" {
  description = "Start a release pipeline execution on every push to pipeline_source_branch; it still waits for the manual approval."
  type        = bool
  default     = false
}
