output "infra_pipeline_name" {
  description = "CodePipeline that plans, waits for a manual approval and applies infra/aws (variables STACK and ACTION)."
  value       = aws_codepipeline.infra.name
}

output "infra_plan_project_name" {
  description = "CodeBuild project of the Plan stage, with ReadOnlyAccess."
  value       = aws_codebuild_project.infra_plan.name
}

output "infra_apply_project_name" {
  description = "CodeBuild project of the Apply stage, with AdministratorAccess, which applies only the approved saved plan."
  value       = aws_codebuild_project.infra_apply.name
}

output "infra_plan_role_arn" {
  description = "Service role of the plan project: ReadOnlyAccess with explicit denies on secrets and data, plus the state lock, reading the pipeline artifacts and writing only its PlanOutput."
  value       = aws_iam_role.infra_plan.arn
}

output "infra_apply_role_arn" {
  description = "Service role of the apply project, with AdministratorAccess (ADR 0093)."
  value       = aws_iam_role.infra_apply.arn
}

output "infra_pipeline_role_arn" {
  description = "Service role of the motionile-infra pipeline."
  value       = aws_iam_role.infra_pipeline.arn
}

output "ci_project_name" {
  description = "CodeBuild project that runs pnpm verify, gitleaks and the Trivy configuration scan; every release requires a SUCCEEDED build of its commit."
  value       = aws_codebuild_project.ci.name
}

output "ci_status_context" {
  description = "Commit status context motionile-ci reports to GitHub, for branch protection."
  value       = var.ci_status_context
}

output "pipeline_artifact_bucket_name" {
  description = "Private bucket of the motionile-infra pipeline artifacts."
  value       = aws_s3_bucket.pipeline_artifacts.bucket
}

output "delivery_alert_topic_arn" {
  description = "SNS topic that reports CodeBuild calls to the infra projects made outside the pipeline."
  value       = aws_sns_topic.delivery_alerts.arn
}
