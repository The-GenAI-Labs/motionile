variable "project" {
  description = "Project name used in resource names and the parameter namespace."
  type        = string
  default     = "motionile"
}

variable "environment" {
  description = "Environment name; must match the GitHub environment."
  type        = string

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be staging or production."
  }
}

variable "domain" {
  description = "Registrable domain of the environment, for example motionile.com. api, mcp and cdn are created below it."
  type        = string
}

variable "web_origin" {
  description = "Origin of the web app on Vercel, for example https://motionile.com."
  type        = string

  validation {
    condition     = can(regex("^https://[a-z0-9.-]+$", var.web_origin))
    error_message = "web_origin must be a lowercase https origin without a path or trailing slash."
  }
}

variable "additional_cors_origins" {
  description = "Extra https origins allowed by the API, such as the www host."
  type        = list(string)
  default     = []
}

variable "vpc_cidr" {
  description = "CIDR block of the environment VPC."
  type        = string
}

variable "instance_type" {
  description = "EC2 instance type."
  type        = string
}

variable "root_volume_size_gb" {
  description = "Root volume size."
  type        = number
  default     = 50
}

variable "data_volume_size_gb" {
  description = "Data volume size."
  type        = number
  default     = 100
}

variable "snapshot_retention_days" {
  description = "Daily data volume snapshots to keep."
  type        = number
  default     = 7
}

variable "ci_ssh_public_key" {
  description = "OpenSSH public key of the CI deploy key."
  type        = string
}

variable "cloudfront_public_keys" {
  description = "PEM public keys CloudFront trusts for signed cookies and URLs, keyed by label."
  type        = map(string)
}

variable "cloudfront_active_key" {
  description = "Label in cloudfront_public_keys that the application signs with."
  type        = string
}

variable "enable_cdn" {
  description = "Create the CloudFront distribution and WAF. Set to true once the certificate validation record exists."
  type        = bool
  default     = false
}

variable "manage_dns" {
  description = "Create every DNS record in Route 53."
  type        = bool
  default     = false
}

variable "route53_zone_id" {
  description = "Hosted zone of the domain when manage_dns is true."
  type        = string
  default     = null
}

variable "alert_email" {
  description = "Email address that receives alarms."
  type        = string
}

variable "acme_email" {
  description = "Email address registered with Let's Encrypt by Caddy."
  type        = string
}

variable "github_repository" {
  description = "Repository in owner/name form that deploys this environment."
  type        = string
}

variable "create_oidc_provider" {
  description = "Create the GitHub OIDC provider in this environment."
  type        = bool
  default     = false
}

variable "oidc_provider_arn" {
  description = "Existing GitHub OIDC provider ARN when create_oidc_provider is false."
  type        = string
  default     = null
}

