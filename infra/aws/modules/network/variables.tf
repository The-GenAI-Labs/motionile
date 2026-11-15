variable "name" {
  description = "Prefix for resource names, for example motionile-staging."
  type        = string
}

variable "vpc_cidr" {
  description = "CIDR block of the VPC."
  type        = string

  validation {
    condition     = can(cidrnetmask(var.vpc_cidr))
    error_message = "vpc_cidr must be a valid IPv4 CIDR block."
  }
}

variable "availability_zone_count" {
  description = "Number of availability zones to span."
  type        = number
  default     = 2
}

variable "nat_gateway_enabled" {
  description = "Create one NAT gateway in the first public subnet and route the private subnets through it."
  type        = bool
  default     = false
}

variable "interface_endpoints_enabled" {
  description = "Create the interface VPC endpoints in interface_endpoint_services in every private subnet, with private DNS."
  type        = bool
  default     = false
}

variable "interface_endpoint_services" {
  description = "Service suffixes of the interface VPC endpoints, for example kms for com.amazonaws.<region>.kms."
  type        = list(string)
  default     = ["kms", "ssm", "ecr.api", "ecr.dkr", "logs", "monitoring", "ecs", "ecs-agent", "ecs-telemetry"]
}

variable "flow_log_retention_days" {
  description = "Retention of VPC flow logs in CloudWatch."
  type        = number
  default     = 30
}

variable "dns_query_logging_enabled" {
  description = "Log every DNS query that the Route 53 Resolver answers for the VPC (the render hosts and tasks and the application instance) to a CloudWatch log group."
  type        = bool
  default     = false
}

variable "dns_query_log_retention_days" {
  description = "Retention of the DNS query logs in CloudWatch."
  type        = number
  default     = 30
}
