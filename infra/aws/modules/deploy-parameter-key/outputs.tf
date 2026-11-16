output "key_arn" {
  description = "ARN of the KMS key of the deploy-only parameters."
  value       = aws_kms_key.deploy_parameters.arn
}

output "alias_name" {
  description = "Alias that infra/scripts/put-parameters.sh passes as --key-id for deploy rows."
  value       = aws_kms_alias.deploy_parameters.name
}
