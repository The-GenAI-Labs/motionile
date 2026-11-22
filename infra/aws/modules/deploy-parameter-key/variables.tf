variable "name" {
  description = "Prefix for resource names, for example motionile-staging."
  type        = string
}

variable "deploy_role_arn" {
  description = "ARN of the GitHub OIDC deploy role of the environment; with pipeline_role_arn the only principals allowed to decrypt."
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

variable "deploy_role_parameter_arns" {
  description = "Deploy-only parameters the GitHub deploy role may decrypt, a subset of parameter_arns: only DATABASE_MIGRATION_URL, the one _deploy.yml reads."
  type        = list(string)

  validation {
    condition     = length(var.deploy_role_parameter_arns) > 0
    error_message = "Name the parameters the GitHub deploy role decrypts."
  }
}

variable "pipeline_role_arn" {
  description = "ARN of the CodeBuild release role of modules/pipeline, which also decrypts its deploy parameters and stores the pinned host key; null while codebuild_pipeline is off (ADR 0093)."
  type        = string
  default     = null
}

variable "pipeline_decrypt_parameter_arns" {
  description = "Deploy-only parameters the pipeline role may decrypt, a subset of parameter_arns."
  type        = list(string)
  default     = []
}

variable "pipeline_encrypt_parameter_arns" {
  description = "Deploy-only parameters the pipeline role may encrypt when it stores them, only DEPLOY_SSH_KNOWN_HOSTS."
  type        = list(string)
  default     = []
}
