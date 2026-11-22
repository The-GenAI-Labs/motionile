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

output "infra_project_name" {
  description = "CodeBuild project that plans and applies infra/aws and generates deploy keys (STACK, ACTION)."
  value       = aws_codebuild_project.infra.name
}

output "infra_role_arn" {
  description = "Service role of the infra project, with AdministratorAccess (ADR 0093)."
  value       = aws_iam_role.infra.arn
}
