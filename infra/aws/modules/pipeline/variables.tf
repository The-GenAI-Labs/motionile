variable "name" {
  description = "Prefix for resource names, for example motionile-production."
  type        = string
}

variable "environment" {
  description = "Environment the release project builds and deploys, staging or production."
  type        = string

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be staging or production."
  }
}

variable "repository_url" {
  description = "HTTPS clone URL of the GitHub repository, for example https://github.com/<owner>/<name>.git."
  type        = string

  validation {
    condition     = can(regex("^https://github\\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\\.git$", var.repository_url))
    error_message = "repository_url must be https://github.com/<owner>/<name>.git."
  }
}

variable "source_branch" {
  description = "Branch the release pipeline reads; the release refuses any commit that is not on it (prod, or develop for staging)."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$", var.source_branch))
    error_message = "source_branch must be a plain branch name."
  }
}

variable "build_on_push" {
  description = "Start a pipeline execution on every push to source_branch; it still waits for the manual approval. Off by default, so executions start only through StartPipelineExecution."
  type        = bool
  default     = false
}

variable "codeconnections_connection_arn" {
  description = "ARN of the AWS CodeConnections GitHub connection the project clones through."
  type        = string

  validation {
    condition     = can(regex("^arn:aws:codeconnections:[a-z0-9-]+:[0-9]{12}:connection/[0-9a-f-]{36}$", var.codeconnections_connection_arn))
    error_message = "codeconnections_connection_arn must be the ARN of a CodeConnections connection."
  }
}

variable "shared_deploy_policy_json" {
  description = "Policy document with the statements every deploy role shares, from modules/iam-github."
  type        = string
}

variable "deploy_parameter_arns" {
  description = "ARNs of the deploy-only parameters keyed by name, from modules/secrets."
  type        = map(string)

  validation {
    condition = alltrue([
      for name in ["DATABASE_MIGRATION_URL", "HF_TOKEN", "DEPLOY_SSH_PRIVATE_KEY", "DEPLOY_SSH_KNOWN_HOSTS"] : contains(keys(var.deploy_parameter_arns), name)
    ])
    error_message = "deploy/parameters.csv must list DATABASE_MIGRATION_URL, HF_TOKEN, DEPLOY_SSH_PRIVATE_KEY and DEPLOY_SSH_KNOWN_HOSTS with source deploy."
  }
}

variable "deploy_parameter_key_arn" {
  description = "ARN of the KMS key that encrypts the deploy-only parameters."
  type        = string
}

variable "instance_arn" {
  description = "ARN of the application instance whose console output pins the SSH host key."
  type        = string
}

variable "deployment_variables" {
  description = "Plain environment variables of the release build: the values the GitHub environment variables held for _deploy.yml."
  type        = map(string)

  validation {
    condition = alltrue([
      for name in ["TARGET_ENVIRONMENT", "AWS_REGION", "ECR_REGISTRY", "SECURITY_GROUP_ID", "INSTANCE_ID", "DEPLOY_HOST", "API_URL", "MCP_URL", "WEB_URL"] :
      try(length(var.deployment_variables[name]) > 0, false)
    ])
    error_message = "deployment_variables needs non-empty TARGET_ENVIRONMENT, AWS_REGION, ECR_REGISTRY, SECURITY_GROUP_ID, INSTANCE_ID, DEPLOY_HOST, API_URL, MCP_URL and WEB_URL."
  }

  validation {
    condition     = alltrue([for value in values(var.deployment_variables) : length(value) > 0])
    error_message = "Leave a deployment variable out instead of setting it to an empty value."
  }
}

variable "artifact_bucket_name" {
  description = "Globally unique name of the private bucket that keeps the release SBOMs."
  type        = string
}

variable "artifact_retention_days" {
  description = "Days the release SBOMs are kept."
  type        = number
  default     = 1095

  validation {
    condition     = var.artifact_retention_days >= 1095
    error_message = "Keep release SBOMs for at least 1095 days."
  }
}

variable "log_retention_days" {
  description = "Retention of the release build log group."
  type        = number
  default     = 90
}

variable "build_timeout_minutes" {
  description = "Minutes a release may run: both image builds, the deployment and the smoke test."
  type        = number
  default     = 180

  validation {
    condition     = var.build_timeout_minutes >= 60 && var.build_timeout_minutes <= 480
    error_message = "build_timeout_minutes must be between 60 and 480."
  }
}

variable "compute_type" {
  description = "CodeBuild compute type of the release project; the Prompt Guard export needs at least BUILD_GENERAL1_LARGE."
  type        = string
  default     = "BUILD_GENERAL1_LARGE"

  validation {
    condition     = contains(["BUILD_GENERAL1_LARGE", "BUILD_GENERAL1_XLARGE", "BUILD_GENERAL1_2XLARGE"], var.compute_type)
    error_message = "compute_type must be BUILD_GENERAL1_LARGE or larger."
  }
}

variable "image" {
  description = "CodeBuild curated image of the release project: Ubuntu, for Playwright's system dependencies, with Docker and buildx."
  type        = string
  default     = "aws/codebuild/standard:7.0"
}

variable "release_buildspec" {
  description = "Buildspec of the release project, the content of deploy/codebuild/release.yml read by OpenTofu, so the commit being released cannot replace the ancestry check that runs before its own scripts."
  type        = string

  validation {
    condition     = strcontains(var.release_buildspec, "merge-base --is-ancestor HEAD")
    error_message = "The release buildspec must check that the commit is on the source branch before running anything from it."
  }
}

variable "ci_project_name" {
  description = "CodeBuild project of infra/aws/bootstrap whose SUCCEEDED build of a commit every release requires."
  type        = string
}

variable "security_group_arn" {
  description = "ARN of the application security group whose codebuild-* port 22 rules the sweeper revokes."
  type        = string
}

variable "alert_topic_arn" {
  description = "SNS alert topic of the environment, for direct CodeBuild calls and revoked SSH rules."
  type        = string
}

variable "alert_key_arn" {
  description = "KMS key that encrypts the alert topic; the sweeper role encrypts its reports with it through SNS."
  type        = string
}

variable "pipeline_artifact_bucket_name" {
  description = "Globally unique name of the private bucket of the release pipeline artifacts."
  type        = string
}

variable "sweeper_interval_minutes" {
  description = "Minutes between two runs of the SSH rule sweeper."
  type        = number
  default     = 15

  validation {
    condition     = var.sweeper_interval_minutes >= 5 && var.sweeper_interval_minutes <= 60
    error_message = "sweeper_interval_minutes must be between 5 and 60."
  }
}
