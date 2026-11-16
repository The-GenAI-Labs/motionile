variable "name" {
  description = "Prefix for resource names, for example motionile-staging."
  type        = string
}

variable "deploy_role_arn" {
  description = "ARN of the GitHub OIDC deploy role of the environment, the only principal allowed to decrypt."
  type        = string
}

variable "parameter_arns" {
  description = "ARNs of the deploy-only SSM parameters the key encrypts, used as the PARAMETER_ARN encryption context."
  type        = list(string)

  validation {
    condition     = length(var.parameter_arns) > 0
    error_message = "List at least one deploy-only parameter."
  }
}
