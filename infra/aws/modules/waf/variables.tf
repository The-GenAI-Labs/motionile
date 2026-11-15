variable "name" {
  description = "Prefix for resource names, for example motionile-staging."
  type        = string
}

variable "web_origin" {
  description = "Origin that /media requests must name in their Referer, for example https://motionile.com."
  type        = string
}

variable "cdn_enabled" {
  description = "Create the CloudFront-scoped web ACL in us-east-1 for the media distribution."
  type        = bool
  default     = true
}

variable "rate_limit_per_5_minutes" {
  description = "Requests allowed per client IP in any 5-minute window on the CDN."
  type        = number
  default     = 2000
}

variable "regional_enabled" {
  description = "Create the REGIONAL web ACL for the API and MCP load balancer."
  type        = bool
  default     = false
}

variable "regional_rate_limit_per_5_minutes" {
  description = "Requests allowed per client IP in any 5-minute window on the API and MCP load balancer."
  type        = number
  default     = 3000

  validation {
    condition     = var.regional_rate_limit_per_5_minutes >= 10 && var.regional_rate_limit_per_5_minutes <= 2000000000
    error_message = "regional_rate_limit_per_5_minutes must be between 10 and 2000000000."
  }
}

variable "regional_rate_limit_exempt_cidrs" {
  description = "IPv4 CIDR blocks, /16 or narrower, that the per-IP limit of the load balancer does not count, such as the web app's server egress or an assistant's published egress ranges; the application limits still apply. List only ranges the operator controls or that a provider publishes for its own egress, because every address in them can send unlimited requests to the WAF."
  type        = list(string)
  default     = []

  validation {
    condition = alltrue([
      for cidr in var.regional_rate_limit_exempt_cidrs :
      can(cidrnetmask(cidr)) && try(tonumber(split("/", cidr)[1]) >= 16, false)
    ])
    error_message = "regional_rate_limit_exempt_cidrs must hold valid IPv4 CIDR blocks of prefix /16 or narrower; 0.0.0.0/0, IPv6 ranges and wide blocks are refused."
  }
}

variable "regional_common_rule_count_overrides" {
  description = "Rules of AWSManagedRulesCommonRuleSet that only count on the load balancer: uploads exceed the 8 KB body rule, and storyboards, scene modules and user text legitimately contain markup and paths."
  type        = list(string)
  default     = ["SizeRestrictions_BODY", "CrossSiteScripting_BODY", "GenericLFI_BODY"]
}

variable "log_retention_days" {
  description = "Retention of WAF logs."
  type        = number
  default     = 30
}
