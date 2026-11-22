output "state_bucket_name" {
  description = "Pass this to tofu init as -backend-config=bucket=<value> in every environment."
  value       = aws_s3_bucket.state.bucket
}

output "state_bucket_region" {
  description = "Region of the state bucket."
  value       = var.aws_region
}

output "codeconnections_connection_arn" {
  description = "CodeConnections GitHub connection; pass it as codeconnections_connection_arn to an environment with codebuild_pipeline."
  value       = aws_codeconnections_connection.github.arn
}

output "codeconnections_connection_status" {
  description = "AVAILABLE once the owner has authorized the connection in the console; PENDING until then, and builds cannot clone."
  value       = aws_codeconnections_connection.github.connection_status
}

output "infra_pipeline_name" {
  description = "CodePipeline that plans, waits for a manual approval and applies infra/aws (variables STACK and ACTION)."
  value       = module.delivery.infra_pipeline_name
}

output "infra_plan_project_name" {
  description = "CodeBuild project of the Plan stage, with ReadOnlyAccess."
  value       = module.delivery.infra_plan_project_name
}

output "infra_apply_project_name" {
  description = "CodeBuild project of the Apply stage, with AdministratorAccess, which applies only the approved saved plan."
  value       = module.delivery.infra_apply_project_name
}

output "infra_plan_role_arn" {
  description = "Service role of the plan project: ReadOnlyAccess with explicit denies on secrets and data, plus the state lock, reading the pipeline artifacts and writing only its PlanOutput."
  value       = module.delivery.infra_plan_role_arn
}

output "infra_apply_role_arn" {
  description = "Service role of the apply project, with AdministratorAccess (ADR 0093)."
  value       = module.delivery.infra_apply_role_arn
}

output "infra_pipeline_role_arn" {
  description = "Service role of the motionile-infra pipeline."
  value       = module.delivery.infra_pipeline_role_arn
}

output "ci_project_name" {
  description = "CodeBuild project that runs pnpm verify, gitleaks and the Trivy configuration scan; every release requires a SUCCEEDED build of its commit."
  value       = module.delivery.ci_project_name
}

output "ci_status_context" {
  description = "Commit status context motionile-ci reports to GitHub, for branch protection."
  value       = module.delivery.ci_status_context
}

output "pipeline_artifact_bucket_name" {
  description = "Private bucket of the motionile-infra pipeline artifacts."
  value       = module.delivery.pipeline_artifact_bucket_name
}

output "delivery_alert_topic_arn" {
  description = "SNS topic that reports CodeBuild calls to the infra projects made outside the pipeline."
  value       = module.delivery.delivery_alert_topic_arn
}
