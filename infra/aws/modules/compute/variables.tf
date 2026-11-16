variable "name" {
  description = "Prefix for resource names, for example motionile-staging."
  type        = string
}

variable "environment" {
  description = "Environment name, staging or production."
  type        = string
}

variable "vpc_id" {
  description = "VPC that holds the instance."
  type        = string
}

variable "subnet_id" {
  description = "Public subnet for the instance."
  type        = string
}

variable "instance_type" {
  description = "EC2 instance type."
  type        = string
}

variable "root_volume_size_gb" {
  description = "Size of the root volume."
  type        = number
  default     = 50
}

variable "data_volume_size_gb" {
  description = "Size of the data volume mounted at /srv/motionile/data."
  type        = number
  default     = 100
}

variable "snapshot_retention_days" {
  description = "Number of daily data volume snapshots to keep."
  type        = number
  default     = 7
}

variable "snapshot_time_utc" {
  description = "Daily snapshot start time in UTC, HH:MM."
  type        = string
  default     = "20:30"
}

variable "ci_ssh_public_key" {
  description = "Public key of the CI deploy key, installed for the deploy user."
  type        = string
}

variable "ecr_repository_arns" {
  description = "ECR repositories the instance pulls from."
  type        = list(string)
}

variable "media_bucket_arn" {
  description = "ARN of the media bucket."
  type        = string
}

variable "backup_bucket_arn" {
  description = "ARN of the backup bucket."
  type        = string
}

variable "ses_identity_arn" {
  description = "ARN of the SES identity the instance sends from."
  type        = string
}

variable "ses_configuration_set_arn" {
  description = "ARN of the SES configuration set used for sending."
  type        = string
}

variable "log_group_arn" {
  description = "ARN of the environment log group."
  type        = string
}

variable "parameter_path" {
  description = "SSM parameter path holding the environment configuration, for example /motionile/staging."
  type        = string
}

variable "denied_parameter_paths" {
  description = "SSM parameter paths the instance must never read, such as /motionile-deploy and the other environments' /motionile/<env>; denied explicitly because AmazonSSMManagedInstanceCore allows ssm:GetParameter on every parameter."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for path in var.denied_parameter_paths : can(regex("^/[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*$", path))])
    error_message = "Every denied parameter path must start with / and have no trailing slash."
  }
}

variable "cloudwatch_agent_parameter_name" {
  description = "Name of the SSM parameter holding the CloudWatch agent configuration."
  type        = string
}

variable "alert_topic_arn" {
  description = "SNS topic notified when the instance is recovered."
  type        = string
}

variable "systemd_units" {
  description = "Systemd unit files installed by cloud-init, keyed by file name."
  type        = map(string)
}

variable "docker_log_max_size" {
  description = "Maximum size of one Docker log file before rotation."
  type        = string
  default     = "20m"
}

variable "docker_log_max_files" {
  description = "Number of rotated Docker log files kept per container."
  type        = number
  default     = 5
}

variable "alarm_runbook_url" {
  description = "Runbook section the instance recovery alarm links to."
  type        = string
}

variable "signing_key_arn" {
  description = "ARN of the KMS key the render worker signs content credentials with."
  type        = string
}

variable "content_signing_enabled" {
  description = "Let the instance role sign content credentials; false once worker-render runs on ECS with its own task role."
  type        = bool
  default     = true
}

variable "public_web_ingress" {
  description = "Open HTTP, HTTPS and HTTP/3 to the internet for Caddy; false once the load balancer fronts the API and MCP hosts."
  type        = bool
  default     = true
}
