variable "name" {
  description = "Prefix for resource names, for example motionile-staging."
  type        = string
}

variable "environment" {
  description = "GitHub environment allowed to assume the deploy role."
  type        = string
}

variable "github_repository" {
  description = "Repository in owner/name form."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", var.github_repository))
    error_message = "github_repository must look like owner/name."
  }
}

variable "create_oidc_provider" {
  description = "Create the GitHub Actions OIDC provider. Only one environment per account creates it."
  type        = bool
  default     = false
}

variable "oidc_provider_arn" {
  description = "ARN of an existing GitHub Actions OIDC provider when create_oidc_provider is false."
  type        = string
  default     = null
}

variable "push_repository_arns" {
  description = "ECR repositories the role pushes to."
  type        = list(string)
}

variable "pull_repository_arns" {
  description = "Additional ECR repositories the role reads from, such as staging repositories for promotion."
  type        = list(string)
  default     = []
}

variable "security_group_arn" {
  description = "Security group the role may open port 22 on during a deployment."
  type        = string
}

variable "deploy_parameter_arns" {
  description = "Deploy-only SecureString parameters this role reads: /motionile-deploy/<env>/DATABASE_MIGRATION_URL, the only one the deploy workflow needs."
  type        = list(string)
  default     = []
}

variable "deploy_parameter_key" {
  description = "ARN of the customer managed KMS key that encrypts the deploy-only parameters; its key policy lets only this role decrypt."
  type        = string
  default     = null
}

variable "render_deploy_enabled" {
  description = "Let the role register render task definitions and roll out the ECS render service."
  type        = bool
  default     = false
}

variable "render_task_definition_arn_pattern" {
  description = "ARN pattern of the render task definition family, for example arn:aws:ecs:<region>:<account>:task-definition/motionile-staging-render:*."
  type        = string
  default     = null
}

variable "render_service_arn" {
  description = "ARN of the ECS render service."
  type        = string
  default     = null
}

variable "render_pass_role_arns" {
  description = "Task and execution roles of the render task definition, which the role passes to ECS when it registers a revision."
  type        = list(string)
  default     = []
}
