output "deploy_role_arn" {
  description = "Role assumed by GitHub Actions; store it as the AWS_DEPLOY_ROLE_ARN environment variable."
  value       = aws_iam_role.deploy.arn
}

output "oidc_provider_arn" {
  description = "ARN of the GitHub Actions OIDC provider, passed to the other environment."
  value       = local.oidc_provider_arn
}

output "shared_policy_json" {
  description = "Statements every deploy role of the environment shares: ECR push and pull, temporary SSH ingress and the ECS render rollout; the CodeBuild release role of modules/pipeline adds them to its own (ADR 0093)."
  value       = data.aws_iam_policy_document.shared.json
}
