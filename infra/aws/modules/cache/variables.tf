variable "name" {
  description = "Prefix for resource names, for example motionile-staging."
  type        = string
}

variable "vpc_id" {
  description = "VPC of the cache."
  type        = string
}

variable "subnet_ids" {
  description = "Private subnets the cache nodes are placed in."
  type        = list(string)
}

variable "client_security_group_ids" {
  description = "Security groups allowed to connect, keyed by a stable label so the rules are known at plan time."
  type        = map(string)
}

variable "engine" {
  description = "Cache engine: valkey (BSD-3-Clause, the default) or redis (Redis OSS 7.1 on ElastiCache)."
  type        = string
  default     = "valkey"

  validation {
    condition     = contains(["valkey", "redis"], var.engine)
    error_message = "engine must be valkey or redis."
  }
}

variable "engine_version" {
  description = "Engine version; null picks 8.2 for valkey and 7.1 for redis."
  type        = string
  default     = null
}

variable "node_type" {
  description = "Cache node type."
  type        = string
  default     = "cache.t4g.small"
}

variable "node_count" {
  description = "Nodes in the replication group; 2 or more adds a replica with automatic Multi-AZ failover."
  type        = number
  default     = 2

  validation {
    condition     = var.node_count >= 1 && var.node_count <= 6
    error_message = "node_count must be between 1 and 6."
  }
}

variable "port" {
  description = "Port of the cache endpoint."
  type        = number
  default     = 6379
}

variable "snapshot_retention_days" {
  description = "Daily snapshots to keep."
  type        = number
  default     = 7

  validation {
    condition     = var.snapshot_retention_days >= 1 && var.snapshot_retention_days <= 35
    error_message = "snapshot_retention_days must be between 1 and 35."
  }
}

variable "snapshot_window_utc" {
  description = "Daily snapshot window in UTC."
  type        = string
  default     = "20:00-21:00"
}

variable "maintenance_window_utc" {
  description = "Weekly maintenance window in UTC."
  type        = string
  default     = "sun:21:30-sun:22:30"
}

variable "auth_token_expected" {
  description = "Every process points at the cache (redis_cut_over), so plans warn while the replication group has no AUTH token."
  type        = bool
  default     = false
}
