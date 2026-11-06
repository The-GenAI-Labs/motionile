output "key_arn" {
  description = "ARN of the ECC_NIST_P256 key that signs content credentials."
  value       = aws_kms_key.content_credentials.arn
}

output "alias_name" {
  description = "Alias of the content credentials signing key."
  value       = aws_kms_alias.content_credentials.name
}
