output "project_name" {
  description = "CodeBuild project that releases the environment; start it with aws codebuild start-build --project-name <value>."
  value       = aws_codebuild_project.release.name
}

output "role_arn" {
  description = "Service role of the release project; the deploy-parameter key lets it decrypt its parameters."
  value       = aws_iam_role.release.arn
}

output "artifact_bucket_name" {
  description = "Private bucket that keeps the CycloneDX SBOMs of every production release under sbom/<release>/."
  value       = aws_s3_bucket.artifacts.bucket
}

output "buildcache_repository_url" {
  description = "ECR repository of the BuildKit registry cache, tagged per image."
  value       = aws_ecr_repository.buildcache.repository_url
}

output "log_group_name" {
  description = "CloudWatch log group of the release builds."
  value       = aws_cloudwatch_log_group.release.name
}

output "build_variables" {
  description = "Environment variables the release project passes to deploy/codebuild/release.yml."
  value       = local.build_variables
}
