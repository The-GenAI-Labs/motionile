variable "name" {
  description = "Prefix for resource names, for example motionile-staging; at most 27 characters so load balancer and target group names fit in 32."
  type        = string

  validation {
    condition     = length(var.name) <= 27
    error_message = "name must be at most 27 characters."
  }
}

variable "enabled" {
  description = "Create the load balancer, its listeners, target groups and WAF association; the certificate exists either way so its validation records can be added first."
  type        = bool
  default     = false
}

variable "vpc_id" {
  description = "VPC of the load balancer and its targets."
  type        = string
}

variable "public_subnet_ids" {
  description = "Public subnets in at least two availability zones."
  type        = list(string)

  validation {
    condition     = length(var.public_subnet_ids) >= 2
    error_message = "An Application Load Balancer needs subnets in at least two availability zones."
  }
}

variable "api_domain" {
  description = "Host name of the API, for example api.motionile.com."
  type        = string
}

variable "mcp_domain" {
  description = "Host name of the MCP server, for example mcp.motionile.com."
  type        = string
}

variable "target_instance_id" {
  description = "Application instance that runs Caddy, the api and the mcp containers."
  type        = string
}

variable "target_security_group_id" {
  description = "Security group of the application instance; the module adds ingress from the load balancer to the Caddy listeners."
  type        = string
}

variable "api_target_port" {
  description = "Port of the Caddy listener on the instance that proxies to the api container (deploy/Caddyfile.edge)."
  type        = number
  default     = 8080
}

variable "mcp_target_port" {
  description = "Port of the Caddy listener on the instance that proxies to the mcp container (deploy/Caddyfile.edge)."
  type        = number
  default     = 8081
}

variable "web_acl_arn" {
  description = "REGIONAL web ACL associated with the load balancer; required when enabled is true."
  type        = string
  default     = null

  validation {
    condition     = !var.enabled || var.web_acl_arn != null
    error_message = "web_acl_arn must be set when enabled is true."
  }
}

variable "access_log_bucket_name" {
  description = "Dedicated private bucket that receives access logs; its policy must allow Elastic Load Balancing log delivery under access_log_prefix and nothing else may read it."
  type        = string
}

variable "access_log_prefix" {
  description = "Key prefix of the access logs in access_log_bucket_name."
  type        = string
  default     = "alb"
}

variable "ssl_policy" {
  description = "TLS security policy of the HTTPS listener."
  type        = string
  default     = "ELBSecurityPolicy-TLS13-1-2-Res-2021-06"

  validation {
    condition     = startswith(var.ssl_policy, "ELBSecurityPolicy-TLS13-")
    error_message = "ssl_policy must be an ELBSecurityPolicy-TLS13-* policy that allows only TLS 1.3 and TLS 1.2."
  }
}

variable "idle_timeout_seconds" {
  description = "Idle timeout of client connections; covers MCP Streamable HTTP responses and server-sent event streams between heartbeats."
  type        = number
  default     = 300

  validation {
    condition     = var.idle_timeout_seconds >= 60 && var.idle_timeout_seconds <= 4000
    error_message = "idle_timeout_seconds must be between 60 and 4000."
  }
}

variable "deregistration_delay_seconds" {
  description = "Seconds the load balancer drains a target; matches uvicorn's 20-second graceful shutdown plus margin."
  type        = number
  default     = 30
}

variable "deletion_protection" {
  description = "Refuse to delete the load balancer; turn off before setting edge_load_balancer to false."
  type        = bool
  default     = false
}
