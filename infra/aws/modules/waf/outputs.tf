output "web_acl_arn" {
  description = "ARN of the CloudFront-scoped web ACL, null while cdn_enabled is false."
  value       = var.cdn_enabled ? aws_wafv2_web_acl.cdn[0].arn : null
}

output "log_group_name" {
  description = "CloudWatch log group in us-east-1 that receives CDN WAF logs, null while cdn_enabled is false."
  value       = var.cdn_enabled ? aws_cloudwatch_log_group.waf[0].name : null
}

output "regional_web_acl_arn" {
  description = "ARN of the REGIONAL web ACL of the load balancer, null while regional_enabled is false."
  value       = var.regional_enabled ? aws_wafv2_web_acl.regional[0].arn : null
}

output "regional_log_group_name" {
  description = "CloudWatch log group that receives the load balancer WAF logs, null while regional_enabled is false."
  value       = var.regional_enabled ? aws_cloudwatch_log_group.regional[0].name : null
}
