variable "name" {
  description = "Prefix for resource names, for example motionile-staging."
  type        = string
}

variable "vpc_id" {
  description = "VPC of the render hosts and tasks."
  type        = string
}

variable "subnet_ids" {
  description = "Private subnets for the render hosts and task network interfaces."
  type        = list(string)
}

variable "instance_type" {
  description = "Instance type of the render hosts; one render task runs per host and needs task_memory_mb plus the agent."
  type        = string
  default     = "c7i.xlarge"
}

variable "root_volume_size_gb" {
  description = "Root volume of a render host, which holds the worker image."
  type        = number
  default     = 60
}

variable "min_tasks" {
  description = "Render tasks kept running when the render queue is empty; 0 makes the first render after a quiet period wait for a host to start."
  type        = number
  default     = 1

  validation {
    condition     = var.min_tasks >= 0
    error_message = "min_tasks must not be negative."
  }
}

variable "max_tasks" {
  description = "Most render tasks and render hosts at once."
  type        = number
  default     = 4

  validation {
    condition     = var.max_tasks >= 1 && var.max_tasks <= 100
    error_message = "max_tasks must be between 1 and 100."
  }
}

variable "instance_warmup_seconds" {
  description = "Seconds a new render host needs before it counts towards capacity."
  type        = number
  default     = 180
}

variable "scale_out_cooldown_seconds" {
  description = "Seconds between scale-out steps."
  type        = number
  default     = 120
}

variable "scale_in_cooldown_seconds" {
  description = "Seconds between scale-in actions."
  type        = number
  default     = 300
}

variable "container_insights" {
  description = "Container Insights setting of the cluster: disabled, enabled or enhanced."
  type        = string
  default     = "disabled"

  validation {
    condition     = contains(["disabled", "enabled", "enhanced"], var.container_insights)
    error_message = "container_insights must be disabled, enabled or enhanced."
  }
}

variable "image_repository_url" {
  description = "ECR repository URL of motionile-worker."
  type        = string
}

variable "image_repository_arn" {
  description = "ECR repository ARN of motionile-worker; the execution role pulls from it only."
  type        = string
}

variable "image_tag" {
  description = "Image tag of the task definition OpenTofu registers; deployments register newer revisions with deploy/scripts/deploy-render-ecs.sh."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$", var.image_tag))
    error_message = "image_tag must be a valid image tag, normally the deployed commit SHA."
  }
}

variable "release_version" {
  description = "RELEASE_VERSION of the task definition OpenTofu registers."
  type        = string
}

variable "task_memory_mb" {
  description = "Hard memory limit of the render container, including its tmpfs mounts and shared memory, as mem_limit in deploy/compose.yml."
  type        = number
  default     = 6144
}

variable "shared_memory_mb" {
  description = "Size of /dev/shm for Chromium, as shm_size in deploy/compose.yml."
  type        = number
  default     = 1024
}

variable "work_tmpfs_mb" {
  description = "Size of the /work tmpfs, as in deploy/compose.yml."
  type        = number
  default     = 4096
}

variable "stop_timeout_seconds" {
  description = "Seconds between SIGTERM and SIGKILL; procrastinate gets 30 seconds less as its graceful shutdown timeout."
  type        = number
  default     = 600

  validation {
    condition     = var.stop_timeout_seconds >= 60
    error_message = "stop_timeout_seconds must be at least 60."
  }
}

variable "environment_variables" {
  description = "Plain environment of the render container; APP_ROLE, HOME, RENDER_WORK_DIRECTORY and RELEASE_VERSION are set by the module."
  type        = map(string)
}

variable "secret_parameters" {
  description = "Environment variable name to SSM parameter name below parameter_path_arn, injected by the ECS agent; every parameter must exist before a task starts."
  type        = map(string)
}

variable "parameter_path_arn" {
  description = "ARN prefix of the environment parameter namespace, for example arn:aws:ssm:ap-south-1:123456789012:parameter/motionile/staging."
  type        = string
}

variable "log_group_name" {
  description = "Environment log group; the render worker's embedded metric format lines are extracted from it."
  type        = string
}

variable "log_group_arn" {
  description = "ARN of the environment log group."
  type        = string
}

variable "media_bucket_arn" {
  description = "ARN of the media bucket."
  type        = string
}

variable "read_write_prefixes" {
  description = "Media bucket prefixes the render worker reads and writes: renditions and posters, render work files and the narration cache."
  type        = list(string)
  default     = ["media/", "work/", "tts/"]
}

variable "read_only_prefixes" {
  description = "Media bucket prefixes the render worker only reads: licensed music, scene media originals, brand logos and curated runtime assets."
  type        = list(string)
  default     = ["music/", "private/", "brand/", "runtime-assets/"]
}

variable "signing_key_arn" {
  description = "KMS key that signs content credentials."
  type        = string
}

variable "seccomp_profile" {
  description = "Seccomp profile JSON installed as the Docker default on the render hosts, deploy/seccomp/playwright.json."
  type        = string
}

variable "s3_prefix_list_id" {
  description = "Prefix list of the S3 gateway endpoint."
  type        = string
}

variable "endpoint_security_group_id" {
  description = "Security group of the interface VPC endpoints."
  type        = string
}

variable "cache_security_group_id" {
  description = "Security group of ElastiCache."
  type        = string
}

variable "cache_port" {
  description = "Port of ElastiCache."
  type        = number
  default     = 6379
}

variable "database_in_vpc" {
  description = "PostgreSQL is RDS inside the VPC, reached through database_security_group_id."
  type        = bool
  default     = false
}

variable "database_security_group_id" {
  description = "Security group of RDS when database_in_vpc is true."
  type        = string
  default     = null
}

variable "postgres_port" {
  description = "PostgreSQL port."
  type        = number
  default     = 5432
}

variable "postgres_egress_cidrs" {
  description = "IPv4 CIDR blocks of the managed PostgreSQL endpoints (Neon) the render tasks may reach."
  type        = list(string)
  default     = []
}

variable "postgres_egress_prefix_list_ids" {
  description = "Managed prefix lists of the PostgreSQL endpoints the render tasks may reach."
  type        = list(string)
  default     = []
}

variable "https_egress_cidrs" {
  description = "IPv4 CIDR blocks the render tasks may reach on 443 through the NAT gateway: the speech provider and the timestamp authority (ADR 0082)."
  type        = list(string)
  default     = []
}

variable "https_egress_prefix_list_ids" {
  description = "Managed prefix lists the render tasks may reach on 443 through the NAT gateway."
  type        = list(string)
  default     = []
}
