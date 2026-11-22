output "pipeline_name" {
  description = "CodePipeline that releases the environment: Source, manual approval, Release; start it with aws codepipeline start-pipeline-execution --name <value>."
  value       = aws_codepipeline.release.name
}

output "project_name" {
  description = "CodeBuild project of the Release stage; only the pipeline starts it."
  value       = aws_codebuild_project.release.name
}

output "smoke_project_name" {
  description = "CodeBuild project of the Smoke stage, whose role can only write logs and read the source."
  value       = aws_codebuild_project.smoke.name
}

output "pipeline_role_arn" {
  description = "Service role of the release pipeline."
  value       = aws_iam_role.pipeline.arn
}

output "sweeper_function_name" {
  description = "Lambda function that revokes stale codebuild-* port 22 rules."
  value       = aws_lambda_function.sweeper.function_name
}

output "role_arn" {
  description = "Service role of the release project; the deploy-parameter key lets it decrypt its parameters."
  value       = aws_iam_role.release.arn
}

output "artifact_bucket_name" {
  description = "Private bucket that keeps the CycloneDX SBOMs of every production release under sbom/<release>/."
  value       = aws_s3_bucket.artifacts.bucket
}

output "trust_record_path" {
  description = "SSM path of the image trust records, one String parameter per released commit holding both image digests."
  value       = "/motionile-deploy/${var.environment}/images"
}

output "log_group_name" {
  description = "CloudWatch log group of the release builds."
  value       = aws_cloudwatch_log_group.release.name
}

output "build_variables" {
  description = "Environment variables the release project passes to deploy/codebuild/release.yml."
  value       = local.build_variables
}