variable "promotion_source_repository_arns" {
  description = "ECR repositories this environment promotes images from."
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

variable "log_retention_days" {
  description = "Retention of the environment log group."
  type        = number
  default     = 30
}

variable "backup_retention_days" {
  description = "Retention of objects in the backup bucket."
  type        = number
  default     = 30
}

variable "database_statement_cache_size" {
  description = "asyncpg statement cache size; null picks 100 for direct RDS connections and 0 behind a transaction-mode pooler such as Neon's."
  type        = number
  default     = null
}

variable "enable_rds" {
  description = "Create an RDS PostgreSQL instance instead of using Neon."
  type        = bool
  default     = false
}

variable "rds_instance_class" {
  description = "RDS instance class when enable_rds is true."
  type        = string
  default     = "db.t4g.medium"
}

variable "rds_multi_az" {
  description = "Run RDS with a Multi-AZ standby."
  type        = bool
  default     = false
}

variable "rds_allocated_storage_gb" {
  description = "Initial RDS storage."
  type        = number
  default     = 50
}

variable "rds_backup_retention_days" {
  description = "Days of RDS automated backups and point-in-time recovery when enable_rds is true."
  type        = number
  default     = 14

  validation {
    condition     = var.rds_backup_retention_days >= 7 && var.rds_backup_retention_days <= 35
    error_message = "rds_backup_retention_days must be between 7 and 35."
  }
}

variable "monthly_budget_usd" {
  description = "Monthly AWS cost budget in US dollars; notifications go out at 50, 80 and 100 percent actual and 100 percent forecasted."
  type        = number

  validation {
    condition     = var.monthly_budget_usd > 0
    error_message = "monthly_budget_usd must be positive."
  }
}

variable "budget_email" {
  description = "Address that receives budget notifications; defaults to alert_email. Not a secret."
  type        = string
  default     = null
}

variable "llm_daily_spend_alarm_usd" {
  description = "LLM spend in US dollars over 24 hours that raises an alarm; 0 disables it. Keep it at or below the limits.llm_daily_spend_micros_usd runtime cap."
  type        = number
  default     = 0
}

variable "runbook_base_url" {
  description = "URL of docs/runbooks that alarm descriptions link to."
  type        = string
  default     = "https://github.com/The-GenAI-Labs/motionile/blob/develop/docs/runbooks"
}

variable "ses_feedback_webhook_enabled" {
  description = "Subscribe https://api.<domain>/v1/webhooks/ses to the SES feedback topic; set to true after the first deploy with SES_NOTIFICATIONS_TOPIC_ARN."
  type        = bool
  default     = false
}

variable "parameter_catalog_path" {
  description = "Path of deploy/parameters.csv, the shared list of environment parameters."
  type        = string
}

variable "systemd_unit_directory" {
  description = "Directory holding the systemd units installed by cloud-init."
  type        = string
}

variable "legal_hold_custodian_arns" {
  description = "IAM role ARNs allowed to read or delete child-safety evidence under legal-hold/ during a release described in docs/runbooks/child-safety.md; keep empty otherwise."
  type        = list(string)
  default     = []
}

variable "render_seccomp_profile_path" {
  description = "Path of deploy/seccomp/playwright.json, the seccomp profile of the render hosts."
  type        = string
}

variable "private_endpoints" {
  description = "Create the interface VPC endpoints for KMS, SSM, ECR, CloudWatch Logs, CloudWatch metrics and the ECS agent in the private subnets."
  type        = bool
  default     = false
}

variable "managed_redis" {
  description = "Create ElastiCache with TLS in transit and at rest; redis_cut_over then points every process at it instead of the Compose redis service."
  type        = bool
  default     = false
}

variable "redis_cut_over" {
  description = "Write REDIS_URL and REDIS_REQUIRE_TLS so every process uses ElastiCache from the next deploy; turn on after the AUTH token is rotated in, and off again before managed_redis when rolling back."
  type        = bool
  default     = false

  validation {
    condition     = !var.redis_cut_over || var.managed_redis
    error_message = "redis_cut_over needs managed_redis."
  }
}

variable "redis_engine" {
  description = "ElastiCache engine: valkey (BSD-3-Clause, see docs/security/licenses.md) or redis (Redis OSS 7.1)."
  type        = string
  default     = "valkey"

  validation {
    condition     = contains(["valkey", "redis"], var.redis_engine)
    error_message = "redis_engine must be valkey or redis."
  }
}

variable "redis_node_type" {
  description = "ElastiCache node type when managed_redis is true."
  type        = string
  default     = "cache.t4g.small"
}

variable "redis_node_count" {
  description = "ElastiCache nodes when managed_redis is true; 2 or more adds a replica with Multi-AZ failover."
  type        = number
  default     = 2
}

variable "render_on_ecs" {
  description = "Run worker-render as an ECS service on its own Auto Scaling hosts, scaled on the render queue depth, instead of the Compose service on the application instance."
  type        = bool
  default     = false

  validation {
    condition     = !var.render_on_ecs || (var.managed_redis && var.redis_cut_over && var.private_endpoints)
    error_message = "render_on_ecs needs managed_redis, redis_cut_over and private_endpoints: render tasks reach Redis and AWS only inside the VPC, and every process must share the same Redis."
  }

  validation {
    condition     = !var.render_on_ecs || var.render_image_tag != null
    error_message = "render_on_ecs needs render_image_tag, the commit SHA currently deployed."
  }
}

variable "render_image_tag" {
  description = "motionile-worker image tag of the task definition OpenTofu registers, normally the deployed commit SHA; later deployments register newer revisions."
  type        = string
  default     = null
}

variable "render_instance_type" {
  description = "Instance type of the render hosts; each runs one render task."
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
  description = "Optional parameters of deploy/parameters.csv the render task also reads, such as PROVENANCE_TSA_URL or RENDER_FPS; each must exist in SSM, because ECS refuses to start a task with a missing parameter."
  type        = list(string)
  default     = []
}

variable "render_postgres_egress_cidrs" {
  description = "IPv4 CIDR blocks of the managed PostgreSQL endpoints the render tasks may reach through the NAT gateway; unused with enable_rds."
  type        = list(string)
  default     = []
}

variable "render_postgres_egress_prefix_list_ids" {
  description = "Managed prefix lists of the PostgreSQL endpoints the render tasks may reach."
  type        = list(string)
  default     = []
}

variable "render_provider_egress_cidrs" {
  description = "IPv4 CIDR blocks of the speech provider API (ElevenLabs or OpenAI) the render tasks may reach on 443."
  type        = list(string)
  default     = []
}

variable "render_tsa_egress_cidrs" {
  description = "IPv4 CIDR blocks of the host in PROVENANCE_TSA_URL, the only call outside SafeHttpClient (ADR 0074); empty while signing without a timestamp."
  type        = list(string)
  default     = []
}

variable "render_https_egress_prefix_list_ids" {
  description = "Managed prefix lists the render tasks may reach on 443, for providers that publish their ranges."
  type        = list(string)
  default     = []
}

variable "edge_load_balancer" {
  description = "Put an Application Load Balancer with a REGIONAL WAF in front of the API and MCP hosts and close the instance's public 80 and 443; requires the certificate validation records in dns_validation_records."
  type        = bool
  default     = false
}

variable "edge_rate_limit_per_5_minutes" {
  description = "Requests per client IP in 5 minutes before the load balancer WAF blocks it."
  type        = number
  default     = 3000
}

variable "edge_rate_limit_exempt_cidrs" {
  description = "IPv4 CIDR blocks, /16 or narrower, that the load balancer's per-IP limit does not count, such as the web app's server-side egress; only operator-controlled or provider-published egress ranges, because every address in them is unlimited at the WAF. The application limits still apply."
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
  description = "Refuse to delete the load balancer; set to false before turning edge_load_balancer off."
  type        = bool
  default     = false
}

variable "codebuild_pipeline" {
  description = "Create the release pipeline, its CodeBuild project and roles, the SBOM and pipeline artifact buckets, the SSH rule sweeper and the direct-build alarm, which build and deploy the environment while GitHub Actions is unavailable (ADR 0093)."
  type        = bool
  default     = false
}

variable "codeconnections_connection_arn" {
  description = "ARN of the AWS CodeConnections GitHub connection managed by infra/aws/bootstrap; required with codebuild_pipeline."
  type        = string
  default     = null

  validation {
    condition     = !var.codebuild_pipeline || var.codeconnections_connection_arn != null
    error_message = "codebuild_pipeline needs codeconnections_connection_arn, the bootstrap output of the same name."
  }
}

variable "pipeline_source_branch" {
  description = "Branch the release pipeline reads; the release refuses any commit that is not on it."
  type        = string
  default     = "prod"
}

variable "pipeline_build_on_push" {
  description = "Start a release pipeline execution on every push to pipeline_source_branch; it still waits for the manual approval. Off, executions start only through StartPipelineExecution."
  type        = bool
  default     = false
}

variable "codebuild_buildspec_directory" {
  description = "Path of deploy/codebuild; OpenTofu renders release.yml.tftpl and smoke.yml.tftpl into the projects, so the released commit cannot change them."
  type        = string
}
